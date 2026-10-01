"""Crash/restart guest quarantine with fake ports and private persistent roots."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as c, n2l_console_tui as ui
from src.nand2linux.tools import n2l_bootstrap_receiver as receiver
from src.nand2linux.tools import n2l_live_session as live, n2l_live as wire
from src.nand2linux.tools.n2l_guest_guard import GuestQuarantine
from .test_n2l_console import Clock, Shell, PROMPT
from .test_n2l_console_program import elf


class GuestGuardTests(unittest.TestCase):
    def setUp(self):
        (c.ROOT/'workdir').mkdir(exist_ok=True)
        temp=tempfile.TemporaryDirectory(dir=c.ROOT/'workdir');self.addCleanup(temp.cleanup)
        self.directory=Path(temp.name)/'owners'
        self.patch=patch.object(c,'ownership_directory',return_value=self.directory)
        self.patch.start();self.addCleanup(self.patch.stop)

    def session(self,peer=None,**kwargs):
        peer=peer or Shell(Clock());peer.port='COM7'
        return c.Session(peer,rx=io.BytesIO(),tx=io.BytesIO(),events=io.BytesIO(),
                         clock=peer.clock,sleep=peer.clock.sleep,prompt=PROMPT,
                         nonce='85ca002a',**kwargs),peer

    def test_restart_after_fault_cancel_and_native_close_blocks_writes(self):
        for outcome in ('fault','cancel','short'):
            with self.subTest(outcome=outcome):
                s,p=self.session();s._guest_begin('receiver-upload',guest='/tmp/a/relay')
                guard=s.guest_guard.path
                if outcome=='fault':
                    with self.assertRaises(c.ConsoleError):s.fault('unknown')
                elif outcome=='cancel':s.cancel()
                else:
                    p.write=lambda data:0
                    with self.assertRaises(c.ConsoleError):s._operation(lambda:s._write(b'x',s.clock()+1))
                s.disconnect();self.assertTrue(guard.exists())
                fresh,transport=self.session()
                for action in (fresh.sync_linux,lambda:fresh.input(b'x'),
                               lambda:fresh._command(':','x',1)):
                    with self.assertRaises(c.ConsoleError):action()
                fresh.listen(.01);fresh.disconnect()
                self.assertEqual(transport.writes,[]);self.assertTrue(guard.exists())
                # Test-only destruction: separate simulated scenarios, never product recovery.
                guard.unlink()

    def test_guard_created_durably_before_first_takeover_write(self):
        s,p=self.session();checks=[]
        original=p.write
        def write(data):
            checks.append(json.loads(s.guest_guard.path.read_text()))
            return original(data)
        p.write=write
        s._guest_begin('live-v1',owner='0000000000000001')
        s._write(b'x',s.clock()+1)
        self.assertEqual(checks[0]['operation'],'live-v1')
        self.assertEqual(checks[0]['nonce'],'85ca002a')
        self.assertEqual(checks[0]['port'],'COM7')

    def test_create_and_fsync_failures_send_nothing_and_retain_partial_guard(self):
        s,p=self.session()
        with patch('src.nand2linux.tools.n2l_guest_guard.os.fsync',side_effect=OSError('disk')):
            with self.assertRaises(OSError):s._guest_begin('receiver-upload')
        self.assertTrue(s.guest_guard.exists());self.assertEqual(p.writes,[])
        with self.assertRaises(c.ConsoleError):s._write(b'x',s.clock()+1)

    def test_concurrent_create_and_malformed_record_never_replace(self):
        a=GuestQuarantine(self.directory,'COM7');b=GuestQuarantine(self.directory,'COM7')
        a.begin(operation='live-v1');original=a.path.read_bytes()
        with self.assertRaises(RuntimeError):b.begin(operation='live-v1')
        with patch.object(b,'check'),self.assertRaises(FileExistsError):
            b.begin(operation='live-v1')  # race after absence check, O_EXCL wins
        self.assertEqual(a.path.read_bytes(),original)
        for raw in (b'',b'{',b'{}'):
            a.path.write_bytes(raw)
            with self.assertRaises((RuntimeError,ValueError)):a.complete()
            fresh,p=self.session()
            with self.assertRaises(c.ConsoleError):fresh.sync_linux()
            self.assertEqual(p.writes,[]);self.assertEqual(a.path.read_bytes(),raw)

    def test_native_guard_is_separate_and_wrong_attempt_cannot_clear(self):
        self.directory.mkdir();native=self.directory/'COM7.json';native.write_bytes(b'native-owner')
        s,p=self.session();s._guest_begin('live-v1')
        other=GuestQuarantine(self.directory,'COM7')
        with self.assertRaises(RuntimeError):other.complete()
        s.disconnect()
        self.assertTrue(s.guest_guard.exists());self.assertEqual(native.read_bytes(),b'native-owner')

    def test_port_aliases_share_guard_and_symlink_record_fails_closed(self):
        a=GuestQuarantine(self.directory,'COM7')
        for alias in ('com7',r'\\.\COM7'):
            self.assertEqual(a.path,GuestQuarantine(self.directory,alias).path)
        self.directory.mkdir();target=self.directory/'retained';target.write_bytes(b'proof')
        a.path.symlink_to(target)
        with self.assertRaises(RuntimeError):a.begin(operation='live-v1')
        self.assertEqual(target.read_bytes(),b'proof')

    def test_fresh_controller_blocks_connect_but_explicit_passive_logs_only(self):
        s,_=self.session();s._guest_begin('receiver-upload');s.disconnect()
        passive,peer=self.session(passive_only=True)
        def factory(transport,**kwargs):
            return c.Session(transport,clock=peer.clock,sleep=peer.clock.sleep,**kwargs)
        output=self.directory.parent/'tui'
        calls=[]
        def opener(port):calls.append(port);return peer
        ctl=ui.Controller(port='COM7',output=str(output),opener=opener,session_factory=factory)
        self.addCleanup(ctl.disconnect)
        ctl.live_controls=SimpleNamespace(active=True)
        ctl.workbench=SimpleNamespace(remote=object(),tab='Files')
        self.assertEqual(ctl.model.status.health,'quarantined')
        ctl.command('/connect');ctl.thread.join(1);ctl.poll()
        self.assertEqual(calls,[])
        ctl.command('/connect-passive');ctl.thread.join(1);ctl.poll()
        self.assertEqual(calls,['COM7'])
        self.assertIsNotNone(ctl.session)
        self.assertIsNone(ctl.live_controls)
        self.assertIsNone(ctl.workbench.remote)
        self.assertEqual(ctl.workbench.tab,'Terminal')
        peer.emit(b'original-looking prompt')
        ctl.command('/listen 0.01');ctl.thread.join(1);ctl.poll()
        self.assertGreater(ctl.session.rx.tell(),0)
        with self.assertRaises(c.ConsoleError):ctl.session.sync_linux()
        ctl.disconnect();self.assertEqual(peer.writes,[])
        self.assertTrue(s.guest_guard.exists())

    def test_cli_quarantine_blocks_before_open_and_passive_does_not_clear(self):
        import contextlib
        s,_=self.session();s._guest_begin('live-v1');s.disconnect()
        _,peer=self.session();calls=[]
        def opener(port):calls.append(port);return peer
        with contextlib.redirect_stdout(io.StringIO()):
            rc=c.main(['--port','COM7','--output',str(self.directory.parent/'cli-write'),'sync'],opener=opener)
            self.assertEqual(rc,1);self.assertEqual(calls,[])
            rc=c.main(['--port','COM7','--output',str(self.directory.parent/'cli-read'),
                       '--listen','0','listen','0.01'],opener=opener)
        self.assertEqual(rc,0);self.assertEqual(calls,['COM7']);self.assertEqual(peer.writes,[])
        self.assertTrue(s.guest_guard.exists())

    def test_live_clear_requires_end_and_original_status_prompt(self):
        for success in (True,False):
            class Peer(Shell):
                def run(peer,line):
                    if line.startswith(b'n2l_saved='):
                        peer.emit(wire.Frame(wire.READY,1).encode());return
                    return super().run(line)
                def execute(peer,cmd):return b'',b'0'
                def write_binary(peer,data,*,deadline):
                    frame=wire.Frame.decode(data,1);peer.writes.append(data)
                    if frame.kind==wire.LEASE:peer.emit(wire.Frame(wire.LEASE_ACK,1,frame.seq).encode())
                    elif frame.kind==wire.STOP:
                        status=b'0' if success else b'1'
                        peer.emit(wire.Frame(wire.END,1,total=1,data=b'\0').encode()+
                                  b'\r\nR85ca002a_live:'+status+b'\r\n'+PROMPT)
                        peer.col=len(PROMPT)
                    return len(data)
            s,p=self.session(Peer(Clock()));s.status.mode='linux'
            data=elf();digest=hashlib.sha256(data).hexdigest();guest='/tmp/live87/relay'
            plan=live.plan(c,data,digest,guest);controls=live.Controls();controls.exit.set()
            with patch.object(live.secrets,'randbits',return_value=1):
                if success:s.live(data,digest,guest,confirmation=plan['confirmation'],controls=controls,publish=lambda *x:None)
                else:
                    with self.assertRaises(c.ConsoleError):
                        s.live(data,digest,guest,confirmation=plan['confirmation'],controls=controls,publish=lambda *x:None)
            self.assertEqual(s.guest_guard.exists(),not success)
            s.disconnect()

    def test_receiver_setup_failure_and_done_predicate(self):
        data=b'x';digest=hashlib.sha256(data).hexdigest();guest='/tmp/test87/relay'
        commands,_,_=receiver.setup(c,data,digest,guest)
        for kind in ('setup-failure','bad-done','success'):
            s,p=self.session();s.status.mode='linux';seen=[]
            p.write_binary=lambda *a,**kw:self.fail('mocked command must not write')
            answers=iter([v if not isinstance(v,int) else str(v).encode()+b'\n' for _,v in commands])
            def command(*args,**kw):
                self.assertTrue(s.guest_guard.exists());seen.append(args)
                if kind=='setup-failure':raise c.ConsoleError('partial setup')
                if len(seen)<=len(commands):return next(answers)
                return (f'\nN2L85ca002a:RESTORED:0\nN2L85ca002a:DONE:1:{digest}\n'.encode()
                        if kind=='success' else b'bad')
            s._command=command
            if kind=='success':receiver.run(s,c,data,digest,guest,{},s.clock()+2700)
            else:
                with self.assertRaises(c.ConsoleError):receiver.run(s,c,data,digest,guest,{},s.clock()+2700)
            self.assertEqual(s.guest_guard.exists(),kind!='success')
            s.disconnect()
            if s.guest_guard.exists():s.guest_guard.path.unlink()  # private test fixture only
