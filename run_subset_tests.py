import subprocess
import sys

if __name__ == "__main__":
    # Vamos a probar ejecutando los tests en grupos pequeños para aislar cuáles fallan exactamente
    tests = [
        "tests/test_jarvis_core.py",
        "tests/test_config.py",
        "tests/test_database.py",
        "tests/test_agent_runtime.py",
        "tests/test_tool_registry.py",
        "tests/test_tool_router.py",
        "tests/test_planner.py",
    ]
    
    for t in tests:
        print(f"\n==================== EJECUTANDO: {t} ====================")
        res = subprocess.run([sys.executable, "-m", "pytest", t, "-v", "--tb=short"])
        if res.returncode != 0:
            print(f"--> FALLÓ: {t} (código {res.returncode})")
        else:
            print(f"--> ÉXITO: {t}")
