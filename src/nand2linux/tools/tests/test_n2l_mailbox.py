"""Independent Python wire oracle driving the actual guest C service and workers."""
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

from src.nand2linux.tools import n2l_hostd_build as build
from src.nand2linux.tools import n2l_live as live
from src.nand2linux.tools import n2l_workbench_wire as wire
from src.nand2linux.tools import n2l_workbench_child_wire as child

ROOT = Path(__file__).resolve().parents[4]
HEADER = struct.Struct('<4sHHIIQQ')
OP = wire.Operation


def record(op, tx, epoch, nonce, body=b''):
    head = HEADER.pack(b'N2MQ', 2, op, tx, len(body), epoch, nonce)
    return head + hashlib.sha256(head+body).digest() + body


def batch(frames):
    data = [struct.pack('>2sBBQIIHH',b'NV',2,f.kind,f.session,f.seq,f.base,f.offset,len(f.data))+f.data if hasattr(f,'encode') else f for f in frames]
    return struct.pack('<H', len(data)) + b''.join(struct.pack('<H', len(f))+f for f in data)


def guest_environment(**extra):
    """The small environment the guest init gives the daemon. A PTY child
    inherits it and the daemon refuses more than 127 entries (E2BIG), so the
    host's own environment, which can be far larger, must not leak in."""
    return dict(PATH=os.environ.get('PATH', '/usr/bin:/bin'), **extra)


class Endpoint:
    def __init__(self, executable, epoch=1234, io_limit=None):
        self.proc = subprocess.Popen([str(executable), str(epoch)], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                                     env=guest_environment() if io_limit is None else
                                     guest_environment(N2L_MAILBOX_TEST_IO=str(io_limit)))
        self.epoch, self.nonce, self.tx, self.req, self.job = epoch, 42, 0, 0, 0
        self.events = []

    def read(self, size):
        data = b''
        end = time.monotonic()+5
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
        if not 68 <= size <= 65536:
            raise AssertionError('response bound')
        response = self.read(size)
        magic, version, op, tx, length, epoch, nonce = HEADER.unpack(response[:32])
        assert (magic, version, op, tx, length, nonce) == (b'N2MS', 2, int.from_bytes(request[6:8], 'little'),
            int.from_bytes(request[8:12], 'little'), size-64, int.from_bytes(request[24:32], 'little'))
        assert hashlib.sha256(response[:32]+response[64:]).digest() == response[32:64]
        assert epoch == self.epoch
        return response

    def call(self, op, body=b'', *, epoch=None, nonce=None, status=0):
        self.tx += 1
        self.last = record(op, self.tx, (0 if op == 1 else self.epoch) if epoch is None else epoch,
                           self.nonce if nonce is None else nonce, body)
        response = self.raw(self.last)
        self.last_response = response
        actual, = struct.unpack('<I', response[64:68])
        assert actual == status, (actual, status)
        return response[68:]

    def open(self):
        assert self.call(1) == b'n2l-mailbox-files-v2;block=65400;credit=1;receipt=600s'
        ready = live.Frame.decode(self.call(2), self.nonce, version=2)
        assert ready.kind == live.READY and ready.data.startswith(b'N2LW2\0')
        assert b'file-delete-v1' in ready.data

    def exchange(self, frames=()):
        payload = self.call(3, batch(frames))
        count, = struct.unpack('<H', payload[:2]); at = 2
        assert count <= 1
        for _ in range(count):
            size, = struct.unpack('<H', payload[at:at+2]); at += 2
            magic,version,kind,nonce,req,job,offset,length=struct.unpack('>2sBBQIIHH',payload[at:at+24])
            assert magic==b'NV' and version==2 and nonce==self.nonce and length==size-24
            f=wire.BlockFrame(kind,nonce,seq=req,base=job,offset=offset,total=length,data=payload[at+24:at+size],version=2);at+=size
            assert f.kind in (live.FILE_EVENT, live.CHILD_EVENT)
            self.events.append(f)
        assert at == len(payload)

    def event(self, kind):
        end = time.monotonic()+5
        while time.monotonic() < end:
            for i, f in enumerate(self.events):
                if f.kind == kind:
                    return self.events.pop(i)
            time.sleep(.002); self.exchange()
        raise AssertionError('worker event deadline')

    def file(self, op, data=b'', sequence=0, offset=0, outcome=1):
        self.req += 1
        request = wire.Request(op, sequence, offset, data).frame(self.nonce, self.job, self.req, block=True)
        self.exchange([request])
        if op in (OP.CHUNK,OP.PUBLISH):
            assert self.raw(self.last) == self.last_response  # exact duplicate has no worker side effects
        f = self.event(live.FILE_EVENT)
        event = wire.Event.parse(f, self.nonce, self.job, self.req)
        assert event.outcome == outcome, event
        self.exchange([wire.acknowledge(self.nonce, self.job, self.req, event.generation)])
        return event

    def begin(self, path, kind, data=b'', length=0):
        self.job += 1
        raw = os.fsencode(path)+b'\0'
        self.file(OP.BEGIN, wire.Begin(kind, len(raw), len(data) if kind == 1 else length,
                                      sha256=hashlib.sha256(data).digest() if kind == 1 else bytes(32)).encode())
        for seq, start in enumerate(range(0, len(raw), 128), 1):
            self.file(OP.PATH, raw[start:start+128], seq, start)

    def upload(self, path, data):
        self.begin(path, 1, data)
        self.file(OP.COMMIT)
        for seq, start in enumerate(range(0, len(data), 128)):
            self.file(OP.CHUNK, data[start:start+128], seq, start)
        self.file(OP.SEAL); self.file(OP.MODE, wire.encode_mode(0o600))
        return self.file(OP.PUBLISH)

    def close(self):
        self.proc.stdin.close()
        try:
            code = self.proc.wait(timeout=7)
            assert code == 0, (code, self.proc.stderr.read())
        finally:
            if self.proc.poll() is None:
                os.killpg(self.proc.pid, signal.SIGKILL); self.proc.wait(timeout=2)
            self.proc.stdout.close(); self.proc.stderr.close()


class MailboxNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (ROOT/'workdir').mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(prefix='mailbox-native-', dir=ROOT/'workdir')
        cls.path = Path(cls.temp.name)
        for name, text in build.generated_headers().items():
            (cls.path/name).write_text(text)
        cls.executable = cls.path/'mailbox-native'
        argv = ['cc', '-std=c11', '-D_GNU_SOURCE', '-DN2L_MAILBOX_BLOCK', '-DN2L_WORKBENCH_HOST_TEST', '-Wall', '-Wextra', '-Werror', '-O2',
                '-I'+str(cls.path), '-I'+str(ROOT/build.INCLUDE_DIR),
                *[str(ROOT/p) for p in build.SOURCES if not p.endswith('/hostd.c')],
                str(ROOT/'src/nand2linux/sw/hostd/mailbox_native.c'), '-o', str(cls.executable)]
        result=subprocess.run(argv, capture_output=True, timeout=30)
        if result.returncode:
            cls.temp.cleanup()
            raise AssertionError(result.stderr.decode())

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.e = Endpoint(self.executable)
        self.dir = tempfile.TemporaryDirectory(dir=self.path)
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.e.close(); self.dir.cleanup()

    def test_full_block_partial_worker_ipc_and_digest_rejection(self):
        self.e.close();self.e=Endpoint(self.executable,io_limit=1024)
        e=self.e;e.open();data=bytes(range(256))*255+b'end!'*30
        self.assertEqual(len(data),65400)
        path=self.root/'partial-ipc';e.begin(path,1,data);e.file(OP.COMMIT)
        request=wire.Request(OP.CHUNK,0,0,data).frame(e.nonce,e.job,e.req+1,block=True)
        e.tx+=1;bad=bytearray(record(3,e.tx,e.epoch,e.nonce,batch([request])));bad[-1]^=1
        self.assertEqual(struct.unpack('<I',e.raw(bad)[64:68])[0],1)
        self.assertFalse(path.exists())
        self.assertEqual(sum(p.stat().st_size for p in self.root.glob('.n2l-*')),0)
        e.file(OP.CHUNK,data);e.file(OP.SEAL);e.file(OP.MODE,wire.encode_mode(0o600));e.file(OP.PUBLISH)
        self.assertEqual(path.read_bytes(),data)
        e.begin(path,2,length=len(data));e.file(OP.COMMIT)
        ev=e.file(OP.NEXT);self.assertEqual(ev.data,data)
        end=e.file(OP.NEXT,sequence=1,offset=len(data));self.assertEqual(end.data,hashlib.sha256(data).digest())

    def test_identity_duplicate_epoch_nonce_and_batch_validation(self):
        e = self.e; e.open()
        previous = e.last
        self.assertEqual(e.raw(previous), e.raw(previous))
        changed = record(4, e.tx, e.epoch, e.nonce)
        self.assertEqual(struct.unpack('<I', e.raw(changed)[64:68])[0], 6)
        e.call(2, status=4)
        e.call(3, batch([]), epoch=999, status=3)
        e.call(99,status=2)
        e.call(3, batch([]), nonce=999, status=5)
        e.call(4, nonce=999, status=5)
        e.call(1, nonce=99)
        self.assertEqual(struct.unpack('<I', e.raw(previous)[64:68])[0], 6)
        path = os.fsencode(self.root/'no-side-effect')+b'\0'
        good = wire.Request(OP.BEGIN, data=wire.Begin(1,len(path)).encode()).frame(e.nonce,1,1)
        bad = live.Frame(live.FILE_REQUEST,e.nonce,seq=2,base=1,total=1,data=b'\xff',version=2)
        e.call(3,batch([good,bad]),status=1)
        # Malformed later typed frame must not consume the first request ID.
        e.upload(self.root/'empty', b'')
        self.assertEqual((self.root/'empty').read_bytes(), b'')
        for body in (b'', b'\x05\0', batch([])+b'junk', batch([b'\x01\0'])):
            e.call(3, body, status=1)
        for offset,value in ((0,ord('X')),(4,1),(12,250)):
            e.tx+=1
            invalid=bytearray(record(3,e.tx,e.epoch,e.nonce,batch([])))
            invalid[offset]=value
            invalid[32:64]=hashlib.sha256(invalid[:32]+invalid[64:]).digest()
            self.assertEqual(struct.unpack('<I',e.raw(invalid)[64:68])[0],1)
        e.tx += 1
        damaged = bytearray(record(3,e.tx,e.epoch,e.nonce,batch([])));damaged[32] ^= 1
        self.assertEqual(struct.unpack('<I',e.raw(damaged)[64:68])[0],1)

    def test_real_files_no_follow_hash_publish_preview_list_and_delete(self):
        e = self.e;e.open()
        data = bytes(range(256))+b'last'
        path = self.root/'sample'; e.upload(path, data)
        self.assertEqual(path.read_bytes(), data)
        e.begin(path,4); stat = e.file(OP.COMMIT)
        self.assertEqual(wire.Stat.parse(stat.data).size,len(data));e.file(OP.CLOSE)
        e.begin(path,2,length=len(data));e.file(OP.COMMIT)
        got=b'';seq=0
        while len(got)<len(data):
            event=e.file(OP.NEXT,sequence=seq,offset=len(got));got+=event.data;seq+=1
        self.assertEqual(got,data);e.file(OP.CLOSE)
        e.begin(self.root,3);e.file(OP.COMMIT); listing=b'';seq=0
        while True:
            ev=e.file(OP.NEXT,sequence=seq);seq+=1;listing+=ev.data
            if not ev.data:break
        self.assertIn(b'sample',listing);e.file(OP.CLOSE)
        link=self.root/'link';link.symlink_to(path)
        e.begin(link,4); ev=e.file(OP.COMMIT,outcome=2);self.assertNotEqual(ev.error,0);e.file(OP.CANCEL)
        e.begin(path,5);e.file(OP.COMMIT);self.assertFalse(path.exists())
        folder=self.root/'folder';e.begin(folder,6);e.file(OP.COMMIT);self.assertTrue(folder.is_dir())
        e.begin(folder,7);e.file(OP.COMMIT);self.assertFalse(folder.exists())

    def test_restart_stale_and_clean_close(self):
        e=self.e;e.open();old=record(3,50,e.epoch,e.nonce,batch([]))
        for _ in range(100):
            e.tx+=1;r=e.raw(record(4,e.tx,e.epoch,e.nonce));status=struct.unpack('<I',r[64:68])[0]
            if not status:break
            self.assertEqual(status,4);time.sleep(.01)
        else:self.fail('cleanup did not complete')
        e.call(3,batch([]),status=5)
        e.call(4,status=5)
        e.close();self.e=Endpoint(self.executable,epoch=1235)
        self.assertEqual(struct.unpack('<I',self.e.raw(old)[64:68])[0],3)
        self.e.tx=50;self.e.open()

    def test_conflict_retarget_hash_failure_and_cancel(self):
        e=self.e;e.open();target=self.root/'existing';target.write_bytes(b'original')
        e.begin(target,1,b'new');e.file(OP.COMMIT);e.file(OP.CHUNK,b'new',0,0)
        e.file(OP.SEAL);e.file(OP.MODE,wire.encode_mode(0o600))
        conflict=e.file(OP.PUBLISH,outcome=2);self.assertEqual(conflict.state,4)
        self.assertEqual(target.read_bytes(),b'original')
        e.file(OP.RETARGET,b'renamed\0');e.file(OP.PUBLISH)
        self.assertEqual((self.root/'renamed').read_bytes(),b'new')
        e.begin(self.root/'bad-hash',1,b'good');e.file(OP.COMMIT);e.file(OP.CHUNK,b'evil',0,0)
        self.assertNotEqual(e.file(OP.SEAL,outcome=2).error,0)
        e.file(OP.CANCEL);self.assertFalse((self.root/'bad-hash').exists())
        e.begin(self.root/'cancelled',1,b'later');e.file(OP.COMMIT);e.file(OP.CANCEL)
        self.assertFalse((self.root/'cancelled').exists())
        self.assertFalse(list(self.root.glob('.n2l-*.tmp')))

    def test_helper_drains_output_and_checked_replacement(self):
        e=self.e;e.open();destination=self.root/'destination';replacement=self.root/'replacement'
        destination.write_bytes(b'old');replacement.write_bytes(b'new')
        # Existing child protocol: output is discarded, exit status acknowledged.
        script='i=0; while [ "$i" -lt 1500 ]; do echo helper-output; i=$((i+1)); done; mv "$1" "$2"'
        descriptor=child.Descriptor((b'/bin/sh',b'-c',script.encode(),b'helper',os.fsencode(replacement),os.fsencode(destination)),os.fsencode(self.root)).encode()
        request_id=0
        def request(op,data=b'',seq=0,offset=0):
            nonlocal request_id
            request_id+=1
            e.exchange([child.Request(op,seq,offset,data).frame(e.nonce,1,request_id)])
            f=e.event(live.CHILD_EVENT);ev=child.Event.parse(f,e.nonce,1,request_id)
            e.exchange([child.acknowledge(e.nonce,1,request_id,ev.generation)])
            return ev
        request(child.Operation.BEGIN,struct.pack('>I',len(descriptor)))
        for seq,start in enumerate(range(0,len(descriptor),128),1):
            request(child.Operation.DATA,descriptor[start:start+128],seq,start)
        self.assertEqual(request(child.Operation.COMMIT).state,child.State.RESERVED)
        self.assertEqual(request(child.Operation.RUN).state,child.State.RUNNING)
        f=e.event(live.CHILD_EVENT);ev=child.Event.parse(f,e.nonce,1,request_id)
        self.assertEqual((ev.state,ev.code,ev.signal),(child.State.EXITED,0,0))
        e.exchange([child.acknowledge(e.nonce,1,request_id,ev.generation)])
        self.assertEqual(destination.read_bytes(),b'new');self.assertFalse(replacement.exists())

    def test_capacity_discovery_does_not_consume_and_existing_nonce_survives(self):
        e=self.e
        for nonce in range(1000,1300):
            e.call(1,nonce=nonce)
            e.call(3,batch([]),nonce=nonce,status=5)
        for nonce in range(1,257):
            e.nonce=nonce;e.call(2)
            for _ in range(100):
                e.tx+=1;response=e.raw(record(4,e.tx,e.epoch,nonce))
                status=struct.unpack('<I',response[64:68])[0]
                if status==0:break
                self.assertEqual(status,4);time.sleep(.001)
            else:self.fail('close deadline')
        e.call(1,nonce=9999)
        e.call(2,nonce=9999,status=4)
        e.nonce=1;e.call(2)  # retained entries still usable when ledger is full
        e.call(4,nonce=9999,status=5)
        e.exchange()

    def test_maximum_file_roundtrip_and_burst_credit(self):
        e=self.e;e.open();data=bytes(range(256))*1024;path=self.root/'maximum'
        e.begin(path,1,data);e.file(OP.COMMIT)
        for seq,start in enumerate(range(0,len(data),65400)):
            e.file(OP.CHUNK,data[start:start+65400],seq,start)
        e.file(OP.SEAL);e.file(OP.MODE,wire.encode_mode(0o600));e.file(OP.PUBLISH)
        self.assertEqual(hashlib.sha256(path.read_bytes()).digest(),hashlib.sha256(data).digest())
        e.begin(path,2,length=len(data));e.file(OP.COMMIT);download=bytearray()
        for seq,start in enumerate(range(0,len(data),65400)):
            ev=e.file(OP.NEXT,sequence=seq,offset=start);download.extend(ev.data)
        self.assertEqual(download,data)
        end=e.file(OP.NEXT,sequence=(len(data)+65399)//65400,offset=len(data))
        self.assertEqual((end.count,end.data),(0,hashlib.sha256(data).digest()))

    def test_short_oversized_and_incomplete_records_fail_closed(self):
        for packet in (struct.pack('<I',63)+bytes(63),struct.pack('<I',65537)+bytes(65537),
                       struct.pack('<I',64)+bytes(20),b'\x40\0'):
            result=subprocess.run([str(self.executable),'1234'],input=packet,capture_output=True,timeout=7)
            self.assertIn(result.returncode,(4,5))
            self.assertEqual(result.stdout,b'')

    def test_entropy_wait_and_atomic_readiness_lifecycle(self):
        target=self.path/'readiness-native';source=ROOT/'src/nand2linux/sw/hostd'
        subprocess.run(['cc','-std=c11','-D_GNU_SOURCE', '-DN2L_MAILBOX_BLOCK','-Wall','-Wextra','-Werror',
                        str(source/'readiness.c'),str(source/'readiness_native_test.c'),'-o',str(target)],
                       check=True,capture_output=True,timeout=30)
        marker=self.root/'ready'
        with subprocess.Popen([str(target),str(marker)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as proc:
            try:
                self.assertTrue(select.select([proc.stdout],[],[],5)[0])
                self.assertEqual(proc.stdout.readline(),b'READY\n')
                fields=marker.read_text().split()
                birth=Path('/proc')/str(proc.pid)/'stat'
                expected=birth.read_text().rsplit(')',1)[1].split()[19]
                self.assertEqual(fields,['n2l-mailbox-files-v2',str(proc.pid),expected,'0123456789abcdef'])
                self.assertEqual(marker.stat().st_mode&0o777,0o600)
                self.assertEqual(sorted(self.root.iterdir()),[marker])
                stdout,stderr=proc.communicate(b'\n',timeout=5)
                self.assertEqual((proc.returncode,stderr),(0,b''))
                self.assertIn(b'PASS strong entropy',stdout);self.assertFalse(marker.exists())
            finally:
                if proc.poll() is None:proc.kill();proc.communicate(timeout=2)

    def test_exact_driver_native_paths(self):
        target=self.path/'hostwin-native'
        subprocess.run(['cc','-std=c11','-D_GNU_SOURCE', '-DN2L_MAILBOX_BLOCK','-Wall','-Wextra','-Werror',
                        '-Wno-unused-parameter','-I'+str(ROOT/'src/nand2linux/sw/hostd'),
                        str(ROOT/'src/nand2linux/sw/hostd/hostwin_native_test.c'),'-o',str(target)],
                       check=True,capture_output=True,timeout=30)
        result=subprocess.run([str(target)],check=True,capture_output=True,timeout=5)
        self.assertIn(b'PASS exact driver',result.stdout)

    def test_worker_loss_is_never_successful_cleanup(self):
        e=self.e;e.open();e.begin(self.root/'interrupted',1,b'payload');e.file(OP.COMMIT)
        os.kill(e.proc.pid,signal.SIGUSR1);time.sleep(.03)
        # Worker loss is surfaced as retained UNKNOWN event or uncertain outer status.
        e.tx+=1;r=e.raw(record(3,e.tx,e.epoch,e.nonce,batch([])))
        status=struct.unpack('<I',r[64:68])[0]
        if status==0:
            payload=r[68:];n=struct.unpack('<H',payload[2:4])[0]
            raw=payload[4:4+n]
            _,_,kind,nonce,req,job,offset,length=struct.unpack('>2sBBQIIHH',raw[:24])
            f=wire.BlockFrame(kind,nonce,seq=req,base=job,offset=offset,total=length,data=raw[24:],version=2)
            ev=wire.Event.parse(f,e.nonce,e.job,e.req);self.assertEqual(ev.outcome,3)
            e.call(3,batch([wire.acknowledge(e.nonce,e.job,e.req,ev.generation)]),status=7)
        else:self.assertEqual(status,7)
        e.call(4,status=7)
        self.assertFalse((self.root/'interrupted').exists())


if __name__ == '__main__':
    unittest.main()
