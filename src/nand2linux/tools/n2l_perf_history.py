"""Per-PR performance history records (wiki/perf-history/README.md).

Builds one small JSON record per pull request from #221 run summaries
(`n2l_perf.py run` output) and validates the committed history: the JSON
Schema, the tier and commit identities, the file name, one record per PR and
per measured commit, and the size bound. A record names its measured source:
the last commit of the PR without the record; only performance-history files
may change after it (`measured_source_problems`). Values are copied from the
summaries; the only arithmetic is the base-to-head relative difference and
rounding.
"""
import json
import re
import subprocess
from pathlib import Path

import jsonschema

from src.nand2linux.tools import n2l_perf_report as report

ROOT = Path(__file__).resolve().parents[3]
HISTORY = ROOT / 'wiki/perf-history/n2l'
RECORDS = HISTORY / 'records'
SCHEMA = HISTORY / 'schema/record.schema.json'
SCHEMA_VERSION = 1
MAX_BYTES = 10_000
NAME = re.compile(r'^(\d{4}-\d{2}-\d{2})-pr(\d{4})\.json$')
REPO_URL = 'https://github.com/amichai-bd/nand2anything/pull/'
HISTORY_PREFIX = 'wiki/perf-history/'
IDENTITY_KEYS = ('git_sha', 'source_dirty', 'simulator', 'seed', 'profile', 'tier', 'phase_table')


def rounded(value, digits=4):
    """Round floats to `digits` significant digits; keep ints, None and strings."""
    if isinstance(value, float):
        return float(f'{value:.{digits}g}')
    if isinstance(value, dict):
        return {k: rounded(v, digits) for k, v in value.items()}
    if isinstance(value, list):
        return [rounded(v, digits) for v in value]
    return value


def relative(a, b):
    return None if not a or b is None else (b - a) / a


def run_identity(summary, host):
    ident = summary['identity']
    out = {k: ident[k] for k in IDENTITY_KEYS if k in ident}
    # The memory image hash binds every software byte (shell image contract)
    out['image'] = {k: v for k, v in ident.get('image', {}).items() if k == 'memory_sha256'}
    out['workload_sha256'] = ident.get('workload', {}).get('sha256')
    out['host'] = host
    out['wall_seconds'] = summary.get('run', {}).get('host_wall_seconds')
    out['passed'] = summary.get('run', {}).get('passed')
    return out


def phase_metrics(entry, full):
    # Per phase: the throughput figures; the whole-run total also carries the
    # exclusive CPI-stack shares and the per-kilo-instruction miss rates
    out = {k: entry.get(k) for k in ('cycles', 'instret', 'ipc', 'cpi')}
    if full:
        for key in ('cpi_group_share', 'cpi_class_share', 'mpki'):
            out[key] = entry.get(key)
    return out


def head_metrics(summary):
    weighted = summary['weighted_total']
    phases = {name: phase_metrics(entry, full=False)
              for name, entry in summary['phases'].items() if entry.get('instret')}
    return {'weighted': {k: weighted.get(k) for k in ('ipc', 'cpi', 'cpi_group_share')},
            'total': phase_metrics(summary['total'], full=True),
            'phases': phases}


def base_metrics(summary):
    return {'weighted': {'ipc': summary['weighted_total'].get('ipc')},
            'phases': {name: {k: entry.get(k) for k in ('cycles', 'instret', 'ipc')}
                       for name, entry in summary['phases'].items() if entry.get('instret')}}


def deltas(base, head):
    phases = {}
    for name, h in head['phases'].items():
        b = base['phases'].get(name)
        if b:
            phases[name] = {'ipc_relative': relative(b['ipc'], h['ipc']),
                            'cycles_relative': relative(b['cycles'], h['cycles'])}
    return {'weighted_ipc_relative': relative(base['weighted']['ipc'], head['weighted']['ipc']),
            'phases': phases}


