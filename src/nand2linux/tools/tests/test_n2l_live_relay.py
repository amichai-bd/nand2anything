"""Execute ONLY explicitly supplied HOST_TEST relay, with PTYs/pipes/file memory.

No serial devices or actual memory paths. Target ELF is never launched here.
"""
import fcntl
import os
import pty
import select
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path

from src.nand2linux.tools import n2l_live as w


class RelayPeer(unittest.TestCase):
    version = 1
    ready_data = b''
    binary_env = 'N2L_LIVE_HOST_ELF'

    def frame(self, kind, seq=0, **kwargs):
        return w.Frame(kind, 1, seq, version=self.version, **kwargs)

    def setUp(self):
        self.files=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[4]/'workdir')
        self.addCleanup(self.files.cleanup)
        self.master,self.slave=pty.openpty()
        self.uart_r,self.uart_w=os.pipe();self.vga_r,self.vga_w=os.pipe()
        self.memory=tempfile.TemporaryFile(dir=self.files.name)
        self.memory.write(b' '*2400+b'\0'*(4096-2400));self.memory.flush()
        self.saved=termios.tcgetattr(self.slave)
        self.flags=fcntl.fcntl(self.slave,fcntl.F_GETFL)
        self.log=open(Path(self.files.name)/'stderr','w+b')
        env=dict(os.environ,N2L_TEST_UART_FD=str(self.uart_w),N2L_TEST_VGA_FD=str(self.vga_w),
                 N2L_TEST_MEMORY_FD=str(self.memory.fileno()),ASAN_OPTIONS='detect_leaks=0')
        self.proc=subprocess.Popen([os.environ[self.binary_env],'0000000000000001'],
            stdin=self.slave,stdout=self.log,stderr=self.log,env=env,
            pass_fds=(self.uart_w,self.vga_w,self.memory.fileno()))
        self.addCleanup(self.close)
        self.decoder=w.Decoder(1,version=self.version);self.frames=[]
        self.video=w.VideoReceiver(1,version=self.version);self.lease=0
        self.assertEqual(self.until(w.READY),self.frame(w.READY,total=len(self.ready_data),data=self.ready_data))

    def close(self):
        if self.proc.poll() is None:
            try:
                self.send(self.frame(w.STOP));self.proc.wait(timeout=8)
            except (OSError,subprocess.TimeoutExpired):
                self.proc.kill();self.proc.wait(timeout=2)
        for fd in (self.master,self.slave,self.uart_r,self.uart_w,self.vga_r,self.vga_w):os.close(fd)
        self.memory.close();self.log.close()

    def send(self,frame):
        data=frame.encode();self.assertEqual(os.write(self.master,data),len(data))

    def renew(self):
        self.lease+=1;self.send(self.frame(w.LEASE,self.lease));self.until(w.LEASE_ACK)

    def until(self,kind,seconds=3):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            while self.frames:
                frame=self.frames.pop(0)
                self.assertIsNotNone(frame,'unexpected unframed/CRC data')
                if frame.kind==kind:return frame
                if frame.kind in (w.FULL,w.DELTA):
                    ack=self.video.accept(frame)
                    if ack:self.send(ack)
            if select.select([self.uart_r],[],[],max(0,end-time.monotonic()))[0]:
                self.frames.extend(self.decoder.feed(os.read(self.uart_r,256)))
        self.log.seek(0)
        self.fail(f'timeout for {kind}; rc={self.proc.poll()} stderr={self.log.read()!r}')

    def stop(self,expected=0):
        self.send(self.frame(w.STOP))
        # Do not use until(): no video ACK is permitted after final STOP.
        end=time.monotonic()+8
        while time.monotonic()<end:
            while self.frames:
                frame=self.frames.pop(0)
                if frame and frame.kind==w.END:
                    self.assertEqual(frame.data,bytes([expected]))
                    self.assertEqual(self.proc.wait(timeout=2),expected)
                    self.assertEqual(termios.tcgetattr(self.slave),self.saved)
                    self.assertEqual(fcntl.fcntl(self.slave,fcntl.F_GETFL),self.flags)
                    self.log.seek(0);self.assertEqual(self.log.read(),b'')
                    return
            if select.select([self.uart_r],[],[],.1)[0]:
                self.frames.extend(self.decoder.feed(os.read(self.uart_r,256)))
        self.fail('missing END')

