"""Wire-visible framing and fail-closed input tests for boot DMA W frames."""

import struct
import unittest
import zlib

from src.nand2linux.tools.n2l_dma_codec import (
    crc128_n2p, decode_manifest_reply, decode_status_reply,
    decode_verify_reply, decode_write_reply, decode_boot_reply,
    decode_readback_reply, encode_readback_query,
    encode_manifest, encode_status_query, encode_verify_query,
    encode_boot_request, encode_boot_commit, encode_write,
)


def crc128_reference(payload):
    generator = (1 << 128) | 0x87
    remainder = int.from_bytes(payload, 'big') << 128
    while remainder.bit_length() > 128:
        remainder ^= generator << (remainder.bit_length() - 129)
    return remainder


def reply(head):
    return head + struct.pack('<I', zlib.crc32(head))


class RecoveryFrameTests(unittest.TestCase):
    def test_bounded_diagnostic_read_frame_and_stored_bytes(self):
        query = encode_readback_query(7, 'kernel', 3, 16, 19)
        self.assertEqual(query[:12], struct.pack('<BIBIH', ord('R'), 7, 1, 3, 16))
        self.assertEqual(len(query), 16)
        self.assertEqual(struct.unpack_from('<I', query, 12)[0], zlib.crc32(query[:12]))
        body = struct.pack('<BIBIH', ord('r'), 7, 1, 3, 16) + b'K' * 16
        self.assertEqual(decode_readback_reply(reply(body), 7, 'kernel', 3, 16),
                         b'K' * 16)
        for args in ((7, 'kernel', 3, 17, 19),
                     (7, 'kernel', 0, 4097, 4097),
                     (7, 'kernel', -1, 1, 19)):
            with self.assertRaises(ValueError):
                encode_readback_query(*args)
        with self.assertRaises(ValueError):
            decode_readback_reply(reply(body), 7, 'kernel', 2, 16)
        damaged = bytearray(reply(body))
        damaged[12] ^= 1
        with self.assertRaises(ValueError):
            decode_readback_reply(damaged, 7, 'kernel', 3, 16)

    def test_handoff_frames_have_no_host_entry_override(self):
        generation = 0x12345678
        request = encode_boot_request(generation)
        commit = encode_boot_commit(generation)
        self.assertEqual(request[:5], bytes.fromhex('47 78 56 34 12'))
        self.assertEqual(commit[:5], bytes.fromhex('43 78 56 34 12'))
        for frame in (request, commit):
            self.assertEqual(len(frame), 9)
            self.assertEqual(struct.unpack_from('<I', frame, 5)[0],
                             zlib.crc32(frame[:5]))
        accepted = reply(struct.pack('<BIB', ord('g'), generation, 1))
        self.assertIsNone(decode_boot_reply(accepted, generation))
        for bad in (reply(struct.pack('<BIB', ord('g'), generation, 0)),
                    reply(struct.pack('<BIB', ord('g'), generation + 1, 1)),
                    accepted[:-1] + bytes([accepted[-1] ^ 1])):
            with self.assertRaises(ValueError):
                decode_boot_reply(bad, generation)
        for encoder in (encode_boot_request, encode_boot_commit):
            with self.assertRaises(ValueError):
                encoder(0)

    def test_verify_query_and_stored_digest_reply(self):
        images = {'firmware': b'firmware', 'kernel': bytes(range(17)),
                  'dtb': b'\x00\xff'}
        query = encode_verify_query(0x12345678)
        self.assertEqual(query[:5], bytes.fromhex('56 78 56 34 12'))
        self.assertEqual(len(query), 9)
        self.assertEqual(struct.unpack_from('<I', query, 5)[0], zlib.crc32(query[:5]))
        actual = tuple(crc128_reference(images[role]) for role in images)
        head = struct.pack('<BIB', ord('v'), 0x12345678, 1) + b''.join(
            digest.to_bytes(16, 'little') for digest in actual)
        head += struct.pack('<III', 17, 23, 1250)
        result = decode_verify_reply(reply(head), 0x12345678, images)
        self.assertEqual((result.generation, result.verified, result.actual),
                         (0x12345678, True, actual))
        self.assertEqual((result.write_wait_cycles, result.scan_wait_cycles,
                          result.scan_cycles), (17, 23, 1250))
        damaged = bytearray(head)
        damaged[6] ^= 1
        mismatch = decode_verify_reply(reply(bytes(damaged[:5] + b'\x00' + damaged[6:])),
                                       0x12345678, images)
        self.assertFalse(mismatch.verified)
        for bad in (reply(bytes(damaged)), reply(head[:5] + b'\x00' + head[6:]),
                    reply(struct.pack('<BIB', ord('v'), 0x12345679, 1) + head[6:])):
            with self.assertRaises(ValueError):
                decode_verify_reply(bad, 0x12345678, images)
        with self.assertRaises(ValueError):
            encode_verify_query(0)

    def test_manifest_and_write_replies_pin_generation_and_credit(self):
        self.assertEqual(decode_manifest_reply(reply(b'm\x01\x02\x00\x00\x00\x02')),
                         (2, 2))
        self.assertEqual(decode_manifest_reply(reply(b'm\x00' + bytes(5))),
                         (0, 0))
        self.assertEqual(decode_write_reply(reply(b'a\x02\x00\x00\x00\x34\x12\x01\x01'), 2),
                         (0x1234, True))
        self.assertEqual(decode_write_reply(reply(b'a\x02\x00\x00\x00\x34\x12\x00\x01'), 2),
                         (0x1234, False))
        for broken in (
                reply(b'm\x01' + bytes(5)),
                reply(b'm\x01\x02\x00\x00\x00\x01'),
                reply(b'm\x01\x02\x00\x00\x00\x02')[:-1] + b'\x00'):
            with self.assertRaises(ValueError):
                decode_manifest_reply(broken)
        for broken in (
                reply(b'a\x03\x00\x00\x00\x34\x12\x01\x01'),
                reply(b'a\x02\x00\x00\x00\x34\x12\x02\x01'),
                reply(b'a\x02\x00\x00\x00\x34\x12\x01\x00')):
            with self.assertRaises(ValueError):
                decode_write_reply(broken, 2)

    def test_status_query_and_drained_cursor_are_manifest_bound(self):
        query = encode_status_query(0x12345678)
        self.assertEqual(query[:5], bytes.fromhex('51 78 56 34 12'))
        self.assertEqual(len(query), 9)
        self.assertEqual(struct.unpack_from('<I', query, 5)[0], zlib.crc32(query[:5]))
        lengths = {'firmware': 4097, 'kernel': 1, 'dtb': 8192}
        # Firmware occupies sequences 0 and 1; kernel is sequence 2.
        status = decode_status_reply(reply(struct.pack(
            '<BIIBIB', ord('q'), 0x12345678, 2, 1, 0, 2)),
            0x12345678, lengths)
        self.assertEqual((status.next_sequence, status.next_role, status.next_offset),
                         (2, 1, 0))
        done = decode_status_reply(reply(struct.pack(
            '<BIIBIB', ord('q'), 0x12345678, 5, 3, 0, 2)),
            0x12345678, lengths)
        self.assertEqual((done.next_sequence, done.next_role), (5, 3))
        with self.assertRaises(ValueError):
            encode_status_query(0)
        for seq, role, offset, credits in ((2, 0, 4096, 2), (6, 3, 0, 2),
                                            (2, 1, 0, 1)):
            with self.subTest(seq=seq, role=role, credits=credits):
                frame = reply(struct.pack('<BIIBIB', ord('q'),
                                          0x12345678, seq, role, offset, credits))
                with self.assertRaises(ValueError):
                    decode_status_reply(frame, 0x12345678, lengths)
        with self.assertRaises(ValueError):
            decode_status_reply(reply(struct.pack(
                '<BIIBIB', ord('q'), 7, 2, 1, 0, 2)), 0x12345678, lengths)
        with self.assertRaises(ValueError):
            decode_status_reply(reply(struct.pack(
                '<BIIBIB', ord('q'), 0x12345678, 0, 0, 0, 2)),
                0x12345678, {**lengths, 'dtb': 0})
        damaged = bytearray(reply(struct.pack(
            '<BIIBIB', ord('q'), 0x12345678, 2, 1, 0, 2)))
        damaged[8] ^= 1
        with self.assertRaises(ValueError):
            decode_status_reply(damaged, 0x12345678, lengths)


