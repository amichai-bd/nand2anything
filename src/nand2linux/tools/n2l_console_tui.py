"""nand2linux console Controller: one worker owning the shared Session, plus the UI bridge.

The human UI is the Textual app (n2l_console_app.py); this module keeps the Model, the
single-owner Controller, the F2-F5 bridge permissions and the CLI `live` entry. Starts
disconnected. /connect is explicit; no scan, automatic sync or reconnect. `--plan` needs
neither a terminal nor a device; `--interactive`/`--port` start the Textual app.
"""
from __future__ import annotations
import argparse
import json
import queue
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools import n2l_live as live_wire, n2l_live_session as live_session
from src.nand2linux.tools.n2l_workbench_ui import Workbench

VGA_GLYPHS = frozenset(live_wire.glyphs(bytes(range(128, 256))))


def visible(value):
    """Never send guest escape/control bytes to the host terminal."""
    return ''.join(ch if 32 <= ord(ch) <= 126 or ch == '·' or ch in VGA_GLYPHS else f'\\x{ord(ch):02x}' for ch in value)


class Model:
    def __init__(self, port=None):
        self.status = core.Status(port=port)
        self.rows = ['(no text read yet)'] + [''] * 29
        self.text_provenance = 'none'
        self.log = []
        self.output = []
        self.sample_state = 'not sampled'
        self.sample_time = 'never'
        self.frame_updates = 0
        self.frames_dropped = 0         # bridge readout frames lost to framing/CRC loss (last frame kept)
        self.frame_time = None          # monotonic time of the last live-grid frame (mirror status age)
        self.frame_timing = None
        self.ping_time = None           # monotonic time of the bridge's last PING exchange (bridge path)
        self.rx_bytes = self.tx_bytes = 0
        self.rx_rate = self.tx_rate = None
        self.started = None
        self.runtime = 0.0
        self.rate_sample = None

    def observe(self, now, rx, tx):
        if self.started is None:self.started=now
        self.runtime=max(0,now-self.started)
        self.rx_bytes,self.tx_bytes=rx,tx
        if self.rate_sample is None:self.rate_sample=(now,rx,tx)
        before,old_rx,old_tx=self.rate_sample
        if now-before>=1:
            self.rx_rate=max(0,rx-old_rx)/(now-before)
            self.tx_rate=max(0,tx-old_tx)/(now-before)
            self.rate_sample=(now,rx,tx)

    def command_output(self, command, body):
        self.output.append('$ ' + visible(command))
        text = body.decode('ascii', 'backslashreplace') if isinstance(body, bytes) else body
        self.output.extend(visible(row) for row in text.split('\n'))
        self.output = self.output[-2000:]

    def header(self):
        s = self.status
        return [f'[{s.connection}] mode={s.mode} health={s.health} port={s.port or "-"} baud={s.baud}',
                f'identity={s.identity.get("kind")} text={self.text_provenance}' +
                (f' fault={s.fault}' if s.fault else '')]

    def apply_text(self, result):
        grid = bytes.fromhex(result['grid_hex'])
        if len(grid) != core.ROWS * core.COLS:
            raise core.ConsoleError('incomplete text sample')
        self.rows = core.rows_grid(grid)
        self.text_provenance = result['provenance']
        self.sample_state = 'sampled'
        self.sample_time = time.strftime('%H:%M:%S')
        self.frame_updates += 1
        self.log.append(f'text sha256 {result["sha256"]}')


