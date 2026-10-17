'use strict';
// One tab and one WebSocket per registered board. All text goes in through
// textContent; the page never builds HTML from daemon or device strings.

const SESSION_ENDED = 4401;
const tabs = document.getElementById('tabs');
const panels = document.getElementById('panels');
const boards = new Map();   // board id -> {tab, panel, socket, view}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === 'class') node.className = value; else node.setAttribute(key, value);
  }
  for (const child of children) node.append(child);
  return node;
}

function toLogin() { window.location.replace('/login'); }

async function api(path, body) {
  const response = await fetch(path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? {} : {'Content-Type': 'application/json'},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 401) { toLogin(); throw new Error('login required'); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `request failed (${response.status})`);
  return data;
}

function row(label, part) {
  const state = part ? part.state : 'unknown';
  const reason = part ? part.reason : 'not probed yet';
  return el('tr', {}, el('th', {}, label),
    el('td', {}, el('span', {class: `state ${state}`}, state)),
    el('td', {class: 'reason'}, reason));
}

function render(id) {
  const entry = boards.get(id);
  const {board, status, attached, projects} = entry.view;
  const panel = entry.panel;
  panel.replaceChildren();
  panel.append(el('h2', {}, `${board.name} — ${board.device}, IDCODE ${board.idcode}`));
  const table = el('table');
  table.append(
    row('Bench', {state: attached ? 'attached' : 'detached',
                  reason: attached ? 'this bench owns the board' : 'attach to take the cable, UART and camera'}),
    row('Cable', status && status.cable),
    row('IDCODE', status && status.idcode),
    row('UART', status && status.uart),
    row('Camera', status && status.camera));
  panel.append(table);

  const message = el('span', {class: 'error', role: 'status'});
  const attach = el('button', {type: 'button'}, 'Attach…');
  const detach = el('button', {type: 'button'}, 'Detach');
  const refresh = el('button', {type: 'button'}, 'Refresh');
  attach.disabled = attached || !(status && status.ready);
  detach.disabled = !attached;
  attach.addEventListener('click', () => confirmed(id, 'attach', message));
  detach.addEventListener('click', () => api(`/api/boards/${id}/detach`, {})
    .catch((error) => { message.textContent = error.message; }));
  refresh.addEventListener('click', () => send(id, {type: 'refresh'}));
  panel.append(el('div', {class: 'actions'}, attach, detach, refresh, message));

  const list = el('table');
  for (const project of projects) {
    list.append(el('tr', {}, el('th', {}, project.id),
      el('td', {}, el('span', {class: `state ${project.adopted ? 'present' : 'none'}`},
        project.adopted ? 'adopted' : 'not adopted')),
      el('td', {class: 'reason'}, project.name)));
  }
  panel.append(el('h3', {}, 'Projects'), list);
}

async function confirmed(id, action, message) {
  message.textContent = '';
  try {
    const request = await api(`/api/boards/${id}/confirm`, {action});
    const dialog = document.getElementById('confirm');
    document.getElementById('confirm-subject').textContent = request.subject;
    dialog.returnValue = '';
    dialog.showModal();
    await new Promise((resolve) => dialog.addEventListener('close', resolve, {once: true}));
    if (dialog.returnValue !== 'confirm') return;
    await api(`/api/boards/${id}/${action}`, {token: request.token});
  } catch (error) {
    message.textContent = error.message;
  }
}

function send(id, message) {
  const socket = boards.get(id).socket;
  if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
}

function connect(id) {
  const socket = new WebSocket(`wss://${window.location.host}/ws/boards/${encodeURIComponent(id)}`);
  boards.get(id).socket = socket;
  socket.addEventListener('message', (event) => {
    const message = JSON.parse(event.data);
    if (message.type === 'board') {
      boards.get(id).view = message;
      render(id);
    }
  });
  socket.addEventListener('close', (event) => {
    if (event.code === SESSION_ENDED) { toLogin(); return; }
    setTimeout(() => connect(id), 3000);
  });
}

function select(id) {
  for (const [key, entry] of boards) {
    entry.tab.setAttribute('aria-selected', String(key === id));
    entry.panel.hidden = key !== id;
  }
  try { localStorage.setItem('bench-tab', id); } catch (_) { /* storage unavailable */ }
}

async function start() {
  const state = await api('/api/state');
  if (state.warnings.length) {
    const warnings = document.getElementById('warnings');
    warnings.textContent = state.warnings.join(' · ');
    warnings.hidden = false;
  }
  for (const view of state.boards) {
    const id = view.board.id;
    const tab = el('button', {type: 'button', role: 'tab'}, view.board.name);
    const panel = el('section', {role: 'tabpanel'});
    tab.addEventListener('click', () => select(id));
    tabs.append(tab);
    panels.append(panel);
    boards.set(id, {tab, panel, socket: null, view});
    render(id);
    connect(id);
  }
  let saved = null;
  try { saved = localStorage.getItem('bench-tab'); } catch (_) { /* storage unavailable */ }
  select(boards.has(saved) ? saved : state.boards[0].board.id);
}

document.getElementById('logout').addEventListener('click', async () => {
  await api('/api/logout', {}).catch(() => {});
  toLogin();
});

start().catch((error) => {
  document.getElementById('warnings').textContent = error.message;
  document.getElementById('warnings').hidden = false;
});
