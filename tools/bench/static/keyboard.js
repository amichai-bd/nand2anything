'use strict';
// Lifecycle acknowledgments belong to this socket only. Never resume on reconnect.
function keyboardPanel(id) {
  const button = el('button', {type: 'button'}, 'Keyboard on');
  const note = el('span', {role: 'status'});
  const section = el('section', {}, button, note);
  const state = {active: false, pending: false, button, note, section};
  button.addEventListener('click', () => {
    if (state.active || state.pending) keyboardStop(id);
    else {
      state.pending = true;
      note.textContent = 'Starting keyboard…';
      if (!keyboardSend(id, {type: 'keyboard', action: 'start'})) keyboardOffline(id);
    }
  });
  return state;
}
function keyboardSend(id, message) {
  const socket = boards.get(id).socket;
  if (!socket || socket.readyState !== WebSocket.OPEN) return false;
  try { socket.send(JSON.stringify(message)); return true; } catch (_) { return false; }
}
function keyboardState(id, message) {
  const state = boards.get(id).keyboard;
  // A start may finish after blur/stop; queued stop will close it, but don't capture again.
  state.active = message.active === true && (state.pending || state.active);
  state.pending = false;
  state.button.textContent = state.active ? 'Keyboard off' : 'Keyboard on';
  state.note.textContent = message.error || (state.active ? 'Keyboard active' : 'Keyboard off');
}
function keyboardOffline(id) {
  keyboardState(id, {active: false, error: 'Keyboard off: connection closed; keys were not replayed'});
}
function keyboardStop(id) {
  const state = boards.get(id).keyboard;
  if (state.active || state.pending) keyboardSend(id, {type: 'keyboard', action: 'stop'});
  keyboardState(id, {active: false});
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
