import subprocess
import sys

def run_pytest():
    result = subprocess.run([sys.executable, "-m", "pytest", "tests/test_adversarial_evidence.py", "-s"], capture_output=True, text=True)
    print("STDOUT:\n", result.stdout)
    print("STDERR:\n", result.stderr)
    print("EXIT CODE:", result.returncode)

if __name__ == "__main__":
    run_pytest()
