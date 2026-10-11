"""Per-PR performance history records (wiki/perf-history/README.md).

Builds one small JSON record per pull request from #221 run summaries
(`n2l_perf.py run` output), adds the optional Quartus fit and board sections
(schema version 2), prints the cross-PR history table, and validates the
committed history: the JSON
Schema, the tier and commit identities, the file name, one record per PR and
per measured commit, and the size bound. A record names its measured source:
the actual clean source commit. Legacy records permit only history changes
after it; new version 3 records reconstruct an unchanged audited measurement
closure (`measured_source_problems`). Values are copied from the
summaries; the only arithmetic is the base-to-head relative difference and
rounding.
"""
import csv
import io
import json
import re
import subprocess
from pathlib import Path

import jsonschema

from src.nand2linux.tools import n2l_perf_report as report
from src.nand2linux.tools import n2l_perf_identity as qualification

ROOT = Path(__file__).resolve().parents[3]
HISTORY = ROOT / 'wiki/perf-history/n2l'
RECORDS = HISTORY / 'records'
SCHEMA = HISTORY / 'schema/record.schema.json'
SCHEMA_VERSION = 2
MAX_BYTES = 10_000
QUALIFIED_MAX_BYTES = 14_000
NAME = re.compile(r'^(\d{4}-\d{2}-\d{2})-pr(\d{4})\.json$')
REPO_URL = 'https://github.com/amichai-bd/nand2anything/pull/'
HISTORY_PREFIX = 'wiki/perf-history/'
CORNERS = ('slow_1200mv_85c', 'slow_1200mv_0c', 'fast_1200mv_0c')
SYSTEM_CLOCK = 'pll1|clk[0]'  # the 25 MHz SoC clock of n2l_de2_115.sdc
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
    if 'measurement' in ident:
        out['measurement'] = ident['measurement']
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


def _number(text, pattern, cast=int):
    match = re.search(pattern, text)
    return cast(match.group(1).replace(',', '')) if match else None


def parse_quartus(output_files, measured, *, revision='n2l_de2_115', board='de2_115',
                  new_warnings=None, clock=SYSTEM_CLOCK):
    """The quartus section from a Quartus output_files directory: the fit
    summary (required), plus M9K from the fit report and the system-clock
    Fmax from the timing report when present. Worst setup slack per corner is
    the minimum over clocks in the timing summary."""
    out = Path(output_files)
    fit = (out / f'{revision}.fit.summary').read_text(errors='replace')
    if not fit.splitlines() or 'Successful' not in fit.splitlines()[0]:
        raise ValueError(f'{revision}.fit.summary does not report a successful fit')
    slack = dict.fromkeys(CORNERS)
    sta = out / f'{revision}.sta.summary'
    if sta.is_file():
        for kind, value in re.findall(r"Type\s*:\s*(.+?)\s*'[^']*'\s*\nSlack\s*:\s*(-?[\d.]+)", sta.read_text()):
            match = re.match(r'(Slow|Fast) 1200mV (\d+)C Model Setup$', kind)
            if match:
                corner = f'{match.group(1).lower()}_1200mv_{match.group(2)}c'
                slack[corner] = min(float(value), slack[corner] if slack[corner] is not None else float('inf'))
    m9k = fmax = None
    if (out / f'{revision}.fit.rpt').is_file():
        m9k = _number((out / f'{revision}.fit.rpt').read_text(errors='replace'), r'; M9Ks\s*;\s*([\d,]+)\s*/')
    if (out / f'{revision}.sta.rpt').is_file():
        report_text = (out / f'{revision}.sta.rpt').read_text(errors='replace')
        table = report_text.partition('; Slow 1200mV 85C Model Fmax Summary')[2].split('\n\n', 1)[0]
        for row in table.splitlines():
            cells = [c.strip() for c in row.strip(';').split(';')]
            if len(cells) >= 3 and cells[2].endswith(clock) and cells[1].endswith('MHz'):
                fmax = float(cells[1].split()[0])
    version = _number(fit, r'Quartus Prime Version : (.+)', str)
    return {'measured': measured, 'board': board,
            'version': version.strip() if version else None,
            'le': _number(fit, r'Total logic elements : ([\d,]+)'),
            'regs': _number(fit, r'Total registers : ([\d,]+)'),
            'm9k': m9k,
            'memory_bits': _number(fit, r'Total memory bits : ([\d,]+)'),
            'slack_ns': slack, 'fmax_mhz': fmax, 'new_warnings': new_warnings}


def board_section(measured, *, sof_sha256=None, load_s=None, boot_s=None, donut_fps=None, donut_ipc_milli=None):
    """load_s: image load plus verify; boot_s: Linux reset to shell prompt."""
    return {'measured': measured, 'sof_sha256': sof_sha256, 'load_s': load_s, 'boot_s': boot_s,
            'donut_fps': donut_fps, 'donut_ipc_milli': donut_ipc_milli}


