import subprocess
import sys

def main():
    result = subprocess.run([sys.executable, "-m", "pytest"], capture_output=True, text=True)
    print("STDOUT:")
    print(result.stdout)
    print("STDERR:")
    print(result.stderr)
    print("EXIT CODE:", result.returncode)

if __name__ == "__main__":
    main()
