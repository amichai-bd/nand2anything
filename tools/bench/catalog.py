"""Read-only, content-addressed catalog. Admission returns captured bytes, never paths to trust later."""
from dataclasses import dataclass, field
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from ownership import Refused
from registry import ROOT

HEX = re.compile(r'[0-9a-f]{64}')
COMMIT = re.compile(r'[0-9a-f]{40}')
MAX_FILE = 128 * 1024 * 1024


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def read_file(path):
    path = Path(path).absolute()
    for parent in (path, *path.parents):
        if parent.is_symlink():
            raise ValueError('catalog symlinks are refused')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
            raise ValueError('bounded regular catalog file required')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            data = stream.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise ValueError('catalog file exceeds size bound')
        return data
    finally:
        os.close(fd)


def integer(value, name):
    if type(value) is not int or not 0 <= value <= 0xffffffff:
        raise ValueError(f'{name}: unsigned 32-bit integer required')
    return value



def queue_receipt(receipt, image, project, board, registry):
    """The existing schema1 admission contract, also used for durable copies."""
    flow = registry.projects[project]['boards'][board].get('synthesis')
    if not flow:
        raise ValueError('no registered synthesis flow')
    expected = dict(schema_version=1, project=project, board=board,
                    device=registry.board(board).device, image_sha256=digest(image), flow=flow['argv'])
    if any(type(receipt.get(k)) is not type(v) or receipt[k] != v for k, v in expected.items()):
        raise ValueError('receipt identity, image hash or registered flow mismatch')
    if not isinstance(receipt.get('image'), str) or Path(receipt['image']).name != receipt['image']:
        raise ValueError('receipt requires image filename')
    if not COMMIT.fullmatch(receipt.get('commit', '')) or not receipt.get('job') or not isinstance(receipt['job'], str):
        raise ValueError('receipt requires source commit and job identity')
    gate = receipt.get('gate', {})
    if gate.get('verdict') != 'pass' or type(gate.get('exit_status')) is not int or gate['exit_status'] != 0:
        raise ValueError('receipt build gate did not pass')
    if canonical(gate.get('checks')) != canonical(flow.get('checks', [])):
        raise ValueError('receipt applied checks differ from registered gates')


@dataclass
class Item:
    id: str
    label: str
    project: str
    reasons: list = field(default_factory=list)
    content: object = None
    metadata: dict = field(default_factory=dict)

    def view(self):
        return dict(id=self.id, label=self.label, project=self.project,
                    eligible=not self.reasons, reasons=list(self.reasons),
                    provenance=self.content.get('provenance') if isinstance(self.content, dict) else None, **self.metadata)


