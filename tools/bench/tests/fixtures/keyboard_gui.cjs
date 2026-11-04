// Execute the shipped browser module; fake only DOM and WebSocket transport.
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
class Target {
  constructor() { this.events = {}; this.textContent = ''; }
  addEventListener(type, fn) { (this.events[type] ??= []).push(fn); }
  emit(type, event = {}) { for (const fn of this.events[type] || []) fn(event); }
}
const window = new Target(), document = new Target(), sent = [];
const entry = {panel: {hidden: false}, socket: {readyState: 1, send: data => sent.push(JSON.parse(data))}};
const boards = new Map([['a', entry]]), context = {window, document, boards, WebSocket: {OPEN: 1}, el: () => new Target()};
vm.createContext(context);
vm.runInContext(fs.readFileSync('tools/bench/static/keyboard.js', 'utf8'), context);
entry.keyboard = vm.runInContext("keyboardPanel('a')", context);
const state = entry.keyboard, click = () => state.button.emit('click');
const ack = (session, active, error) => context.keyboardState('a', {session, active, error});
const key = () => { let captured = false; window.emit('keydown', {code: 'KeyA', repeat: false,
  preventDefault() { captured = true; }, stopPropagation() {}}); return captured; };
const start = () => { click(); const token = sent.at(-1).session; assert.equal(sent.at(-1).action, 'start');
  assert.equal(key(), false); ack(token, true); assert.equal(state.active, true); return token; };
// 1: delayed start-stop-start: no queued restart; late start cannot reactivate.
click(); const first = sent.at(-1).session; click(); click();
assert.deepEqual(sent.map(x => x.action), ['start', 'stop']);
ack(first, true); assert.equal(state.active, false); assert.equal(key(), false);
ack(first, false); assert.equal(state.active, false); assert.equal(sent.length, 2);
// 2: new explicit start survives duplicate inactive/error and queued-key refusals.
click(); const second = sent.at(-1).session; assert.notEqual(second, first);
ack(first, false); ack(first, false, 'start keyboard mode first'); ack(first, true);
assert.equal(state.waiting, 'start'); ack(second, true); assert.equal(key(), true);
assert.equal(sent.at(-1).session, second);
window.emit('blur'); assert.equal(sent.at(-1).action, 'stop'); assert.equal(state.active, false);
ack(second, false);
// 3: start-blur before ACK: stop stays pending through late active.
click(); const third = sent.at(-1).session; window.emit('blur');
ack(third, true); assert.equal(state.active, false); assert.equal(state.waiting, 'stop');
const count = sent.length; click(); assert.equal(sent.length, count); ack(third, false);
// 4: matching error overrides active:true; explicit start gets fresh token.
const fourth = start(); ack(fourth, true, 'delivery error'); assert.equal(state.active, false);
assert.equal(sent.at(-1).action, 'stop'); const fifth = start();
ack(fourth, false, 'queued key refusal'); assert.equal(state.active, true);
// 5: mismatched and tokenless ACKs cannot alter current session.
ack(undefined, false, 'legacy'); ack('other', false); assert.equal(state.active, true);
// 6: matching inactive disables, release ACK never activates an idle client.
ack(fifth, false); ack(fifth, true); assert.equal(state.active, false);
// 7: connection loss clears token, late ACK cannot start and reconnect sends nothing.
const sixth = start(); context.keyboardOffline('a'); assert.equal(state.active, false);
ack(sixth, true); assert.equal(state.active, false); assert.equal(key(), false);
const offlineCount = sent.length; entry.socket.readyState = 1; assert.equal(sent.length, offlineCount);
// 8: page hide and hidden-document stop held input, with one stop per transition.
const seventh = start(); window.emit('pagehide'); document.hidden = true; document.emit('visibilitychange');
assert.equal(sent.at(-1).action, 'stop'); assert.equal(state.active, false); ack(seventh, false);
console.log('keyboard lifecycle: 8 scenarios PASS');
