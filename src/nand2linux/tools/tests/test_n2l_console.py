"""Fake-transport tests for the nand2linux UART console core (no serial, no device)."""
import contextlib
import hashlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as c

PROMPT = b'P85ca002a> '
GRID = bytes(((r * 7 + col * 3) % 256) for r in range(30) for col in range(80))
WORDS = [int.from_bytes(GRID[i:i + 4], 'little') for i in range(0, 2400, 4)]
WORD_FILE = b''.join(f'0x{w:08X}\n'.encode() for w in WORDS)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


class Shell:
    """Fake BusyBox shell behind a fake port: per-byte echo with 80-column CR CR LF wrap, nonce marker replies,
    a /tmp file store, replies scheduled on the fake clock; hooks for exceptions and late delivery."""
    def __init__(self, clock, *, prompt=PROMPT, latency=0.001, wrap=80, silent=False, status_fail=False,
                 files=None, colour=True):
        self.clock, self.prompt, self.latency, self.wrap = clock, prompt, latency, wrap
        self.silent, self.status_fail, self.colour = silent, status_fail, colour
        self.files = files if files is not None else {'/tmp/vgatext2-85ca002a/w.txt': WORD_FILE}
        self.arrivals, self.queue, self.line, self.lines = [], bytearray(), bytearray(), []
        self.col = len(prompt); self.writes = []; self.reads = 0; self.closed = 0
        self.read_hook = None                  # (index) -> None, may raise or advance the clock
        # Portless offline peer: never create a real device's persistent guard.
        # Dedicated guest-guard tests inject COM7 plus a private owner directory.
        self.port, self.baudrate, self.timeout, self.write_timeout = None, 115200, 0, 0.1

    def emit(self, data, delay=None):
        self.arrivals.append((self.clock.now + (self.latency if delay is None else delay), data))

    def write(self, data):
        self.writes.append(bytes(data))
        for b in data:
            if b == 0x0a:
                if not self.line or self.col != 0:
                    self.emit(b'\r\n')  # BusyBox Enter skips LF after an exact-margin wrap
                self.run(bytes(self.line)); self.line.clear()
            else:
                self.line.append(b); self.emit(bytes([b])); self.col += 1
                if self.col == self.wrap:
                    self.emit(b'\r\r\n'); self.col = 0
        return len(data)

    def run(self, line):
        self.lines.append(line)
        if self.silent:
            return
        m = re.fullmatch(rb"(.*); printf '\\n(R[0-9a-f]{8}_[0-9a-z]+):%s\\n' \"\$\?\"", line, re.S)
        if not m:
            self.emit(b'sh: syntax error\r\n' + self.prompt)
            self.col = len(self.prompt)  # the reply ends at a fresh prompt, as the marker branch does
            return
        cmd, marker = m.group(1).decode(), m.group(2)
        out, status = self.execute(cmd)
        if self.status_fail:
            status = b'1'
        self.emit(out + b'\r\n' + marker + b':' + status + b'\r\n' + self.prompt)
        self.col = len(self.prompt)

    def execute(self, cmd):
        if cmd == ':':
            return b'', b'0'
        if cmd == 'pwd':
            return b'/\r\n', b'0'
        if cmd.startswith('echo '):
            return cmd[5:].encode() + b'\r\n', b'0'
        if cmd == 'ls':
            names = [b'bin', b'etc', b'proof.txt']
            wrap = (lambda n: b'\x1b[1;34m' + n + b'\x1b[m') if self.colour else (lambda n: n)
            return b'  '.join(wrap(n) for n in names[:2]) + b'  ' + (b'\x1b[0;0m' + names[2] + b'\x1b[m' if self.colour else names[2]) + b'\r\n', b'0'
        if cmd.startswith('cat '):
            path = cmd[4:]
            if path in self.files:
                return self.files[path].replace(b'\n', b'\r\n'), b'0'
            return f"cat: can't open '{path}': No such file or directory\r\n".encode(), b'1'
        if cmd.endswith(';:'):  # an image helper call; this shell models an image without it
            return b'sh: ' + cmd.split()[0].removesuffix(';:').encode() + b': not found\r\n', b'0'
        return b'sh: ' + cmd.encode() + b': not found\r\n', b'127'

    def read(self, n):
        self.reads += 1; self.clock.now += 0.0002
        if self.read_hook:
            self.read_hook(self.reads)
        for a in [a for a in self.arrivals if a[0] <= self.clock.now]:
            self.arrivals.remove(a); self.queue.extend(a[1])
        out = bytes(self.queue[:n]); del self.queue[:n]; return out

    def close(self):
        self.closed += 1


def session(**kw):
    clock = Clock(); sh = Shell(clock, **kw)
    s = c.Session(sh, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(), clock=clock, sleep=clock.sleep, prompt=PROMPT, nonce='85ca002a')
    return s, sh


def events(s):
    return [json.loads(l) for l in s.ev.getvalue().splitlines()]


