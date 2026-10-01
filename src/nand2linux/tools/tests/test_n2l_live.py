"""Pure fake-duplex tests. No process, compiler, tty or device access."""
import dataclasses
import unittest

from src.nand2linux.tools import n2l_live as p


class LiveContractTests(unittest.TestCase):
    def setUp(self):
        self.owner = 0x123456789abcdef0
        self.tx = p.VideoSender(self.owner)
        self.rx = p.VideoReceiver(self.owner)
        self.decoder = p.Decoder(self.owner)
        self.blank = b' ' * p.CELLS

    def transfer(self, update, *, acknowledge=True):
        ack = None
        for frame in update.frames:
            wire = frame.encode()
            self.assertLessEqual(len(wire), p.MAX_WIRE)
            decoded = []
            for offset in range(0, len(wire), 7):
                decoded.extend(self.decoder.feed(wire[offset:offset+7]))
            self.assertEqual(decoded, [frame])
            ack = self.rx.accept(decoded[0])
        self.assertIsNotNone(ack)
        if acknowledge:
            self.tx.ack(p.Frame.decode(ack.encode(), self.owner))
        return ack

    def baseline(self):
        self.tx.sample(self.blank)
        self.transfer(self.tx.begin())

    def test_binary_all_values_and_maximum_fragment(self):
        for value in (b'\0'*192, b'\xff'*192, bytes(range(192))):
            f = p.Frame(p.FULL, self.owner, 1, total=len(value), data=value)
            self.assertEqual(p.Frame.decode(f.encode(), self.owner), f)
        self.assertEqual(p.uncobs(p.cobs(bytes(range(256)))), bytes(range(256)))

    def test_wrong_owner_crc_and_bounds(self):
        f = p.Frame(p.INPUT, self.owner, 1, total=3, data=b'abc')
        with self.assertRaises(p.ProtocolError): p.Frame.decode(f.encode(), 2)
        bad = bytearray(f.encode()); bad[-3] ^= 3
        with self.assertRaises(p.ProtocolError): p.Frame.decode(bytes(bad), self.owner)
        for change in ({'data': b'a'*193, 'total': 193}, {'offset': 2}, {'seq': 2**32}, {'kind': 0}):
            with self.assertRaises(p.ProtocolError): dataclasses.replace(f, **change).encode()

    def test_printk_truncated_oversize_and_bounded_resync(self):
        frame = p.Frame(p.READY, self.owner).encode()
        self.assertEqual(self.decoder.feed(b'random: crng init done\r\n'+frame), [None])
        self.assertEqual(self.decoder.feed(frame), [p.Frame(p.READY, self.owner)])
        self.assertEqual(self.decoder.feed(b'x'*300+b'\0'+frame), [None, p.Frame(p.READY, self.owner)])
        self.assertEqual(self.decoder.feed(frame[:5]), [])
        self.assertEqual(self.decoder.feed(b'\0'+frame), [None, p.Frame(p.READY, self.owner)])
        self.assertEqual(self.decoder.feed(b'x'*4096), [])
        self.assertEqual(self.decoder.scanned, 4096)
        with self.assertRaises(p.ProtocolError): self.decoder.feed(b'x')

    def test_full_then_sparse_delta_and_dense_fallback(self):
        self.baseline()
        new = self.blank[:100] + b'word' + self.blank[104:]
        self.tx.sample(new); update = self.tx.begin()
        self.assertEqual(update.frames[0].kind, p.DELTA)
        self.transfer(update)
        self.assertEqual(self.rx.base, new)
        self.tx.sample(b'X'*2400); update = self.tx.begin()
        self.assertEqual(update.frames[0].kind, p.FULL)
        self.transfer(update)

    def test_acknowledged_base_coalescing_revert_and_immutable_inflight(self):
        self.baseline()
        b = b'B'+self.blank[1:]
        self.tx.sample(b); first = self.tx.begin()
        old_frames = first.frames
        self.tx.sample(b'BC'+self.blank[2:])
        self.tx.sample(b' D'+self.blank[2:])  # reverts B, retains new D
        self.assertIsNone(self.tx.begin())
        self.assertEqual(self.tx.base, self.blank)
        self.assertEqual(first.frames, old_frames)
        self.transfer(first)
        second = self.tx.begin()
        self.assertEqual(second.base, first.seq)
        self.transfer(second)
        self.assertEqual(self.rx.base, b' D'+self.blank[2:])

    def test_dropped_b_recompute_c_against_acknowledged_a(self):
        self.baseline()
        self.tx.sample(b'B'+self.blank[1:])
        self.tx.sample(b'BC'+self.blank[2:])  # unsent B replaced, still based on A
        self.transfer(self.tx.begin())
        self.assertEqual(self.rx.base[:2], b'BC')

    def test_lost_ack_full_resync_not_delta_from_sent_sample(self):
        self.baseline()
        self.tx.sample(b'B'+self.blank[1:]); update = self.tx.begin()
        self.transfer(update, acknowledge=False)
        self.assertEqual(self.tx.base, self.blank)
        self.tx.sample(b'BC'+self.blank[2:]); self.tx.resync()
        replacement = self.tx.begin()
        self.assertEqual(replacement.frames[0].kind, p.FULL)
        self.transfer(replacement)
        self.assertEqual(self.rx.base[:2], b'BC')

    def test_partial_video_never_published_and_bad_fragment_stales(self):
        self.tx.sample(self.blank); update = self.tx.begin()
        self.assertIsNone(self.rx.accept(update.frames[0]))
        self.assertIsNone(self.rx.base)
        with self.assertRaises(p.ProtocolError): self.rx.accept(update.frames[2])
        self.assertTrue(self.rx.stale)
        self.assertIsNone(self.rx.base)
        self.tx.resync(); self.transfer(self.tx.begin())

    def test_exact_retired_ack_is_inert_and_history_is_bounded(self):
        self.tx.sample(self.blank)
        old_ack = self.transfer(self.tx.begin(), acknowledge=False)
        self.tx.resync(); self.tx.resync()
        self.tx.sample(b'B'+self.blank[1:]); current = self.tx.begin()
        for _ in range(2):
            self.tx.ack(old_ack)
            self.assertIs(self.tx.inflight, current)
            self.assertIsNone(self.tx.base)
            self.assertEqual(self.tx.base_seq, 0)
        for bad in (dataclasses.replace(old_ack, session=2),
                    dataclasses.replace(old_ack, seq=999),
                    dataclasses.replace(old_ack, data=b'bad!')):
            with self.assertRaises(p.ProtocolError): self.tx.ack(bad)
        current_ack = self.transfer(current, acknowledge=False)
        self.tx.resync()
        with self.assertRaises(p.ProtocolError): self.tx.ack(old_ack)
        self.tx.ack(current_ack)
        self.assertIsNone(self.tx.base)
        self.transfer(self.tx.begin())
        self.assertEqual(self.tx.base, current.target)

    def test_wrong_base_duplicate_ack_overlap_crc(self):
        self.baseline()
        self.tx.sample(b'B'+self.blank[1:]); update = self.tx.begin()
        with self.assertRaises(p.ProtocolError):
            self.rx.accept(dataclasses.replace(update.frames[0], base=99))
        with self.assertRaises(p.ProtocolError): self.tx.ack(p.Frame(p.VIDEO_ACK, self.owner, 999))
        for body in (b'\0\0\0\2ab\0\1\0\1z', b'\0\0\0\0', b'\x09\x5f\0\2ab', b'\0'):
            with self.assertRaises(p.ProtocolError): p.reconstruct(self.blank, body)
        self.tx.resync(); update = self.tx.begin()
        frames = list(update.frames)
        frames[-1] = dataclasses.replace(frames[-1], data=frames[-1].data[:-1]+b'X')
        with self.assertRaises(p.ProtocolError):
            for frame in frames: self.rx.accept(frame)
        self.assertEqual(self.rx.base, self.blank)

    def test_input_pipeline_no_per_key_roundtrip_and_partial_delivery(self):
        host, guest = p.InputSender(self.owner), p.InputReceiver(self.owner)
        host.enqueue(b'\x03\x1b[A'+b'z'*140)
        frames = [host.next() for _ in range(4)]
        self.assertIsNone(host.next())
        for frame in frames: guest.accept(p.Frame.decode(frame.encode(), self.owner))
        self.assertIsNone(guest.delivered(1))
        ack = guest.delivered(31)
        host.ack(ack)
        self.assertIsNotNone(host.next())

    def test_input_gap_duplicate_corruption_and_lost_ack_never_replay(self):
        for bad_seq in (0, 2):
            guest = p.InputReceiver(self.owner)
            with self.assertRaises(p.ProtocolError):
                guest.accept(p.Frame(p.INPUT, self.owner, bad_seq, total=1, data=b'x'))
            with self.assertRaises(p.ProtocolError):
                guest.accept(p.Frame(p.INPUT, self.owner, 1, total=1, data=b'x'))
        host = p.InputSender(self.owner); host.enqueue(b'ab'); frame = host.next()
        guest = p.InputReceiver(self.owner); guest.accept(frame)
        guest.delivered(1)
        with self.assertRaises(p.ProtocolError): guest.delivered(0)
        self.assertEqual(guest.pending[0][1], 1)
        with self.assertRaises(p.ProtocolError): host.fail('ACK deadline')
        with self.assertRaises(p.ProtocolError): host.next()
        self.assertEqual(host.inflight[1], b'ab')

    def test_input_queue_bound_rejects_whole_paste(self):
        host = p.InputSender(self.owner)
        host.enqueue(b'x'*4096)
        with self.assertRaises(p.ProtocolError): host.enqueue(b'y')
        self.assertEqual(len(host.pending), 4096)
        host.next()
        with self.assertRaises(p.ProtocolError): host.enqueue(b'y')

    def test_input_ack_can_interleave_independent_video_fragments(self):
        self.tx.sample(self.blank); update = self.tx.begin()
        key = p.Frame(p.INPUT_ACK, self.owner, 1, total=2, data=b'\0\1')
        stream = update.frames[0].encode()+key.encode()+update.frames[1].encode()
        self.assertEqual(self.decoder.feed(stream), [update.frames[0], key, update.frames[1]])
        self.assertLessEqual(max(len(f.encode()) for f in update.frames), 222)

    def test_glyphs_cursor_cp437_and_no_terminal_controls(self):
        out = p.glyphs(bytes(range(256)))
        self.assertEqual(len(out), 256)
        self.assertEqual(out[0xdb], '█')
        self.assertEqual(out[0xc4], '─')
        self.assertEqual(out[27], '·')
        self.assertEqual(out[127], '·')
        self.assertTrue(all(ord(ch) >= 32 and ord(ch) != 127 for ch in out))


if __name__ == '__main__':
    unittest.main()
