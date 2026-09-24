import subprocess
import sys

print("Iniciando ejecución del ciclo de desarrollo autónomo...")
res = subprocess.run([sys.executable, "run_sandbox_cycle.py"], capture_output=True, text=True)
print(res.stdout)
if res.stderr:
    print("STDERR:", res.stderr)
sys.exit(res.returncode)
