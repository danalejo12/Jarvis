import subprocess
import os

python_path = os.path.join(".venv", "Scripts", "python.exe")
print(f"Ejecutando main.py de manera asíncrona/independiente con: {python_path}")
# Usamos Popen para iniciar la aplicación sin bloquear la ejecución del agente
process = subprocess.Popen([python_path, "main.py"])
print(f"Proceso iniciado con PID: {process.pid}")
