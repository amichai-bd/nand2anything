"""Actual HOST_TEST guardian with real PTY child; no FPGA/device claims."""
import os
import hashlib
import io
import select
import time
import unittest

from src.nand2linux.tools import n2l_live as live
from src.nand2linux.tools import n2l_workbench_child_wire as child
from src.nand2linux.tools import n2l_workbench_wire as files
from src.nand2linux.tools.n2l_workbench_channel import DELETE_READY as READY
from src.nand2linux.tools.n2l_workbench_remote import HOST_FRAGMENT
from src.nand2linux.tools.n2l_workbench_session import WorkbenchControls, WorkbenchPump
from src.nand2linux.tools.tests import test_n2l_live_relay as peers


@unittest.skipUnless(os.environ.get('N2L_WORKBENCH_HOST_ELF'), 'explicit fake host workbench required')
class WorkbenchRelayTests(peers.RelayPeer):
    version = 2
    ready_data = READY
    binary_env = 'N2L_WORKBENCH_HOST_ELF'

    def file_request(self, job, request):
        self.file_id += 1
        self.send(request.frame(1, job, self.file_id))
        event = files.Event.parse(self.until(live.FILE_EVENT), 1, job, self.file_id)
        self.assertEqual((event.outcome, event.error), (1, 0))
        self.send(files.acknowledge(1, job, self.file_id, event.generation))
        return event

    def test_upload_publish_and_read_identical_bytes(self):
        self.file_id = 0
        self.renew()
        path = os.fsencode(self.files.name + '/hello') + b'\0'
        data = b'hello from the real file worker\n'
        digest = hashlib.sha256(data).digest()
        self.file_request(1, files.Request(files.Operation.BEGIN,
            data=files.Begin(1, len(path), len(data), sha256=digest).encode()))
        self.file_request(1, files.Request(files.Operation.PATH, data=path))
        self.file_request(1, files.Request(files.Operation.COMMIT))
        self.file_request(1, files.Request(files.Operation.CHUNK, 0, 0, data))
        self.file_request(1, files.Request(files.Operation.SEAL))
        self.file_request(1, files.Request(files.Operation.MODE, data=(0o700).to_bytes(4, 'big')))
        self.file_request(1, files.Request(files.Operation.PUBLISH))
        self.renew()
        self.file_request(2, files.Request(files.Operation.BEGIN,
            data=files.Begin(2, len(path), len(data)).encode()))
        self.file_request(2, files.Request(files.Operation.PATH, data=path))
        self.file_request(2, files.Request(files.Operation.COMMIT))
        event = self.file_request(2, files.Request(files.Operation.NEXT))
        self.assertEqual(event.data, data)
        event = self.file_request(2, files.Request(files.Operation.NEXT, 1, len(data)))
        self.assertEqual((event.count, event.data), (0, digest))
        self.stop()

    def request(self, request, expected):
        self.request_id += 1
        self.send(request.frame(1, 1, self.request_id))
        frame = self.until(live.CHILD_EVENT)
        event = child.Event.parse(frame, 1, 1, self.request_id)
        self.assertIn(event.state, expected)
        self.send(child.acknowledge(1, 1, self.request_id, event.generation))
        return event

    def test_idle_reserve_run_real_output_exit_and_stop(self):
        self.request_id = 0
        self.renew()
        self.assertFalse(select.select([self.vga_r], [], [], .02)[0])
        descriptor = child.Descriptor((b'/bin/printf', b'WORKBENCH_OK\n'), b'/tmp').encode()
        self.request(child.Request(child.Operation.BEGIN, data=len(descriptor).to_bytes(4, 'big')),
                     (child.State.PREPARING,))
        self.request(child.Request(child.Operation.DATA, 1, 0, descriptor), (child.State.PREPARING,))
        self.request(child.Request(child.Operation.COMMIT), (child.State.RESERVED,))
        self.assertFalse(select.select([self.vga_r], [], [], .02)[0])
        event = self.request(child.Request(child.Operation.RUN), (child.State.RUNNING, child.State.EXITED))
        if event.state == child.State.RUNNING:
            frame = self.until(live.CHILD_EVENT)
            event = child.Event.parse(frame, 1, 1, self.request_id)
            self.assertEqual(event.state, child.State.EXITED)
            self.send(child.acknowledge(1, 1, self.request_id, event.generation))
        self.assertEqual((event.code, event.signal), (0, 0))
        self.assertTrue(select.select([self.vga_r], [], [], 1)[0])
        self.assertEqual(os.read(self.vga_r, 4096), b'WORKBENCH_OK\r\n')
        # VGA output sink and sampled text memory are distinct truths.
        self.assertEqual(self.memory.read(0), b'')
        self.memory.seek(0)
        self.assertEqual(self.memory.read(2400), b' ' * 2400)
        self.stop()

    def test_reservation_input_ack_and_wrong_reservation_quarantine(self):
        self.request_id = 0
        self.renew()
        descriptor = child.Descriptor((b'/bin/cat',), b'/tmp').encode()
        self.request(child.Request(child.Operation.BEGIN, data=len(descriptor).to_bytes(4, 'big')),
                     (child.State.PREPARING,))
        self.request(child.Request(child.Operation.DATA, 1, 0, descriptor), (child.State.PREPARING,))
        self.request(child.Request(child.Operation.COMMIT), (child.State.RESERVED,))
        self.request(child.Request(child.Operation.RUN), (child.State.RUNNING,))
        self.send(self.frame(live.INPUT, 1, base=1, total=2, data=b'x\n'))
        self.assertEqual(self.until(live.INPUT_ACK),
                         self.frame(live.INPUT_ACK, 1, base=1, total=2, data=b'\0\2'))
        self.send(self.frame(live.INPUT, 2, base=2, total=1, data=b'z'))
        time.sleep(.03)
        self.stop(expected=1)

    def test_real_host_pump_upload_run_exit_on_one_stream(self):
        peer = self
        class Session:
            def __init__(self):
                self.t=self; self.rx=io.BytesIO(); self.tx=io.BytesIO(); self._pending=b''
                self.end=time.monotonic()+20
            clock=staticmethod(time.monotonic)
            sleep=staticmethod(time.sleep)
            def _check_stop(self):
                if time.monotonic()>=self.end:raise RuntimeError('host integration deadline')
            def fault(self, message):raise RuntimeError(message)
            def event(self, *args, **kwargs):pass
            def read_binary(self, size, *, deadline):
                if select.select([peer.uart_r],[],[],.01)[0]:return os.read(peer.uart_r,size)
                return b''
            def write_binary(self, data, *, deadline):return os.write(peer.master,data)
        data=b'#!/bin/sh\nprintf "PUMP_OK\\n"\n'
        path=os.fsencode(self.files.name+'/pump-script-'+('x'*64))
        path_wire=path+b'\0'
        self.assertGreater(len(path_wire),HOST_FRAGMENT)
        digest=hashlib.sha256(data).digest()
        descriptor=child.Descriptor((path,),os.fsencode(self.files.name)).encode()
        steps=iter([
            ('file',files.Request(files.Operation.BEGIN,data=files.Begin(1,len(path)+1,len(data),sha256=digest).encode())),
            *(('file',files.Request(files.Operation.PATH,offset=at,
                                   data=path_wire[at:at+HOST_FRAGMENT]))
              for at in range(0,len(path_wire),HOST_FRAGMENT)),
            ('file',files.Request(files.Operation.COMMIT)),
            ('file',files.Request(files.Operation.CHUNK,0,0,data)),
            ('file',files.Request(files.Operation.SEAL)),
            ('file',files.Request(files.Operation.MODE,data=(0o700).to_bytes(4,'big'))),
            ('file',files.Request(files.Operation.PUBLISH)),
            ('child',child.Request(child.Operation.BEGIN,data=len(descriptor).to_bytes(4,'big'))),
            *(('child',child.Request(child.Operation.DATA,index+1,offset,
                                    descriptor[offset:offset+HOST_FRAGMENT]))
              for index,offset in enumerate(range(0,len(descriptor),HOST_FRAGMENT))),
            ('child',child.Request(child.Operation.COMMIT)),
            ('child',child.Request(child.Operation.RUN)),
        ])
        controls=WorkbenchControls(); events=[]; pending=None
        def advance():
            nonlocal pending
            item=next(steps,None)
            if item:
                pending=item
                (controls.submit_file if item[0]=='file' else controls.submit_child)(1,item[1])
        def publish(kind,value):
            events.append((kind,value))
            if kind=='file-complete':
                self.assertEqual(pending[0],'file')
                request=pending[1]
                if request.operation==files.Operation.PATH:
                    self.assertEqual(value.offset,request.offset+len(request.data))
                self.assertEqual(value.outcome,1);advance()
            elif kind=='child-complete':
                if value.state==child.State.EXITED:
                    self.assertEqual(value.code,0);controls.exit.set()
                else:advance()
        pump=WorkbenchPump(Session(),1,controls,publish)
        pump.accept_ready(self.frame(live.READY,total=len(READY),data=READY))
        advance();pump.run()
        self.assertEqual(self.proc.wait(timeout=2),0)
        self.assertIn(b'PUMP_OK\r\n',os.read(self.vga_r,4096))
        self.assertTrue(any(kind=='grid' and value==b' '*2400 for kind,value in events))
        path_fragments=(len(path_wire)+HOST_FRAGMENT-1)//HOST_FRAGMENT
        self.assertEqual(sum(kind=='file-complete' for kind,_ in events),6+path_fragments)


if __name__ == '__main__':
    unittest.main()
