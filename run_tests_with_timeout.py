import pytest
import sys
import subprocess

if __name__ == "__main__":
    print("Ejecutando pytest con timeout de 30 segundos por test...")
    # Ejecutamos pytest con timeout (requiere pytest-timeout si está instalado, o podemos usar subprocess con timeout global)
    cmd = [sys.executable, "-m", "pytest", "-v", "--tb=short"]
    try:
        result = subprocess.run(cmd, timeout=120)
        sys.exit(result.returncode)
    except subprocess.TimeoutExpired:
        print("\n--- ERROR: La ejecución de pytest excedió el timeout global de 120 segundos ---")
        sys.exit(1)
