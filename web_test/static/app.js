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
  user: '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
  paperclip: '<path d="M16 11.5V7a4 4 0 0 0-8 0v10a2.5 2.5 0 0 0 5 0V9"/>'
};

// 업로드 허용 최대 용량 (서버/클라이언트 쪽 MAX_UPLOAD_BYTES와 맞춰둠)
const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;
let pendingFile = null;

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
  reason: { icon: 'bulb', label: 'reason' },
  memory: { icon: 'branch', label: 'memory' },
  persona: { icon: 'user', label: 'persona' }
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
  if (entry.file_name) {
    const chip = el('div', 'msg-file-chip');
    chip.innerHTML = svg('paperclip');
    const name = el('span');
    name.textContent = entry.file_name;
    chip.appendChild(name);
    msg.appendChild(chip);
  }
  if (entry.text) {
    const bubble = el('div', 'bubble');
    bubble.textContent = entry.text;
    msg.appendChild(bubble);
  }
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

function readFileAsDataURL(file) {
  return new Promise(function(resolve, reject) {
    const reader = new FileReader();
    reader.onload = function() { resolve(reader.result); };
    reader.onerror = function() { reject(reader.error); };
    reader.readAsDataURL(file);
  });
}

function onChatFileSelected(e) {
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  if (f.size > MAX_UPLOAD_BYTES) {
    alert('파일이 너무 큽니다 (최대 ' + Math.floor(MAX_UPLOAD_BYTES / 1024 / 1024) + 'MB).');
    e.target.value = '';
    return;
  }
  pendingFile = f;
  $('chat-file-name').textContent = f.name;
  $('chat-file-chip').hidden = false;
}

function clearChatFile() {
  pendingFile = null;
  $('chat-file').value = '';
  $('chat-file-chip').hidden = true;
}

async function sendChat() {
  const input = $('chat-input');
  const message = input.value.trim();
  const file = pendingFile;
  if (!message && !file) return;
  input.value = '';

  const payload = { message: message };
  if (file) {
    try {
      const dataUrl = await readFileAsDataURL(file);
      payload.file = { filename: file.name, data_b64: dataUrl.split(',', 2)[1] || '' };
    } catch (err) {
      console.error('파일 읽기 실패:', err);
      alert('파일을 읽는 중 오류가 발생했습니다.');
      return;
    }
  }
  clearChatFile();

  try {
    await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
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
$('chat-file').addEventListener('change', onChatFileSelected);
fillIcons();
buildLegend();
connectSocket();