"""Persistent, atomic SOF records. Original receipts remain original receipts.

Only this publisher creates manifests. Catalog readers hash every captured file
again; programming consumes those captured bytes, not a path checked earlier.
"""
import datetime as dt
import fcntl
import json
import math
import threading
import time
import os
import shutil
from pathlib import Path
import tempfile

from ownership import Refused
from catalog import COMMIT, HEX, Item, canonical, digest, read_file, queue_receipt

SCHEMA = 'bench.sof-library.v1'
MAX_PROOFS = 1024
MAX_BYTES = 128 * 1024 * 1024


def default_root():
    return Path.home() / 'sof/nand2anything'


def relative(name):
    if not isinstance(name, str) or not name or Path(name).is_absolute() or any(
            p in ('', '.', '..') for p in name.split('/')):
        raise ValueError('proof path must be a safe relative path')
    return name


def utc(seconds):
    if type(seconds) not in (int, float):
        raise ValueError('build date requires finite numeric seconds')
    try:
        if not math.isfinite(seconds):
            raise ValueError('build date requires finite numeric seconds')
        return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).isoformat().replace('+00:00', 'Z')
    except (OverflowError, OSError) as exc:
        raise ValueError('build date outside supported UTC range') from exc


def timestamp(value):
    if value is None:
        return 'unknown'
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None or parsed.utcoffset() != dt.timedelta(0):
        raise ValueError('built_at requires UTC; unknown dates must be null')
    return parsed.strftime('%Y%m%dT%H%M%SZ')



def make_record(project, board, device, source, image, proofs, provenance, *, built_at=None,
                build_date_text=None, imported_at=None):
    if not COMMIT.fullmatch(source):
        raise ValueError('full measured source required')
    timestamp(built_at)
    if not image or len(image) > MAX_BYTES or not 1 <= len(proofs) <= MAX_PROOFS:
        raise ValueError('bounded image and provenance required')
    if sum(map(len, proofs.values())) + len(image) > MAX_BYTES:
        raise ValueError('library record exceeds size bound')
    return dict(schema=SCHEMA, project=project, board=board, device=device, source=source,
                image_sha256=digest(image), image_bytes=len(image), built_at=built_at,
                build_date_text=build_date_text, imported_at=imported_at, provenance=provenance,
                files={relative(name): digest(data) for name, data in sorted(proofs.items())})


def validate(record, image, proofs, board, registry):
    project = record['project']
    if (record.get('schema') != SCHEMA or record.get('board') != board
            or record.get('device') != registry.board(board).device
            or board not in registry.projects.get(project, {}).get('boards', {})):
        raise ValueError('library schema/project/board/device mismatch')
    if (not image or record.get('image_sha256') != digest(image) or record.get('image_bytes') != len(image)
            or not COMMIT.fullmatch(record.get('source', ''))):
        raise ValueError('library image/source identity mismatch')
    timestamp(record.get('built_at'))
    if set(record['files']) != set(proofs) or any(digest(data) != record['files'][name] for name, data in proofs.items()):
        raise ValueError('library provenance digest mismatch')
    if not isinstance(record.get('provenance'), dict) or not isinstance(record['provenance'].get('tool'), str):
        raise ValueError('tool provenance text required')
    kind = record['provenance']['kind']
    if kind == 'queue-schema1':
        receipt = json.loads(proofs['receipt.json'])
        queue_receipt(receipt, image, project, board, registry)
        if receipt['commit'] != record['source'] or utc(receipt['built']) != record['built_at']:
            raise ValueError('library receipt source/date mismatch')
        for check in receipt['gate']['checks']:
            value = json.loads(proofs['build/' + relative(check['file'])])[check['key']]
            if value != check['equals']:
                raise ValueError('retained queue gate output mismatch')
    elif kind in ('retained-616', 'retained-617'):
        from retained_library import verify
        verify(record, image, proofs, registry)
    else:
        raise ValueError('unrecognized library provenance; image is unverified')


