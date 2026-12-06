from agent import planner
import subprocess
import sys
import time

scripts = ["./web_test/client_test.py", "./web_test/server_test.py"]
procs = []

for script in scripts:
    log_file = open(f"{script}.log", "a", encoding="utf-8")
    p = subprocess.Popen(
        [sys.executable, script],
        stdout=log_file,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    procs.append((script, p, log_file))
    time.sleep(1)

print("웹서버 백그라운드 실행 완료")
for script, p, _ in procs:
    print(f"  - {script} (PID: {p.pid})")

planner.main()
    