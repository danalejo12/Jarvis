import subprocess
import sys
import os

python_path = os.path.join(".venv", "Scripts", "python.exe")
if not os.path.exists(python_path):
    python_path = sys.executable

print(f"Ejecutando main.py con: {python_path}")
result = subprocess.run([python_path, "main.py"], capture_output=True, text=True)
print("STDOUT:", result.stdout)
print("STDERR:", result.stderr)
print("Código de salida:", result.returncode)
