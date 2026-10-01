"""Host PTY receiver and deterministic authority checks; never UART/guest proof."""
import hashlib
import os
from pathlib import Path
import pty
import select
import signal
import subprocess
import tempfile
import termios
import time
import unittest
from src.nand2linux.tools import n2l_bootstrap_receiver as b

NONCE='85ca002a'


class ReceiverPTYTests(unittest.TestCase):
    def start(self,data=b'hello'*30,*,digest=None,occupied=False,prefix='',shell='/bin/bash'):
        root=Path('workdir/receiver-tests');root.mkdir(parents=True,exist_ok=True)
        temp=tempfile.TemporaryDirectory(dir=root);self.addCleanup(temp.cleanup)
        directory=Path(temp.name).resolve();guest=directory/'result'
        if occupied:guest.write_bytes(b'old')
        digest=digest or hashlib.sha256(data).hexdigest()
        script=directory/'receiver.sh';script.write_bytes(prefix.encode()+b.script(data,digest,str(guest)))
        master,slave=pty.openpty();before=termios.tcgetattr(slave)
        proc=subprocess.Popen([shell,str(script),NONCE],stdin=slave,stdout=slave,stderr=slave,start_new_session=True)
        def cleanup():
            if proc.poll() is None:proc.kill()
            proc.wait(timeout=2);os.close(master);os.close(slave)
        self.addCleanup(cleanup)
        return proc,master,slave,before,guest,data

    def until(self,master,token,timeout=3):
        out=b'';end=time.monotonic()+timeout
        while token not in out and time.monotonic()<end:
            if select.select([master],[],[],max(0,end-time.monotonic()))[0]:
                try:out+=os.read(master,4096)
                except OSError:break
        self.assertIn(token,out)
        return out

    def records(self,master,data):
        for i,payload in enumerate(b.chunks(data),1):
            os.write(master,f'{NONCE}:{i:04d}:{len(payload)}:{payload}\n'.encode())
            out=self.until(master,f'N2L{NONCE}:A:{i:04d}:{len(payload)}\r\n'.encode())
            self.assertNotIn(payload.encode(),out)

    def test_actual_script_publish_restore_and_no_execution(self):
        proc,m,s,original,guest,data=self.start(bytes(range(256))*3+b'tail')
        self.until(m,b':READY\r\n');self.assertFalse(termios.tcgetattr(s)[3]&termios.ECHO)
        self.records(m,data);os.write(m,f'{NONCE}:END\n'.encode())
        out=self.until(m,b':DONE:')
        proc.wait(timeout=3)
        self.assertEqual(proc.returncode,0);self.assertIn(b':RESTORED:0\r\n',out)
        self.assertEqual(guest.read_bytes(),data);self.assertEqual(guest.stat().st_mode&0o777,0o500)
        self.assertEqual(termios.tcgetattr(s),original)

    def test_signal_reaps_reader_before_terminal_restore(self):
        proc,m,s,original,guest,data=self.start(b'x'*768)
        self.until(m,b':READY\r\n')
        os.write(m,b'partial-without-newline')
        deadline=time.monotonic()+2
        children=[]
        while not children and time.monotonic()<deadline:
            children=[int(pid) for pid in subprocess.check_output(
                ['ps','-o','pid=','--ppid',str(proc.pid)],text=True).split()]
            if not children:time.sleep(.01)
        self.assertGreaterEqual(len(children),1)
        self.assertLessEqual(len(children),2)
        proc.send_signal(signal.SIGTERM)
        self.until(m,b':RESTORED:');proc.wait(timeout=3)
        self.assertNotEqual(proc.returncode,0);self.assertFalse(guest.exists())
        self.assertEqual(termios.tcgetattr(s),original)
        for pid in children:
            with self.assertRaises(ProcessLookupError):os.kill(pid,0)

    def test_bad_sequence_length_charset_and_nonce_restore_without_publish(self):
        for record in (f'{NONCE}:0002:512:'.ljust(530,'A'),
                       f'{NONCE}:0001:1:A'.ljust(530,'A'),
                       f'{NONCE}:0001:512:'+'!'*512,
                       'ffffffff:0001:512:'.ljust(530,'A'),
                       f'{NONCE}:0001:512:'+'A'*1088):
            with self.subTest(record=record[:25]):
                proc,m,s,original,guest,_=self.start(b'x'*1537)
                self.until(m,b':READY\r\n');os.write(m,(record+'\n').encode())
                out=self.until(m,b':RESTORED:');proc.wait(timeout=3)
                self.assertNotEqual(proc.returncode,0);self.assertFalse(guest.exists())
                self.assertNotIn(b':A:',out);self.assertEqual(termios.tcgetattr(s),original)

    def test_hash_failure_and_existing_destination_never_publish_over_old(self):
        for occupied in (False,True):
            proc,m,s,original,guest,data=self.start(occupied=occupied,digest=None if occupied else '0'*64)
            self.until(m,b':READY\r\n');self.records(m,data)
            os.write(m,f'{NONCE}:END\n'.encode());out=self.until(m,b':RESTORED:');proc.wait(timeout=3)
            self.assertNotEqual(proc.returncode,0);self.assertNotIn(b':DONE:',out)
            self.assertEqual(guest.read_bytes() if guest.exists() else None,b'old' if occupied else None)
            self.assertEqual(termios.tcgetattr(s),original)

    def test_read_timeout_and_signal_restore_without_success(self):
        for sig in (False,True):
            proc,m,s,original,guest,_=self.start()
            self.until(m,b':READY\r\n')
            if sig:proc.send_signal(signal.SIGTERM)
            else:os.write(m,b'partial-without-newline')
            out=self.until(m,b':RESTORED:',timeout=18);proc.wait(timeout=3)
            self.assertNotEqual(proc.returncode,0);self.assertNotIn(b':DONE:',out)
            self.assertFalse(guest.exists());self.assertEqual(termios.tcgetattr(s),original)

    def test_failed_restoration_never_publishes_or_claims_done(self):
        prefix='stty() { case "$1" in -g|icanon) command stty "$@";; *) return 1;; esac; }\n'
        proc,m,_,_,guest,data=self.start(prefix=prefix)
        self.until(m,b':READY\r\n');self.records(m,data);os.write(m,f'{NONCE}:END\n'.encode())
        proc.wait(timeout=3);self.assertNotEqual(proc.returncode,0);self.assertFalse(guest.exists())

    def test_eof_and_duplicate_sequence_fail_closed(self):
        for eof in (True,False):
            proc,m,s,original,guest,data=self.start(b'x'*1537)
            self.until(m,b':READY\r\n')
            if eof:os.write(m,b'\x04')
            else:
                payload=b.chunks(data)[0]
                line=f'{NONCE}:0001:{len(payload)}:{payload}\n'.encode()
                os.write(m,line);self.until(m,b':A:0001:512\r\n');os.write(m,line)
            out=self.until(m,b':RESTORED:',timeout=18);proc.wait(timeout=3)
            self.assertNotEqual(proc.returncode,0);self.assertNotIn(b':DONE:',out)
            self.assertFalse(guest.exists());self.assertEqual(termios.tcgetattr(s),original)


