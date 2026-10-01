"""Host transaction safety across pipelining and an uncertain write ACK."""

import struct
import unittest
import zlib
from unittest.mock import patch

from src.nand2linux.tools import n2l_dma_codec as wire
from src.nand2linux.tools.n2l_dma_transfer import Transfer, TransferError

IMAGES = {'firmware': b'firmware', 'kernel': b'kernel', 'dtb': b'dtb'}
GENERATION = 7


def reply(body):
    return body + struct.pack('<I', zlib.crc32(body))


def ack(sequence, status=1):
    return reply(struct.pack('<BIHBB', ord('a'), GENERATION, sequence, status, 1))


def status(next_sequence):
    role = 3 if next_sequence == 3 else next_sequence
    return reply(struct.pack('<BIIBIB', ord('q'), GENERATION, next_sequence, role, 0, 2))


def verified(status=1):
    digests = b''.join(wire.crc128_n2p(IMAGES[role]).to_bytes(16, 'little')
                       for role in wire.ROLE_IDS)
    return reply(struct.pack('<BIB', ord('v'), GENERATION, status) + digests +
                 struct.pack('<III', 17, 23, 1250))


class ScriptPort:
    max_write_bytes = 4096

    def __init__(self, script):
        self.script = list(script)
        self.received = bytearray()
        self.now = 0.0
        self.bauds = []
        self.drained = False
        self.baud = None
        self.boot_request_at = None
        self.high_baud_set_at = None
        self.identify_at = None
        self.ack_read_at = None
        self.first_manifest_at = None
        # (kind, bytes, clock at write start or read return), in wire order
        self.timeline = []

    def clock(self):
        return self.now

    def write(self, data, *, deadline):
        assert self.now < deadline
        assert self.baud == 2_000_000, 'boot DMA byte before the 2 Mbaud host rate'
        self.timeline.append(('write', bytes(data), self.now))
        if data == b'I' and self.identify_at is None:
            self.identify_at = self.now
        if data[:1] == b'M' and self.first_manifest_at is None:
            self.first_manifest_at = self.now
        expected, response = self.script.pop(0)
        assert data == expected
        if data == wire.encode_boot_request(GENERATION):
            self.boot_request_at = self.now
        self.received.extend(response)
        self.now += len(data) * 10 / self.baud
        return len(data)

    def read(self, count, *, deadline):
        if not self.received:
            return b''
        data = bytes(self.received[:count])
        del self.received[:count]
        self.now += len(data) * 10 / self.baud
        self.timeline.append(('read', data, self.now))
        if data == b'b' and self.ack_read_at is None:
            self.ack_read_at = self.now
        return data

    def set_baud(self, baud, *, deadline):
        assert self.now < deadline
        self.bauds.append(baud)
        self.baud = baud
        if baud == 2_000_000:
            self.high_baud_set_at = self.now

    def sleep(self, seconds, *, deadline):
        self.now += seconds

    def drain_tx(self, *, deadline):
        assert self.now < deadline
        self.drained = True


# HAS host rule: at least 20 ms from receipt of the hello to B, and of b to M.
HOST_HANDOFF_MIN_SECONDS = 0.020


def handoff_gaps(timeline):
    """Receipt-to-write gaps before B and before the first M, from the port."""
    gaps = {}
    last_read = None
    for kind, data, at in timeline:
        if kind == 'read':
            last_read = at
        elif data[:1] in (b'B', b'M'):
            gaps.setdefault(data[:1].decode(), at - last_read)
    return gaps


def script(write_results):
    chunks = [(role, index, bytes_, len(IMAGES[role]))
              for index, (role, bytes_) in enumerate(IMAGES.items())]
    writes = [(wire.encode_write(role, index, GENERATION, 0, data, length),
               write_results[index])
              for role, index, data, length in chunks]
    return [(b'I', b'N2DMA\x01\x02\n'), (b'B', b'b'),
            (wire.encode_manifest(IMAGES), reply(struct.pack('<BBIB', ord('m'), 1, GENERATION, 2))),
            *writes,
            (wire.encode_verify_query(GENERATION), verified()),
            (wire.encode_boot_request(GENERATION),
             reply(struct.pack('<BIB', ord('g'), GENERATION, 1))),
            (wire.encode_boot_commit(GENERATION), b'')]


