"""Bounded, read-only quality-gate catalog; never imports discovered test code."""
import ast
from datetime import datetime, timezone
import json
from itertools import islice
import math
import os
import re
from pathlib import Path
import shlex
import stat
from observations import normalize, utc, validate, summaries
from local_history import attach
from regression_view import attach as attach_regression

LIMIT = 1024 * 1024


def read(root, name):
    path = Path(name)
    if path.is_absolute() or '..' in path.parts:
        raise ValueError('catalog path must be repository-relative')
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError('catalog symlink refused')
    fd = os.open(current, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('catalog input must be a regular file')
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError('catalog input exceeds 1 MiB')
    return raw.decode('utf-8')


def project(path):
    parts = Path(path).parts
    return parts[1] if len(parts) > 1 and parts[0] == 'src' else 'shared'


def row(key, name, source):
    return dict(id=key, name=name, project=project(source), kind='guidance',
                stage='test', medium='host', subjects=['software'],
                purpose='N/A — no source description', occasion='focused edits',
                command=None, source=source, prerequisites='See owning source/spec.',
                alternative='N/A — no equivalent cheaper gate declared.',
                closure='See owning source/spec; no independent artifact claim.',
                timeout=None, observations=[])


def number(value):
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def directories(start, notes):
    """Bound both directory count (caller) and enumeration before sorting."""
    pending = [start]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as stream:
                entries = list(islice(stream, 2049))
        except OSError:
            notes.append('Python directory unavailable: ' + directory.name)
            continue
        if len(entries) > 2048:
            notes.append('Python directory entry limit reached; discovery partial.')
        files = []
        for entry in sorted(entries[:2048], key=lambda e: e.name):
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                if not entry.name.startswith('.') and entry.name not in ('workdir', '__pycache__', 'fixtures'):
                    pending.append(Path(entry.path))
            elif entry.is_file(follow_symlinks=False):
                files.append(entry.name)
        yield directory, files


def collect_catalog(root):
    root = Path(root).resolve()
    rows, notes, seen = [], [], set()
    registries = ['cfg/targets.json']
    for index, source in enumerate(registries):
        try:
            data = json.loads(read(root, source))
            if not isinstance(data, dict) or data.get('schema_version') != 2 or not isinstance(data.get('targets'), dict):
                raise ValueError('invalid registry schema')
            includes = data.get('project_registries', [])
            if not isinstance(includes, list) or len(includes) > 32 or (index and includes):
                raise ValueError('invalid/non-flat composition')
            if index == 0:
                if any(not isinstance(x, str) for x in includes) or len(set(includes)) != len(includes):
                    raise ValueError('invalid/duplicate registry paths')
                registries.extend(includes)
            if len(data['targets']) > 2000:
                raise ValueError('registry exceeds 2000 targets')
            for name, target in data['targets'].items():
                if name in seen or not isinstance(target, dict) or target.get('kind') not in ('native', 'cocotb'):
                    raise ValueError('duplicate or unsupported target')
                seen.add(name)
                description = target.get('description', '')
                if not isinstance(description, str) or not number(target.get('timeout_seconds')):
                    raise ValueError('invalid target description/timeout')
                if not isinstance(target.get('sources', []), list) or any(not isinstance(x, str) for x in target.get('sources', [])):
                    raise ValueError('invalid target sources')
                for stage in ('test', 'compile'):
                    item = row(f'registry:{name}:{stage}', name + (': compile' if stage == 'compile' else ''), source)
                    item.update(kind=target['kind'], stage=stage, medium='host' if stage == 'compile' else 'simulator', subjects=['hardware'],
                                purpose=description, timeout=target['timeout_seconds'],
                                closure='Ordered sources: ' + ', '.join(target.get('sources', [])) + '; test module: ' + str(target.get('test_module', 'N/A')),
                                command=shlex.join(['python3', 'tools/build/build.py', '--registry', source, stage, name]),
                                occasion='focused RTL edits' if stage == 'compile' else 'directed / integration (see purpose)',
                                prerequisites='Verilator; cocotb for cocotb targets; declared runtime inputs. Read source for expected failures.',
                                alternative='Compile catches elaboration only, not behavioral correctness.' if stage == 'test' else 'Static source review does not establish elaboration.')
                    rows.append(item)
        except (OSError, ValueError, TypeError, UnicodeError) as exc:
            notes.append(f'{source}: unavailable/partial ({type(exc).__name__})')

    # Only tool test modules, not all DV or ad-hoc scripts. Never visit workdir.
    roots = [root / 'tools']
    src = root / 'src'
    if src.is_dir() and not src.is_symlink():
        roots += [p / 'tools' for p in sorted(islice(src.iterdir(), 32)) if p.is_dir() and not p.is_symlink() and (p / 'tools').is_dir()]
    visited = total = 0
    for start in roots:
        if visited > 512 or total > 8 * LIMIT:
            break
        if start.is_symlink():
            continue
        for directory, files in directories(start, notes):
            visited += 1
            if visited > 512 or total > 8 * LIMIT:
                notes.append('Python discovery bound reached (512 dirs / 8 MiB).')
                break
            for name in files:
                if total > 8 * LIMIT:
                    notes.append('Python content limit reached; discovery partial.')
                    break
                if not name.startswith('test_') or not name.endswith('.py'):
                    continue
                source = str((Path(directory) / name).relative_to(root))
                try:
                    content = read(root, source)
                    total += len(content.encode())
                    tree = ast.parse(content)
                    item = row('python:' + source, source, source)
                    item.update(kind='python suite', purpose=ast.get_docstring(tree) or 'Tool test module; inspect source for individual cases.',
                                command=shlex.join(['python3', '-B', '-m', 'unittest', 'discover', '-s', str(Path(source).parent), '-p', name]),
                                prerequisites='Python and owning tool dependencies; source-discovered command, not executed/qualified by dashboard.',
                                alternative='One individual test may be cheaper; it does not cover this whole module.')
                    rows.append(item)
                except (OSError, ValueError, SyntaxError, UnicodeError, RecursionError):
                    notes.append(source + ': unreadable/unparseable Python module')
    try:
        guidance = json.loads(read(root, 'cfg/dashboard-gates.json'))
        if not isinstance(guidance, list) or len(guidance) > 128:
            raise ValueError('invalid gate guidance')
        curated = []
        for gate in guidance:
            if not isinstance(gate, dict) or any(not isinstance(gate.get(k), str) for k in ('id', 'name', 'source', 'purpose', 'occasion', 'stage', 'medium', 'prerequisites', 'alternative')):
                raise ValueError('invalid gate fields')
            if not isinstance(gate.get('subjects'), list) or any(not isinstance(x, str) for x in gate['subjects']):
                raise ValueError('invalid subjects')
            if gate.get('command') is not None and not isinstance(gate['command'], str):
                raise ValueError('invalid command')
            item = row('gate:' + gate['id'], gate['name'], gate['source'])
            if set(gate) - set(item) or any(not isinstance(gate[k], str) for k in ('project', 'kind', 'closure') if k in gate):
                raise ValueError('invalid optional gate fields')
            if 'observations' in gate or ('timeout' in gate and gate['timeout'] is not None and not number(gate['timeout'])):
                raise ValueError('gate costs must use explicit observations')
            item.update(gate, id='gate:' + gate['id'])
            if any(r['id'] == item['id'] for r in curated):
                raise ValueError('duplicate guidance id')
            curated.append(item)
        rows.extend(curated)
    except (OSError, ValueError, KeyError, TypeError):
        notes.append('Curated gate guidance unavailable.')
    by_id = {x['id']: x for x in rows}
    published = set()
    try:
        observations = normalize(json.loads(read(root, 'cfg/dashboard-observations.json')))
        for obs in observations:
            published.add((obs['id'], obs['run_id']))
            if obs['id'] in by_id:
                by_id[obs['id']]['observations'].append(dict(obs, source='committed'))
            else:
                notes.append('Observation target absent: ' + obs['id'])
    except FileNotFoundError:
        notes.append('No explicit historical observations; runtime N/A.')
    except (OSError, ValueError, TypeError, KeyError):
        for item in rows:
            item['observations'] = []
        notes.append('Invalid observation input; all runtimes N/A.')
    local = 0
    for obs, note in local_runs(root):
        if note:
            notes.append(note)
            continue
        if (obs['id'], obs['run_id']) in published:
            continue  # already committed; the committed record is authoritative
        if obs['id'] in by_id:
            by_id[obs['id']]['observations'].append(dict(obs, source='local'))
            local += 1
        else:
            notes.append('Local run record target absent: ' + obs['id'])
    for item in rows:
        item['observations'].sort(key=lambda x: (utc(x['recorded_at']), x['run_id']))
    if local:
        notes.append(f'{local} local run record{"s" if local != 1 else ""} (unpublished, {LOCAL_RUNS}) shown beside committed history.')
    membership = {}
    notes.extend(attach_regression(root, rows, row_factory=row, status=membership))
    notes.extend(attach(root, rows))
    local = sum(o.get('source') in ('local', 'sqlite') for r in rows for o in r['observations'])
    measured=sum(any(o.get('total_s') is not None for o in r['observations']) for r in rows)
    notes.append(f'Duration coverage: {measured}/{len(rows)} gates have measured wall time; {len(rows)-measured} unknown. Local SQLite uses completion order; workdir JSON observations use recorded order. Neither proves current performance.')
    return dict(rows=rows, notes=notes, local=local, regression=membership, collected_at=datetime.now(timezone.utc).isoformat(),
                coverage='PARTIAL: composed registries + tool test modules + curated gate families; working-tree snapshot, not an exhaustive gate inventory.')


LOCAL_RUNS = 'workdir/dashboard/runs'


def local_runs(root, limit=512, size=64 * 1024):
    """Yield (record, None) for each valid local run record, or (None, note) per problem.

    Records are read-only inputs in the validated importer shape with result and
    total_s filled; the dashboard never writes, moves or deletes them.
    """
    directory = Path(root) / LOCAL_RUNS
    if not directory.is_dir() or directory.is_symlink():
        return
    try:
        names = sorted(n for n in os.listdir(directory) if n.endswith('.json'))
    except OSError:
        yield None, 'Local run records unreadable: directory listing failed.'
        return
    if len(names) > limit:
        yield None, f'Local run records: showing {limit}/{len(names)} files (limit).'
    invalid = 0
    for name in names[:limit]:
        try:
            path = directory / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size > size:
                raise ValueError('regular file under size limit required')
            record = json.loads(read(root, f'{LOCAL_RUNS}/{name}'))
            record = validate(record)
            if record.get('result') not in ('PASS', 'FAIL', 'TIMEOUT', 'incomplete') or record.get('total_s') is None and record['result'] in ('PASS', 'FAIL'):
                raise ValueError('local record needs a terminal result and measured total')
            yield record, None
        except (OSError, ValueError, TypeError, KeyError, UnicodeError):
            invalid += 1
    if invalid:
        yield None, f'{invalid} invalid local run record{"s" if invalid != 1 else ""} skipped (not measurements).'


def elapsed(item):
    observations = item['observations']
    return observations[-1].get('total_s') if observations else None


def latest_summary(row):
    if not row.get('history_source') or not row['observations']:
        return None
    latest = row['observations'][-1]
    keys = ('revision', 'tool_profile', 'cache', 'result', 'timing_scope')
    comparable = [o for o in row['observations'] if all(o.get(k) == latest.get(k) for k in keys)]
    if 'unknown' in (latest.get('tool_profile'), latest.get('cache')):
        comparable = [latest]
    return summaries(comparable)[0]


def select_rows(rows, query='', stage='all', medium='all', sort='name', reverse=False, result='all'):
    found = []
    words = query.casefold().split()
    for original in rows:
        # 'noncompile' is the default view: every stage except registry compile rows.
        if stage == 'noncompile' and original['stage'] == 'compile':
            continue
        if stage not in ('all', 'noncompile') and original['stage'] != stage or medium != 'all' and original['medium'] != medium:
            continue
        metadata = ' '.join(str(original.get(k, '')) for k in ('name','project','kind','purpose','occasion','subjects',
                            'area','level','debt_owner','debt_issue','budget_status')).casefold()
        observations = [o for o in original['observations']
                        if all(word in metadata+' '+str(o).casefold() for word in words)]
        if not observations and not all(word in metadata for word in words):
            continue
        r = dict(original, observations=observations, history_filtered=bool(words))
        latest_result = observations[-1].get('result','unknown') if observations else 'unknown'
        if result != 'all' and latest_result != result:
            continue
        found.append(r)
    def value(r):
        if sort == 'duration':
            return elapsed(r)
        if sort in ('median', 'range'):
            group = latest_summary(r)
            if not group or group['median'] is None:
                return None
            return group['median'] if sort == 'median' else group['maximum'] - group['minimum']
        if sort == 'result':
            return (r['observations'][-1].get('result', 'unknown') if r['observations'] else 'unknown').casefold()
        return str(r.get(sort, '')).casefold()
    valued = [(r, value(r)) for r in found]
    known = [(r, v) for r, v in valued if v is not None]
    missing = [r for r, v in valued if v is None]
    return [r for r, _ in sorted(known, key=lambda item: (item[1], item[0]['id']), reverse=reverse)] + sorted(missing, key=lambda r: r['id'])


def demo_catalog():
    rows = []
    for name, medium, stage, seconds in [('UART directed', 'simulator', 'test', 2.5), ('UART directed: compile', 'host', 'compile', None), ('Linux boot', 'simulator', 'test', 1500.0), ('Timing audit', 'FPGA', 'timing', None), ('Tool parser', 'host', 'test', 0.4)]:
        item = row('demo:' + name, name, 'DEMO')
        item.update(medium=medium, stage=stage, purpose='Synthetic demonstration — not repository evidence.')
        if seconds is not None:
            item['observations'] = [dict(total_s=seconds, scope='DEMO synthetic', revision='DEMO', evidence='DEMO', observed_at='2026-09-18', command='not runnable', build_s=None, execution_s=None, source='committed')]
        if name == 'Tool parser':
            # One synthetic unpublished local record so the demo shows the LOCAL marker.
            item['observations'].append(dict(total_s=0.5, result='PASS', run_id='demo-local-1', scope='DEMO synthetic local record', revision='DEMO', evidence='DEMO', observed_at='2026-09-18', recorded_at='2026-09-18', command='not runnable', build_s=None, execution_s=None, source='local'))
        rows.append(item)
    return dict(rows=rows, notes=['DEMO synthetic; no files or tests accessed.'], local=1, collected_at='2026-09-18', coverage='DEMO only')
