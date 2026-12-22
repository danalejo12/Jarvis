"""Standalone CUDA diagnostic, with real device computation and finite gradients."""
from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import psutil


def diagnose() -> dict:
    report = {"python": sys.version, "executable": sys.executable, "platform": platform.platform(),
              "ram_available_gib": psutil.virtual_memory().available / 2**30,
              "CUDA_VISIBLE_DEVICES": os.getenv("CUDA_VISIBLE_DEVICES")}
    try:
        result = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.free,compute_cap",
                                 "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=8, check=True)
        report["nvidia_smi"] = result.stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        report["driver_error"] = type(exc).__name__
    try:
        import torch
        report.update(torch=torch.__version__, torch_cuda_build=torch.version.cuda, cuda_available=torch.cuda.is_available())
        if torch.cuda.is_available():
            report.update(device_name=torch.cuda.get_device_name(0), capability=list(torch.cuda.get_device_capability(0)),
                          bf16_supported=torch.cuda.is_bf16_supported(), architectures=torch.cuda.get_arch_list())
            torch.manual_seed(42)
            started = time.perf_counter()
            x = torch.randn(128, 128, device="cuda", requires_grad=True)
            loss = (x @ x.T).square().mean()
            loss.backward()
            torch.cuda.synchronize()
            report.update(real_cuda_backward_passed=bool(torch.isfinite(loss) and torch.isfinite(x.grad).all()),
                          tensor_device=str(x.device), probe_seconds=time.perf_counter() - started,
                          cuda_peak_allocated_bytes=torch.cuda.max_memory_allocated(),
                          cuda_peak_reserved_bytes=torch.cuda.max_memory_reserved())
    except Exception as exc:
        report.update(probe_error=type(exc).__name__, probe_message=str(exc)[:600])
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--enable-gpu", action="store_true", help="Habilita solo GPU 0 en este proceso, no en el sistema")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    inherited_visibility = os.getenv("CUDA_VISIBLE_DEVICES")
    if args.enable_gpu:
        os.environ["CUDA_VISIBLE_DEVICES"] = "0"
    report = diagnose()
    report["inherited_CUDA_VISIBLE_DEVICES"] = inherited_visibility
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
