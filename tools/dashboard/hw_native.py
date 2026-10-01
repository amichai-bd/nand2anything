"""Report-extraction Windows guardian. Owns a kill-on-close, non-breakaway job.

Internal entry point, also exercised by a harmless child fixture. This helper
has no programmer/device interface and is independent of physical adapters.
"""
import ctypes
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def run(request):
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    class STARTUP(ctypes.Structure):
        _fields_ = [('cb', W.DWORD), ('reserved', W.LPWSTR), ('desktop', W.LPWSTR), ('title', W.LPWSTR)] + [(n, W.DWORD) for n in ('x', 'y', 'xs', 'ys', 'xc', 'yc', 'fill', 'flags')] + [('show', W.WORD), ('reserved2size', W.WORD), ('reserved2', ctypes.c_void_p), ('stdin', W.HANDLE), ('stdout', W.HANDLE), ('stderr', W.HANDLE)]
    class PROCESS(ctypes.Structure):
        _fields_ = [('process', W.HANDLE), ('thread', W.HANDLE), ('pid', W.DWORD), ('tid', W.DWORD)]
    class LIMIT(ctypes.Structure):
        _fields_ = [('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64), ('flags', W.DWORD), ('min_working', ctypes.c_size_t), ('max_working', ctypes.c_size_t), ('active', W.DWORD), ('affinity', ctypes.c_size_t), ('priority', W.DWORD), ('scheduling', W.DWORD)]
    class EXTENDED(ctypes.Structure):
        _fields_ = [('basic', LIMIT), ('io', ctypes.c_uint64 * 6), ('process_mem', ctypes.c_size_t), ('job_mem', ctypes.c_size_t), ('peak_process', ctypes.c_size_t), ('peak_job', ctypes.c_size_t)]
    class ACCOUNT(ctypes.Structure):
        _fields_ = [('times', ctypes.c_int64 * 4), ('faults', W.DWORD), ('total', W.DWORD), ('active', W.DWORD), ('terminated', W.DWORD)]
    signatures = {
        'CreateJobObjectW': ([ctypes.c_void_p, W.LPCWSTR], W.HANDLE),
        'SetInformationJobObject': ([W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD], W.BOOL),
        'QueryInformationJobObject': ([W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD, ctypes.c_void_p], W.BOOL),
        'AssignProcessToJobObject': ([W.HANDLE, W.HANDLE], W.BOOL),
        'TerminateJobObject': ([W.HANDLE, W.UINT], W.BOOL),
        'TerminateProcess': ([W.HANDLE, W.UINT], W.BOOL),
        'ResumeThread': ([W.HANDLE], W.DWORD),
        'CloseHandle': ([W.HANDLE], W.BOOL),
        'GetExitCodeProcess': ([W.HANDLE, ctypes.POINTER(W.DWORD)], W.BOOL),
        'CreateProcessW': ([W.LPCWSTR, W.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, W.BOOL, W.DWORD, ctypes.c_void_p, W.LPCWSTR, ctypes.POINTER(STARTUP), ctypes.POINTER(PROCESS)], W.BOOL),
    }
    for name, (args, result) in signatures.items():
        fn = getattr(k, name)
        fn.argtypes, fn.restype = args, result
    def require(ok):
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
    job = k.CreateJobObjectW(None, None)
    require(job)
    info = EXTENDED()
    info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; no breakaway.
    process = PROCESS()
    started = time.monotonic()
    state = 'failed'
    try:
        require(k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)))
        startup = STARTUP()
        startup.cb = ctypes.sizeof(startup)
        import msvcrt
        log = open(request['log'], 'ab', buffering=0)
        null = open(os.devnull, 'rb')
        handles = [msvcrt.get_osfhandle(f.fileno()) for f in (null, log)]
        for handle in handles:
            os.set_handle_inheritable(handle, True)
        startup.flags = 0x100
        startup.stdin, startup.stdout, startup.stderr = handles[0], handles[1], handles[1]
        # Suspended creation prevents descendants escaping before job assignment.
        command = ctypes.create_unicode_buffer(subprocess.list2cmdline(request['argv']))
        require(k.CreateProcessW(None, command, None, None, True, 4 | 0x08000000,
                                 None, request['cwd'], ctypes.byref(startup), ctypes.byref(process)))
        try:
            require(k.AssignProcessToJobObject(job, process.process))
        except BaseException:
            k.TerminateProcess(process.process, 1)
            raise
        Path(request['owner']).write_text(json.dumps({'pid': process.pid, 'job': 'non-breakaway kill-on-close'}))
        require(k.ResumeThread(process.thread) != 0xFFFFFFFF)
        cancelled = False
        while True:
            accounting = ACCOUNT()
            require(k.QueryInformationJobObject(job, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None))
            if accounting.active == 0:
                break
            if Path(request['cancel']).exists() or time.monotonic() - started > request['timeout']:
                cancelled = True
                require(k.TerminateJobObject(job, 1))
            time.sleep(.05)
        code = W.DWORD()
        require(k.GetExitCodeProcess(process.process, ctypes.byref(code)))
        state = 'cancelled' if cancelled else 'complete' if code.value == 0 else 'failed'
        Path(request['result']).write_text(json.dumps({'state': state, 'returncode': code.value, 'active_processes': 0}))
    finally:
        if process.thread:
            k.CloseHandle(process.thread)
        if process.process:
            k.CloseHandle(process.process)
        k.CloseHandle(job)
        if "log" in locals():
            log.close()
            null.close()
    return 0 if state == 'complete' else 1


if __name__ == '__main__':
    raise SystemExit(run(json.loads(Path(sys.argv[1]).read_text())))