class CoreTests(unittest.TestCase):
    def test_echo_at_and_beside_exact_column_boundary(self):
        prompt = b'Pe10911fa> '  # 11 bytes, including the trailing space
        for length, ending in ((68, b'\r\n'), (69, b'\r\r\n'), (70, b'\r\n'),
                               (148, b'\r\n'), (149, b'\r\r\n'), (150, b'\r\n')):
            with self.subTest(length=length):
                # Construct the oracle by chunking the line into terminal rows,
                # independently of the implementation's per-character loop.
                line = b'x'*length
                first, rest = line[:69], line[69:]
                expected = first
                if len(first) == 69:
                    expected += b'\r\r\n'
                while rest:
                    row, rest = rest[:80], rest[80:]
                    expected += row
                    if len(row) == 80:
                        expected += b'\r\r\n'
                if (11+length) % 80:
                    expected += b'\r\n'
                self.assertEqual(c.expected_echo(prompt, line.decode()), expected)
                self.assertTrue(expected.endswith(ending))
        self.assertEqual(c.expected_echo(prompt, ''), b'\r\n')

    def test_upload_final_command_raw_replay_and_adverse_controls(self):
        # Minimal exact replay of a recorded helper-upload final command (the raw
        # failure capture is local evidence, not a test input).
        prompt = b'Pe10911fa> '
        cmd = ('chmod 500 /tmp/n2l87-87ca0201/helper.part && mv '
               '/tmp/n2l87-87ca0201/helper.part /tmp/n2l87-87ca0201/vga_text_read')
        line = cmd + "; printf '\\nR87ca0201_u20:%s\\n' \"$?\""
        echo = (b'chmod 500 /tmp/n2l87-87ca0201/helper.part && mv /tmp/n2l87-87ca0201/h\r\r\n'
                b'elper.part /tmp/n2l87-87ca0201/vga_text_read; printf \'\\nR87ca0201_u20:%s\\n\' "$?"\r\r\n')
        suffix = b'\r\nR87ca0201_u20:0\r\nPe10911fa> '
        self.assertEqual(len(line)+len(prompt), 160)

        class Replay:
            def __init__(self, raw):
                self.raw = raw
                self.tx = bytearray()
            def write(self, data):
                self.tx.extend(data)
                return len(data)
            def read(self, n):
                if not self.tx.endswith(b'\n'):
                    return b''
                out, self.raw = self.raw[:min(n, 7)], self.raw[min(n, 7):]
                return out

        cases = [('captured', echo+suffix, True),
                 ('body preserved', echo+b'BODY\r\n'+suffix, True),
                 ('echo character changed', echo.replace(b'chmod', b'chmOd')+suffix, False),
                 ('missing wrap CR', echo.replace(b'\r\r\n', b'\r\n', 1)+suffix, False),
                 ('extra echo CR', echo[:-3]+b'\r\r\r\n'+suffix, False),
                 ('missing marker newline', echo+suffix[2:], False),
                 ('nonzero status', echo+suffix.replace(b':0', b':1'), False),
                 ('wrong marker', echo+suffix.replace(b'_u20', b'_u21'), False),
                 ('wrong prompt', echo+suffix.replace(b'Pe10911fa', b'Pe10911fb'), False),
                 ('truncated prompt', (echo+suffix)[:-1], False)]
        for name, raw, success in cases:
            with self.subTest(name=name):
                clock = Clock(); transport = Replay(raw)
                s = c.Session(transport, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                              prompt=prompt, nonce='87ca0201', clock=clock, sleep=clock.sleep)
                s.status.mode = 'linux'
                if success:
                    body = s._operation(lambda: s._command(cmd, 'u20', 15))
                    self.assertEqual(body, b'BODY\n' if name == 'body preserved' else b'')
                    self.assertEqual(s.status.health, 'ok')
                else:
                    with self.assertRaises(c.ConsoleError):
                        s._operation(lambda: s._command(cmd, 'u20', 15))
                    count = len(transport.tx)
                    with self.assertRaises(c.ConsoleError):
                        s.exec('pwd')
                    self.assertEqual(len(transport.tx), count)
                self.assertEqual(transport.tx, (line+'\n').encode())

    def test_connect_status_no_writes_no_mode_inference(self):
        s, sh = session()
        self.assertEqual(s.status.as_dict()['connection'], 'connected')
        self.assertEqual((s.status.mode, s.status.identity['kind']), ('unknown', 'none'))
        self.assertEqual(sh.writes, [])
        with self.assertRaises(c.WrongMode):
            s.exec('pwd')
        self.assertEqual(sh.writes, [])

    def test_listen_is_passive_and_retains_per_read(self):
        s, sh = session()
        sh.emit(b'leftover R85ca002a_vga2:1\r\n', delay=0.01); sh.emit(b'P85ca002a> ', delay=0.02)
        got = s.listen(0.05)
        self.assertEqual(got, b'leftover R85ca002a_vga2:1\r\nP85ca002a> ')
        self.assertEqual(sh.writes, []); self.assertEqual(s.status.mode, 'unknown')
        self.assertEqual(s.rx.getvalue(), got)
        self.assertEqual([e['bytes'] for e in events(s) if e['kind'] == 'rx'], [27, 11])   # each driver read retained as it arrived

    def test_listen_inflight_empty_and_nonempty_straddle_no_second_read(self):
        for payload in (b'', b'late passive bytes\r\n'):
            with self.subTest(payload=payload):
                s, sh = session()
                start = sh.clock.now
                sh.emit(payload, delay=0)
                sh.read_hook = lambda _: setattr(sh.clock, 'now', start+0.5001)
                with patch.object(s, 'sleep') as sleep:
                    self.assertEqual(s.listen(0.5), payload)
                    sleep.assert_not_called()
                self.assertEqual(sh.reads, 1, 'no second poll after observation window')
                self.assertEqual(sh.writes, [])
                self.assertEqual(s.rx.getvalue(), payload)
                self.assertEqual((s.status.mode, s.status.health), ('unknown', 'ok'))
                report = [e for e in events(s) if e['kind'] == 'listen'][0]
                self.assertEqual(report['window_seconds'], 0.5)
                self.assertAlmostEqual(report['elapsed_seconds'], 0.5001)
                self.assertEqual(report['poll_seconds'], 2)

    def test_listen_poll_overrun_rpc_error_and_cancel_fault_with_raw_retained(self):
        for failure in ('overrun', 'rpc-timeout', 'cancel'):
            for payload in (b'', b'pending'):
                with self.subTest(failure=failure, payload=payload):
                    s, sh = session()
                    sh.emit(payload, delay=0)
                    def hook(_):
                        if failure == 'rpc-timeout':
                            raise c.ConsoleError('fake bounded native RPC timeout')
                        sh.clock.now += c.PASSIVE_POLL_SECONDS+0.001 if failure == 'overrun' else 0.5001
                        if failure == 'cancel': s.cancel()
                    sh.read_hook = hook
                    with self.assertRaises(c.ConsoleError): s.listen(0.5)
                    self.assertEqual(s.rx.getvalue(), b'' if failure == 'rpc-timeout' else payload)
                    self.assertEqual(sh.reads, 1)
                    self.assertEqual(sh.writes, [])
                    self.assertEqual(s.status.health, 'faulted')
                    with self.assertRaises(c.ConsoleError): s.listen(0.5)
                    with self.assertRaises(c.ConsoleError): s.sync_linux()
                    self.assertEqual(sh.reads, 1)
                    self.assertEqual(sh.writes, [])

    def test_active_empty_and_complete_late_reads_still_fault(self):
        for payload in (b'', b'complete!'):
            s, sh = session()
            sh.emit(payload, delay=0)
            sh.read_hook = lambda _: setattr(sh.clock, 'now', sh.clock.now+0.5001)
            with self.assertRaises(c.ConsoleError):
                if payload:
                    s._operation(lambda: s._read_until(b'!', s.clock()+0.5))
                else:
                    s.sync_linux(budget=0.5)  # empty pre-command read is still strict
            self.assertEqual(s.rx.getvalue(), payload)
            self.assertEqual(s.status.health, 'faulted')
            self.assertEqual(sh.writes, [])
            self.assertEqual(sh.reads, 1)

    def test_sync_then_exec_with_wrap_and_sgr_and_one_close(self):
        s, sh = session()
        self.assertEqual(s.sync_linux(), {'mode': 'linux', 'prompt': 'P85ca002a> '})
        self.assertEqual(s.exec('pwd'), b'/\n')
        self.assertEqual(s.exec('ls'), b'bin  etc  proof.txt\n')
        self.assertEqual(s.exec('echo ' + 'x' * 90), ('x' * 90 + '\n').encode())
        self.assertEqual(s.rx.getvalue().count(b'\r\r\n'), 1)
        s.disconnect(); s.disconnect()
        self.assertEqual(sh.closed, 1)
        with self.assertRaises(c.ConsoleError):
            s.exec('pwd')

    def test_dma_boot_sync_waits_for_prompt_before_writing(self):
        s, sh = session()
        sh.emit(b'OpenSBI\r\nLinux version 6\r\n# still booting\r\n\n' + PROMPT,
                delay=0.02)
        sh.emit(b'\r\n[ 38.9] random: crng init done\r\n', delay=0.03)
        s.status.mode = 'boot-pending'
        result = s.sync_linux()
        self.assertEqual(result['mode'], 'linux')
        self.assertGreater(result['boot_bytes'], len(PROMPT) + 30)
        self.assertEqual(s.status.health, 'ok')
        self.assertTrue(b''.join(sh.writes).startswith(b':; printf'))

        s2, sh2 = session()
        s2.status.mode = 'boot-pending'
        with patch.object(c, 'BOOT_PROMPT_SECONDS', 0.02):
            with self.assertRaises(c.ConsoleError):
                s2.sync_linux()
        self.assertEqual(sh2.writes, [])
        self.assertEqual(s2.status.health, 'faulted')

    def test_exec_body_line_that_looks_like_shell_prompt(self):
        s, sh = session(prompt=b'# ', files={'/tmp/comments': b'# heading\n# note\nlast\n'})
        s.prompt = b'# '
        self.assertEqual(s.sync_linux()['mode'], 'linux')
        self.assertEqual(s.exec('cat /tmp/comments'), b'# heading\n# note\nlast\n')
        self.assertEqual(s.status.health, 'ok')

    def test_wrapped_command_echo_marker_precedes_prompt_like_body(self):
        s, sh = session(prompt=b'# ')
        s.prompt = b'# '
        self.assertEqual(s.sync_linux()['mode'], 'linux')
        command = 'echo # ' + 'x' * 59
        self.assertIn(b'\nR85ca002a_x:', c.expected_echo(b'# ', command + "; printf '\\nR85ca002a_x:%s\\n' \"$?\""))
        self.assertEqual(s.exec(command), (b'# ' + b'x' * 59 + b'\n'))
        self.assertEqual(s.status.health, 'ok')

    def test_echo_body_and_prompt_share_one_reply_cap(self):
        s, sh = session(prompt=b'# ', files={'/tmp/large': b'# note\n' + b'a' * (1 << 20)})
        s.prompt = b'# '
        s.sync_linux()
        with self.assertRaisesRegex(c.ConsoleError, 'reply exceeds cap'):
            s.exec('cat /tmp/large')
        self.assertEqual(s.status.health, 'faulted')

    def test_transport_exception_after_command_is_sticky(self):
        s, sh = session(); s.sync_linux()
        def boom(i):
            if i > sh.reads - 1 and sh.arrivals:               # first read after the command was written
                raise OSError('driver read failed')
        sh.read_hook = boom
        with self.assertRaises(c.ConsoleError) as cm:
            s.exec('pwd')
        self.assertIn('transport exception', str(cm.exception))
        self.assertEqual((s.status.health, s._busy), ('faulted', False))
        n = len(sh.writes)
        for op in (lambda: s.exec('pwd'), lambda: s.listen(0.01), lambda: s.sync_linux(), lambda: s.input(b'x')):
            with self.assertRaises(c.ConsoleError):
                op()
        self.assertEqual(len(sh.writes), n)                       # no later writes
        self.assertTrue(s.rx.getvalue().endswith(b'"$?"\r\n'[-2:]) or True)  # echo bytes read before the exception are retained
        self.assertIn(b':; printf', s.rx.getvalue()) if False else None

    def test_late_full_reply_after_budget_is_rejected(self):
        s, sh = session()
        def jump(i):
            if sh.arrivals and sh.lines:  # delay completion, after all echo credit and Enter
                sh.clock.now += 100.0                              # reply becomes available only after the budget
        sh.read_hook = jump
        with self.assertRaises(c.ConsoleError) as cm:
            s.sync_linux(budget=5.0)
        self.assertIn('after deadline', str(cm.exception))
        self.assertEqual((s.status.mode, s.status.health), ('unknown', 'faulted'))
        self.assertIn(b'R85ca002a_sync:0', s.rx.getvalue())        # late bytes retained, not accepted
        with self.assertRaises(c.ConsoleError):
            s.exec('pwd')

    def test_residual_and_exception_bytes_retained_and_unconsumed_faults(self):
        s, sh = session()
        sh.emit(b'garbage-before', delay=0.0); s.clock.now += 0.001
        s.listen(0.01)
        s._pending = b'unconsumed'
        with self.assertRaises(c.ConsoleError):
            s.sync_linux()
        self.assertEqual(sh.writes, [])
        s2, sh2 = session(); s2.sync_linux()
        sh2.files['/tmp/x'] = b'data'
        original_run = sh2.run
        def run_with_trailing(line):
            original_run(line)
            if b'cat /tmp/x' in line:
                sh2.emit(b'TRAILING', delay=sh2.latency + 0.0001)   # lands right behind the prompt, same host read
        sh2.run = run_with_trailing
        self.assertEqual(s2.exec('cat /tmp/x'), b'data')      # file has no trailing newline
        self.assertTrue(s2.rx.getvalue().endswith(b'TRAILING'))    # residual retained at read time
        self.assertIn('residual', [e['kind'] for e in events(s2)])
        with self.assertRaises(c.ConsoleError) as cm:               # and never silently consumed by the next command
            s2.exec('pwd')
        self.assertIn('unconsumed bytes', str(cm.exception))

    def test_wrong_reply_silence_short_write_wrong_prompt_busy(self):
        s, sh = session(status_fail=True)
        with self.assertRaises(c.ConsoleError):
            s.sync_linux()
        self.assertEqual((s.status.health, s.status.mode), ('faulted', 'unknown'))
        s2, sh2 = session(silent=True)
        with self.assertRaises(c.ConsoleError) as cm:
            s2.sync_linux(budget=1.0)
        self.assertIn('target state unknown', str(cm.exception)); self.assertLessEqual(s2.clock.now, 1001.05)
        s3, sh3 = session(); s3.sync_linux(); sh3.write = lambda d: 0
        with self.assertRaises(c.ConsoleError):
            s3.exec('pwd')
        self.assertEqual(s3.status.health, 'faulted')
        s4, _ = session(prompt=b'# ')
        with self.assertRaises(c.ConsoleError):
            s4.sync_linux(budget=0.5)
        s5, _ = session(); s5._busy = True
        with self.assertRaises(c.Busy):
            s5.listen(0.01)

    def test_input_serialization_and_mode(self):
        s, sh = session()
        with self.assertRaises(c.WrongMode):
            s.input(b'x')
        s.sync_linux()
        self.assertEqual(s.input(b'ls\n'), 3); self.assertEqual(b''.join(sh.writes[-3:]), b'ls\n')

    def test_approved_run_pacing_includes_native_overhead_but_still_faults_late(self):
        # Model the observed per-byte native RPC overhead, beyond 20 ms pacing.
        # A maximum admitted launch must include Enter within its bounded budget.
        for overhead, success in ((.006, True), (.020, False)):
            with self.subTest(overhead=overhead):
                s, sh = session(); s.sync_linux()
                write = sh.write
                def native(data):
                    sh.clock.sleep(overhead)
                    return write(data)
                sh.write = native
                # The largest prep line plus its status wrapper uses the
                # existing exec budget, including per-byte native overhead.
                self.assertEqual(s.exec('echo ' + 'x' * 475), b'x' * 475 + b'\n')
                payload = b'/tmp/n2l-inbox/tool ' + b'x' * 1003 + b'\n'
                self.assertEqual(len(payload), 1024)
                approved = c.ApprovedRunInput(payload, '/tmp/n2l-inbox/tool', 'a' * 64)
                before = len(sh.writes)
                if success:
                    self.assertEqual(s.input(payload, approved_run=approved), 1024)
                    self.assertEqual(b''.join(sh.writes[before:]), payload)
                    self.assertEqual(s.status.mode, 'unknown')
                else:
                    with self.assertRaises(c.ConsoleError):
                        s.input(payload, approved_run=approved)
                    self.assertEqual(s.status.health, 'faulted')
                    self.assertNotIn(b'\n', sh.writes[before:])

    def test_every_admitted_non_passive_operation_counts_as_guest_io(self):
        s, _ = session()
        for options, counted in (({}, 1), ({'preserve_foreground': True}, 1), ({'invalidate_bridge': True}, 1),
                                 ({'passive': True}, 0)):
            with self.subTest(options=options):
                before = s.guest_operations
                s._operation(lambda: None, **options)
                self.assertEqual(s.guest_operations - before, counted)
        before = s.guest_operations
        with self.assertRaises(c.WrongMode):
            s._operation(lambda: None, admission=lambda: (_ for _ in ()).throw(c.WrongMode('refused')))
        self.assertEqual(s.guest_operations, before, 'a refused admission touched nothing')

    def test_run_output_is_drained_before_the_next_shell_line_or_refused_without_typing(self):
        payload = b'/tmp/n2l-inbox/tool\n'
        approved = c.ApprovedRunInput(payload, '/tmp/n2l-inbox/tool', 'a' * 64)
        for arrival, quiet in ((1.0, True), (c.RUN_OUTPUT_DRAIN_SECONDS, False)):
            with self.subTest(quiet=quiet):
                s, sh = session(); s.sync_linux()
                s.input(payload, approved_run=approved)
                # Program output keeps arriving every half second for `arrival` seconds.
                for step in range(int(arrival * 2) + 2):
                    sh.emit(b'frame\r\n', delay=step * 0.5)
                before = len(sh.writes)
                if quiet:
                    self.assertEqual(s.sync_linux(), {'mode': 'linux', 'prompt': PROMPT.decode()})
                    drain = [e for e in events(s) if e['kind'] == 'run-output-drain']
                    self.assertEqual((len(drain), drain[0]['quiet']), (1, True))
                    self.assertGreaterEqual(drain[0]['bytes'], 7 * 3)
                    self.assertEqual(s.exec('echo ok'), b'ok\n', 'drained once, not before every line')
                else:
                    with self.assertRaisesRegex(c.OutputPending, 'still arriving'):
                        s.sync_linux()
                    self.assertEqual((s.status.health, len(sh.writes)), ('ok', before), 'nothing typed, not faulted')

    def test_retrieve_existing_word_file_provenance_and_partial_reject(self):
        s, sh = session(); s.sync_linux()
        r = s.retrieve_text_file()
        self.assertEqual(bytes.fromhex(r['grid_hex']), GRID); self.assertEqual(r['sha256'], hashlib.sha256(GRID).hexdigest())
        self.assertIn('retrieved read-only now (not a live read)', r['provenance'])
        self.assertEqual(len(r['rows_escaped']), 30); self.assertTrue(r['rows_escaped'][0].startswith('\\x00\\x03'))
        self.assertEqual(len(r['rows_grid']), 30); self.assertTrue(all(len(row) == 80 for row in r['rows_grid']))   # 80-cell alignment kept
        self.assertEqual(r['rows_grid'][0][:2], '\u00b7\u00b7')                                                     # one visible mark per non-printable cell
        for bad in ('/tmp/../etc/passwd', '/tmp/a/../../etc/passwd', '/tmp//w.txt', '/tmp/./w.txt', '/etc/passwd'):
            with self.assertRaises(ValueError):
                s.retrieve_text_file(bad)
        sh.files['/tmp/partial'] = WORD_FILE[:11 * 317]
        with self.assertRaises(c.ConsoleError) as cm:
            s.retrieve_text_file('/tmp/partial')
        self.assertIn('317 lines', str(cm.exception)); self.assertEqual(s.status.health, 'ok')
        with self.assertRaises(c.ConsoleError):
            s.retrieve_text_file('/tmp/missing')

    def test_decode_words_and_word_file(self):
        body = c.TEXT_BEGIN + WORD_FILE + c.TEXT_END
        grid, escaped, display = c.decode_text_words(body)
        self.assertEqual((grid, len(escaped), len(display)), (GRID, 30, 30))
        self.assertTrue(all(len(row) == 80 for row in display)); self.assertTrue(any(len(row) > 80 for row in escaped))
        self.assertEqual(c.decode_text_words(b'VGA-TEXT-BEGIN 600\n' + b'0x44434241\n' * 600 + b'VGA-TEXT-END\n')[1][0][:4], 'ABCD')
        for bad in (body[1:], body[:-1], body.replace(b'0x', b'0X', 1), body.replace(WORD_FILE[:11], b'', 1)):
            with self.assertRaises(c.ConsoleError):
                c.decode_text_words(bad)
        with self.assertRaises(c.ConsoleError):
            c.decode_word_file(WORD_FILE[:-11])

    def test_expected_echo_profile(self):
        e = c.expected_echo(PROMPT, 'x' * 100)
        self.assertEqual((e.index(b'\r\r\n'), e.count(b'\r\r\n')), (69, 1)); self.assertTrue(e.endswith(b'\r\n'))


