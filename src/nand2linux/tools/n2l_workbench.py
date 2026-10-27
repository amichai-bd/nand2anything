"""Offline HOST browser and static Linux C build adapter; never opens a transport."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass, field
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import selectors
import signal
import stat
import struct
import subprocess
import threading
import time
import unicodedata

WORKDIR = Path(__file__).resolve().parents[3] / 'workdir'
SOURCE_LIMIT = 1024 * 1024
ELF_LIMIT = 256 * 1024
MEMORY_LIMIT = 1024 * 1024


class WorkbenchError(ValueError):
    """An unavailable or failed operation; never an eligible build result."""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def display_name(name):
    return ''.join(c if not unicodedata.category(c).startswith('C') else
                   (f'\\x{ord(c):02x}' if ord(c) < 256 else f'\\u{ord(c):04x}')
                   for c in name)


@dataclass(frozen=True)
class HostEntry:
    name: str
    display: str
    kind: str
    size: int


def browse(directory, *, offset=0, limit=100):
    """Explicit bounded directory listing; symlinks and special files aren't read."""
    if type(offset) is not int or offset < 0 or not 1 <= limit <= 200:
        raise WorkbenchError('invalid browser page')
    entries = []
    with os.scandir(directory) as scan:
        for item in scan:
            if len(entries) == 4096:
                raise WorkbenchError('directory exceeds 4096 entries; select a smaller directory')
            info = item.stat(follow_symlinks=False)
            kind = ('symlink' if stat.S_ISLNK(info.st_mode) else
                    'directory' if stat.S_ISDIR(info.st_mode) else
                    'file' if stat.S_ISREG(info.st_mode) else 'special')
            entries.append(HostEntry(item.name, display_name(item.name), kind, info.st_size))
    entries.sort(key=lambda entry: os.fsencode(entry.name))
    return entries[offset:offset + limit], len(entries)


def regular_bytes(path, maximum):
    """NOFOLLOW/nonblocking open protects against a leaf replaced with a FIFO."""
    return _regular_read(path, maximum, None)[0]


