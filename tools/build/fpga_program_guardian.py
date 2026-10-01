"""Internal persistent UART guardian. No shell commands or automatic EOF release.

The server parent supplies once-only stage permits after authorization/recording.
Missing permits deliberately leave the native COM handle held for manual recovery.
"""
import hashlib
import ctypes
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time


class NativeBusy(RuntimeError):
    """Verified refusal, native exit and removal of only our temporary guard."""
    def __init__(self, proof):
        self.proof = proof
        super().__init__('native UART sharing/access refused; no owned handle; relaunch after refusal is resolved')


def read(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 65536:
        raise ValueError('invalid guardian record')
    return json.loads(path.read_text())


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def module(path, name, expected):
    if digest(path) != expected:
        raise ValueError('guardian source changed')
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def serve(config, native, uart, *, handle_factory=None):
    """Factory injection is Python-test-only, never a request or CLI option."""
    output = Path(config['output'])
    token = config['token']
    factory = uart.NativeHandle if handle_factory is None else handle_factory
    def authorize(port, given):
        if port != config['port'] or given != token:
            raise ValueError('guardian lease identity mismatch')
    try:
        handle = factory(config['port'], token, authorize=authorize)
    except BaseException as error:
        if uart is not None and isinstance(error, uart.NativeOpenRefused):
            native.receipt(output / 'guardian.refused.json', error.proof)
            return
        raise
    try:
        native.receipt(output / 'guardian.open.json', handle.proof())
        stages(config, native, handle)
    except BaseException as error:
        try:
            native.receipt(output / 'guardian.unknown.json', dict(token=token, reason=str(error)))
        finally:
            # Do not close an unresolved native handle, including after a failed
            # stage recorder. Only explicit external manual recovery may act.
            while True:
                time.sleep(1)


def stages(config, native, handle):
    output = Path(config['output'])
    token = config['token']
    for stage in ('identify', 'program', None):
        while True:
            stop = output / 'guardian.finish.json'
            if stop.exists():
                if read(stop) != dict(token=token, operation='finish'):
                    raise ValueError('invalid guardian finish permit')
                native.receipt(output / 'guardian.closed.json', handle.close(handle.identity))
                return
            permit = output / (str(stage) + '.permit.json')
            if stage is not None and permit.exists():
                request_path = output / (stage + '.request.json')
                if read(permit) != dict(token=token, stage=stage, request_sha256=digest(request_path)):
                    raise ValueError('invalid guardian stage permit')
                request = read(request_path)
                expected = config['requests'][stage]
                if request != expected:
                    raise ValueError('stage differs from pinned guardian request')
                native.main(request_path)  # Trusted argv; waits all owned descendants.
                break
            time.sleep(.02)


def main(path):
    config = read(path)
    if digest(__file__) != config['guardian_sha256']:
        raise ValueError('guardian source identity mismatch')
    native = module(config['helper_path'], 'program_native', config['helper_sha256'])
    uart = module(config['uart_path'], 'physical_uart', config['uart_sha256'])
    # Exceptions intentionally do not close COM explicitly. The persistent guard
    # remains unresolved even if the OS closes handles on guardian termination.
    serve(config, native, uart)


def inspect_native(identity):
    """Native OS-only PID+creation check; never opens COM or a programmer."""
    if os.name != 'nt':
        raise ValueError('native Windows identity inspection required')
    from ctypes import wintypes
    pid, created, token = identity.split(':')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(0x101000, False, int(pid))
    if not handle:
        if ctypes.get_last_error() == 87:  # Invalid PID: exited and no reused PID.
            return False
        raise OSError('native guardian process cannot be inspected')
    try:
        stamps = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(x) for x in stamps)):
            raise OSError('native creation time unavailable')
        if (stamps[0].dwHighDateTime << 32) | stamps[0].dwLowDateTime != int(created, 16):
            raise ValueError('native PID was reused; manual inspection required')
        state = kernel.WaitForSingleObject(handle, 0)
        if state not in (0, 258):
            raise OSError('native process state unavailable')
        return state == 258
    finally:
        kernel.CloseHandle(handle)


def inspect_main(path):
    request = read(path)
    if digest(__file__) != request['guardian_sha256']:
        raise ValueError('identity inspector source changed')
    native = module(request['helper_path'], 'program_native', request['helper_sha256'])
    native.receipt(Path(path).with_suffix('.result.json'),
        dict(identity=request['identity'], alive=inspect_native(request['identity'])))


