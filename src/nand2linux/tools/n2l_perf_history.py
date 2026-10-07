"""Per-PR performance history records (wiki/perf-history/README.md).

Builds one small JSON record per pull request from #221 run summaries
(`n2l_perf.py run` output) and validates the committed history: the JSON
Schema, the file name, one record per PR and per head commit, and the size
bound. Values are copied from the summaries; the only arithmetic is the
base-to-head relative difference and rounding.
"""
import json
import re
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parents[3]
HISTORY = ROOT / 'wiki/perf-history/n2l'
RECORDS = HISTORY / 'records'
SCHEMA = HISTORY / 'schema/record.schema.json'
SCHEMA_VERSION = 1
MAX_BYTES = 10_000
NAME = re.compile(r'^(\d{4}-\d{2}-\d{2})-pr(\d{4})\.json$')
REPO_URL = 'https://github.com/amichai-bd/nand2anything/pull/'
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
        if (base_summary['identity'].get('tier') or base_summary.get('run', {}).get('tier')) != tier:
            raise ValueError('base and head runs are different tiers')
        entry['base'] = {'identity': run_identity(base_summary, host), 'metrics': base_metrics(base_summary)}
        entry['delta'] = deltas(entry['base']['metrics'], entry['head']['metrics'])
    return entry


def build_record(*, pr, title, tldr, date, tiers, host, merge=None, provenance='pr'):
    """tiers: list of (head_summary, base_summary or None). The head runs must
    be clean and agree on one head commit; the bases on one base commit."""
    entries = [tier_entry(h, b, host) for h, b in tiers]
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
              'commits': {'head': heads.pop(), 'base': bases.pop() if bases else None, 'merge': merge},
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
        if record.get('date') != match.group(1) or record['pr'].get('number') != int(match.group(2)):
            problems.append(f'{path.name}: name does not match the record date/PR')
        number, head = record['pr'].get('number'), record.get('commits', {}).get('head')
        if number in seen_pr:
            problems.append(f'{path.name}: PR {number} already recorded in {seen_pr[number]}')
        if head in seen_head:
            problems.append(f'{path.name}: head {head} already recorded in {seen_head[head]}')
        seen_pr.setdefault(number, path.name)
        seen_head.setdefault(head, path.name)
    return problems
