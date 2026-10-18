'use strict';
// One tab and one WebSocket per registered board. All text goes in through
// textContent; the page never builds HTML from daemon or device strings.

const SESSION_ENDED = 4401;
const tabs = document.getElementById('tabs');
const panels = document.getElementById('panels');
const boards = new Map();   // board id -> {tab, panel, status, synth, jobs, socket, view, shown, log}
const ACTIVE = new Set(['queued', 'waiting', 'exporting', 'running', 'checking']);
const LOG_LINES = 400;
let synthesis = {jobs: [], gate: null};   // the host-wide queue, the same in every tab
let primary = null;                       // queue messages are taken from this tab's socket only
const logs = new Map();                   // job id -> recent log lines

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
  if (entry.catalog) {
    const state = entry.view.loader;
    const p = state && state.progress;
    entry.catalog.progress.textContent = p ? `${p.action}: ${p.phase}${p.current === null ? '' : ` ${p.current}/${p.total} bytes`}` : '';
    if (state && state.error) entry.catalog.message.textContent = state.error.error;
    const signature = JSON.stringify([attached, state && state.busy, state && state.image, state && state.program]);
    if (entry.catalog.signature !== signature) {
      entry.catalog.signature = signature;
      refreshCatalog(id);
    }
  }
  const panel = entry.status;   // rebuilt on every status push; the synthesis form is not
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
  refresh.addEventListener('click', () => {
    send(id, {type: 'refresh'});
    refreshCatalog(id);   // offline artifacts need not change board presence or loader state
  });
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

function when(seconds) { return seconds ? new Date(seconds * 1000).toLocaleTimeString() : ''; }

function elapsed(job) {
  if (!job.started) return '';
  const end = job.finished || Date.now() / 1000;
  const total = Math.round(end - job.started);
  return `${Math.floor(total / 60)} min ${total % 60} s`;
}

// The job whose log a tab shows: the running one, else this board's newest, else the newest.
function shownJob(id) {
  const jobs = synthesis.jobs;
  return jobs.find((job) => ACTIVE.has(job.state) && job.state !== 'queued')
    || [...jobs].reverse().find((job) => job.board === id) || jobs[jobs.length - 1];
}

// Built once per tab: the project list is fixed for the daemon's lifetime.
function synthesisForm(id, projects) {
  const section = el('section', {class: 'synthesis'}, el('h3', {}, 'Synthesis'));
  const message = el('span', {class: 'error', role: 'status'});
  const buildable = projects.filter((project) => project.synthesis);
  if (buildable.length) {
    const project = el('select', {'aria-label': 'Project'});
    for (const item of buildable) project.append(el('option', {value: item.id}, `${item.id} — ${item.name}`));
    const commit = el('input', {'aria-label': 'Commit', value: 'HEAD', size: '14', spellcheck: 'false'});
    const queue = el('button', {type: 'button'}, 'Queue build…');
    queue.addEventListener('click', () => confirmed(id, 'synthesize', message,
      {project: project.value, commit: commit.value.trim()}));
    section.append(el('div', {class: 'actions'}, project, commit, queue, message));
  }
  for (const item of projects.filter((project) => !project.synthesis)) {
    section.append(el('p', {class: 'reason'}, `${item.id}: no bench synthesis flow`));
  }
  return {section, message};
}

