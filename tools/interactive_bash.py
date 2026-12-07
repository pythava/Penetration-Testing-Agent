import os
import pty
import select
import subprocess
import time

SESSIONS = {}

def start_shell(session_id):
    if session_id in SESSIONS:
        close_shell(session_id)

    master_fd, slave_fd = pty.openpty()
    proc = subprocess.Popen(
        ["/bin/bash"],
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        start_new_session=True,
    )
    os.close(slave_fd)
    SESSIONS[session_id] = {"proc": proc, "master_fd": master_fd}

def status_shell(session_id):
    sess = SESSIONS.get(session_id)
    if not sess:
        return False

    proc = sess.get("proc")
    fd = sess.get("master_fd")

    if proc is None or proc.poll() is not None:
        return False

    if not isinstance(fd, int) or fd < 0:
        return False

    try:
        os.fstat(fd)
    except OSError:
        return False

    return True

def send_stdin(session_id, text):
    fd = SESSIONS[session_id]["master_fd"]
    os.write(fd,(text + "\n").encode())

def recv_stdout(session_id, initial_timeout=10.0, idle_timeout=2.0):
    fd = SESSIONS[session_id]["master_fd"]
    out = ""
    has_received = False

    deadline = time.monotonic() + initial_timeout

    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break

        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            break

        try:
            data = os.read(fd, 4096)
            if not data:
                break
            out += data.decode(errors="replace")
            has_received = True
            deadline = time.monotonic() + idle_timeout
        except OSError:
            break

    return out

def close_shell(session_id):
    sess = SESSIONS.pop(session_id, None)
    if not sess:
        return

    proc = sess["proc"]
    fd = sess["master_fd"]

    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    try:
        os.close(fd)
    except OSError:
        pass
    