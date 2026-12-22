"""Read-only resource checks without importing torch/model weights."""
from __future__ import annotations

import shutil
import subprocess
import threading
import time
from pathlib import Path

import psutil


class ResourceMonitor:
    """Cooperative samples of this process and the dedicated GPU, not quotas."""

    def __init__(self) -> None:
        self.samples: list[dict] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self.started = time.monotonic()

    def __enter__(self) -> "ResourceMonitor":
        self._thread.start()
        return self

    def _run(self) -> None:
        process = psutil.Process()
        while not self._stop.is_set():
            row = {"elapsed_seconds": time.monotonic() - self.started, "process_rss_bytes": process.memory_info().rss,
                   "system_ram_available_bytes": psutil.virtual_memory().available}
            try:
                result = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.free,utilization.gpu",
                                         "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3, check=True)
                used, free, utilization = [int(v.strip()) for v in result.stdout.splitlines()[0].split(",")]
                row.update(gpu_used_mib=used, gpu_free_mib=free, gpu_utilization_percent=utilization)
            except (OSError, subprocess.SubprocessError, ValueError, IndexError):
                pass
            self.samples.append(row)
            self._stop.wait(0.5)

    def summary(self) -> dict:
        rows = self.samples
        return {"samples": len(rows), "sampling_seconds": 0.5,
                "process_peak_rss_bytes": max((r["process_rss_bytes"] for r in rows), default=0),
                "system_min_available_bytes": min((r["system_ram_available_bytes"] for r in rows), default=0),
                "gpu_peak_used_mib": max((r.get("gpu_used_mib", 0) for r in rows), default=0),
                "gpu_peak_utilization_percent": max((r.get("gpu_utilization_percent", 0) for r in rows), default=0),
                "gpu_measurement_scope": "whole dedicated GPU; may include other applications"}

    def __exit__(self, *_args) -> None:
        self._stop.set()
        self._thread.join(timeout=4)


def resource_report(output: Path, config: dict) -> dict:
    ram = psutil.virtual_memory()
    disk = shutil.disk_usage(output.resolve())
    gpu = None
    try:
        result = subprocess.run(["nvidia-smi", "--query-gpu=memory.total,memory.free", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=8, check=True)
        total, free = [int(v.strip()) / 1024 for v in result.stdout.splitlines()[0].split(",")]
        gpu = {"dedicated_total_gib": total, "dedicated_free_gib": free}
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    reasons = []
    if ram.available / 2**30 < config["min_ram_free_gib"]:
        reasons.append("RAM disponible insuficiente")
    if disk.free / 2**30 < config["min_disk_free_gib"]:
        reasons.append("Disco libre insuficiente")
    if config["device"] == "cuda" and (gpu is None or gpu["dedicated_free_gib"] < config["min_vram_free_gib"]):
        reasons.append("VRAM dedicada disponible insuficiente")
    return {"ram_total_gib": ram.total / 2**30, "ram_available_gib": ram.available / 2**30,
            "disk_free_gib": disk.free / 2**30, "gpu": gpu, "permitted": not reasons, "reasons": reasons}
