"""Pure source checks + opt-in actual host wrapper/PTY tests. No device access."""
import os
import hashlib
from pathlib import Path
import re
import select
import shlex
import signal
import subprocess
import tempfile
import termios
import time
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONSOLE = ROOT/'src/nand2linux/sw/linux/buildroot/package/n2l-console/src'


class SourceContract(unittest.TestCase):
    def test_relay_admits_only_selected_uart_bauds(self):
        from src.nand2linux.tools import n2l_live
        with tempfile.TemporaryDirectory(dir=ROOT/'workdir') as directory:
            output=Path(directory)
            (output/'wire.h').write_text(n2l_live.c_definitions())
            command=['cc','-std=c11','-O2','-Wall','-Wextra','-Werror',
                     '-I'+str(output),
                     'src/nand2linux/tools/tests/console_relay_local.c',
                     'src/nand2linux/sw/linux/buildroot/package/n2l-console/src/input.c',
                     '-o',str(output/'relay-local'),'-lutil']
            built=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=15)
            self.assertEqual((built.returncode,built.stdout,built.stderr),(0,'',''))
            tested=subprocess.run([str(output/'relay-local')],cwd=ROOT,
                                  capture_output=True,text=True,timeout=5)
            self.assertEqual((tested.returncode,tested.stdout,tested.stderr),(0,'',''))

    def test_chunk_matches_existing_wire_and_no_decoder(self):
        from src.nand2linux.tools.n2l_live import INPUT_CHUNK
        source=(CONSOLE/'input.h').read_text()
        self.assertEqual(int(re.search(r'#define CI_CHUNK (\d+)',source)[1]),INPUT_CHUNK)
        wrapper=(CONSOLE/'console.c').read_text()
        self.assertNotIn('/dev/input/',wrapper)
        self.assertNotIn('TIOCSTI',wrapper)
        self.assertIn('SO_PEERPIDFD',wrapper)
        self.assertIn('mkdir(directory,0700)<0)goto done',wrapper)
        self.assertIn('group!=c->boot||getpgid(c->boot)!=c->boot',wrapper)
        self.assertIn('#if defined(__riscv) && __riscv_xlen == 32',wrapper)
        self.assertIn('#define SYS_close_range 436',wrapper)
        relay=(ROOT/'src/nand2linux/sw/live/relay.c').read_text()
        self.assertLess(relay.index('encode(V_END,'),relay.index('ci_release(&local_input)'))

    def test_recipe_has_exactly_one_boot_shell_owner(self):
        recipe=ROOT/'src/nand2linux/sw/linux/buildroot'
        inittab=(recipe/'rootfs_overlay/etc/inittab').read_text()
        active=[line for line in inittab.splitlines() if line and not line.startswith('#')]
        terminals=[line for line in active if line.startswith('tty')]
        self.assertEqual(terminals,['ttyS0::once:/usr/bin/n2l-console'])
        self.assertNotIn('||',inittab)
        self.assertIn('BR2_PACKAGE_N2L_CONSOLE=y',(recipe/'configs/nand2linux_defconfig').read_text())

    def test_kernel_local_ipc_and_terminal_prerequisites_are_pinned(self):
        from src.nand2linux.tools import linux_software as sw
        recipe=sw.RECIPE/'linux.config';values=sw.config_values(recipe)
        for name in ('NET','UNIX','TTY','PROC_FS','VT','CONSOLE_TRANSLATIONS',
                     'VT_CONSOLE','UNIX98_PTYS','DEVTMPFS','N2L_VGA_CONSOLE'):
            self.assertEqual(values['CONFIG_'+name],'y',name)
        for name in ('INET','IPV6','PACKET','NETDEVICES','NETFILTER','UNIX_DIAG','BPF_SYSCALL'):
            self.assertEqual(values['CONFIG_'+name],'n',name)
        with tempfile.TemporaryDirectory(dir=ROOT/'workdir') as directory:
            resolved=Path(directory)/'linux.config'
            for name in ('NET','UNIX','TTY','PROC_FS','VT'):
                resolved.write_text(recipe.read_text()+f'\n# CONFIG_{name} is not set\n')
                with self.assertRaisesRegex(ValueError,'configuration mismatch'):
                    sw.validate_configuration(recipe,resolved)


