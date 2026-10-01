"""Internal receipt-owning native process helper; never kills a programmer.

The parent supplies one fresh request after server authorization. This helper
accepts only JTAG identification or SOF SRAM programming, never arbitrary argv.
"""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def receipt(path, value):
    path = Path(path)
    temporary = path.with_suffix('.pending')
    with temporary.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, sort_keys=True, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def process_identity(child):
    if os.name == 'nt':
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        kernel.GetProcessTimes.restype = wintypes.BOOL
        stamps = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(wintypes.HANDLE(int(child._handle)), *(ctypes.byref(t) for t in stamps)):
            raise OSError(ctypes.get_last_error(), 'GetProcessTimes failed')
        return dict(platform='windows', pid=child.pid,
                    created_filetime=(stamps[0].dwHighDateTime << 32) | stamps[0].dwLowDateTime)
    fields = Path(f'/proc/{child.pid}/stat').read_text().rsplit(')', 1)[1].split()
    return dict(platform='posix', pid=child.pid, start_ticks=int(fields[19]),
                boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())


def command(request):
    if set(request) != {'stage', 'tool', 'tool_sha256', 'cable', 'device_position', 'sof',
                        'sof_sha256', 'token', 'helper_sha256', 'output'}:
        raise ValueError('invalid native request schema')
    if (not re.fullmatch('[0-9a-f]{32}', request['token'])
            or digest(__file__) != request['helper_sha256']
            or digest(request['tool']) != request['tool_sha256']):
        raise ValueError('native helper/tool identity mismatch')
    if request['stage'] == 'identify':
        return [request['tool']]
    if (request['stage'] != 'program' or not isinstance(request['cable'], str)
            or not re.fullmatch(r'[A-Za-z0-9 _.:/+()\[\]\\-]{1,160}', request['cable'])
            or type(request['device_position']) is not int or not 1 <= request['device_position'] <= 32
            or Path(request['sof']).suffix.lower() != '.sof'
            or any(c in request['sof'] for c in ';@\r\n\x00')
            or digest(request['sof']) != request['sof_sha256']):
        raise ValueError('only exactly pinned SOF SRAM JTAG programming is supported')
    return [request['tool'], '-c', request['cable'], '-m', 'jtag', '-o',
            f"p;{request['sof']}@{request['device_position']}"]


class ProcessTree:
    """Guardian-local tree accounting established before any tool launch.

    Windows uses default non-breakaway, non-kill jobs (no limit flags set):
    https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects
    Linux subreaping also covers double forks and new sessions:
    https://man7.org/linux/man-pages/man2/PR_SET_CHILD_SUBREAPER.2const.html
    This covers descendants, not unrelated services invoked over IPC.
    """
    def __init__(self):
        self.windows = os.name == 'nt'
        if not self.windows:
            if not sys.platform.startswith('linux'):
                raise RuntimeError('native tree accounting requires Linux or Windows')
            libc = ctypes.CDLL(None, use_errno=True)
            if libc.prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
                raise OSError(ctypes.get_errno(), 'cannot establish subreaper')
            return
        from ctypes import wintypes
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.GetCurrentProcess.restype = wintypes.HANDLE
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.AssignProcessToJobObject.restype = wintypes.BOOL
        self.kernel.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
            ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
        self.kernel.QueryInformationJobObject.restype = wintypes.BOOL
        self.job = self.kernel.CreateJobObjectW(None, None)
        if not self.job or not self.kernel.AssignProcessToJobObject(self.job, self.kernel.GetCurrentProcess()):
            raise OSError('cannot establish non-breakaway native guardian job')

    def wait(self):
        if not self.windows:
            while True:
                try:
                    os.waitpid(-1, 0)
                except ChildProcessError:
                    return
        class Accounting(ctypes.Structure):
            _fields_ = [(name, ctypes.c_int64) for name in
                        ('user', 'kernel', 'period_user', 'period_kernel')] + [
                        (name, ctypes.c_uint32) for name in
                        ('faults', 'total', 'active', 'terminated')]
        while True:
            accounting = Accounting()
            if not self.kernel.QueryInformationJobObject(self.job, 1, ctypes.byref(accounting),
                                                        ctypes.sizeof(accounting), None):
                raise OSError('native job completion cannot be verified')
            if accounting.active == 1:  # This guardian remains in the job.
                return
            if accounting.active < 1:
                raise OSError('native guardian job identity lost')
            time.sleep(.02)


def main(path):
    request_path = Path(path)
    if request_path.stat().st_size > 65536:
        raise ValueError('oversized native request')
    request = json.loads(request_path.read_text())
    argv = command(request)
    output = Path(request['output'])
    prefix = output / request['stage']
    base = dict(token=request['token'], stage=request['stage'], argv=argv,
                helper_sha256=request['helper_sha256'], tool_sha256=request['tool_sha256'])
    receipt(prefix.with_suffix('.intent.json'), base | dict(state='STARTING'))
    tree = ProcessTree()
    started = time.monotonic()
    with prefix.with_suffix('.log').open('xb') as log:
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=os.name != 'nt')
        identity = None
        try:
            identity = process_identity(child)
            receipt(prefix.with_suffix('.owner.json'), base | dict(identity=identity))
            code = child.wait()  # No kill, timeout or automatic second operation.
            tree.wait()  # Leader exit alone does not release descendant ownership.
            receipt(prefix.with_suffix('.result.json'), base | dict(identity=identity,
                returncode=code, elapsed=time.monotonic()-started,
                tree_terminal=True,
                actual_result='PASS' if code == 0 else 'FAIL'))
        except BaseException as error:
            # A failed recorder does not authorize terminating the native tool.
            try:
                receipt(prefix.with_suffix('.unknown.json'), base | dict(identity=identity,
                    actual_result='UNKNOWN', reason=type(error).__name__))
            finally:
                # A persistent UART guardian may call this stage runner. Never
                # unwind its COM owner while this tool or descendants are live.
                while True:
                    try:
                        tree.wait()
                        break
                    except Exception:
                        # Lost accounting is not evidence of terminal children.
                        # Keep a persistent UART guardian alive for inspection.
                        time.sleep(1)
                raise


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('internal helper requires one authorized request file')
    main(sys.argv[1])
