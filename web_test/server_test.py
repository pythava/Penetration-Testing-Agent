import json
import os
import threading
import uuid
from flask import Flask, jsonify, request
from flask_sock import Sock
import requests

app = Flask(__name__)
sock = Sock(app)

CLIENT_INPUT_API = "http://127.0.0.1:5001/api/input"

AGENT_KINDS = ("reason", "tool", "respond")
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


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Chat &amp; Memory</title>
<style>
:root {
  --bg: #f5f6f8;
  --surface: #ffffff;
  --border: #e3e6eb;
  --text: #1f2430;
  --muted: #6b7280;
  --accent: #2f5bea;
  --accent-hover: #2449c4;

  --reason: #64748b;
  --tool: #0f766e;
  --link: #c3c9d3;
  --tree-line: #c7cedb;
}

/* memory branch themes */
.b-goal    { --c: #2f5bea; --soft: #eef2ff; --line: #c7d2fe; }
.b-target  { --c: #15803d; --soft: #ecfdf3; --line: #b7e4c7; }
.b-hint    { --c: #b45309; --soft: #fffbeb; --line: #f5dfa6; }
.b-finding { --c: #7c3aed; --soft: #f5f0ff; --line: #d9c8fb; }
.b-other   { --c: #64748b; --soft: #f1f5f9; --line: #d5dce5; }

* { box-sizing: border-box; }
[hidden] { display: none !important; }
html, body { height: 100%; margin: 0; }
body {
  display: flex;
  flex-direction: row;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Apple SD Gothic Neo", "Noto Sans KR", "Malgun Gothic", sans-serif;
  font-size: 14px;
  color: var(--text);
  background: var(--bg);
}

svg.icon {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
  flex: none;
}
[data-icon] { display: inline-flex; }

/* left sidebar (vertical menu) */
.shell { display: flex; flex-direction: row; flex: 1; min-height: 0; width: 100%; }
.sidebar {
  flex: none;
  width: 180px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 16px 10px;
  background: var(--surface);
  border-right: 1px solid var(--border);
}
.side-tab {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border: 0;
  border-radius: 8px;
  background: none;
  color: var(--muted);
  font: inherit;
  font-weight: 600;
  text-align: left;
  cursor: pointer;
}
.side-tab:hover { color: var(--text); background: #eef0f3; }
.side-tab.active { color: var(--accent); background: #eef2ff; }

.content { flex: 1; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
.view { flex: 1; min-height: 0; display: flex; flex-direction: column; width: 100%; overflow-y: auto; }
.view.narrow { max-width: 860px; margin: 0 auto; width: 100%; }

/* LLM / Agent 설정 패널 */
.panel { padding: 20px 16px; border-bottom: 1px solid var(--border); }
.panel h2 { margin: 0 0 14px; font-size: 15px; }
.hint { margin: -6px 0 14px; color: var(--muted); font-size: 12.5px; }
.form-grid { display: flex; flex-direction: column; gap: 12px; max-width: 420px; }
.form-grid label { display: flex; flex-direction: column; gap: 5px; font-size: 12.5px; color: var(--muted); font-weight: 600; }
.form-grid input, .form-grid select, .agent-row select {
  height: 38px;
  padding: 0 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg);
  color: var(--text);
  font: inherit;
  outline: none;
}
.form-grid input:focus, .form-grid select:focus, .agent-row select:focus {
  border-color: var(--accent); box-shadow: 0 0 0 3px rgba(47, 91, 234, 0.15);
}
.primary-btn {
  align-self: flex-start;
  padding: 9px 18px;
  border: 0;
  border-radius: 8px;
  background: var(--accent);
  color: #fff;
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}
.primary-btn:hover { background: var(--accent-hover); }
.form-error { margin-top: 10px; color: #c0392b; font-size: 12.5px; }
.form-ok { margin-top: 10px; color: #15803d; font-size: 12.5px; font-weight: 600; }

.model-list { display: flex; flex-direction: column; gap: 8px; max-width: 520px; }
.model-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg);
}
.model-title { font-weight: 600; }
.model-sub { color: var(--muted); font-size: 12px; margin-top: 2px; }
.model-del {
  flex: none;
  padding: 6px 12px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--surface);
  color: #c0392b;
  font: inherit;
  cursor: pointer;
}
.model-del:hover { background: #fdeeee; }

.agent-row { display: flex; align-items: center; gap: 12px; max-width: 420px; margin-bottom: 12px; }
.agent-row label { flex: none; width: 70px; font-weight: 600; color: var(--muted); }
.agent-row select { flex: 1; }

/* chat */
.log {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px 16px 8px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.msg { display: flex; flex-direction: column; max-width: 85%; }
.msg.user { align-self: flex-end; align-items: flex-end; }
.msg.respond { align-self: flex-start; }
.msg.fold { align-self: stretch; max-width: 100%; }

.meta {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
  font-size: 12px;
  font-weight: 600;
  color: var(--muted);
}
.bubble {
  padding: 9px 13px;
  border-radius: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}
.user .bubble { background: var(--accent); color: #fff; border-bottom-right-radius: 4px; }
.respond .bubble { background: var(--surface); border: 1px solid var(--border); border-bottom-left-radius: 4px; }

/* tool / reason (collapsible) */
.fold.tool { --kind: var(--tool); }
.fold.reason { --kind: var(--reason); }
.fold-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 6px 6px 12px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-left: 3px solid var(--kind);
  border-radius: 8px;
}
.fold-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
  min-width: 70px;
  line-height: 24px;
  font-size: 12px;
  font-weight: 600;
  color: var(--kind);
}
.fold-text {
  flex: 1;
  min-width: 0;
  line-height: 24px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.fold.open .fold-text {
  white-space: pre-wrap;
  overflow: visible;
  text-overflow: clip;
  word-break: break-word;
}
.fold-toggle {
  flex: none;
  width: 24px;
  height: 24px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  visibility: hidden;
}
.fold.can-toggle .fold-toggle { visibility: visible; }
.fold-toggle:hover { background: #eef0f3; color: var(--text); }
.fold-toggle svg { transition: transform 0.15s; }
.fold.open .fold-toggle svg { transform: rotate(180deg); }

/* composer */
.composer { display: flex; gap: 8px; padding: 12px 16px 16px; }
.composer input {
  flex: 1;
  height: 40px;
  padding: 0 14px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  color: var(--text);
  font: inherit;
  outline: none;
}
.composer input:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(47, 91, 234, 0.15); }
.send {
  width: 40px;
  height: 40px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 10px;
  background: var(--accent);
  color: #fff;
  cursor: pointer;
}
.send:hover { background: var(--accent-hover); }

/* memory */
.legend { display: flex; flex-wrap: wrap; gap: 8px; padding: 16px 24px 0; }
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 11px 4px 9px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--soft);
  color: var(--c);
  font-size: 12px;
  font-weight: 600;
}
.flow-wrap {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 40px;
  display: flex;
  align-items: center;
  justify-content: center;
}
.empty { display: flex; align-items: center; gap: 8px; color: var(--muted); }

/* memory flow: Goal이 왼쪽에서 시작해 오른쪽으로 선을 타고 다음 노드로 이어지는
   가로형 플로우차트. Goal에 persona가 붙으면 그 Goal 바로 아래로 선이 내려가서
   persona만의 가로 체인이 또 오른쪽으로 이어진다. */
#memory-flow { position: relative; flex: none; }
#memory-flow svg.mem-edges { position: absolute; top: 0; left: 0; overflow: visible; pointer-events: none; }

.mem-node {
  position: absolute;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 8px;
  padding: 16px 18px;
  background: var(--soft);
  border: 1px solid var(--line);
  border-left: 4px solid var(--c);
  border-radius: 16px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, .05), 0 6px 16px rgba(15, 23, 42, .06);
  color: var(--c);
}
.mem-node-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.mem-node-branch { display: inline-flex; align-items: center; gap: 5px; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; }
.mem-node-id { font-size: 10.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
.mem-node-text {
  color: var(--text);
  line-height: 1.5;
  font-size: 13px;
  white-space: pre-wrap;
  word-break: break-word;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 4;
  -webkit-box-orient: vertical;
}

.persona-node {
  position: absolute;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 16px 14px;
  background: var(--p-soft);
  border: 1px solid var(--p-line);
  border-radius: 16px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, .05), 0 6px 16px rgba(15, 23, 42, .06);
  color: var(--p-color);
  text-align: center;
}
.persona-node-name { font-size: 12.5px; font-weight: 700; word-break: break-word; }
</style>
</head>
<body>
<div class="shell">
  <nav class="sidebar">
    <button type="button" class="side-tab active" id="tab-chat" onclick="showTab('chat')"><span data-icon="message"></span><span>Chat</span></button>
    <button type="button" class="side-tab" id="tab-memory" onclick="showTab('memory')"><span data-icon="branch"></span><span>Memory</span></button>
    <button type="button" class="side-tab" id="tab-llm" onclick="showTab('llm')"><span data-icon="wrench"></span><span>LLM</span></button>
    <button type="button" class="side-tab" id="tab-agent" onclick="showTab('agent')"><span data-icon="bulb"></span><span>Agent</span></button>
  </nav>

  <div class="content">
    <main id="chat-view" class="view narrow">
      <div id="chat-log" class="log"></div>
      <div class="composer">
        <input type="text" id="chat-input" placeholder="메시지 입력" autocomplete="off" onkeydown="handleChatKey(event)">
        <button type="button" class="send" onclick="sendChat()" aria-label="전송"><span data-icon="send"></span></button>
      </div>
    </main>

    <main id="memory-view" class="view" hidden>
      <div id="memory-legend" class="legend"></div>
      <p class="hint" style="padding:0 24px;margin-top:6px;">Goal에서 시작해 오른쪽으로 선을 타고 다음 값(Target/Finding 등)으로 이어집니다. Goal에 persona가 붙으면 그 바로 아래로 선이 내려가 persona만의 체인이 또 오른쪽으로 이어집니다.</p>
      <div id="memory-scroll" class="flow-wrap">
        <div id="memory-flow"></div>
      </div>
    </main>

    <main id="llm-view" class="view narrow" hidden>
      <div class="panel">
        <h2>모델 등록</h2>
        <form id="llm-form" class="form-grid" onsubmit="return submitModel(event)">
          <label>이름(별칭)
            <input type="text" id="llm-name" placeholder="예: qwen3-14b" autocomplete="off">
          </label>
          <label>base_url
            <input type="text" id="llm-base-url" placeholder="http://localhost:11434/v1" autocomplete="off" required>
          </label>
          <label>api_key
            <input type="text" id="llm-api-key" placeholder="MY_API" autocomplete="off">
          </label>
          <label>model_name
            <input type="text" id="llm-model-name" placeholder="qwen3:14b" autocomplete="off" required>
          </label>
          <button type="submit" class="primary-btn">모델 등록</button>
          <div id="llm-error" class="form-error" hidden></div>
        </form>
      </div>
      <div class="panel">
        <h2>등록된 모델</h2>
        <div id="llm-list" class="model-list"></div>
      </div>
    </main>

    <main id="agent-view" class="view narrow" hidden>
      <div class="panel">
        <h2>에이전트별 모델 지정</h2>
        <p class="hint">Planner, Persona는 추론 품질이 중요하므로 성능이 좋은 모델을 사용하는 걸 추천합니다.</p>
        <div class="agent-row">
          <label>Planner</label>
          <select id="agent-planner"></select>
        </div>
        <div class="agent-row">
          <label>Persona</label>
          <select id="agent-persona"></select>
        </div>
        <div class="agent-row">
          <label>Memory</label>
          <select id="agent-memory"></select>
        </div>
        <button type="button" class="primary-btn" onclick="saveAgents()">저장</button>
        <div id="agent-saved" class="form-ok" hidden>저장되었습니다.</div>
      </div>
    </main>
  </div>
</div>

<script>
let ws = null;
let lastMemoryCount = 0;
let pendingScroll = false;

const $ = function(id) { return document.getElementById(id); };
function el(tag, cls) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  return e;
}

/* ---------- icons (static inline SVG) ---------- */
const ICONS = {
  message: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  branch: '<line x1="6" x2="6" y1="3" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>',
  send: '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  wrench: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
  bulb: '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
  flag: '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" x2="4" y1="22" y2="15"/>',
  crosshair: '<circle cx="12" cy="12" r="10"/><line x1="22" x2="18" y1="12" y2="12"/><line x1="6" x2="2" y1="12" y2="12"/><line x1="12" x2="12" y1="6" y2="2"/><line x1="12" x2="12" y1="22" y2="18"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  user: '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>'
};

function svg(name) {
  return '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">' + (ICONS[name] || '') + '</svg>';
}

function fillIcons() {
  document.querySelectorAll('[data-icon]').forEach(function(n) {
    n.innerHTML = svg(n.getAttribute('data-icon'));
  });
}

const KINDS = {
  respond: { icon: 'message', label: 'respond' },
  tool: { icon: 'wrench', label: 'tool' },
  reason: { icon: 'bulb', label: 'reason' }
};

const BRANCHES = {
  Goal: { cls: 'b-goal', icon: 'flag' },
  Target: { cls: 'b-target', icon: 'crosshair' },
  Hint: { cls: 'b-hint', icon: 'info' },
  Finding: { cls: 'b-finding', icon: 'search' }
};
const OTHER_BRANCH = { cls: 'b-other', icon: 'branch' };

/* ---------- chat ---------- */
function buildUser(entry) {
  const msg = el('div', 'msg user');
  const bubble = el('div', 'bubble');
  bubble.textContent = entry.text;
  msg.appendChild(bubble);
  return msg;
}

function buildRespond(entry) {
  const msg = el('div', 'msg respond');
  const meta = el('div', 'meta');
  meta.innerHTML = svg(KINDS.respond.icon);
  const label = el('span');
  label.textContent = KINDS.respond.label;
  meta.appendChild(label);
  const bubble = el('div', 'bubble');
  bubble.textContent = entry.text;
  msg.appendChild(meta);
  msg.appendChild(bubble);
  return msg;
}

function buildFold(entry, kind) {
  const wrap = el('div', 'msg fold ' + kind);
  wrap.setAttribute('data-multiline', String(entry.text).indexOf('\n') >= 0 ? '1' : '0');

  const row = el('div', 'fold-row');

  const label = el('span', 'fold-label');
  label.innerHTML = svg(KINDS[kind].icon);
  const labelText = el('span');
  labelText.textContent = KINDS[kind].label;
  label.appendChild(labelText);

  const text = el('div', 'fold-text');
  text.textContent = entry.text;

  const btn = el('button', 'fold-toggle');
  btn.type = 'button';
  btn.setAttribute('aria-label', '펼치기/접기');
  btn.setAttribute('aria-expanded', 'false');
  btn.innerHTML = svg('chevron');
  btn.onclick = function() {
    const open = wrap.classList.toggle('open');
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (!open) measureFold(wrap);
  };

  row.appendChild(label);
  row.appendChild(text);
  row.appendChild(btn);
  wrap.appendChild(row);
  return wrap;
}

function buildEntry(entry) {
  if (entry.sender === 'Bot') {
    const kind = KINDS[entry.kind] ? entry.kind : 'respond';
    return kind === 'respond' ? buildRespond(entry) : buildFold(entry, kind);
  }
  return buildUser(entry);
}

// 한 줄을 넘치거나 줄바꿈이 있으면 V 버튼 표시
function measureFold(fold) {
  if (fold.classList.contains('open') || fold.offsetParent === null) return;
  const text = fold.querySelector('.fold-text');
  const long = fold.getAttribute('data-multiline') === '1' ||
               text.scrollWidth > text.clientWidth + 1;
  fold.classList.toggle('can-toggle', long);
}

function measureAllFolds() {
  document.querySelectorAll('#chat-log .fold').forEach(measureFold);
}

function addEntry(entry) {
  const log = $('chat-log');
  const nearBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 100;
  const node = buildEntry(entry);
  log.appendChild(node);
  if (node.classList.contains('fold')) measureFold(node);
  if (nearBottom || entry.sender === 'User') log.scrollTop = log.scrollHeight;
}

function renderHistory(messages) {
  const log = $('chat-log');
  log.innerHTML = '';
  messages.forEach(function(m) { log.appendChild(buildEntry(m)); });
  measureAllFolds();
  log.scrollTop = log.scrollHeight;
}

/* ---------- memory ---------- */
function buildLegend() {
  const box = $('memory-legend');
  Object.keys(BRANCHES).forEach(function(name) {
    const meta = BRANCHES[name];
    const chip = el('span', 'chip ' + meta.cls);
    chip.innerHTML = svg(meta.icon);
    const t = el('span');
    t.textContent = name;
    chip.appendChild(t);
    box.appendChild(chip);
  });
}

// branches: { "Goal": {"0": "...", ...}, ... } -> id 순으로 정렬된 평탄한 목록
function branchItems(branches) {
  const items = [];
  Object.keys(branches || {}).forEach(function(name) {
    const values = branches[name] || {};
    Object.keys(values).forEach(function(id) {
      items.push({ id: Number(id), branch: name, value: values[id] });
    });
  });
  items.sort(function(a, b) { return a.id - b.id; });
  return items;
}

const NODE_W = 196;
const NODE_H = 92;
const COL_GAP = 64;
const ROW_GAP = 48;

function buildMemNode(item) {
  const meta = BRANCHES[item.branch] || OTHER_BRANCH;
  const node = el('div', 'mem-node ' + meta.cls);

  const top = el('div', 'mem-node-top');
  const branchLabel = el('span', 'mem-node-branch');
  branchLabel.innerHTML = svg(meta.icon);
  const branchText = el('span');
  branchText.textContent = item.branch;
  branchLabel.appendChild(branchText);
  const idLabel = el('span', 'mem-node-id');
  idLabel.textContent = '#' + item.id;
  top.appendChild(branchLabel);
  top.appendChild(idLabel);

  const text = el('div', 'mem-node-text');
  text.textContent = String(item.value);

  node.appendChild(top);
  node.appendChild(text);
  return node;
}

// persona 이름마다 항상 같은 색을 쓰도록 이름을 해시해서 팔레트에서 고른다
const PERSONA_PALETTE = [
  { c: '#be185d', soft: '#fdf2f8', line: '#fbcfe8' },
  { c: '#0891b2', soft: '#ecfeff', line: '#a5f3fc' },
  { c: '#ca8a04', soft: '#fefce8', line: '#fef08a' },
  { c: '#4338ca', soft: '#eef2ff', line: '#c7d2fe' },
  { c: '#15803d', soft: '#ecfdf3', line: '#b7e4c7' },
  { c: '#9333ea', soft: '#f5f0ff', line: '#d9c8fb' }
];
function personaColor(name) {
  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  return PERSONA_PALETTE[hash % PERSONA_PALETTE.length];
}

function buildPersonaNode(name) {
  const color = personaColor(name);
  const node = el('div', 'persona-node');
  node.style.setProperty('--p-color', color.c);
  node.style.setProperty('--p-soft', color.soft);
  node.style.setProperty('--p-line', color.line);
  node.innerHTML = svg('user');
  const label = el('span', 'persona-node-name');
  label.textContent = name;
  node.appendChild(label);
  return node;
}

// main 메모리를 Goal 기준의 가로 체인으로 배치하고, Goal에 persona의 sub_mem이
// 붙어 있으면 그 Goal 바로 아래 줄에 persona만의 가로 체인을 또 이어붙인다.
// (좌표만 계산: col = 가로 위치, row = 세로 줄. persona의 sub_mem 안에 다시
//  Goal이 나오면 재귀적으로 또 같은 방식으로 branches를 뻗을 수 있게 되어 있다.)
function buildLayout(mainBranches, subBranches) {
  const nodes = [];
  const edges = [];
  let rowCursor = 0;

  function placeLane(items, startCol, row, branches, initialPrev) {
    let col = startCol;
    let prev = initialPrev || null;
    items.forEach(function(it) {
      const node = { col: col, row: row, kind: 'item', item: it };
      nodes.push(node);
      if (prev) edges.push({ from: prev, to: node, dir: 'h' });
      prev = node;

      if (it.branch === 'Goal' && branches) {
        const personas = branches[String(it.id)] || {};
        Object.keys(personas).forEach(function(name) {
          rowCursor += 1;
          const personaRow = rowCursor;
          const personaNode = { col: col, row: personaRow, kind: 'persona', name: name };
          nodes.push(personaNode);
          edges.push({ from: node, to: personaNode, dir: 'v' });
          const personaItems = branchItems(personas[name]);
          placeLane(personaItems, col + 1, personaRow, null, personaNode);
        });
      }
      col += 1;
    });
  }

  placeLane(branchItems(mainBranches), 0, 0, subBranches, null);

  let maxCol = 0;
  nodes.forEach(function(n) { if (n.col > maxCol) maxCol = n.col; });

  return { nodes: nodes, edges: edges, colCount: maxCol + 1, rowCount: rowCursor + 1 };
}

function nodeX(col) { return col * (NODE_W + COL_GAP); }
function nodeY(row) { return row * (NODE_H + ROW_GAP); }

function scrollMemoryIfNeeded() {
  if ($('memory-view').hidden || !pendingScroll) return;
  const wrap = $('memory-scroll');
  wrap.scrollTop = wrap.scrollHeight;
  pendingScroll = false;
}

// Goal을 왼쪽에 두고 선을 타고 오른쪽으로 이어지는 가로 플로우차트로 렌더.
// Goal에 persona가 붙으면 그 아래로 선이 내려가 persona만의 가로 체인이 이어진다.
function renderMemoryTree(mainBranches, subBranches) {
  const root = $('memory-flow');
  root.innerHTML = '';
  root.style.width = '';
  root.style.height = '';

  const layout = buildLayout(mainBranches, subBranches);
  if (layout.nodes.length === 0) {
    const empty = el('div', 'empty');
    empty.innerHTML = svg('branch');
    const t = el('span');
    t.textContent = '메모리 비어 있음';
    empty.appendChild(t);
    root.appendChild(empty);
    lastMemoryCount = 0;
    return;
  }

  const width = layout.colCount * NODE_W + (layout.colCount - 1) * COL_GAP;
  const height = layout.rowCount * NODE_H + (layout.rowCount - 1) * ROW_GAP;
  root.style.width = width + 'px';
  root.style.height = height + 'px';

  const svgNS = 'http://www.w3.org/2000/svg';
  const svgEl = document.createElementNS(svgNS, 'svg');
  svgEl.setAttribute('class', 'mem-edges');
  svgEl.setAttribute('width', width);
  svgEl.setAttribute('height', height);

  layout.edges.forEach(function(edge) {
    const line = document.createElementNS(svgNS, 'line');
    let x1, y1, x2, y2;
    if (edge.dir === 'h') {
      x1 = nodeX(edge.from.col) + NODE_W; y1 = nodeY(edge.from.row) + NODE_H / 2;
      x2 = nodeX(edge.to.col); y2 = nodeY(edge.to.row) + NODE_H / 2;
    } else {
      x1 = nodeX(edge.from.col) + NODE_W / 2; y1 = nodeY(edge.from.row) + NODE_H;
      x2 = nodeX(edge.to.col) + NODE_W / 2; y2 = nodeY(edge.to.row);
    }
    line.setAttribute('x1', x1); line.setAttribute('y1', y1);
    line.setAttribute('x2', x2); line.setAttribute('y2', y2);
    line.setAttribute('stroke', '#c7cedb');
    line.setAttribute('stroke-width', '2.5');
    line.setAttribute('stroke-linecap', 'round');
    svgEl.appendChild(line);
  });
  root.appendChild(svgEl);

  layout.nodes.forEach(function(n) {
    const box = n.kind === 'persona' ? buildPersonaNode(n.name) : buildMemNode(n.item);
    box.style.left = nodeX(n.col) + 'px';
    box.style.top = nodeY(n.row) + 'px';
    box.style.width = NODE_W + 'px';
    box.style.height = NODE_H + 'px';
    root.appendChild(box);
  });

  const totalCount = layout.nodes.length;
  if (totalCount > lastMemoryCount) pendingScroll = true;
  lastMemoryCount = totalCount;
  scrollMemoryIfNeeded();
}

async function loadMemory() {
  try {
    const res = await fetch('/api/memory');
    const data = await res.json();
    renderMemoryTree(data.main, data.sub);
  } catch (err) {
    console.error('loadMemory error:', err);
  }
}

/* ---------- LLM 모델 등록 ---------- */
async function loadModels() {
  try {
    const res = await fetch('/api/models');
    const list = await res.json();
    renderModelList(list);
    return list;
  } catch (err) {
    console.error('loadModels error:', err);
    return [];
  }
}

function renderModelList(list) {
  const box = $('llm-list');
  box.innerHTML = '';
  if (!list.length) {
    const empty = el('div', 'empty');
    const t = el('span');
    t.textContent = '등록된 모델이 없습니다.';
    empty.appendChild(t);
    box.appendChild(empty);
    return;
  }
  list.forEach(function(m) {
    const item = el('div', 'model-item');
    const info = el('div');
    const title = el('div', 'model-title');
    title.textContent = m.name;
    const sub = el('div', 'model-sub');
    sub.textContent = m.model_name + '  ·  ' + m.base_url;
    info.appendChild(title);
    info.appendChild(sub);
    const del = el('button', 'model-del');
    del.type = 'button';
    del.textContent = '삭제';
    del.onclick = function() { deleteModel(m.id); };
    item.appendChild(info);
    item.appendChild(del);
    box.appendChild(item);
  });
}

async function submitModel(e) {
  e.preventDefault();
  const errBox = $('llm-error');
  errBox.hidden = true;
  const name = $('llm-name').value.trim();
  const base_url = $('llm-base-url').value.trim();
  const api_key = $('llm-api-key').value.trim();
  const model_name = $('llm-model-name').value.trim();
  if (!base_url || !model_name) return false;
  try {
    const res = await fetch('/api/models', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name, base_url: base_url, api_key: api_key, model_name: model_name })
    });
    const data = await res.json();
    if (!data.ok) {
      errBox.textContent = data.error || '등록에 실패했습니다.';
      errBox.hidden = false;
      return false;
    }
    $('llm-form').reset();
    await loadModels();
  } catch (err) {
    console.error('submitModel error:', err);
    errBox.textContent = '등록 중 오류가 발생했습니다.';
    errBox.hidden = false;
  }
  return false;
}

async function deleteModel(id) {
  try {
    await fetch('/api/models/' + encodeURIComponent(id), { method: 'DELETE' });
    await loadModels();
  } catch (err) {
    console.error('deleteModel error:', err);
  }
}

/* ---------- Agent 모델 배정 ---------- */
const AGENT_SLOTS = ['planner', 'persona', 'memory'];

async function loadAgentOptions() {
  let list = [];
  let agents = {};
  try {
    list = await (await fetch('/api/models')).json();
  } catch (err) {
    console.error('loadAgentOptions models error:', err);
  }
  try {
    agents = await (await fetch('/api/agents')).json();
  } catch (err) {
    console.error('loadAgentOptions agents error:', err);
  }
  AGENT_SLOTS.forEach(function(slot) {
    const sel = $('agent-' + slot);
    sel.innerHTML = '';
    const noneOpt = el('option');
    noneOpt.value = '';
    noneOpt.textContent = '(선택 안 함)';
    sel.appendChild(noneOpt);
    list.forEach(function(m) {
      const opt = el('option');
      opt.value = m.id;
      opt.textContent = m.name + ' (' + m.model_name + ')';
      sel.appendChild(opt);
    });
    sel.value = agents[slot] || '';
  });
}

async function saveAgents() {
  const payload = {};
  AGENT_SLOTS.forEach(function(slot) {
    payload[slot] = $('agent-' + slot).value || null;
  });
  try {
    const res = await fetch('/api/agents', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (data && data.ok === false) {
      alert(data.error || '저장에 실패했습니다.');
      return;
    }
    const ok = $('agent-saved');
    ok.hidden = false;
    setTimeout(function() { ok.hidden = true; }, 1500);
  } catch (err) {
    console.error('saveAgents error:', err);
  }
}

/* ---------- common ---------- */
function showTab(tab) {
  const views = { chat: 'chat-view', memory: 'memory-view', llm: 'llm-view', agent: 'agent-view' };
  Object.keys(views).forEach(function(key) {
    $(views[key]).hidden = (key !== tab);
    $('tab-' + key).classList.toggle('active', key === tab);
  });
  if (tab === 'chat') {
    measureAllFolds();
    const log = $('chat-log');
    log.scrollTop = log.scrollHeight;
  } else if (tab === 'memory') {
    loadMemory();
  } else if (tab === 'llm') {
    loadModels();
  } else if (tab === 'agent') {
    loadAgentOptions();
  }
}

function handleChatKey(e) {
  if (e.key === 'Enter' && !e.isComposing) {
    e.preventDefault();
    sendChat();
  }
}

async function sendChat() {
  const input = $('chat-input');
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

function connectSocket() {
  const proto = (location.protocol === 'https:') ? 'wss:' : 'ws:';
  ws = new WebSocket(proto + '//' + location.host + '/ws');

  ws.onmessage = function(event) {
    const data = JSON.parse(event.data);
    if (data.type === 'history') {
      renderHistory(data.messages);
    } else if (data.type === 'chat') {
      addEntry(data.message);
    } else if (data.type === 'memory') {
      renderMemoryTree(data.main, data.sub);
    } else if (data.type === 'models') {
      if (!$('llm-view').hidden) renderModelList(data.models);
    } else if (data.type === 'agents') {
      if (!$('agent-view').hidden) loadAgentOptions();
    }
  };

  ws.onclose = function() {
    setTimeout(connectSocket, 1000);
  };
}

window.addEventListener('resize', measureAllFolds);
fillIcons();
buildLegend();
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
  return HTML_PAGE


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