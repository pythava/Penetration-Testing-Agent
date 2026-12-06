import subprocess
import sys
import time
from typing import Any

def run_python(code: str, timeout: int = 30, python_executable: str = sys.executable):
    start = time.perf_counter()
    try:
        completed = subprocess.run(
            [python_executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "ok": completed.returncode == 0,
            "returncode": completed.returncode,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
            "timed_out": False,
            "elapsed_sec": round(time.perf_counter() - start, 3),
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "ok": False,
            "returncode": None,
            "stdout": exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""),
            "stderr": exc.sterr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or ""),
            "timed_out": True,
            "elapsed_sec": round(time.perf_counter() - start, 3),
        }