class Controller:
    """One in-flight task, no pending command queue. Only its worker touches the transport.

    The UI may set cancellation and inspect status. Disconnect/quit cancel and join the
    operation before closing; a new connection is impossible until that worker has exited.
    """
    def __init__(self, *, port=None, output=None, prompt='# ', nonce='a5c0de00',
                 helper=None, opener=core.open_port, session_factory=core.Session, text_output='stdout', workbench_api=None):
        self.text_output = core.validate_text_output(text_output)
        self.jtag_settings = {}
        self.console_input = 'legacy'  # Existing qualified deployment only, not autodetection.
        self.model = Model(port)
        self.port, self.output, self.prompt, self.nonce = port, output, prompt, nonce
        self.helper, self.opener, self.session_factory = helper, opener, session_factory
        self.session = None
        self.thread = None
        self.operation_id = 0
        self.lifecycle = None
        self.messages = queue.Queue()
        self.progress = queue.Queue()
        self._bridge_frame_lock = threading.Lock()
        self._bridge_latest = None
        self._bridge_timing = None
        self.resources = ExitStack()
        self.stop = threading.Event()
        self.rx = None
        self.run_number = 0
        self.refresh_left = 0
        self.refresh_at = 0.0
        self.closing = False
        self.pending_program = None
        self.session_output = None
        self.program_number = 0
        self.live_controls = None
        self.bridge_present = None      # None = no presence evidence on this connection; probe or verified Files closure
        self.bridge_info = {}           # version/mode from the probe, token while in bridge mode
        self.prompt_noise = False       # a PING nobody answered reached the Linux prompt as noise; a /sync clears it
        self.live_blocked = False
        self.results = {}               # op -> {'result', 'error'} of the last completed operation (the app reads Monitor's)
        self.workbench = None
        self.workbench_api = workbench_api
        try:core.guest_connect_check(self.port)
        except core.ConsoleError as exc:
            self.model.status.health='quarantined'
            self.model.status.fault=str(exc)

    @property
    def busy(self):
        return self.thread is not None  # remains busy until result has been consumed

    def submit(self, op, arg=None):
        if self.live_blocked and not (op=='listen' or (op=='connect' and arg is True)):
            raise core.ConsoleError('live state unresolved: no reconnect/sync; retain owner evidence for firstmate')
        if self.session and self.session.status.connection == 'close-unknown':
            raise core.ConsoleError(self.session.status.fault + '; reconnect refused')
        if self.busy or self.closing:
            raise core.Busy('busy: command refused, nothing queued')
        if op != 'connect' and self.session is None:
            raise core.ConsoleError('not connected')
        if op == 'connect' and self.session is not None:
            raise core.ConsoleError('disconnect before reconnecting')
        self.stop.clear()
        if op in ('sync', 'exec', 'uart-qual', 'run-program', 'input', 'readtext'):
            self.model.sample_state = 'stale; operation in progress'
        self.model.status.health = 'busy'
        self.thread = threading.Thread(target=self._work, args=(op, arg), name='n2l-console-owner')
        self.operation_id += 1
        if self.lifecycle:
            self.lifecycle('started', self.operation_id, op, None, None)
        self.thread.start()

    def _work(self, op, arg):
        offset = self.rx.tell() if self.rx else 0
        result = None
        error = None
        evidence = None
        try:
            if op == 'connect':
                if not self.port or not self.output:
                    raise ValueError('/connect requires --port and --output')
                self.bridge_present, self.bridge_info, self.prompt_noise = None, {}, False   # a new connection may be a new bitstream
                core.guest_connect_check(self.port,passive=arg is True)
                if (not self.prompt or len(self.prompt) >= 80 or not self.prompt.isascii()
                        or not self.prompt.isprintable()):
                    raise ValueError('prompt must be 1..79 printable ASCII characters')
                if not core.re.fullmatch('[0-9a-f]{8}', self.nonce):
                    raise ValueError('nonce must be eight lowercase hex characters')
                out = core.fresh_output(str(Path(self.output) / f'session-{self.run_number:04d}'))
                self.run_number += 1
                out.mkdir(parents=True)
                self.session_output = out
                self.model.started=self.model.rate_sample=None
                self.model.rx_rate=self.model.tx_rate=None
                self.model.frame_updates=0
                self.model.frames_dropped=0
                try:
                    self.rx = self.resources.enter_context((out / 'rx.raw').open('x+b'))
                    tx = self.resources.enter_context((out / 'tx.raw').open('xb'))
                    ev = self.resources.enter_context((out / 'events.jsonl').open('xb'))
                    transport = self.opener(self.port)
                    try:
                        options={'passive_only':True} if arg is True else {}
                        self.session = self.session_factory(transport, rx=self.rx, tx=tx, events=ev,
                                                            prompt=self.prompt.encode(), nonce=self.nonce,**options)
                        if arg is True:
                            self.live_controls=None
                            if self.workbench is not None:
                                self.workbench.remote=None
                                if self.workbench.tab=='Files':self.workbench.tab='Terminal'
                    except BaseException:
                        transport.close()
                        raise
                    summary = getattr(transport, 'backend_summary', None)
                    if isinstance(summary, str):
                        self.progress.put(('serial-backend', summary))
                    if self.stop.is_set():
                        self.session.disconnect()
                except BaseException:
                    self.resources.close()
                    self.rx = None
                    raise
            else:
                if self.stop.is_set():
                    self.session.cancel()
                if op == 'sync':
                    result = self.session.sync_linux()
                    self.prompt_noise = False        # the exact echo proved the prompt clean again
                elif op == 'warm-reset':
                    arguments, plan = arg
                    result = self.session.warm_reset(arguments, confirmation=plan['confirmation'])
                elif op == 'exec': result = self.session.exec(arg)
                elif op == 'uart-qual': result = self.session.qualify_uart(*arg)
                elif op == 'input':
                    result = (self.session.input(arg.payload, approved_run=arg)
                              if isinstance(arg, core.ApprovedRunInput) else self.session.input(arg))
                elif op == 'listen': result = self.session.listen(float(arg or 0.5))
                elif op in ('load','go','monitor'):
                    prepared, plan = arg
                    # A monitor payload set reports over the UART after G: every line reaches the log as it lands.
                    extra = ({'publish': lambda line: self.progress.put(('monitor-line', line))}
                             if plan.get('payload_set') == 'monitor' else {})
                    result = self.session.loader(prepared,op,plan['baud'],
                        confirmation=plan['confirmation'],loader_ready=True,**extra)
                elif op in ('dma-load', 'dma-probe'):
                    prepared, plan = arg
                    result = self.session.dma_load(
                        prepared, plan, confirmation=plan['confirmation'], loader_ready=True)
                elif op == 'readtext':
                    if not self.helper:
                        raise ValueError('readtext requires --helper /tmp/NAME/vga_text_read deployed beforehand')
                    result = self.session.readtext(self.helper, text_output=self.text_output)
                elif op == 'bridge-probe':
                    response = self.session.bridge_probe()
                    self.bridge_present = response is not None
                    # Without a bridge the 16 PING bytes reached the shell as noise (n2l_bridge_session.probe):
                    # the prompt is not trusted again until a /sync proves its exact echo.
                    self.prompt_noise = response is None and self.session.status.mode == 'linux'
                    self.bridge_info = {'version': response.data & 0xFF, 'mode': (response.data >> 8) & 0xFF} if response else {}
                    result = {'bridge': self.bridge_present, 'version': self.bridge_info.get('version')}
                elif op == 'bridge':
                    self._bridge_timing = None
                    self.live_controls.jtag_settings = self.jtag_settings
                    result = self.session.bridge(controls=self.live_controls,
                                                 publish=self._publish_bridge)
                elif op == 'mailbox-files':
                    from . import n2l_mailbox_session
                    result = n2l_mailbox_session.run(self.session, self.live_controls,
                        lambda kind, value: self.progress.put(('live-'+kind, value)))
                    if self.session._bridge_presence == self.session._bridge_provenance():
                        self.bridge_present = True
                        self.bridge_info = {'version': result['bridge_version']}
                        self.prompt_noise = False
                elif op == 'mailbox-hello':
                    from . import n2l_mailbox_session
                    result = n2l_mailbox_session.hello_diagnostic(self.session,
                        lambda kind, value: self.progress.put(('live-'+kind, value)))
                    if self.session._bridge_presence == self.session._bridge_provenance():
                        self.bridge_present = True
                        self.bridge_info = {'version': result['bridge_version']}
                        self.prompt_noise = False
                elif op == 'window-probe':
                    from . import n2l_window_probe
                    result = n2l_window_probe.run(self.session, arg,
                        lambda kind, value: self.progress.put(('live-'+kind, value)))
                    if self.session._bridge_presence == self.session._bridge_provenance():
                        self.bridge_present = True
                        self.bridge_info = {'version': result['bridge_version']}
                        self.prompt_noise = False
                elif op in ('live', 'workbench'):
                    data, plan = arg
                    entry = self.session.live if op == 'live' else self.session.workbench
                    result = entry(data, plan['sha256'], plan['guest'],
                        confirmation=plan['confirmation'], controls=self.live_controls,
                        console_input=plan['console_input'],
                        publish=lambda kind, value: self.progress.put(('live-'+kind, value)))
                elif op in core.PROGRAM_OPS or op == 'upload-workbench':
                    data, plan = arg
                    candidate = self.session_output / f'program-{self.program_number:04d}'
                    self.program_number += 1
                    candidate.mkdir()
                    evidence = candidate
                    (evidence / 'program.elf').write_bytes(data)
                    (evidence / 'plan.json').write_text(core.json.dumps(plan, indent=2)+'\n')
                    if op == 'upload-workbench':
                        result = self.session.upload_workbench(data, plan['sha256'], plan['guest'], confirmation=plan['confirmation'])
                    elif op == 'upload-program':
                        result = self.session.upload_program(data, plan['sha256'], plan['guest'], confirmation=plan['confirmation'])
                    else:
                        result = self.session.run_program(data, plan['sha256'], plan['guest'], plan['argv'],
                                                          confirmation=plan['confirmation'], budget=plan['whole_seconds'])
                    (evidence / 'result.json').write_text(core.json.dumps(result, indent=2)+'\n')
                else: raise ValueError('unknown operation')
                if op in ('exec', 'run-program'):
                    body = result if op == 'exec' else result['body']
                    command = arg if op == 'exec' else 'run-program ' + arg[1]['guest']
                    self.progress.put(('body', (command, body)))
                if op in ('sync', 'exec', 'run-program'):
                    if self.helper and not self.stop.is_set():
                        self.progress.put(('sampling', None))
                        try:
                            sample = self.session.readtext(self.helper, text_output=self.text_output)
                            self.progress.put(('sample', sample))
                        except Exception as exc:
                            self.progress.put(('sample-error', str(exc)))
                    else:
                        self.progress.put(('sample-error', 'helper not configured or operation cancelled'))
        except Exception as exc:
            error = str(exc)
            if evidence is not None:
                (evidence / 'result.json').write_text(core.json.dumps({'status': 'fail', 'error': error}, indent=2)+'\n')
        finally:
            transcript = b''
            if self.rx and not self.rx.closed:
                end = self.rx.tell()
                self.rx.seek(max(offset, end - 4096))
                transcript = self.rx.read()
                self.rx.seek(end)
            self.messages.put((op, result, error, transcript))

    def _publish_bridge(self, kind, value):
        """One complete pending frame; other progress keeps its existing ordering."""
        if kind == 'frame-timing':
            self._bridge_timing = dict(value)
        elif kind == 'grid':
            if type(value) is not bytes or len(value) != 2400:
                raise ValueError('bridge publication requires one complete2400-byte frame')
            with self._bridge_frame_lock:
                queued = self._bridge_latest is not None
                self._bridge_latest = (value, self._bridge_timing, self.session, self.operation_id)
                if not queued:
                    self.progress.put(('bridge-latest-grid', None))
        else:
            self.progress.put(('live-'+kind, value))

    def poll(self):
        while True:
            try:
                kind, value = self.progress.get_nowait()
            except queue.Empty:
                break
            frame_timing = None
            if kind == 'bridge-latest-grid':
                with self._bridge_frame_lock:
                    latest, self._bridge_latest = self._bridge_latest, None
                if latest is None:
                    continue
                value, frame_timing, owner, operation = latest
                if owner is not self.session or operation != self.operation_id:
                    continue
                kind = 'live-grid'
            if self.workbench and kind.startswith('live-'):
                self.workbench.remote_event(kind[5:], value)
                record_data_uploads(self.workbench, self.session)
            if kind == 'body': self.model.command_output(*value)
            elif kind == 'monitor-line': self.model.log.append('MONITOR ' + visible(value))
            elif kind == 'serial-backend': self.model.log.append('Serial link: ' + visible(value))
            elif kind == 'sampling': self.model.sample_state = 'sampling; previous grid stale'
            elif kind == 'sample': self.model.apply_text(value)
            elif kind == 'sample-error':
                self.model.sample_state = 'stale: ' + value
                self.model.log.append('VGA sample failed: ' + value)
            elif kind == 'live-grid':
                text = live_wire.glyphs(value)
                self.model.rows = [text[i:i+80] for i in range(0,2400,80)]
                self.model.sample_state = 'live sampled actual memory'
                self.model.sample_time = time.strftime('%H:%M:%S')
                self.model.text_provenance = 'live read-only text-memory cells; CP437 display'
                self.model.frame_updates += 1
                self.model.frame_time = time.monotonic()
                self.model.frame_timing = frame_timing
                if frame_timing is not None:
                    self.model.frame_timing = dict(frame_timing, operation=self.operation_id)
                    self.session.event('bridge-frame-ui-delivery', frame=frame_timing['frame'],
                                       frame_identity=frame_timing['frame_identity'],
                                       delivered_at=self.model.frame_time,
                                       request_to_delivery_ms=(self.model.frame_time - frame_timing['request_started_at']) * 1000,
                                       receipt_to_delivery_ms=(self.model.frame_time - frame_timing['received_at']) * 1000)
            elif kind == 'live-keyboard': self.model.log.append(visible(value))
            elif kind == 'live-ping': self.model.ping_time = value
            elif kind == 'live-frame-dropped': self.model.frames_dropped = value
            elif kind == 'live-stale': self.model.sample_state = 'stale: '+value
            elif kind == 'live-text': self.model.log.append('UART ' + visible(value))
            elif kind == 'live-ready' and isinstance(value, dict) and 'token' in value:
                self.bridge_info = {**self.bridge_info, **value}       # token/version/mode for the Bridge chip
                self.model.ping_time = time.monotonic()                 # the claim was a PING
                self.model.log.append(f"BRIDGE mirror live (token {value['token']}); keyboard mode (VGA tab) sends PS/2 scancodes; Return releases")
            elif kind == 'live-ready' and isinstance(value, str) and value.startswith('Mailbox Files'):
                self.model.sample_state = 'stale: VGA paused for Files'
                self.model.log.append(value)
            elif kind == 'live-ready': self.model.log.append('WORKBENCH IDLE; Files actions are explicit' if self.workbench and self.workbench.remote else 'LIVE new child shell; Ctrl-] exits; Ctrl-C goes to guest')
            elif kind == 'live-exited':
                self.model.sample_state = 'stale: bridge released' if isinstance(value, str) and value.startswith('bridge') else 'stale: live relay exited'
                self.model.log.append(value)
            elif kind == 'live-discarded': self.model.log.append(f'Live exit: {value} accepted unsent bytes discarded; never replayed')
            elif kind == 'live-quarantine':
                self.model.sample_state = 'stale; guest quarantine possible'
                self.model.log.append(value)
                self.live_blocked = True
        if self.session:
            self.model.status = core.Status(**self.session.status.as_dict())
            if not self.session.rx.closed and not self.session.tx.closed:
                self.model.observe(time.monotonic(),self.session.rx.tell(),self.session.tx.tell())
        if self.busy and not self.thread.is_alive():
            self.thread.join()
            self.thread = None
            # The snapshot above can predate the worker's last status change (for
            # example a fault just before it returned). Observers of the finished
            # operation must see its final status, not the previous tick's.
            if self.session:
                self.model.status = core.Status(**self.session.status.as_dict())
            op, result, error, transcript = self.messages.get_nowait()
            self.results[op] = {'result': result, 'error': error, 'at': time.monotonic()}
            if self.lifecycle:
                self.lifecycle('finished', self.operation_id, op, result, error)
            if not self.session:
                self.model.status.health = 'ok'
                try:core.guest_connect_check(self.port)
                except core.ConsoleError as exc:
                    self.model.status.health='quarantined'
                    self.model.status.fault=str(exc)
            if transcript:
                self.model.log.extend('UART ' + visible(line) for line in transcript.decode('ascii', 'backslashreplace').splitlines())
            if error:
                self.refresh_left = 0
                self.model.sample_state = 'stale after failed operation'
                if op in ('mailbox-hello', 'window-probe'):
                    self.bridge_present, self.bridge_info = None, {}
                if op in ('live','workbench','bridge','mailbox-files','mailbox-hello','window-probe') and not (op in ('bridge', 'mailbox-files', 'mailbox-hello', 'window-probe') and self.session.status.health == 'ok'):
                    if op in ('workbench', 'mailbox-files') and self.workbench:
                        self.workbench.remote_event('file-uncertain', error)
                        self.workbench.remote_event('child-uncertain', error)
                    self.live_blocked = True
                    error += '; guest state unresolved, no reconnect/sync; retain events and live owner'
                if op == 'readtext' and self.model.text_provenance != 'none':
                    self.model.text_provenance = 'stale after failed read: ' + self.model.text_provenance
                self.model.log.append('ERROR ' + error)
            elif op == 'readtext':
                self.model.apply_text(result)
                self.refresh_at = time.monotonic() + 5.0
            elif isinstance(result, dict) and result.get('mode') == 'monitor':
                self.model.log.append(f"{op}: complete — monitor {result['summary']}"
                                      f"{'' if result['report']['echo'] else ' (uart echo byte not observed)'}"
                                      f" in {result.get('seconds', 0):.1f} s; mode monitor (Linux needs the boot ROM again)")
            else:
                self.model.log.append(f'{op}: complete')
            self.model.log = self.model.log[-100:]
        if self.refresh_left and not self.busy and not self.closing and time.monotonic() >= self.refresh_at:
            self.refresh_left -= 1
            self.submit('readtext')
        self.model.log = self.model.log[-100:]

    def cancel(self):
        self.pending_program = None
        self.refresh_left = 0
        self.stop.set()
        if self.session:
            self.session.cancel()
        self.model.log.append('cancel requested; no guest interrupt sent; target state unknown')

    def disconnect(self):
        self.pending_program = None
        self.closing = True
        self.refresh_left = 0
        self.model.sample_state = 'stale: disconnected'
        self.stop.set()
        if self.model.text_provenance != 'none' and not self.model.text_provenance.startswith('stale: '):
            self.model.text_provenance = 'stale: ' + self.model.text_provenance
        if self.busy:
            self.cancel()
        try:
            if self.thread:
                self.thread.join(timeout=6)
                if self.thread.is_alive():
                    raise core.ConsoleError('worker has not stopped; reconnect refused')
                self.poll()
            if self.session:
                try:
                    self.session.disconnect()
                finally:
                    self.model.status = core.Status(**self.session.status.as_dict())
                    if self.session.status.connection == 'closed':
                        self.session = None
                        self.bridge_present, self.bridge_info = None, {}
                    self.resources.close()
                    self.rx = None
            else:
                self.resources.close()
                self.rx = None
        finally:
            # Retain the exact unresolved Session/transport even after its worker exits.
            self.model.sample_state = 'stale: disconnected'
            self.closing = ((self.thread is not None and self.thread.is_alive()) or
                            (self.session is not None and self.session.status.connection == 'close-unknown'))

    def command(self, line):
        self.refresh_left = 0
        pending, self.pending_program = self.pending_program, None
        if not line:
            return True
        name, _, arg = line.partition(' ')
        if name == '/warm-reset':
            if self.busy or self.closing or self.live_blocked:
                raise core.Busy('complete explicit relay handback before reset planning')
            from . import n2l_console_reset
            self.pending_program = n2l_console_reset.read_plan(core.shlex.split(arg))
            self.model.log.append(core.json.dumps(self.pending_program[1], sort_keys=True))
            self.model.log.append('/confirm '+self.pending_program[1]['confirmation'])
            return True
        if name == '/console-input':
            if self.busy or self.closing:
                raise core.Busy('console input contract cannot change during an operation')
            self.console_input=live_session.input_contract(arg)
            self.model.log.append('Console input contract: '+arg+' (must match qualified deployment; next plan requires confirmation)')
            return True
        if name in ('/load','/go','/monitor'):
            if self.busy or self.closing:
                raise core.Busy('busy: loader plan refused, nothing queued')
            from . import n2l_console_loader
            self.pending_program=n2l_console_loader.read_plan(name[1:],core.shlex.split(arg),self.prompt)
            self.model.log.append(core.json.dumps(self.pending_program[1],sort_keys=True))
            self.model.log.append('/confirm '+self.pending_program[1]['confirmation'])
            return True
        if name in ('/dma-load', '/dma-probe'):
            if self.busy or self.closing:
                raise core.Busy('busy: DMA loader plan refused, nothing queued')
            from . import n2l_console_dma
            self.pending_program = (
                n2l_console_dma.read_probe_plan(core.shlex.split(arg))
                if name == '/dma-probe' else
                n2l_console_dma.read_plan(core.shlex.split(arg)))
            self.model.log.append(core.json.dumps(self.pending_program[1], sort_keys=True))
            self.model.log.append('/confirm ' + self.pending_program[1]['confirmation'])
            return True
        if name == '/bridge-probe':
            if self.busy or self.closing:
                raise core.Busy('busy: bridge probe refused, nothing queued')
            self.submit('bridge-probe')
            return True
        if name == '/mailbox-hello':
            if arg:
                raise ValueError('/mailbox-hello takes no arguments')
            if self.busy or self.closing or self.live_blocked:
                raise core.Busy('busy: mailbox HELLO refused, nothing queued')
            self.submit('mailbox-hello')
            return True
        if name == '/window-probe':
            from . import n2l_window_probe
            plan = n2l_window_probe.read_plan(core.shlex.split(arg))
            if self.busy or self.closing or self.live_blocked:
                raise core.Busy('busy: window probe refused, nothing queued')
            self.submit('window-probe', plan)
            return True
        if name == '/uart-qual':
            from . import n2l_uart_qual
            arguments = core.shlex.split(arg)
            if len(arguments) != 5:
                raise ValueError('/uart-qual HELPER SHA256 rx|tx|duplex COUNT SEED')
            helper, sha256, mode, count_text, seed_text = arguments
            if not count_text.isdecimal() or not seed_text.isdecimal():
                raise ValueError('/uart-qual COUNT and SEED must be decimal')
            count, seed = int(count_text), int(seed_text)
            n2l_uart_qual.validate(helper, sha256, mode, count, seed)
            self.submit('uart-qual', (helper, sha256, mode, count, seed))
            return True
        if name == '/bridge':
            if self.busy or self.closing or self.live_blocked:
                raise core.Busy('busy: bridge mode refused, nothing queued')
            self.live_controls = live_session.Controls()
            self.submit('bridge')
            return True
        if name in ('/upload-program', '/run-program', '/live', '/workbench', '/upload-workbench'):
            if self.busy or self.closing:
                raise core.Busy('busy: program plan refused, nothing queued')
            arguments=core.shlex.split(arg)
            if name in ('/workbench','/upload-workbench'):
                if self.workbench_api is None:
                    try:
                        from . import n2l_workbench_session, n2l_workbench_wire, n2l_workbench_child_wire
                    except ImportError as exc:
                        raise ValueError('matched root workbench modules must be integrated first') from exc
                    self.workbench_api=(n2l_workbench_session,n2l_workbench_wire,n2l_workbench_child_wire)
                operation='workbench' if name=='/workbench' else 'upload-program'
                self.pending_program=self.workbench_api[0].read_plan(core,operation,arguments,console_input=self.console_input)
            else:
                self.pending_program=core.read_program_plan('run-program' if name=='/live' else name[1:],arguments)
                if name == '/live':
                    data, plan = self.pending_program
                    if plan['argv']: raise ValueError('/live ELF SHA GUEST takes no additional arguments')
                    self.pending_program=(data,live_session.plan(core,data,plan['sha256'],plan['guest'],console_input=self.console_input))
            self.model.log.append(core.json.dumps(self.pending_program[1], sort_keys=True))
            self.model.log.append('/confirm '+self.pending_program[1]['confirmation'])
            return True
        if name == '/confirm':
            if pending is None or arg != pending[1]['confirmation']:
                raise ValueError('exact pending program plan confirmation required')
            if pending[1]['op']=='live': self.live_controls = live_session.Controls()
            elif pending[1]['op']=='workbench':
                if self.workbench is None or not hasattr(self.session,'workbench'):
                    raise ValueError('matched workbench Session/UI integration unavailable')
                api,file_wire,child_wire=self.workbench_api
                controls=api.WorkbenchControls()
                self.workbench.attach_remote(controls,file_wire,child_wire)
                self.live_controls=controls
            self.submit(pending[1]['op'], pending)
            return True
        if name == '/quit':
            self.disconnect()
            return False
        if name == '/cancel': self.cancel()
        elif name == '/disconnect': self.disconnect()
        elif name == '/status': self.model.log.extend(self.model.header())
        elif name == '/help':
            self.model.log.append('/warm-reset DEPLOYMENT_JSON APPROVED_SHA256 HELPER_ELF; /confirm DIGEST (one request, no reload)')
            self.model.log.append('/connect /connect-passive /sync /listen /readtext /refresh N /input LINE /key HEX /cancel /disconnect /quit')
            self.model.log.append('/upload-program ELF SHA GUEST; /run-program ELF SHA GUEST [ARGS]; /confirm DIGEST')
            self.model.log.append('/load or /go PROFILE SHA BINDING FIRMWARE KERNEL DTB ROOTFS BAUD LOADER_READY; /confirm DIGEST (external loader only)')
            self.model.log.append('/dma-load FW SHA KERNEL SHA DTB SHA LOADER_READY [READBACK]; /confirm DIGEST (selected N2DMA production image)')
            self.model.log.append('/dma-probe BAD_CRC_RETRY|WRONG_DIGEST FW SHA KERNEL SHA DTB SHA LOADER_READY [READBACK]; /confirm DIGEST')
            self.model.log.append('/uart-qual /tmp/NAME/uart_qual SHA256 rx|tx|duplex COUNT SEED (direct Linux ttyS0 bytes)')
            self.model.log.append('/mailbox-hello (one bounded HELLO/SEQ and checked bridge release; no Files OPEN)')
            self.model.log.append('/window-probe OFFSET BYTES SEED (idle shared-window pattern write/readback, verified restore; no replay)')
            self.model.log.append('/monitor PROFILE SHA BINDING MONITOR_BIN BAUD LOADER_READY (monitor profile: load, G, UART report; before Linux); /confirm DIGEST')
            self.model.log.append('/upload-workbench ELF SHA GUEST (upload only); /workbench ELF SHA GUEST (new IDLE session)')
            self.model.log.append('/console-input legacy|persistent-v1 (select known deployed console contract before planning live/workbench)')
            self.model.log.extend(op + ': unsupported: ' + reason for op, reason in core.UNSUPPORTED.items())
        elif name == '/refresh':
            count = int(arg)
            if not 1 <= count <= 30:
                raise ValueError('/refresh COUNT: 1..30 samples, five seconds between completions')
            self.submit('readtext')
            self.refresh_left = count - 1
        elif name == '/connect-passive':
            if arg:raise ValueError('/connect-passive takes no arguments')
            self.submit('connect',True)
        elif name in ('/connect', '/sync', '/listen', '/readtext'):
            self.submit(name[1:], arg)
        elif name == '/input': self.submit('input', (arg + '\n').encode('ascii'))
        elif name == '/key': self.submit('input', bytes.fromhex(arg))
        elif name.startswith('/'):
            raise ValueError('unknown command; /connect /sync /listen /readtext /refresh N /input LINE /key HEX /monitor /cancel /disconnect /quit')
        else: self.submit('exec', line)
        return True


