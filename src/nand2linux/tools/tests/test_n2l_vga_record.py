"""VGA readout recording and GIF rendering on synthetic input; no device."""
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from src.nand2linux.tools import n2l_capture_media as media
from src.nand2linux.tools import n2l_console as core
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
