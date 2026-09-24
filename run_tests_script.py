import subprocess
import sys

def run_tests():
    result = subprocess.run([sys.executable, "-m", "pytest"], capture_output=True, text=True)
    print("STDOUT:")
    print(result.stdout)
    print("STDERR:")
    print(result.stderr)
    return result.returncode

if __name__ == "__main__":
    sys.exit(run_tests())
