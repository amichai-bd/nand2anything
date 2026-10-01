"""Bounded, transport-free Files workspace planning.

This module never opens the serial device.  It freezes host source bytes before a
copy and maps both directions to the two fixed destinations.  The application
must revalidate destination identities and session authority before publication.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import PurePosixPath
import stat


HOST_DESTINATION = 'dropbox'
FPGA_INBOX = '/tmp/n2l-inbox'
MAX_FILES = 64
MAX_DEPTH = 8
MAX_FILE_BYTES = 256 * 1024  # relay and mailbox v2 Files sessions
# Largest per-file limit any session may negotiate (mailbox v3 HELLO `limit=`);
# host snapshots are bounded by it before the session limit is known.
MAX_NEGOTIATED_FILE_BYTES = 1024 * 1024
MAX_BATCH_BYTES = 1024 * 1024
MAX_HOST_ENTRIES = 4096
MAX_NODES = 256


class WorkspaceError(ValueError):
    """A refused selection or plan; no destination has been modified."""


def component(name: str) -> str:
    if (not isinstance(name, str) or name in ('', '.', '..') or '/' in name or
            '\x00' in name or name.startswith('.n2l-') or len(os.fsencode(name)) > 255):
        raise WorkspaceError('invalid or reserved filename')
    return name


def relative(name: str) -> tuple[str, ...]:
    if not isinstance(name, str) or not name or name.startswith('/'):
        raise WorkspaceError('relative path required')
    parts = tuple(name.split('/'))
    if len(parts) > MAX_DEPTH + 1:
        raise WorkspaceError('folder depth exceeds 8')
    return tuple(component(part) for part in parts)


def guest_path(path: str) -> str:
    if not isinstance(path, str) or not path.startswith('/') or '\x00' in path:
        raise WorkspaceError('canonical absolute FPGA path required')
    value = PurePosixPath(path)
    if str(value) != path or '..' in value.parts or len(os.fsencode(path)) > 4095:
        raise WorkspaceError('canonical absolute FPGA path required')
    return path


def file_limit(controls) -> int:
    """The active Files session's per-file limit: what its v3 HELLO negotiated, else 256 KiB."""
    limit = getattr(controls, 'file_limit', None)
    if type(limit) is int and MAX_FILE_BYTES <= limit <= MAX_NEGOTIATED_FILE_BYTES:
        return limit
    return MAX_FILE_BYTES


def limit_text(limit: int) -> str:
    return f'{limit // (1024 * 1024)} MiB' if limit % (1024 * 1024) == 0 else f'{limit // 1024} KiB'


def check_limit(sizes, limit: int) -> None:
    """Refuse a selection before any transfer when one file exceeds the session limit."""
    if any(size > limit for size in sizes):
        raise WorkspaceError(f'file exceeds the active {limit_text(limit)} Files limit')


@dataclass(frozen=True)
class FileItem:
    relative: str
    size: int
    sha256: str
    data: bytes | None = None

    def __post_init__(self):
        relative(self.relative)
        if type(self.size) is not int or not 0 <= self.size <= MAX_NEGOTIATED_FILE_BYTES:
            raise WorkspaceError(f'file exceeds {limit_text(MAX_NEGOTIATED_FILE_BYTES)}')
        if (not isinstance(self.sha256, str) or len(self.sha256) != 64 or
                any(c not in '0123456789abcdef' for c in self.sha256)):
            raise WorkspaceError('canonical SHA-256 required')
        if self.data is not None and (len(self.data) != self.size or
                                      hashlib.sha256(self.data).hexdigest() != self.sha256):
            raise WorkspaceError('source snapshot digest mismatch')


@dataclass(frozen=True)
class CopyChoice:
    source: str
    target: str
    choice: str  # create, replace, rename, skip
    expected: tuple[int, int, int, int, int, str] | None = None  # dev, ino, size, times, digest


@dataclass(frozen=True)
class CopyPlan:
    side: str
    source_directory: str
    destination: str
    files: tuple[FileItem, ...]
    choices: tuple[CopyChoice, ...]
    bytes: int

    @property
    def conflicts(self):
        return tuple(c for c in self.choices if c.choice == 'review')


class WorkspaceState:
    """One active source side; cursor movement alone does not check a file."""

    def __init__(self, host_root):
        self.host_root = str(host_root)
        self.host_directory = self.host_root
        self.fpga_directory = '/'
        self.active = None
        self.checked: dict[str, set[str]] = {'host': set(), 'fpga': set()}
        self.progress = 'No copy running'
        self.receipts: list[dict] = []

    def toggle(self, side, name):
        if side not in self.checked:
            raise WorkspaceError('unknown file pane')
        component(name)
        other = 'fpga' if side == 'host' else 'host'
        self.checked[other].clear()
        selected = self.checked[side]
        if name in selected:
            selected.remove(name)
        else:
            selected.add(name)
        self.active = side if selected else None

    def navigate(self, side, directory):
        if side == 'host':
            self.host_directory = str(directory)
        elif side == 'fpga':
            self.fpga_directory = guest_path(directory)
        else:
            raise WorkspaceError('unknown file pane')
        self.checked[side].clear()
        if self.active == side:
            self.active = None

    def selected(self):
        return tuple(sorted(self.checked[self.active], key=os.fsencode)) if self.active else ()


def _open_dir(parent: int, name: str) -> int:
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                   dir_fd=parent)


