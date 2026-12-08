import functools
import json
import os
import threading
import uuid
from flask import Flask, jsonify, render_template, request
from flask_sock import Sock
import requests

app = Flask(__name__)
sock = Sock(app)
# base64로 부풀려진 업로드 파일(최대 MAX_UPLOAD_BYTES)까지 받을 수 있도록 여유있게 잡음
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024

CLIENT_INPUT_API = "http://127.0.0.1:5001/api/input"
MAX_UPLOAD_BYTES = 15 * 1024 * 1024

_LOCAL_ADDRS = ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def require_local(view_func):
  # agent 프로세스(planner/persona/memory)가 127.0.0.1로만 호출하는 내부 전용
  # 엔드포인트에 붙인다. 브라우저/외부 네트워크에서 직접 때리는 요청은 차단한다.
  @functools.wraps(view_func)
  def wrapper(*args, **kwargs):
    if request.remote_addr not in _LOCAL_ADDRS:
      return jsonify({"ok": False, "error": "localhost에서만 호출할 수 있습니다."}), 403
    return view_func(*args, **kwargs)
  return wrapper

AGENT_KINDS = ("reason", "tool", "respond", "memory", "persona")
AGENT_SLOTS = ("planner", "persona", "memory")

chat_history = []
# main: Main_mem의 branches ({"Goal": {"0": "...", ...}, ...})
# sub: Goal id별로 붙어있는 persona의 sub_mem branches ({"0": {"researcher": {...}}, ...})
memory_state = {"main": {}, "sub": {}}
# persona를 여러 개 동시에 띄우면 /api/memory로 sync() 요청이 거의 동시에 들어올 수 있어서,
# memory_state에 대한 모든 읽기/수정은 반드시 이 lock 안에서만 해야 한다.
memory_lock = threading.Lock()

# ---------------------------------------------------------------------------
# LLM 모델 등록 / 에이전트(planner, persona, memory) 모델 배정
# 예전에는 config.py에 하드코딩했던 값들을 여기서 관리하고 llm_config.json에
# 영구 저장한다. client_test.py 쪽은 /api/agents/config 를 호출해서 가져간다.
# ---------------------------------------------------------------------------
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "llm_config.json")
config_lock = threading.Lock()

def _default_state():
  # 기본으로 미리 등록되는 모델/배정 없음. LLM 탭에서 직접 등록하고
  # Agent 탭에서 직접 배정해야 한다.
  return {
      "models": {},
      "agents": {slot: None for slot in AGENT_SLOTS},
  }


def load_config():
  if os.path.exists(CONFIG_FILE):
    try:
      with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
      if isinstance(data, dict) and "models" in data and "agents" in data:
        return data
    except Exception:
      pass
  return _default_state()


def save_config():
  with config_lock:
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
      json.dump({"models": models, "agents": agent_config}, f, ensure_ascii=False, indent=2)


_state = load_config()
models = _state["models"]        # model_id -> {id, name, base_url, api_key, model_name}
agent_config = _state["agents"]  # "planner"/"persona"/"memory" -> model_id | None
for _slot in AGENT_SLOTS:
  agent_config.setdefault(_slot, None)

if not os.path.exists(CONFIG_FILE):
  save_config()

# 접속 중인 브라우저 WebSocket 클라이언트 목록
ws_clients = set()
ws_lock = threading.Lock()


def broadcast_chat(entry: dict):
  broadcast_json({"type": "chat", "message": entry})


def broadcast_json(obj: dict):
  payload = json.dumps(obj, ensure_ascii=False)
  dead = []
  with ws_lock:
    for ws in ws_clients:
      try:
        ws.send(payload)
      except Exception:
        dead.append(ws)
    for ws in dead:
      ws_clients.discard(ws)




@sock.route("/ws")
def ws_stream(ws):
  with ws_lock:
    ws_clients.add(ws)
  try:
    # 최초 접속 시 기존 대화 내역 전송
    ws.send(
        json.dumps(
            {"type": "history", "messages": chat_history}, ensure_ascii=False
        )
    )
    with memory_lock:
      memory_snapshot = {"main": memory_state["main"], "sub": memory_state["sub"]}
    ws.send(
        json.dumps(
            {"type": "memory", "main": memory_snapshot["main"], "sub": memory_snapshot["sub"]},
            ensure_ascii=False,
        )
    )
    while True:
      msg = ws.receive()
      if msg is None:
        break
  finally:
    with ws_lock:
      ws_clients.discard(ws)


@app.route("/")
def index():
  return render_template("index.html")


def _forward_to_client(msg: str, file_payload=None):
  payload = {"message": msg}
  if file_payload:
    payload["file"] = file_payload
  try:
    # 파일이 실릴 수 있어서 순수 텍스트보다 넉넉한 timeout
    requests.post(CLIENT_INPUT_API, json=payload, timeout=10)
  except requests.RequestException:
    pass


@app.route("/api/chat", methods=["POST"])
def api_chat():
  data = request.get_json(silent=True) or {}
  msg = (data.get("message") or "").strip()

  file_payload = None
  file_data = data.get("file")
  if isinstance(file_data, dict):
    filename = (file_data.get("filename") or "").strip()
    data_b64 = file_data.get("data_b64") or ""
    if filename and data_b64:
      # 디코딩 전에 base64 길이로 원본 크기를 먼저 추정해서 과도하게 큰 파일을 거절
      if len(data_b64) * 3 / 4 > MAX_UPLOAD_BYTES:
        return jsonify({"ok": False, "error": "파일이 너무 큽니다 (최대 15MB)."}), 400
      file_payload = {"filename": filename, "data_b64": data_b64}

  if msg or file_payload:
    entry = {"sender": "User", "text": msg}
    if file_payload:
      entry["file_name"] = file_payload["filename"]
    chat_history.append(entry)
    broadcast_chat(entry)
    # 클라이언트 전달은 백그라운드로 처리 (응답 지연이 UI에 영향 없도록)
    threading.Thread(
        target=_forward_to_client, args=(msg, file_payload), daemon=True
    ).start()
  return jsonify({"ok": True})


