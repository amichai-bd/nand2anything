"""Mailbox Files v3 against the real guest C service: an independent Python wire
oracle (not the production host client) drives negotiation, pipelined credit,
chains, holds, refusals and byte-exact round trips. The v2-only daemon from
legacy integration history proves the version fallback signal."""
import errno
import hashlib
import os
from pathlib import Path
import select
import signal
import struct
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_hostd_build as build
from src.nand2linux.tools import n2l_live as live
from src.nand2linux.tools import n2l_workbench_wire as wire
from src.nand2linux.tools import n2l_workbench_child_wire as child
from src.nand2linux.tools.tests.test_n2l_mailbox import Endpoint

ROOT = Path(__file__).resolve().parents[4]
HEADER = struct.Struct('<4sHHIIQQ')
RAW = struct.Struct('>2sBBQIIHH')
OP = wire.Operation
HELLO, OPEN, EXCHANGE, CLOSE = range(1, 5)
OK, MALFORMED, UNSUPPORTED, STALE_EPOCH, BUSY, NO_SESSION, PROTOCOL, UNCERTAIN = range(8)
V2 = b'n2l-mailbox-files-v2;block=65400;credit=1;receipt=600s'
V3 = b'n2l-mailbox-files-v3;block=65400;credit=2;frames=4;chain=3;limit=1048576;hold=1000ms;receipt=600s'
BLOCK, CREDIT, LIMIT = 65400, 2, 1 << 20
V2_SOURCE = 'fcc0fe44'  # legacy integration history before v3: the v2-only daemon


def pattern(size, seed=0):
    return bytes((i*131+seed) % 251 for i in range(size))


def record(op, tx, epoch, nonce, body=b'', version=3):
    head = HEADER.pack(b'N2MQ', version, op, tx, len(body), epoch, nonce)
    return head + hashlib.sha256(head+body).digest() + body


def envelope(frame):
    return RAW.pack(b'NV', 2, frame.kind, frame.session, frame.seq, frame.base, 0, len(frame.data)) + frame.data


def batch(frames, wait=0):
    data = [envelope(f) for f in frames]
    return bytes([len(data), wait]) + b''.join(struct.pack('<H', len(x))+x for x in data)


def compile_guest(sources, headers, output):
    for name, text in build.generated_headers().items():
        (headers/name).write_text(text)
    argv = ['cc', '-std=c11', '-D_GNU_SOURCE', '-DN2L_MAILBOX_BLOCK', '-DN2L_WORKBENCH_HOST_TEST', '-Wall', '-Wextra',
            '-Werror', '-O2', '-I'+str(headers), '-I'+str(sources/build.INCLUDE_DIR),
            *[str(sources/p) for p in build.SOURCES if not p.endswith('/hostd.c')],
            str(sources/'src/nand2linux/sw/hostd/mailbox_native.c'), '-o', str(output)]
    result = subprocess.run(argv, capture_output=True, timeout=45)
    if result.returncode:
        raise AssertionError(result.stderr.decode())
    return output


def historical(revision, directory, name):
    """A daemon built from legacy integration history with that revision's own source list."""
    executable = directory/name
    if executable.exists():
        return executable
    source = directory/(name+'-source')
    source.mkdir()
    git = lambda *args: subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, check=True,
                                       timeout=30).stdout
    subprocess.run(['tar', '-x', '-C', str(source)], input=git('archive', revision, 'src/nand2linux/sw'),
                   check=True, timeout=30)
    module = git('show', f'{revision}:src/nand2linux/tools/n2l_hostd_build.py').decode()
    namespace = {}
    exec(module.split('\n\ndef ')[0], namespace)  # its docstring and SOURCES/HEADERS only
    with patch.object(build, 'SOURCES', namespace['SOURCES']):
        return compile_guest(source, source, executable)


