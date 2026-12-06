import queue
import threading
from flask import Flask, jsonify, request
import requests

SERVER_OUTPUT_API = "http://127.0.0.1:5000/api/output"
SERVER_AGENT_CONFIG_API = "http://127.0.0.1:5000/api/agents/config"
CLIENT_HOST = "0.0.0.0"
CLIENT_PORT = 5001

AGENT_SLOTS = ("planner", "persona", "memory")


def get_agent_config(kind: str) -> dict:
    """planner/persona/memory 에 지금 배정된 모델 설정을 서버(웹 UI의 LLM/Agent 탭에서
    등록·지정한 값)에서 받아온다. 예전처럼 config.py의 고정값을 import하는 대신,
    항상 서버에 물어봐서 base_url / api_key / model_name 을 가져오는 방식이라
    UI에서 모델을 바꾸면 재시작 없이 바로 반영된다.

    반환값 예: {"base_url": "...", "api_key": "...", "model_name": "...", "model_id": "..."}
    실패하거나 아직 배정된 모델이 없으면 빈 문자열들로 채워서 반환한다.
    """
    if kind not in AGENT_SLOTS:
        raise ValueError(f"kind must be one of {AGENT_SLOTS}, got {kind!r}")
    empty = {"model_id": None, "base_url": "", "api_key": "", "model_name": ""}
    try:
        res = requests.get(SERVER_AGENT_CONFIG_API, timeout=5)
        res.raise_for_status()
        data = res.json() or {}
        return data.get(kind) or empty
    except requests.RequestException as e:
        print(f"[client_test] get_agent_config({kind!r}) 실패: {e}")
        return empty


def get_all_agent_configs() -> dict:
    """세 에이전트(planner, persona, memory) 설정을 한 번에 받아온다."""
    try:
        res = requests.get(SERVER_AGENT_CONFIG_API, timeout=5)
        res.raise_for_status()
        return res.json() or {}
    except requests.RequestException as e:
        print(f"[client_test] get_all_agent_configs 실패: {e}")
        return {}


def build_llm_client(kind: str):
    """planner/persona/memory 호출부에서 바로 쓸 수 있는 OpenAI 호환 클라이언트를 만들어 준다.

    사용 예:
        client, model_name = build_llm_client("planner")
        resp = client.chat.completions.create(model=model_name, messages=[...])
    """
    from openai import OpenAI  # 여기서만 import (openai 패키지 미설치 환경 고려)

    cfg = get_agent_config(kind)
    if not cfg.get("base_url") or not cfg.get("model_name"):
        raise RuntimeError(
            f"'{kind}' 에이전트에 배정된 모델이 없습니다. "
            f"웹 UI의 Agent 탭에서 모델을 지정해 주세요."
        )
    client = OpenAI(base_url=cfg["base_url"], api_key=cfg.get("api_key") or "EMPTY")
    return client, cfg["model_name"]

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
        host=CLIENT_HOST, port=CLIENT_PORT, debug=False, use_reloader=False, threaded=True
    ),
    daemon=True,
).start()