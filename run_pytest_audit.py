import subprocess
import json
import time

# List of test files
tests = [
    "tests/test_evidence_architecture.py",
    "tests/test_evidence_architecture_comprehensive.py",
    "tests/test_adversarial_evidence.py"
]

results = []

for t in tests:
    print(f"Ejecutando {t}...")
    start_time = time.time()
    cmd = ["pytest", t]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    duration = time.time() - start_time
    results.append({
        "comando": " ".join(cmd),
        "exit_code": proc.returncode,
        "duracion_seg": round(duration, 2),
        "stdout": proc.stdout,
        "stderr": proc.stderr
    })

with open("audit_pytest_results.json", "w", encoding="utf-8") as f:
    json.dump(results, f, ensure_ascii=False, indent=2)

print("Auditoría de pytest completada. Resultados guardados en audit_pytest_results.json.")
