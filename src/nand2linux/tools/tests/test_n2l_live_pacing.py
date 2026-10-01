"""Exact embedded adapter, in-process injected fake clock/serial/stdio only."""
import io
import types
import unittest
from unittest.mock import patch
from src.nand2linux.tools import n2l_console as c
from src.nand2linux.tools.tests.native_fakes import with_fake_comm


class PacingTests(unittest.TestCase):
    def execute(self,payload,*,short=None,partial=None,late=None,budget=500,after=b'C',op=b'X',echo=None,reads=(),read_delay=0,write_seconds=0):
        class Clock:
            now=0
            sleeps=[]
            def monotonic(self):return self.now
            def sleep(self,n):self.sleeps.append(n);self.now+=n
        clock=Clock();writes=[];closed=[];incoming_echo=list(reads)
        class Serial:
            reconfigurations=[]
            def __init__(self,**kw):self._write_timeout=.1
            out_waiting=0
            @property
            def write_timeout(self):return self._write_timeout
            @write_timeout.setter
            def write_timeout(self,value):
                # pyserial reconfigures the open port on every assignment
                self.reconfigurations.append((clock.now,value));self._write_timeout=value
            def open(self):pass
            _port_handle=7
            def close(self):closed.append(True)
            def read(self,n):
                clock.now+=read_delay
                return incoming_echo.pop(0) if incoming_echo else b''
            def write(self,data):
                writes.append((clock.now,data,self.write_timeout))
                clock.now += write_seconds
                if len(writes)==late:clock.now+=.6
                if partial is not None:return partial
                return 0 if len(writes)==short else len(data)
        expected=payload if echo is None else echo
        incoming=op+len(payload).to_bytes(2,'big')+budget.to_bytes(2,'big')
        incoming+=(bytes([len(expected)]) if op==b'F' else b'')+payload
        incoming+=(expected if op==b'F' else b'')+after
        output=io.BytesIO()
        code=with_fake_comm(c._WINDOWS_SERIAL).replace('import time\n','time = fake_time\n').replace(
            'import serial\n','serial = fake_serial\n').replace('owner = identity()',"owner = b'test-owner'")
        error=None
        with patch('sys.stdin',types.SimpleNamespace(buffer=io.BytesIO(incoming))), \
             patch('sys.stdout',types.SimpleNamespace(buffer=output)),patch('sys.argv',['fake','COM7','token']):
            try:exec(compile(code,'<exact fake adapter>','exec'),{'fake_time':clock,'fake_serial':types.SimpleNamespace(Serial=Serial)})
            except ValueError as exc:error=exc
        packets=[];raw=output.getvalue()
        while raw:
            n=int.from_bytes(raw[:2],'big');packets.append(raw[2:2+n]);raw=raw[2+n:]
        self.assertEqual(closed,[True])
        self.reconfigurations=Serial.reconfigurations
        return writes,packets,error

    def test_all_bytes_in_order_half_ms_spacing(self):
        payload=bytes(range(222));writes,packets,error=self.execute(payload)
        self.assertIsNone(error)
        self.assertEqual(b''.join(data for _,data,_ in writes),payload)
        for before,after in zip(writes,writes[1:]):self.assertAlmostEqual(after[0]-before[0],.0005)
        self.assertEqual(packets[1],(222).to_bytes(2,'big'))
        self.assertEqual(packets[-1],b'CLOSED test-owner')

    def test_candidate_pins_half_millisecond_pace_and_frame_contract(self):
        from src.nand2linux.tools.n2l_workbench_remote import HOST_FRAGMENT
        from src.nand2linux.tools.n2l_workbench_channel import BURST_WINDOW
        self.assertEqual((HOST_FRAGMENT,BURST_WINDOW),(85,3))
        self.assertIn("gap = 0.020 if op == b'Y' and byte == 0xa5 else 0.0005",c._WINDOWS_SERIAL)
        self.assertNotIn('min(0.002,',c._WINDOWS_SERIAL)
        writes,packets,error=self.execute(bytes(range(128)))
        self.assertIsNone(error)
        self.assertEqual(len(writes),128)
        self.assertEqual(packets[1],(128).to_bytes(2,'big'))
        self.assertAlmostEqual(writes[-1][0]-writes[0][0],127*.0005)

    def test_write_bound_reconfigures_port_only_when_it_changes(self):
        # Full budget: every byte keeps the0.1s bound, so no per-byte driver reconfiguration.
        payload=bytes(range(128));writes,packets,error=self.execute(payload)
        self.assertIsNone(error)
        self.assertEqual(len(writes),128)
        self.assertEqual(self.reconfigurations,[])
        self.assertTrue(all(timeout==.1 for _,_,timeout in writes))
        # Budget below the bound: the bound still tracks the remaining time byte by byte.
        writes,packets,error=self.execute(b'12345678',op=b'E',budget=9)
        self.assertIsNone(error)
        self.assertEqual([round(t,4) for _,_,t in writes],[round(.009-.0005*i,4) for i in range(len(writes))])
        self.assertEqual([round(v,3) for _,v in self.reconfigurations][:len(writes)],[round(t,3) for _,_,t in writes])
        self.assertEqual(self.reconfigurations[-1][1],.1)
        for op in (b'L',):
            writes,packets,error=self.execute(b'abcd',op=op)
            self.assertIsNone(error)
            self.assertEqual(self.reconfigurations,[])

    def test_dma_native_full_chunk_and_drain(self):
        payload=bytes(range(256))*16
        writes,packets,error=self.execute(payload,op=b'D')
        self.assertIsNone(error)
        self.assertEqual(len(writes),1)
        self.assertEqual(writes[0][1],payload)
        self.assertEqual(packets[1],b'\x10\x00\x00')
        writes,packets,error=self.execute(b'\x00',op=b'T')
        self.assertIsNone(error)
        self.assertEqual(writes,[])
        self.assertEqual(packets[1],b'\x01')

    def test_echo_window_is_one_exchange_with_paced_native_bytes(self):
        writes,packets,error=self.execute(b'12345678',op=b'E')
        self.assertIsNone(error)
        self.assertEqual([data for _,data,_ in writes],[bytes([b]) for b in b'12345678'])
        for before,after in zip(writes,writes[1:]):self.assertAlmostEqual(after[0]-before[0],.0005)
        self.assertEqual(packets[1],b'\0\10')
        self.assertEqual(packets[-1],b'CLOSED test-owner')
        writes,_,error=self.execute(b'123456789',op=b'E')
        self.assertEqual(writes,[])
        self.assertIsNotNone(error)

    def test_echo_window_short_or_late_forbids_next_record(self):
        for kwargs in ({'short':1},{'partial':3},{'late':1}):
            writes,_,error=self.execute(b'12345678',op=b'E',after=b'R\0\1',**kwargs)
            self.assertEqual(len(writes),1)
            self.assertIsNotNone(error)

    def test_echo_partial_count_truthful_and_close_allowed(self):
        writes,packets,error=self.execute(b'12345678',op=b'E',short=4)
        self.assertIsNone(error)
        self.assertEqual(len(writes),4)
        self.assertEqual(packets[1],b'\0\3')
        self.assertEqual(packets[-1],b'CLOSED test-owner')

    def test_echo_deadline_never_sends_later_byte_or_record(self):
        for kwargs,expected in (({'budget':1},2),({'budget':2},4),({'late':3},3)):
            for after in (b'C',b'R\0\1'):
                writes,packets,error=self.execute(b'12345678',op=b'E',after=after,**kwargs)
                self.assertEqual(len(writes),expected)
                self.assertEqual(packets[1],expected.to_bytes(2,'big'))
                self.assertEqual(b''.join(row[1] for row in writes),b'12345678'[:expected])
                if after==b'C':
                    self.assertIsNone(error)
                    self.assertEqual(packets[-1],b'CLOSED test-owner')
                else:self.assertIsNotNone(error)

    def test_host_echo_packet_and_ack_validation(self):
        for answer in (b'\0\10',b'\0\3',b'',b'\0',b'\0\11'):
            peer=c.WindowsSerial.__new__(c.WindowsSerial)
            sent=[]
            def exchange(packet,*,deadline):
                sent.append((packet,deadline))
                return answer
            peer._exchange=exchange
            peer._unknown=lambda message:setattr(peer,'close_error',message)
            with patch.object(c.time,'monotonic',return_value=10):
                if answer in (b'\0\10',b'\0\3'):
                    self.assertEqual(peer.write_echo_credit(b'12345678',deadline=10.5),int.from_bytes(answer,'big'))
                    self.assertEqual(peer.wire_fault,answer==b'\0\3')
                else:
                    with self.assertRaises(c.ConsoleError):
                        peer.write_echo_credit(b'12345678',deadline=10.5)
            self.assertEqual(sent,[(b'E\0\10\1\xf412345678',10.5)])
        with patch.object(c.time,'monotonic',return_value=10):
            with self.assertRaises(c.ConsoleError):peer.write_echo_credit(b'x',deadline=10)
        for data in (b'',b'123456789',bytearray(b'x')):
            with self.assertRaises(ValueError):peer.write_echo_credit(data,deadline=10.5)

    def test_native_combined_fragmented_and_wrapped_echo(self):
        for expected in (b'12345678',b'1234\r\r\n5678'):
            writes,packets,error=self.execute(b'12345678',op=b'F',echo=expected,
                                             reads=[b'',expected[:2],b'',expected[2:]])
            self.assertIsNone(error)
            self.assertEqual(packets[1],b'\0\10'+expected)
            self.assertEqual(b''.join(x[1] for x in writes),b'12345678')
            for a,b in zip(writes,writes[1:]):self.assertAlmostEqual(b[0]-a[0],.0005)

    def test_native_combined_faults_keep_raw_echo_and_forbid_next_record(self):
        for reads,delay,raw in (([b'bad'],0,b'bad'),([b'12345678!'],0,b'12345678!'),
                                ([b'12345678'],.6,b'12345678'),([],0,b'')):
            for after in (b'C',b'R\0\1'):
                writes,packets,error=self.execute(b'12345678',op=b'F',reads=reads,
                                                 read_delay=delay,after=after)
                self.assertEqual(len(writes),8)
                self.assertEqual(packets[1],b'\0\10'+raw)
                if after==b'C':self.assertIsNone(error)
                else:self.assertIsNotNone(error)

    def test_native_combined_short_and_deadline_prefix(self):
        for kwargs,count in (({'short':4},3),({'budget':2},4),({'late':3},3)):
            writes,packets,error=self.execute(b'12345678',op=b'F',**kwargs)
            self.assertIsNone(error)
            self.assertEqual(packets[1],count.to_bytes(2,'big'))
            self.assertEqual(len(writes),4 if 'short' in kwargs else count)
        for kwargs in ({'budget':0},{'budget':501}):
            writes,_,error=self.execute(b'12345678',op=b'F',**kwargs)
            self.assertFalse(writes);self.assertIsNotNone(error)
        writes,_,error=self.execute(b'123456789',op=b'F')
        self.assertFalse(writes);self.assertIsNotNone(error)

    def test_host_combined_packet_returns_raw_for_independent_oracle(self):
        for answer in (b'\0\10' + b'12345678',b'\0\3bad',b'',b'\0',b'\0\11',b'\0\10'+b'x'*33):
            peer=c.WindowsSerial.__new__(c.WindowsSerial);sent=[]
            peer._exchange=lambda packet,**kw:sent.append(packet) or answer
            peer._unknown=lambda message:setattr(peer,'close_error',message)
            with patch.object(c.time,'monotonic',return_value=10):
                if answer in (b'\0\10'+b'12345678',b'\0\3bad'):
                    self.assertEqual(peer.exchange_echo_credit(b'12345678',b'12345678',deadline=10.5),
                                     (int.from_bytes(answer[:2],'big'),answer[2:]))
                else:
                    with self.assertRaises(c.ConsoleError):peer.exchange_echo_credit(b'12345678',b'12345678',deadline=10.5)
            self.assertEqual(sent,[b'F\0\10\1\xf4\10'+b'12345678'*2])

    def test_short_byte_stops_record_no_retry_close_still_works(self):
        writes,packets,error=self.execute(b'abcdef',short=3)
        self.assertEqual([row[1] for row in writes],[b'a',b'b',b'c'])
        self.assertEqual(packets[1],b'\0\2')
        self.assertEqual(packets[-1],b'CLOSED test-owner')
        self.assertIsNone(error)

    def test_short_write_forbids_later_record(self):
        writes,packets,error=self.execute(b'abcd',short=2,after=b'R\0\1')
        self.assertIsNotNone(error)
        self.assertEqual(len(writes),2)

    def test_absolute_deadline_stops_before_later_bytes(self):
        writes,packets,error=self.execute(b'abc',late=1)
        self.assertEqual(len(writes),1)
        self.assertEqual(packets[1],b'\0\1')
        writes,packets,error=self.execute(b'abc',budget=1)
        self.assertEqual(len(writes),2)
        self.assertEqual(packets[1],b'\0\2')

    def test_console_frame_all_a5_one_native_exchange_with_realistic_driver_time(self):
        payload=b'\xa5'*127+b'\0'
        writes,packets,error=self.execute(payload,op=b'Y',budget=3060,write_seconds=.0028)
        self.assertIsNone(error)
        self.assertEqual(b''.join(data for _,data,_ in writes),payload)
        self.assertEqual(len(writes),128)
        self.assertEqual(packets[1],b'\0\x80\0')
        self.assertEqual(packets[-1],b'CLOSED test-owner')
        self.assertLess(writes[-1][0]+.0028,3.06)
        for before,after in zip(writes,writes[1:]):
            self.assertAlmostEqual(after[0]-before[0],.0228)

    def test_console_frame_all_byte_values_and_normal_half_ms_spacing(self):
        for payload in (bytes(range(128)),bytes(range(128,256))):
            with self.subTest(first=payload[0]):
                writes,packets,error=self.execute(payload,op=b'Y',budget=3060)
                self.assertIsNone(error)
                self.assertEqual(b''.join(data for _,data,_ in writes),payload)
                self.assertEqual(packets[1],b'\0\x80\0')
                for before,after in zip(writes,writes[1:]):
                    gap=.020 if before[1]==b'\xa5' else .0005
                    self.assertAlmostEqual(after[0]-before[0],gap)

    def test_console_frame_short_late_and_oversize_keep_prefix_and_close_only(self):
        payload=b'\xa5'*127+b'\0'
        for after in (b'C',b'R\0\1'):
            writes,packets,error=self.execute(payload,op=b'Y',budget=3060,short=23,after=after)
            self.assertEqual(len(writes),23)
            self.assertEqual(packets[1],b'\0\x16\1')
            self.assertEqual(error is None,after==b'C')
        writes,packets,error=self.execute(payload,op=b'Y',budget=1,write_seconds=.0028)
        self.assertIsNone(error)
        self.assertEqual(len(writes),1)
        self.assertEqual(packets[1],b'\0\1\1', 'late full first byte is not success')
        for data,budget in ((bytes(129),3060),(b'x',3061),(b'x',0)):
            with self.subTest(size=len(data),budget=budget):
                writes,_,error=self.execute(data,op=b'Y',budget=budget)
                self.assertEqual(writes,[])
                self.assertIsNotNone(error)

    def test_console_frame_wrapper_packet_receipt_validation_and_ipc_cap(self):
        payload=b'\xa5'*127+b'\0'
        for answer,fault in ((b'\0\x80\0',False),(b'\0\x16\1',True),(b'\0\x80\1',True)):
            peer=c.WindowsSerial.__new__(c.WindowsSerial)
            sent=[]
            peer._exchange=lambda request,*,deadline,admission_deadline:sent.append((request,deadline,admission_deadline)) or answer
            with patch.object(c.time,'monotonic',return_value=10):
                self.assertEqual(peer.write_console(payload,deadline=20),int.from_bytes(answer[:2],'big'))
            self.assertEqual(sent,[(b'Y\0\x80\x0b\xe0'+payload,15.04,12)])
            self.assertEqual(peer.wire_fault,fault)
        for answer in (b'',b'\0',b'\0\x80',b'\0\x81\0',b'\0\x80\2'):
            peer=c.WindowsSerial.__new__(c.WindowsSerial)
            peer._exchange=lambda request,**kw:answer
            peer._unknown=lambda message:setattr(peer,'close_error',message)
            with patch.object(c.time,'monotonic',return_value=10):
                with self.assertRaises(c.ConsoleError):peer.write_console(payload,deadline=20)
            self.assertEqual(peer.close_error,'invalid console frame acknowledgement')
        peer=c.WindowsSerial.__new__(c.WindowsSerial)
        for data in (b'',bytes(129),bytearray(b'x')):
            with self.assertRaises(ValueError):peer.write_console(data,deadline=20)
        with patch.object(c.time,'monotonic',return_value=10):
            with self.assertRaises(c.ConsoleError):peer.write_console(b'x',deadline=10)
        peer.closed=False;peer.wire_fault=False
        pipe=types.SimpleNamespace(fileno=lambda:11)
        peer.process=types.SimpleNamespace(stdin=pipe)
        deadlines=[]
        peer._packet=lambda deadline:deadlines.append(deadline) or b'ok'
        with patch.object(c.time,'monotonic',return_value=10),\
             patch.object(c.select,'select',return_value=([],[pipe],[])),\
             patch.object(c.os,'write',side_effect=lambda fd,data:len(data)):
            self.assertEqual(peer._exchange(b'Y\0\1\0\1x',deadline=20),b'ok')
            self.assertEqual(peer._exchange(b'X\0\1\0\1x',deadline=20),b'ok')
        self.assertAlmostEqual(deadlines[0],15.06)
        self.assertEqual(deadlines[1],12)

    def test_console_wrapper_does_not_admit_without_wire_and_reply_authority(self):
        peer=c.WindowsSerial.__new__(c.WindowsSerial)
        peer._exchange=lambda *a, **kw:self.fail('no native request admitted')
        with patch.object(c.time,'monotonic',return_value=10):
            with self.assertRaisesRegex(c.ConsoleError,'lacks authority'):
                peer.write_console(b'abc',deadline=12.44)
        self.assertFalse(getattr(peer,'wire_fault',False))

    def test_console_wrapper_accepts_normal_call_overhead_inside_dispatch_margin(self):
        peer=c.WindowsSerial.__new__(c.WindowsSerial)
        seen=[]
        peer._exchange=lambda request,**kw:seen.append((request,kw)) or b'\0\3\0'
        with patch.object(c.time,'monotonic',side_effect=[10.001,10.002]):
            self.assertEqual(peer.write_console(b'abc',deadline=12.5),3)
        self.assertEqual(seen,[(b'Y\0\3\1\xf4abc',
                                {'deadline':12.5,'admission_deadline':12.0})])

    def test_console_pipe_admission_cannot_consume_native_wire_reservation(self):
        peer=c.WindowsSerial.__new__(c.WindowsSerial)
        peer.closed=False;peer.wire_fault=False
        pipe=types.SimpleNamespace(fileno=lambda:11)
        peer.process=types.SimpleNamespace(stdin=pipe)
        reasons=[]
        peer._unknown=lambda reason:reasons.append(reason)
        clock=types.SimpleNamespace(now=0)
        def select_late(*args):
            clock.now=2.01
            return ([],[pipe],[])
        with patch.object(c.time,'monotonic',side_effect=lambda:clock.now),\
             patch.object(c.select,'select',side_effect=select_late),\
             patch.object(c.os,'write',side_effect=AssertionError('late native dispatch')):
            with self.assertRaisesRegex(c.ConsoleError,'admission deadline'):
                peer._exchange(b'Y\0\1\0\x01x',deadline=4.5,admission_deadline=2)
        self.assertEqual(len(reasons),1)

    def test_native_full_count_past_wire_budget_remains_faulted(self):
        writes,packets,error=self.execute(b'x',op=b'Y',budget=1,write_seconds=.002)
        self.assertIsNone(error)
        self.assertEqual(len(writes),1)
        self.assertEqual(packets[1],b'\0\1\1')


if __name__=='__main__':unittest.main()
