import subprocess
import sys

def run_tests():
    print("=== EJECUTANDO TESTS DE EVIDENCIA Y ARQUITECTURA (Level 4.8) ===")
    result = subprocess.run([sys.executable, "-m", "pytest", "tests/test_evidence_architecture.py", "tests/test_evidence_architecture_comprehensive.py", "-v"], capture_output=True, text=True)
    print(result.stdout)
    if result.stderr:
        print("STDERR:", result.stderr)
    sys.exit(result.returncode)

if __name__ == "__main__":
    run_tests()