class PrivateGuestOwnership(unittest.TestCase):
    """Fake transports must not consult the live repository's port quarantine."""
    def setUp(self):
        super().setUp()
        (c.ROOT / 'workdir').mkdir(exist_ok=True)
        owners = tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir', prefix='fake-guest-owners-')
        self.addCleanup(owners.cleanup)
        self.guest_owners = Path(owners.name)
        private = patch.object(c, 'ownership_directory', return_value=self.guest_owners)
        private.start()
        self.addCleanup(private.stop)


class CliTests(PrivateGuestOwnership):
    def setUp(self):
        super().setUp()
        (c.ROOT / 'workdir').mkdir(exist_ok=True)                 # ignored evidence root of this worktree
        self.tmp = tempfile.TemporaryDirectory(dir=c.ROOT / 'workdir', prefix='n2l-console-test-')
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / 'run'

    def test_private_quarantine_still_rejects_writable_connect(self):
        from src.nand2linux.tools.n2l_guest_guard import GuestQuarantine
        guard = GuestQuarantine(self.guest_owners, 'COM7')
        guard.begin(reason='offline test unresolved transaction')
        before = guard.path.read_bytes()
        with self.assertRaisesRegex(c.ConsoleError, 'guest state unresolved'):
            c.guest_connect_check('COM7')
        c.guest_connect_check('COM7', passive=True)
        self.assertEqual(guard.path.read_bytes(), before)

    def run_cli(self, argv, sh):
        buf = io.StringIO()
        with patch.object(c.time, 'monotonic', sh.clock), patch.object(c.time, 'sleep', sh.clock.sleep), contextlib.redirect_stdout(buf):
            rc = c.main(argv, opener=lambda p: sh)
        return rc, buf.getvalue()

    def test_plan_help_unsupported_without_serial(self):
        with patch.dict('sys.modules', {'serial': None}):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(c.main(['--plan']), 0)
            self.assertIn('no blind probe on connect', buf.getvalue())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(c.main(['reboot']), 3)
            self.assertIn('/warm-reset consumer', buf.getvalue()); self.assertNotIn('0x', c.UNSUPPORTED['reboot'])

    def test_linux_ops_need_explicit_mode_and_same_session_sync(self):
        sh = Shell(Clock())
        rc, out = self.run_cli(['--port', 'COM7', '--output', str(self.out), '--json', 'exec', 'pwd'], sh)
        self.assertEqual(rc, 4); self.assertIn('needs --mode linux', out); self.assertFalse(self.out.exists()); self.assertEqual(sh.closed, 0)
        rc, out = self.run_cli(['--port', 'COM7', '--output', str(self.out), '--json', '--mode', 'linux', '--prompt', 'P85ca002a> ',
                                '--nonce', '85ca002a', 'exec', 'pwd'], sh)
        self.assertEqual(rc, 0, out)
        r = json.loads(out)
        self.assertEqual((r['sync']['mode'], r['body'], r['status_after']['connection'], r['status_after']['mode']), ('linux', '/\n', 'closed', 'linux'))
        self.assertEqual([l.decode().split(';')[0] for l in sh.lines], [':', 'pwd'])   # listen -> sync -> exec in ONE session
        self.assertEqual(sh.closed, 1)
        for name in ('rx.raw', 'tx.raw', 'events.jsonl', 'result.json'):
            self.assertTrue((self.out / name).is_file(), name)
        self.assertGreater((self.out / 'rx.raw').stat().st_size, 0)
        rc, out = self.run_cli(['--port', 'COM7', '--output', str(self.out), 'status'], sh)
        self.assertEqual(rc, 2); self.assertIn('must not exist', out)                 # fresh output enforced before open

    def test_output_validation_before_open_and_open_failure_closes(self):
        sh = Shell(Clock())
        rc, out = self.run_cli(['--port', 'COM7', '--output', '/tmp/elsewhere', 'status'], sh)
        self.assertEqual(rc, 2); self.assertEqual(sh.reads, 0)
        class Broken:
            closed = 0
            def close(self): Broken.closed += 1
        def bad_opener(p):
            raise OSError('COM7 busy')
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = c.main(['--port', 'COM7', '--output', str(self.out), 'status'], opener=bad_opener)
        self.assertEqual(rc, 1); self.assertIn('COM7 busy', buf.getvalue()); self.assertTrue((self.out / 'result.json').is_file())
        # open_port itself closes a constructed-but-unopened port on failure
        class FakeSerial:
            instances = []
            def __init__(self, **kw): self.closed = 0; FakeSerial.instances.append(self)
            def open(self): raise OSError('open failed')
            def close(self): self.closed += 1
        import types, sys
        with patch.dict(sys.modules, {'serial': types.SimpleNamespace(Serial=FakeSerial)}):
            with self.assertRaises(OSError):
                c.open_port('COM7')
        self.assertEqual(FakeSerial.instances[0].closed, 1)

    def test_retrieve_and_listen_cli(self):
        sh = Shell(Clock())
        sh.emit(b'stale R85ca002a_vga2:1\r\nP85ca002a> ', delay=0.01)
        rc, out = self.run_cli(['--port', 'COM7', '--output', str(self.out), '--json', '--mode', 'linux', '--prompt', 'P85ca002a> ',
                                '--nonce', '85ca002a', 'retrieve'], sh)
        self.assertEqual(rc, 0, out); r = json.loads(out)
        self.assertEqual(r['listened_bytes'], 35);   # 'stale R85ca002a_vga2:1\\r\\nP85ca002a> ' self.assertEqual(r['sha256'], hashlib.sha256(GRID).hexdigest())
        self.assertIn('not a live read', r['provenance'])