def tier_entry(head_summary, base_summary, host):
    tier = head_summary['identity'].get('tier') or head_summary.get('run', {}).get('tier')
    entry = {'tier': tier, 'head': {'identity': run_identity(head_summary, host),
                                    'metrics': head_metrics(head_summary)},
             'base': None, 'delta': None}
    if base_summary is not None:
        # The same-work guard of `n2l_perf.py compare` (schema, image,
        # workload, tier, windows, phase table) plus the cache profile
        report.check_same_work(base_summary, head_summary)
        if base_summary['identity'].get('profile') != head_summary['identity'].get('profile'):
            raise ValueError('refusing to compare runs of different work: profile differs')
        entry['base'] = {'identity': run_identity(base_summary, host), 'metrics': base_metrics(base_summary)}
        entry['delta'] = deltas(entry['base']['metrics'], entry['head']['metrics'])
    return entry


def build_record(*, pr, title, tldr, date, tiers, host, merge=None, provenance='pr'):
    """tiers: list of (head_summary, base_summary or None). The head runs must
    be clean and agree on one head commit; the bases on one base commit."""
    entries = [tier_entry(h, b, host) for h, b in tiers]
    if [e['tier'] for e in entries] not in (['fast'], ['fast', 'standard']):
        raise ValueError('a record holds one Fast run, optionally followed by one Standard run')
    heads = {e['head']['identity']['git_sha'] for e in entries}
    bases = {e['base']['identity']['git_sha'] for e in entries if e['base']}
    if len(heads) != 1 or len(bases) > 1:
        raise ValueError(f'runs disagree on commits: heads {heads}, bases {bases}')
    for e in entries:
        for side in ('head', 'base'):
            if e[side] and e[side]['identity'].get('source_dirty'):
                raise ValueError(f'{e["tier"]} {side} run is from a dirty tree')
            if e[side] and not e[side]['identity'].get('passed'):
                raise ValueError(f'{e["tier"]} {side} run did not pass')
    record = {'schema_version': SCHEMA_VERSION, 'project': 'n2l', 'provenance': provenance,
              'pr': {'number': pr, 'title': title, 'url': f'{REPO_URL}{pr}'},
              'commits': {'measured': heads.pop(), 'base': bases.pop() if bases else None, 'merge': merge},
              'date': date, 'perf_tldr': tldr, 'tiers': entries}
    return rounded(record)


def record_name(record):
    return f'{record["date"]}-pr{record["pr"]["number"]:04d}.json'


def dumps(record):
    # One key per line without indentation: diffable and under the size bound
    return json.dumps(record, indent=0, separators=(',', ':')) + '\n'


def schema_errors(record, schema=None):
    schema = schema or json.loads(SCHEMA.read_text())
    validator = jsonschema.Draft202012Validator(schema)
    return [f'{"/".join(map(str, e.path))}: {e.message}' for e in validator.iter_errors(record)]


def record_problems(record):
    """Identity rules the schema cannot express."""
    problems = []
    tiers = [t.get('tier') for t in record.get('tiers', [])]
    if tiers not in (['fast'], ['fast', 'standard']):
        problems.append(f'tiers {tiers}: exactly one Fast run, optionally then one Standard run')
    commits = record.get('commits', {})
    for entry in record.get('tiers', []):
        head, base = entry.get('head') or {}, entry.get('base')
        ident = head.get('identity', {})
        if ident.get('git_sha') != commits.get('measured'):
            problems.append(f"{entry.get('tier')}: run commit {ident.get('git_sha')} is not the measured commit")
        if ident.get('tier') != entry.get('tier'):
            problems.append(f"{entry.get('tier')}: run identity tier {ident.get('tier')}")
        if (base is None) != (entry.get('delta') is None):
            problems.append(f"{entry.get('tier')}: a base run and its delta come together")
        if base is not None:
            bident = base.get('identity', {})
            if bident.get('git_sha') != commits.get('base'):
                problems.append(f"{entry.get('tier')}: base run commit is not commits.base")
            for key in ('image', 'workload_sha256', 'phase_table', 'profile', 'tier'):
                if bident.get(key) != ident.get(key):
                    problems.append(f"{entry.get('tier')}: base and head {key} differ")
    if all(t.get('base') is None for t in record.get('tiers', [])) and commits.get('base') is not None:
        problems.append('commits.base without a base run')
    return problems


