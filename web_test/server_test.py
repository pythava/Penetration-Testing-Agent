import json
import threading
from flask import Flask, jsonify, render_template_string, request
from flask_sock import Sock
import requests

app = Flask(__name__)
sock = Sock(app)

CLIENT_INPUT_API = "http://127.0.0.1:5001/api/input"

AGENT_KINDS = ("reason", "tool", "respond")

chat_history = []
memories = ["초기 메모리 항목"]

# 접속 중인 브라우저 WebSocket 클라이언트 목록
ws_clients = set()
ws_lock = threading.Lock()


def broadcast_chat(entry: dict):
  payload = json.dumps({"type": "chat", "message": entry}, ensure_ascii=False)
  dead = []
  with ws_lock:
    for ws in ws_clients:
      try:
        ws.send(payload)
      except Exception:
        dead.append(ws)
    for ws in dead:
      ws_clients.discard(ws)


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
    <meta charset="UTF-8">
    <title>Chat & Memory</title>
</head>
<body>
    <div>
        <button type="button" onclick="showTab('chat')">chat</button>
        <button type="button" onclick="showTab('memory')">memory</button>
    </div>
    <hr>

    <div id="chat-view">
        <textarea id="chat-box" rows="20" cols="80" readonly></textarea>
        <br><br>
        <input type="text" id="chat-input" size="65" placeholder="메시지 입력" onkeydown="handleChatKey(event)">
        <button type="button" onclick="sendChat()">전송</button>
    </div>

    <div id="memory-view" hidden>
        <ul id="memory-list"></ul>
        <input type="text" id="memory-input" size="65" placeholder="메모리 추가" onkeydown="handleMemoryKey(event)">
        <button type="button" onclick="addMemory()">추가</button>
    </div>

    <script>
        let ws = null;

        function entryLabel(entry) {
            // Bot 메시지는 kind(reason/tool/respond)를 라벨로, User는 그대로
            if (entry.sender === 'Bot') return entry.kind || 'respond';
            return entry.sender;
        }

        function formatEntry(entry) {
            return '[' + entryLabel(entry) + '] ' + entry.text;
        }

        function appendEntryToBox(entry) {
            const box = document.getElementById('chat-box');
            const line = formatEntry(entry);
            box.value = box.value ? (box.value + '\n' + line) : line;
            box.scrollTop = box.scrollHeight;
        }

        function connectSocket() {
            const proto = (location.protocol === 'https:') ? 'wss:' : 'ws:';
            ws = new WebSocket(proto + '//' + location.host + '/ws');

            ws.onmessage = function(event) {
                const data = JSON.parse(event.data);
                if (data.type === 'history') {
                    const box = document.getElementById('chat-box');
                    box.value = data.messages.map(formatEntry).join('\n');
                    box.scrollTop = box.scrollHeight;
                } else if (data.type === 'chat') {
                    appendEntryToBox(data.message);
                }
            };

            ws.onclose = function() {
                setTimeout(connectSocket, 1000);
            };
        }

        function handleChatKey(e) {
            if (e.key === 'Enter' && !e.isComposing) {
                e.preventDefault();
                sendChat();
            }
        }

        function handleMemoryKey(e) {
            if (e.key === 'Enter' && !e.isComposing) {
                e.preventDefault();
                addMemory();
            }
        }

        function showTab(tab) {
            document.getElementById('chat-view').hidden = (tab !== 'chat');
            document.getElementById('memory-view').hidden = (tab !== 'memory');
            if (tab === 'memory') loadMemory();
        }

        async function sendChat() {
            const input = document.getElementById('chat-input');
            const message = input.value.trim();
            if (!message) return;
            input.value = '';
            try {
                await fetch('/api/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ message: message })
                });
            } catch (err) {
                console.error('sendChat error:', err);
            }
        }

        async function loadMemory() {
            try {
                const res = await fetch('/api/memory');
                const data = await res.json();
                const list = document.getElementById('memory-list');
                list.innerHTML = '';
                data.forEach(function(item, idx) {
                    const li = document.createElement('li');
                    li.textContent = item + ' ';
                    const btn = document.createElement('button');
                    btn.type = 'button';
                    btn.textContent = '삭제';
                    btn.onclick = function() { deleteMemory(idx); };
                    li.appendChild(btn);
                    list.appendChild(li);
                });
            } catch (err) {
                console.error('loadMemory error:', err);
            }
        }

        async function addMemory() {
            const input = document.getElementById('memory-input');
            const item = input.value.trim();
            if (!item) return;
            input.value = '';
            try {
                await fetch('/api/memory', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ item: item })
                });
                await loadMemory();
            } catch (err) {
                console.error('addMemory error:', err);
            }
        }

        async function deleteMemory(index) {
            try {
                await fetch('/api/memory', {
                    method: 'DELETE',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ index: index })
                });
                await loadMemory();
            } catch (err) {
                console.error('deleteMemory error:', err);
            }
        }

        connectSocket();
    </script>
</body>
</html>
"""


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
    while True:
      msg = ws.receive()
      if msg is None:
        break
  finally:
    with ws_lock:
      ws_clients.discard(ws)


@app.route("/")
def index():
  return render_template_string(HTML_PAGE)


def _forward_to_client(msg: str):
  try:
    requests.post(CLIENT_INPUT_API, json={"message": msg}, timeout=3)
  except requests.RequestException:
    pass


@app.route("/api/chat", methods=["POST"])
def api_chat():
  msg = ((request.get_json(silent=True) or {}).get("message") or "").strip()
  if msg:
    entry = {"sender": "User", "text": msg}
    chat_history.append(entry)
    broadcast_chat(entry)
    # 클라이언트 전달은 백그라운드로 처리 (응답 지연이 UI에 영향 없도록)
    threading.Thread(target=_forward_to_client, args=(msg,), daemon=True).start()
  return jsonify({"ok": True})


@app.route("/api/output", methods=["POST"])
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


@app.route("/api/memory", methods=["GET", "POST", "DELETE"])
def api_memory():
  if request.method == "POST":
    item = ((request.get_json(silent=True) or {}).get("item") or "").strip()
    if item:
      memories.append(item)
  elif request.method == "DELETE":
    idx = (request.get_json(silent=True) or {}).get("index")
    if isinstance(idx, int) and 0 <= idx < len(memories):
      memories.pop(idx)
  return jsonify(memories)


if __name__ == "__main__":
  app.run(host="0.0.0.0", port=5000, debug=False)