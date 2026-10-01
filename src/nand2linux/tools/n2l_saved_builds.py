"""Bounded, transport-free saved build validation and measured copy estimates.

All filesystem methods run in the console's background job, never frame polling.
The existing durable result.json is the index; absolute paths are checked, not rebased.
"""
import json
import math
import os
from pathlib import Path
import re
import stat
import uuid
from . import n2l_workbench as host


READY_DIGEST_HEX = 8


def ready_name(source, sha256):
    """Ready and Inbox basename stem: sanitized program name plus a SHA-256 prefix."""
    program = re.sub('[^A-Za-z0-9_-]', '-', Path(source).stem)[:64] or 'program'
    return f'{program}-{sha256[:READY_DIGEST_HEX]}'


class SavedBuilds:
    def __init__(self, root=None):
        self.root = Path(root or host.WORKDIR / 'host-builds').absolute()

    @property
    def ready(self):
        return self.root.parent / 'ready'

    def executable(self, path):
        """Validate exact bytes without requiring this application's build history."""
        path = Path(path).absolute()
        return dict(host.validate_elf(self.read(path, host.ELF_LIMIT)),
                    status='validated', artifact=str(path))

    def publish(self, result):
        """Publish an independent snapshot atomically, without replacing any name.

        The name is the program plus a short SHA-256 prefix, so it stays short
        when copied into the guest Inbox. result.json remains the provenance
        owner, linked by that digest; no second metadata index is kept in sync.
        """
        source = Path(result['artifact'])
        data = self.read(source, host.ELF_LIMIT)
        checked = host.validate_elf(data)
        if any(result.get(k) != v for k, v in checked.items()):
            raise host.WorkbenchError('build artifact changed before publication')
        self.ready.mkdir(parents=True, exist_ok=True)
        base = ready_name(result['source'], checked['sha256'])
        name = base + '.elf'
        with host.source_directory(self.ready) as fd:
            temporary = '.publish-' + uuid.uuid4().hex
            out = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            try:
                with os.fdopen(out, 'wb') as stream:
                    stream.write(data)
                    stream.flush()
                    os.fchmod(stream.fileno(), 0o500)
                    os.fsync(stream.fileno())
                for collision in range(4096):
                    name = base + (f'-{collision}' if collision else '') + '.elf'
                    try:
                        os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                        os.fsync(fd)
                        return self.ready / name
                    except FileExistsError:
                        try:
                            if self.read(self.ready / name, host.ELF_LIMIT) == data:
                                return self.ready / name
                        except (OSError, ValueError):
                            pass
                raise host.WorkbenchError('Ready publication exceeds 4096 name collisions')
            finally:
                os.unlink(temporary, dir_fd=fd)

    def populate_ready(self, cancelled):
        """Expose every intact historical ELF, even if its source/SDK has changed."""
        self.ready.mkdir(parents=True, exist_ok=True)
        try:
            with host.source_directory(self.root) as fd, os.scandir(fd) as scan:
                names = []
                for entry in scan:
                    if len(names) >= 4096:
                        raise host.WorkbenchError('saved store exceeds 4096 entries')
                    names.append(entry.name)
        except FileNotFoundError:
            return
        for name in sorted(names):
            if cancelled.is_set():
                raise host.WorkbenchError('Ready discovery cancelled')
            if re.fullmatch('[0-9a-f]{32}', name):
                try:
                    self.publish(self.metadata(name))
                except (OSError, ValueError):
                    continue  # originals remain accessible through ordinary navigation

    def read(self, path, limit):
        with host.source_directory(path.parent) as parent:
            # Anchor the regular read to the no-follow directory descriptor.
            return host.regular_bytes(Path(f'/proc/self/fd/{parent}') / path.name, limit)

    def metadata(self, identifier):
        if not isinstance(identifier, str) or not re.fullmatch('[0-9a-f]{32}', identifier):
            raise host.WorkbenchError('invalid saved build id')
        folder = self.root / identifier
        value = json.loads(self.read(folder / 'result.json', 16384))
        if (not isinstance(value, dict) or value.get('status') != 'validated' or
                value.get('artifact') != str(folder / 'hello') or
                not isinstance(value.get('source'), str) or
                type(value.get('bytes')) is not int or not 52 <= value['bytes'] <= host.ELF_LIMIT):
            raise host.WorkbenchError('Rebuild needed: invalid saved metadata or moved artifact')
        for key in ('source_sha256', 'sdk_sha256', 'sha256'):
            if not isinstance(value.get(key), str) or not re.fullmatch('[0-9a-f]{64}', value[key]):
                raise host.WorkbenchError('Rebuild needed: invalid saved identity')
        return value

    def validate(self, identifier, manifest, *, sdk=None):
        value = self.metadata(identifier)
        if not manifest:
            raise host.WorkbenchError('Rebuild needed: configure SDK')
        with host.source_directory(Path(manifest).absolute().parent):
            sdk = sdk or host.verify_sdk(manifest)
        if sdk.identity != value['sdk_sha256']:
            raise host.WorkbenchError('Rebuild needed: SDK changed')
        source = Path(value['source'])
        if not source.is_absolute() or host.digest(host.source_bytes(source)) != value['source_sha256']:
            raise host.WorkbenchError('Rebuild needed: source changed')
        if host.digest(self.read(self.root / identifier / 'hello.c', host.SOURCE_LIMIT)) != value['source_sha256']:
            raise host.WorkbenchError('Rebuild needed: source snapshot changed')
        elf = host.validate_elf(self.read(self.root / identifier / 'hello', host.ELF_LIMIT))
        if any(value.get(key) != expected for key, expected in elf.items()):
            raise host.WorkbenchError('Rebuild needed: ELF changed')
        return value

    def discover(self, manifest, cancelled):
        try:
            with host.source_directory(self.root) as fd:
                with os.scandir(fd) as scan:
                    entries = []
                    for entry in scan:
                        if len(entries) >= 4096:
                            raise host.WorkbenchError('saved store exceeds 4096 entries')
                        entries.append((entry.name, entry.stat(follow_symlinks=False)))
        except FileNotFoundError:
            return []
        rows, sdk, sdk_error = {}, None, None
        try:
            if not manifest:
                raise host.WorkbenchError('configure SDK')
            with host.source_directory(Path(manifest).absolute().parent):
                sdk = host.verify_sdk(manifest)
        except (OSError, ValueError) as exc:
            sdk_error = str(exc)
        for name, info in sorted(entries, key=lambda x: (x[1].st_mtime_ns, x[0]), reverse=True):
            if cancelled.is_set():
                raise host.WorkbenchError('saved discovery cancelled')
            if not re.fullmatch('[0-9a-f]{32}', name) or not stat.S_ISDIR(info.st_mode):
                continue
            try:
                value = self.metadata(name)
            except (OSError, ValueError):
                continue  # failed/incomplete/malformed builds never become candidates
            row = dict(id=name, name=host.display_name(Path(value['source']).stem),
                       source=value['source'], sdk_sha256=value['sdk_sha256'], bytes=value['bytes'],
                       built_at=info.st_mtime, status='Ready to copy', reason='Source and SDK current')
            try:
                if sdk_error:
                    raise host.WorkbenchError(sdk_error)
                self.validate(name, manifest, sdk=sdk)
            except (OSError, ValueError) as exc:
                row.update(status='Rebuild needed', reason=str(exc))
                try:
                    row['bytes'] = len(self.read(self.root / name / 'hello', host.ELF_LIMIT))
                except (OSError, ValueError):
                    row['bytes'] = None
            key = value['source'], value['sdk_sha256']
            if key not in rows or (rows[key]['status'] != 'Ready to copy' and row['status'] == 'Ready to copy'):
                rows[key] = row
        return list(rows.values())


class CopyEstimates:
    """Session-local last 16 successful payload samples, partitioned by transport.

    Only comparable (half to twice the requested bytes) completed uploads train
    estimates. No baud-to-rate conversion, bootstrap or approval duration.
    """
    def __init__(self):
        self.samples = []

    def completed(self, key, size, seconds):
        if type(size) is not int or size <= 0 or not math.isfinite(seconds) or seconds <= 0:
            return
        self.samples.append((key, size, seconds))
        self.samples = self.samples[-16:]

    def estimate(self, key, size, acknowledged=0):
        samples = [s / n for k, n, s in self.samples if k == key and size / 2 <= n <= size * 2]
        if not samples:
            return 'Transfer estimate unavailable (no comparable completed copy)'
        remaining = max(0, size - acknowledged)
        low, high = min(samples) * remaining, max(samples) * remaining
        return f'About {low:.1f}–{high:.1f}s transfer only (measured copies)'
