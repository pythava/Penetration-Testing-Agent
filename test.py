import subprocess
import sys
import time
from typing import Any


def run_python(
    code: str,
    timeout: float = 10.0,
    python_executable: str = sys.executable,
) -> dict[str, Any]:
    """문자열로 받은 파이썬 코드를 별도 프로세스에서 실행하고 결과를 반환합니다."""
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
            "stderr": exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or ""),
            "timed_out": True,
            "elapsed_sec": round(time.perf_counter() - start, 3),
        }


# if문과 반복문이 들어간 한 줄 문자열 예시
one_line_code = "import time\nfor i in range(3):\n\tprint(f'step {i}')\n\ttime.sleep(0.5)"

res = run_python(one_line_code)
print(res)