def record_data_uploads(workbench, session):
    """One `data-upload` evidence record per successfully published HOST data snapshot.

    Host-only: the record names the live owner, job, snapshot path/sha256/bytes, mode,
    requested destination and the published path; nothing is sent to the guest.
    """
    if workbench is None or session is None:
        return 0
    written = 0
    while getattr(workbench, 'data_uploads', None):
        item = workbench.data_uploads.pop(0)
        owner = (getattr(session, 'live_state', None) or {}).get('owner')
        session.event('data-upload', owner=owner, job=item['job'], path=item['path'], sha256=item['sha256'],
                      bytes=item['bytes'], mode=item['mode'], destination=item['destination'],
                      published=item['published'], published_sha256=item['published_sha256'],
                      published_bytes=item['published_bytes'])
        written += 1
    return written


def bridge_actions(controller):
    """UI permissions only; existing controller operations retain authority."""
    s=controller.model.status
    native_unknown=s.connection=='close-unknown'
    quarantined=getattr(controller,'live_blocked',False) or s.health=='quarantined'
    passive=getattr(getattr(controller,'session',None),'passive_only',False)
    idle=not controller.busy and not getattr(controller,'closing',False)
    disconnected=s.connection in ('disconnected','closed')
    if disconnected:
        try:core.guest_connect_check(getattr(controller,'port',s.port))
        except core.ConsoleError:quarantined=True
    reason=('Native owner unresolved; no reopen' if native_unknown else
            'Guest state unresolved; read-only observation only')
    return {
        'connect': (idle and not native_unknown and not quarantined and disconnected,
                    reason if native_unknown or quarantined else 'Disconnect first; connection must be idle'),
        'disconnect': (idle and not native_unknown and s.connection=='connected' and s.mode not in ('live', 'bridge', 'files'),
                       'Native close only; guest quarantine remains' if quarantined else
                       'Use Return for a live relay; wait for operations'),
        'recover': (idle and not native_unknown and ((disconnected and quarantined) or
                    (s.connection=='connected' and s.health!='faulted' and
                     (passive or (s.mode=='linux' and s.health=='ok' and not quarantined)))),
                    reason if native_unknown else 'Read-only observation only; never sync or clear quarantine'),
        'restart': (True, 'Reset local UI view only; no reconnect or FPGA reset')}


