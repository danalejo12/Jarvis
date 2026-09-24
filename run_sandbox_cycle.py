import subprocess
import sys
import os

def run():
    print("=== EJECUTANDO CICLO COMPLETO DE SANDBOX ===")
    
    # 1. Init sandbox
    subprocess.run([sys.executable, "init_sandbox.py"], check=True)
    subprocess.run([sys.executable, "generate_app.py"], check=True)
    subprocess.run([sys.executable, "generate_tests.py"], check=True)

    sandbox_dir = "level3_sandbox"
    venv_dir = os.path.join(sandbox_dir, ".venv")

    # 2. Crear venv dentro del sandbox
    print("\n--- Creando Entorno Virtual ---")
    subprocess.run([sys.executable, "-m", "venv", venv_dir], check=True)

    # Determinar pip path
    if os.name == 'nt':
        pip_path = os.path.join(venv_dir, "Scripts", "pip")
        pytest_path = os.path.join(venv_dir, "Scripts", "pytest")
    else:
        pip_path = os.path.join(venv_dir, "bin", "pip")
        pytest_path = os.path.join(venv_dir, "bin", "pytest")

    # 3. Instalar dependencias
    print("\n--- Instalando Dependencias ---")
    subprocess.run([pip_path, "install", "--upgrade", "pip"], check=True)
    subprocess.run([pip_path, "install", "-r", os.path.join(sandbox_dir, "requirements.txt")], check=True)

    # 4. Ejecutar tests
    print("\n--- Ejecutando Tests con Pytest ---")
    res = subprocess.run([pytest_path, sandbox_dir], capture_output=True, text=True)
    print(res.stdout)
    if res.stderr:
        print(res.stderr)

    if res.returncode == 0:
        print("\n[ÉXITO] Todos los tests pasaron correctamente.")
    else:
        print("\n[FALLO] Algunos tests fallaron.")
        sys.exit(1)

if __name__ == "__main__":
    run()