function renderSynthesis(id) {
  const entry = boards.get(id);
  const section = entry.jobs;
  const message = entry.synth.message;
  section.replaceChildren();
  const gate = synthesis.gate;
  if (gate) {
    const values = Object.entries(gate.values).map(([key, value]) => `${key} ${value} (needs ${gate.limits[key]})`);
    section.append(el('p', {class: gate.blocked.length ? 'reason state waiting' : 'reason'},
      `Start gate at ${when(gate.time)}: ${gate.blocked.length ? 'blocked — ' + gate.blocked.join('; ') : 'passed'}. `
      + values.join(', ')));
  }
  if (!synthesis.jobs.length) {
    section.append(el('p', {class: 'reason'}, 'No job queued since the bench started.'));
    entry.shown = entry.log = null;
    return;
  }
  const table = el('table', {class: 'jobs'});
  table.append(el('tr', {}, el('th', {}, 'Job'), el('th', {}, 'Build'), el('th', {}, 'State'),
    el('th', {}, 'Detail'), el('th', {}, '')));
  for (const job of [...synthesis.jobs].reverse()) {
    const controls = el('td', {});
    if (ACTIVE.has(job.state)) {
      const cancel = el('button', {type: 'button'}, 'Cancel');
      cancel.addEventListener('click', () => api(`/api/synthesis/${encodeURIComponent(job.id)}/cancel`, {})
        .catch((error) => { message.textContent = error.message; }));
      controls.append(cancel);
    }
    controls.append(' ', el('a', {href: `/api/synthesis/${encodeURIComponent(job.id)}/log`, target: '_blank'}, 'log'));
    const detail = [job.reason, job.stages.length ? `done: ${job.stages.join(', ')}` : '', elapsed(job)]
      .filter(Boolean).join(' · ');
    table.append(el('tr', {}, el('td', {}, job.id),
      el('td', {}, `${job.project} on ${job.board} @ ${job.commit.slice(0, 12)}`),
      el('td', {}, el('span', {class: `state ${job.state}`}, job.state)),
      el('td', {class: 'reason'}, detail), controls));
  }
  section.append(table);
  const job = shownJob(id);
  entry.shown = job ? job.id : null;
  if (job) {
    entry.log = el('pre', {class: 'log'});
    entry.log.textContent = (logs.get(job.id) || []).join('\n');
    section.append(el('h3', {}, `Log of ${job.id}`), entry.log);
    entry.log.scrollTop = entry.log.scrollHeight;
  }
}

function appendLog(message) {
  const lines = message.replace ? [] : (logs.get(message.job) || []);
  lines.push(...message.lines);
  logs.set(message.job, lines.slice(-LOG_LINES));
  for (const entry of boards.values()) {
    if (entry.shown !== message.job || !entry.log) continue;
    const pinned = entry.log.scrollTop + entry.log.clientHeight >= entry.log.scrollHeight - 4;
    entry.log.textContent = logs.get(message.job).join('\n');
    if (pinned) entry.log.scrollTop = entry.log.scrollHeight;
  }
}