class Catalog:
    def __init__(self, registry, root=None, library=None):
        self.registry = registry
        self.library = library
        self.root = Path(root or ROOT / 'workdir/bench')

    def images(self, board):
        result = self.library.images(board, self.registry) if self.library else []
        for project, config in self.registry.projects.items():
            pair = config['boards'].get(board)
            if pair is None:
                continue
            for path in sorted((self.root / 'images' / project / board).glob('*/*.sof')):
                pieces = [str(path.relative_to(self.root)).encode()]
                item = Item('', path.name, project, metadata=dict(origin='legacy', board=board,
                    device=self.registry.board(board).device, source=None, built_at=None, image_sha256=None))
                try:
                    image = read_file(path)
                    pieces.append(image)
                    item.metadata['image_sha256'] = digest(image)
                    if (path.parent / 'external-import.json').exists():
                        from external_import import verify
                        content, proofs = verify(path.parent, board, self.registry)
                        if content['image'] != image or path.parent.name != digest(image):
                            raise ValueError('external image digest mismatch')
                        pieces.extend(proofs)
                        pieces.append(canonical(pair))
                        item.content = content
                        item.metadata['source'] = content['provenance']['source']
                        item.id = 'image-' + digest(b''.join(hashlib.sha256(p).digest() for p in pieces))
                        item.label += ' (external-import)'
                        result.append(item)
                        continue
                    raw = read_file(path.parent / 'receipt.json')
                    pieces.append(raw)
                    receipt = json.loads(raw)
                    queue_receipt(receipt, image, project, board, self.registry)
                    if receipt['image'] != path.name or not image or path.parent.name != digest(image):
                        raise ValueError('receipt filename/image directory mismatch')
                    pieces.append(canonical(pair))
                    item.content = dict(image=image, receipt=receipt)
                    item.metadata['source'] = receipt['commit']
                    if type(receipt.get('built')) in (int, float):
                        try:
                            item.metadata['built_at'] = dt.datetime.fromtimestamp(
                                receipt['built'], dt.timezone.utc).isoformat().replace('+00:00', 'Z')
                        except (ValueError, OverflowError, OSError):
                            pass  # legacy admission never required a timestamp
                except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                    item.reasons.append(dict(category='admission', reason=str(exc)))
                item.id = 'image-' + digest(b''.join(hashlib.sha256(p).digest() for p in pieces))
                result.append(item)
        return result

    def programs(self, board):
        result = []
        for project, config in self.registry.projects.items():
            pair = config['boards'].get(board)
            if pair is None:
                continue
            for path in sorted((self.root / 'programs' / project).glob('*/manifest.json')):
                pieces = [str(path.relative_to(self.root)).encode(), canonical(pair)]
                item = Item('', path.parent.name, project)
                try:
                    raw = read_file(path)
                    pieces.append(raw)
                    manifest = json.loads(raw)
                    if manifest.get('schema_version') != 1:
                        raise ValueError('program schema_version 1 required')
                    endpoint = pair.get('endpoint')
                    if endpoint is None:
                        raise ValueError('UART endpoint not adopted for this pair')
                    entry = integer(manifest.get('entry'), 'entry')
                    if entry != endpoint['entry']:
                        raise ValueError('entry differs from registered fixed entry')
                    segments = manifest.get('segments')
                    if not isinstance(segments, list) or not 1 <= len(segments) <= 64:
                        raise ValueError('one to 64 segments required')
                    captured, spans = [], []
                    for index, segment in enumerate(segments):
                        name = segment.get('path')
                        if not isinstance(name, str) or Path(name).name != name or name in ('', '.', '..'):
                            raise ValueError('segment path must be a filename beside manifest')
                        data = read_file(path.parent / name)
                        pieces.append(data)
                        address = integer(segment.get('address'), 'segment address')
                        length = integer(segment.get('byte_length'), 'segment byte_length')
                        if not data or length != len(data) or segment.get('sha256') != digest(data):
                            raise ValueError(f'segment {index}: size or SHA-256 mismatch')
                        end = address + ((length + 3) & ~3)
                        if address % 4 or end > 0x100000000 or not any(
                                w['attributes'] & 3 == 3 and w['base'] <= address and end <= w['base'] + w['size']
                                for w in endpoint['windows']):
                            raise ValueError(f'segment {index}: outside held read/write map')
                        if any(address < other_end and other < end for other, other_end in spans):
                            raise ValueError(f'segment {index}: overlaps another padded segment')
                        spans.append((address, end))
                        captured.append(dict(name=name, address=address, data=data))
                    if not any(start <= entry < end for start, end in spans):
                        raise ValueError('entry is not in a loaded segment')
                    item.content = dict(entry=entry, segments=captured, endpoint=endpoint)
                except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                    item.reasons.append(dict(category='admission', reason=str(exc)))
                item.id = 'program-' + digest(b''.join(hashlib.sha256(p).digest() for p in pieces))
                result.append(item)
        return result

    def resolve(self, board, action, identifier):
        if not isinstance(identifier, str) or len(identifier) > 80:
            raise Refused('input', 'an immutable catalog ID is required')
        items = self.images(board) if action == 'program' else self.programs(board)
        item = next((i for i in items if i.id == identifier), None)
        if item is None:
            raise Refused('not-found', 'catalog ID no longer exists; refresh and confirm again')
        if item.reasons:
            raise Refused('admission', item.reasons[0]['reason'])
        return item
