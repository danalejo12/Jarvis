import os
import subprocess
import sys
import shutil

SANDBOX_DIR = "level3_sandbox"

def run_cmd(cmd, cwd=None):
    print(f"\n[EJECUTANDO] {' '.join(cmd)} (en {cwd or 'actual'})")
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    print(f"Salida:\n{res.stdout}")
    if res.stderr:
        print(f"Errores:\n{res.stderr}")
    return res.returncode == 0, res.stdout, res.stderr

print("=== FASE 1: Inicialización del Sandbox ===")
if os.path.exists(SANDBOX_DIR):
    shutil.rmtree(SANDBOX_DIR)
os.makedirs(SANDBOX_DIR)
os.makedirs(os.path.join(SANDBOX_DIR, "tests"))

print("Sandbox creado en:", SANDBOX_DIR)
