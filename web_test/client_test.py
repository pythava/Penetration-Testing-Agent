import queue
import threading
from flask import Flask, jsonify, request
import requests

SERVER_OUTPUT_API = "http://127.0.0.1:5000/api/output"
CLIENT_HOST = "0.0.0.0"
CLIENT_PORT = 5001

_input_queue = queue.Queue()
_client_app = Flask(__name__)


# 웹에서 보낸 입력을 API로 수신
@_client_app.route("/api/input", methods=["POST"])
def api_input():
    data = request.get_json(silent=True) or {}
    msg = (data.get("message") or "").strip()
    if msg:
        _input_queue.put(msg)
    return jsonify({"ok": True})


def read_input() -> str:
    return _input_queue.get()


AGENT_KINDS = ("reason", "tool", "respond")


def put_agent_bot(text: str, kind: str = "respond"):
    if kind not in AGENT_KINDS:
        raise ValueError(f"kind must be one of {AGENT_KINDS}, got {kind!r}")
    requests.post(
        SERVER_OUTPUT_API, json={"text": text, "kind": kind}, timeout=5
    )


threading.Thread(
    target=lambda: _client_app.run(
        host=CLIENT_HOST, port=CLIENT_PORT, debug=False, use_reloader=False
    ),
    daemon=True,
).start()