"""Pure Session/native-fake loader tests: no port, SDK, HDL or hardware."""
import contextlib
import dataclasses
import io
import json
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as c, n2l_console_loader as loader
from src.nand2linux.tools.tests.test_n2l1 import Clock, Peer, image
from src.nand2linux.tools.tests.test_n2l_console import Shell, PROMPT
from src.nand2linux.tools.tests import test_n2l_live_pacing as native


class Transport:
    port = None
    baudrate = 115200
    def __init__(self, clock):
        self.clock = clock
        self.peer = Peer(clock)
        self.shell = Shell(clock, prompt=PROMPT)
        self.bauds = []
        self.closed = False
    def set_baud(self, baud, *, deadline):
        self.bauds.append(baud)
        self.baudrate = baud
    def write_loader(self, data, *, deadline):
        return self.peer.write(data, deadline=deadline)
    def read_binary(self, count, *, deadline):
        return self.peer.read(count, deadline=deadline)
    def write(self, data):return self.shell.write(data)
    def read(self, count):return self.shell.read(count)
    def close(self):self.closed = True


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.img = image()
        self.prepared = loader.Prepared(self.img, '{}')
        self.payloads = {s.role:s.sha256 for s in self.img.segments}
        self.profile = dict(loader.n2l1.PROFILE)
        self.profile['payloads'] = self.payloads
        self.patch = patch.object(loader.n2l1,'PROFILE',self.profile)
        self.patch.start(); self.addCleanup(self.patch.stop)
        self.clock = Clock()
        self.t = Transport(self.clock)
        self.rx,self.tx,self.events = io.BytesIO(),io.BytesIO(),io.BytesIO()
        self.s = c.Session(self.t,rx=self.rx,tx=self.tx,events=self.events,clock=self.clock,
                           sleep=lambda seconds:setattr(self.clock,'now',self.clock.now+seconds),prompt=PROMPT)

    def run_op(self, op='load', baud=115200, **kwargs):
        digest = loader.plan(self.prepared,op,baud,PROMPT.decode())['confirmation']
        return self.s.loader(self.prepared,op,baud,confirmation=digest,loader_ready=True,**kwargs)

    def preload(self):
        for s in self.img.segments:
            self.t.peer.memory.update((s.address+i,b) for i,b in enumerate(s.data+bytes(-len(s.data)%4)))

    def test_current_500k_go_has_no_rate_switch_or_B_and_retains_first_boot_bytes(self):
        self.profile['uart'] = loader.n2l1.current_uart()
        self.profile['control_divisor'] = 25
        self.t.baudrate = self.t.peer.baud = 500000
        self.preload()
        self.t.peer.reply_hook = lambda op, reply: reply + (b'OpenSBI\r\nLinux boot\r\n' + PROMPT if op == 'G' else b'')
        result = self.run_op('go', 500000)
        self.assertEqual(result['mode'], 'linux')
        self.assertEqual(self.t.bauds, [500000])
        self.assertEqual(self.t.peer.go_baud, 500000)
        self.assertNotIn('B', [row[0] for row in self.t.peer.commands])
        self.assertIn(b'OpenSBI\r\nLinux boot\r\n' + PROMPT, self.rx.getvalue())
        self.assertEqual(self.s.status.baud, 500000)

    def test_current_profile_refuses_115200_before_transport(self):
        self.profile['uart'] = loader.n2l1.current_uart()
        self.profile['control_divisor'] = 25
        with self.assertRaisesRegex(ValueError, 'qualified profile'):
            self.run_op('load', 115200)
        self.assertEqual(self.t.bauds, [])
        self.assertEqual(bytes(self.t.peer.tx), b'')

    def test_load_only_full_bytes_no_G_one_owner_and_raw(self):
        result = self.run_op()
        self.assertEqual(self.s.status.mode,'loader')
        self.assertFalse(result['entry_sent'])
        self.assertEqual(result['verified_bytes'],self.img.padded_bytes)
        self.assertNotIn('G',[row[0] for row in self.t.peer.commands])
        self.assertEqual(self.t.bauds,[115200,500000])
        self.assertEqual(self.tx.getvalue(),bytes(self.t.peer.tx))
        self.assertEqual(self.rx.getvalue(),bytes(self.t.peer.raw_rx))

    def test_go_reverifies_all_bytes_and_preserves_boot_tail_then_sync(self):
        self.preload()
        self.t.peer.reply_hook=lambda op,reply:reply+(b'Linux boot\r\n'+PROMPT if op=='G' else b'')
        self.s._bridge_presence = self.s._bridge_provenance()
        result = self.run_op('go',500000)
        self.assertIsNone(self.s._bridge_presence, 'loader identity/baud round trip requires a fresh bridge proof')
        ops = [row[0] for row in self.t.peer.commands]
        self.assertEqual(ops[0],'P'); self.assertEqual(ops[-1],'G')
        self.assertEqual(ops.count('G'),1)
        self.assertNotIn('W',ops); self.assertNotIn('Z',ops)
        self.assertEqual(result['mode'],'linux')
        self.assertEqual(self.t.bauds,[500000,115200])
        self.assertIn(b'Linux boot\r\n'+PROMPT,self.rx.getvalue())
        self.assertEqual(len(self.t.shell.lines),1)

    def test_wrong_admission_confirmation_mode_residual_zero_bytes(self):
        for how in ('admission','confirmation','linux','residual'):
            with self.subTest(how=how):
                self.setUp()
                digest=loader.plan(self.prepared,'load',115200,PROMPT.decode())['confirmation']
                if how=='linux':self.s.status.mode='linux'
                if how=='residual':self.s._pending=b'old'
                with self.assertRaises((ValueError,c.ConsoleError)):
                    self.s.loader(self.prepared,'load',115200,confirmation='wrong' if how=='confirmation' else digest,
                                  loader_ready=how!='admission')
                self.assertEqual(bytes(self.t.peer.tx),b''); self.assertEqual(self.t.bauds,[])

    def test_real_partial_write_is_never_retried_and_prefix_retained(self):
        self.t.peer.write_limit=1
        with self.assertRaises(c.ConsoleError):self.run_op()
        self.assertEqual([row[0] for row in self.t.peer.commands],['P'])
        before=bytes(self.t.peer.tx)
        self.assertEqual(self.tx.getvalue(),before)
        with self.assertRaises(c.ConsoleError):self.run_op()
        self.assertEqual(bytes(self.t.peer.tx),before)

    def test_late_write_retains_raw_but_no_next_command(self):
        self.t.peer.after_hook=lambda kind,index,end:setattr(self.clock,'now',end) if kind=='write' else None
        with self.assertRaises(c.ConsoleError):self.run_op()
        self.assertEqual(self.tx.getvalue(),b'P')
        self.assertEqual(self.s.status.health,'faulted')

    def test_wrong_R_stops_before_G(self):
        with self.assertRaises(c.ConsoleError):self.run_op('go',500000)
        self.assertNotIn('G',[x[0] for x in self.t.peer.commands])

    def test_lost_G_ack_no_retry_no_shell_write(self):
        self.preload()
        self.t.peer.reply_hook=lambda op,reply:b'' if op=='G' else reply
        with self.assertRaises(c.ConsoleError):self.run_op('go',500000)
        self.assertEqual([x[0] for x in self.t.peer.commands].count('G'),1)
        self.assertEqual(self.t.shell.writes,[])

    def test_missing_boot_prompt_no_sync(self):
        self.preload()
        with self.assertRaises(c.ConsoleError):self.run_op('go',500000)
        self.assertEqual(self.t.shell.writes,[])
        self.assertEqual(self.s.status.mode,'unknown')

    def test_boot_chunking_and_trailing_bytes_retained_without_sync(self):
        self.preload()
        boot=b'kernel line\n'*1000+b'\n'+PROMPT+b'extra'
        self.t.peer.reply_hook=lambda op,reply:reply+(boot if op=='G' else b'')
        with self.assertRaisesRegex(c.ConsoleError,'after boot prompt'):self.run_op('go',500000)
        self.assertEqual(self.s._pending,b'extra')
        self.assertEqual(self.t.shell.writes,[])
        self.assertTrue(self.rx.getvalue().endswith(boot))
        chunks=[row for row in self.t.peer.calls if row[0]=='read' and row[1]==256]
        self.assertLess(len(chunks),100)

    def test_cancel_baud_failure_and_quarantine_no_probe(self):
        for how in ('cancel','baud','passive'):
            with self.subTest(how=how):
                self.setUp()
                if how=='cancel':self.s.cancel()
                if how=='passive':self.s.passive_only=True
                if how=='baud':self.t.set_baud=lambda *a,**k:(_ for _ in ()).throw(OSError('baud'))
                with self.assertRaises(c.ConsoleError):self.run_op()
                self.assertEqual(bytes(self.t.peer.tx),b'')

    def test_prepared_hash_mutation_rejected_before_io(self):
        bad=dataclasses.replace(self.img.segments[0],data=b'BAD!')
        self.prepared=loader.Prepared(dataclasses.replace(self.img,segments=(bad,)+self.img.segments[1:]),'{}')
        with self.assertRaises(ValueError):self.run_op()
        self.assertEqual(self.t.bauds,[])

    def test_native_late_full_count_and_late_read_poison(self):
        original=self.t.write_loader
        def late(data,**kw):
            count=original(data,**kw);self.t.wire_fault=True;return count
        self.t.write_loader=late
        with self.assertRaises(c.ConsoleError):self.run_op()
        self.assertEqual(self.tx.getvalue(),b'P')
        self.assertEqual(self.t.peer.raw_rx,b'')

    def test_loader_mode_cannot_sync_shell(self):
        self.run_op()
        with self.assertRaises(c.WrongMode):self.s.sync_linux()
        self.assertEqual(self.t.shell.writes,[])

    def test_sync_wrong_status_after_G_never_claims_linux(self):
        self.preload();self.t.shell.status_fail=True
        self.t.peer.reply_hook=lambda op,reply:reply+(b'\n'+PROMPT if op=='G' else b'')
        with self.assertRaises(c.ConsoleError):self.run_op('go',500000)
        self.assertEqual(self.s.status.mode,'unknown')
        self.assertEqual(self.s.status.health,'faulted')

    def test_controller_plan_confirmation_routes_same_session(self):
        from src.nand2linux.tools.n2l_console_tui import Controller
        ui=Controller(prompt=PROMPT.decode());ui.session=self.s
        p=loader.plan(self.prepared,'load',115200,PROMPT.decode())
        with patch.object(loader,'read_plan',return_value=(self.prepared,p)),patch.object(ui,'submit') as submit:
            ui.command('/load pinned arguments')
            submit.assert_not_called()
            ui.command('/confirm '+p['confirmation'])
            submit.assert_called_once_with('load',(self.prepared,p))
        with patch.object(self.s,'loader',return_value={'mode':'loader'}) as call:
            ui._work('load',(self.prepared,p))
            call.assert_called_once_with(self.prepared,'load',115200,confirmation=p['confirmation'],loader_ready=True)

    def test_serialization_and_cancellation_during_native_call(self):
        original=self.t.write_loader
        def nested(data,**kw):
            with self.assertRaises(c.Busy):self.s.listen(.01)
            result=original(data,**kw);self.s.cancel();return result
        self.t.write_loader=nested
        with self.assertRaises(c.ConsoleError):self.run_op()
        self.assertEqual(self.tx.getvalue(),b'P')
        self.assertEqual(self.t.peer.raw_rx,b'')

    def test_offline_cli_plan_and_confirm_before_open(self):
        with patch.object(loader,'read_plan',return_value=(self.prepared,loader.plan(self.prepared,'load',115200,PROMPT.decode()))), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(c.main(['--plan','load'],opener=lambda *_:self.fail('opened')),0)
            self.assertEqual(c.main(['load'],opener=lambda *_:self.fail('opened')),2)


