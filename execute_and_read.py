import subprocess
import json

cmd = ["python", "run_pytest_audit.py"]
proc = subprocess.run(cmd, capture_output=True, text=True)
print("STDOUT:", proc.stdout)
print("STDERR:", proc.stderr)
print("EXIT CODE:", proc.returncode)

try:
    with open("audit_pytest_results.json", "r", encoding="utf-8") as f:
        data = json.load(f)
        for res in data:
            print("="*40)
            print(f"Comando: {res['comando']}")
            print(f"Exit Code: {res['exit_code']}")
            print(f"Duración: {res['duracion_seg']}s")
            print("STDOUT parcial:\n", res['stdout'][-500:])
            if res['stderr']:
                print("STDERR parcial:\n", res['stderr'][-500:])
except Exception as e:
    print("Error leyendo JSON:", e)