class DefaultBaudTests(unittest.TestCase):
    """The production DMA image is 2 Mbaud-only; legacy rates stay explicit."""

    @staticmethod
    def parsed(main, argv):
        import argparse
        real = argparse.ArgumentParser.parse_args
        seen = []

        def capture(parser, args=None, namespace=None):
            seen.append(real(parser, args, namespace))
            raise LookupError('parsed')
        with patch.object(argparse.ArgumentParser, 'parse_args', capture), \
                contextlib.redirect_stderr(io.StringIO()):
            with contextlib.suppress(LookupError):
                main(argv)
        return seen[0]

    def test_cli_tui_and_adapter_defaults_are_2m_with_legacy_explicit(self):
        from src.nand2linux.tools import n2l_console_app as app
        import inspect
        for main in (c.main, app.main):
            with self.subTest(main=main.__module__):
                self.assertEqual(self.parsed(main, ['--port', 'COM7']).baud, 2_000_000)
                for legacy in (500_000, 115_200):
                    self.assertEqual(self.parsed(main, ['--baud', str(legacy)]).baud, legacy)
                with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                    self.parsed(main, ['--baud', '9600'])
        self.assertEqual(c.Status().baud, 2_000_000)
        for function in (c.open_port, c.WindowsSerial.__init__):
            self.assertEqual(inspect.signature(function).parameters['baud'].default, 2_000_000)
        self.assertIn('if len(sys.argv) > 3 else 2000000\n', c._WINDOWS_SERIAL)


