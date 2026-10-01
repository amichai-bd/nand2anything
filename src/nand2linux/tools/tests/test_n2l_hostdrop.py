"""Host-side file drop through the bridge (#162) against a Python model of the window, the mailbox and
the Linux daemon: chunking, descriptor, commit, ACK wait, name rules, refused writes — offline."""
import hashlib
import unittest
from types import SimpleNamespace

from src.nand2linux.tools import n2l_hostdrop as drop
from src.nand2linux.tools import n2l_hostbridge_client as hb


class FakeExchange:
    """Executes bridge WRITE/READ packets against a window + mailbox model; a fake Linux acks a commit
    after `ack_after_polls` STATUS reads and records what it would assemble."""

    def __init__(self, *, ack_after_polls=1, refuse_writes_at=None):
        self.window = bytearray(drop.WINDOW_BYTES)
        self.mbx = {drop.SEQ: 0, drop.SIZE: 0, drop.OFFSET: 0}
        self.name = bytearray(32)
        self.sha = bytearray(32)
        self.pending = False
        self.polls = 0
        self.ack_after_polls = ack_after_polls
        self.refuse_writes_at = refuse_writes_at
        self.seq = 0
        self.packets = 0
        self.linux_files = {}          # what the daemon assembled: name -> bytes (complete) / .part
        self.part = (None, bytearray())
        self.commits = []

    def next_seq(self):
        self.seq = (self.seq + 1) & 0xFF
        return self.seq

    def _lanes(self, old, data, byte_en):
        out = bytearray(old.to_bytes(4, 'little'))
        for lane in range(4):
            if byte_en >> lane & 1:
                out[lane] = (data >> (8 * lane)) & 0xFF
        return int.from_bytes(out, 'little')

    def transact(self, packet, *, retries=1):
        self.packets += 1
        opcode, seq = packet[2], packet[3]
        address = int.from_bytes(packet[4:8], 'little'); data = int.from_bytes(packet[8:12], 'little'); byte_en = packet[12]
        ok = lambda value=0: SimpleNamespace(ok=True, status_name='OK', seq=seq, address=address, data=value)
        if opcode == hb.CMD['WRITE']:
            assert retries == 0, 'a WRITE must never be replayed'
            if self.refuse_writes_at == address:
                return SimpleNamespace(ok=False, status_name='READ_ONLY_WRITE', seq=seq, address=address, data=0)
            if drop.WINDOW_BASE <= address < drop.WINDOW_BASE + drop.WINDOW_BYTES:
                off = address - drop.WINDOW_BASE
                old = int.from_bytes(self.window[off:off + 4], 'little')
                self.window[off:off + 4] = self._lanes(old, data, byte_en).to_bytes(4, 'little')
                return ok(data)
            off = address - drop.MAILBOX
            if drop.NAME <= off < drop.NAME + 32:
                self.name[off - drop.NAME:off - drop.NAME + 4] = data.to_bytes(4, 'little')
            elif drop.SHA256 <= off < drop.SHA256 + 32:
                self.sha[off - drop.SHA256:off - drop.SHA256 + 4] = data.to_bytes(4, 'little')
            elif off in self.mbx:
                self.mbx[off] = data
                if off == drop.SEQ:
                    self.pending = True; self.polls = 0
                    self.commits.append(dict(seq=data, size=self.mbx[drop.SIZE], offset=self.mbx[drop.OFFSET],
                                             name=bytes(self.name).rstrip(b'\0').decode(), sha=bytes(self.sha).hex()))
            return ok(data)
        if opcode == hb.CMD['READ'] and address == drop.MAILBOX + drop.STATUS:
            if self.pending:
                self.polls += 1
                if self.polls >= self.ack_after_polls:
                    self._linux_consume()
            return ok(1 if self.pending else 0)
        raise AssertionError(f'unexpected packet {packet.hex()}')

    def _linux_consume(self):
        c = self.commits[-1]
        chunk = bytes(self.window[c['offset']:c['offset'] + c['size']])
        name, part = self.part
        if name != c['name']:
            part = bytearray(); name = c['name']
        part += chunk
        if hashlib.sha256(part).hexdigest() == c['sha']:
            self.linux_files[name] = bytes(part); part = bytearray()
        self.part = (name, part)
        self.pending = False


class HostDropTests(unittest.TestCase):
    def test_small_file_is_one_chunk_with_lane_masked_tail(self):
        x = FakeExchange()
        data = b'hello, window!\n'                         # 15 bytes: three full words and a 3-lane tail
        result = drop.drop(x, data, 'hello.txt', seq=0, sleep=lambda s: None)
        self.assertEqual((result['chunks'], result['words'], result['seq']), (1, 4, 1))
        self.assertEqual(x.linux_files, {'hello.txt': data})
        self.assertEqual(x.commits[0]['size'], 15)
        self.assertEqual(x.commits[0]['sha'], hashlib.sha256(data).hexdigest())
        self.assertEqual(x.window[15], 0, 'lane-masked tail did not touch the next byte')

    def test_large_file_is_chunked_and_each_chunk_waits_for_the_ack(self):
        x = FakeExchange(ack_after_polls=3)
        data = bytes(i & 0xFF for i in range(drop.WINDOW_BYTES * 2 + 100))
        published = []
        result = drop.drop(x, data, 'big.bin', seq=7, sleep=lambda s: None, publish=lambda k, v: published.append(v))
        self.assertEqual(result['chunks'], 3)
        self.assertEqual([c['seq'] for c in x.commits], [8, 9, 10])
        self.assertEqual([c['size'] for c in x.commits], [65536, 65536, 100])
        self.assertEqual(x.linux_files, {'big.bin': data})
        self.assertEqual([p['bytes'] for p in published], [65536, 131072, 131172])

    def test_name_rules_and_refused_write_fault(self):
        for bad in ('', '.', '..', 'a/b', 'x' * 32):
            with self.assertRaises(drop.DropError):
                drop.valid_name(bad)
        self.assertEqual(drop.valid_name('ok'), b'ok' + b'\0' * 30)
        x = FakeExchange(refuse_writes_at=drop.MAILBOX + drop.SIZE)
        with self.assertRaisesRegex(drop.DropError, 'refused: READ_ONLY_WRITE'):
            drop.drop(x, b'abc', 'f', seq=0, sleep=lambda s: None)

    def test_missing_ack_faults_after_the_deadline(self):
        x = FakeExchange(ack_after_polls=10**9)
        clock = [0.0]
        def monotonic(): return clock[0]
        def sleep(s): clock[0] += s
        with self.assertRaisesRegex(drop.DropError, 'not acknowledged'):
            drop.drop(x, b'abc', 'f', seq=0, sleep=sleep, monotonic=monotonic)

    def test_empty_file_is_one_empty_chunk(self):
        x = FakeExchange()
        result = drop.drop(x, b'', 'empty', seq=0, sleep=lambda s: None)
        self.assertEqual((result['chunks'], result['words']), (1, 0))
        self.assertEqual(x.linux_files, {'empty': b''})


if __name__ == '__main__':
    unittest.main()
