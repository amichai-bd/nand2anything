"""Independent bounded JTAG keyboard worker for the UART VGA session."""
import threading
import time

from . import n2l_hostbridge_client as hb
from tools.jtag import n2a_jtag_keyboard as jtag


class Keyboard:
    def __init__(self, session, controls, publish, *, factory=None):
        self.s, self.controls, self.publish, self.factory = session, controls, publish, factory or jtag.open_transport
        self.stop = threading.Event()
        self.keys_sent = 0
        self.thread = None
        self.held = b''
        self.offset = 0
        self.transport = None
        self.attempted = False

    def start(self):
        c = self.controls
        c.active = False
        if getattr(self.s, 'jtag_input_blocked', False):
            c.input_reason = 'JTAG delivery/cleanup uncertain; explicit reconnect/recovery required'
        elif not getattr(c, 'jtag_settings', {}).get('jtag_cable'):
            c.input_reason = 'JTAG input unavailable: configure exact cable/device in Settings; no UART fallback'
        else:
            c.input_reason = 'JTAG input opening'
            self.thread = threading.Thread(target=self.run, name='n2l-jtag-keyboard', daemon=True)
            self.thread.start()
        self.publish('keyboard', c.input_reason)

    def run(self):
        c = self.controls
        c.bind_recorder(time.monotonic, self.s.event)
        try:
            self.transport = self.factory(c.jtag_settings)
            protocol = jtag.Session(self.transport)
            if self.stop.is_set() or c.exit.is_set():
                return
            c.input_reason, c.active = '', True
            self.publish('keyboard', 'JTAG keyboard ready')
            held_generation = c.input_generation
            while not self.stop.is_set() and not c.exit.is_set():
                incoming, incoming_offset, generation = c.take_input(256)
                if generation != held_generation:
                    if self.held:
                        self.s.event('bridge-input-held-cancelled', queue_offset=self.offset,
                                     queue_end=self.offset + len(self.held), generation=held_generation)
                    self.held = b''
                held_generation = generation
                start = self.offset if self.held else incoming_offset
                data = self.held + incoming
                if incoming:
                    data, self.held = hb.split_trailing_escape(data)
                else:
                    self.held = b''
                self.offset = start + len(data)
                if not data:
                    self.stop.wait(0.01)
                    continue
                codes, unsupported = hb.keys_to_scancodes(data)
                if unsupported:
                    self.publish('keyboard', f'{len(unsupported)} unsupported key byte(s) dropped')
                    self.s.event('bridge-input-unsupported', bytes=len(unsupported), queue_offset=start, queue_end=self.offset)
                translated, delivered = len(codes), 0
                deadline = time.monotonic() + jtag.BATCH_SECONDS
                while codes and not self.stop.is_set() and not c.exit.is_set() and generation == c.input_generation:
                    if time.monotonic() >= deadline:
                        raise jtag.TransferError('JTAG refused suffix deadline; remaining keys discarded; no replay')
                    # Any submit may make the shell unsafe, even without a reply.
                    self.s.bridge_shell_safe = False
                    batch = codes[:4]
                    sequence = protocol.seq
                    self.attempted = True
                    accepted = protocol.send(batch, deadline=deadline)
                    self.keys_sent += accepted
                    delivered += accepted
                    codes = codes[accepted:]
                    self.s.event('bridge-input-ack', sequence=sequence, accepted=accepted,
                                 queue_offset=start, queue_end=self.offset, batch_complete=not codes,
                                 received_at=time.monotonic(), transport='jtag')
                    if accepted < len(batch):
                        self.stop.wait(0.005)
                if codes:
                    self.s.event('bridge-input-cancelled', queue_offset=start, queue_end=self.offset,
                                 scancodes_accepted=delivered, scancodes_discarded=len(codes))
                    if delivered:
                        raise jtag.TransferError(f'partial Set-2 delivery ({delivered}/{translated}); keys may remain pressed; no replay or automatic release')
                    self.held = b''
        except Exception as exc:
            c.active = False
            c.input_reason = str(exc) + ('; keys may remain pressed; no automatic release' if self.attempted else '')
            self.s.jtag_input_blocked = True
            self.publish('keyboard', c.input_reason)
            self.s.event('bridge-input-failure', error=str(exc), disposition='discarded; never replayed')
        finally:
            c.active = False
            discarded = c.take(4096) + self.held
            self.held = b''
            c.bind_recorder(None, None)
            if discarded:
                self.publish('discarded', len(discarded))
            if self.transport is not None:
                try:
                    result = self.transport.close()
                except Exception as exc:
                    result = 'cleanup failed: ' + str(exc)
                self.s.event('bridge-input-close', result=result)
                if result != 'closed':
                    self.s.jtag_input_blocked = True
                    c.input_reason = 'JTAG cleanup unconfirmed; explicit recovery required'
                    self.publish('keyboard', c.input_reason)

    def close(self):
        self.controls.active = False
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=30)
            if self.thread.is_alive():
                self.s.jtag_input_blocked = True
                raise jtag.TransferError('JTAG worker cleanup unconfirmed; cannot hand back ownership')
        else:
            self.controls.take(4096)
