"""System resource, storage, FileVault, and pipeline health monitoring."""

from __future__ import annotations

import asyncio
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

import psutil

from app.config import AppConfig


def check_filevault_status() -> str:
    """Check macOS FileVault encryption status non-destructively."""
    if platform.system() != "Darwin":
        return "unsupported"
    try:
        res = subprocess.run(
            ["fdesetup", "status"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        out = (res.stdout or res.stderr).strip()
        if "FileVault is On" in out:
            return "on"
        if "FileVault is Off" in out:
            return "off"
        return out or "unknown"
    except Exception:
        return "unknown"


def get_temp_audio_bytes(tmp_audio_dir: Path) -> tuple[int, int]:
    """Return (file_count, total_bytes) in temporary audio storage."""
    if not tmp_audio_dir.exists():
        return 0, 0
    count = 0
    total = 0
    for p in tmp_audio_dir.rglob("*"):
        if p.is_file():
            count += 1
            total += p.stat().st_size
    return count, total


async def collect_system_metrics(config: AppConfig) -> dict[str, Any]:
    proc = psutil.Process(os.getpid())
    mem_info = proc.memory_info()
    vm = psutil.virtual_memory()
    disk = shutil.disk_usage(config.data_dir if config.data_dir.exists() else Path("."))
    tmp_count, tmp_bytes = await asyncio.to_thread(get_temp_audio_bytes, config.tmp_audio_dir)
    filevault = await asyncio.to_thread(check_filevault_status)

    return {
        "architecture": platform.machine(),
        "macos_version": platform.mac_ver()[0] or platform.platform(),
        "process_rss_mb": round(mem_info.rss / (1024 * 1024), 1),
        "process_cpu_percent": round(proc.cpu_percent(interval=None), 1),
        "system_memory_used_gb": round(vm.used / (1024**3), 2),
        "system_memory_total_gb": round(vm.total / (1024**3), 2),
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "temp_audio_files": tmp_count,
        "temp_audio_kb": round(tmp_bytes / 1024, 1),
        "storage_locations": {
            "database_path": str(config.db_path),
            "temp_audio_dir": str(config.tmp_audio_dir),
        },
        "filevault_status": filevault,
        "telemetry_disabled": True,
    }
