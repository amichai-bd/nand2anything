"""Small repository C program catalog and independent, no-follow source browser."""
import json
import os
import stat
from pathlib import Path

from . import n2l_workbench as host

PROJECT = Path(__file__).resolve().parents[1]
CATALOG = PROJECT / 'cfg/console_programs.json'


def catalog():
    value = json.loads(host.regular_bytes(CATALOG, 32768))
    if value.get('schema') != 1 or not isinstance(value.get('programs'), list):
        raise host.WorkbenchError('invalid program catalog')
    result, seen = [], set()
    for entry in value['programs']:
        if (set(entry) != {'id', 'name', 'source', 'description', 'controls', 'arguments'} or
                not all(isinstance(v, str) and len(v) <= 1024 for v in entry.values()) or
                not entry['id'] or entry['id'] in seen or
                Path(entry['source']).name != entry['source'] or not entry['source'].endswith('.c')):
            raise host.WorkbenchError('invalid program catalog entry')
        seen.add(entry['id'])
        result.append(dict(entry, path=str(PROJECT / 'sw/demos' / entry['source'])))
    if len(result) > 32:
        raise host.WorkbenchError('program catalog exceeds 32 entries')
    return result


class SourceBrowser:
    """Full host navigation, independent of Files transfer depth and selection."""
    def __init__(self, directory):
        self.directory = Path(directory).absolute()
        self.entries, self.total, self.offset = [], 0, 0

    def navigate(self, path, *, selected=None):
        old = self.directory
        self.directory = Path(path)
        try:
            self.page(0, selected=selected)
        except Exception:
            self.directory = old
            raise

    def page(self, offset, *, selected=None):
        if type(offset) is not int or offset < 0:
            raise host.WorkbenchError('nonnegative browser offset required')
        entries = []
        with host.source_directory(self.directory) as fd, os.scandir(fd) as scan:
            for item in scan:
                if len(entries) == 4096:
                    raise host.WorkbenchError('directory exceeds 4096 entries; choose a smaller directory')
                info = item.stat(follow_symlinks=False)
                kind = ('symlink' if stat.S_ISLNK(info.st_mode) else
                        'directory' if stat.S_ISDIR(info.st_mode) else
                        'file' if stat.S_ISREG(info.st_mode) else 'special')
                entries.append(host.HostEntry(item.name, host.display_name(item.name), kind, info.st_size))
        entries.sort(key=lambda entry: os.fsencode(entry.name))
        if selected is not None:
            index = next((i for i, entry in enumerate(entries) if entry.name == selected), 0)
            offset = index // 100 * 100
        self.entries, self.total, self.offset = entries[offset:offset + 100], len(entries), offset

    def child(self, name):
        if not name or name in ('.', '..') or '/' in name or '\x00' in name:
            raise host.WorkbenchError('one browser entry name required')
        return self.directory / name

    def enter(self, name):
        self.navigate(self.child(name))

    def state(self):
        return {'directory': str(self.directory), 'offset': self.offset,
                'total': self.total, 'entries': [dict(name=e.name, kind=e.kind, size=e.size)
                                               for e in self.entries]}
