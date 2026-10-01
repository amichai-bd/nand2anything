"""Descriptor-relative installation of verified downloads into a fixed host drop box."""
from __future__ import annotations

import hashlib
import os
import stat
import uuid

from .n2l_files_workspace import WorkspaceError, component, relative, limit_text, MAX_FILE_BYTES, MAX_DEPTH, MAX_NODES, MAX_HOST_ENTRIES

_UNCONSTRAINED = object()
MAX_DELETE_BYTES = 4 * 1024 * 1024
MAX_DELETE_TOTAL_BYTES = 16 * 1024 * 1024


class HostPublicationUncertain(WorkspaceError):
    """A host namespace mutation occurred but directory durability was not proved."""


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _bounded_names(directory_fd, *, staged=False, uncertain=False):
    """Read at most the host listing bound plus our one temporary/new name."""
    names = set()
    try:
        with os.scandir(directory_fd) as entries:
            for entry in entries:
                names.add(entry.name)
                if len(names) > MAX_HOST_ENTRIES + int(staged):
                    error = HostPublicationUncertain if uncertain else WorkspaceError
                    raise error('directory exceeds 4096 entries; inspect drop box before retry'
                                if uncertain else 'directory exceeds 4096 entries')
    except OSError as exc:
        if uncertain:
            raise HostPublicationUncertain('host folder could not be inspected; inspect drop box before retry') from exc
        raise
    return names