async function confirmed(id, action, message, extra = {}) {
  message.textContent = '';
  try {
    const request = await api(`/api/boards/${id}/confirm`, {action, ...extra});
    const dialog = document.getElementById('confirm');
    document.getElementById('confirm-subject').textContent = request.subject;
    dialog.returnValue = '';
    dialog.showModal();
    await new Promise((resolve) => dialog.addEventListener('close', resolve, {once: true}));
    if (dialog.returnValue !== 'confirm') return;
    await api(`/api/boards/${id}/${action}`, {...extra, token: request.token});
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
    } else if (id !== primary) {
      // Every tab's socket carries the host-wide queue; one is enough.
    } else if (message.type === 'synthesis') {
      const previous = new Map(synthesis.jobs.map((job) => [job.id, job.state]));
      synthesis = message;
      const admitted = new Set(message.jobs.filter((job) =>
        job.state === 'passed' && previous.get(job.id) !== 'passed').map((job) => job.board));
      for (const key of boards.keys()) {
        renderSynthesis(key);
        if (admitted.has(key)) refreshCatalog(key);
      }
    } else if (message.type === 'synthesis-log') {
      appendLog(message);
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
    const status = el('div');
    const synth = synthesisForm(id, view.projects);
    const jobs = el('div');
    synth.section.append(jobs);
    const catalog = catalogForm(id);
    const panel = el('section', {role: 'tabpanel'}, status, catalog.section, synth.section);
    tab.addEventListener('click', () => select(id));
    tabs.append(tab);
    panels.append(panel);
    boards.set(id, {tab, panel, status, synth, catalog, jobs, socket: null, view, shown: null, log: null});
    primary = primary || id;
    render(id);
    renderSynthesis(id);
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

// Catalog selections are immutable IDs. A changed/missing ID clears selection;
// no row order or label can silently select replacement content.
function catalogForm(id) {
  const section = el('section', {}, el('h3', {}, 'SOF library'));
  const project = el('select', {'aria-label': 'Library project'});
  project.append(el('option', {value: ''}, 'All projects'));
  const order = el('select', {'aria-label': 'Build date order'});
  order.append(el('option', {value: 'newest'}, 'Newest build first'),
    el('option', {value: 'oldest'}, 'Oldest build first'));
  section.append(project, order);
  const message = el('p', {class: 'error', role: 'status'});
  const progress = el('p', {role: 'status'});
  const controls = {};
  for (const [action, key, label] of [['program', 'image', 'Program image…'], ['load', 'program', 'Load program…']]) {
    const select = el('select', {'aria-label': key});
    const reason = el('p');
    const button = el('button', {type: 'button'}, label);
    controls[action] = {select, reason, button, rows: []};
    select.addEventListener('change', () => {
      const row = controls[action].rows.find((r) => r.id === select.value);
      reason.textContent = row ? row.reasons.map((r) => r.reason).join('; ') : '';
      button.disabled = !row || !row.eligible;
    });
    button.addEventListener('click', async () => {
      button.disabled = true;
      await confirmed(id, action, message, {[key]: select.value});
      await refreshCatalog(id);
    });
    section.append(el('label', {}, label, select), button, reason);
  }
  section.append(progress, message);
  const form = {section, controls, message, progress, project, order, images: [], generation: 0};
  project.addEventListener('change', () => renderImages(form));
  order.addEventListener('change', () => renderImages(form));
  return form;
}

async function refreshCatalog(id) {
  const form = boards.get(id).catalog;
  if (!form) return;
  const generation = ++form.generation;
  try {
    const data = await api(`/api/boards/${id}/catalog`);
    if (generation !== form.generation) return;
    form.images = data.images;
    const oldProject = form.project.value;
    const projects = [...new Set(data.images.map((row) => row.project))].sort();
    form.project.replaceChildren(el('option', {value: ''}, 'All projects'));
    for (const project of projects) form.project.append(el('option', {value: project}, project));
    form.project.value = projects.includes(oldProject) ? oldProject : '';
    renderImages(form);
    fillCatalog(form.controls.load, data.programs);
  } catch (error) {
    if (generation !== form.generation) return;
    form.message.textContent = error.message;
    for (const control of Object.values(form.controls)) control.button.disabled = true;
  }
}


function fillCatalog(control, list, image = false) {
  const old = control.select.value;
  control.rows = list;
  control.select.replaceChildren(el('option', {value: ''}, 'Choose…'));
  for (const row of list) {
    const detail = image ? ` · ${row.board || 'board unknown'} · ${row.source ? row.source.slice(0, 12) : 'source unknown'} · ${row.built_at || (row.build_date_text ? row.build_date_text + ' (timezone unknown)' : 'build date unknown')}` : '';
    control.select.append(el('option', {value: row.id}, `${row.project}: ${row.label}${detail}`));
  }
  control.select.value = list.some((row) => row.id === old) ? old : '';
  control.select.dispatchEvent(new Event('change'));
}

function renderImages(form) {
  const rows = form.images.filter((row) => !form.project.value || row.project === form.project.value);
  rows.sort((a, b) => {
    // Unknown dates remain last in either direction; IDs break ties deterministically.
    const left = a.built_at ? Date.parse(a.built_at) : NaN;
    const right = b.built_at ? Date.parse(b.built_at) : NaN;
    if (Number.isFinite(left) !== Number.isFinite(right)) return Number.isFinite(left) ? -1 : 1;
    const delta = Number.isFinite(left) ? left - right : 0;
    return (form.order.value === 'oldest' ? delta : -delta) || a.id.localeCompare(b.id);
  });
  fillCatalog(form.controls.program, rows, true);
}
