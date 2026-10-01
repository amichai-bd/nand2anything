"""Hardware-free native Windows lifecycle probe. No Quartus or device packages.

Invoke with native python.exe and this script's Windows path. The peer is another
Python process that imitates only the flushed protocol and spawns a sleeping
child; the Windows kernel job must clean both on timeout/EOF and failed close.
"""
import ctypes
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def main():
    if sys.platform != 'win32':
        raise SystemExit('requires native Windows Python (no devices used)')
    path = Path(__file__).resolve().parents[1] / 'n2l_jtag_keyboard.py'
    spec = importlib.util.spec_from_file_location('jtag', path)
    jtag = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(jtag)
    output = Path(__file__).resolve().parents[4] / 'workdir'
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output, prefix='jtag-native-') as temporary:
        root = Path(temporary)
        peer = root / 'peer.py'
        peer.write_text('''import subprocess,sys,time
from pathlib import Path
child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)'],
    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
Path(sys.argv[1]).write_text(str(child.pid))
print('N2L READY',file=sys.stderr,flush=True)
for line in sys.stdin:
    if line.strip()=='QUIT':
        if sys.argv[2]=='close':
            print('N2L CLOSE_ERROR test',file=sys.stderr,flush=True)
        else:
            print('N2L CLOSED',file=sys.stderr,flush=True)
        break
    if sys.argv[2]=='timeout':time.sleep(120)
    if sys.argv[2]=='eof':sys.exit(1)
    fields=line.split()
    print('N2L OK '+fields[1]+' 5a00000000000000',file=sys.stderr,flush=True)
''')
        api = ctypes.WinDLL('kernel32', use_last_error=True)
        api.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        api.OpenProcess.restype = ctypes.c_void_p
        api.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        api.CloseHandle.argtypes = [ctypes.c_void_p]
        original_job = jtag.WindowsJob
        class DelayedJob(original_job):
            def __init__(self, process):
                # Widen the historical spawn-before-assignment window. The child
                # must remain suspended and cannot create even its PID receipt.
                time.sleep(0.3)
                assert not pid_file.exists(), 'child ran before job assignment'
                super().__init__(process)
        jtag.WindowsJob = DelayedJob
        for mode in ('clean', 'timeout', 'eof', 'close'):
            pid_file = root / (mode + '.pid')
            transport = jtag.ProcessTransport([sys.executable, '-u', str(peer), str(pid_file), mode], timeout=0.2)
            child = int(pid_file.read_text())
            handle = api.OpenProcess(0x100000, False, child)
            assert handle, 'open owned fixture child handle'
            started = time.monotonic()
            if mode in ('timeout', 'eof'):
                try:
                    transport.scan(2)
                except jtag.TransferError:
                    pass
                else:
                    raise AssertionError('missing native fault')
            else:
                assert transport.scan(2) == 0x5a00000000000000
            result = transport.close()
            assert (result == 'closed') == (mode == 'clean'), (mode, result)
            assert api.WaitForSingleObject(handle, 3000) == 0, (mode, 'descendant survived')
            api.CloseHandle(handle)
            assert transport.process.poll() is not None and not transport.reader.is_alive()
            assert time.monotonic()-started < 8
            print(mode + ': PASS native leader and descendant terminated; ' + result, flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