class ExchangeTests(unittest.TestCase):
    def test_chunk_boundaries_padding_and_receiver_lengths(self):
        import base64
        for size in (1,383,384,385,768,769):
            with self.subTest(size=size):
                data=bytes(i%256 for i in range(size));parts=b.chunks(data)
                self.assertEqual(len(parts),(size+383)//384)
                self.assertTrue(all(len(part)==512 and '=' not in part for part in parts[:-1]))
                self.assertEqual(len(parts[-1]),4*((((size-1)%384)+3)//3))
                self.assertEqual(base64.b64decode(''.join(parts),validate=True),data)
                script=b.script(data,hashlib.sha256(data).hexdigest(),'/tmp/test87/relay')
                self.assertIn(b' want=512\n',script)
                self.assertIn(f'[ "$i" -ne {len(parts)} ] || want={len(parts[-1])}'.encode(),script)
                self.assertIn(b'exec 3<&0',script)
                self.assertIn(b'head -c "$need" <&3',script)
                self.assertIn(b'got=$(wc -c <',script)
                self.assertIn(b'"$need" -le 1088',script)

    def test_piece_and_ack_timing_evidence_preserves_deadlines(self):
        s=self.session(b'x'*385)
        _,final_deadline=b.exchange(s,b'x'*385,'unused','unused',2700,b'\r\n',15)
        self.assertEqual(final_deadline,s.clock()+b.FINAL_SECONDS)
        writes=[fields for kind,fields in s.events if kind=='receiver-write']
        acks=[fields for kind,fields in s.events if kind=='receiver-ack']
        self.assertEqual(len(writes),7)  # five full-record pieces, tail, END
        self.assertEqual([a['encoded_bytes'] for a in acks],[512,4])
        for w in writes:
            self.assertEqual(w['count'],w['requested_bytes'])
            self.assertLessEqual(w['requested_bytes'],128)
            self.assertLess(w['started'],w['completed'])
            self.assertLess(w['completed'],w['deadline'])
            self.assertLessEqual(w['deadline']-w['started'],.5)
        for a in acks:
            self.assertEqual(a['deadline']-a['record_started'],7)
            self.assertLess(a['final_write_started'],a['received'])
            self.assertLess(a['received'],a['deadline'])

    def test_final_restore_done_required_and_fixed_setup_end(self):
        from src.nand2linux.tools import n2l_console as core
        from unittest.mock import patch
        data=b'x';digest=hashlib.sha256(data).hexdigest();guest='/tmp/test87/relay'
        commands,_,_=b.setup(core,data,digest,guest)
        for final in (b'bad',f'\nN2L{NONCE}:RESTORED:0\nN2L{NONCE}:DONE:1:{digest}\n'.encode()):
            s=self.session(data);answers=iter([v if not isinstance(v,int) else str(v).encode()+b'\n' for _,v in commands]+[final])
            s._command=lambda *a,**kw:next(answers)
            if final==b'bad':
                with self.assertRaisesRegex(RuntimeError,'restore/DONE'):b.run(s,core,data,digest,guest,{},2700)
            else:self.assertIn('not executed',b.run(s,core,data,digest,guest,{},2700)['provenance'])
        s=self.session(data);s.now=2700;s._command=lambda *a,**kw:self.fail('late setup')
        with self.assertRaisesRegex(RuntimeError,'whole deadline'):b.run(s,core,data,digest,guest,{},2700)

    def session(self,data,*,delay=0,stall_after_ack=False,wrong_ready=False):
        class Session:
            nonce=NONCE;now=0;_pending=b''
            def _guest_begin(self,*a,**kw):pass
            def _guest_complete(self,*a):pass
            def clock(self):return self.now
            def fault(self,text):raise RuntimeError(text)
            def _check_stop(self):pass
            def event(self,kind,**kw):
                self.events.append((kind,kw))
                if stall_after_ack and kind=='receiver-ack':self.now+=16
            def _read_until(self,token,deadline,cap):
                self.now+=delay
                if self.now>=deadline:self.fault('deadline')
                return b'bad' if wrong_ready else (b'\r\n'+token if token.endswith(b':READY\r\n') else token)
            def write_binary(self,part,*,deadline):
                self.writes.append(part);self.now+=.01;return len(part)
        import io
        s=Session();s.t=s;s.tx=io.BytesIO();s.writes=[];s.events=[]
        return s

    def test_full_size_transfer_records_and_bounded_writes(self):
        data=bytes(range(256))*457+bytes(172)
        self.assertEqual(len(data),117164)
        s=self.session(data);echo,end=b.exchange(s,data,'unused','unused',2700,b'\r\n',15)
        lines=b''.join(s.writes).splitlines()
        self.assertEqual(len(lines),len(b.chunks(data))+1)
        self.assertTrue(all(len(x)<=128 for x in s.writes))
        self.assertTrue(all(len(x)+1<=b.LINE_BYTES for x in lines))
        self.assertEqual(len(lines[0])+1,531)
        self.assertEqual(len(lines[0].split(b':',3)[3]),512)
        self.assertEqual(int(lines[-2].split(b':',3)[2]),len(b.chunks(data)[-1]))
        self.assertEqual(lines[-1],f'{NONCE}:END'.encode());self.assertLess(end,2700)
        import base64
        self.assertEqual(base64.b64decode(b''.join(x.split(b':',3)[3] for x in lines[:-1])),data)
        self.assertEqual(s.tx.getvalue(),b''.join(s.writes))

    def test_one_exact_kernel_notice_before_ack_preserves_transfer(self):
        data=b'x'*769;s=self.session(data);read=s._read_until
        def with_notice(token,deadline,cap):
            answer=read(token,deadline,cap)
            if b':A:0002:' in token:
                return b'[  471.151637] random: crng init done\r\n'+answer
            return answer
        s._read_until=with_notice
        b.exchange(s,data,'unused','unused',2700,b'\r\n',15)
        self.assertEqual([e for e in s.events if e[0]=='receiver-console-noise'],
                         [('receiver-console-noise',{'sequence':2,'notice':'crng-ready'})])
        self.assertTrue(b''.join(s.writes).endswith(f'{NONCE}:END\n'.encode()))

    def test_unknown_or_repeated_console_output_still_faults_without_end(self):
        data=b'x'*769
        for prefix in (b'[  471.151637] other notice\r\n',
                       b'[  471.151637] random: crng init done\r\n'*2,
                       b'[  471.151637] random: crng init done\n'):
            with self.subTest(prefix=prefix):
                s=self.session(data);read=s._read_until
                def with_noise(token,deadline,cap):
                    answer=read(token,deadline,cap)
                    return prefix+answer if b':A:0002:' in token else answer
                s._read_until=with_noise
                with self.assertRaisesRegex(RuntimeError,'ACK mismatch'):
                    b.exchange(s,data,'unused','unused',2700,b'\r\n',15)
                self.assertNotIn(f'{NONCE}:END\n'.encode(),b''.join(s.writes))

    def test_no_writes_after_stalled_ack_or_bad_startup(self):
        data=b'x'*1537
        for kwargs in ({'delay':8},{'stall_after_ack':True},{'wrong_ready':True}):
            s=self.session(data,**kwargs)
            with self.assertRaises(RuntimeError):b.exchange(s,data,'unused','unused',2700,b'\r\n',15)
            self.assertNotIn(f'{NONCE}:END\n'.encode(),b''.join(s.writes))
            self.assertLessEqual(len(s.writes),5)

    def test_mid_record_stalls_never_write_later_piece_or_end(self):
        data=b'x'*1537
        for cut in range(1,5):
            with self.subTest(after_piece=cut):
                s=self.session(data)
                def stop():
                    if len(s.writes)==cut:s.now=16
                s._check_stop=stop
                with self.assertRaisesRegex(RuntimeError,'deadline before write'):
                    b.exchange(s,data,'unused','unused',2700,b'\r\n',15)
                self.assertEqual(len(s.writes),cut)
                self.assertNotIn(b'\n',b''.join(s.writes))
                self.assertEqual(s.tx.getvalue(),b''.join(s.writes))

    def test_staging_keeps_small_echo_checked_commands(self):
        from src.nand2linux.tools import n2l_console as core
        data=b'x'*1537
        commands,_,_=b.setup(core,data,hashlib.sha256(data).hexdigest(),'/tmp/test87/relay')
        self.assertTrue(all(len(command)<1024 for command,_ in commands))
        staged=[command for command,_ in commands if command.startswith("printf '%s'")]
        self.assertTrue(staged)
        self.assertTrue(all(len(command.split("'")[3])<=128 for command in staged))

    def test_slow_record_uses_pre_newline_anchor_not_record_start(self):
        data=b'x'*1537
        s=self.session(data);bounds=[]
        def write(part,*,deadline):
            bounds.append((s.now,deadline));s.writes.append(part)
            s.now+=.35
            return len(part)
        def read(token,deadline,cap):
            if token.endswith(b':READY\r\n'):return b'\r\n'+token
            s.now+=4.55
            self.assertLess(s.now,deadline)
            return token
        s.write_binary=write;s._read_until=read
        b.exchange(s,data,'unused','unused',2700,b'\r\n',15)
        self.assertAlmostEqual(bounds[5][0],6.3)
        self.assertAlmostEqual(bounds[9][1],8.2)
        self.assertTrue(b''.join(s.writes).endswith(f'{NONCE}:END\n'.encode()))

    def test_late_ack_after_final_write_cannot_authorize_next_record(self):
        data=b'x'*1537;s=self.session(data)
        def read(token,deadline,cap):
            if token.endswith(b':READY\r\n'):return b'\r\n'+token
            s.now=deadline+.01
            return token  # even a transport returning a stale exact ACK fails
        s._read_until=read
        with self.assertRaisesRegex(RuntimeError,'late ACK'):
            b.exchange(s,data,'unused','unused',2700,b'\r\n',15)
        self.assertEqual(len(s.writes),5)
        self.assertEqual(s.tx.getvalue().count(b'\n'),1)

    def test_partial_final_piece_never_reads_ack_or_sends_next_record(self):
        data=b'x'*1537;s=self.session(data)
        original=s.write_binary
        def write(part,*,deadline):
            if part.endswith(b'\n'):
                s.writes.append(part[:-1]);return len(part)-1
            return original(part,deadline=deadline)
        def read(token,deadline,cap):
            self.assertTrue(token.endswith(b':READY\r\n'))
            return b'\r\n'+token
        s.write_binary=write;s._read_until=read
        with self.assertRaisesRegex(RuntimeError,'short/late'):
            b.exchange(s,data,'unused','unused',2700,b'\r\n',15)
        self.assertEqual(len(s.writes),5)
        self.assertNotIn(b'\n',s.tx.getvalue())
        self.assertEqual(s.tx.getvalue(),b''.join(s.writes))

    def test_late_final_piece_never_reads_ack_or_sends_next_record(self):
        data=b'x'*1537;s=self.session(data)
        original=s.write_binary
        def write(part,*,deadline):
            count=original(part,deadline=deadline)
            if part.endswith(b'\n'):s.now=deadline+.01
            return count
        def read(token,deadline,cap):
            self.assertTrue(token.endswith(b':READY\r\n'))
            return b'\r\n'+token
        s.write_binary=write;s._read_until=read
        with self.assertRaisesRegex(RuntimeError,'short/late'):
            b.exchange(s,data,'unused','unused',2700,b'\r\n',15)
        self.assertEqual(len(s.writes),5)
        self.assertEqual(s.tx.getvalue().count(b'\n'),1)