class PublicationCancelled(Exception):
    """Cancellation won before the immutable commit was reserved."""


class Publication:
    """Thread-safe arbitration; the mutex protects no filesystem operations."""
    def __init__(self):
        self._mutex = threading.Lock()
        self.cancelled = threading.Event()
        self.committing = False

    def cancel(self):
        with self._mutex:
            if not self.committing:
                self.cancelled.set()

    def check(self):
        if self.cancelled.is_set():
            raise PublicationCancelled('cancelled before library commit')

    def commit(self):
        with self._mutex:
            self.check()
            self.committing = True


class Library:
    def __init__(self, root=None):
        self.root = Path(root).expanduser().absolute() if root is not None else default_root()

    def publish(self, record, image, proofs, registry, *, publication=None, lock_timeout=30.0):
        """Validate, fsync and rename under a short metadata lock; never overwrite."""
        publication = publication or Publication()
        publication.check()
        validate(record, image, proofs, record['board'], registry)
        raw = canonical(record)
        identity = digest(raw)
        name = f'{timestamp(record["built_at"])}-{record["source"][:12]}-{digest(image)[:12]}-{identity}'
        target = self.root / record['project'] / record['board'] / name
        for parent in (target.parent, *target.parent.parents):
            if parent.is_symlink():
                raise ValueError('library symlinks are refused')
        target.parent.mkdir(parents=True, exist_ok=True)
        lock = os.open(self.root / '.publish.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            deadline = time.monotonic() + lock_timeout
            while True:
                publication.check()
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError('SOF library publication lock deadline exceeded')
                    publication.cancelled.wait(min(0.05, remaining))
            if target.exists():
                existing, existing_image, existing_proofs = self.read(target)
                if canonical(existing) != raw or existing_image != image or existing_proofs != proofs:
                    raise ValueError('immutable library record collision or tampering')
                publication.commit()
                return target
            with tempfile.TemporaryDirectory(prefix='.pending-', dir=target.parent) as temporary:
                pending = Path(temporary)
                for name, data in {'image.sof': image, 'manifest.json': raw,
                                   **{'provenance/' + relative(k): v for k, v in proofs.items()}}.items():
                    publication.check()
                    path = pending / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open('xb') as stream:
                        stream.write(data)
                        stream.flush()
                        os.fsync(stream.fileno())
                # Sync child directories before publishing their parent entry.
                for directory in [p for p in pending.rglob('*') if p.is_dir()] + [pending]:
                    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                publication.commit()
                pending.rename(target)
                try:
                    fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                except OSError:
                    # A failed final flush is not a successful publication. Under
                    # this lock only this call can have created this exact target.
                    shutil.rmtree(target)
                    raise
            return target
        finally:
            os.close(lock)

    def read(self, directory):
        raw = read_file(directory / 'manifest.json')
        record = json.loads(raw)
        if not directory.name.endswith('-' + digest(canonical(record))):
            raise ValueError('immutable manifest identity mismatch')
        files = record['files']
        if not isinstance(files, dict) or not 1 <= len(files) <= MAX_PROOFS:
            raise ValueError('bounded provenance map required')
        proofs = {}
        total = len(raw)
        image = read_file(directory / 'image.sof')
        total += len(image)
        for name, sha in files.items():
            if not isinstance(sha, str) or not HEX.fullmatch(sha):
                raise ValueError('provenance SHA-256 required')
            data = read_file(directory / 'provenance' / relative(name))
            total += len(data)
            if total > MAX_BYTES:
                raise ValueError('library record exceeds size bound')
            proofs[name] = data
        return record, image, proofs

    def images(self, board, registry):
        if not self.root.exists():
            return []
        for parent in (self.root, *self.root.parents):
            if parent.is_symlink():
                raise Refused('admission', 'library symlinks are refused')
        lock = os.open(self.root / '.publish.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Refused('busy', 'SOF library publication in progress; refresh') from exc
            return self._images(board, registry)
        finally:
            os.close(lock)

    def _images(self, board, registry):
        result = []
        for path in sorted(self.root.rglob('*.sof')):
            parts = path.relative_to(self.root).parts
            if any(p.startswith('.') for p in parts):
                continue
            # Other boards are visible with mismatch reasons, never filename-trusted.
            item = Item('', path.name, parts[0] if len(parts) >= 3 else 'unknown')
            pieces = [str(path.relative_to(self.root)).encode()]
            item.metadata = dict(origin='library', built_at=None, board=None, device=None, source=None,
                                 image_sha256=None, build_date_text=None, imported_at=None)
            try:
                image = read_file(path)
                pieces.append(image)
                raw = read_file(path.parent / 'manifest.json')
                pieces.append(raw)
                record, captured, proofs = self.read(path.parent)
                if path.name != 'image.sof' or captured != image:
                    raise ValueError('library manifest names image.sof only')
                pieces.extend(proofs.values())
                item.project = record['project'] if isinstance(record['project'], str) else 'unknown'
                item.metadata.update({key: record.get(key) if isinstance(record.get(key), str) else None for key in
                                      ('board', 'device', 'source', 'built_at', 'build_date_text', 'imported_at', 'image_sha256')})
                item.label = f'{item.project} {record["board"]} {record["source"][:12]}'
                validate(record, image, proofs, board, registry)
                pieces.append(canonical(registry.projects[item.project]['boards'][board]))
                provenance = dict(record['provenance'], source=record['source'], proof_sha256=digest(raw))
                item.content = dict(image=image, provenance=provenance)
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                item.reasons.append(dict(category='admission', reason=str(exc)))
            item.id = 'image-' + digest(b''.join(bytes.fromhex(digest(p)) for p in pieces))
            result.append(item)
        return result


def capture_queue(job, tree, registry, clock):
    """Capture original schema1 plus available project evidence before tree deletion."""
    tree = Path(tree)
    image = read_file(tree / job.flow['sof'])
    receipt = dict(schema_version=1, project=job.project, board=job.board, device=job.device,
                   commit=job.commit, image=Path(job.flow['sof']).name, image_sha256=digest(image),
                   gate=dict(verdict='pass', exit_status=job.returncode, checks=job.flow.get('checks', [])),
                   flow=job.flow['argv'], job=job.id, built=clock())
    proofs = {'receipt.json': canonical(receipt)}
    names = {c['file'] for c in job.flow.get('checks', [])}
    # Reports and project manifests are compact durable evidence, not build databases.
    for path in (tree / 'workdir').rglob('*'):
        if path.is_file() and (path.name in ('inputs.json', 'evidence.json', 'compile.json', 'source.json')
                               or path.suffix in ('.rpt', '.summary', '.tsv')):
            names.add(str(path.relative_to(tree)))
    for name in sorted(names):
        proofs['build/' + relative(name)] = read_file(tree / name)
        if Path(name).name == 'compile.json':
            report = json.loads(proofs['build/' + name])
            for member in report.get('report_sha256', {}):
                report_path = str(Path(name).parent / relative(member))
                data = read_file(tree / report_path)
                if digest(data) != report['report_sha256'][member]:
                    raise ValueError('compile report digest mismatch')
                proofs['build/' + report_path] = data
    # Original launcher is retained; source/input proofs are optional for schema1.
    for argument in job.flow['argv']:
        if argument.endswith('.py') and (tree / argument).is_file():
            proofs['source/' + relative(argument)] = read_file(tree / argument)
    record = make_record(job.project, job.board, job.device, job.commit, image, proofs,
                         dict(kind='queue-schema1', tool='see original build evidence'), built_at=utc(receipt['built']))
    validate(record, image, proofs, job.board, registry)
    return record, image, proofs