@unittest.skipUnless(os.environ.get('N2L_CONSOLE_HOST_ELF') and os.environ.get('N2L_CONSOLE_PEER_ELF'), 'explicit separately compiled host-only pair required')
class ActualHostPTY(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='n2l-console-')
        self.root=Path(self.temp.name)
        self.uart,self.uart_slave=os.openpty();self.vt,self.vt_slave=os.openpty()
        self.display_r,self.display_w=os.pipe()
        self.active_r,self.active_w=os.pipe2(os.O_NONBLOCK)
        self.before=termios.tcgetattr(self.vt_slave)
        self.output=bytearray();self.display=bytearray()
        self.proc=None
        self.owned={}

    def observe_owned(self):
        if self.proc is None:return
        table={}
        for p in Path('/proc').iterdir():
            if not p.name.isdigit():continue
            try:
                f=(p/'stat').read_text().rsplit(')',1)[1].split()
                table[int(p.name)]=(int(f[1]),int(f[2]),f[19])
            except (OSError,IndexError):continue
        parents={self.proc.pid}|set(self.owned)
        while True:
            added={pid for pid,info in table.items() if info[0] in parents}-parents
            if not added:break
            parents|=added
        for pid in parents:
            if pid in table:self.owned.setdefault(pid,table[pid])

    def start(self):
        self.proc=subprocess.Popen([os.environ['N2L_CONSOLE_HOST_ELF'],str(self.root/'owner'),str(self.root/'owner/input.sock'),str(self.vt_slave),str(self.display_w),'/bin/sh','-i'],
            stdin=self.uart_slave,stdout=self.uart_slave,stderr=self.uart_slave,
            pass_fds=(self.vt_slave,self.display_w,self.active_r),start_new_session=True,
            env={**os.environ,'PS1':'TEST> ','N2L_TEST_ACTIVE_FD':str(self.active_r)})
        self.until(b'TEST> ')

    def until(self,needle,timeout=2):
        return self.until_match(lambda data:needle in data,timeout)

    def until_match(self,predicate,timeout=2):
        end=time.monotonic()+timeout
        while not predicate(self.output):
            self.observe_owned()
            remaining=end-time.monotonic();self.assertGreater(remaining,0,bytes(self.output))
            for fd in select.select([self.uart,self.display_r],[],[],min(.05,remaining))[0]:
                data=os.read(fd,4096)
                (self.output if fd==self.uart else self.display).extend(data)
        return bytes(self.output)

    def tearDown(self):
        # Exact subprocess group only. Wrapper child owns a different session;
        # tests exit it normally; abnormal cases retain diagnostic/fail rather
        # than pattern killing host processes.
        if self.proc is not None:
            self.observe_owned()
            if self.proc.poll() is None:
                os.write(self.uart,b'exit\n')
                try:self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    for pid,(_,group,start) in self.owned.items():
                        try:
                            f=(Path('/proc')/str(pid)/'stat').read_text().rsplit(')',1)[1].split()
                            if f[19]==start and group==int(f[2]) and group!=os.getpgrp():os.killpg(group,signal.SIGKILL)
                        except (OSError,IndexError):pass
                    self.proc.wait(timeout=2)
            self.assertIsNotNone(self.proc.returncode)
        for fd in (self.uart,self.uart_slave,self.vt,self.vt_slave,self.display_r,self.display_w,self.active_r,self.active_w):os.close(fd)
        self.temp.cleanup()

    def test_same_boot_before_and_after_real_inner_pty(self):
        self.start()
        os.write(self.uart,b"printf 'BOOT_A[%s]\\n' $$\n")
        self.until(b'BOOT_A[')
        # Match an actual expanded PID, never the echoed command's %s.
        self.until_match(lambda b:re.search(rb'BOOT_A\[(\d+)\]',b))
        boot=re.search(rb'BOOT_A\[(\d+)\]',self.output)[1]
        os.write(self.vt,b"printf 'VT_BOOT_OK\\n'\n")
        self.until(b'VT_BOOT_OK\r\n')
        command=shlex.quote(os.environ['N2L_CONSOLE_PEER_ELF']).encode()+b'; printf "PEER_RC[%s]\\n" $?\n'
        os.write(self.uart,command)
        self.until(b'LOCAL_READY[')
        os.write(self.vt,b'xy\x03\x1b[A')
        self.until(b'7879031b5b41')
        os.write(self.vt,b'~')
        self.until(b'PEER_RC[0]')
        time.sleep(.03) # peer lifetime/foreground observation, not a routing substitute
        os.write(self.vt,b"printf 'BOOT_B[%s]\\n' $$\n")
        self.until(b'BOOT_B['+boot+b']')
        os.write(self.uart,b'exit\n');self.proc.wait(timeout=2)
        self.assertEqual(self.proc.returncode,0)
        self.assertEqual(termios.tcgetattr(self.vt_slave),self.before)
        self.assertFalse((self.root/'owner').exists())

    def test_stale_owner_refuses_before_shell(self):
        (self.root/'owner').mkdir()
        p=subprocess.run([os.environ['N2L_CONSOLE_HOST_ELF'],str(self.root/'owner'),str(self.root/'owner/input.sock'),str(self.vt_slave),str(self.display_w),'/bin/sh','-c','echo SHOULD_NOT_RUN'],
            stdin=self.uart_slave,stdout=subprocess.PIPE,stderr=subprocess.PIPE,pass_fds=(self.vt_slave,self.display_w),timeout=2)
        self.assertNotEqual(p.returncode,0);self.assertNotIn(b'SHOULD_NOT_RUN',p.stdout)

    def test_ordinary_foreground_program_keeps_keyboard_and_control_c(self):
        self.start()
        os.write(self.uart,b"/bin/sh -c 'printf \"FOREGROUND_READY\\n\"; exec /bin/cat'\n")
        self.until(b'FOREGROUND_READY\r\n')
        os.write(self.vt,b'LOCAL_CAT_LINE\n')
        self.until_match(lambda b:b.count(b'LOCAL_CAT_LINE\r\n')==2) # echo + cat output
        old=self.output.count(b'TEST> ')
        os.write(self.vt,b'\x03')
        self.until_match(lambda b:b.count(b'TEST> ')>old)
        os.write(self.uart,b'exit\n');self.proc.wait(timeout=2)
        # Shell propagates cat's interrupt status unless explicitly overridden.
        self.assertNotEqual(self.proc.returncode,0)
        self.assertEqual(termios.tcgetattr(self.vt_slave),self.before)

    def test_inactive_vt_input_is_not_replayed_when_active(self):
        self.start();os.write(self.active_w,b'\0')
        os.write(self.uart,b"printf 'INACTIVE_CONFIRMED\\n'\n")
        self.until(b'INACTIVE_CONFIRMED\r\n')
        os.write(self.vt,b"printf 'FORBIDDEN_VT\\n'\n")
        os.write(self.active_w,b'\1')
        os.write(self.uart,b"printf 'RESUMED_CONFIRMED\\n'\n")
        self.until(b'RESUMED_CONFIRMED\r\n')
        os.write(self.vt,b"printf 'FRESH_VT\\n'\n")
        self.until(b'FRESH_VT\r\n');self.assertNotIn(b'FORBIDDEN_VT',self.output)

    def test_caught_signal_restores_termios_but_preserves_failed_owner(self):
        self.start();self.proc.terminate();self.proc.wait(timeout=2)
        self.assertNotEqual(self.proc.returncode,0)
        self.assertEqual(termios.tcgetattr(self.vt_slave),self.before)
        self.assertTrue((self.root/'owner').exists())

    def test_peer_death_does_not_reenable_boot_keyboard(self):
        self.start()
        command=b'CI_TEST_ABORT=1 '+shlex.quote(os.environ['N2L_CONSOLE_PEER_ELF']).encode()+b'; printf "ABORT_RC[%s]\\n" $?\n'
        os.write(self.uart,command);self.until(b'ABORT_RC[23]')
        os.write(self.vt,b"printf 'FORBIDDEN_LOCAL\\n'\n")
        os.write(self.uart,b"printf 'UART_STILL_ALIVE\\n'\n")
        self.until(b'UART_STILL_ALIVE\r\n')
        self.assertNotIn(b'FORBIDDEN_LOCAL',self.output)
        os.write(self.uart,b'exit\n');self.proc.wait(timeout=2)
        self.assertTrue((self.root/'owner').exists())
        self.assertEqual(termios.tcgetattr(self.vt_slave),self.before)

    @unittest.skipUnless(os.environ.get('N2L_CONSOLE_RELAY_ELF'), 'explicit local-enabled HOST_TEST relay required')
    def test_actual_capability_without_terminal_or_devices(self):
        p=subprocess.run([os.environ['N2L_CONSOLE_RELAY_ELF'],'--console-input-contract'],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            env={'PATH':'/usr/bin:/bin'},timeout=2)
        self.assertEqual((p.returncode,p.stdout,p.stderr),(0,b'N2L-CONSOLE-INPUT/1\n',b''))

    @unittest.skipUnless(os.environ.get('N2L_CONSOLE_RELAY_ELF'), 'explicit local-enabled HOST_TEST relay required')
    def test_actual_relay_ready_keyboard_stop_same_boot(self):
        self.actual_relay_roundtrip(os.environ['N2L_CONSOLE_RELAY_ELF'],1)

    @unittest.skipUnless(os.environ.get('N2L_CONSOLE_WORKBENCH_ELF'), 'explicit local-enabled HOST_TEST workbench required')
    def test_actual_workbench_child_keyboard_stop_same_boot(self):
        self.actual_relay_roundtrip(os.environ['N2L_CONSOLE_WORKBENCH_ELF'],2)

    @unittest.skipUnless(os.environ.get('N2L_CONSOLE_RELAY_ELF'), 'explicit local-enabled HOST_TEST relay required')
    def test_actual_relay_failed_end_never_releases_keyboard(self):
        self.actual_relay_roundtrip(os.environ['N2L_CONSOLE_RELAY_ELF'],1,break_wire=True)

    @unittest.skipUnless(os.environ.get('N2L_CONSOLE_RELAY_ELF'), 'explicit local-enabled HOST_TEST relay required')
    def test_failed_session_with_complete_end_restores_local_owner(self):
        self.actual_relay_roundtrip(os.environ['N2L_CONSOLE_RELAY_ELF'],1,fail_session=True)

    @unittest.skipUnless(os.environ.get('N2L_CONSOLE_WORKBENCH_ELF'), 'explicit local-enabled HOST_TEST workbench required')
    def test_failed_workbench_with_complete_end_restores_local_owner(self):
        self.actual_relay_roundtrip(os.environ['N2L_CONSOLE_WORKBENCH_ELF'],2,fail_session=True,diagnostic=True)

    @unittest.skipUnless(os.environ.get('N2L_CONSOLE_WORKBENCH_ELF'), 'explicit local-enabled HOST_TEST workbench required')
    def test_workbench_binary_copy_through_persistent_console(self):
        self.actual_relay_roundtrip(os.environ['N2L_CONSOLE_WORKBENCH_ELF'],2,
                                   file_data=(bytes(range(256))*56)[:14164],diagnostic=True)

    @unittest.skipUnless(os.environ.get('N2L_CONSOLE_WORKBENCH_ELF'), 'explicit local-enabled HOST_TEST workbench required')
    def test_diagnostic_never_replaces_existing_file(self):
        self.actual_relay_roundtrip(os.environ['N2L_CONSOLE_WORKBENCH_ELF'],2,
                                   diagnostic=True,existing_diagnostic=True)

    @unittest.skipUnless(os.environ.get('N2L_CONSOLE_WORKBENCH_ELF'), 'explicit local-enabled HOST_TEST workbench required')
    def test_diagnostic_records_corrupt_wire_before_stop(self):
        self.actual_relay_roundtrip(os.environ['N2L_CONSOLE_WORKBENCH_ELF'],2,
                                   fail_session=True,diagnostic=True,corrupt_wire=True)

    def actual_relay_roundtrip(self,binary,version,*,break_wire=False,fail_session=False,file_data=None,
                               diagnostic=False,existing_diagnostic=False,corrupt_wire=False):
        from src.nand2linux.tools import n2l_live as w
        self.start()
        os.write(self.uart,b"printf 'RELAY_BOOT_A[%s]\\n' $$\n")
        self.until_match(lambda b:re.search(rb'RELAY_BOOT_A\[(\d+)\]',b))
        boot=re.search(rb'RELAY_BOOT_A\[(\d+)\]',self.output)[1]
        pipe=self.root/'wire';os.mkfifo(pipe)
        wire=os.open(pipe,os.O_RDWR|os.O_NONBLOCK)
        self.addCleanup(lambda:os.close(wire) if wire>=0 else None)
        memory=self.root/'memory';memory.write_bytes(b' '*2400+b'\0'*1696)
        vga=self.root/'vga'
        quote=lambda value:shlex.quote(str(value))
        command=('N2L_TEST_UART_FD=3 N2L_TEST_VGA_FD=4 N2L_TEST_MEMORY_FD=5 '
                 +quote(binary)+' 0000000000000001 '
                 +'3>'+quote(pipe)+' 4>'+quote(vga)+' 5<'+quote(memory)
                 +'; printf "ACTUAL_RELAY_RC[%s]\\n" $?\n')
        diagnostic_path=self.root/'n2l-relay-0000000000000001.diag'
        if existing_diagnostic:diagnostic_path.write_bytes(b'preserve existing evidence')
        if diagnostic:
            command='N2L_RELAY_DIAG=1 N2L_TEST_DIAG_DIR='+quote(self.root)+' '+command
        def check_diagnostic():
            if not diagnostic:
                self.assertFalse(diagnostic_path.exists());return
            if existing_diagnostic:
                self.assertEqual(diagnostic_path.read_bytes(),b'preserve existing evidence');return
            content=diagnostic_path.read_bytes()
            self.assertLessEqual(len(content),4096)
            self.assertEqual(diagnostic_path.stat().st_mode & 0o777,0o600)
            lines=content.decode('ascii').splitlines()
            self.assertEqual(lines[0],'N2L-RELAY-DIAG/1')
            facts=dict(item.split('=') for item in lines[1].split())
            self.assertEqual(int(facts['result']),int(fail_session))
            self.assertEqual(int(facts['stop']),1)
            self.assertEqual(int(facts['fault'])>0,fail_session)
            rows=[tuple(int(word,16) for word in line.split()) for line in lines[2:]]
            self.assertLessEqual(len(rows),64)
            self.assertTrue(all(len(row)==6 for row in rows))
            if fail_session:
                self.assertEqual(rows[-1][1],7)
                self.assertEqual(rows[-1][2],int(facts['fault']))
                self.assertTrue(any(row[1]==9 for row in rows))
                if corrupt_wire:
                    site=int(facts['fault'])
                    source=(ROOT/'src/nand2linux/sw/live/relay.c').read_text().splitlines()
                    self.assertIn('crc(raw,r-4)!=get32(raw+r-4)',source[site-1])
            if file_data is not None:
                self.assertTrue(any(row[1]==3 for row in rows))
                self.assertTrue(any(row[1]==5 for row in rows))
        os.write(self.uart,command.encode())
        decoder=w.Decoder(1,version=version);frames=[];video=w.VideoReceiver(1,version=version)
        def send(frame):
            data=frame.encode();self.assertEqual(os.write(self.uart,data),len(data))
        def frame(kind,ack_video=True):
            end=time.monotonic()+2
            while time.monotonic()<end:
                self.observe_owned()
                while frames:
                    item=frames.pop(0);self.assertIsNotNone(item)
                    if item.kind==kind:return item
                    if ack_video and item.kind in (w.FULL,w.DELTA):
                        ack=video.accept(item)
                        if ack:send(ack)
                if select.select([wire],[],[],.01)[0]:frames.extend(decoder.feed(os.read(wire,4096)))
            self.fail(f'missing actual relay frame {kind}')
        frame(w.READY);send(w.Frame(w.LEASE,1,1,version=version));frame(w.LEASE_ACK)
        if file_data is not None:
            from src.nand2linux.tools import n2l_workbench_wire as files
            from src.nand2linux.tools.n2l_workbench_remote import HOST_FRAGMENT
            destination=self.root/'copied-binary'
            path=os.fsencode(destination)+b'\0'
            digest=hashlib.sha256(file_data).digest()
            request_id=0;lease_id=1;renewed=time.monotonic()
            def request(value):
                nonlocal request_id,lease_id,renewed
                if time.monotonic()-renewed>=1:
                    lease_id+=1;send(w.Frame(w.LEASE,1,lease_id,version=version))
                    frame(w.LEASE_ACK);renewed=time.monotonic()
                request_id+=1;send(value.frame(1,1,request_id))
                event=files.Event.parse(frame(w.FILE_EVENT),1,1,request_id)
                self.assertEqual((event.outcome,event.error),(1,0))
                send(files.acknowledge(1,1,request_id,event.generation))
                return event
            request(files.Request(files.Operation.BEGIN,
                data=files.Begin(1,len(path),len(file_data),sha256=digest).encode()))
            request(files.Request(files.Operation.PATH,data=path))
            request(files.Request(files.Operation.COMMIT))
            for sequence,offset in enumerate(range(0,len(file_data),HOST_FRAGMENT)):
                event=request(files.Request(files.Operation.CHUNK,sequence,offset,
                                            file_data[offset:offset+HOST_FRAGMENT]))
                self.assertEqual(event.offset,min(offset+HOST_FRAGMENT,len(file_data)))
            request(files.Request(files.Operation.SEAL))
            request(files.Request(files.Operation.MODE,data=(0o700).to_bytes(4,'big')))
            request(files.Request(files.Operation.PUBLISH))
            self.assertEqual(destination.read_bytes(),file_data)
        if version==2:
            from src.nand2linux.tools import n2l_workbench_child_wire as child
            descriptor=child.Descriptor((b'/bin/sh',b'-i'),os.fsencode(self.root)).encode()
            requests=[(child.Request(child.Operation.BEGIN,data=len(descriptor).to_bytes(4,'big')),child.State.PREPARING),
                      (child.Request(child.Operation.DATA,1,0,descriptor),child.State.PREPARING),
                      (child.Request(child.Operation.COMMIT),child.State.RESERVED),
                      (child.Request(child.Operation.RUN),child.State.RUNNING)]
            for number,(request,state) in enumerate(requests,1):
                send(request.frame(1,1,number))
                event=child.Event.parse(frame(w.CHILD_EVENT),1,1,number)
                self.assertEqual(event.state,state)
                send(child.acknowledge(1,1,number,event.generation))
        # Wait for positive local admission; the command is sent after one
        # scheduling turn and must visibly execute on the real relay child.
        time.sleep(.03)
        os.write(self.vt,b"printf 'ACTUAL_LOCAL_OK\\n'\n")
        end=time.monotonic()+2
        while time.monotonic()<end and b'ACTUAL_LOCAL_OK\r\n' not in vga.read_bytes():
            self.observe_owned();time.sleep(.005)
        self.assertIn(b'ACTUAL_LOCAL_OK\r\n',vga.read_bytes())
        if fail_session:
            # A wrong lease sequence faults the live session, but a later
            # owner-bound STOP can still finish cleanup and transmit END=1.
            # The persistent keyboard service must regain BOOT only after
            # that complete END and release handshake.
            if corrupt_wire:
                raw=w.uncobs(w.Frame(w.LEASE,1,2,version=version).encode()[:-1])
                bad=w.cobs(raw[:-1]+bytes([raw[-1]^1]))+b'\0'
                self.assertEqual(os.write(self.uart,bad),len(bad))
            else:
                send(w.Frame(w.LEASE,1,3,version=version))
            time.sleep(.03)
            send(w.Frame(w.STOP,1,version=version))
            self.assertEqual(frame(w.END,False).data,b'\1')
            self.until(b'ACTUAL_RELAY_RC[1]');check_diagnostic();time.sleep(.03)
            os.write(self.vt,b"printf 'RELAY_BOOT_B[%s]\\n' $$\n")
            self.until(b'RELAY_BOOT_B['+boot+b']')
            os.write(self.uart,b'exit\n');self.proc.wait(timeout=2)
            self.assertEqual(self.proc.returncode,0)
            self.assertEqual(termios.tcgetattr(self.vt_slave),self.before)
            self.assertFalse((self.root/'owner').exists())
            return
        if break_wire:
            # The actual relay loses its only fake UART output reader before
            # END. No local RELEASE is permitted after this transport loss.
            os.close(wire);wire=-1
            send(w.Frame(w.STOP,1,version=version))
            self.until_match(lambda b:re.search(rb'ACTUAL_RELAY_RC\[([1-9][0-9]*)\]',b))
            os.write(self.vt,b"printf 'FORBIDDEN_AFTER_END_FAILURE\\n'\n")
            os.write(self.uart,b"printf 'UART_AFTER_END_FAILURE\\n'\n")
            self.until(b'UART_AFTER_END_FAILURE\r\n')
            self.assertNotIn(b'FORBIDDEN_AFTER_END_FAILURE',self.output)
            os.write(self.uart,b'exit\n');self.proc.wait(timeout=2)
            self.assertNotEqual(self.proc.returncode,0)
            self.assertTrue((self.root/'owner').exists())
            self.assertEqual(termios.tcgetattr(self.vt_slave),self.before)
            return
        send(w.Frame(w.STOP,1,version=version));self.assertEqual(frame(w.END,False).data,b'\0')
        self.until(b'ACTUAL_RELAY_RC[0]');check_diagnostic();time.sleep(.03)
        os.write(self.vt,b"printf 'RELAY_BOOT_B[%s]\\n' $$\n")
        self.until(b'RELAY_BOOT_B['+boot+b']')
        os.write(self.uart,b'exit\n');self.proc.wait(timeout=2)
        self.assertEqual(self.proc.returncode,0)
        self.assertEqual(termios.tcgetattr(self.vt_slave),self.before)
        self.assertFalse((self.root/'owner').exists())


if __name__=='__main__':unittest.main()
