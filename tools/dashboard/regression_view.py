"""Project regression facts from the same validated catalog as the runner."""
from pathlib import Path
import shlex
import os
import stat
from itertools import islice
import sys

REPOSITORY = Path(__file__).resolve().parents[2]
if str(REPOSITORY) not in sys.path:
    sys.path.insert(0, str(REPOSITORY))
from tools.build.regress import load
from tools.build.regression import membership_digest
from tools.build.build import BuildError
from tools.build.inventory import area_for


def attach(root, rows, *, row_factory=None, status=None):
    for row in rows:
        # Source ownership survives a failed qualification load. Shared registry
        # rows need validated target ownership, so leave those unassigned.
        source = row['source']
        area = area_for(source) if source.startswith(('src/', 'tools/')) else 'unassigned'
        row.update(area=area, level='not catalogued', debt_owner='', debt_issue='',
                   budget_status='not measured', regression_alias='', runnable=False,
                   unavailable_reason='No supported standalone regression recipe')
        if row['stage'] == 'physical':
            row['level'] = 'physical authorization'
    try:
        directories = total = 0
        def read_source(path):
            nonlocal total
            if any(part.is_symlink() for part in (path, *path.parents)):
                raise ValueError('membership input symlink refused')
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(fd, 'rb') as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError('membership input not regular')
                data = stream.read(1024*1024+1)
            total += len(data)
            if len(data) > 1024*1024 or total > 8*1024*1024:
                raise RuntimeError('membership content budget exceeded')
            return data.decode('utf-8')
        def walk(base):
            nonlocal directories
            pending = [base]
            while pending:
                directory = pending.pop()
                if directory.is_symlink() or not directory.is_dir():
                    continue
                directories += 1
                if directories > 512:
                    raise RuntimeError('membership directory budget exceeded')
                with os.scandir(directory) as stream:
                    children = list(islice(stream, 2049))
                if len(children) > 2048:
                    raise RuntimeError('membership directory entry budget exceeded')
                for child in sorted(children, key=lambda child: child.name):
                    if child.is_symlink() or child.name.startswith('.'):
                        continue
                    if child.is_dir(follow_symlinks=False):
                        if child.name not in ('workdir', '__pycache__', 'fixtures'):
                            pending.append(Path(child.path))
                    elif child.is_file(follow_symlinks=False) and child.name.startswith('test_') and child.name.endswith('.py'):
                        yield Path(child.path)
        entries, discovered, aliases = load(Path(root), read_source=read_source, walk=walk)
    except (OSError, ValueError, TypeError, KeyError, BuildError, RuntimeError) as error:
        diagnostic = f'{type(error).__name__}: ' + ' '.join(str(error).split())[:500]
        if status is not None:
            status.update(available=False, error=diagnostic)
        return ['Regression membership unavailable; no levels inferred.', diagnostic]
    if status is not None:
        status.update(available=True, error=None)
    by_id = {entry.id: entry for entry in entries}
    if row_factory is not None:
        existing = {row['id'] for row in rows}
        for item in discovered['entries']:
            if item['id'] in existing:
                continue
            row = row_factory(item['id'], item['source'], item['source'])
            row.update(kind=item['kind'], purpose=item['purpose'], command=shlex.join(item['argv']),
                       timeout=item['timeout_seconds'], budget_status='not measured', regression_alias='')
            if item['kind'] == 'check':
                row['stage'] = item['stages'][0]
            rows.append(row)
            existing.add(item['id'])
    group_digests = {(e.area, e.level): membership_digest(
        [peer for peer in entries if (peer.area, peer.level) == (e.area, e.level)])
        for e in entries}
    for row in rows:
        key = aliases.get(row['id'], row['id'])
        entry = by_id.get(key)
        if entry is None:
            continue
        row.update(area=entry.area, level=entry.level or 'pending measurement',
                   debt_owner=entry.owner or '',
                   debt_issue=', '.join(x for x in (entry.failure_issue, entry.optimization_issue) if x))
        row['runnable'] = not entry.physical and row['id'] not in aliases
        row['unavailable_reason'] = ('Physical actions are a separate delivery' if entry.physical else
                                     'Use canonical entry: ' + key if row['id'] in aliases else '')
        row['regression_membership_sha256'] = group_digests[entry.area, entry.level]
        if row['id'] in aliases:
            row['regression_alias'] = key
            row['level'] = 'alias (not scheduled)'
        # Whole-level budget status cannot be inferred from one entry duration.
        row['budget_status'] = 'whole-level evidence pending'
    return ['Regression membership: validated configured levels; pending means not yet qualified. '
            'Individual durations do not establish whole-level budgets.']
