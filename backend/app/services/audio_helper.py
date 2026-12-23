"""Wrapper for the native Swift macOS audio capture helper."""

from __future__ import annotations

import asyncio
import json
import logging
import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Coroutine

logger = logging.getLogger("voide.audio_helper")

HEADER_STRUCT = struct.Struct(">BQI")  # 1B tag, 8B uint64 ms, 4B uint32 len


@dataclass(frozen=True)
class AudioPacket:
    source: str  # "mic" | "system"
    timestamp: datetime
    pcm_bytes: bytes


@dataclass(frozen=True)
class HelperEvent:
    event_type: str
    payload: dict[str, Any]


PacketCallback = Callable[[AudioPacket], Coroutine[Any, Any, None]]
EventCallback = Callable[[HelperEvent], Coroutine[Any, Any, None]]


class NativeAudioHelper:
    """Spawns and communicates with native/bin/voide-audio-helper."""

    def __init__(self, binary_path: Path) -> None:
        self.binary_path = binary_path
        self._proc: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._stopping = False

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def get_status(self) -> dict[str, Any]:
        """Query macOS microphone and ScreenCaptureKit permissions + input devices."""
        if not self.binary_path.exists():
            return {
                "helper_available": False,
                "mic_permission": "unavailable",
                "system_audio_permission": "unavailable",
                "default_input_device": None,
                "input_devices": [],
                "error": f"Audio helper binary not built at {self.binary_path}",
            }
        proc = await asyncio.create_subprocess_exec(
            str(self.binary_path),
            "--status",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            return {
                "helper_available": False,
                "mic_permission": "error",
                "system_audio_permission": "error",
                "default_input_device": None,
                "input_devices": [],
                "error": stderr.decode("utf-8", errors="replace").strip(),
            }
        data = json.loads(stdout.decode("utf-8"))
        data["helper_available"] = True
        return data

    async def request_permission(self, target: str) -> dict[str, Any]:
        """Prompt macOS TCC permission dialog for 'mic' or 'system'."""
        flag = "--request-mic" if target == "mic" else "--request-system"
        if not self.binary_path.exists():
            return await self.get_status()
        proc = await asyncio.create_subprocess_exec(
            str(self.binary_path),
            flag,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        try:
            data = json.loads(stdout.decode("utf-8"))
            data["helper_available"] = True
            return data
        except Exception:
            return await self.get_status()

    async def start(
        self,
        mic: bool,
        system: bool,
        on_packet: PacketCallback,
        on_event: EventCallback,
    ) -> None:
        if self.is_running:
            await self.set_sources(mic=mic, system=system)
            return

        if not self.binary_path.exists():
            raise FileNotFoundError(
                f"Native audio helper not found at {self.binary_path}. "
                "Run ./scripts/build_audio_helper.sh first."
            )

        args = [str(self.binary_path), "--capture"]
        if mic:
            args.append("--mic")
        if system:
            args.append("--system")

        self._stopping = False
        self._proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._reader_task = asyncio.create_task(
            self._read_loop(on_packet, on_event), name="voide-audio-reader"
        )
        self._stderr_task = asyncio.create_task(
            self._stderr_loop(), name="voide-audio-stderr"
        )

    async def pause(self) -> None:
        await self._send_command("PAUSE")

    async def resume(self) -> None:
        await self._send_command("RESUME")

    async def set_sources(self, mic: bool, system: bool) -> None:
        await self._send_command(f"SET_MIC {1 if mic else 0}")
        await self._send_command(f"SET_SYSTEM {1 if system else 0}")

    async def stop(self) -> None:
        self._stopping = True
        if self._proc and self._proc.returncode is None:
            try:
                await self._send_command("STOP")
                await asyncio.wait_for(self._proc.wait(), timeout=2.0)
            except Exception:
                try:
                    self._proc.terminate()
                    await asyncio.wait_for(self._proc.wait(), timeout=2.0)
                except Exception:
                    self._proc.kill()
        for task in (self._reader_task, self._stderr_task):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._proc = None
        self._reader_task = None
        self._stderr_task = None

    async def _send_command(self, cmd: str) -> None:
        if self._proc and self._proc.stdin and self._proc.returncode is None:
            self._proc.stdin.write((cmd + "\n").encode("utf-8"))
            await self._proc.stdin.drain()

    async def _read_loop(
        self, on_packet: PacketCallback, on_event: EventCallback
    ) -> None:
        assert self._proc and self._proc.stdout
        stdout = self._proc.stdout
        try:
            while not self._stopping:
                header = await stdout.readexactly(HEADER_STRUCT.size)
                tag, ts_ms, length = HEADER_STRUCT.unpack(header)
                payload = await stdout.readexactly(length) if length > 0 else b""
                ts = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)

                if tag == ord("M"):
                    await on_packet(AudioPacket("mic", ts, payload))
                elif tag == ord("S"):
                    await on_packet(AudioPacket("system", ts, payload))
                elif tag == ord("E"):
                    data = json.loads(payload.decode("utf-8"))
                    await on_event(HelperEvent(str(data.get("type", "unknown")), data))
        except asyncio.IncompleteReadError:
            if not self._stopping:
                await on_event(HelperEvent("helper_exited", {"reason": "unexpected_eof"}))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Audio helper read loop error: %s", exc)
            await on_event(HelperEvent("error", {"message": str(exc)}))

    async def _stderr_loop(self) -> None:
        assert self._proc and self._proc.stderr
        try:
            while not self._stopping:
                line = await self._proc.stderr.readline()
                if not line:
                    break
                logger.warning("voide-audio-helper stderr: %s", line.decode("utf-8", errors="replace").strip())
        except asyncio.CancelledError:
            raise