def with_hardware(record, *, quartus=None, board=None):
    """Return the record upgraded to the current version with these sections
    added or replaced (a performance-history-only change)."""
    record = dict(record, schema_version=max(2, record.get('schema_version', 1)))
    if quartus is not None:
        record['quartus'] = quartus
    if board is not None:
        record['board'] = board
    order = ('schema_version', 'project', 'provenance', 'pr', 'commits', 'date', 'perf_tldr', 'tiers',
             'quartus', 'board')
    return rounded({k: record[k] for k in order if k in record})


def build_record(*, pr, title, tldr, date, tiers, host, merge=None, provenance='pr', quartus=None,
                 board=None):
    """tiers: list of (head_summary, base_summary or None). The head runs must
    be clean and agree on one head commit; the bases on one base commit. A
    record without tiers carries quartus and/or board, and its measured
    commit is theirs."""
    if any(run and run.get('identity', {}).get('partial_tier') for pair in tiers for run in pair):
        raise ValueError('partial diagnostic tiers cannot become performance records')
    entries = [tier_entry(h, b, host) for h, b in tiers]
    if [e['tier'] for e in entries] not in ([], ['fast'], ['fast', 'standard']):
        raise ValueError('a record holds one Fast run, optionally followed by one Standard run')
    if not entries:
        hardware = [s['measured'] for s in (quartus, board) if s]
        if not hardware:
            raise ValueError('a record without tiers carries quartus or board numbers')
        return with_hardware({'schema_version': SCHEMA_VERSION, 'project': 'n2l', 'provenance': provenance,
                              'pr': {'number': pr, 'title': title, 'url': f'{REPO_URL}{pr}'},
                              'commits': {'measured': hardware[0], 'base': None, 'merge': merge},
                              'date': date, 'perf_tldr': tldr, 'tiers': []}, quartus=quartus, board=board)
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
    qualified = ['measurement' in e['head']['identity'] for e in entries]
    if any(qualified) and not all(qualified):
        raise ValueError('cannot mix qualified and legacy head measurements')
    version = 3 if all(qualified) else SCHEMA_VERSION
    record = {'schema_version': version, 'project': 'n2l', 'provenance': provenance,
              'pr': {'number': pr, 'title': title, 'url': f'{REPO_URL}{pr}'},
              'commits': {'measured': heads.pop(), 'base': bases.pop() if bases else None, 'merge': merge},
              'date': date, 'perf_tldr': tldr, 'tiers': entries}
    return with_hardware(record, quartus=quartus, board=board)


def record_name(record):
    return f'{record["date"]}-pr{record["pr"]["number"]:04d}.json'


def max_record_bytes(record):
    return QUALIFIED_MAX_BYTES if record.get('schema_version') == 3 else MAX_BYTES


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
    version = record.get('schema_version')
    if type(version) is not int or version not in (1, 2, 3):
        return ['unknown performance record version']
    tiers = [t.get('tier') for t in record.get('tiers', [])]
    commits = record.get('commits', {})
    if tiers == [] and record.get('schema_version', 1) >= 2:
        hardware = [record[k].get('measured') for k in ('quartus', 'board') if isinstance(record.get(k), dict)]
        if commits.get('measured') not in hardware:
            problems.append('a record without tiers is measured at its quartus or board commit')
    elif tiers not in (['fast'], ['fast', 'standard']):
        problems.append(f'tiers {tiers}: exactly one Fast run, optionally then one Standard run')
    for entry in record.get('tiers', []):
        head, base = entry.get('head') or {}, entry.get('base')
        ident = head.get('identity', {})
        if version == 3:
            problems += qualified_identity_problems(ident)
        elif 'measurement' in ident:
            problems.append('legacy records cannot opt in to qualified reuse')
        if ident.get('git_sha') != commits.get('measured'):
            problems.append(f"{entry.get('tier')}: run commit {ident.get('git_sha')} is not the measured commit")
        if ident.get('tier') != entry.get('tier'):
            problems.append(f"{entry.get('tier')}: run identity tier {ident.get('tier')}")
        if (base is None) != (entry.get('delta') is None):
            problems.append(f"{entry.get('tier')}: a base run and its delta come together")
        if base is not None:
            bident = base.get('identity', {})
            if version == 3:
                problems += qualified_identity_problems(bident)
                if (ident.get('measurement', {}).get('work_sha256') != bident.get('measurement', {}).get('work_sha256')
                        or ident.get('measurement', {}).get('inputs_sha256') != bident.get('measurement', {}).get('inputs_sha256')
                        or ident.get('measurement', {}).get('tools_sha256') != bident.get('measurement', {}).get('tools_sha256')):
                    problems.append('qualified base and head work/inputs/tools differ')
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


def qualified_identity_problems(ident):
    receipt = ident.get('measurement')
    if not isinstance(receipt, dict) or receipt.get('schema') != qualification.SCHEMA:
        return ['missing or unsupported measurement receipt']
    expected = {'schema', 'target', 'source_sha256', 'tools_sha256', 'binary_sha256',
                'inputs_sha256', 'windows_sha256', 'work_sha256', 'verified_unchanged'}
    if set(receipt) != expected or receipt.get('verified_unchanged') is not True:
        return ['incomplete or unverified measurement receipt']
    if any(not isinstance(receipt[k], str) or not re.fullmatch('[0-9a-f]{64}', receipt[k])
           for k in expected if k.endswith('_sha256')):
        return ['invalid measurement digest']
    try:
        if qualification.record_work_digest(ident) != receipt['work_sha256']:
            return ['measured-work identity digest mismatch']
    except (KeyError, TypeError, ValueError):
        return ['malformed measured-work identity']
    return []


