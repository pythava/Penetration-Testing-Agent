import base64
import functools
import os
import queue
import threading
import uuid
from datetime import datetime
from flask import Flask, jsonify, request
import requests

SERVER_OUTPUT_API = "http://127.0.0.1:5000/api/output"
SERVER_AGENT_CONFIG_API = "http://127.0.0.1:5000/api/agents/config"
CLIENT_HOST = "0.0.0.0"
CLIENT_PORT = 5001
MAX_UPLOAD_BYTES = 15 * 1024 * 1024

AGENT_SLOTS = ("planner", "persona", "memory")

_LOCAL_ADDRS = ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def require_local(view_func):
    # /api/input은 server_test.py가 127.0.0.1로만 호출하는 내부 전용 통로다.
    # 브라우저는 이 경로를 전혀 쓰지 않으니, 외부에서 직접 때리는 요청은 차단한다.
    @functools.wraps(view_func)
    def wrapper(*args, **kwargs):
        if request.remote_addr not in _LOCAL_ADDRS:
            return jsonify({"ok": False, "error": "localhost에서만 호출할 수 있습니다."}), 403
        return view_func(*args, **kwargs)
    return wrapper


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
# base64로 부풀려진 업로드 파일(최대 MAX_UPLOAD_BYTES)까지 받을 수 있도록 여유있게 잡음
_client_app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024


def _safe_filename(name: str) -> str:
    # 디렉토리 구분자를 전부 날려서 경로 조작(../../etc/passwd 등)을 막는다.
    # 한글 파일명을 그대로 살리기 위해 werkzeug의 secure_filename(ASCII로 변환)은 쓰지 않는다.
    name = os.path.basename((name or "").strip()).replace("\x00", "")
    return name or "upload.bin"


# server_test.py가 /api/chat으로 받은 유저 입력을 내부적으로 전달해주는 통로.
# 브라우저가 직접 호출하는 경로가 아니므로 localhost 전용으로 막는다.
@_client_app.route("/api/input", methods=["POST"])
@require_local
def api_input():
    data = request.get_json(silent=True) or {}
    msg = (data.get("message") or "").strip()

    file_info = None
    file_data = data.get("file")
    if isinstance(file_data, dict):
        filename = _safe_filename(file_data.get("filename"))
        data_b64 = file_data.get("data_b64") or ""
        try:
            raw = base64.b64decode(data_b64, validate=False)
        except Exception:
            raw = b""
        if raw and len(raw) <= MAX_UPLOAD_BYTES:
            file_info = {"filename": filename, "data": raw}

    if msg or file_info:
        _input_queue.put({"message": msg, "file": file_info})
    return jsonify({"ok": True})


def read_input(save_dir=None) -> str:
    """큐에서 다음 유저 입력을 꺼낸다.

    이번 입력에 첨부 파일이 있었으면 반환 문자열 끝에
    "[Upload File : {파일명}]"을 붙인다. save_dir을 넘기면 그 디렉토리 밑에
    (디렉토리가 없으면 만들어서) 실제로 파일을 저장하고, 이때 마커에 들어가는
    이름은 웹 화면에 보이는 원본 이름이 아니라 "실제로 디스크에 저장된 파일명"
    (타임스탬프+uuid 접두사가 붙은 이름)이다 — planner/persona가 bash 같은 툴로
    이 파일을 열어볼 때 가리킬 이름이 정확해야 하기 때문. 웹 채팅창에는 이 접두사
    없이 원본 파일명 그대로 보인다(그쪽은 server_test.py가 별도로 저장하는 값).
    save_dir을 안 넘기면 파일은 저장하지 않고 원본 이름으로 "첨부가 있었다"는
    표시만 남는다.
    """
    item = _input_queue.get()
    message = item["message"]
    file_info = item.get("file")

    if file_info:
        marker_name = file_info["filename"]
        if save_dir:
            try:
                os.makedirs(save_dir, exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S") + f"_{uuid.uuid4().hex[:6]}"
                stored_name = f"{stamp}_{file_info['filename']}"
                with open(os.path.join(save_dir, stored_name), "wb") as f:
                    f.write(file_info["data"])
                marker_name = stored_name
            except OSError as e:
                print(f"[client_test] 파일 저장 실패: {e}")
        message = f"{message} [Upload File : {marker_name}]".strip()

    return message


AGENT_KINDS = ("reason", "tool", "respond", "memory", "persona")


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