def _read_file(parent: int, name: str, limit: int = MAX_FILE_BYTES) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC,
                 dir_fd=parent)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
            raise WorkspaceError(f'regular file within {limit_text(limit)} required')
        data = bytearray()
        while len(data) <= limit:
            chunk = os.read(fd, min(65536, limit + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        after = os.fstat(fd)
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if (len(data) != before.st_size or len(data) > limit or
                (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns,
                 before.st_ctime_ns) !=
                (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns,
                 after.st_ctime_ns) or
                (current.st_dev, current.st_ino) != (before.st_dev, before.st_ino)):
            raise WorkspaceError('source changed during snapshot')
        return bytes(data)
    finally:
        os.close(fd)


def host_tree(root: os.PathLike[str] | str, selections: tuple[str, ...],
              limit: int = MAX_FILE_BYTES) -> tuple[tuple[FileItem, ...], tuple[str, ...]]:
    """Freeze selected drop-box files/folders with descriptor-relative no-follow reads.

    ``limit`` bounds each file; a caller that freezes before its Files session
    exists passes MAX_NEGOTIATED_FILE_BYTES and applies check_limit once known."""
    if not selections or len(selections) > MAX_FILES or len(set(selections)) != len(selections):
        raise WorkspaceError('select 1..64 distinct files or folders')
    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    files: list[FileItem] = []
    directories: list[str] = []
    total = 0
    nodes = 0

    def descend(parent: int, name: str, rel: str, depth: int):
        nonlocal total, nodes
        nodes += 1
        if nodes > MAX_NODES:
            raise WorkspaceError('copy exceeds 256 visited entries')
        if depth > MAX_DEPTH:
            raise WorkspaceError('folder depth exceeds 8')
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if stat.S_ISREG(info.st_mode):
            data = _read_file(parent, name, limit)
            total += len(data)
            if len(files) >= MAX_FILES or total > MAX_BATCH_BYTES:
                raise WorkspaceError('copy exceeds 64 files or 1 MiB')
            files.append(FileItem(rel, len(data), hashlib.sha256(data).hexdigest(), data))
        elif stat.S_ISDIR(info.st_mode):
            directories.append(rel)
            child = _open_dir(parent, name)
            try:
                names = os.listdir(child)
                if len(names) > MAX_HOST_ENTRIES:
                    raise WorkspaceError('directory exceeds 4096 entries')
                for entry in sorted(names, key=os.fsencode):
                    component(entry)
                    descend(child, entry, rel + '/' + entry, depth + 1)
            finally:
                os.close(child)
        else:
            raise WorkspaceError('links and special files cannot be copied')

    try:
        for selected in selections:
            parts = relative(selected)
            parent = os.dup(root_fd)
            try:
                for part in parts[:-1]:
                    child = _open_dir(parent, part)
                    os.close(parent)
                    parent = child
                descend(parent, parts[-1], selected, len(parts) - 1)
            finally:
                os.close(parent)
    finally:
        os.close(root_fd)
    names = [item.relative for item in files] + directories
    if len(set(names)) != len(names):
        raise WorkspaceError('selection overlaps a selected folder')
    return tuple(files), tuple(directories)


def host_manifest(root: os.PathLike[str] | str, selections: tuple[str, ...]) -> tuple[FileItem, ...]:
    """Compatibility projection for callers that need only regular file snapshots."""
    return host_tree(root, selections)[0]


def plan(side: str, source_directory: str, files: tuple[FileItem, ...],
         existing: dict[str, tuple[int, int, int, int] | None]) -> CopyPlan:
    if side not in ('host', 'fpga') or not files or len(files) > MAX_FILES:
        raise WorkspaceError('invalid copy source')
    if side == 'fpga':
        guest_path(source_directory)
    total = sum(item.size for item in files)
    if total > MAX_BATCH_BYTES or len({item.relative for item in files}) != len(files):
        raise WorkspaceError('copy exceeds bound or has duplicate targets')
    destination = FPGA_INBOX if side == 'host' else HOST_DESTINATION
    choices = tuple(CopyChoice(item.relative, item.relative,
                               'review' if item.relative in existing else 'create',
                               existing.get(item.relative)) for item in files)
    return CopyPlan(side, source_directory, destination, files, choices, total)


def resolve(plan_value: CopyPlan, decisions: dict[str, tuple[str, str | None]]) -> CopyPlan:
    """Apply one explicit replace/rename/skip decision per colliding file."""
    required = {choice.source for choice in plan_value.conflicts}
    if set(decisions) != required:
        raise WorkspaceError('one decision per collision required')
    occupied = {choice.target for choice in plan_value.choices if choice.choice == 'create'}
    result = []
    for choice in plan_value.choices:
        if choice.choice != 'review':
            result.append(choice)
            continue
        decision, new_name = decisions[choice.source]
        if decision == 'rename':
            component(new_name)
            target = str(PurePosixPath(choice.target).with_name(new_name))
            if target in occupied or target == choice.target:
                raise WorkspaceError('renamed destination already in plan')
            occupied.add(target)
            result.append(CopyChoice(choice.source, target, 'rename'))
        elif decision in ('replace', 'skip') and new_name is None:
            result.append(CopyChoice(choice.source, choice.target, decision, choice.expected))
        else:
            raise WorkspaceError('choose Replace, Rename or Skip')
    return CopyPlan(plan_value.side, plan_value.source_directory, plan_value.destination,
                    plan_value.files, tuple(result), plan_value.bytes)
