# Voide — Local-First AI Personal Memory Assistant for macOS

Voide is a private, local-first AI personal memory assistant built specifically for Apple Silicon Macs (verified on **Apple M5**, macOS 26.5, 16 GB unified memory).

Everything runs locally on your MacBook:
- **Audio Capture**: Native Swift helper (`AVFoundation` for microphone, `ScreenCaptureKit` for optional permitted system audio) outputting 16 kHz mono PCM.
- **Voice Activity Detection**: Silero VAD (ONNX) with configurable pre-roll, post-roll, silence split, and 60s max-chunk splitting.
- **Speech-to-Text**: `mlx-whisper` (default `mlx-community/whisper-small-mlx`) supporting English, Hindi, Hinglish, and auto-detection.
- **Queue & Safety**: SQLite WAL-mode persistent job queue with crash recovery, retry backoff, and strict **post-commit temporary audio deletion**.
- **Local LLM**: Ollama (`qwen3:4b` quantized) for 30-minute context processing, daily summaries, and grounded **Ask My Memory** Q&A.
- **Semantic Memory**: Local multilingual embeddings (`intfloat/multilingual-e5-small`) + `sqlite-vec` vector search + SQLite `FTS5` keyword search + related-event linking without merging chronological events.
- **Dashboard**: Clean, minimal dark-themed React + TypeScript + Vite + Tailwind CSS UI bound strictly to `127.0.0.1`.

No cloud APIs, no paid subscriptions, no Redis/Docker/PostgreSQL, and zero telemetry.

---

## Requirements

- macOS on Apple Silicon (M1–M5)
- Python 3.11+ via `uv` (**recommended**: Python 3.12 from `uv` includes SQLite `enable_load_extension`, required for `sqlite-vec`)
- Node.js 20+ and npm
- Xcode Command Line Tools (`swiftc`) for building the native macOS audio helper
- [Ollama](https://ollama.com/download) for local LLM inference (`qwen3:4b`)

---

## Quick Setup (macOS)

```bash
# 1. Create Python 3.12 venv and install backend dependencies
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"

# 2. Build the native Swift audio helper (AVFoundation + ScreenCaptureKit)
./scripts/build_audio_helper.sh

# 3. Install frontend dependencies and build dashboard
npm --prefix frontend install
npm --prefix frontend run build

# 4. Download local AI models once (Whisper Small MLX, Silero VAD, E5-small, Qwen3 4B)
chmod +x scripts/install_models.sh start.sh
./scripts/install_models.sh
```

After initial model downloads, you can enable strict offline mode by setting `VOIDE_OFFLINE_ONLY=true` in `.env` (or toggling **Strict Offline Model Mode** in **Settings**).

---

## Running Voide

Start the entire application with one command:

```bash
./start.sh
```

Then open **http://127.0.0.1:8765** in your browser.

For frontend development with hot reload:

```bash
npm --prefix frontend run dev
```

---

## macOS Permissions & Privacy

1. **Microphone Permission**: Required for microphone capture. Grant access in **System Settings → Privacy & Security → Microphone**.
2. **System Audio (Optional)**: Uses `ScreenCaptureKit` and requires **Screen & System Audio Recording** permission in **System Settings → Privacy & Security → Screen Recording**.
3. **Consent Reminder**: Always obtain knowledge and consent before recording other people's conversations.
4. **Private Mode**: Immediately stops all hardware capture (`AVAudioEngine` and `SCStream`), discards unqueued volatile audio buffers, and blocks recording until disabled.
5. **Local Storage Locations**:
   - SQLite Database (WAL + `sqlite-vec` + `FTS5`): `./data/voide.db`
   - Temporary Audio Chunks (deleted automatically after SQLite commit): `./data/tmp_audio/`
6. **Disk Encryption**: **macOS FileVault is strongly recommended** to protect your local transcript database at rest. You can check your current FileVault status directly in **Settings**.
7. **Network Binding & Telemetry**: Backend binds exclusively to `127.0.0.1`, restricts CORS to localhost origins, refuses non-localhost Ollama endpoints, and sets `HF_HUB_DISABLE_TELEMETRY=1`, `DO_NOT_TRACK=1`, and `ANONYMIZED_TELEMETRY=False`.

---

## Testing & Benchmarks

Run the full automated test suite (Phases 1–6):

```bash
.venv/bin/pytest backend/tests/ -v
```

Run the Apple Silicon performance benchmark:

```bash
.venv/bin/python scripts/benchmark.py --duration 10
```

See [TROUBLESHOOTING.md](./TROUBLESHOOTING.md) for common macOS permission, Ollama, and MLX tips.
# voide-ai-memory
