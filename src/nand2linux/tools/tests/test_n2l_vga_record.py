"""VGA readout recording and GIF rendering on synthetic input; no device."""
import base64
import functools
import hashlib
import io
import json
import tempfile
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
