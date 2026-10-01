"""Mailbox Files v4 against the real guest C service, driven by the record-level
oracle of the v3 tests: xxHash32 record, descriptor and file digests, the
per-session digest choice, corruption detection, and the version fallback from
real v3-only and v2-only daemons built from legacy integration history."""
import errno
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_digest as digests
from src.nand2linux.tools import n2l_mailbox_transport as transport
from src.nand2linux.tools import n2l_workbench_wire as wire
from src.nand2linux.tools.tests.test_n2l_mailbox_v3 import (
    HEADER, OP, HELLO, OPEN, EXCHANGE, OK, MALFORMED, V2, V3, BLOCK, LIMIT,
    pattern, batch, compile_guest, historical, Guest, Files)
from src.nand2linux.tools.tests.test_n2l_mailbox_host import Memory

ROOT = Path(__file__).resolve().parents[4]
V4 = (b'n2l-mailbox-files-v4;block=65400;credit=2;frames=4;chain=3;limit=1048576;hold=1000ms;'
      b'receipt=600s;digest=xxh32')
V3_SOURCE = 'd34af5d1'  # legacy integration history before v4: the shipped v3 daemon (image v3-008)
V2_SOURCE = 'fcc0fe44'  # legacy integration history before v3: the v2-only daemon


REFERENCE = digests.xxh32  # bound once: host mutants below never reach the oracle


def xxh(data):
    """xxHash32 field; test_n2l_digest anchors n2l_digest.xxh32 to published answers."""
    return REFERENCE(data).to_bytes(4, 'little') + bytes(28)


def record_digest(version, op, data):
    return xxh(data) if version == 4 and op != HELLO else hashlib.sha256(data).digest()


def record(op, tx, epoch, nonce, body=b'', version=4, digest=None):
    head = HEADER.pack(b'N2MQ', version, op, tx, len(body), epoch, nonce)
    return head + (record_digest(version, op, head+body) if digest is None else digest) + body