@unittest.skipUnless(os.environ.get('N2L_LIVE_HOST_ELF'), 'explicit fake host binary required')
class RelayTests(RelayPeer):
    def test_ready_waits_for_lease_keys_vga_and_restore(self):
        self.assertFalse(select.select([self.uart_r],[],[],.05)[0])
        self.renew()
        command=b"printf 'LIVE_OK\\n'\n"
        self.send(w.Frame(w.INPUT,1,1,total=len(command),data=command))
        self.until(w.INPUT_ACK)
        end=time.monotonic()+2;output=b''
        while b'LIVE_OK\r\n' not in output and time.monotonic()<end:
            if select.select([self.vga_r],[],[],.05)[0]:output+=os.read(self.vga_r,4096)
        self.assertIn(b'LIVE_OK\r\n',output)
        # Child output is not synthesized into memory; fixture remains actual sampled truth.
        self.renew();self.assertEqual(self.decoder.errors,0)
        self.stop()

    def test_child_shell_exit_is_orderly_handshake(self):
        self.renew();self.send(w.Frame(w.INPUT,1,1,total=5,data=b'exit\n'))
        self.until(w.INPUT_ACK);self.until(w.CHILD_EXIT);self.stop()

    def test_cobs_overflow_probe_asan_and_fault_restore(self):
        self.renew()
        # Code221 copies220 bytes then a next code forces inserted zero at index220.
        bad=bytes([221])+b'x'*220+b'\x01\0'
        os.write(self.master,bad)
        time.sleep(.05)
        self.stop(expected=1)

    def test_wrong_sequence_quarantines_without_replaying(self):
        self.renew();self.send(w.Frame(w.INPUT,1,2,total=1,data=b'x'))
        time.sleep(.05);self.stop(expected=1)

    def test_actual_full_then_changed_memory_delta(self):
        self.renew()
        def image(expected):
            end=time.monotonic()+2
            while self.video.base!=expected and time.monotonic()<end:
                while self.frames:
                    frame=self.frames.pop(0)
                    self.assertIsNotNone(frame)
                    if frame.kind in (w.FULL,w.DELTA):
                        ack=self.video.accept(frame)
                        if ack:self.send(ack)
                if select.select([self.uart_r],[],[],.02)[0]:
                    self.frames.extend(self.decoder.feed(os.read(self.uart_r,256)))
            self.assertEqual(self.video.base,expected)
        image(b' '*2400)
        seq=self.video.seq
        self.memory.seek(2395);self.memory.write(b'REAL\xdb');self.memory.flush()
        image(b' '*2395+b'REAL\xdb')
        self.assertGreater(self.video.seq,seq)
        self.stop()

    def test_slow_host_drain_keeps_actual_c_image_until_ack(self):
        self.renew()
        deadline=time.monotonic()+7
        next_lease=time.monotonic()+.75
        completed=False
        # Small reads model queued transport data, not physical UART throughput.
        while time.monotonic()<deadline and not completed:
            while self.frames:
                frame=self.frames.pop(0)
                self.assertIsNotNone(frame)
                if frame.kind in (w.FULL,w.DELTA):
                    self.assertEqual(frame.seq,1,'C peer replaced the image before slow host ACK')
                    ack=self.video.accept(frame)
                    if ack:
                        self.send(ack);completed=True
                else:
                    self.assertEqual(frame.kind,w.LEASE_ACK)
            if completed:break
            if time.monotonic()>=next_lease:
                self.lease+=1;self.send(w.Frame(w.LEASE,1,self.lease))
                next_lease=time.monotonic()+.75
            time.sleep(.075)
            if select.select([self.uart_r],[],[],0)[0]:
                self.frames.extend(self.decoder.feed(os.read(self.uart_r,64)))
        self.assertTrue(completed)
        self.assertEqual(self.video.base,b' '*2400)
        # Lease ACK after video ACK exposes an unhealthy guest, rather than only
        # proving that an old queued complete image could still be reconstructed.
        self.lease+=1;self.send(w.Frame(w.LEASE,1,self.lease))
        lease_seen=False;deadline=time.monotonic()+2
        while time.monotonic()<deadline and not lease_seen:
            while self.frames:
                frame=self.frames.pop(0)
                self.assertIsNotNone(frame)
                self.assertEqual(frame.kind,w.LEASE_ACK,'unchanged image was retransmitted before ACK')
                if frame.seq==self.lease:lease_seen=True
            if not lease_seen and select.select([self.uart_r],[],[],.02)[0]:
                self.frames.extend(self.decoder.feed(os.read(self.uart_r,256)))
        self.assertTrue(lease_seen)
        self.stop()

    def test_ctrl_c_reaches_child_app_then_shell_continues(self):
        self.renew()
        for seq,data in enumerate((b'sleep 10\n',b'\x03',b"printf 'AFTER_INT\\n'\n"),1):
            self.send(w.Frame(w.INPUT,1,seq,total=len(data),data=data));self.until(w.INPUT_ACK)
            if seq==1:time.sleep(.05)
        end=time.monotonic()+2;output=b''
        while b'AFTER_INT\r\n' not in output and time.monotonic()<end:
            if select.select([self.vga_r],[],[],.02)[0]:output+=os.read(self.vga_r,4096)
        self.assertIn(b'AFTER_INT\r\n',output)
        self.stop()


if __name__=='__main__':unittest.main()