class ManifestFrameTests(unittest.TestCase):
    def test_exact_layout_and_independent_stored_byte_digests(self):
        images = {'firmware': b'F' * 17, 'kernel': bytes(range(256)),
                  'dtb': b'\x00\xff\x00'}
        frame = encode_manifest(images)
        self.assertEqual(len(frame), 86)
        self.assertEqual(frame[:2], b'M\x01')
        for role, address, offset in [('firmware', 0x80200000, 2),
                                      ('kernel', 0x80400000, 26),
                                      ('dtb', 0x83FF0000, 50)]:
            self.assertEqual(struct.unpack_from('<II', frame, offset),
                             (address, len(images[role])))
            self.assertEqual(int.from_bytes(frame[offset + 8:offset + 24], 'little'),
                             crc128_reference(images[role]))
        self.assertEqual(struct.unpack_from('<II', frame, 74),
                         (0x80200000, 0x83FF0000))
        self.assertEqual(struct.unpack_from('<I', frame, 82)[0],
                         zlib.crc32(frame[:82]))

    def test_crc_table_matches_polynomial_division_and_rejects_missing_roles(self):
        for payload in (b'', b'123456789', bytes(range(16)),
                        bytes(range(256)) * 16):
            self.assertEqual(crc128_n2p(payload), crc128_reference(payload))
        for images in ({}, {'firmware': b'F', 'kernel': b'K'},
                       {'firmware': b'', 'kernel': b'K', 'dtb': b'D'}):
            with self.assertRaises(ValueError):
                encode_manifest(images)
        with self.assertRaises(TypeError):
            encode_manifest({'firmware': b'F', 'kernel': 'K', 'dtb': b'D'})