class Guest:
    """Record-level endpoint; every response is checked for identity and digest."""
    def __init__(self, executable, epoch=4321, nonce=77):
        self.proc = subprocess.Popen([str(executable), str(epoch)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, start_new_session=True)
        self.epoch, self.nonce, self.tx, self.req, self.job, self.records = epoch, nonce, 0, 0, 0, 0
        self.version, self.more = 3, 0

    def read(self, size):
        data = b''
        end = time.monotonic()+8
        while len(data) < size:
            if not select.select([self.proc.stdout], [], [], max(0, end-time.monotonic()))[0]:
                raise AssertionError('native response deadline')
            part = os.read(self.proc.stdout.fileno(), size-len(data))
            if not part:
                raise AssertionError('native endpoint EOF: '+self.proc.stderr.read().decode())
            data += part
        return data

    def raw(self, request):
        self.proc.stdin.write(struct.pack('<I', len(request))+request)
        self.proc.stdin.flush()
        size, = struct.unpack('<I', self.read(4))
        assert 68 <= size <= 65536, size
        response = self.read(size)
        self.records += 1
        magic, version, op, tx, length, epoch, nonce = HEADER.unpack(response[:32])
        assert (magic, op, tx, length, nonce) == (b'N2MS', int.from_bytes(request[6:8], 'little'),
            int.from_bytes(request[8:12], 'little'), size-64, int.from_bytes(request[24:32], 'little'))
        assert hashlib.sha256(response[:32]+response[64:]).digest() == response[32:64]
        assert epoch == self.epoch
        self.response_version = version
        return response

    def call(self, op, body=b'', *, status=OK, version=None, nonce=None, epoch=None):
        self.tx += 1
        version = self.version if version is None else version
        self.last = record(op, self.tx, (0 if op == HELLO else self.epoch) if epoch is None else epoch,
                           self.nonce if nonce is None else nonce, body, version)
        response = self.last_response = self.raw(self.last)
        actual, = struct.unpack('<I', response[64:68])
        assert actual == status, (actual, status)
        return response[68:]

    def open(self, version=3):
        self.version = version
        assert self.call(HELLO) == (V3 if version == 3 else V2)
        assert self.response_version == version
        ready = live.Frame.decode(self.call(OPEN), self.nonce, version=2)
        assert ready.kind == live.READY and b'file-delete-v1' in ready.data

    def exchange(self, frames=(), wait=0, *, status=OK):
        payload = self.call(EXCHANGE, batch(frames, wait), status=status)
        if status != OK:
            # v3 refusals report the exact dispatched prefix.
            assert len(payload) == 4, payload
            self.applied, = struct.unpack('<I', payload)
            return []
        count, self.more = payload[0], payload[1]
        assert count <= 4 and self.more in (0, 1)
        at, result = 2, []
        for _ in range(count):
            size, = struct.unpack('<H', payload[at:at+2]); at += 2
            magic, version, kind, nonce, req, job, offset, length = RAW.unpack(payload[at:at+24])
            assert (magic, version, nonce, offset, length) == (b'NV', 2, self.nonce, 0, size-24)
            result.append(wire.BlockFrame(kind, nonce, seq=req, base=job, total=length,
                                          data=payload[at+24:at+size], version=2))
            at += size
        assert at == len(payload)
        return result

    def request(self, op, data=b'', sequence=0, offset=0):
        self.req += 1
        return wire.Request(op, sequence, offset, data).frame(self.nonce, self.job, self.req, block=True)

    def close(self):
        self.proc.stdin.close()
        try:
            code = self.proc.wait(timeout=8)
            assert code == 0, (code, self.proc.stderr.read())
        finally:
            if self.proc.poll() is None:
                os.killpg(self.proc.pid, signal.SIGKILL); self.proc.wait(timeout=2)
            self.proc.stdout.close(); self.proc.stderr.close()


class Files:
    """Minimal v3 file client: ACK piggyback, chains and credit-2 pipelining."""
    def __init__(self, guest):
        self.g = guest
        self.outstanding = []    # request IDs without events, oldest first
        self.newest = None       # newest unreceipted (job, request, generation)
        self.generation = 0
        self.log = []            # (request, Event)

    def receive(self, frames):
        for f in frames:
            assert f.kind == live.FILE_EVENT, f
            request = self.outstanding.pop(0)
            event = wire.Event.parse(f, self.g.nonce, self.g.job, request)
            assert event.generation == self.generation+1, (event.generation, self.generation)
            self.generation = event.generation
            self.newest = (self.g.job, request, event.generation)
            self.log.append((request, event))

    def receipts(self):
        if self.newest is None:
            return []
        frame = wire.acknowledge(self.g.nonce, *self.newest)
        self.newest = None
        return [frame]

    def send(self, requests, wait):
        frames = self.receipts() + list(requests)
        self.outstanding += [f.seq for f in requests]
        self.receive(self.g.exchange(frames, wait))

    def drain(self, seconds=20):
        end = time.monotonic()+seconds
        while self.outstanding or self.g.more:
            assert time.monotonic() < end, 'v3 events deadline'
            self.receive(self.g.exchange([], 2))

    def step(self, requests):
        """One chain in one record; wait until every request is answered."""
        start = len(self.log)
        self.send(requests, 2)
        self.drain()
        return [event for _, event in self.log[start:]]

    def setup(self, path, kind, length=0, sha256=bytes(32)):
        g = self.g; g.job += 1
        raw = os.fsencode(path)+b'\0'
        # Packed directly: the host codec still caps BEGIN length at the v2 256 KiB.
        begin = wire.BEGIN.pack(kind, len(raw), length, 0, 0, sha256)
        return self.step([g.request(OP.BEGIN, begin),
                          g.request(OP.PATH, raw), g.request(OP.COMMIT)])

    def stream(self, requests):
        """Credit-2 pipeline: wait 0 while credit remains, 1 when blocked, 2 at the end."""
        start, pending = len(self.log), list(requests)
        while pending:
            request = pending.pop(0)
            blocked = len(self.outstanding)+1 >= CREDIT
            self.send([request], 2 if not pending else 1 if blocked else 0)
        self.drain()
        return [event for _, event in self.log[start:]]

    def upload(self, path, data, mode=0o600):
        g = self.g
        events = self.setup(path, 1, len(data), hashlib.sha256(data).digest())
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
        requests = [g.request(OP.NEXT, sequence=i, offset=min(i*BLOCK, length)) for i in range(count+1)]
        events = self.stream(requests)
        data = b''.join(e.data for e in events[:-1])
        assert events[-1].state == 7 and events[-1].data == hashlib.sha256(data).digest()
        self.step([g.request(OP.CLOSE)])
        return data

    def finish(self):
        if self.newest is not None:
            self.send([], 0)


class MailboxV3Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (ROOT/'workdir').mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(prefix='mailbox-v3-', dir=ROOT/'workdir')
        cls.path = Path(cls.temp.name)
        cls.executable = compile_guest(ROOT, cls.path, cls.path/'mailbox-v3')

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.g = Guest(self.executable)
        self.dir = tempfile.TemporaryDirectory(dir=self.path)
        self.root = Path(self.dir.name)
        self.files = Files(self.g)

    def tearDown(self):
        self.g.close(); self.dir.cleanup()

    def temporaries(self):
        return sorted(self.root.glob('.n2l-*.tmp'))

    def test_negotiation_and_session_version(self):
        g = self.g
        self.assertEqual(g.call(HELLO), V3); self.assertEqual(g.response_version, 3)
        self.assertEqual(g.call(HELLO, version=2), V2); self.assertEqual(g.response_version, 2)
        g.call(HELLO, version=5, status=MALFORMED); self.assertEqual(g.response_version, 2)
        g.call(HELLO, b'x', status=MALFORMED); self.assertEqual(g.response_version, 3)
        # A v2 session keeps v2 framing and credit 1; v3 records are refused without side effects.
        g.open(version=2)
        g.call(EXCHANGE, batch([], 2), version=3, status=MALFORMED)
        path = os.fsencode(self.root/'v2')+b'\0'; g.job = 1
        two = [g.request(OP.BEGIN, wire.Begin(1, len(path)).encode()), g.request(OP.PATH, path)]
        g.call(EXCHANGE, struct.pack('<H', 2)+batch(two)[2:], status=MALFORMED)
        g.call(EXCHANGE, batch([], 0), status=OK)   # u16 count 0 in v2 framing
        self.assertEqual(g.response_version, 2)
        g.call(CLOSE, version=3, status=MALFORMED)
        for _ in range(100):
            g.tx += 1
            if not struct.unpack('<I', g.raw(record(CLOSE, g.tx, g.epoch, g.nonce, version=2))[64:68])[0]:
                break
            time.sleep(.01)
        else:
            self.fail('v2 close deadline')
        g.nonce += 1; g.req = g.job = 0; g.open(version=3)
        Files(g).upload(self.root/'after-v2', b'v3 after v2')
        self.assertEqual((self.root/'after-v2').read_bytes(), b'v3 after v2')

    def v2_only(self):
        """The shipped v2 daemon: legacy integration sources before v3 (hw02 hostd rebuilds byte-identically)."""
        return historical(V2_SOURCE, self.path, 'mailbox-v2-only')

    def test_v2_only_daemon_answers_v3_hello_without_side_effects(self):
        e = Endpoint(self.v2_only(), epoch=99)
        try:
            # The v3 HELLO: a version-2 MALFORMED with a bare status, nothing else.
            e.tx += 1
            response = e.raw(record(HELLO, e.tx, 0, e.nonce, version=3))
            self.assertEqual((struct.unpack('<I', response[64:68])[0], len(response)), (MALFORMED, 68))
            # No stuck or claimed session: the single v2 retry, OPEN and a full v2 copy succeed.
            e.open()
            data = pattern(300, 3)
            self.assertEqual(e.upload(self.root/'after-fallback', data).state, 7)
            self.assertEqual((self.root/'after-fallback').read_bytes(), data)
            for _ in range(100):
                e.tx += 1
                if not struct.unpack('<I', e.raw(record(CLOSE, e.tx, e.epoch, e.nonce, version=2))[64:68])[0]:
                    break
                time.sleep(.01)
            else:
                self.fail('v2 close deadline')
            self.assertEqual(self.temporaries(), [])
        finally:
            e.close()

    def child_begin(self, request):
        descriptor = child.Descriptor((b'/bin/true',), os.fsencode(self.root)).encode()
        return child.Request(child.Operation.BEGIN, 0, 0, struct.pack('>I', len(descriptor))).frame(self.g.nonce, 1, request)

    def test_accepted_prefix_when_a_later_frame_fails(self):
        g, f = self.g, self.files
        g.open()
        g.exchange([self.child_begin(1)], 0)  # a pending child request
        # Frame 3 (a second child request while one is pending) fails at dispatch:
        # frames 0..2 applied exactly once, nothing after them, session uncertain.
        g.job = 1
        raw = os.fsencode(self.root/'prefix')+b'\0'
        chain = [g.request(OP.BEGIN, wire.BEGIN.pack(1, len(raw), 4, 0, 0, hashlib.sha256(b'data').digest())),
                 g.request(OP.PATH, raw), g.request(OP.COMMIT)]
        g.exchange(chain+[self.child_begin(2)], 2, status=PROTOCOL)
        self.assertEqual(g.applied, 3)
        deadline = time.monotonic()+5
        while not self.temporaries() and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(len(self.temporaries()), 1)  # COMMIT ran once
        g.exchange([], 0, status=UNCERTAIN)
        self.assertEqual(g.applied, 0)
        self.assertFalse((self.root/'prefix').exists())

    def test_accepted_prefix_when_an_earlier_frame_fails(self):
        g, f = self.g, self.files
        g.open()
        f.setup(self.root/'stat-target', 4)
        g.exchange([self.child_begin(1)], 0)
        receipt = f.receipts()
        # Frame 1 fails: the receipt (frame 0) applied; the chain after it never dispatched.
        g.job += 1
        raw = os.fsencode(self.root/'never')+b'\0'
        later = [g.request(OP.BEGIN, wire.BEGIN.pack(1, len(raw), 1, 0, 0, bytes(32))), g.request(OP.PATH, raw)]
        g.exchange(receipt+[self.child_begin(2)]+later, 2, status=PROTOCOL)
        self.assertEqual(g.applied, 1)
        time.sleep(.2)
        self.assertEqual(self.temporaries(), [])
        g.exchange([], 0, status=UNCERTAIN)

    def test_publish_never_runs_without_a_matching_seal(self):
        g, f = self.g, self.files
        g.open()
        for name, chain in (('no-seal', (OP.MODE, OP.PUBLISH)), ('publish-only', (OP.PUBLISH,))):
            data = pattern(64, len(name))
            f.setup(self.root/name, 1, len(data), hashlib.sha256(data).digest())
            f.stream([g.request(OP.CHUNK, data, 0, 0)])
            requests = [g.request(op, wire.encode_mode(0o600) if op == OP.MODE else b'') for op in chain]
            events = f.step(requests)
            self.assertEqual([(e.outcome, e.error) for e in events], [(2, errno.EINVAL)]*len(chain))
            self.assertFalse((self.root/name).exists())
            self.assertEqual([e.outcome for e in f.step([g.request(OP.CANCEL)])], [1])
        self.assertEqual(self.temporaries(), [])
        f.finish()

    def test_combined_setup_and_publish_chains(self):
        g, f = self.g, self.files
        g.open()
        before = g.records
        events = f.upload(self.root/'donut', bytes(range(256))*131+b'tail')
        self.assertEqual([(e.operation, e.outcome) for e in events], [(OP.SEAL, 1), (OP.MODE, 1), (OP.PUBLISH, 1)])
        self.assertEqual(events[-1].state, 7)
        self.assertEqual(g.records-before, 3)  # setup chain, CHUNK with receipt, publish chain
        target = self.root/'donut'
        self.assertEqual((target.read_bytes(), target.stat().st_mode & 0o777), (bytes(range(256))*131+b'tail', 0o600))
        # Existing destination: the chained PUBLISH reports CONFLICT; RETARGET>PUBLISH is one more chain.
        events = f.upload(target, b'second', 0o700)
        self.assertEqual((events[-1].outcome, events[-1].state, events[-1].error), (2, 4, errno.EEXIST))
        self.assertEqual(target.read_bytes()[:4], bytes(range(4)))
        events = f.step([g.request(OP.RETARGET, b'renamed\0'), g.request(OP.PUBLISH)])
        self.assertEqual([e.outcome for e in events], [1, 1])
        self.assertEqual(((self.root/'renamed').read_bytes(), (self.root/'renamed').stat().st_mode & 0o777), (b'second', 0o700))
        # A failed SEAL fails the rest of its chain deterministically: nothing published.
        events = self.files.setup(self.root/'bad', 1, 4, hashlib.sha256(b'good').digest())
        f.stream([g.request(OP.CHUNK, b'evil', 0, 0)])
        events = f.step([g.request(OP.SEAL), g.request(OP.MODE, wire.encode_mode(0o600)), g.request(OP.PUBLISH)])
        self.assertEqual([(e.outcome, e.error) for e in events], [(2, errno.EBADMSG), (2, errno.EINVAL), (2, errno.EINVAL)])
        self.assertEqual([e.outcome for e in f.step([g.request(OP.CANCEL)])], [1])
        self.assertFalse((self.root/'bad').exists())
        self.assertEqual(self.temporaries(), [])
        f.finish()

    def test_pipelined_credit_zero_and_maximum_round_trips(self):
        g, f = self.g, self.files
        g.open()
        for size in (0, 1, BLOCK, BLOCK+1, 3*BLOCK+7, LIMIT):
            data = pattern(size, size)
            target = self.root/f'file-{size}'
            events = f.upload(target, data)
            self.assertEqual(events[-1].state, 7, events)
            self.assertEqual(target.read_bytes(), data)
            if size:
                self.assertEqual(f.download(target, size), data)
        self.assertEqual(self.temporaries(), [])
        f.finish()

    def test_limit_is_enforced_at_begin(self):
        g = self.g
        g.open()
        raw = os.fsencode(self.root/'too-large')+b'\0'; g.job = 1
        # Typed validation precedes dispatch: the whole batch is malformed, nothing starts.
        g.exchange([g.request(OP.BEGIN, wire.BEGIN.pack(1, len(raw), LIMIT+1, 0, 0, bytes(32))),
                    g.request(OP.PATH, raw), g.request(OP.COMMIT)], 2, status=MALFORMED)
        self.assertEqual(sorted(self.root.iterdir()), [])
        g.req = 0
        self.assertEqual([e.outcome for e in self.files.setup(self.root/'at-limit', 1, LIMIT)], [1, 1, 1])

    def test_pipeline_overlaps_the_worker(self):
        g, f = self.g, self.files
        g.open()
        data = pattern(4*BLOCK)
        f.setup(self.root/'overlap', 1, len(data), hashlib.sha256(data).digest())
        # Credit remains after the first CHUNK: the reply is immediate, with no event yet required.
        f.send([g.request(OP.CHUNK, data[:BLOCK], 0, 0)], 0)
        self.assertEqual(len(f.outstanding)+(f.newest is not None), 1)
        # At credit, wait 1 returns as soon as the oldest event is deliverable.
        f.send([g.request(OP.CHUNK, data[BLOCK:2*BLOCK], 1, BLOCK)], 1)
        self.assertTrue(f.newest is not None or not f.outstanding)
        for i in (2, 3):
            f.send([g.request(OP.CHUNK, data[i*BLOCK:(i+1)*BLOCK], i, i*BLOCK)], 1 if i == 2 else 2)
        f.drain()
        self.assertEqual([e.offset for _, e in f.log if e.operation == OP.CHUNK], [BLOCK, 2*BLOCK, 3*BLOCK, 4*BLOCK])
        f.step([g.request(OP.SEAL), g.request(OP.MODE, wire.encode_mode(0o600)), g.request(OP.PUBLISH)])
        self.assertEqual((self.root/'overlap').read_bytes(), data)

    def test_out_of_credit_is_refused_before_any_side_effect(self):
        g, f = self.g, self.files
        g.open()
        data = bytes(3*BLOCK)
        f.setup(self.root/'credit', 1, len(data), hashlib.sha256(data).digest())
        chunks = [g.request(OP.CHUNK, b'x'*8, i, 8*i) for i in range(3)]
        # The valid receipt frees the setup slots, then three CHUNKs exceed credit 2.
        # The whole-batch preview refuses before dispatch: not even the receipt applies.
        g.exchange(f.receipts()+chunks, 2, status=PROTOCOL)
        self.assertEqual(g.applied, 0)
        time.sleep(.2)
        self.assertEqual([p.stat().st_size for p in self.temporaries()], [0])
        g.exchange([], 0, status=UNCERTAIN)
        g.call(CLOSE, status=UNCERTAIN)
        self.assertFalse((self.root/'credit').exists())

    def test_receipt_for_an_untransmitted_event_refuses_the_whole_batch(self):
        g, f = self.g, self.files
        g.open()
        # A transmitted, unreceipted child event: its receipt is valid.
        frames, end = g.exchange([self.child_begin(1)], 0), time.monotonic()+5
        while not any(x.kind == live.CHILD_EVENT for x in frames):
            self.assertLess(time.monotonic(), end)
            frames = g.exchange([], 0)
        event = next(x for x in frames if x.kind == live.CHILD_EVENT)
        valid_child = child.acknowledge(g.nonce, 1, 1, child.Event.parse(event, g.nonce, 1, 1).generation)
        # Two NEXT events cannot share one response: the second is captured but untransmitted.
        data = pattern(BLOCK, 9)
        target = self.root/'untransmitted'
        f.upload(target, data); f.finish()
        f.setup(target, 2, BLOCK)
        f.send([g.request(OP.NEXT, sequence=0, offset=0), g.request(OP.NEXT, sequence=1, offset=BLOCK)], 2)
        self.assertTrue(g.more)
        self.assertEqual(len(f.outstanding), 1)
        guessed = wire.acknowledge(g.nonce, g.job, f.outstanding[0], f.generation+1)
        # The valid child receipt precedes it, yet nothing applies (applied 0, not 1).
        g.exchange([valid_child, guessed], 0, status=PROTOCOL)
        self.assertEqual(g.applied, 0)
        g.exchange([], 0, status=UNCERTAIN)

    def test_third_request_behind_two_unreceipted_slots_is_refused(self):
        g, f = self.g, self.files
        g.open()
        data = bytes(3*BLOCK)
        f.setup(self.root/'slots', 1, len(data), hashlib.sha256(data).digest())
        f.send([g.request(OP.CHUNK, data[:BLOCK], 0, 0)], 0)
        # Receipts withheld from here: if chunk 0's event already arrived at wait 0,
        # piggybacking its receipt would free a slot and admit the third CHUNK.
        f.newest = None
        f.send([g.request(OP.CHUNK, data[BLOCK:2*BLOCK], 1, BLOCK)], 2)
        f.drain()
        self.assertEqual(len(f.log), 5)
        # Both slots stay used, so a third CHUNK is out of credit.
        f.newest = None
        g.exchange([g.request(OP.CHUNK, data[2*BLOCK:], 2, 2*BLOCK)], 2, status=PROTOCOL)
        time.sleep(.2)
        self.assertEqual([p.stat().st_size for p in self.temporaries()], [2*BLOCK])
        g.exchange([], 0, status=UNCERTAIN)

    def test_lost_duplicate_and_reordered_identities_fail_closed(self):
        g, f = self.g, self.files
        g.open()
        data = pattern(2*BLOCK)
        f.setup(self.root/'identity', 1, len(data), hashlib.sha256(data).digest())
        first = g.request(OP.CHUNK, data[:BLOCK], 0, 0)
        f.send([first], 0)
        # Exact redelivery of the committed record: cached response, no second write.
        self.assertEqual(g.raw(g.last), g.last_response)
        f.drain()
        self.assertEqual([p.stat().st_size for p in self.temporaries()], [BLOCK])
        # Reordered IDs inside one batch are malformed before dispatch.
        a, b = g.request(OP.NEXT), g.request(OP.NEXT)
        g.exchange(f.receipts()+[b, a], 0, status=MALFORMED)
        # A guessed receipt for an event never transmitted (its response lost) is refused whole.
        g.req -= 2
        second = g.request(OP.CHUNK, data[BLOCK:], 1, BLOCK)
        guessed = wire.acknowledge(g.nonce, g.job, second.seq, f.generation+1)
        g.exchange([guessed], 0, status=PROTOCOL)
        time.sleep(.2)
        self.assertEqual([p.stat().st_size for p in self.temporaries()], [BLOCK])
        g.exchange([], 0, status=UNCERTAIN)
        self.assertFalse((self.root/'identity').exists())

    def test_replayed_request_in_a_new_transaction_fails_closed(self):
        g, f = self.g, self.files
        g.open()
        data = pattern(2*BLOCK)
        f.setup(self.root/'replay', 1, len(data), hashlib.sha256(data).digest())
        first = g.request(OP.CHUNK, data[:BLOCK], 0, 0)
        f.send([first], 2)
        # The host lost this response and "retries" the same request: a duplicate ID.
        g.exchange(f.receipts()+[first], 2, status=PROTOCOL)
        time.sleep(.2)
        self.assertEqual([p.stat().st_size for p in self.temporaries()], [BLOCK])
        g.exchange([], 0, status=UNCERTAIN)
        g.call(CLOSE, status=UNCERTAIN)

    def test_hold_is_bounded_and_idle_waits_return_at_once(self):
        g = self.g
        g.open()
        started = time.monotonic()
        self.assertEqual(g.exchange([], 2), [])
        self.assertLess(time.monotonic()-started, .5)
        g.exchange([], 3, status=MALFORMED)

    def test_record_counts_against_v2(self):
        """Native evidence for the host gain: records per donut-sized and 1 MiB copy."""
        g, f = self.g, self.files
        g.open()
        for size in (33632, LIMIT):
            data = pattern(size)
            before, started = g.records, time.monotonic()
            f.upload(self.root/f'count-{size}', data)
            f.finish()
            upload = g.records-before
            before = g.records
            self.assertEqual(f.download(self.root/f'count-{size}', size), data)
            f.finish()
            chunks = -(-size // BLOCK)
            # v2 needs a request record plus a receipt record per operation.
            self.assertLessEqual(upload, 3+chunks+1)
            self.assertLessEqual(g.records-before, 2+chunks+2+1)
            print(f'\nv3 native {size} B: upload {upload} records, download {g.records-before} records, '
                  f'{time.monotonic()-started:.3f} s', flush=True)


if __name__ == '__main__':
    unittest.main()