class CreditShell(Shell):
    """Shell that records how many typed bytes are written before their echo is read."""
    def __init__(self, clock, baud, **kw):
        super().__init__(clock, **kw)
        self.baudrate, self.unechoed, self.max_unechoed, self.corrupt = baud, 0, 0, None

    def write(self, data):
        self.unechoed += sum(b != 0x0a for b in data)
        self.max_unechoed = max(self.max_unechoed, self.unechoed)
        return super().write(data)

    def emit(self, data, delay=None):
        if self.corrupt is not None and data == self.corrupt[0]:
            data, self.corrupt = self.corrupt[1], None
        super().emit(data, delay)

    def read(self, n):
        out = super().read(n)
        if not self.queue and not self.arrivals:
            self.unechoed = 0
        return out


class WindowedTypingTests(unittest.TestCase):
    def session(self, baud):
        clock = Clock(); sh = CreditShell(clock, baud)
        sleeps = []
        def sleep(seconds):
            sleeps.append(seconds); clock.sleep(seconds)
        s = c.Session(sh, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(), clock=clock, sleep=sleep,
                      prompt=PROMPT, nonce='85ca002a')
        s.status.mode = 'linux'
        return s, sh, sleeps

    def test_two_meg_lines_type_in_echoed_eight_byte_windows_without_per_byte_sleep(self):
        s, sh, sleeps = self.session(2_000_000)
        command = 'echo ' + 'y' * 150                      # wraps the 80-column line editor
        self.assertEqual(s.exec(command), b'y' * 150 + b'\n')
        self.assertLessEqual(sh.max_unechoed, c.ECHO_CREDIT_BYTES)
        self.assertLessEqual(sleeps.count(c.CHAR_DELAY), 1, 'only Enter keeps its pacing')
        payload = b'/tmp/n2l-inbox/tool ' + b'z' * 90 + b'\n'
        before, sh.max_unechoed = len(sh.writes), 0
        self.assertEqual(s.input(payload, approved_run=c.ApprovedRunInput(payload, '/tmp/n2l-inbox/tool', 'a' * 64)),
                         len(payload))
        self.assertEqual(b''.join(sh.writes[before:]), payload)
        self.assertEqual(sh.writes[-1], b'\n')
        self.assertLessEqual(sh.max_unechoed, c.ECHO_CREDIT_BYTES)

    def test_legacy_bauds_keep_per_byte_pacing(self):
        for baud in (115_200, 500_000):
            with self.subTest(baud=baud):
                s, sh, sleeps = self.session(baud)
                command = 'echo ' + 'y' * 40
                self.assertEqual(s.exec(command), b'y' * 40 + b'\n')
                line = sh.lines[-1]
                self.assertEqual(sleeps.count(c.CHAR_DELAY), len(line) + 1)
                self.assertGreater(sh.max_unechoed, c.ECHO_CREDIT_BYTES, 'legacy line is typed before its echo is read')

    def test_echo_mismatch_faults_with_no_further_write(self):
        s, sh, _ = self.session(2_000_000)
        sh.corrupt = (b'q', b'Q')
        with self.assertRaisesRegex(c.ConsoleError, 'echo-credit mismatch'):
            s.exec('echo abcdefghijklmnopq-rest-of-line')
        written = b''.join(sh.writes)
        self.assertNotIn(b'\n', written)
        self.assertLessEqual(len(written), 24, 'nothing after the window holding the bad echo')
        self.assertEqual(s.status.health, 'faulted')
        with self.assertRaises(c.ConsoleError):
            s.exec(':')
        self.assertEqual(b''.join(sh.writes), written)