@app.route("/api/output", methods=["POST"])
@require_local
def api_output():
  data = request.get_json(silent=True) or {}
  text = (data.get("text") or "").strip()
  kind = data.get("kind")
  if kind not in AGENT_KINDS:
    kind = "respond"
  if text:
    entry = {"sender": "Bot", "kind": kind, "text": text}
    chat_history.append(entry)
    broadcast_chat(entry)
  return jsonify({"ok": True})


def _deep_merge(dst, src):
  # src의 각 goal_id/persona_name/branch/id 경로만 dst에 겹쳐 쓴다.
  # sub는 여러 persona의 Memory 인스턴스가 각자 자기 조각만 보내므로,
  # 통째로 교체하면 방금 전에 다른 persona가 보낸 조각이 날아간다.
  for k, v in src.items():
    if isinstance(v, dict) and isinstance(dst.get(k), dict):
      _deep_merge(dst[k], v)
    else:
      dst[k] = v


@app.route("/api/memory", methods=["GET", "POST"])
def api_memory():
  # body: {"main": {branch: {id: value}}, "sub": {goal_id: {persona: {branch: {id: value}}}}}
  # memory.py의 Memory.sync()가 이 모양 그대로 보낸다. main은 main_mem 하나가
  # 항상 자기 branches 전체를 보내므로 그대로 교체해도 되지만, sub는 persona별로
  # 쪼개져서 들어오므로 반드시 merge해야 다른 goal/persona의 기존 데이터가 안 지워진다.
  if request.method == "POST":
    # 쓰기(sync)는 persona/memory agent 프로세스가 127.0.0.1로만 호출한다.
    # 읽기(GET)는 브라우저가 Memory 탭을 그릴 때 쓰므로 그대로 열어둔다.
    if request.remote_addr not in _LOCAL_ADDRS:
      return jsonify({"ok": False, "error": "localhost에서만 호출할 수 있습니다."}), 403
    data = request.get_json(silent=True) or {}
    main_branches = data.get("main")
    sub_branches = data.get("sub")
    changed = False
    with memory_lock:
      if isinstance(main_branches, dict):
        memory_state["main"] = main_branches
        changed = True
      if isinstance(sub_branches, dict):
        _deep_merge(memory_state["sub"], sub_branches)
        changed = True
      snapshot = {"main": memory_state["main"], "sub": memory_state["sub"]}
    if changed:
      broadcast_json({"type": "memory", "main": snapshot["main"], "sub": snapshot["sub"]})
    return jsonify(snapshot)
  with memory_lock:
    snapshot = {"main": memory_state["main"], "sub": memory_state["sub"]}
  return jsonify(snapshot)


@app.route("/api/models", methods=["GET", "POST"])
def api_models():
  if request.method == "POST":
    data = request.get_json(silent=True) or {}
    base_url = (data.get("base_url") or "").strip()
    api_key = (data.get("api_key") or "").strip()
    model_name = (data.get("model_name") or "").strip()
    name = (data.get("name") or "").strip() or model_name
    if not base_url or not model_name:
      return jsonify({"ok": False, "error": "base_url, model_name은 필수입니다."}), 400
    model_id = uuid.uuid4().hex[:8]
    models[model_id] = {
        "id": model_id,
        "name": name,
        "base_url": base_url,
        "api_key": api_key,
        "model_name": model_name,
    }
    save_config()
    broadcast_json({"type": "models", "models": list(models.values())})
    return jsonify({"ok": True, "model": models[model_id]})
  return jsonify(list(models.values()))


@app.route("/api/models/<model_id>", methods=["DELETE"])
def api_delete_model(model_id):
  if model_id in models:
    del models[model_id]
    changed_agents = False
    for slot in AGENT_SLOTS:
      if agent_config.get(slot) == model_id:
        agent_config[slot] = None
        changed_agents = True
    save_config()
    broadcast_json({"type": "models", "models": list(models.values())})
    if changed_agents:
      broadcast_json({"type": "agents", "agents": agent_config})
  return jsonify({"ok": True})


@app.route("/api/agents", methods=["GET", "POST"])
def api_agents():
  if request.method == "POST":
    data = request.get_json(silent=True) or {}
    for slot in AGENT_SLOTS:
      if slot not in data:
        continue
      val = data.get(slot) or None
      if val is not None and val not in models:
        return jsonify({"ok": False, "error": f"등록되지 않은 모델입니다: {val}"}), 400
      agent_config[slot] = val
    save_config()
    broadcast_json({"type": "agents", "agents": agent_config})
  return jsonify(agent_config)


@app.route("/api/agents/config", methods=["GET"])
@require_local
def api_agents_config():
  """planner/persona/memory 에 실제로 배정된 접속 정보(base_url, api_key, model_name)를
  반환한다. client_test.py 등 외부 프로세스는 config.py를 직접 쓰는 대신 이 API를 호출해서
  현재 설정을 가져가면 된다."""
  resolved = {}
  for slot in AGENT_SLOTS:
    model_id = agent_config.get(slot)
    model = models.get(model_id) if model_id else None
    resolved[slot] = {
        "model_id": model_id,
        "base_url": model["base_url"] if model else "",
        "api_key": model["api_key"] if model else "",
        "model_name": model["model_name"] if model else "",
    }
  return jsonify(resolved)


if __name__ == "__main__":
  app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)