class Guest4(Guest):
    """v3 oracle endpoint with v4 digests; ``descriptor`` sends a descriptor digest."""
    def __init__(self, executable, epoch=4321, nonce=77, *, descriptor=False):
        env = dict(os.environ, N2L_MAILBOX_TEST_DESCRIPTOR='1') if descriptor else None
        self.proc = subprocess.Popen([str(executable), str(epoch)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, start_new_session=True, env=env)
        self.epoch, self.nonce, self.tx, self.req, self.job, self.records = epoch, nonce, 0, 0, 0, 0
        self.version, self.more, self.descriptor = 4, 0, descriptor

    def raw(self, request, descriptor=None):
        if self.descriptor:
            version, op = struct.unpack_from('<HH', request, 4)
            descriptor = record_digest(version, op, request) if descriptor is None else descriptor
        self.proc.stdin.write(struct.pack('<I', len(request)) + (descriptor or b'') + request)
        self.proc.stdin.flush()
        size, = struct.unpack('<I', self.read(4))
        response = self.read(size)
        self.records += 1
        magic, version, op, tx, length, epoch, nonce = HEADER.unpack(response[:32])
        assert (magic, op, tx, length, nonce) == (b'N2MS', int.from_bytes(request[6:8], 'little'),
            int.from_bytes(request[8:12], 'little'), size-64, int.from_bytes(request[24:32], 'little'))
        assert record_digest(version, op, response[:32]+response[64:]) == response[32:64], (version, op)
        assert epoch == self.epoch
        self.response_version = version
        return response

    def call(self, op, body=b'', *, status=OK, version=None, nonce=None, epoch=None, digest=None):
        self.tx += 1
        version = self.version if version is None else version
        self.last = record(op, self.tx, (0 if op == HELLO else self.epoch) if epoch is None else epoch,
                           self.nonce if nonce is None else nonce, body, version, digest)
        response = self.last_response = self.raw(self.last)
        actual, = struct.unpack('<I', response[64:68])
        assert actual == status, (actual, status)
        return response[68:]

    def open(self, version=4):
        self.version = version
        assert self.call(HELLO) == {4: V4, 3: V3, 2: V2}[version]
        assert self.response_version == version
        self.call(OPEN)


class Files4(Files):
    """The v3 oracle client with the session's file digest."""
    def upload(self, path, data, mode=0o600, digest=None):
        g = self.g
        events = self.setup(path, 1, len(data), xxh(data) if digest is None else digest)
        assert [e.outcome for e in events] == [1, 1, 1] and events[-1].state == 2, events
        chunks = [g.request(OP.CHUNK, data[at:at+BLOCK], i, at) for i, at in enumerate(range(0, len(data), BLOCK))]
        for event in self.stream(chunks):
            assert (event.operation, event.outcome) == (OP.CHUNK, 1), event
        return self.step([g.request(OP.SEAL), g.request(OP.MODE, wire.encode_mode(mode)), g.request(OP.PUBLISH)])

    def download(self, path, length):
        g = self.g
        events = self.setup(path, 2, length)
        assert [e.outcome for e in events] == [1, 1, 1], events
        count = -(-length // BLOCK)
        events = self.stream([g.request(OP.NEXT, sequence=i, offset=min(i*BLOCK, length)) for i in range(count+1)])
        data = b''.join(e.data for e in events[:-1])
        assert events[-1].state == 7 and events[-1].data == xxh(data), events[-1]
        self.step([g.request(OP.CLOSE)])
        return data

    def corrupt(self, path, declared, digest, chunks):
        """Upload `chunks` (offset, bytes) under BEGIN(length=declared, digest); the publish chain's events."""
        g = self.g
        self.setup(path, 1, declared, digest)
        chunks = [(at, piece) for at, piece in chunks if piece]
        self.stream([g.request(OP.CHUNK, piece, i, at) for i, (at, piece) in enumerate(chunks)])
        events = self.step([g.request(OP.SEAL), g.request(OP.MODE, wire.encode_mode(0o600)), g.request(OP.PUBLISH)])
        self.step([g.request(OP.CANCEL)])
        return events


class MailboxV4Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (ROOT/'workdir').mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(prefix='mailbox-v4-', dir=ROOT/'workdir')
        cls.path = Path(cls.temp.name)
        cls.executable = compile_guest(ROOT, cls.path, cls.path/'mailbox-v4')

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.g = Guest4(self.executable)
        self.dir = tempfile.TemporaryDirectory(dir=self.path)
        self.root = Path(self.dir.name)
        self.files = Files4(self.g)

    def tearDown(self):
        self.g.close(); self.dir.cleanup()

    def temporaries(self):
        return sorted(self.root.glob('.n2l-*.tmp'))

    def test_negotiation_hello_digest_and_versions(self):
        g = self.g
        self.assertEqual(g.call(HELLO), V4); self.assertEqual(g.response_version, 4)
        self.assertEqual(g.call(HELLO, version=3), V3); self.assertEqual(g.response_version, 3)
        self.assertEqual(g.call(HELLO, version=2), V2); self.assertEqual(g.response_version, 2)
        g.call(HELLO, version=5, status=MALFORMED); self.assertEqual(g.response_version, 2)
        # HELLO stays SHA-256 in v4 so older daemons refuse it read-only; xxHash32 there is malformed.
        g.tx += 1
        head = HEADER.pack(b'N2MQ', 4, HELLO, g.tx, 0, 0, g.nonce)
        response = g.raw(head + xxh(head))
        self.assertEqual((response[64:68], g.response_version), (MALFORMED.to_bytes(4, 'little'), 4))
        g.open()
        self.assertEqual(g.call(EXCHANGE, batch([], 0))[:2], b'\0\0')

    def test_wrong_record_digests_are_malformed_without_effect(self):
        g, f = self.g, self.files
        g.open()
        path = os.fsencode(self.root/'digest')+b'\0'; g.job = 1
        body = batch([g.request(OP.BEGIN, wire.BEGIN.pack(1, len(path), 4, 0, 0, xxh(b'data'))),
                      g.request(OP.PATH, path), g.request(OP.COMMIT)], 2)
        flipped = bytearray(body); flipped[40] ^= 4
        # Each digest covers the header of the transaction g.call sends next, so
        # only the named corruption differs; the empty control proves that.
        for name in ('sha256', 'value bit', 'tail byte', 'body bit', 'control'):
            with self.subTest(corruption=name):
                sent = batch([], 0) if name == 'control' else body
                head = HEADER.pack(b'N2MQ', 4, EXCHANGE, g.tx+1, len(sent), g.epoch, g.nonce)
                good = xxh(head+sent)
                digest = {'sha256': hashlib.sha256(head+sent).digest(), 'value bit': bytes([good[0] ^ 1]) + good[1:],
                          'tail byte': good[:4] + b'\1' + bytes(27)}.get(name, good)
                g.call(EXCHANGE, bytes(flipped) if name == 'body bit' else sent, digest=digest,
                       status=OK if name == 'control' else MALFORMED)
                self.assertEqual(g.response_version, 4)
                self.assertEqual(self.temporaries(), [])
        g.req -= 3
        events = f.setup(self.root/'digest', 1, 4, xxh(b'data'))
        self.assertEqual([e.outcome for e in events], [1, 1, 1])
        self.assertEqual(len(self.temporaries()), 1)

    def test_round_trips_carry_xxh32_file_digests(self):
        g, f = self.g, self.files
        g.open()
        for size in (0, 1, BLOCK, BLOCK+1, LIMIT):
            data = pattern(size, size % 7)
            target = self.root/f'v4-{size}'
            events = f.upload(target, data)
            self.assertEqual(events[-1].state, 7, events)
            self.assertEqual(target.read_bytes(), data)
            if size:
                self.assertEqual(f.download(target, size), data)
        self.assertEqual(self.temporaries(), [])
        f.finish()

    def test_corrupted_uploads_never_publish(self):
        g, f = self.g, self.files
        g.open()
        data = pattern(3*BLOCK+11, 5)
        blocks = [(at, data[at:at+BLOCK]) for at in range(0, len(data), BLOCK)]
        flipped = bytearray(data); flipped[BLOCK+17] ^= 0x10
        zeroed = data[:BLOCK] + bytes(BLOCK) + data[2*BLOCK:]
        cases = {
            'bit flip': (len(data), xxh(data), [(at, bytes(flipped[at:at+BLOCK])) for at, _ in blocks]),
            'truncation': (len(data)-11, xxh(data), [(at, data[at:min(at+BLOCK, len(data)-11)]) for at, _ in blocks]),
            'reordered chunks': (len(data), xxh(data), [(0, blocks[1][1]), (BLOCK, blocks[0][1])] + blocks[2:]),
            'zeroed block': (len(data), xxh(data), [(at, zeroed[at:at+BLOCK]) for at, _ in blocks]),
        }
        for name, (declared, digest, chunks) in cases.items():
            with self.subTest(corruption=name):
                target = self.root/name.replace(' ', '-')
                events = f.corrupt(target, declared, digest, chunks)
                self.assertEqual([(e.outcome, e.error) for e in events],
                                 [(2, errno.EBADMSG), (2, errno.EINVAL), (2, errno.EINVAL)])
                self.assertFalse(target.exists())
        self.assertEqual(self.temporaries(), [])
        f.finish()

    def test_begin_digest_tail_must_be_zero(self):
        g = self.g
        g.open()
        raw = os.fsencode(self.root/'tail')+b'\0'; g.job = 1
        field = xxh(b'x')[:31] + b'\1'
        g.exchange([g.request(OP.BEGIN, wire.BEGIN.pack(1, len(raw), 1, 0, 0, field)),
                    g.request(OP.PATH, raw), g.request(OP.COMMIT)], 2, status=MALFORMED)
        self.assertEqual(sorted(self.root.iterdir()), [])

    def test_a_v3_session_on_the_v4_daemon_keeps_sha256(self):
        g, f = self.g, self.files
        g.open(version=3)
        data = pattern(BLOCK+3, 1)
        self.assertEqual(f.upload(self.root/'v3-sha', data, digest=hashlib.sha256(data).digest())[-1].state, 7)
        self.assertEqual(Files.download(f, self.root/'v3-sha', len(data)), data)
        events = f.corrupt(self.root/'v3-xxh', len(data), xxh(data), [(0, data[:BLOCK]), (BLOCK, data[BLOCK:])])
        self.assertEqual(events[0].error, errno.EBADMSG)
        self.assertFalse((self.root/'v3-xxh').exists())
        # SEAL compares all 32 SHA-256 bytes: a digest right in bytes 0..3 only is refused.
        true = hashlib.sha256(data).digest()
        events = f.corrupt(self.root/'v3-tail', len(data), true[:4] + bytes(b ^ 0xff for b in true[4:]),
                           [(0, data[:BLOCK]), (BLOCK, data[BLOCK:])])
        self.assertEqual([(e.outcome, e.error) for e in events], [(2, errno.EBADMSG), (2, errno.EINVAL), (2, errno.EINVAL)])
        self.assertFalse((self.root/'v3-tail').exists())
        f.finish()

    def test_descriptor_digest_follows_the_record_version(self):
        self.g.close()
        g = self.g = Guest4(self.executable, descriptor=True)
        g.open()   # SHA-256 HELLO descriptor, then xxHash32 for OPEN
        g.call(EXCHANGE, batch([], 0))
        g.tx += 1
        request = record(EXCHANGE, g.tx, g.epoch, g.nonce, batch([], 0))
        g.proc.stdin.write(struct.pack('<I', len(request)) + hashlib.sha256(request).digest() + request)
        g.proc.stdin.flush()
        # The daemon leaves a record with a mismatched descriptor unanswered and stops.
        self.assertEqual(g.proc.wait(timeout=8), 9)
        self.assertEqual(g.proc.stdout.read(), b'')
        g.proc.stdin.close(); g.proc.stdout.close(); g.proc.stderr.close()
        self.g = Guest4(self.executable)

    def test_host_mutant_digest_is_refused_by_the_guest(self):
        memory, responses = Memory(), []
        memory.reply = lambda request: responses.append(self.g.raw(request)) or responses[-1]
        mailbox = transport.Mailbox(memory, Guard(), nonce=self.g.nonce, offer_v3=True, offer_v4=True)
        with patch.object(digests, 'xxh32', lambda data: REFERENCE(data) ^ 1):
            with self.assertRaises(transport.ProtocolError):
                mailbox.open()
        # HELLO (SHA-256) succeeded; the guest refused the mutant OPEN digest as MALFORMED.
        self.assertEqual([r[64:68] for r in responses], [OK.to_bytes(4, 'little'), MALFORMED.to_bytes(4, 'little')])
        self.assertTrue(mailbox.failed)


class Guard:
    def update(self, **_):
        pass


class OlderDaemonFallbackTests(unittest.TestCase):
    """The production host client against daemons built from legacy integration history."""
    @classmethod
    def setUpClass(cls):
        (ROOT/'workdir').mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(prefix='mailbox-older-', dir=ROOT/'workdir')
        cls.path = Path(cls.temp.name)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_v3_daemon_refuses_v4_hello_then_serves_v3(self):
        executable = historical(V3_SOURCE, self.path, 'mailbox-v3-only')
        guest = Guest4(executable, epoch=99)
        try:
            guest.tx += 1
            response = guest.raw(record(HELLO, guest.tx, 0, guest.nonce, version=4))
            self.assertEqual((guest.response_version, response[64:68], len(response)),
                             (2, MALFORMED.to_bytes(4, 'little'), 68))
            guest.open(version=3)
            data = pattern(BLOCK+9, 2)
            self.assertEqual(Files(guest).upload(Path(self.temp.name)/'after-v4', data)[-1].state, 7)
        finally:
            guest.close()
        for revision, name, version, capability in ((V3_SOURCE, 'mailbox-v3-only', 3, V3),
                                                    (V2_SOURCE, 'mailbox-v2-only', 2, V2)):
            with self.subTest(daemon=name):
                g = Guest4(historical(revision, self.path, name), epoch=99)
                self.addCleanup(g.close)
                memory = Memory()
                versions = []
                def reply(request, g=g):
                    versions.append(struct.unpack_from('<H', request, 4)[0])
                    return g.raw(request)
                memory.reply = reply
                mailbox = transport.Mailbox(memory, Guard(), nonce=g.nonce, offer_v3=True, offer_v4=True)
                mailbox.open()
                self.assertEqual((mailbox.version, mailbox.capability), (version, capability))
                # One HELLO per offered version down to the daemon's, then OPEN; no other record.
                self.assertEqual(versions, [4, 3, 3] if version == 3 else [4, 3, 2, 2])
                mailbox.close()


if __name__ == '__main__':
    unittest.main()
