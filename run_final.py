import subprocess
import sys

res = subprocess.run([sys.executable, "execute_task.py"], capture_output=True, text=True)
print("STDOUT:\n", res.stdout)
print("STDERR:\n", res.stderr)
print("EXIT CODE:", res.returncode)