class NativeLoaderTests(unittest.TestCase):
    def test_parent_exact_packet_flag_and_baud_ack(self):
        peer=c.WindowsSerial.__new__(c.WindowsSerial)
        packets=[]
        def exchange(packet,*,deadline):
            packets.append((packet,deadline))
            return b'\0\4\1' if packet[:1]==b'L' else packet[-4:]
        peer._exchange=exchange
        with patch.object(c.time,'monotonic',return_value=10):
            self.assertEqual(peer.write_loader(b'abcd',deadline=11),4)
            self.assertTrue(peer.wire_fault)
            peer.set_baud(500000,deadline=11)
        self.assertEqual(packets[0],(b'L\0\4\x01\xf4abcd',10.5))
        self.assertEqual(peer.baudrate,500000)

    def test_parent_dma_bulk_and_exact_rate(self):
        peer=c.WindowsSerial.__new__(c.WindowsSerial)
        peer.wire_fault=False
        packets=[]
        def exchange(packet,*,deadline):
            packets.append((packet,deadline))
            if packet[:1]==b'D': return len(packet[5:]).to_bytes(2,'big')+b'\x00'
            if packet[:1]==b'T': return b'\x01'
            return packet[-4:]
        peer._exchange=exchange
        payload=bytes(range(256))*16
        with patch.object(c.time,'monotonic',return_value=10):
            self.assertEqual(peer.write_dma(payload,deadline=11),4096)
            peer.drain_dma(deadline=11)
            peer.set_baud(2000000,deadline=11)
        self.assertEqual(packets[0][0],b'D\x10\x00\x01\xf4'+payload)
        self.assertEqual(packets[1][0],b'T\x00\x01\x01\xf4\x00')
        self.assertEqual(peer.baudrate,2000000)

    def test_single_syscall_and_partial_terminal(self):
        harness=native.PacingTests()
        writes,packets,error=harness.execute(bytes(range(128)),op=b'L')
        self.assertIsNone(error); self.assertEqual(len(writes),1)
        self.assertEqual(packets[1],b'\0\x80\0')
        writes,packets,error=harness.execute(b'abcd',op=b'L',partial=2,after=b'R\0\1')
        self.assertEqual(len(writes),1); self.assertEqual(packets[1],b'\0\2\1')
        self.assertIsNotNone(error)

    def test_bound_and_late_close_only(self):
        harness=native.PacingTests()
        writes,_,error=harness.execute(bytes(129),op=b'L')
        self.assertEqual(writes,[]); self.assertIsNotNone(error)
        writes,_,error=harness.execute(b'abcd',op=b'L',late=1,after=b'R\0\1')
        self.assertEqual(len(writes),1); self.assertIsNotNone(error)

    def test_baud_rpc_no_serial_write(self):
        harness=native.PacingTests()
        writes,packets,error=harness.execute((500000).to_bytes(4,'big'),op=b'S')
        self.assertEqual(writes,[]); self.assertIsNone(error)
        self.assertEqual(packets[1],(500000).to_bytes(4,'big'))


if __name__=='__main__':unittest.main()