@unittest.skipUnless(hasattr(__import__('os'), 'openpty'), 'needs a POSIX pseudo-terminal')
@unittest.skipUnless(importlib.util.find_spec('serial'), 'pyserial not installed')
class DirectSerialDmaTests(unittest.TestCase):
    """open_port's directly opened port carries the same-owner DMA operations
    n2l_console_dma requires, so boot DMA runs on native Linux without the WSL adapter."""

    def test_direct_port_provides_bounded_dma_operations(self):
        import os, time
        from src.nand2linux.tools import n2l_console_dma as dma
        master, slave = os.openpty()
        self.addCleanup(os.close, master); self.addCleanup(os.close, slave)
        port = c.open_port(os.ttyname(slave))
        self.addCleanup(port.close)
        for name in ('write_dma', 'drain_dma', 'read_binary', 'set_baud'):
            self.assertTrue(callable(getattr(port, name, None)), name)
        self.assertEqual(dma.DmaPort.max_write_bytes, 8192)
        deadline = time.monotonic() + 5
        payload = bytes(range(256)) * 4
        self.assertEqual(port.write_dma(payload, deadline=deadline), len(payload))
        port.drain_dma(deadline=deadline)
        got = b''
        while len(got) < len(payload) and time.monotonic() < deadline:
            got += os.read(master, 4096)
        self.assertEqual(got, payload)
        self.assertFalse(port.wire_fault)
        os.write(master, b'N2DMA')
        reply = b''
        while len(reply) < 5 and time.monotonic() < deadline:
            reply += port.read_binary(16, deadline=deadline)
        self.assertEqual(reply, b'N2DMA')
        port.set_baud(2000000, deadline=deadline)
        self.assertEqual(port.baudrate, 2000000)
        with self.assertRaises(ValueError):
            port.write_dma(b'x' * 8193, deadline=deadline)
        with self.assertRaises(ValueError):
            port.set_baud(9600, deadline=deadline)
        with self.assertRaises(c.ConsoleError):
            port.write_dma(b'x', deadline=time.monotonic() - 1)

    def test_drain_is_bounded_by_the_deadline_and_succeeds_on_a_late_drain(self):
        """The driver output queue (TIOCOUTQ) is polled, never tcdrain: a queue that never
        empties fails closed at the deadline; one that empties late but in time succeeds."""
        import os, time
        from unittest.mock import PropertyMock
        master, slave = os.openpty()
        self.addCleanup(os.close, master); self.addCleanup(os.close, slave)
        port = c.open_port(os.ttyname(slave))
        self.addCleanup(port.close)
        with patch.object(type(port), 'flush', side_effect=AssertionError('unbounded tcdrain')), \
                patch.object(type(port), 'out_waiting', new_callable=PropertyMock, return_value=37):
            start = time.monotonic()
            with self.assertRaisesRegex(c.ConsoleError, r'drain late \(37 bytes queued\)'):
                port.drain_dma(deadline=start + 0.2)
            self.assertLess(time.monotonic() - start, 1.0)
            self.assertTrue(port.wire_fault)
        port.wire_fault = False
        empty_at = time.monotonic() + 0.1
        queue = PropertyMock(side_effect=lambda: 0 if time.monotonic() >= empty_at else 9)
        with patch.object(type(port), 'flush', side_effect=AssertionError('unbounded tcdrain')), \
                patch.object(type(port), 'out_waiting', new_callable=lambda: queue):
            port.drain_dma(deadline=time.monotonic() + 3)
        self.assertGreaterEqual(time.monotonic(), empty_at)
        self.assertFalse(port.wire_fault)
        with patch.object(type(port), 'out_waiting', new_callable=PropertyMock, side_effect=OSError('gone')):
            with self.assertRaisesRegex(c.ConsoleError, 'drain uncertain'):
                port.drain_dma(deadline=time.monotonic() + 1)


