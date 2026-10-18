'use strict';
// Lifecycle acknowledgments belong to this socket only. Never resume on reconnect.
let keyboardSequence = 0;
function keyboardPanel(id) {
  const button = el('button', {type: 'button'}, 'Keyboard on');
  const note = el('span', {role: 'status'});
  const section = el('section', {}, button, note);
  const state = {active: false, waiting: null, session: null, button, note, section};
  button.addEventListener('click', () => {
    if (state.waiting === 'stop') return; // No queued restart.
    if (state.active || state.waiting === 'start') keyboardStop(id);
    else {
      state.session = String(++keyboardSequence);
      state.waiting = 'start';
      note.textContent = 'Starting keyboard…';
      if (!keyboardSend(id, {type: 'keyboard', action: 'start'})) keyboardOffline(id);
    }
  });
  return state;
}
function keyboardSend(id, message) {
  const entry = boards.get(id), socket = entry.socket;
  if (!socket || socket.readyState !== WebSocket.OPEN) return false;
  try { socket.send(JSON.stringify({...message, session: entry.keyboard.session})); return true; }
  catch (_) { return false; }
}
function keyboardRender(state, error) {
  state.button.textContent = state.active ? 'Keyboard off' : 'Keyboard on';
  state.note.textContent = error || (state.waiting === 'stop' ? 'Stopping keyboard…' :
    state.active ? 'Keyboard active' : 'Keyboard off');
}
function keyboardState(id, message) {
  const state = boards.get(id).keyboard;
  if (state.session === null || message.session !== state.session) return;
  if (message.error || message.active === false) {
    // An error always disables input, even if accompanied by active:true.
    if (message.active === true) keyboardStop(id);
    state.active = false;
    state.waiting = null;
  } else if (message.active === true && state.waiting === 'start') {
    state.active = true;
    state.waiting = null;
  }
  keyboardRender(state, message.error);
}
function keyboardOffline(id) {
  const state = boards.get(id).keyboard;
  state.active = false;
  state.waiting = null;
  state.session = null;
  keyboardRender(state, 'Keyboard off: connection closed; keys were not replayed');
}
function keyboardStop(id) {
  const state = boards.get(id).keyboard;
  if (state.waiting === 'stop') return;
  if (state.active || state.waiting === 'start') {
    state.active = false;
    state.waiting = 'stop';
    if (!keyboardSend(id, {type: 'keyboard', action: 'stop'})) { keyboardOffline(id); return; }
  }
  keyboardRender(state);
}
function keyboardStopAll() {
  for (const id of boards.keys()) keyboardStop(id);
}
for (const kind of ['keydown', 'keyup']) {
  window.addEventListener(kind, (event) => {
    for (const [id, entry] of boards) {
      if (entry.panel.hidden || !entry.keyboard.active) continue;
      event.preventDefault();
      event.stopPropagation();
      if (!keyboardSend(id, {type: 'key', code: event.code, down: kind === 'keydown',
                            repeat: kind === 'keydown' && event.repeat})) keyboardOffline(id);
      break;
    }
  }, true);
}
window.addEventListener('blur', keyboardStopAll);
window.addEventListener('pagehide', keyboardStopAll);
document.addEventListener('visibilitychange', () => { if (document.hidden) keyboardStopAll(); });