class WriteFrameTests(unittest.TestCase):
    def test_full_and_tail_frames_have_exact_wire_fields_and_crc(self):
        data = bytes(range(256)) * 16
        frame = encode_write('firmware', 0x1234, 0x89ABCDEF, 0, data, 4099)
        self.assertEqual(len(frame), 16 + 4096 + 4)
        self.assertEqual(frame[:16], bytes.fromhex(
            '57 00 34 12 ef cd ab 89 00 00 00 00 00 10 00 00'))
        self.assertEqual(frame[16:-4], data)
        self.assertEqual(struct.unpack('<I', frame[-4:])[0], zlib.crc32(frame[:-4]))
        self.assertNotEqual(struct.unpack('<I', frame[-4:])[0], zlib.crc32(data))

        tail = encode_write('firmware', 1, 0x89ABCDEF, 4096, b'abc', 4099)
        self.assertEqual(tail[:16], bytes.fromhex(
            '57 00 01 00 ef cd ab 89 00 10 00 00 03 00 00 00'))
        self.assertEqual(tail[16:-4], b'abc')
        self.assertEqual(struct.unpack('<I', tail[-4:])[0], zlib.crc32(tail[:-4]))

    def test_pinned_roles_and_invalid_boundaries(self):
        for role, role_id in [('firmware', 0), ('kernel', 1), ('dtb', 2)]:
            with self.subTest(role=role):
                frame = encode_write(role, 65535, 1, 0, b'X', 1)
                self.assertEqual(frame[1], role_id)
        bad = [
            ('other', 0, 1, 0, b'X', 1),
            ('firmware', -1, 1, 0, b'X', 1),
            ('firmware', 65536, 1, 0, b'X', 1),
            ('firmware', 0, 0, 0, b'X', 1),
            ('firmware', 0, 0x100000000, 0, b'X', 1),
            ('firmware', 0, 1, 1, b'X', 2),
            ('firmware', 0, 1, 0, b'', 1),
            ('firmware', 0, 1, 0, b'X' * 4097, 4097),
            ('firmware', 0, 1, 0, b'X', 2),
            ('firmware', 0, 1, 4096, b'X', 4096),
            ('dtb', 0, 1, 0, b'X', 65537),
        ]
        for args in bad:
            with self.subTest(args=args[:4]):
                with self.assertRaises(ValueError):
                    encode_write(*args)
        with self.assertRaises(TypeError):
            encode_write('firmware', 0, 1, 0, 'X', 1)


if __name__ == '__main__':
    unittest.main()