def measured_source_problems(record, head='HEAD', cwd=ROOT):
    """Legacy history-only ancestry, or v3 independently reconstructed closure."""
    version = record.get('schema_version')
    if type(version) is not int or version not in (1, 2, 3):
        return ['unknown performance record version']
    measured = record.get('commits', {}).get('measured')
    if _git('merge-base', '--is-ancestor', str(measured), head, cwd=cwd).returncode != 0:
        return [f'measured commit {measured} is not an ancestor of {head}']
    if version == 3:
        problems = record_problems(record)
        if not record.get('tiers'):
            problems.append('qualified source reuse requires tier evidence')
        if problems:
            return problems
        for entry in record['tiers']:
            ident = entry['head']['identity']
            try:
                before = qualification.source_identity(ident['profile'], revision=measured, root=cwd)
                after = qualification.source_identity(ident['profile'], revision=head, root=cwd)
            except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
                problems.append(f'cannot reconstruct measured closure: {error}')
                continue
            receipt = ident['measurement']
            if before['target'] != receipt['target'] or before['sha256'] != receipt['source_sha256']:
                problems.append('receipt does not match the independently reconstructed measured source')
            base = entry.get('base')
            if base is not None:
                try:
                    base_source = qualification.source_identity(base['identity']['profile'], revision=record['commits']['base'], root=cwd)
                    base_receipt = base['identity']['measurement']
                    if (base_receipt['source_sha256'] != base_source['sha256']
                            or base_receipt['target'] != base_source['target']):
                        problems.append('base receipt does not match independently reconstructed base source')
                except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
                    problems.append(f'cannot reconstruct base closure: {error}')
            if before != after:
                changed = sorted(p for p in before['files'].keys() | after['files'].keys()
                                 if before['files'].get(p) != after['files'].get(p))
                problems.append('measurement closure changed: ' + ', '.join(changed))
        return problems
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
        if path.stat().st_size > QUALIFIED_MAX_BYTES:
            problems.append(f'{path.name}: {path.stat().st_size} bytes exceeds {QUALIFIED_MAX_BYTES}')
            continue
        try:
            record = json.loads(path.read_text())
        except json.JSONDecodeError as error:
            problems.append(f'{path.name}: not JSON ({error})')
            continue
        limit = max_record_bytes(record) if isinstance(record, dict) else MAX_BYTES
        if path.stat().st_size > limit:
            problems.append(f'{path.name}: {path.stat().st_size} bytes exceeds {limit}')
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


HISTORY_COLUMNS = ('pr', 'date', 'fast_base_ipc', 'fast_ipc', 'std_ipc', 'donut_fps', 'donut_ipc', 'load_s', 'boot_s',
                   'le', 'm9k', 'slack_slow85_ns', 'fmax_mhz')


def history_rows(directory=RECORDS):
    """One row of headline numbers per committed record, in name (date) order."""
    rows = []
    for path in sorted(Path(directory).glob('*.json')):
        record = json.loads(path.read_text())
        tiers = {t['tier']: t for t in record.get('tiers', [])}
        weighted = lambda tier, side: (((tiers.get(tier) or {}).get(side) or {}).get('metrics') or {}) \
            .get('weighted', {}).get('ipc')
        quartus, board = record.get('quartus') or {}, record.get('board') or {}
        milli = board.get('donut_ipc_milli')
        rows.append({'pr': record['pr']['number'], 'date': record['date'],
                     'fast_base_ipc': weighted('fast', 'base'), 'fast_ipc': weighted('fast', 'head'),
                     'std_ipc': weighted('standard', 'head'), 'donut_fps': board.get('donut_fps'),
                     'donut_ipc': None if milli is None else milli / 1000, 'load_s': board.get('load_s'),
                     'boot_s': board.get('boot_s'),
                     'le': quartus.get('le'), 'm9k': quartus.get('m9k'),
                     'slack_slow85_ns': (quartus.get('slack_ns') or {}).get('slow_1200mv_85c'),
                     'fmax_mhz': quartus.get('fmax_mhz')})
    return rows


def render_history(rows, fmt='markdown'):
    if fmt == 'csv':
        out = io.StringIO()
        writer = csv.DictWriter(out, HISTORY_COLUMNS, lineterminator='\n')
        writer.writeheader()
        writer.writerows({k: '' if v is None else v for k, v in row.items()} for row in rows)
        return out.getvalue()
    cell = lambda v: '-' if v is None else str(v)
    lines = ['| ' + ' | '.join(HISTORY_COLUMNS) + ' |', '|' + '---|' * len(HISTORY_COLUMNS)]
    lines += ['| ' + ' | '.join(cell(row[k]) for k in HISTORY_COLUMNS) + ' |' for row in rows]
    return '\n'.join(lines) + '\n'
