"""Persistent COM reservation primitives compatible with the Linux console.

No CLI, subprocess, serial writes, line configuration or automatic release.
The programming guardian must own NativeHandle until the programmer's entire
owned process tree is terminal; UI/supervisor EOF must not close that handle.
Lease.release requires matching native CLOSED evidence plus verified owner exit.
UNKNOWN records require separate manual inspection, never late automatic release.

This module alone is NOT an integrated guardian and makes no JTAG exclusion
claim. CreateFile itself restores prior serial settings according to Windows;
absence of SetCommState/EscapeCommFunction calls does not prove zero electrical
effects when a serial driver opens/closes a port.
https://learn.microsoft.com/en-us/windows/win32/devio/communications-resource-handles
https://learn.microsoft.com/en-us/windows/win32/devio/modification-of-communications-resource-settings
"""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading


class Busy(RuntimeError):
    """No waiting, takeover, stale-record deletion or automatic retry."""


class NativeOpenRefused(Busy):
    """Native-only proof that CreateFile refused without returning a handle."""
    def __init__(self, proof):
        self.proof = proof
        super().__init__('native COM sharing/access refused; no handle acquired')


def canonical_port(port):
    if not isinstance(port, str) or not re.fullmatch(r'(?:\\\\\.\\)?COM[1-9][0-9]*', port, re.I):
        raise ValueError('explicit Windows COM number required')
    return port.rsplit('\\', 1)[-1].upper()


def ownership_directory(root):
    """Same shared namespace as n2l_console.ownership_directory, no TUI imports."""
    root = Path(root).resolve(strict=True)
    common = root / '.git'
    if common.is_file():
        marker = common.read_text().strip()
        if not marker.startswith('gitdir: '):
            raise ValueError('invalid worktree git marker')
        gitdir = (root / marker[8:]).resolve(strict=True)
        common = (gitdir / (gitdir / 'commondir').read_text().strip()).resolve(strict=True)
    if not common.is_dir():
        raise ValueError('shared repository identity unavailable')
    return common.parent / 'workdir/n2l-console-owners'


def _no_links(path):
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError('ownership path contains a symlink')