class HostStore:
    def __init__(self, root):
        self.root = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)

    def close(self):
        if self.root is not None:
            os.close(self.root)
            self.root = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _parent(self, path, *, create=False):
        parts = relative(path)
        parent = os.dup(self.root)
        try:
            for part in parts[:-1]:
                if create:
                    try:
                        os.mkdir(part, 0o700, dir_fd=parent)
                    except FileExistsError:
                        pass
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=parent)
                os.close(parent)
                parent = child
            return parent, component(parts[-1])
        except BaseException:
            os.close(parent)
            raise

    def inspect(self, path, limit=MAX_FILE_BYTES):
        try:
            parent, name = self._parent(path)
        except FileNotFoundError:
            return None
        try:
            try:
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return None
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                raise WorkspaceError(f'destination is not a regular file within {limit_text(limit)}')
            fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC,
                         dir_fd=parent)
            try:
                before = os.fstat(fd)
                data = bytearray()
                while len(data) <= limit:
                    chunk = os.read(fd, min(65536, limit + 1 - len(data)))
                    if not chunk: break
                    data.extend(chunk)
                after = os.fstat(fd)
                current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if (len(data) != info.st_size or identity(info) != identity(before) or
                        identity(info) != identity(after) or identity(info) != identity(current)):
                    raise WorkspaceError('destination changed during inspection')
                return identity(info) + (hashlib.sha256(data).hexdigest(),)
            finally:
                os.close(fd)
        finally:
            os.close(parent)

    def inspect_dir(self, path):
        parent, name = self._parent(path)
        try:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode):
                raise WorkspaceError('destination is not a real directory')
            return identity(info)
        finally:
            os.close(parent)

    def inspect_delete(self, path, *, expected=None):
        """Stream a bounded regular file digest for exact Delete review."""
        parent, name = self._parent(path)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC,
                         dir_fd=parent)
            try:
                before = os.fstat(fd)
                if not stat.S_ISREG(before.st_mode):
                    raise WorkspaceError('delete requires a regular file')
                if expected is not None and identity(before) != expected:
                    raise WorkspaceError('delete target changed after manifest preflight')
                if before.st_size > MAX_DELETE_BYTES:
                    raise WorkspaceError('delete file exceeds 4 MiB review bound')
                checksum = hashlib.sha256()
                count = 0
                while count < before.st_size:
                    block = os.read(fd, min(1024 * 1024, before.st_size - count))
                    if not block:
                        break
                    count += len(block)
                    checksum.update(block)
                after = os.fstat(fd)
                current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if (count != before.st_size or identity(before) != identity(after) or
                        identity(before) != identity(current)):
                    raise WorkspaceError('delete target changed during review')
                return identity(before) + (checksum.hexdigest(),)
            finally:
                os.close(fd)
        finally:
            os.close(parent)

    def kind(self, path, limit=MAX_FILE_BYTES):
        """Classify one destination without following a leaf or parent link."""
        try:
            parent, name = self._parent(path)
        except FileNotFoundError:
            return None, None
        try:
            try:
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return None, None
            if stat.S_ISDIR(info.st_mode):
                return 'directory', identity(info)
            if stat.S_ISREG(info.st_mode):
                if info.st_size > limit:
                    return 'large-file', identity(info)
                return 'file', self.inspect(path, limit)
            raise WorkspaceError('links and special destination files are not supported')
        finally:
            os.close(parent)

    def list_dir(self, path=''):
        """List a real directory through descriptors rooted at the drop box."""
        fd = os.dup(self.root)
        try:
            for part in relative(path) if path else ():
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                dir_fd=fd)
                os.close(fd)
                fd = child
            names = os.listdir(fd)
            if len(names) > 4096:
                raise WorkspaceError('directory exceeds 4096 entries')
            result = []
            for name in names:
                if name.startswith('.n2l-'):
                    continue
                component(name)
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                kind = ('symlink' if stat.S_ISLNK(info.st_mode) else
                        'directory' if stat.S_ISDIR(info.st_mode) else
                        'file' if stat.S_ISREG(info.st_mode) else 'special')
                result.append((name, kind, info.st_size))
            return sorted(result, key=lambda row: os.fsencode(row[0]))
        finally:
            os.close(fd)

    def read(self, path, maximum, offset=None):
        """Read a bounded regular file with NOFOLLOW on every component."""
        if type(maximum) is not int or not 0 < maximum <= 1024 * 1024:
            raise WorkspaceError('invalid read bound')
        if offset is not None and (type(offset) is not int or offset < 0):
            raise WorkspaceError('invalid read offset')
        parent, name = self._parent(path)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC,
                         dir_fd=parent)
            try:
                before = os.fstat(fd)
                if not stat.S_ISREG(before.st_mode) or (offset is None and before.st_size > maximum):
                    raise WorkspaceError('regular file within size limit required')
                if offset is not None:
                    if offset > before.st_size:
                        raise WorkspaceError('preview offset exceeds file size')
                    os.lseek(fd, offset, os.SEEK_SET)
                expected = before.st_size if offset is None else min(maximum, before.st_size - offset)
                data = bytearray()
                while len(data) < expected:
                    chunk = os.read(fd, expected - len(data))
                    if not chunk:
                        break
                    data.extend(chunk)
                after = os.fstat(fd)
                current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if (len(data) != expected or identity(before) != identity(after) or
                        identity(before) != identity(current)):
                    raise WorkspaceError('file changed during read')
                return bytes(data), before.st_size
            finally:
                os.close(fd)
        finally:
            os.close(parent)

    def ensure_dir(self, path, *, expected=_UNCONSTRAINED, expected_dirs=None):
        """Create a real directory, advancing reviewed parent identity only for our mkdir."""
        parent, name = self._parent(path, create=expected is _UNCONSTRAINED)
        parent_path = '/'.join(relative(path)[:-1])
        try:
            for directory, reviewed in (expected_dirs or {}).items():
                if (parent_path == directory or parent_path.startswith(directory + '/')) and (
                        reviewed is None or self.inspect_dir(directory) != reviewed):
                    raise WorkspaceError('destination folder changed after review')
            current, actual = self.kind(path)
            created = False
            before_names = _bounded_names(parent) if expected_dirs is not None and parent_path in expected_dirs else None
            if before_names is not None and current is None and len(before_names) >= MAX_HOST_ENTRIES:
                raise WorkspaceError('directory exceeds 4096 entries')
            if expected is _UNCONSTRAINED:
                if current is None:
                    os.mkdir(name, 0o700, dir_fd=parent)
                    created = True
                elif current != 'directory':
                    raise WorkspaceError('destination is not a real directory')
            elif expected is None:
                if current is not None:
                    raise WorkspaceError('destination folder appeared after planning')
                os.mkdir(name, 0o700, dir_fd=parent)
                created = True
            elif current != 'directory' or actual != expected:
                raise WorkspaceError('destination folder changed after review')
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                         dir_fd=parent)
            try:
                result = identity(os.fstat(fd))
            finally:
                os.close(fd)
            try:
                os.fsync(parent)
            except OSError as exc:
                if created:
                    raise HostPublicationUncertain('host folder may have been created; inspect drop box before retry') from exc
                raise
            try:
                same_child = self.inspect_dir(path) == result
            except (OSError, WorkspaceError):
                same_child = False
            if not same_child:
                if created:
                    raise HostPublicationUncertain('host folder changed during creation; inspect drop box before retry')
                raise WorkspaceError('destination folder changed after review')
            if created and before_names is not None:
                # A reviewed parent changes timestamps when *we* add its child.
                # Do not silently absorb another added/removed name into that update.
                if _bounded_names(parent, staged=True, uncertain=True) != before_names | {name}:
                    raise HostPublicationUncertain('host folder changed while creating child; inspect drop box before retry')
                try:
                    refreshed = self.inspect_dir(parent_path)
                    same_parent = refreshed[:2] == identity(os.fstat(parent))[:2]
                except (OSError, WorkspaceError):
                    same_parent = False
                if not same_parent:
                    raise HostPublicationUncertain('host folder was replaced during creation; inspect drop box before retry')
                expected_dirs[parent_path] = refreshed
            return result
        finally:
            os.close(parent)

    def delete_manifest(self, selections):
        """Enumerate only real files/directories and freeze one bounded delete list."""
        if not selections or len(selections) > 64 or len(set(selections)) != len(selections):
            raise WorkspaceError('select 1..64 distinct entries')
        files, directories = [], []
        nodes = 0
        total_bytes = 0

        def visit(path, depth):
            nonlocal nodes, total_bytes
            nodes += 1
            if nodes > MAX_NODES or depth > MAX_DEPTH:
                raise WorkspaceError('delete exceeds 256 entries or 8 directory levels')
            parent, name = self._parent(path)
            try:
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                if stat.S_ISREG(info.st_mode):
                    if info.st_size > MAX_DELETE_BYTES:
                        raise WorkspaceError('delete file exceeds 4 MiB review bound')
                    total_bytes += info.st_size
                    if total_bytes > MAX_DELETE_TOTAL_BYTES:
                        raise WorkspaceError('delete selection exceeds 16 MiB review bound')
                    files.append((path, identity(info)))
                elif stat.S_ISDIR(info.st_mode):
                    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                    dir_fd=parent)
                    try:
                        names = os.listdir(child)
                        if len(names) > MAX_NODES:
                            raise WorkspaceError('directory listing exceeds delete bound')
                        for entry in sorted(names, key=os.fsencode):
                            component(entry)
                            visit(path + '/' + entry, depth + 1)
                    finally:
                        os.close(child)
                    directories.append((path, self.inspect_dir(path)))
                else:
                    raise WorkspaceError('links and special files cannot be deleted')
            finally:
                os.close(parent)

        for selection in selections:
            path = '/'.join(relative(selection))
            visit(path, len(relative(path)) - 1)
        names = [p for p, _ in files] + [p for p, _ in directories]
        if len(set(names)) != len(names):
            raise WorkspaceError('selected entries overlap')
        return [(path, self.inspect_delete(path, expected=reviewed)) for path, reviewed in files], directories

    def install(self, path, data: bytes, sha256: str, *, expected=None, expected_dirs=None, limit=MAX_FILE_BYTES):
        """Publish no-replace, or replace the exact reviewed regular-file identity.

        ``expected_dirs`` is advanced after a durable publication for the
        immediate parent only; the caller carries that identity into the next
        file of the same reviewed folder batch.
        A concurrent privileged writer remains outside this contract; the
        identity is checked immediately before rename, matching the existing
        host/guest filesystem race limitation.
        """
        if (type(data) is not bytes or len(data) > limit or
                hashlib.sha256(data).hexdigest() != sha256):
            raise WorkspaceError('verified download bytes required')
        parent, name = self._parent(path, create=expected_dirs is None)
        parent_path = '/'.join(relative(path)[:-1])
        temporary = '.n2l-' + uuid.uuid4().hex + '.tmp'
        fd = None
        published = False
        try:
            for directory, reviewed in (expected_dirs or {}).items():
                if reviewed is None or self.inspect_dir(directory) != reviewed:
                    raise WorkspaceError('destination folder changed after review')
            before_names = _bounded_names(parent) if expected_dirs is not None and parent_path in expected_dirs else None
            if before_names is not None and expected is None and len(before_names) >= MAX_HOST_ENTRIES:
                raise WorkspaceError('directory exceeds 4096 entries')
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=parent)
            if before_names is not None:
                if _bounded_names(parent, staged=True) != before_names | {temporary}:
                    raise WorkspaceError('destination folder changed during staging')
                staged_parent = self.inspect_dir(parent_path)
                if staged_parent[:2] != identity(os.fstat(parent))[:2]:
                    raise WorkspaceError('destination folder replaced during staging')
            view = memoryview(data)
            while view:
                written = os.write(fd, view)
                if written <= 0:
                    raise OSError('short host destination write')
                view = view[written:]
            os.fsync(fd)
            os.close(fd)
            fd = None
            current = self.inspect(path, limit)
            if current != expected:
                raise WorkspaceError('destination changed after review')
            for directory, reviewed in (expected_dirs or {}).items():
                if self.inspect_dir(directory) != (staged_parent if directory == parent_path else reviewed):
                    raise WorkspaceError('destination folder changed after review')
            if expected is None:
                os.link(temporary, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            else:
                os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
            published = True
            if expected is None:
                try:
                    os.unlink(temporary, dir_fd=parent)
                except OSError as exc:
                    raise HostPublicationUncertain('host file was linked but temporary cleanup is uncertain; inspect drop box before retry') from exc
            try:
                os.fsync(parent)
            except OSError as exc:
                raise HostPublicationUncertain('host file was published but durability is uncertain; inspect drop box before retry') from exc
            if before_names is not None:
                final_names = before_names if expected is not None else before_names | {name}
                if _bounded_names(parent, staged=True, uncertain=True) != final_names:
                    raise HostPublicationUncertain('host folder changed during publication; inspect drop box before retry')
                try:
                    refreshed = self.inspect_dir(parent_path)
                    same_parent = refreshed[:2] == identity(os.fstat(parent))[:2]
                except (OSError, WorkspaceError):
                    same_parent = False
                if not same_parent:
                    raise HostPublicationUncertain('host folder was replaced during publication; inspect drop box before retry')
                expected_dirs[parent_path] = refreshed
            return {'path': path, 'bytes': len(data), 'sha256': sha256, 'replaced': expected is not None}
        finally:
            if fd is not None:
                os.close(fd)
            if not published:
                try:
                    os.unlink(temporary, dir_fd=parent)
                except FileNotFoundError:
                    pass
            os.close(parent)

    def delete(self, path, expected):
        """Delete only the reviewed regular-file identity, never a link or directory."""
        if expected is None:
            raise WorkspaceError('delete requires the exact reviewed file')
        parent, name = self._parent(path)
        try:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or self.inspect_delete(path) != expected:
                raise WorkspaceError('delete target changed after review')
            os.unlink(name, dir_fd=parent)
            try:
                os.fsync(parent)
            except OSError as exc:
                raise HostPublicationUncertain('host file was unlinked but durability is uncertain; inspect drop box before retry') from exc
            return {'path': path, 'deleted': True}
        finally:
            os.close(parent)

    def delete_dir(self, path, expected):
        if expected is None:
            raise WorkspaceError('directory delete needs the exact reviewed identity')
        parent, name = self._parent(path)
        try:
            # Removing reviewed children changes directory timestamps. Its
            # device/inode must remain the reviewed directory, and rmdir itself
            # refuses any new or unreviewed child.
            if self.inspect_dir(path)[:2] != expected[:2]:
                raise WorkspaceError('directory changed after review')
            os.rmdir(name, dir_fd=parent)
            try:
                os.fsync(parent)
            except OSError as exc:
                raise HostPublicationUncertain('host folder was removed but durability is uncertain; inspect drop box before retry') from exc
            return {'path': path, 'deleted': True}
        finally:
            os.close(parent)
