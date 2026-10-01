"""Isolated worker-side file service; no UART, process launch or wire allocation.

All methods are serialized in a filesystem worker, NEVER the Pump loop. The
future IPC/scheduler integration owns wall deadlines; syscalls here may block.
"""
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import stat
import uuid

from src.nand2linux.tools import n2l_live

CHUNK = min(128, n2l_live.PAYLOAD - 64)
MAX_UPLOAD = 256 * 1024


class ServiceError(ValueError):
    pass


def integer(value, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ServiceError('integer out of bounds')
    return value


def guest_path(value):
    if (not isinstance(value, str) or not value or '\0' in value or
            len(os.fsencode(value)) > 4095):
        raise ServiceError('invalid guest path')
    path = PurePosixPath(value)
    if not path.is_absolute() or '..' in path.parts or str(path) != value:
        raise ServiceError('canonical absolute guest path required')
    return path


HOST_VIEW = PurePosixPath('/host')       # the one directory users see: read-only, noexec for Linux
HOST_WRITE = PurePosixPath('/.host-rw')  # hidden rw view of the same tmpfs; only the relay worker uses it
INBOX = PurePosixPath('/tmp/n2l-inbox')  # fixed writable guest destination; RAM-backed


RESERVED_PREFIX = '.n2l-'  # worker temporaries and the activation probe live under this prefix


def offered_write(value):
    """Host-owned area: the UI offers /host/NAME; the mount makes it read-only for Linux."""
    path = guest_path(value)
    if path == HOST_VIEW or not path.is_relative_to(HOST_VIEW):
        raise ServiceError('write UI offers paths below /host only')
    if any(part.startswith(RESERVED_PREFIX) for part in path.relative_to(HOST_VIEW).parts):
        raise ServiceError(f'basenames starting with {RESERVED_PREFIX} are reserved')
    return path


def write_path(value):
    """Wire path for a write offered below /host: the same name under the worker's rw view."""
    return HOST_WRITE / offered_write(value).relative_to(HOST_VIEW)


def inbox_write(value):
    """A published file below the fixed writable Inbox, never an arbitrary guest path."""
    path = guest_path(value)
    if path == INBOX or not path.is_relative_to(INBOX):
        raise ServiceError('FPGA copy destination must be below the Inbox')
    if any(part.startswith(RESERVED_PREFIX) for part in path.relative_to(INBOX).parts):
        raise ServiceError('reserved Inbox basename')
    return path


def inbox_stage(value):
    """One private, random staging basename used only for approved replacements."""
    path = guest_path(value)
    if path.parent != INBOX or not re.fullmatch(r'\.n2l-stage-[0-9a-f]{32}', path.name):
        raise ServiceError('invalid Inbox staging path')
    return path


def visible_path(value):
    """Guest path a user may list or read; the hidden rw view is never offered."""
    path = guest_path(value)
    if path == HOST_WRITE or path.is_relative_to(HOST_WRITE):
        raise ServiceError('internal mount; use /host')
    return path


HOST_AREA_MOUNT = f'^tmpfs {HOST_VIEW} tmpfs ro,noexec,'
HOST_WRITE_MOUNT = f'^tmpfs {str(HOST_WRITE).replace(".", "[.]")} tmpfs rw,'  # literal dot in the grep regex


def host_area_commands():
    """Checked shell steps run before the relay launches; each must exit 0 with the expected output.

    A pre-existing plain /host or /.host-rw (no mount) fails the activation: nothing is bound over
    unknown directories. Re-activation on a boot that already holds the exact mounts is accepted.
    Root can still remount deliberately; this prevents accidental Linux writes, not a hostile root.
    Linux copies files out of /host wherever it likes (for example /tmp) before editing or running.
    """
    establish = (f"if grep -q '{HOST_AREA_MOUNT}' /proc/mounts && grep -q '{HOST_WRITE_MOUNT}' /proc/mounts; "
                 f"then :; else test ! -e {HOST_VIEW} && test ! -e {HOST_WRITE} && "
                 f"mkdir -p {HOST_VIEW} {HOST_WRITE} && mount -t tmpfs -o size=4m tmpfs {HOST_WRITE} && "
                 f"mount -o bind {HOST_WRITE} {HOST_VIEW} && mount -o remount,bind,ro,noexec {HOST_VIEW}; fi")
    return [
        (establish, b''),
        (f"grep -c '{HOST_AREA_MOUNT}' /proc/mounts", 1),
        (f"grep -c '{HOST_WRITE_MOUNT}' /proc/mounts", 1),
        (f'test {HOST_VIEW} -ef {HOST_WRITE}', b''),
        # Real write probes: BusyBox `test -w` answers true for root without asking the kernel.
        (f'p=$(mktemp {HOST_WRITE}/.n2l-probe-XXXXXX) && '
         f"(trap 'rm -f \"$p\"' EXIT; printf probe > \"$p\" && "
         f'test "$(cat {HOST_VIEW}/${{p##*/}})" = probe && '
         f'! (: > {HOST_VIEW}/${{p##*/}}) 2>/dev/null)', b''),
        # Inbox is ordinary writable guest RAM storage; refuse a substituted
        # link or pre-existing directory with surprising ownership/permissions.
        (f'test ! -L {INBOX} && '
         f'(test -d {INBOX} || mkdir -m 700 {INBOX}) && '
         f'set -- $(ls -ldn {INBOX}) && '
         f'test "$1" = drwx------ && test "$3" = 0', b''),
        (f'p=$(mktemp {INBOX}/.n2l-probe-XXXXXX) && '
         f"(trap 'rm -f \"$p\"' EXIT; printf probe > \"$p\" && "
         f'test "$(cat "$p")" = probe)', b''),
    ]


class AtomicFile:
    """Linux syscall adapter for an owned worker. Tests use only local workdir.

    link publication never replaces a name. Parent directory is held by fd;
    no assumption of a security sandbox or exclusive access by other processes.
    """
    def __init__(self, parent, name):
        if not isinstance(name, str) or name in ('', '.', '..') or '/' in name or '\0' in name:
            raise ServiceError('one destination basename required')
        self.parent = os.open(Path(parent), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        self.name, self.temporary = name, '.n2l-' + uuid.uuid4().hex + '.tmp'
        self.fd = None
        self.published = False
        self.written = 0
        self.digest = hashlib.sha256()
        try:
            self.fd = os.open(self.temporary, os.O_RDWR | os.O_CREAT | os.O_EXCL |
                              os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=self.parent)
            info = os.fstat(self.fd)
            self.identity = (info.st_dev, info.st_ino)
        except BaseException:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
            os.close(self.parent)
            self.parent = None
            raise

    def write(self, data):
        count = os.write(self.fd, data)
        self.digest.update(data[:count])
        self.written += count
        return count

    def verify_identity(self):
        info = os.stat(self.temporary, dir_fd=self.parent, follow_symlinks=False)
        held = os.fstat(self.fd)
        if (not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != self.identity or
                (held.st_dev, held.st_ino) != self.identity or held.st_size != self.written):
            raise ServiceError('temporary identity changed; no cleanup')
        digest = hashlib.sha256()
        for offset in range(0, self.written, 4096):
            data = os.pread(self.fd, min(4096, self.written-offset), offset)
            if len(data) != min(4096, self.written-offset):
                raise ServiceError('temporary short read; no cleanup')
            digest.update(data)
        if digest.digest() != self.digest.digest():
            raise ServiceError('temporary content changed; no cleanup')
        # This check plus link/unlink is not atomic against another root writer.

    def mode(self, mode):
        if type(mode) is not int or mode not in (0o600, 0o700):
            raise ServiceError('explicit0600/0700 mode required')
        self.verify_identity()
        os.fchmod(self.fd, mode)
        os.fsync(self.fd)

    def retarget(self, name):
        if (not isinstance(name, str) or name in ('', '.', '..') or '/' in name or
                '\0' in name or len(os.fsencode(name)) > 255):
            raise ServiceError('one bounded basename required')
        self.name = name

    def seal(self):
        self.verify_identity()
        os.fsync(self.fd)

    def publish(self):
        self.verify_identity()
        os.link(self.temporary, self.name, src_dir_fd=self.parent,
                dst_dir_fd=self.parent, follow_symlinks=False)
        self.published = True
        self.verify_identity()
        os.unlink(self.temporary, dir_fd=self.parent)
        os.fsync(self.parent)
        os.close(self.fd)
        self.fd = None
        os.close(self.parent)
        self.parent = None

    def abort(self):
        """Never delete published/uncertain or replaced/content-modified paths."""
        try:
            if self.parent is not None and not self.published:
                self.verify_identity()
                os.unlink(self.temporary, dir_fd=self.parent)
        finally:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
            if self.parent is not None:
                os.close(self.parent)
                self.parent = None


class Upload:
    """One credit, incremental digest, explicit publication; no retry API.

    submit/step operate within a serialized worker. step performs at most one
    data write; seal/publish/abort are bounded *sequences* of potentially blocking
    syscalls and must stay outside the Pump. External worker timeout means UNKNOWN.
    """
    def __init__(self, store, session, transfer, length, sha256):
        self.session = integer(session, 1, 2**64-1)
        self.transfer = integer(transfer, 1, 2**32-1)
        self.length = integer(length, 0, MAX_UPLOAD)
        if not isinstance(sha256, str) or not re.fullmatch('[0-9a-f]{64}', sha256):
            raise ServiceError('canonical SHA256 required')
        self.store, self.expected = store, sha256
        self.state, self.offset, self.sequence = 'RECEIVING', 0, 0
        self.pending, self.written = None, 0
        self.digest = hashlib.sha256()

    @property
    def credit(self):
        return int(self.state == 'RECEIVING' and self.pending is None and self.offset < self.length)

    def _identity(self, session, transfer):
        if type(session) is not int or type(transfer) is not int or (session, transfer) != (self.session, self.transfer):
            raise ServiceError('stale session/transfer')

    def submit(self, session, transfer, sequence, offset, data):
        self._identity(session, transfer)
        if not self.credit:
            if self.state == 'RECEIVING':
                self.state = 'FAILED'
            raise ServiceError('no chunk credit')
        if (type(sequence) is not int or sequence != self.sequence or type(offset) is not int or
                offset != self.offset or type(data) is not bytes or not 1 <= len(data) <= CHUNK or
                offset + len(data) > self.length):
            self.state = 'FAILED'
            raise ServiceError('chunk sequence/offset/length mismatch')
        self.pending, self.written = data, 0

    def step(self):
        if self.state != 'RECEIVING' or self.pending is None:
            raise ServiceError('no writable chunk')
        try:
            count = self.store.write(self.pending[self.written:])
            integer(count, 1, len(self.pending)-self.written)
        except Exception:
            self.state = 'FAILED'
            raise
        self.written += count
        if self.written == len(self.pending):
            self.digest.update(self.pending)
            self.offset += len(self.pending)
            self.sequence += 1
            self.pending = None
            return (self.sequence, self.offset)  # ACK only after full chunk write
        return None

    def seal(self):
        if self.state != 'RECEIVING' or self.pending is not None or self.offset != self.length:
            raise ServiceError('incomplete transfer')
        if self.digest.hexdigest() != self.expected:
            self.state = 'FAILED'
            raise ServiceError('SHA256 mismatch')
        try:
            self.store.seal()
        except Exception:
            self.state = 'FAILED'
            raise
        self.state = 'SEALED'

    def publish(self):
        if self.state != 'SEALED':
            raise ServiceError('explicit sealed publication required')
        self.state = 'PUBLISHING'
        try:
            self.store.publish()
        except FileExistsError:
            self.state = 'CONFLICT'
            raise
        except Exception:
            self.store.published = True  # conservative no-path-cleanup on ambiguity
            self.state = 'UNKNOWN'
            raise
        self.state = 'COMPLETE'

    def mode(self, mode):
        if self.state != 'SEALED':
            raise ServiceError('sealed upload required')
        self.store.mode(mode)

    def retarget(self, name):
        if self.state != 'CONFLICT':
            raise ServiceError('explicit conflict required')
        self.store.retarget(name)
        self.state = 'SEALED'

    def uncertain(self):
        self.store.published = True  # no pathname cleanup when publication is uncertain
        self.state = 'UNKNOWN'  # never reclaim credit or replay after lost reply

    def cancel(self):
        if self.state in ('PUBLISHING', 'UNKNOWN', 'COMPLETE'):
            raise ServiceError('publication outcome cannot be cancelled or replayed')
        try:
            self.store.abort()
        except Exception:
            self.state = 'UNKNOWN'
            raise
        self.pending = None
        self.state = 'CANCELLED'


class ReadFile:
    """Worker-only bounded range reader; no /host restriction on read paths.

    Offset zero supports non-seekable files when Linux permits the open/read.
    Special/proc reads may block: the future worker supervisor owns the deadline.
    No claim of a coherent snapshot if another process changes the file.
    """
    def __init__(self, path, *, offset=0, length=MAX_UPLOAD):
        integer(offset, 0, 2**63-1)
        self.remaining = integer(length, 1, MAX_UPLOAD)
        self.offset, self.sequence = offset, 0
        self.digest = hashlib.sha256()
        self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            if offset:
                os.lseek(self.fd, offset, os.SEEK_SET)
        except BaseException:
            self.close()
            raise

    def next(self):
        if self.fd is None:
            raise ServiceError('read closed; no replay')
        data = os.read(self.fd, min(CHUNK, self.remaining))
        sequence, offset = self.sequence, self.offset
        self.digest.update(data)
        self.sequence += 1
        self.offset += len(data)
        self.remaining -= len(data)
        done = not data or not self.remaining
        if done:
            self.close()
        return {'sequence': sequence, 'offset': offset, 'data': data,
                'done': done, 'sha256': self.digest.hexdigest() if done else None}

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
