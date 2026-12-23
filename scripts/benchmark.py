#!/usr/bin/env python3
"""Apple Silicon performance benchmark for Voide's local AI pipeline.

Measures:
- Silero VAD throughput (CPU / ONNX)
- MLX Whisper transcription speed & real-time factor (RTF)
- Memory usage (RSS & system RAM)
- Ollama LLM summarization latency
- Temporary audio storage footprint
- Concurrent simulated recording (VAD) + transcription behavior
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np
import psutil

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.config import AppConfig
from app.services.llm_client import OllamaClient
from app.services.monitor import get_temp_audio_bytes
from app.services.transcriber import MLXWhisperTranscriber
from app.services.vad import SAMPLE_RATE, SileroVADScorer, VAD_WINDOW_SAMPLES
from pydantic import BaseModel


class BenchSummary(BaseModel):
    topic: str
    bullets: list[str]


def _make_wav(path: Path, duration_sec: float) -> None:
    t = np.linspace(0, duration_sec, int(SAMPLE_RATE * duration_sec), endpoint=False)
    # 220Hz + harmonic sine wave modulated gently as synthetic audio payload
    signal = 0.25 * np.sin(2 * np.pi * 220 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 2 * t))
    pcm = (signal * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())


def benchmark_vad(duration_sec: float) -> dict[str, float]:
    scorer = SileroVADScorer()
    total_frames = int((duration_sec * SAMPLE_RATE) / VAD_WINDOW_SAMPLES)
    frame = np.zeros(VAD_WINDOW_SAMPLES, dtype=np.int16)
    t0 = time.perf_counter()
    for _ in range(total_frames):
        scorer.score(frame)
    elapsed = time.perf_counter() - t0
    return {
        "audio_sec": duration_sec,
        "frames": total_frames,
        "elapsed_sec": round(elapsed, 4),
        "rtf": round(elapsed / max(0.001, duration_sec), 5),
    }


def benchmark_whisper(audio_path: Path, model_name: str, offline_only: bool) -> dict[str, object]:
    transcriber = MLXWhisperTranscriber()
    try:
        res = transcriber.transcribe(audio_path, model_name=model_name, language_mode="auto", offline_only=offline_only)
        return {
            "available": True,
            "model": model_name,
            "audio_sec": round(res.duration_sec, 2),
            "latency_sec": round(res.latency_sec, 3),
            "rtf": round(res.latency_sec / max(0.001, res.duration_sec), 4),
            "detected_language": res.language,
        }
    except Exception as exc:
        return {"available": False, "model": model_name, "error": str(exc)}


async def benchmark_ollama(base_url: str, model_name: str) -> dict[str, object]:
    client = OllamaClient(base_url=base_url)
    health = await client.check_health()
    if not health["available"]:
        return {"available": False, "model": model_name, "error": health["error"]}
    if model_name not in health["models"]:
        return {
            "available": False,
            "model": model_name,
            "installed_models": health["models"],
            "error": f"Model '{model_name}' not pulled yet.",
        }
    t0 = time.perf_counter()
    try:
        _parsed, latency = await client.generate_structured(
            system_prompt="Return a concise summary JSON object.",
            user_prompt="Transcript: Reviewed Docker Compose volumes and tested SQLite WAL performance on Apple M5.",
            schema_model=BenchSummary,
            model_name=model_name,
        )
        return {
            "available": True,
            "model": model_name,
            "latency_sec": round(latency, 3),
            "wall_sec": round(time.perf_counter() - t0, 3),
        }
    except Exception as exc:
        return {"available": False, "model": model_name, "error": str(exc)}


def benchmark_concurrent_vad_and_whisper(
    audio_path: Path, model_name: str, duration_sec: float, offline_only: bool
) -> dict[str, object]:
    vad_result: dict[str, float] = {}
    whisper_result: dict[str, object] = {}

    def run_vad() -> None:
        vad_result.update(benchmark_vad(duration_sec))

    t1 = threading.Thread(target=run_vad)
    t0 = time.perf_counter()
    t1.start()
    whisper_result.update(benchmark_whisper(audio_path, model_name, offline_only))
    t1.join()
    return {
        "total_wall_sec": round(time.perf_counter() - t0, 3),
        "vad": vad_result,
        "whisper": whisper_result,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Voide local AI pipeline on Apple Silicon.")
    parser.add_argument("--duration", type=float, default=10.0, help="Synthetic audio duration (seconds)")
    parser.add_argument("--audio", type=Path, default=None, help="Optional real WAV file to benchmark")
    parser.add_argument("--whisper-model", type=str, default="mlx-community/whisper-small-mlx")
    parser.add_argument("--ollama-model", type=str, default="qwen3:4b")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()

    cfg = AppConfig()
    proc = psutil.Process(os.getpid())
    rss_before_mb = proc.memory_info().rss / (1024 * 1024)

    with tempfile.TemporaryDirectory() as tmp:
        wav_path = args.audio or (Path(tmp) / "bench_input.wav")
        if not args.audio:
            _make_wav(wav_path, args.duration)

        vad_stats = benchmark_vad(args.duration)
        concurrent = benchmark_concurrent_vad_and_whisper(
            wav_path, args.whisper_model, args.duration, args.offline
        )
        ollama_stats = asyncio.run(benchmark_ollama(cfg.ollama_base_url, args.ollama_model))
        tmp_count, tmp_bytes = get_temp_audio_bytes(cfg.tmp_audio_dir)

    rss_after_mb = proc.memory_info().rss / (1024 * 1024)
    report = {
        "hardware": {
            "machine": platform.machine(),
            "platform": platform.platform(),
            "cpu_count": psutil.cpu_count(logical=True),
            "memory_total_gb": round(psutil.virtual_memory().total / (1024**3), 2),
        },
        "memory_mb": {
            "rss_before": round(rss_before_mb, 1),
            "rss_after": round(rss_after_mb, 1),
            "delta": round(rss_after_mb - rss_before_mb, 1),
        },
        "temp_audio_storage": {
            "dir": str(cfg.tmp_audio_dir),
            "files": tmp_count,
            "kb": round(tmp_bytes / 1024, 1),
        },
        "vad_solo": vad_stats,
        "concurrent_vad_and_whisper": concurrent,
        "ollama_summarization": ollama_stats,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