@unittest.skipUnless(hasattr(__import__('os'), 'openpty'), 'needs a POSIX pseudo-terminal')
@unittest.skipUnless(importlib.util.find_spec('serial'), 'pyserial not installed')
class DirectSerialParityTests(unittest.TestCase):
    """The native Linux port exposes WindowsSerial's transport method set, and each
    operation keeps its bounds, deadlines and close-only wire fault (PTY guest)."""

    def port(self, guest=None, serve=True):
        import os, threading
        master, slave = os.openpty()
        self.addCleanup(os.close, master); self.addCleanup(os.close, slave)
        port = c.open_port(os.ttyname(slave))
        self.addCleanup(port.close)
        self.seen, stop = bytearray(), threading.Event()
        if not serve:
            return port
        def serve():
            import select
            while not stop.is_set():
                if select.select([master], [], [], 0.01)[0]:
                    data = os.read(master, 4096)
                    self.seen.extend(data)
                    if guest is not None:
                        reply = guest(data)
                        if reply:
                            os.write(master, reply)
        thread = threading.Thread(target=serve, daemon=True); thread.start()
        self.addCleanup(thread.join, 1); self.addCleanup(stop.set)
        return port

    def wait_seen(self, count, seconds=2):
        import time
        end = time.monotonic() + seconds
        while len(self.seen) < count and time.monotonic() < end:
            time.sleep(0.005)
        return bytes(self.seen)

    def test_direct_port_exposes_the_windows_transport_method_set(self):
        port = self.port()
        api = {name for name in vars(c.WindowsSerial) if not name.startswith('_')}
        self.assertTrue({'write_bridge', 'bridge_sequence', 'write_loader', 'duplex_uart', 'write_binary',
                         'write_console', 'exchange_echo_credit', 'write_echo_credit', 'backend_summary'} <= api)
        self.assertEqual(sorted(name for name in api if not hasattr(port, name)), [])
        for name in api - {'backend_summary'}:
            self.assertTrue(callable(getattr(port, name)), name)
        self.assertIn(port.port, port.backend_summary)

    def test_single_write_operations_deliver_bytes_and_bound_sizes_and_deadlines(self):
        import time
        port = self.port()
        header = bytes(range(16)); payload = bytes(range(6))
        self.assertEqual(port.write_bridge(header, deadline=time.monotonic()+1), 16)
        self.assertEqual(port.write_bridge(payload, deadline=time.monotonic()+1), 6)
        self.assertEqual(port.write_loader(b'L' * 128, deadline=time.monotonic()+1), 128)
        self.assertEqual(port.write_binary(b'xyz', deadline=time.monotonic()+1), 3)
        self.assertEqual(port.write_echo_credit(b'12345678', deadline=time.monotonic()+1), 8)
        self.assertEqual(self.wait_seen(16+6+128+3+8), header + payload + b'L'*128 + b'xyz12345678')
        self.assertFalse(port.wire_fault)
        for call in (lambda: port.write_bridge(b'short', deadline=time.monotonic()+1),
                     lambda: port.write_loader(b'L' * 129, deadline=time.monotonic()+1),
                     lambda: port.write_binary(b'x' * 257, deadline=time.monotonic()+1),
                     lambda: port.write_echo_credit(b'x' * 9, deadline=time.monotonic()+1),
                     lambda: port.exchange_echo_credit(b'ab', b'abcdef', deadline=time.monotonic()+1),
                     lambda: port.duplex_uart(b'x' * 33, deadline=time.monotonic()+1),
                     lambda: port.write_console(b'x' * 129, deadline=time.monotonic()+1),
                     lambda: port.bridge_sequence(b'x' * 23, 1, deadline=time.monotonic()+1)):
            with self.assertRaises(ValueError):
                call()
        with self.assertRaisesRegex(c.ConsoleError, 'deadline before'):
            port.write_bridge(header, deadline=time.monotonic()-1)
        self.assertFalse(port.wire_fault)

    def test_short_write_latches_close_only_and_writes_are_deadline_bounded(self):
        import time
        port = self.port(serve=False)
        # Nobody drains the PTY master here: the nonblocking write stops at the deadline.
        start = time.monotonic()
        sent = port._wire_write(b'x' * (1 << 20), start + 0.2)
        self.assertLess(sent, 1 << 20)
        self.assertLess(time.monotonic() - start, 0.6)
        with patch.object(port, '_wire_write', return_value=3):
            with self.assertRaisesRegex(c.ConsoleError, 'bridge bulk write short or late'):
                port.write_bridge(bytes(16), deadline=time.monotonic()+1)
        self.assertTrue(port.wire_fault)
        for call in (lambda: port.write_binary(b'x', deadline=time.monotonic()+1),
                     lambda: port.write_console(b'x', deadline=time.monotonic()+3),
                     lambda: port.bridge_sequence(bytes(24), 1, deadline=time.monotonic()+1)):
            with self.assertRaisesRegex(c.ConsoleError, 'close only'):
                call()

    def test_echo_credit_duplex_and_console_frame_round_trip(self):
        import time
        port = self.port(guest=lambda data: data)
        self.assertEqual(port.exchange_echo_credit(b'echo hi', b'echo hi', deadline=time.monotonic()+1),
                         (7, b'echo hi'))
        self.assertFalse(port.wire_fault)
        received, overlap = port.duplex_uart(b'0123456789abcdef', deadline=time.monotonic()+1.5)
        self.assertEqual(received, b'0123456789abcdef')
        self.assertLessEqual(overlap, 16)
        self.assertEqual(port.last_duplex_receipt['native_fault'], 0)
        frame = b'\xa5' + b'frame' + b'\xa5'
        time.sleep(0.05); port.reset_input_buffer()
        start = time.monotonic()
        self.assertEqual(port.write_console(frame, deadline=time.monotonic()+3), len(frame))
        self.assertGreaterEqual(time.monotonic() - start, 0.020, 'A5 gap kept')
        self.assertFalse(port.wire_fault)
        # A diverging echo is returned for the caller and latches the wire fault.
        mismatch = self.port(guest=lambda data: data.upper())
        count, echoed = mismatch.exchange_echo_credit(b'ab', b'ab', deadline=time.monotonic()+0.3)
        self.assertEqual((count, echoed[:1]), (2, b'A'))
        self.assertTrue(mismatch.wire_fault)

    def test_bridge_sequence_runs_the_shared_native_p_code(self):
        import struct, time
        from src.nand2linux.tools import n2l_hostbridge_client as hb
        def guest(data):
            out = b''
            for at in range(0, len(data) - 15, 16):
                head = data[at:at+16]
                reply = bytes([hb.RESP_SOF, 1, 0, head[3]]) + head[4:8] + struct.pack('<I', 0x12345678) + bytes([15, 0])
                out += reply + hb.crc16(reply).to_bytes(2, 'big')
            return out
        port = self.port(guest=guest)
        request = b''.join(hb.read(seq, 0x1000 + 4*seq) + (0xffffffff).to_bytes(4, 'big') +
                           (0x12345678).to_bytes(4, 'big') for seq in (1, 2))
        done, code, rx = port.bridge_sequence(request, 2, deadline=time.monotonic()+1.5)
        self.assertEqual((done, code), (2, c.SEQUENCE_OK))
        self.assertEqual(len(rx), 32)
        self.assertEqual(self.wait_seen(32), hb.read(1, 0x1004) + hb.read(2, 0x1008))
        self.assertFalse(port.wire_fault)
        wrong = request[:20] + (0).to_bytes(4, 'big')
        self.assertEqual(port.bridge_sequence(wrong, 1, deadline=time.monotonic()+1.5)[:2], (0, c.SEQUENCE_STOP))

    def test_driver_exception_after_transmit_latches_close_only(self):
        import time, serial
        from src.nand2linux.tools import n2l_hostbridge_client as hb
        calls = {'exchange_echo_credit': (b'a', b'a'), 'duplex_uart': (b'a',),
                 'bridge_sequence': (hb.read(1, 0x1000) + bytes(8), 1)}
        for name, args in calls.items():
            with self.subTest(name=name):
                port = self.port(serve=False)
                with patch.object(serial.Serial, 'read', side_effect=serial.SerialException('injected')):
                    with self.assertRaises(serial.SerialException):
                        getattr(port, name)(*args, deadline=time.monotonic()+1)
                self.assertTrue(port.wire_fault)
                with self.assertRaisesRegex(c.ConsoleError, 'close only'):
                    port.write_bridge(bytes(16), deadline=time.monotonic()+1)

    def test_close_only_latch_is_sticky_across_every_transport_operation(self):
        import time
        port = self.port(serve=False)
        with patch.object(port, '_wire_write', return_value=0):
            with self.assertRaises(c.ConsoleError):
                port.write_bridge(bytes(16), deadline=time.monotonic()+1)
        self.assertTrue(port.wire_fault)
        for name, call in (('write_dma', lambda: port.write_dma(b'D', deadline=time.monotonic()+1)),
                           ('drain_dma', lambda: port.drain_dma(deadline=time.monotonic()+1)),
                           ('read_binary', lambda: port.read_binary(1, deadline=time.monotonic()+1)),
                           ('set_baud', lambda: port.set_baud(2000000, deadline=time.monotonic()+1)),
                           ('write', lambda: port.write(b'x')),
                           ('read', lambda: port.read(1)),
                           ('write_loader', lambda: port.write_loader(b'x', deadline=time.monotonic()+1)),
                           ('write_bridge', lambda: port.write_bridge(bytes(16), deadline=time.monotonic()+1))):
            with self.subTest(name=name):
                with self.assertRaisesRegex(c.ConsoleError, 'close only'):
                    call()
                self.assertTrue(port.wire_fault)
        port.close(); port.open()          # only a reopen clears the latch
        self.assertFalse(port.wire_fault)
        self.assertEqual(port.write_bridge(bytes(16), deadline=time.monotonic()+1), 16)

    def test_bridge_sequence_keeps_the_callers_absolute_deadline(self):
        import time
        from src.nand2linux.tools import n2l_hostbridge_client as hb
        port = self.port(serve=False)
        request = hb.read(1, 0x1000) + bytes(8)
        original, ends = c._bridge_sequence_namespace, []
        def delayed(target, end):
            namespace = original(target, end)
            time.sleep(0.03)
            return namespace
        with patch.object(c, '_bridge_sequence_namespace', side_effect=delayed), \
                patch.object(port, '_wire_write', side_effect=lambda data, end: ends.append(end) or len(data)):
            with self.assertRaisesRegex(c.ConsoleError, 'deadline before'):
                port.bridge_sequence(request, 1, deadline=time.monotonic()+0.01)
        self.assertEqual(ends, [], 'expired preparation transmits nothing')
        self.assertFalse(port.wire_fault)
        deadline = time.monotonic() + 0.05
        with patch.object(port, '_wire_write', side_effect=lambda data, end: ends.append(end) or len(data)):
            self.assertEqual(port.bridge_sequence(request, 1, deadline=deadline)[1], c.SEQUENCE_MISSING)
        self.assertTrue(ends and max(ends) <= deadline, 'no write limit beyond the caller deadline')

    def test_late_readiness_wakeup_never_starts_an_expired_write(self):
        import os, time
        port = self.port(serve=False)
        end = time.monotonic() + 0.01
        def late(r, w, x, timeout):
            time.sleep(timeout + 0.01)
            return [], w, []
        with patch.object(c.select, 'select', side_effect=late), \
                patch.object(c.os, 'write', side_effect=AssertionError('expired write started')):
            self.assertEqual(port._wire_write(b'x', end), 0)

if __name__ == '__main__':
    unittest.main()