def _read(path):
    _no_links(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 16384:
            raise ValueError('ownership record must be bounded regular JSON')
        data = stream.read(16385)
    return json.loads(data)


def _sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _identity(value, token):
    if not isinstance(value, str) or not re.fullmatch(r'[1-9][0-9]*:[0-9a-f]+:' + re.escape(token), value):
        raise ValueError('native PID/creation/token identity mismatch')
    return value


class Lease:
    """A local reservation, never proof that a native COM handle is open."""
    def __init__(self, root, port, *, approval_id):
        if not isinstance(approval_id, str) or not approval_id:
            raise ValueError('bound campaign approval identity required')
        self.port = canonical_port(port)
        self.directory = ownership_directory(root)
        self.path = self.directory / (self.port + '.json')
        self.guest_path = self.directory / ('guest-' + hashlib.sha256(os.fsencode(self.port)).hexdigest() + '.json')
        self.token = secrets.token_hex(16)
        self.lock = threading.Lock()
        self.record = dict(port=self.port, token=self.token, state='RESERVED',
                           approval_id=approval_id, owner='shared-physical-programmer')
        _no_links(self.directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self._check_guest()
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError as error:
            raise Busy(f'{self.port}: existing native owner or unresolved ownership') from error
        try:
            with os.fdopen(fd, 'w') as stream:
                json.dump(self.record, stream, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            _sync(self.directory)
            # A guest quarantine may have appeared while the native guard was
            # being acquired. Keep the guard and refuse native start in that race.
            self._check_guest()
        except BaseException:
            raise  # Existing/partial guard deliberately remains fail-closed.

    def _check_guest(self):
        if os.path.lexists(self.guest_path):
            raise Busy(f'{self.port}: Linux guest ownership is unresolved')

    @classmethod
    def attach(cls, root, port, record):
        """Known OPEN queued reservation only; server must authorize the campaign.

        This never repairs, adopts or deletes an uncertain ownership record.
        """
        if record.get('state') != 'OPEN':
            raise Busy('only a known OPEN reservation can attach')
        self = cls.__new__(cls)
        self.port = canonical_port(port)
        self.directory = ownership_directory(root)
        self.path = self.directory / (self.port + '.json')
        self.guest_path = self.directory / ('guest-' + hashlib.sha256(os.fsencode(self.port)).hexdigest() + '.json')
        self.token = record['token']
        self.record = dict(record)
        self.lock = threading.Lock()
        self.check()
        return self

    def check(self):
        if _read(self.path) != self.record:
            raise Busy('native ownership record changed; manual inspection required')
        self._check_guest()

    def _update(self, **changes):
        self.check()
        record = self.record | changes
        # Retain the same guard inode: O_EXCL consumers remain blocked even if a
        # recorder fails during this update. Malformed records are never unlocked.
        fd = os.open(self.path, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'w') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError('ownership record replaced')
            json.dump(record, stream, sort_keys=True)
            stream.truncate()
            stream.flush()
            os.fsync(stream.fileno())
        self.record = record

    def begin_native(self):
        with self.lock:
            if self.record['state'] != 'RESERVED':
                raise ValueError('native launch is once-only')
            self._update(state='STARTING')
            return dict(port=self.port, token=self.token, approval_id=self.record['approval_id'])

    def opened(self, proof):
        with self.lock:
            if self.record['state'] != 'STARTING':
                raise ValueError('unexpected native open proof')
            self._proof(proof, 'OPEN')
            self._update(state='OPEN', native_pid_start_token=proof['native_pid_start_token'])

    def _proof(self, proof, state):
        if (not isinstance(proof, dict) or set(proof) != {'port', 'token', 'state', 'native_pid_start_token'}
                or proof['port'] != self.port or proof['token'] != self.token or proof['state'] != state):
            raise ValueError('native receipt mismatch')
        _identity(proof['native_pid_start_token'], self.token)

    def unknown(self, reason):
        with self.lock:
            if not isinstance(reason, str) or not reason:
                raise ValueError('uncertainty reason required')
            self._update(state='UNKNOWN', reason=reason)

    def release(self, closed, *, verify_native_exit):
        with self.lock:
            self.check()
            if self.record['state'] != 'OPEN':
                raise ValueError('only a verified open lease can complete; UNKNOWN needs manual inspection')
            self._proof(closed, 'CLOSED')
            if closed['native_pid_start_token'] != self.record['native_pid_start_token']:
                raise ValueError('close belongs to another native owner')
            if not callable(verify_native_exit) or verify_native_exit(closed['native_pid_start_token']) is not True:
                raise Busy('native owner exit not verified; resource remains reserved')
            self.check()
            self.path.unlink()
            _sync(self.directory)
            self.record = self.record | dict(state='RELEASED')

    def validate_refused(self, proof):
        self.check()
        if (self.record['state'] != 'STARTING' or not isinstance(proof, dict)
                or set(proof) != {'port', 'token', 'state', 'native_pid_start_token', 'winerror'}
                or proof['port'] != self.port or proof['token'] != self.token
                or proof['state'] != 'NO_HANDLE_ACQUIRED' or type(proof['winerror']) is not int
                or proof['winerror'] not in (5, 32)):
            raise ValueError('definite matching native open refusal required')
        _identity(proof['native_pid_start_token'], self.token)

    def release_refused(self, proof, *, verify_native_exit):
        with self.lock:
            self.validate_refused(proof)
            if not callable(verify_native_exit) or verify_native_exit(proof['native_pid_start_token']) is not True:
                raise Busy('refused native guardian exit remains unverified')
            self.validate_refused(proof)
            self.path.unlink()
            _sync(self.directory)
            self.record = self.record | dict(state='RELEASED')


class NativeHandle:
    """Native guardian-only exclusive handle, with no destructor or EOF policy.

    The caller must persist OPEN/CLOSED proofs and keep this guardian alive until
    programmer descendants finish. Merely dropping this Python object does not
    close the native handle. Process termination still causes OS handle closure;
    persistent Lease UNKNOWN must block access after any guardian uncertainty.
    """
    def __init__(self, port, token, *, authorize):
        if os.name != 'nt':
            raise ValueError('native Windows execution required')
        self.port = canonical_port(port)
        if not isinstance(token, str) or not re.fullmatch('[0-9a-f]{32}', token) or not callable(authorize):
            raise ValueError('bound token and authorization callback required')
        authorize(self.port, token)
        from ctypes import wintypes
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                           ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        self.kernel.CreateFileW.restype = wintypes.HANDLE
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.CloseHandle.restype = wintypes.BOOL
        self.kernel.GetCurrentProcess.restype = wintypes.HANDLE
        self.kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        self.kernel.GetProcessTimes.restype = wintypes.BOOL
        stamps = [wintypes.FILETIME() for _ in range(4)]
        if not self.kernel.GetProcessTimes(self.kernel.GetCurrentProcess(), *(ctypes.byref(x) for x in stamps)):
            raise OSError('cannot establish native guardian identity')
        created = (stamps[0].dwHighDateTime << 32) | stamps[0].dwLowDateTime
        self.identity = f'{os.getpid()}:{created:x}:{token}'
        # GENERIC_READ|GENERIC_WRITE, share=0, non-inheritable, OPEN_EXISTING.
        # No ReadFile/WriteFile, PurgeComm, SetCommState or modem-line operation.
        self.handle = self.kernel.CreateFileW('\\\\.\\' + self.port, 0xC0000000, 0, None, 3, 0, None)
        if self.handle in (None, ctypes.c_void_p(-1).value):
            error = ctypes.get_last_error()
            # ERROR_ACCESS_DENIED does not identify another owner, but both
            # refusal codes prove this CreateFile call returned no COM handle.
            # https://learn.microsoft.com/en-us/windows/win32/debug/system-error-codes--0-499-
            if self.handle == ctypes.c_void_p(-1).value and error in (5, 32):
                raise NativeOpenRefused(dict(port=self.port, token=token, state='NO_HANDLE_ACQUIRED',
                    native_pid_start_token=self.identity, winerror=error))
            raise Busy('native COM open rejected; busy, missing or inaccessible; no retry')
        self.token = token
        self.closed = False

    def proof(self, state='OPEN'):
        return dict(port=self.port, token=self.token, state=state, native_pid_start_token=self.identity)

    def close(self, expected_identity):
        if expected_identity != self.identity or self.closed:
            raise ValueError('close identity mismatch or repeated close')
        if not self.kernel.CloseHandle(self.handle):
            raise OSError('native COM close failed; retain UNKNOWN reservation')
        self.closed = True
        return self.proof('CLOSED')