class DmaTransferTests(unittest.TestCase):
    def test_sequence_space_ends_without_wrap_before_uart_access(self):
        # A one-byte test chunk makes both sides of the u16 boundary cheap to
        # exercise without constructing a 256 MiB test image.
        with patch.object(wire, 'CHUNK_BYTES', 1):
            accepted = {'firmware': b'F' * 65534, 'kernel': b'K', 'dtb': b'D'}
            chunks = Transfer._chunks(accepted)
            self.assertEqual((len(chunks), len(chunks) - 1), (65536, 65535))
            self.assertEqual(wire.encode_write('dtb', 65535, 1, 0, b'D', 1)[2:4],
                             b'\xff\xff')
            with self.assertRaisesRegex(ValueError, 'sequence space'):
                Transfer._chunks({'firmware': b'F' * 65535,
                                  'kernel': b'K', 'dtb': b'D'})

    def test_probe_prewrite_crc_rejection_queries_then_retries_exact_chunk(self):
        expected = script([ack(0), ack(1), ack(2)])
        first = bytearray(wire.encode_write('firmware', 0, GENERATION, 0,
                                            IMAGES['firmware'], len(IMAGES['firmware'])))
        first[-1] ^= 1
        expected[3:3] = [(bytes(first), ack(0, 0)),
                         (wire.encode_status_query(GENERATION), status(0))]
        port = ScriptPort(expected)
        result = Transfer(port).load(IMAGES, probe='bad_crc_retry')
        self.assertFalse(port.script)
        # One rate before I; B/b hands off ownership only, then the host
        # holds its handoff guard before M.
        self.assertEqual(port.bauds, [2_000_000])
        self.assertLessEqual(port.high_baud_set_at, port.identify_at)
        self.assertGreaterEqual(port.first_manifest_at - port.ack_read_at,
                                HOST_HANDOFF_MIN_SECONDS)
        self.assertEqual((result['probe_rejected_frames'], result['status_queries'],
                          result['retries'], result['commit_transmitted']),
                         (1, 1, 1, True))

    def test_probe_wrong_manifest_digest_denies_boot_without_commit(self):
        expected = script([ack(0), ack(1), ack(2)])
        wrong = bytearray(wire.encode_manifest(IMAGES))
        wrong[10] ^= 1
        wrong[-4:] = zlib.crc32(wrong[:-4]).to_bytes(4, 'little')
        expected[2] = (bytes(wrong), expected[2][1])
        expected[6] = (wire.encode_verify_query(GENERATION), verified(0))
        expected[7] = (wire.encode_boot_request(GENERATION), b'')
        expected.pop()
        port = ScriptPort(expected)
        result = Transfer(port).load(IMAGES, probe='wrong_digest')
        self.assertFalse(port.script)
        self.assertEqual((result['expected_rejection'], result['commit_transmitted'],
                          result['diagnostic_readback_bytes']), (True, False, 0))
        self.assertFalse(port.drained)
        self.assertGreaterEqual(port.now - port.boot_request_at, 0.5)

    def test_wrong_digest_probe_fails_closed_when_observation_budget_is_short(self):
        expected = script([ack(0), ack(1), ack(2)])
        wrong = bytearray(wire.encode_manifest(IMAGES))
        wrong[10] ^= 1
        wrong[-4:] = zlib.crc32(wrong[:-4]).to_bytes(4, 'little')
        expected[2] = (bytes(wrong), expected[2][1])
        expected[6] = (wire.encode_verify_query(GENERATION), verified(0))
        expected.pop()

        class NearDeadlinePort(ScriptPort):
            def write(self, data, *, deadline):
                count = super().write(data, deadline=deadline)
                if data == wire.encode_verify_query(GENERATION):
                    self.now = self.transfer.deadline - 0.1
                return count

        port = NearDeadlinePort(expected)
        port.transfer = Transfer(port)
        with self.assertRaisesRegex(TransferError, 'insufficient deadline'):
            port.transfer.load(IMAGES, probe='wrong_digest')
        self.assertEqual(port.script[0][0], wire.encode_boot_request(GENERATION))
        self.assertFalse(port.drained)

    def test_two_credits_verify_then_one_shot_commit(self):
        port = ScriptPort(script([ack(0), ack(1), ack(2)]))
        result = Transfer(port).load(IMAGES)
        self.assertFalse(port.script)
        self.assertTrue(port.drained)
        self.assertEqual(port.bauds, [2_000_000])
        self.assertEqual(result['chunks'], 3)
        self.assertEqual(result['status_queries'], 0)
        self.assertGreater(result['payload_bytes_per_second'], 0)
        self.assertGreater(result['verification_seconds'], 0)
        self.assertEqual((result['write_controller_wait_cycles'],
                          result['scan_controller_wait_cycles'],
                          result['hardware_scan_seconds']),
                         (17, 23, 1250 / 12_500_000))
        self.assertTrue(result['commit_transmitted'])
        self.assertFalse(result['linux_boot_proven'])

    def assert_handoff_guarded(self, port):
        gaps = handoff_gaps(port.timeline)
        self.assertEqual(set(gaps), {'B', 'M'})
        for before, gap in gaps.items():
            self.assertGreaterEqual(gap, HOST_HANDOFF_MIN_SECONDS, f'before {before}')
            # Bounded: one final 1 ms poll step at most past the guard.
            self.assertLess(gap, HOST_HANDOFF_MIN_SECONDS + 0.002, f'before {before}')

    def test_handoff_guard_follows_hello_and_ack_receipt(self):
        port = ScriptPort(script([ack(0), ack(1), ack(2)]))
        result = Transfer(port).load(IMAGES)
        self.assertFalse(port.script)
        self.assert_handoff_guarded(port)
        # The guard adds no control byte: one I, one B, one M, in that order.
        writes = [data[:1] for kind, data, _ in port.timeline if kind == 'write']
        self.assertEqual(writes[:3], [b'I', b'B', b'M'])
        self.assertEqual((writes.count(b'I'), writes.count(b'B'), writes.count(b'M')),
                         (1, 1, 1))
        self.assertEqual((result['retries'], result['status_queries']), (0, 0))
        # Both guards together stay far inside every transaction budget.
        self.assertLess(result['elapsed_seconds'], 2 * HOST_HANDOFF_MIN_SECONDS + 0.01)

    def test_handoff_timing_oracle_rejects_missing_or_1ms_guard(self):
        mutants = {
            'no guard': patch.object(Transfer, '_handoff_guard',
                                     lambda self, before: None),
            'previous 1 ms rule': patch(
                'src.nand2linux.tools.n2l_dma_transfer.HANDOFF_GUARD_SECONDS', 0.001),
        }
        for name, mutant in mutants.items():
            with self.subTest(mutant=name), mutant:
                port = ScriptPort(script([ack(0), ack(1), ack(2)]))
                Transfer(port).load(IMAGES)
                self.assertFalse(port.script)
                with self.assertRaises(AssertionError):
                    self.assert_handoff_guarded(port)

    def test_stray_byte_in_either_guard_stops_before_next_control_write(self):
        for before, index in (('B', 0), ('M', 1)):
            with self.subTest(before=before):
                expected = script([ack(0), ack(1), ack(2)])
                request, response = expected[index]
                expected[index] = (request, response + b'\x00')
                port = ScriptPort(expected)
                transfer = Transfer(port)
                with self.assertRaisesRegex(
                        TransferError, f'1 unexpected loader byte\\(s\\) before {before}'):
                    transfer.load(IMAGES)
                # Drained, counted and fatal: nothing after it is written and
                # nothing is replayed.
                self.assertEqual(port.script[0][0][:1], before.encode())
                self.assertEqual(port.received, bytearray())
                self.assertEqual(transfer.rx_bytes, len(response) + 1 + (8 if index else 0))
                self.assertEqual([data for kind, data, _ in port.timeline if kind == 'write'],
                                 [b'I', b'B'][:index + 1])
                self.assertFalse(port.drained)

    def test_handoff_guard_fails_before_b_when_deadline_cannot_hold_it(self):
        port = ScriptPort(script([ack(0), ack(1), ack(2)]))
        with self.assertRaisesRegex(TransferError, 'insufficient deadline for handoff guard before B'):
            Transfer(port, whole_seconds=0.05).load(IMAGES)
        self.assertEqual(port.script[0][0], b'B')
        self.assertEqual([data for kind, data, _ in port.timeline if kind == 'write'], [b'I'])

    def test_credit_waits_count_only_zero_credit_intervals_with_a_frame_ready(self):
        # Each ACK arrives after a distinct host-visible delay; a 13-byte
        # reply read costs 13 characters at 2 Mbaud on the fake clock.
        read_cost = 13 * 10 / 2_000_000
        delays = [0.25, 0.5, 1.0]

        class DelayedAckPort(ScriptPort):
            def read(self, count, *, deadline):
                if self.received[:1] == b'a' and count == 1:
                    self.now += delays.pop(0)
                return super().read(count, deadline=deadline)

        port = DelayedAckPort(script([ack(0), ack(1), ack(2)]))
        result = Transfer(port).load(IMAGES)
        # Two credits: W0 W1 exhaust them with W2 ready, so only the ACK0 wait
        # blocks a frame. ACK1 is zero-credit time with nothing left to send;
        # ACK2 is awaited with one credit free.
        self.assertEqual(result['credit_wait_count'], 1)
        self.assertAlmostEqual(result['credit_wait_seconds'], 0.25 + read_cost, places=12)
        self.assertAlmostEqual(result['credit_wait_max_seconds'], 0.25 + read_cost, places=12)
        self.assertAlmostEqual(result['zero_credit_seconds'], 0.75 + 2 * read_cost, places=12)
        self.assertEqual(result['credit_wait_fraction'],
                         result['credit_wait_seconds'] / result['payload_write_seconds'])
        self.assertLess(result['zero_credit_seconds'], result['payload_write_seconds'])

        delays[:] = [0.25, 0.5, 1.0]
        port = DelayedAckPort(script([ack(0), ack(1), ack(2)]))
        result = Transfer(port, max_inflight=1).load(IMAGES)
        # One credit: every ACK is zero-credit time; the last blocks no frame.
        self.assertEqual(result['credit_wait_count'], 2)
        self.assertAlmostEqual(result['credit_wait_seconds'], 0.75 + 2 * read_cost, places=12)
        self.assertAlmostEqual(result['credit_wait_max_seconds'], 0.5 + read_cost, places=12)
        self.assertAlmostEqual(result['zero_credit_seconds'], 1.75 + 3 * read_cost, places=12)
        self.assertLessEqual(result['credit_wait_fraction'], 1.0)

    def test_credit_waits_are_zero_when_credits_never_run_out(self):
        port = ScriptPort(script([ack(0), ack(1), ack(2)]))
        transfer = Transfer(port)
        # Hardware grants two credits; a pool larger than the three-chunk
        # image isolates the never-exhausted case.
        transfer.max_inflight = 4
        result = transfer.load(IMAGES)
        self.assertFalse(port.script)
        self.assertEqual((result['credit_wait_count'], result['credit_wait_seconds'],
                          result['credit_wait_max_seconds'], result['credit_wait_fraction'],
                          result['zero_credit_seconds']), (0, 0.0, 0.0, 0.0, 0.0))

    def test_lost_first_ack_uses_committed_cursor_without_replay(self):
        expected = script([b'', ack(1), ack(2)])
        expected.insert(5, (wire.encode_status_query(GENERATION), status(2)))
        port = ScriptPort(expected)
        result = Transfer(port).load(IMAGES)
        self.assertFalse(port.script)
        self.assertEqual(result['status_queries'], 1)
        self.assertEqual(result['retries'], 0)
        # The blocked wait spans the out-of-order a1 plus the Q/q recovery
        # exchange, until W2 may be sent.
        recovery_chars = 13 + len(wire.encode_status_query(GENERATION)) + 19
        self.assertEqual(result['credit_wait_count'], 1)
        self.assertAlmostEqual(result['credit_wait_seconds'],
                               recovery_chars * 10 / 2_000_000, places=12)
        self.assertEqual(result['credit_wait_seconds'], result['zero_credit_seconds'])

    def test_impossible_cursor_fails_before_later_write(self):
        expected = script([b'', ack(1), ack(2)])
        expected.insert(5, (wire.encode_status_query(GENERATION), status(3)))
        port = ScriptPort(expected)
        with self.assertRaisesRegex(TransferError, 'status cursor outside sent range'):
            Transfer(port).load(IMAGES)
        self.assertFalse(port.drained)

    def test_optional_readback_checks_exact_stored_bytes_before_commit(self):
        expected = script([ack(0), ack(1), ack(2)])
        diagnostics = []
        for role, data in IMAGES.items():
            body = struct.pack('<BIBIH', ord('r'), GENERATION,
                               wire.ROLE_IDS[role], 0, len(data)) + data
            diagnostics.append((wire.encode_readback_query(
                GENERATION, role, 0, len(data), len(data)), reply(body)))
        expected[7:7] = diagnostics
        port = ScriptPort(expected)
        result = Transfer(port).load(IMAGES, diagnostic_readback=True)
        self.assertFalse(port.script)
        self.assertEqual(result['diagnostic_readback_bytes'],
                         sum(map(len, IMAGES.values())))

        bad = script([ack(0), ack(1), ack(2)])
        bad[7:7] = diagnostics
        query, response = bad[8]
        corrupt = bytearray(response)
        corrupt[12] ^= 1
        bad[8] = (query, reply(bytes(corrupt[:-4])))
        port = ScriptPort(bad)
        with self.assertRaisesRegex(TransferError, 'diagnostic bytes differ'):
            Transfer(port).load(IMAGES, diagnostic_readback=True)
        self.assertFalse(port.drained)


if __name__ == '__main__':
    unittest.main()