def _git(*args, cwd=ROOT):
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True)


def measured_source_problems(record, head='HEAD', cwd=ROOT):
    """The measured commit is an ancestor of `head` and every later change
    is a performance-history file (the record itself)."""
    measured = record.get('commits', {}).get('measured')
    if _git('merge-base', '--is-ancestor', str(measured), head, cwd=cwd).returncode != 0:
        return [f'measured commit {measured} is not an ancestor of {head}']
    changed = _git('diff', '--name-only', str(measured), head, cwd=cwd)
    if changed.returncode != 0:
        return [f'cannot diff {measured}..{head}: {changed.stderr.strip()}']
    others = [p for p in changed.stdout.split() if not p.startswith(HISTORY_PREFIX)]
    return [f'{p} changed after the measured commit {measured[:12]}' for p in others]


def retroactive_problems(record, main='origin/main', cwd=ROOT):
    """A retroactive record validates against its own PR: the merge commit is
    on `main` and names the PR (squash subject ends with "(#N)"), and the
    measured commit is that PR's head (present locally, e.g. after
    `git fetch origin pull/N/head`)."""
    commits, number = record.get('commits', {}), record.get('pr', {}).get('number')
    merge, measured = commits.get('merge'), commits.get('measured')
    if not merge:
        return ['a retroactive record names its merge commit']
    problems = []
    if _git('merge-base', '--is-ancestor', merge, main, cwd=cwd).returncode != 0:
        problems.append(f'merge commit {merge} is not on {main}')
    subject = _git('log', '-1', '--format=%s', merge, cwd=cwd).stdout.strip()
    if not subject.endswith(f'(#{number})'):
        problems.append(f'merge commit {merge[:12]} is not PR #{number} ({subject!r})')
    if _git('cat-file', '-e', f'{measured}^{{commit}}', cwd=cwd).returncode != 0:
        problems.append(f'measured head {measured} is not available (git fetch origin pull/{number}/head)')
    return problems


def validate_history(directory=RECORDS, schema=None):
    """Return a list of problems with the committed records (empty when valid)."""
    problems = []
    seen_pr, seen_head = {}, {}
    for path in sorted(Path(directory).glob('*')):
        if path.name.startswith('.'):
            continue
        match = NAME.match(path.name)
        if not match:
            problems.append(f'{path.name}: name is not <YYYY-MM-DD>-pr<NNNN>.json')
            continue
        if path.stat().st_size > MAX_BYTES:
            problems.append(f'{path.name}: {path.stat().st_size} bytes exceeds {MAX_BYTES}')
        try:
            record = json.loads(path.read_text())
        except json.JSONDecodeError as error:
            problems.append(f'{path.name}: not JSON ({error})')
            continue
        problems += [f'{path.name}: {e}' for e in schema_errors(record, schema)]
        if not isinstance(record, dict) or not isinstance(record.get('pr'), dict):
            continue
        problems += [f'{path.name}: {e}' for e in record_problems(record)]
        if record.get('date') != match.group(1) or record['pr'].get('number') != int(match.group(2)):
            problems.append(f'{path.name}: name does not match the record date/PR')
        number, head = record['pr'].get('number'), record.get('commits', {}).get('measured')
        if number in seen_pr:
            problems.append(f'{path.name}: PR {number} already recorded in {seen_pr[number]}')
        if head in seen_head:
            problems.append(f'{path.name}: measured commit {head} already recorded in {seen_head[head]}')
        seen_pr.setdefault(number, path.name)
        seen_head.setdefault(head, path.name)
    return problems
