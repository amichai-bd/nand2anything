"""Framing revision isolation; no service capability or device claims."""
import dataclasses
import struct
import unittest

from src.nand2linux.tools import n2l_live as p


class VersionTests(unittest.TestCase):
    def test_legacy_wire_bytes_unchanged(self):
        frame = p.Frame(p.INPUT, 17, 3, total=3, data=b'abc')
        raw = struct.pack('>2sBBQIIHH', b'NV', 1, p.INPUT, 17, 3, 0, 0, 3) + b'abc'
        self.assertEqual(frame.encode(), p.cobs(raw + struct.pack('>I', p.crc(raw))) + b'\0')
        self.assertEqual(p.Frame.decode(frame.encode(), 17), frame)

    def test_explicit_revision_roundtrip_and_cross_rejection(self):
        for revision in p.VERSIONS:
            frame = p.Frame(p.FULL, 17, total=192, data=bytes(range(192)), version=revision)
            self.assertLessEqual(len(frame.encode()), p.MAX_WIRE)
            self.assertEqual(p.Frame.decode(frame.encode(), 17, version=revision), frame)
            with self.assertRaises(p.ProtocolError):
                p.Frame.decode(frame.encode(), 17, version=3-revision)
        with self.assertRaises(p.ProtocolError):
            p.Frame.decode(p.Frame(p.READY, 17, version=2).encode(), 17)

    def test_decoder_never_learns_version_from_peer(self):
        for expected in p.VERSIONS:
            decoder = p.Decoder(17, version=expected)
            wrong = p.Frame(p.READY, 17, version=3-expected).encode()
            right = p.Frame(p.READY, 17, version=expected)
            self.assertEqual(decoder.feed(wrong + right.encode()), [None, right])
            self.assertEqual(decoder.errors, 1)
            self.assertEqual(decoder.version, expected)

    def test_unsupported_and_noninteger_versions(self):
        for revision in (0, 3, 255, True, False, 1.0, '1', None):
            with self.subTest(revision=revision):
                with self.assertRaises(p.ProtocolError):
                    dataclasses.replace(p.Frame(p.READY, 17), version=revision).encode()
                with self.assertRaises(p.ProtocolError):
                    p.Decoder(17, version=revision)
                with self.assertRaises(p.ProtocolError):
                    p.Frame.decode(p.Frame(p.READY, 17).encode(), 17, version=revision)
                for factory in (p.VideoSender, p.VideoReceiver, p.InputSender, p.InputReceiver):
                    with self.assertRaises(p.ProtocolError):
                        factory(17, version=revision)

    def test_video_full_delta_and_retired_ack_in_both_revisions(self):
        for revision in p.VERSIONS:
            sender = p.VideoSender(17, version=revision)
            receiver = p.VideoReceiver(17, version=revision)
            for target in (b'A'*p.CELLS, b'B'+b'A'*(p.CELLS-1)):
                sender.sample(target)
                update = sender.begin()
                for frame in update.frames:
                    self.assertEqual(frame.version, revision)
                    decoded = p.Frame.decode(frame.encode(), 17, version=revision)
                    ack = receiver.accept(decoded)
                self.assertEqual(ack.version, revision)
                with self.assertRaises(p.ProtocolError):
                    sender.ack(dataclasses.replace(ack, version=3-revision))
                self.assertIsNotNone(sender.inflight)
                sender.ack(ack)
                self.assertEqual(sender.base, target)
                self.assertEqual(receiver.base, target)
            sender.sample(b'C'*p.CELLS)
            abandoned = sender.begin()
            sender.resync()
            self.assertEqual(sender.retired_ack.version, revision)
            sender.ack(sender.retired_ack)
            self.assertEqual(sender.base_seq, abandoned.seq-1)
            sender.sample(b'D'*p.CELLS)
            self.assertEqual(sender.begin().frames[0].kind, p.FULL)

    def test_video_cross_revision_fragment_invalidates_assembly(self):
        for revision in p.VERSIONS:
            sender = p.VideoSender(17, version=revision)
            receiver = p.VideoReceiver(17, version=revision)
            sender.sample(b'A'*p.CELLS)
            frames = sender.begin().frames
            receiver.accept(frames[0])
            with self.assertRaises(p.ProtocolError):
                receiver.accept(dataclasses.replace(frames[1], version=3-revision))
            self.assertTrue(receiver.stale)
            self.assertIsNone(receiver.base)
            self.assertIsNone(receiver.assembly)
            self.assertFalse(receiver.body)

    def test_input_partial_delivery_and_cross_revision_ack(self):
        for revision in p.VERSIONS:
            sender = p.InputSender(17, version=revision)
            receiver = p.InputReceiver(17, version=revision)
            sender.enqueue(b'pwd\n')
            frame = sender.next()
            self.assertEqual(frame.version, revision)
            receiver.accept(p.Frame.decode(frame.encode(), 17, version=revision))
            self.assertIsNone(receiver.delivered(2))
            ack = receiver.delivered(2)
            self.assertEqual(ack.version, revision)
            sender.ack(ack)
            self.assertFalse(sender.inflight)
            sender.enqueue(b'x')
            receiver.accept(sender.next())
            ack = receiver.delivered(1)
            with self.assertRaises(p.ProtocolError):
                sender.ack(dataclasses.replace(ack, version=3-revision))
            self.assertEqual(sender.inflight, {2: b'x'})
            with self.assertRaises(p.ProtocolError):
                sender.ack(ack)  # wrong-revision ACK is a sticky delivery fault

    def test_input_cross_revision_fault_does_not_queue_or_revive(self):
        for revision in p.VERSIONS:
            receiver = p.InputReceiver(17, version=revision)
            frame = p.Frame(p.INPUT, 17, 1, total=1, data=b'x', version=revision)
            with self.assertRaises(p.ProtocolError):
                receiver.accept(dataclasses.replace(frame, version=3-revision))
            self.assertFalse(receiver.pending)
            self.assertEqual(receiver.seq, 0)
            with self.assertRaises(p.ProtocolError):
                receiver.accept(frame)


if __name__ == '__main__':
    unittest.main()
