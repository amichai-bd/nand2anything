"""VGA readout recording and GIF rendering on synthetic input; no device."""
import argparse
import base64
import functools
import hashlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from src.nand2linux.tools import n2l_build_run as build_run
from src.nand2linux.tools import n2l_capture_media as media
from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools import n2l_console_dma as dma
from src.nand2linux.tools import n2l_vga_record as rec
from .test_n2l_bridge_session import FakeSession, image_text
from .test_n2l_bridge_stream import FrameTransport


def boot_session(image, *, mode='boot-pending', baud=2000000):
    transport = FrameTransport(image)
    transport.baudrate = baud
    session = FakeSession(transport, mode=mode)
    session._boot_transcript = bytearray(b'OpenSBI\r\n')
    return transport, session


class RecordTests(unittest.TestCase):
    image = image_text('Linux version 6.12 (nand2linux)')

    def test_boot_phase_streams_until_prompt_and_quiet_then_releases(self):
        transport, session = boot_session(self.image)
        sent = []
        transport.on_chunk = lambda offset: (offset == 0 and not sent and
                                             (sent.append(1), transport.emit_text(b'Linux version\r\nZ\xa5ok\r\n# ')))
        grids = []
        summary = rec.record(session, lambda grid, timing: grids.append((grid, timing)), phase='boot',
                             interval_s=0.01, max_seconds=5, quiet_s=0.05)
        self.assertEqual(summary['stop'], 'prompt')
        self.assertEqual(summary['dropped'], 0)
        self.assertEqual(summary['console'], b'Linux version\r\nZ\xa5ok\r\n# ')   # unescaped, complete
        self.assertIsNotNone(summary['prompt_at'])
        self.assertTrue(grids and all(grid == self.image for grid, _ in grids))
        self.assertEqual(session.status.mode, 'boot-pending')     # the post-DMA sync proves the prompt next
        self.assertEqual(bytes(session._boot_transcript), b'OpenSBI\r\n' + summary['console'])
        self.assertEqual(transport.token, 0)
        exits = [fields for kind, fields in session.events if kind == 'record-exit']
        self.assertTrue(exits and exits[0]['released'])

    def test_boot_prompt_followed_by_kernel_message_still_ends_after_quiet(self):
        transport, session = boot_session(self.image)
        sent = []
        transport.on_chunk = lambda offset: (offset == 0 and not sent and (sent.append(1), transport.emit_text(
            b'Run /init\r\n# [    5.8] random: crng init done\r\n')))
        summary = rec.record(session, lambda *a: None, phase='boot', interval_s=0.01, max_seconds=5, quiet_s=0.05)
        self.assertEqual(summary['stop'], 'prompt')

    def test_run_phase_ends_only_on_a_trailing_prompt(self):
        transport, session = boot_session(self.image, mode='linux')
        sent = []
        transport.on_chunk = lambda offset: (offset == 0 and len(sent) < 2 and (sent.append(1), transport.emit_text(
            b'frame\n# ramp row\n' if len(sent) == 1 else b'\x1b[?25h\n# ')))
        summary = rec.record(session, lambda *a: None, phase='run', interval_s=0.01, max_seconds=5, quiet_s=0.05)
        self.assertEqual(summary['stop'], 'prompt')
        self.assertTrue(summary['console'].endswith(b'\n# '))
        self.assertEqual(session.status.mode, 'unknown')
        transport, session = boot_session(self.image, mode='linux')
        sent.clear()
        transport.on_chunk = lambda offset: (offset == 0 and not sent and (sent.append(1), transport.emit_text(
            b'frame\n# ramp row\n')))
        summary = rec.record(session, lambda *a: None, phase='run', interval_s=0.01, max_seconds=0.3, quiet_s=0.05)
        self.assertEqual(summary['stop'], 'max-seconds')

    def test_frames_are_paced_by_the_interval(self):
        transport, session = boot_session(self.image)
        grids = []
        summary = rec.record(session, lambda grid, timing: grids.append(timing), phase='boot',
                             interval_s=0.05, max_seconds=0.3)
        self.assertEqual(summary['stop'], 'max-seconds')
        starts = [t['request_started_at'] for t in grids]
        self.assertTrue(all(b - a >= 0.05 for a, b in zip(starts, starts[1:])))
        self.assertLessEqual(len(grids), 7)

    def test_admission_is_explicit(self):
        for mode, baud, phase in (('linux', 2000000, 'boot'), ('boot-pending', 115200, 'boot'),
                                  ('boot-pending', 2000000, 'run')):
            with self.subTest(mode=mode, baud=baud, phase=phase):
                transport, session = boot_session(self.image, mode=mode, baud=baud)
                with self.assertRaises(ValueError):
                    rec.record(session, lambda *a: None, phase=phase, interval_s=0.01, max_seconds=1)
                self.assertEqual(transport.requests, [])
        with self.assertRaises(ValueError):
            rec.record(session, lambda *a: None, phase='other')


def grid(text):
    return text.encode('ascii').ljust(2400, b' ')