@contextmanager
def source_directory(path):
    """Walk an absolute source directory without following any symlink.

    Source navigation has no Files transfer tree-depth policy. Each descriptor
    anchors the next open, including when a directory is concurrently renamed.
    """
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise WorkbenchError('absolute source path without parent components required')
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def source_bytes(path):
    """Bounded regular C snapshot, with no-follow checks on every component."""
    path = Path(path).absolute()
    if path.suffix != '.c':
        raise WorkbenchError('select one .c source file')
    with source_directory(path.parent) as parent:
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > SOURCE_LIMIT:
                raise WorkbenchError('regular file within size limit required')
            data = stream.read(SOURCE_LIMIT + 1)
            after = os.fstat(stream.fileno())
        current = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        identity = lambda st: (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        if len(data) != before.st_size or identity(before) != identity(after) or identity(before) != identity(current):
            raise WorkbenchError('source changed during read')
        return data


def regular_slice(path, offset, length):
    """Bounded local preview range; returns bytes and descriptor-verified file size."""
    if type(offset) is not int or not 0 <= offset <= 2**63-1:
        raise WorkbenchError('invalid preview offset')
    if type(length) is not int or not 1 <= length <= 65536:
        raise WorkbenchError('preview length must be 1..65536')
    return _regular_read(path, length, offset)


def _regular_read(path, maximum, offset):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or (offset is None and before.st_size > maximum):
            raise WorkbenchError('regular file within size limit required')
        if offset is not None:
            if offset > before.st_size:
                raise WorkbenchError('preview offset exceeds file size')
            stream.seek(offset)
        expected = before.st_size if offset is None else min(maximum, before.st_size-offset)
        data = stream.read(maximum + 1 if offset is None else expected)
        after = os.fstat(stream.fileno())
    current = os.stat(path, follow_symlinks=False)
    if (len(data) > maximum or len(data) != expected or
            (current.st_dev, current.st_ino) != (before.st_dev, before.st_ino) or
            (before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
            (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
        raise WorkbenchError('file changed during read')
    return data, before.st_size


class HostBrowser:
    """Transport-free drop-box browser; navigation stays below its initial root."""
    def __init__(self, directory):
        self.root = Path(directory).absolute()
        self.directory = self.root
        self.selected = None
        self.selected_sha256 = None
        self.selected_data = None  # regular-file data snapshot for Files :upload-data (any suffix)
        self.selected_data_sha256 = None
        self.selected_data_bytes = None

    def page(self, offset=0, limit=100):
        from .n2l_files_store import HostStore
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 200:
            raise WorkbenchError('invalid browser page')
        with HostStore(self.root) as store:
            entries = [HostEntry(name, display_name(name), kind, size)
                       for name, kind, size in store.list_dir(self._relative_dir())]
        return entries[offset:offset + limit], len(entries)

    def enter(self, name):
        path = self._child(name)
        from .n2l_files_store import HostStore
        with HostStore(self.root) as store:
            if store.kind(self._relative_child(name))[0] != 'directory':
                raise WorkbenchError('select a directory, not a link or special file')
        self.directory = path
        self.selected = self.selected_data = None

    def parent(self):
        if self.directory != self.root:
            self.directory = self.directory.parent
            self.selected = self.selected_data = None

    def select(self, name):
        # Any failed new selection invalidates the old candidate.
        self.selected = self.selected_sha256 = None
        if self.directory != self.root:
            raise WorkbenchError('Build source must be at the drop-box root')
        path = self._child(name)
        if path.suffix != '.c':
            raise WorkbenchError('select one .c source file')
        data, _ = self.read(name, SOURCE_LIMIT)
        self.selected, self.selected_sha256 = path, digest(data)
        return path

    def select_data(self, name):
        """Snapshot any regular file (empty allowed) within the 256 KiB workbench profile."""
        self.selected_data = self.selected_data_sha256 = self.selected_data_bytes = None
        path = self._child(name)
        try:
            data, _ = self.read(name, ELF_LIMIT)
        except WorkbenchError as exc:
            raise WorkbenchError('data file must be a regular file within the 256 KiB workbench profile') from exc
        self.selected_data, self.selected_data_sha256, self.selected_data_bytes = path, digest(data), len(data)
        return path

    def _child(self, name):
        if not isinstance(name, str) or not name or name in ('.', '..') or '/' in name or '\x00' in name:
            raise WorkbenchError('one browser entry name required')
        return self.directory / name

    def _relative_dir(self):
        return self.directory.relative_to(self.root).as_posix() if self.directory != self.root else ''

    def _relative_child(self, name):
        self._child(name)
        return '/'.join(part for part in (self._relative_dir(), name) if part)

    def read(self, name, maximum, offset=None):
        from .n2l_files_store import HostStore
        with HostStore(self.root) as store:
            return store.read(self._relative_child(name), maximum, offset)


def _relative(value):
    if not isinstance(value, str) or not value or '\x00' in value:
        raise WorkbenchError('nonempty relative SDK path required')
    path = PurePosixPath(value)
    if path.is_absolute() or '..' in path.parts or str(path) != value:
        raise WorkbenchError('noncanonical SDK path')
    return value


def _link_target(link):
    # Python 3.13+ resolve() no longer raises on loops, so detect them with a
    # strict walk; a dangling link stays allowed and resolves lexically.
    try:
        return Path(os.path.realpath(link, strict=True))
    except FileNotFoundError:
        return link.resolve()
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise WorkbenchError('SDK symlink loops') from error
        raise


@dataclass(frozen=True)
class SDK:
    manifest: Path
    identity: str
    root: Path
    sysroot: Path
    roles: dict = field(repr=False)


def verify_sdk(manifest):
    """Verify the complete SDK, including schema2's pinned internal link layout."""
    manifest = Path(manifest).absolute()
    raw = regular_bytes(manifest, 4 * 1024 * 1024)
    try:
        data = json.loads(raw)
        schema = data['schema']
        targets = ('riscv32-linux-musl', 'riscv32-buildroot-linux-musl') if schema == 2 else ('riscv32-linux-musl',)
        if (type(schema) is not int or schema not in (1, 2) or data['target'] not in targets or
                data['abi'] != 'ilp32' or data['isa'] != 'rv32ima_zicsr_zifencei' or
                data['compiler_kind'] != 'gcc' or not data['provenance']):
            raise WorkbenchError('unsupported or unproven SDK profile')
        root = Path(data['root'])
        if not root.is_absolute() or not root.is_dir() or root.resolve() != root:
            raise WorkbenchError('canonical absolute SDK root required')
        files, roles = data['files'], data['roles']
        links = data['symlinks'] if schema == 2 else {}
        required = {'compiler', 'linker', 'assembler', 'cc1', 'stdio', 'libc',
                    'libgcc', 'crt1', 'crti', 'crtn', 'crtbegin', 'crtend'}
        if (not isinstance(files, dict) or not files or not isinstance(links, dict) or
                not isinstance(roles, dict) or not required <= roles.keys()):
            raise WorkbenchError('incomplete SDK manifest')
        actual, actual_links = set(), {}
        for parent, dirs, names in os.walk(root, followlinks=False):
            for name in dirs + names:
                p = Path(parent) / name
                if p.is_symlink():
                    if schema == 1:
                        raise WorkbenchError('schema1 SDK must be normalized without symlinks')
                    relative = p.relative_to(root).as_posix()
                    target = os.readlink(p)
                    if (Path(target).is_absolute() or not _link_target(p).is_relative_to(root)):
                        raise WorkbenchError('SDK symlink escapes root')
                    actual_links[relative] = target
                    if len(actual_links) > 50000:
                        raise WorkbenchError('SDK link inventory exceeds 50000 entries')
            for name in names:
                p = Path(parent) / name
                if p != manifest and not p.is_symlink():
                    actual.add(p.relative_to(root).as_posix())
                    if len(actual) > 50000:
                        raise WorkbenchError('SDK inventory exceeds 50000 files')
        if actual != set(files):
            raise WorkbenchError('SDK inventory differs from pinned files')
        if actual_links != links:
            raise WorkbenchError('SDK symlink inventory differs from pinned links')
        for name, expected in files.items():
            p = root / _relative(name)
            # Stream large compiler binaries rather than loading the SDK in memory.
            if not isinstance(expected, str) or len(expected) != 64:
                raise WorkbenchError('invalid SDK hash')
            h = hashlib.sha256()
            fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > 512 * 1024 * 1024:
                    raise WorkbenchError('SDK contains a special file')
                while block := stream.read(1024 * 1024):
                    h.update(block)
            if h.hexdigest() != expected:
                raise WorkbenchError(f'SDK hash mismatch: {name}')
        resolved = {key: root / _relative(value) for key, value in roles.items()}
        for path in resolved.values():
            real = path.resolve()
            if not real.is_relative_to(root) or real.relative_to(root).as_posix() not in files:
                raise WorkbenchError('SDK role does not resolve to a pinned file')
        for key in ('compiler', 'linker', 'assembler', 'cc1'):
            if not os.access(resolved[key], os.X_OK):
                raise WorkbenchError(f'SDK tool is not executable: {key}')
        sysroot = root / _relative(data['sysroot'])
        if not sysroot.is_dir() or sysroot.resolve() != sysroot:
            raise WorkbenchError('canonical SDK sysroot required')
        # Buildroot GCC selects its pinned crti/crtn copies from the GCC runtime.
        sysroot_roles = ('stdio', 'libc', 'crt1', 'crti', 'crtn') if schema == 1 else ('stdio', 'libc', 'crt1')
        for key in sysroot_roles:
            if not resolved[key].resolve().is_relative_to(sysroot):
                raise WorkbenchError(f'SDK {key} outside sysroot')
        return SDK(manifest, digest(raw), root, sysroot, resolved)
    except (KeyError, TypeError, UnicodeError, RuntimeError, json.JSONDecodeError) as exc:
        raise WorkbenchError('malformed SDK manifest') from exc


def _uleb(data, pos, end):
    value = 0
    for shift in range(0, 35, 7):
        if pos >= end:
            break
        byte = data[pos]; pos += 1
        value |= (byte & 127) << shift
        if not byte & 128:
            return value, pos
    raise WorkbenchError('malformed ELF attribute integer')


def _architecture(section):
    if not section or section[0] != 65:
        raise WorkbenchError('missing ELF attribute format')
    pos, arch = 1, None
    while pos < len(section):
        start = pos
        if pos + 4 > len(section):
            raise WorkbenchError('truncated ELF vendor attributes')
        length = struct.unpack_from('<I', section, pos)[0]
        end = start + length
        if length < 10 or end > len(section) or section[pos+4:pos+10] != b'riscv\0':
            raise WorkbenchError('unsupported ELF vendor attributes')
        pos += 10
        while pos < end:
            substart = pos
            tag, pos = _uleb(section, pos, end)
            if tag != 1 or pos + 4 > end:
                raise WorkbenchError('unsupported ELF attribute scope')
            subend = substart + struct.unpack_from('<I', section, pos)[0]
            pos += 4
            if not pos <= subend <= end:
                raise WorkbenchError('invalid ELF attribute length')
            while pos < subend:
                tag, pos = _uleb(section, pos, subend)
                if tag == 5:
                    stop = section.find(b'\0', pos, subend)
                    if stop < 0 or arch is not None:
                        raise WorkbenchError('invalid/duplicate ELF ISA attribute')
                    try:
                        arch = section[pos:stop].decode('ascii')
                    except UnicodeError as exc:
                        raise WorkbenchError('invalid ELF ISA string') from exc
                    pos = stop + 1
                elif tag in (4, 6):
                    value, pos = _uleb(section, pos, subend)
                    if (tag == 4 and value != 16) or (tag == 6 and value not in (0, 1)):
                        raise WorkbenchError('unsupported ELF stack/alignment attribute')
                else:
                    raise WorkbenchError('unsupported ELF attribute')
    import re
    if not arch or not re.fullmatch(
            r'rv32i(?:\d+p\d+)?_m(?:\d+p\d+)?_a(?:\d+p\d+)?'
            r'(?:_zicsr(?:\d+p\d+)?)?(?:_zifencei(?:\d+p\d+)?)?'
            r'(?:_zmmul1p0)?(?:_zaamo1p0)?(?:_zalrsc1p0)?', arch):
        raise WorkbenchError('ELF ISA is not RV32IMA with optional Zicsr/Zifencei and implied M/A subsets')
    return arch


def validate_elf(data):
    """Strict static RV32 profile. Attributes aren't an instruction-set proof."""
    if not 52 <= len(data) <= ELF_LIMIT:
        raise WorkbenchError('ELF size outside profile')
    fields = struct.unpack_from('<16sHHIIIIIHHHHHH', data)
    ident, kind, machine, version, entry, phoff, shoff, flags, ehsize, phsize, phnum, shsize, shnum, _ = fields
    if (ident[:7] != b'\x7fELF\x01\x01\x01' or ident[7] not in (0, 3) or
            (kind, machine, version, flags, ehsize, phsize, shsize) != (2, 243, 1, 0, 52, 32, 40) or
            not 1 <= phnum <= 32 or not 1 <= shnum <= 256 or
            phoff < 52 or shoff < 52 or phoff + phnum*32 > len(data) or
            shoff + shnum*40 > len(data)):
        raise WorkbenchError('wrong or malformed static RV32 ILP32 ELF')
    loads, memory, stack = [], 0, False
    for index in range(phnum):
        typ, off, va, _, size, mem, perm, align = struct.unpack_from('<8I', data, phoff+32*index)
        if typ in (2, 3):
            raise WorkbenchError('dynamic ELF/interpreter forbidden')
        if typ == 0x6474e551:
            if stack or perm & 1:
                raise WorkbenchError('invalid/executable GNU stack')
            stack = True
        if typ != 1:
            continue
        if (size > mem or not mem or off+size > len(data) or va+mem > 2**32 or
                perm & ~7 or perm & 3 == 3 or not perm & 4 or
                va % 4096 != off % 4096 or
                (align > 1 and (align & (align-1) or va % align != off % align))):
            raise WorkbenchError('invalid ELF load segment')
        if any(va < end and start < va+mem for start, end, _, _ in loads):
            raise WorkbenchError('overlapping ELF load segments')
        loads.append((va, va+mem, va+size, perm))
        memory += mem
    if (not stack or not loads or memory > MEMORY_LIMIT or entry % 4 or
            not any(start <= entry < file_end and perm & 1 for start, _, file_end, perm in loads)):
        raise WorkbenchError('ELF entry/memory/stack outside profile')
    attributes = []
    for index in range(shnum):
        _, typ, _, _, off, size, _, _, _, _ = struct.unpack_from('<10I', data, shoff+40*index)
        if typ != 8 and off + size > len(data):
            raise WorkbenchError('ELF section exceeds file')
        if typ == 0x70000003:
            attributes.append(data[off:off+size])
    if len(attributes) != 1:
        raise WorkbenchError('one RISC-V attributes section required')
    return {'sha256': digest(data), 'bytes': len(data), 'memory_bytes': memory,
            'entry': entry, 'isa': _architecture(attributes[0])}


@dataclass(frozen=True)
class BuildPlan:
    source: Path
    source_sha256: str
    sdk: SDK
    output: Path
    argv: tuple
    snapshot: bytes = field(repr=False)

    def summary(self):
        return {'source': str(self.source), 'source_sha256': self.source_sha256,
                'sdk_sha256': self.sdk.identity, 'output': str(self.output),
                'argv': list(self.argv), 'timeout_seconds': 30, 'operation': 'host-build-only'}


def plan_build(source, manifest, output):
    source = Path(source).absolute()
    if source.suffix != '.c':
        raise WorkbenchError('select one .c source file')
    snapshot = source_bytes(source)
    sdk = verify_sdk(manifest)
    output = Path(output).absolute()
    if (output.resolve() != output or not output.is_relative_to(WORKDIR.resolve()) or
            output == WORKDIR.resolve() or output.exists()):
        raise WorkbenchError('fresh canonical output below workdir required')
    paths = sdk.roles
    argv = (str(paths['compiler']), '--sysroot='+str(sdk.sysroot),
            '-B'+str(paths['linker'].parent)+'/', '-B'+str(paths['assembler'].parent)+'/',
            '-B'+str(paths['cc1'].parent)+'/', '-march=rv32ima_zicsr_zifencei', '-mabi=ilp32',
            '-std=c11', '-Os', '-static', '-fno-pie', '-no-pie', '-mno-relax',
            '-Wl,--no-relax,--build-id=none,-z,noexecstack,--strip-debug', '-Wall', '-Wextra', '-Werror',
            str(output/'hello.c'), '-o', str(output/'hello'))
    return BuildPlan(source, digest(snapshot), sdk, output, argv, snapshot)


def run_compiler(argv, cwd, env, cancel, *, timeout=30, log_limit=65536):
    """Bound output, time and child lifetime; only this process group is signalled."""
    if not 0 < timeout <= 30 or not 0 < log_limit <= 65536:
        raise WorkbenchError('invalid compiler resource limits')
    if cancel.is_set():
        raise WorkbenchError('build cancelled')
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True)
    deadline, count = time.monotonic()+timeout, 0
    try:
        with selectors.DefaultSelector() as selector, (cwd/'diagnostics.log').open('xb') as log:
            os.set_blocking(proc.stdout.fileno(), False)
            selector.register(proc.stdout, selectors.EVENT_READ)
            while selector.get_map() or proc.poll() is None:
                if cancel.is_set():
                    raise WorkbenchError('build cancelled')
                if time.monotonic() >= deadline:
                    raise WorkbenchError('compiler timed out')
                for key, _ in selector.select(0.02):
                    chunk = os.read(key.fd, 4096)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    remaining = log_limit-count
                    log.write(chunk[:remaining]); count += len(chunk)
                    if count > log_limit:
                        raise WorkbenchError('compiler diagnostics limit exceeded')
            if proc.returncode:
                raise WorkbenchError(f'compiler exited {proc.returncode}')
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=2)
        proc.stdout.close()
    # Final EOF/read/poll (and owned cleanup) may cross the bound without another
    # loop body. Never return successful compilation on a late or cancelled exit.
    if cancel.is_set():
        raise WorkbenchError('build cancelled')
    if time.monotonic() >= deadline:
        raise WorkbenchError('compiler timed out')


def build(plan, *, cancel=None):
    cancel = cancel if cancel is not None else threading.Event()
    if verify_sdk(plan.sdk.manifest).identity != plan.sdk.identity:
        raise WorkbenchError('SDK manifest changed; make a new plan')
    if digest(source_bytes(plan.source)) != plan.source_sha256:
        raise WorkbenchError('source changed; make a new plan')
    if plan.output.resolve() != plan.output or not plan.output.is_relative_to(WORKDIR.resolve()):
        raise WorkbenchError('output path changed')
    plan.output.mkdir(parents=True, exist_ok=False)
    (plan.output/'hello.c').write_bytes(plan.snapshot)
    (plan.output/'plan.json').write_text(json.dumps(plan.summary(), indent=2)+'\n')
    # Do not inherit CPATH, GCC_EXEC_PREFIX, LIBRARY_PATH, preload or user flags.
    env = {'PATH': str(plan.sdk.roles['compiler'].parent)+':/usr/bin:/bin',
           'LC_ALL': 'C', 'SOURCE_DATE_EPOCH': '0', 'TMPDIR': str(plan.output),
           }
    try:
        run_compiler(plan.argv, plan.output, env, cancel)
        if cancel.is_set():
            raise WorkbenchError('build cancelled')
        result = validate_elf(regular_bytes(plan.output/'hello', ELF_LIMIT))
        if digest(source_bytes(plan.source)) != plan.source_sha256:
            raise WorkbenchError('source changed during build; result is stale')
        result.update(status='validated', source=str(plan.source), source_sha256=plan.source_sha256,
                      sdk_sha256=plan.sdk.identity, artifact=str(plan.output/'hello'))
    except Exception as exc:
        (plan.output/'result.json').write_text(json.dumps({'status': 'failed', 'error': str(exc)})+'\n')
        raise
    (plan.output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='op', required=True)
    listing = sub.add_parser('browse', help='list HOST entries without reading their contents')
    listing.add_argument('directory', type=Path)
    listing.add_argument('--offset', type=int, default=0)
    for op in ('plan', 'build'):
        command = sub.add_parser(op)
        command.add_argument('source', type=Path)
        command.add_argument('--sdk', required=True, type=Path)
        command.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.op == 'browse':
            entries, total = browse(args.directory, offset=args.offset)
            value = {'side': 'HOST', 'total': total, 'entries': [vars(e) for e in entries]}
        else:
            plan = plan_build(args.source, args.sdk, args.output)
            value = plan.summary() if args.op == 'plan' else build(plan)
        print(json.dumps(value, ensure_ascii=True, indent=2))
        return 0
    except (OSError, WorkbenchError) as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=True))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