class Client:
    """WSL-side control; never closes an active or uncertain native guardian."""
    def __init__(self, approved, authorization, authorize, event, convert):
        from . import fpga_program as fpga, physical_uart as uart
        self.fpga = fpga
        self.output = Path(approved['output'])
        self.approved = approved
        self.event = event
        self.convert = convert
        self.lease = uart.Lease(approved['root'], approved['spec']['uart_port'], approval_id=authorization)
        self.helper = None
        self.opened = False
        token = self.lease.token
        self.requests = {}
        for stage, name in (('identify', 'jtagconfig'), ('program', 'programmer')):
            tool = approved['spec'][name]
            self.requests[stage] = dict(stage=stage, tool=convert(tool['path']), tool_sha256=tool['sha256'],
                cable=approved['spec']['cable'], device_position=approved['spec']['device_position'],
                sof=convert(approved['snapshot']), sof_sha256=approved['spec']['sof']['sha256'],
                token=token, helper_sha256=approved['helper_sha256'], output=convert(self.output))
        config = dict(token=token, port=self.lease.port, output=convert(self.output), requests=self.requests,
            helper_path=convert(fpga.HELPER), helper_sha256=approved['helper_sha256'],
            uart_path=convert(Path(uart.__file__).resolve()), uart_sha256=approved['uart_sha256'],
            guardian_sha256=approved['guardian_sha256'])
        authorize(authorization, approved)
        event(dict(kind='uart-reserved', port=self.lease.port, token=token))
        self.lease.begin_native()
        fpga.native.receipt(self.output / 'guardian.request.json', config)
        with (self.output / 'guardian.log').open('xb') as log:
            self.helper = subprocess.Popen([approved['spec']['native_python']['path'], '-I', '-B',
                convert(Path(__file__).resolve()), convert(self.output / 'guardian.request.json')],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)

    def wait_open(self, timeout):
        deadline = time.monotonic() + timeout
        def observe(*, allow_open=True):
            path = self.output / 'guardian.open.json'
            if allow_open and path.exists():
                proof = self.fpga._read_receipt(path)
                if time.monotonic() >= deadline:
                    raise ValueError('native UART OPEN observed after deadline; ownership remains reserved')
                self.lease.opened(proof)
                self.opened = True
                return proof
            refused = self.output / 'guardian.refused.json'
            if refused.exists():
                self.reject_refused(self.fpga._read_receipt(refused))
            return None
        while time.monotonic() < deadline:
            proof = observe()
            if proof is not None:
                return proof
            if self.helper.poll() is not None:
                break
            time.sleep(.02)
        # Receipt publication can occur between the read and exit observation,
        # or at the deadline boundary. Exit alone is never missing-proof evidence.
        # Only a proven no-handle refusal can turn this terminal observation
        # into safe rejection. A late OPEN cannot extend acquisition approval.
        observe(allow_open=False)
        raise ValueError('native UART open proof unavailable; ownership remains reserved')

    def reject_refused(self, proof):
        self.lease.validate_refused(proof)
        def no_stages():
            for name in ('guardian.open.json', 'guardian.closed.json', 'guardian.unknown.json',
                         'guardian.finish.json', 'identify.permit.json', 'program.permit.json',
                         'identify.intent.json', 'program.intent.json'):
                if os.path.lexists(self.output / name):
                    raise ValueError('open refusal conflicts with native activity evidence')
        no_stages()
        if self.helper.wait(timeout=2) != 0 or self.inspect(proof['native_pid_start_token']):
            raise ValueError('native refusal exit is not verified')
        evidence = dict(refusal=proof, native_exit_verified=True, approval_id=self.lease.record['approval_id'])
        self.fpga.native.receipt(self.output / 'guardian.refusal-verified.json', evidence)
        self.event(dict(kind='uart-refused', **evidence))  # Mandatory SQL recording before any guard removal.
        no_stages()
        if self.fpga._read_receipt(self.output / 'guardian.refused.json') != proof:
            raise ValueError('native refusal receipt changed after recording')
        self.lease.release_refused(proof, verify_native_exit=lambda identity: not self.inspect(identity))
        raise NativeBusy(evidence | dict(guard_released=True))

    def permit(self, stage):
        self.lease.check()
        path = self.output / (stage + '.request.json')
        self.fpga.native.receipt(path, self.requests[stage])
        self.fpga.native.receipt(self.output / (stage + '.permit.json'),
            dict(token=self.lease.token, stage=stage, request_sha256=digest(path)))

    def descriptor(self):
        if not self.opened:
            raise ValueError('native reservation has no OPEN proof')
        return dict(plan_sha256=self.approved['plan_sha256'], output=str(self.output),
                    record=self.lease.record, config_sha256=digest(self.output / 'guardian.request.json'))

    @classmethod
    def attach(cls, approved, descriptor, authorization, convert, *, completing=False):
        from . import fpga_program as fpga, physical_uart as uart
        validate_descriptor(approved, descriptor, authorization)
        self = cls.__new__(cls)
        self.fpga, self.approved, self.convert = fpga, approved, convert
        self.output = Path(approved['output'])
        self.lease = uart.Lease.attach(approved['root'], approved['spec']['uart_port'], descriptor['record'])
        self.requests = read(self.output / 'guardian.request.json')['requests']
        self.helper, self.opened = None, True
        if not self.inspect():
            raise ValueError('queued native guardian no longer alive; no recovery adoption')
        if completing:
            result = fpga._read_receipt(self.output / 'result.json')
            if (result.get('status') not in ('PASS', 'CANCELLED') or result.get('release_deferred') is not True
                    or result.get('hold') is not True):
                raise ValueError('only known deferred terminal execution can complete')
            return self
        # Explicit once-only queue consumption, not an interrupted-run reattach.
        with (self.output / 'guardian.attached.json').open('x') as stream:
            json.dump(dict(token=self.lease.token, plan_sha256=approved['plan_sha256']), stream)
            stream.flush()
            os.fsync(stream.fileno())
        return self

    def inspect(self, identity=None):
        from uuid import uuid4
        path = self.output / ('guardian.inspect-' + uuid4().hex + '.json')
        self.fpga._tool(self.approved['spec']['native_python'])
        identity = identity or self.lease.record['native_pid_start_token']
        self.fpga.native.receipt(path, dict(identity=identity,
            guardian_sha256=self.approved['guardian_sha256'], helper_sha256=self.approved['helper_sha256'],
            helper_path=self.convert(self.fpga.HELPER)))
        completed = subprocess.run([self.approved['spec']['native_python']['path'], '-I', '-B',
            self.convert(Path(__file__).resolve()), '--inspect', self.convert(path)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        if completed.returncode != 0:
            raise ValueError('native guardian identity inspection failed')
        result = self.fpga._read_receipt(path.with_suffix('.result.json'))
        if result.get('identity') != identity or type(result.get('alive')) is not bool:
            raise ValueError('invalid native identity inspection receipt')
        return result['alive']

    def exited(self):
        if self.helper is not None and self.helper.poll() is not None:
            return True
        return not self.inspect()

    def close_native(self):
        self.lease.check()
        self.fpga.native.receipt(self.output / 'guardian.finish.json',
                                 dict(token=self.lease.token, operation='finish'))
        if self.helper is not None and self.helper.wait(timeout=2) != 0:
            raise ValueError('native guardian exit failed; ownership remains reserved')
        deadline = time.monotonic() + 3
        while self.inspect():
            if time.monotonic() >= deadline:
                raise ValueError('native guardian exit not verified')
            time.sleep(.02)
        closed = self.fpga._read_receipt(self.output / 'guardian.closed.json')
        self.lease._proof(closed, 'CLOSED')
        if closed['native_pid_start_token'] != self.lease.record['native_pid_start_token']:
            raise ValueError('native close identity mismatch')
        return dict(closed=closed, native_exit_verified=True)

    def release_guard(self, completion):
        if (completion != dict(closed=self.fpga._read_receipt(self.output / 'guardian.closed.json'),
                               native_exit_verified=True) or self.inspect()):
            raise ValueError('native completion or exit evidence changed')
        closed = completion['closed']
        self.lease.release(closed, verify_native_exit=lambda identity:
            identity == self.lease.record['native_pid_start_token'])
        return completion

    def finish(self):
        return self.release_guard(self.close_native())


def validate_descriptor(approved, descriptor, authorization):
    from . import physical_uart as uart
    if (set(descriptor) != {'plan_sha256', 'output', 'record', 'config_sha256'}
            or descriptor['plan_sha256'] != approved['plan_sha256']
            or descriptor['output'] != approved['output']
            or descriptor['record']['approval_id'] != authorization
            or digest(Path(approved['output']) / 'guardian.request.json') != descriptor['config_sha256']):
        raise ValueError('reservation is not bound to this approved campaign')
    uart.Lease.attach(approved['root'], approved['spec']['uart_port'], descriptor['record'])


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--inspect':
        inspect_main(sys.argv[2])
    elif len(sys.argv) == 2:
        main(sys.argv[1])
    else:
        raise SystemExit('internal guardian requires one approved request')