class RenderTests(unittest.TestCase):
    font = rec.reference_font()

    def test_reference_font_is_the_bit_reversed_kernel_font(self):
        self.assertEqual(len(self.font), 4096)
        # 'A' row 2 of VGA8x16 is 0x10 (MSB-left), the board RAM holds it bit-reversed.
        self.assertEqual(self.font[ord('A') * 16 + 2], 0x08)

    def test_font_check_hashes_busybox_devmem_text(self):
        self.assertEqual(rec.devmem_text([0x70, 0xdeadbeef]), b'0x00000070\n0xDEADBEEF\n')
        font = bytes(range(256)) * 16
        words = [int.from_bytes(font[i:i + 4], 'little') for i in range(1024, 2048, 4)]
        self.assertEqual(rec.font_quarter_expected(font, 1), hashlib.sha256(rec.devmem_text(words)).hexdigest())
        self.assertIn('a=0x30002400;', rec.font_quarter_command(1))
        self.assertIn('-lt 256', rec.font_quarter_command(3))

    def test_segments_merge_unchanged_frames_and_use_real_intervals(self):
        a, b, c = grid('a'), grid('b'), grid('c')
        frames = [(10.0, a), (10.1, a), (10.25, b), (10.3, b), (11.0, c)]
        timed = rec.segments(frames, hold_ms=500)
        self.assertEqual([g for g, _ in timed], [a, b, c])
        self.assertEqual([round(ms) for _, ms in timed], [250, 750, 500])
        self.assertEqual(rec.first_change(frames), 1)
        self.assertEqual(rec.first_change([(0, a)]), 0)

    def test_schedule_scales_merges_short_frames_and_preserves_time(self):
        a, b, c, d = (grid(x) for x in 'abcd')
        timed = [(a, 400.0), (b, 30.0), (c, 600.0), (d, 999.0)]
        out = rec.schedule(timed, speed=2.0, min_delay_ms=20, hold_ms=1000)
        self.assertEqual([g for g, _ in out], [a, c, d])          # b (15 ms scaled) folded into a
        self.assertEqual([ms for _, ms in out], [220, 300, 1000])
        self.assertTrue(all(ms % 10 == 0 and ms >= 20 for _, ms in out))
        with self.assertRaises(ValueError):
            rec.schedule(timed, speed=0)

    def test_gif_round_trips_exact_pixels_and_delays(self):
        frames = [(grid('Linux version'), 120), (grid('# '), 3000)]
        data = rec.encode_gif(frames, self.font)
        with Image.open(io.BytesIO(data)) as movie:
            self.assertEqual(movie.n_frames, 2)
            movie.seek(1)
            self.assertEqual(movie.info['duration'], 3000)
            expected = media.rgb(rec.capture(frames[1][0], self.font))
            self.assertEqual(movie.convert('RGB').tobytes(), expected)
        self.assertEqual(rec.encode_gif(frames, self.font), data)   # deterministic bytes
        with self.assertRaises(ValueError):
            rec.verify_gif(data, [(frames[0][0], 130), frames[1]], self.font)

    def test_frame_log_round_trip_and_refusals(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'boot.jsonl'
            log = rec.FrameLog(path)
            log(grid('one'), {'request_started_at': 1.0, 'received_at': 1.01})
            log(grid('two'), {'request_started_at': 1.1, 'received_at': 1.11})
            log.close()
            self.assertEqual(rec.load_frames(path), [(1.01, grid('one')), (1.11, grid('two'))])
            lines = path.read_text().splitlines()
            bad = json.loads(lines[1]); bad['received'] = 0.5
            path.write_text(lines[0] + '\n' + json.dumps(bad) + '\n')
            with self.assertRaisesRegex(ValueError, 'time reversal'):
                rec.load_frames(path)
            bad = json.loads(lines[1]); bad['grid'] = bad['grid'][:-2]
            path.write_text(lines[0] + '\n' + json.dumps(bad) + '\n')
            with self.assertRaisesRegex(ValueError, 'index or size'):
                rec.load_frames(path)

    def test_render_command_writes_gif_and_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'boot.jsonl'
            log = rec.FrameLog(path)
            for n, text in enumerate(['', '', 'Linux', 'Linux', 'Linux\n# ']):
                log(grid(text), {'request_started_at': n * 0.1, 'received_at': n * 0.1 + 0.01})
            log.close()
            out = Path(directory) / 'boot.gif'
            args = rec.parser().parse_args(['render', str(path), '--out', str(out), '--speed', '2'])
            summary = rec.render(args)
            self.assertEqual(summary['start_index'], 1)
            self.assertEqual(summary['distinct_grids'], 3)
            self.assertEqual(summary['gif_sha256'], hashlib.sha256(out.read_bytes()).hexdigest())


class ShellSession:
    """Answers checked shell lines like a booted guest; records every typed command."""
    def __init__(self, font, *, color=0x70, ctrl=1):
        self.font, self.color, self.ctrl = font, color, ctrl
        self.prompt, self.nonce = b'# ', 'a5c0de00'
        self.commands = []
        self.answers = {}

    def exec(self, cmd, budget=5.0, *, echo_credit=False):
        self.commands.append(cmd)
        if cmd in self.answers:
            return self.answers[cmd]
        for quarter in range(4):
            if cmd == rec.font_quarter_command(quarter):
                return (rec.font_quarter_expected(self.font, quarter) + '  -\n').encode()
        if cmd.startswith('devmem '):
            value = self.color if int(cmd.split()[1], 16) == rec.VGA_BASE + 4 else self.ctrl
            return rec.devmem_text([value])
        return b''

    def wire_line(self, cmd):
        """The line Session._command types: the command plus its status-marker wrapper."""
        return cmd + "; printf '\\n" + f'R{self.nonce}_x' + ":%s\\n' \"$?\""


class BoardShellTests(unittest.TestCase):
    font = rec.reference_font()

    def test_staged_lines_fit_the_busybox_edit_buffer(self):
        data = bytes(range(256)) * 140            # larger than the donut, several chunks
        path = build_run.FPGA_INBOX + '/donut'
        digest = hashlib.sha256(data).hexdigest()
        session = ShellSession(self.font)
        (command, expected), = build_run.preparation(path, digest)
        session.answers[command] = expected
        self.assertEqual(rec.stage_program(session, data, path), digest)
        longest = max(len(session.wire_line(c)) + len(session.prompt) for c in session.commands)
        self.assertLess(longest, 1024)
        chunks = [c for c in session.commands if c.startswith("printf '%s'")]
        self.assertEqual(len(chunks), -(-len(data) // rec.UPLOAD_CHUNK))
        staged = b''.join(base64.b64decode(c.split("'")[3]) for c in chunks)
        self.assertEqual(staged, data)

    def test_staging_refuses_unexpected_output_and_a_failed_check(self):
        data = b'\x7fELF' + bytes(100)
        path = build_run.FPGA_INBOX + '/demo'
        session = ShellSession(self.font)
        session.answers[f"printf '%s' '{base64.b64encode(data).decode()}' >> {path}.b64"] = b'sh: no space\n'
        with self.assertRaisesRegex(RuntimeError, 'unexpected output'):
            rec.stage_program(session, data, path)
        with self.assertRaisesRegex(RuntimeError, 'staged program check failed'):
            rec.stage_program(ShellSession(self.font), data, path)

    def test_font_check_matches_and_reports_a_mismatch(self):
        result = rec.font_check(ShellSession(self.font), self.font)
        self.assertTrue(result['font_match'] and result['color_match'] and result['ctrl_match'])
        self.assertEqual(result['color'], '0x00000070')
        board = bytearray(self.font)
        board[ord('A') * 16 + 2] ^= 0xff                 # one glyph row differs in quarter 1
        result = rec.font_check(ShellSession(bytes(board), color=0x07), self.font)
        self.assertFalse(result['font_match'])
        self.assertEqual([q['match'] for q in result['font_quarters']], [True, False, True, True])
        self.assertFalse(result['color_match'])
        self.assertTrue(result['ctrl_match'])
        empty = ShellSession(self.font)
        empty.answers[rec.font_quarter_command(0)] = b''
        self.assertFalse(rec.font_check(empty, self.font)['font_quarters'][0]['match'])

    def test_publication_needs_the_font_registers_and_prompt_stops(self):
        good = {'font_check': {'font_match': True, 'color_match': True, 'ctrl_match': True},
                'boot': {'stop': 'prompt'}}
        self.assertTrue(rec.publishable(good))
        self.assertFalse(rec.publishable(dict(good, font_check=dict(good['font_check'], font_match=False))))
        self.assertFalse(rec.publishable(dict(good, boot={'stop': 'max-seconds'})))
        self.assertFalse(rec.publishable(dict(good, program={}, run={'stop': 'max-frames'})))
        self.assertTrue(rec.publishable(dict(good, program={}, run={'stop': 'prompt'})))

    def test_session_without_yes_prints_the_plan_and_opens_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            names = []
            for name, data in (('fw.bin', b'\x6f' * 64), ('Image', b'\x13' * 256), ('n2l.dtb', b'\xd0\x0d' * 32)):
                (Path(directory) / name).write_bytes(data)
                names.append(str(Path(directory) / name))
            out = Path(directory) / 'record'
            refuse = mock.Mock(side_effect=AssertionError('device touched'))
            development = functools.partial(dma.read_plan, production=False)   # synthetic images
            with mock.patch.object(core, 'open_port', refuse), mock.patch.object(dma, 'read_plan', development), \
                    mock.patch('src.nand2linux.tools.n2l_headless.hardware_free', refuse), \
                    mock.patch('sys.stdout', new_callable=io.StringIO) as stdout:
                code = rec.main(['session', '--firmware', names[0], '--kernel', names[1], '--dtb', names[2],
                                 '--out', str(out)], settings={'port': '/dev/ttyUSB-test'})
            self.assertEqual(code, 0)
            result = json.loads(stdout.getvalue())
            self.assertEqual(result['status'], 'plan')
            self.assertEqual(result['images']['Image'], hashlib.sha256(b'\x13' * 256).hexdigest())
            self.assertFalse(out.exists())
            refuse.assert_not_called()


class TranscriptTests(unittest.TestCase):
    boot = (b'OpenSBI v1\r\n[    0.000000] Linux version 6.12\r\n[    1.250000] n2l-vga: console\r\n'
            b'Starting init\r\n# ')

    def test_timestamps_removed_and_complete_transcripts_match(self):
        other = self.boot.replace(b'1.250000', b'1.375000').replace(b'OpenSBI v1', b'loader noise')
        result = rec.compare_transcripts(self.boot, other)
        self.assertTrue(result['identical'])
        self.assertEqual(result['lines'], [3, 3])

    def test_lost_byte_is_a_difference(self):
        result = rec.compare_transcripts(self.boot, self.boot.replace(b'console', b'consle'))
        self.assertFalse(result['identical'])
        self.assertEqual(len(result['differences']), 2)
        with self.assertRaises(ValueError):
            rec.transcript_lines(b'no banner\r\n# ')


if __name__ == '__main__':
    unittest.main()


class ChunkTransport:
    """A 2 Mbaud console that delivers scheduled byte chunks after CPU release; never written."""
    baudrate = 2000000

    def __init__(self, chunks):
        self.chunks = list(chunks)            # (seconds after the first read, bytes)
        self.started = None
        self.reads = 0

    def read_binary(self, count, *, deadline):
        import time
        self.reads += 1
        now = time.monotonic()
        self.started = self.started or now
        if self.chunks and now - self.started >= self.chunks[0][0]:
            return self.chunks.pop(0)[1]
        return b''


def uart_session(chunks, *, mode='boot-pending', baud=2000000):
    transport = ChunkTransport(chunks)
    transport.baudrate = baud
    session = FakeSession(transport, mode=mode)
    session._boot_transcript = bytearray()
    session._pending = b'\r\n'
    return transport, session


class UartBootTests(unittest.TestCase):
    banner = b'OpenSBI v1.5\r\n   ____\r\n  / __ \\\r\n'

    def test_chunks_are_logged_with_arrival_times_until_prompt_and_quiet(self):
        chunks = [(0.0, self.banner), (0.02, b'[    0.000000] Linux version 6.12\r\n'), (0.04, b'login done\r\n# '),
                  (0.06, b'[    5.8] random: crng init done\r\n')]
        transport, session = uart_session(chunks)
        log = []
        summary = rec.uart_boot(session, lambda data, at: log.append((data, at)), max_seconds=5, quiet_s=0.05)
        self.assertEqual(summary['stop'], 'prompt')
        self.assertEqual(log[0][0], b'\r\n')                       # the bytes pending at release open the log
        self.assertEqual([d for d, _ in log[1:]], [c for _, c in chunks])
        self.assertEqual([at for _, at in log], sorted(at for _, at in log))
        self.assertEqual(bytes(session._boot_transcript), b'\r\n' + b''.join(c for _, c in chunks))
        self.assertEqual(bytes(session.retained), b''.join(c for _, c in chunks))
        self.assertGreaterEqual(summary['seconds'], 0.06 + 0.05)   # the late kernel line restarted the quiet
        self.assertEqual(session.status.mode, 'boot-pending')       # the post-DMA sync proves the prompt
        self.assertEqual(session.tx.getvalue(), b'')                # passive: nothing sent

    def test_bound_and_admission(self):
        transport, session = uart_session([(0.0, self.banner)])
        self.assertEqual(rec.uart_boot(session, lambda *a: None, max_seconds=0.1, quiet_s=0.05)['stop'],
                         'max-seconds')
        for mode, baud in (('linux', 2000000), ('boot-pending', 115200)):
            with self.subTest(mode=mode, baud=baud):
                transport, session = uart_session([(0.0, self.banner)], mode=mode, baud=baud)
                with self.assertRaises(ValueError):
                    rec.uart_boot(session, lambda *a: None, max_seconds=1)
                self.assertEqual(transport.reads, 0)

    def test_chunk_log_round_trip_and_refusals(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'uart.jsonl'
            log = rec.ChunkLog(path)
            log(b'', 1.0)
            log(b'OpenSBI\r\n', 1.5)
            log.close()
            self.assertEqual(rec.load_chunks(path), [(1.0, b''), (1.5, b'OpenSBI\r\n')])
            with self.assertRaises(FileExistsError):
                rec.ChunkLog(path)
            lines = path.read_text().splitlines()
            path.write_text(lines[1] + '\n')
            with self.assertRaisesRegex(ValueError, 'chunk index'):
                rec.load_chunks(path)
            item = json.loads(lines[1])
            path.write_text(lines[0].replace('1.0', '2.0') + '\n' + json.dumps(item) + '\n')
            with self.assertRaisesRegex(ValueError, 'time reversal'):
                rec.load_chunks(path)


def screen_rows(terminal):
    cells = terminal.screen()
    return [cells[r * 80:(r + 1) * 80].decode('latin-1').rstrip() for r in range(30)]


class TerminalTests(unittest.TestCase):
    def test_lines_wrap_scroll_and_control_bytes(self):
        terminal = rec.Terminal()
        terminal.feed(b'ab\rX\r\n' + b'y' * 80 + b'z\r\n\tT\x08U\x07\x7f')
        rows = screen_rows(terminal)
        self.assertEqual(rows[:4], ['Xb', 'y' * 80, 'z', '        U'])
        terminal = rec.Terminal()
        terminal.feed(b''.join(b'line %d\r\n' % n for n in range(32)))
        rows = screen_rows(terminal)
        self.assertEqual((rows[0], rows[27], rows[28], rows[29]), ('line 3', 'line 30', 'line 31', ''))
        terminal = rec.Terminal()
        terminal.feed(b'x' * 80)                      # deferred wrap: the full line does not scroll yet
        self.assertEqual((terminal.row, terminal.column, terminal.wrap), (0, 79, True))
        terminal.feed(b'\r\n')
        self.assertEqual(screen_rows(terminal)[:2], ['x' * 80, ''])

    def test_escape_sequences(self):
        terminal = rec.Terminal()
        terminal.feed(b'top line\r\nsecond\x1b[H\x1b[2JMem:\x1b[3;5HCPU\x1b[1;2H\x1b[K\x1b(B\x1b[?25l\x1b[7mok')
        rows = screen_rows(terminal)
        self.assertEqual(rows[:3], ['Mok', '', '    CPU'])
        terminal.feed(b'\x1b[1;1H\x1b[J')
        self.assertEqual(screen_rows(terminal), [''] * 30)
        terminal.feed(b'\x1b[' + b'1' * 40 + b'Z')    # an overlong sequence is dropped, text resumes
        terminal.feed(b'\x1b[0mA\xb0')
        self.assertEqual(terminal.screen()[:2], b'A\xb0')

    def test_render_uart_writes_a_real_time_terminal_gif(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'uart.jsonl'
            log = rec.ChunkLog(path)
            for at, data in ((10.0, b''), (10.5, b'OpenSBI v1.5\r\n'), (10.505, b'Platform\r\n'), (11.5, b'# ')):
                log(data, at)
            log.close()
            out = Path(directory) / 'uart.gif'
            with mock.patch('sys.stdout', new_callable=io.StringIO) as stdout:
                self.assertEqual(rec.main(['render-uart', str(path), '--out', str(out), '--hold', '2000']), 0)
            summary = json.loads(stdout.getvalue())
            self.assertEqual((summary['chunks'], summary['distinct_screens'], summary['gif_frames']), (4, 4, 3))
            self.assertEqual(summary['color'], '0xa0')
            with Image.open(out) as movie:
                delays = []
                for n in range(movie.n_frames):
                    movie.seek(n)
                    delays.append(movie.info['duration'])
                last = movie.convert('RGB')
            self.assertEqual(delays, [510, 990, 2000])   # the 5 ms screen's time went to the blank one
            terminal = rec.Terminal()
            terminal.feed(b'OpenSBI v1.5\r\nPlatform\r\n# ')
            expected = media.rgb(rec.capture(terminal.screen(), rec.reference_font(), rec.UART_COLOR))
            self.assertEqual(last.tobytes(), expected)
            self.assertEqual(summary['gif_sha256'], hashlib.sha256(out.read_bytes()).hexdigest())


    def test_render_uart_pauses_are_editorial_holds_after_their_text(self):
        chunks = [(10.0, b''), (10.5, b'Open'), (10.6, b'SBI |_|\r\n'), (11.0, b'Linux\r\n'), (11.5, b'# ')]
        self.assertEqual(rec.pause_points(chunks, [('|_|', 2000), ('OpenSBI', 500)]), [(2, 2000), (2, 500)])
        with self.assertRaisesRegex(ValueError, 'not in the capture'):
            rec.pause_points(chunks, [('Doom', 100)])
        for bad in ('x', '=5', 'x=0', 'x=30001', 'x=1.5'):
            with self.subTest(bad=bad), self.assertRaises(Exception):
                rec.pause_argument(bad)
        self.assertEqual(rec.pause_argument('a=b=250'), ('a=b', 250))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'uart.jsonl'
            log = rec.ChunkLog(path)
            for at, data in chunks:
                log(data, at)
            log.close()
            out = Path(directory) / 'uart.gif'
            with mock.patch('sys.stdout', new_callable=io.StringIO) as stdout:
                self.assertEqual(rec.main(['render-uart', str(path), '--out', str(out), '--hold', '1000',
                                           '--pause', '|_|=2000']), 0)
            summary = json.loads(stdout.getvalue())
            self.assertEqual(summary['pauses'], [{'text': '|_|', 'ms': 2000, 'chunk': 2}])
            with Image.open(out) as movie:
                delays = []
                for n in range(movie.n_frames):
                    movie.seek(n)
                    delays.append(movie.info['duration'])
            self.assertEqual(delays, [500, 100, 2400, 500, 1000])   # the banner screen: 400 ms real + 2000 held


class FakeJtag:
    """n2a_jtag_keyboard's key_strokes/send_all, recording every delivered scan code."""
    BATCH_SECONDS = 3.0

    def __init__(self, fail_after=None):
        self.sent = bytearray()
        self.fail_after = fail_after

    def key_strokes(self, data):
        from tools.jtag import n2a_jtag_keyboard
        return n2a_jtag_keyboard.key_strokes(data)

    def send_all(self, session, codes, *, deadline, sleep):
        if self.fail_after is not None and len(self.sent) >= self.fail_after:
            raise RuntimeError('JTAG delivery uncertain')
        self.sent += codes
        return len(codes)


class ScriptTests(unittest.TestCase):
    def test_parse_script(self):
        steps = rec.parse_script('# demo\n\ntype ls /\npress q\nwait 2.5\n')
        self.assertEqual(steps, [('type', 'ls /'), ('press', 'q'), ('wait', 2.5)])
        demo = rec.parse_script((rec.ROOT / 'src/nand2linux/tools/n2l_vga_shell_demo.txt').read_text())
        typed = [a for v, a in demo if v == 'type']
        self.assertEqual(typed, ['clear', 'pwd', 'ls', 'ls /', 'uname -a', 'cat /proc/cpuinfo', 'free', 'top'])
        self.assertIn(('press', 'q'), demo)
        for bad in ('run ls', 'type', 'wait x', 'wait 0', 'wait 61', 'type caf\xe9', '# only a comment',
                    'type \x01', 'wait 1\n' * 65):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                rec.parse_script(bad)

    def typist(self, steps, prompted, jtag=None, seed=7):
        log = []
        typist = rec.Typist(object(), steps, seed=seed, log=log.append, jtag=jtag or FakeJtag(),
                            sleep=lambda s: None)
        typist.start(prompted)
        self.assertTrue(typist.done.wait(5))
        return typist, log

    def test_typist_waits_for_the_prompt_and_types_every_key(self):
        from tools.jtag import n2a_jtag_keyboard
        polls = []
        jtag = FakeJtag()
        with mock.patch.object(rec, 'THINK_SECONDS', 0):
            typist, log = self.typist([('type', 'ls /'), ('press', 'q'), ('wait', 0.01)],
                                      lambda: polls.append(1) or len(polls) > 3, jtag)
        self.assertIsNone(typist.error)
        self.assertEqual(len(polls), 4)                          # typing started only once prompted
        self.assertEqual(bytes(jtag.sent), n2a_jtag_keyboard.keys_to_scancodes(b'ls /\nq')[0])
        self.assertEqual(typist.keys, 6)
        keys = [item for item in log if 'key' in item]
        self.assertEqual([item['key'] for item in keys], list(range(6)))
        self.assertEqual([item['verb'] for item in log if 'verb' in item], ['type', 'press', 'wait'])
        self.assertTrue(all('utc' in item and 'at' in item for item in log))

    def test_typing_intervals_are_seeded(self):
        def intervals(seed):
            clock = iter(range(10 ** 6))
            slept = []
            typist = rec.Typist(object(), [('press', 'abc')], seed=seed, log=lambda item: None,
                                jtag=FakeJtag(), clock=lambda: 0.0, sleep=slept.append)
            typist.start(lambda: True)
            typist.done.wait(5)
            return [s for s in slept if s != rec.KEY_HOLD_SECONDS]
        self.assertEqual(intervals(1), intervals(1))
        self.assertNotEqual(intervals(1), intervals(2))
        self.assertTrue(all(rec.KEY_GAP_SECONDS[0] <= s <= rec.KEY_GAP_SECONDS[1] for s in intervals(3)))

    def test_typist_errors_end_the_script(self):
        with mock.patch.object(rec, 'PROMPT_WAIT_SECONDS', 0.0):
            typist, log = self.typist([('type', 'pwd'), ('type', 'ls')], lambda: False)
        self.assertIn('no prompt', typist.error)
        self.assertEqual(typist.keys, 0)
        with mock.patch.object(rec, 'THINK_SECONDS', 0):
            typist, log = self.typist([('type', 'pwd')], lambda: True, FakeJtag(fail_after=4))
        self.assertIn('uncertain', typist.error)
        self.assertEqual(log[-1]['error'], typist.error)
        typist = rec.Typist(object(), [('wait', 30)], seed=1, log=lambda item: None, jtag=FakeJtag())
        typist.start(lambda: True)
        typist.stop()
        self.assertTrue(typist.finished())
        self.assertIn('stopped', typist.error)


class ScriptPhaseTests(unittest.TestCase):
    image = image_text('# ')

    def test_script_phase_ends_after_the_script_and_a_trailing_prompt(self):
        transport, session = boot_session(self.image, mode='linux')
        state = {}
        transport.on_chunk = lambda offset: (offset == 0 and 'started' in state and not state.get('sent') and
                                             (state.update(sent=1), transport.emit_text(b'pwd\r\n/root\r\n# ')))

        def on_claim(prompted):
            self.assertTrue(prompted())                        # idle at the proven prompt: no text yet
            state['prompted'] = prompted
            state['started'] = 1
        finished = mock.Mock(side_effect=lambda: state.get('sent') == 1 and state.setdefault('finish', 0) or
                             state.update(finish=state.get('finish', 0) + 1) or state['finish'] > 3)
        summary = rec.record(session, lambda *a: None, phase='script', interval_s=0.01, max_seconds=5,
                             quiet_s=0.05, on_claim=on_claim, finished=finished)
        self.assertEqual(summary['stop'], 'prompt')
        self.assertTrue(state['prompted']())
        self.assertTrue(summary['console'].endswith(b'/root\r\n# '))
        self.assertEqual(session.status.mode, 'unknown')         # a final sync proves the shell
        self.assertEqual(transport.token, 0)
        transport, session = boot_session(self.image, mode='linux')
        summary = rec.record(session, lambda *a: None, phase='script', interval_s=0.01, max_seconds=0.3,
                             quiet_s=0.05, on_claim=lambda prompted: None, finished=lambda: False)
        self.assertEqual(summary['stop'], 'max-seconds')

    def test_script_admission(self):
        for mode in ('boot-pending', 'unknown'):
            transport, session = boot_session(self.image, mode=mode)
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                rec.record(session, lambda *a: None, phase='script', interval_s=0.01, max_seconds=1,
                           on_claim=lambda p: None, finished=lambda: True)
            self.assertEqual(transport.requests, [])
        transport, session = boot_session(self.image, mode='linux')
        for kwargs in ({}, {'on_claim': lambda p: None}, {'finished': lambda: True}):
            with self.assertRaises(ValueError):
                rec.record(session, lambda *a: None, phase='script', **kwargs)
        with self.assertRaises(ValueError):
            rec.record(session, lambda *a: None, phase='run', on_claim=lambda p: None, finished=lambda: True)

    def test_publication_needs_the_uart_boot_and_a_clean_script(self):
        good = {'font_check': {'font_match': True, 'color_match': True, 'ctrl_match': True},
                'boot_record': 'uart', 'uart_boot': {'stop': 'prompt'}, 'script': {'error': None},
                'run': {'stop': 'prompt'}}
        self.assertTrue(rec.publishable(good))
        self.assertFalse(rec.publishable(dict(good, uart_boot={'stop': 'max-seconds'})))
        self.assertFalse(rec.publishable(dict(good, script={'error': 'TransferError: x'})))
        self.assertFalse(rec.publishable(dict(good, script={'error': None, 'stop_error': 'RuntimeError: x'})))
        self.assertFalse(rec.publishable(dict(good, run={'stop': 'max-seconds'})))

    def test_script_session_without_yes_opens_neither_board_nor_keyboard(self):
        with tempfile.TemporaryDirectory() as directory:
            names = []
            for name, data in (('fw.bin', b'\x6f' * 64), ('Image', b'\x13' * 256), ('n2l.dtb', b'\xd0\x0d' * 32)):
                (Path(directory) / name).write_bytes(data)
                names.append(str(Path(directory) / name))
            out = Path(directory) / 'record'
            refuse = mock.Mock(side_effect=AssertionError('device touched'))
            development = functools.partial(dma.read_plan, production=False)
            script = rec.ROOT / 'src/nand2linux/tools/n2l_vga_shell_demo.txt'
            with mock.patch.object(core, 'open_port', refuse), mock.patch.object(dma, 'read_plan', development), \
                    mock.patch('src.nand2linux.tools.n2l_headless.hardware_free', refuse), \
                    mock.patch.object(rec, 'open_keyboard', refuse), \
                    mock.patch('sys.stdout', new_callable=io.StringIO) as stdout:
                code = rec.main(['session', '--firmware', names[0], '--kernel', names[1], '--dtb', names[2],
                                 '--boot-record', 'uart', '--script', str(script), '--seed', '9',
                                 '--out', str(out)], settings={'port': '/dev/ttyUSB-test'})
                self.assertEqual(code, 0)
                result = json.loads(stdout.getvalue())
                self.assertEqual((result['status'], result['boot_record']), ('plan', 'uart'))
                self.assertEqual((result['script']['steps'], result['script']['seed']), (13, 9))
                stdout.truncate(0)
                stdout.seek(0)
                code = rec.main(['session', '--firmware', names[0], '--kernel', names[1], '--dtb', names[2],
                                 '--script', str(script), '--program', names[0], '--out', str(out)],
                                settings={'port': '/dev/ttyUSB-test'})
            self.assertEqual(code, 2)
            self.assertFalse(out.exists())
            refuse.assert_not_called()


class OrchestrationSession:
    """core.Session for run_session: records the order of the board steps it is asked for."""

    def __init__(self, calls):
        self.calls = calls
        self._boot_transcript = bytearray(b'OpenSBI\r\n# ')

    def dma_load(self, prepared, plan, **options):
        self.calls.append('dma')
        return {'mode': 'boot-pending', 'segments': []}

    def sync_linux(self):
        self.calls.append('sync')
        return {'mode': 'linux', 'prompt': '# '}

    def disconnect(self):
        self.calls.append('disconnect')


def stopper(error):
    """Typist.stop, or one that stops the thread and then reports it could not (a stuck thread)."""
    real = rec.Typist.stop
    if error is None:
        return real

    def stop(typist, *args):
        real(typist, *args)
        raise error
    return stop


class SessionOrchestrationTests(unittest.TestCase):
    """`session --yes --script`: the keyboard opens after the boot sync and font check, and the typist,
    logs and transport are cleaned up on success, a typing error and a failing phase."""

    def run_script(self, script, *, send=None, record_error=None, stop_error=None):
        from tools.jtag import n2a_jtag_keyboard
        calls, sent = [], bytearray()

        def deliver(session, codes, *, deadline, sleep):
            if send is not None:
                send(sent)
            sent.extend(codes)
            return len(codes)

        def boot(session, sink, *, max_seconds, quiet_s):
            calls.append('uart-boot')
            return {'phase': 'uart-boot', 'stop': 'prompt', 'started_at': 1.0, 'prompt_at': 5.0}

        def font(session, reference):
            calls.append('font')
            return {'font_match': True, 'color_match': True, 'ctrl_match': True}

        def record(session, sink, *, phase, on_claim, finished, **options):
            self.assertEqual(phase, 'script')
            calls.append('record')
            on_claim(lambda: True)
            if record_error is not None:
                raise record_error
            for _ in range(500):
                if finished():
                    break
                time.sleep(0.01)
            return {'phase': 'script', 'stop': 'prompt', 'console': b'# ', 'frames': 3}

        transport = mock.Mock()
        transport.close.side_effect = lambda: calls.append('close') or 'closed'

        def keyboard(settings):
            calls.append('keyboard')
            return transport, object(), {'jtag_cable': 'USB-Blaster [test]', 'jtag_device': '@1: test'}

        with tempfile.TemporaryDirectory() as directory:
            names = []
            for name, data in (('fw.bin', b'\x6f' * 64), ('Image', b'\x13' * 256), ('n2l.dtb', b'\xd0\x0d' * 32)):
                (Path(directory) / name).write_bytes(data)
                names.append(str(Path(directory) / name))
            (Path(directory) / 'demo.txt').write_text(script)
            args = argparse.Namespace(port=None, firmware=names[0], kernel=names[1], dtb=names[2], program=None,
                                      arguments=None, script=str(Path(directory) / 'demo.txt'), seed=5,
                                      boot_record='uart', interval=0.03, quiet=1.0, boot_seconds=60,
                                      run_seconds=60, yes=True)
            out = Path(directory) / 'record'
            development = functools.partial(dma.read_plan, production=False)
            with mock.patch.object(core, 'open_port', lambda port: object()), \
                    mock.patch.object(core, 'Session', lambda port, **logs: OrchestrationSession(calls)), \
                    mock.patch.object(dma, 'read_plan', development), \
                    mock.patch('src.nand2linux.tools.n2l_headless.hardware_free', lambda: None), \
                    mock.patch.object(n2a_jtag_keyboard, 'send_all', deliver), \
                    mock.patch.object(rec, 'uart_boot', boot), mock.patch.object(rec, 'font_check', font), \
                    mock.patch.object(rec, 'record', record), mock.patch.object(rec, 'THINK_SECONDS', 0), \
                    mock.patch.object(rec, 'KEY_HOLD_SECONDS', 0), mock.patch.object(rec, 'KEY_GAP_SECONDS', (0, 0)), \
                    mock.patch.object(rec.Typist, 'stop', stopper(stop_error)):
                code, result = rec.run_session(args, {'port': '/dev/ttyUSB-test'}, out=out, keyboard=keyboard)
            keys = [json.loads(line) for line in (out / 'keys.jsonl').read_text().splitlines()]
            saved = json.loads((out / 'result.json').read_text())
        return code, result, saved, calls, bytes(sent), keys

    def test_keyboard_opens_after_the_boot_sync_and_font_check(self):
        from tools.jtag import n2a_jtag_keyboard
        code, result, saved, calls, sent, keys = self.run_script('type ls\npress q\n')
        self.assertEqual(code, 0)
        self.assertEqual(calls, ['dma', 'uart-boot', 'sync', 'font', 'keyboard', 'record', 'sync',
                                 'disconnect', 'close'])
        self.assertEqual(sent, n2a_jtag_keyboard.keys_to_scancodes(b'ls\nq')[0])
        script = result['script']
        self.assertEqual((script['keys'], script['error'], script['keyboard_close']), (4, None, 'closed'))
        self.assertEqual((script['jtag_cable'], script['seed'], script['steps']), ('USB-Blaster [test]', 5, 2))
        self.assertNotIn('stop_error', script)
        self.assertTrue(result['publishable'])
        self.assertEqual(saved['script'], script)
        self.assertEqual([item['key'] for item in keys if 'key' in item], [0, 1, 2, 3])

    def test_typing_error_is_recorded_and_everything_is_closed(self):
        def fail(sent):
            if len(sent) >= 2:
                raise RuntimeError('JTAG delivery uncertain')
        code, result, saved, calls, sent, keys = self.run_script('type ls\n', send=fail)
        self.assertEqual(code, 1)
        self.assertIn('uncertain', result['script']['error'])
        self.assertFalse(result['publishable'])
        self.assertEqual(calls[-2:], ['disconnect', 'close'])
        self.assertEqual(result['script']['keyboard_close'], 'closed')
        self.assertEqual(keys[-1]['error'], result['script']['error'])

    def test_failing_phase_stops_the_typist_and_closes_the_transport(self):
        code, result, saved, calls, sent, keys = self.run_script(
            'wait 30\ntype ls\n', record_error=RuntimeError('readout failed'))
        self.assertEqual(code, 1)
        self.assertEqual(result['error'], 'RuntimeError: readout failed')
        self.assertEqual(calls[-2:], ['disconnect', 'close'])
        self.assertEqual(result['script']['keyboard_close'], 'closed')
        self.assertNotIn('stop_error', result['script'])
        self.assertEqual(sent, b'')
        self.assertEqual([item.get('verb') for item in keys], ['wait', None])   # stopped during the wait
        self.assertIn('stopped', keys[-1]['error'])
        self.assertEqual(saved['error'], result['error'])

    def test_typist_stop_failure_is_recorded_without_masking_the_phase_error(self):
        code, result, saved, calls, sent, keys = self.run_script(
            'wait 30\n', record_error=RuntimeError('readout failed'),
            stop_error=RuntimeError('typist did not stop'))
        self.assertEqual(code, 1)
        self.assertEqual(result['error'], 'RuntimeError: readout failed')
        self.assertEqual(result['script']['stop_error'], 'RuntimeError: typist did not stop')
        self.assertEqual(calls[-2:], ['disconnect', 'close'])
        self.assertEqual(saved['script']['stop_error'], result['script']['stop_error'])
        code, result, saved, calls, sent, keys = self.run_script(
            'press q\n', stop_error=RuntimeError('typist did not stop'))
        self.assertEqual(code, 1)
        self.assertNotIn('error', result)
        self.assertEqual(result['script']['stop_error'], 'RuntimeError: typist did not stop')
        self.assertFalse(result['publishable'])
        self.assertEqual(result['script']['keyboard_close'], 'closed')