def bridge_action(controller, action):
    allowed,reason=bridge_actions(controller)[action]
    if not allowed:
        controller.model.log.append(reason)
        return
    if action=='connect':controller.command('/connect')
    elif action=='disconnect':controller.disconnect()
    elif action=='recover':
        controller.command('/connect-passive' if controller.model.status.connection in ('disconnected','closed') else '/listen 0.5')
    else:controller.model.log.append('UI view restarted; connection and guest unchanged')


def connected_live(session, data, plan):
    """CLI `live` operation: the same Controller and existing Session, shown in the Textual app.

    The UI must be proven available before anything reaches the guest: the relay is started
    only after the app has been built, and a UI failure never leaves the relay running."""
    import importlib.util
    if importlib.util.find_spec('textual') is None:
        raise core.ConsoleError('CLI live needs Textual in this interpreter; run it with '
                                'workdir/dashboard/venv/bin/python (the relay was not started)')
    from src.nand2linux.tools import n2l_console_app
    ctl=Controller(port=session.status.port)
    ctl.session=session
    ctl.live_controls=live_session.Controls()
    workbench=Workbench(Path.cwd())
    app=n2l_console_app.build_app(ctl, workbench)   # before the guest is touched
    try:
        ctl.submit('live',(data,plan))
        app.run()
    finally:
        refused=n2l_console_app.shutdown(ctl, workbench)
    if refused:raise core.ConsoleError(refused)      # never report a clean exit over a refused disconnect
    if session.status.health=='faulted':raise core.ConsoleError(session.status.fault)
    return {'live':'exited','status_after':session.status.as_dict()}


def plan():
    return {'mode': 'PLAN_ONLY_NO_DEVICE', 'ui': 'textual (n2l_console_app.py); there is no curses renderer',
            'connect': 'explicit /connect; never automatic',
            'tabs': ['Terminal', 'HOST', 'Build', 'Files'],
            'core': core.plan()}


def main(argv=None):
    """`n2l_tui` compatibility entry: plan offline, otherwise start the Textual console app."""
    ap = argparse.ArgumentParser(description=__doc__, add_help=False)  # --help belongs to the app's parser
    ap.add_argument('--plan', action='store_true')
    a, rest = ap.parse_known_args(argv)
    if a.plan and not rest:
        print(json.dumps(plan(), indent=2)); return 0
    from src.nand2linux.tools import n2l_console_app
    return n2l_console_app.main(list(argv) if argv is not None else None)


if __name__ == '__main__':
    raise SystemExit(main())
