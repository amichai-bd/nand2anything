"""Passive Quartus report inspection. No tool execution or current-HEAD attribution."""
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

RECIPE = 'hw-reports-v1'
STAGES = ('map', 'fit', 'sta')
VIEWS = ('Summary', 'Hierarchy', 'RAMs', 'Timing', 'Settings', 'Diagnostics')


def digest(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.pending-')
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(value, f, indent=2, sort_keys=True, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def checkouts(root):
    try:
        raw = subprocess.run(['git', '-C', str(root), 'worktree', 'list', '--porcelain'],
                             capture_output=True, text=True, timeout=5, check=True).stdout
        return [Path(line[9:]) for line in raw.splitlines() if line.startswith('worktree ')]
    except (OSError, subprocess.SubprocessError):
        return [Path(root)]


def number(value):
    match = re.fullmatch(r'\s*([-+]?\d[\d,]*(?:\.\d+)?)\s*(?:\([^)]*\))?\s*', str(value))
    if not match:
        return None
    n = float(match[1].replace(',', ''))
    return int(n) if n.is_integer() else n


def tables(text):
    """Quartus ASCII tables, including exported report panels."""
    title, header = '', None
    for line in text.splitlines():
        if not line.startswith(';'):
            if not line.strip():
                header = None
            continue
        cells = [x.strip() for x in line.strip().strip(';').split(';')]
        if len(cells) == 1:
            title, header = cells[0], None
        elif len(cells) == 2 and any(x in title.lower() for x in ('summary', 'settings')) and 'ram' not in title.lower():
            yield title, {'metric': cells[0], 'value': cells[1]}
        elif header is None:
            header = cells
        elif len(cells) == len(header):
            yield title, dict(zip(header, cells))


def hierarchy_name(value):
    return str(value).strip('|').rstrip('|')


def inside(endpoint, subtree):
    # RAM/timing names often omit the top-level entity present in hierarchy tables.
    endpoint, subtree = hierarchy_name(endpoint), hierarchy_name(subtree)
    candidates = [subtree, subtree.split('|', 1)[-1]]
    return any(endpoint == s or endpoint.startswith(s + '|') for s in candidates if s)


def select_rows(rows, text='', column='', minimum='', maximum='', category='', subtree='', direction='either', sort='', reverse=False):
    result = []
    for row in rows:
        if text.casefold() not in json.dumps(row, ensure_ascii=False).casefold():
            continue
        if category and category not in (str(row.get('check', '')), str(row.get('corner', '')), str(row.get('severity', ''))):
            continue
        if subtree:
            if 'from' in row:
                a, b = inside(row['from'], subtree), inside(row['to'], subtree)
                if not {'either': a or b, 'incoming': b and not a, 'outgoing': a and not b, 'internal': a and b}[direction]:
                    continue
            elif not inside(row.get('hierarchy', ''), subtree):
                continue
        value = number(row.get(column, ''))
        if minimum != '' and (value is None or value < float(minimum)):
            continue
        if maximum != '' and (value is None or value > float(maximum)):
            continue
        result.append(row)
    def key(row):
        value = row.get(sort)
        numeric = number(value)
        return (0, numeric) if numeric is not None else (1, str(value).casefold())
    known = [r for r in result if r.get(sort) is not None]
    unknown = [r for r in result if r.get(sort) is None]
    return sorted(known, key=key, reverse=reverse) + unknown if sort else result


def timing_context(label):
    check = next((c for c in ('setup', 'hold', 'recovery', 'removal', 'minimum pulse width') if c in label.lower()), 'unavailable')
    corner = re.search(r'(Slow|Fast)\s+\d+mV\s+(-?\d+)C', label, re.I)
    if corner:
        corner = corner[1].lower() + '_' + corner[2]
    else:
        corner = (re.search(r'(?:slow|fast)_[-\d]+', label.lower()) or ['unavailable'])[0]
    return check, corner


def stage_files(paths, stage):
    allowed = STAGES[:STAGES.index(stage) + 1] if stage in STAGES else ()
    return [Path(p) for p in paths if Path(p).suffix in ('.qsf', '.sdc') or
            any(Path(p).name.endswith('.' + s + ext) for s in allowed for ext in ('.rpt', '.summary')) or
            (stage == 'sta' and not any('.' + s + '.' in Path(p).name for s in STAGES))]


def parse_reports(paths, stage):
    data = {view: [] for view in VIEWS}
    data['provenance'] = []
    data['resources'] = {}
    data['global_verdict'] = 'unavailable: sampled paths do not prove global timing acceptance'
    data['coverage'] = 'Parsed reports only; sampled timing paths are not a global timing verdict.'
    for path in sorted(map(Path, paths)):
        if not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
            data['Diagnostics'].append(dict(severity='unavailable',message='Report missing or exceeds 64 MiB parser bound',source=str(path)))
            continue
        text = path.read_text(errors='replace')
        source = str(path)
        data['provenance'].append({'path': source, 'sha256': digest(path)})
        if path.name.endswith('.map.summary') and stage != 'map':
            continue
        if path.suffix in ('.qsf', '.sdc'):
            for line in text.splitlines():
                if line.strip() and not line.lstrip().startswith('#'):
                    data['Settings'].append({'setting': line, 'source': source, 'evidence': 'recorded input; not proof applied'})
            continue
        if path.name.endswith('.sta.summary'):
            for kind, slack, tns in re.findall(r"Type\s*:\s*(.+)\nSlack\s*:\s*([^\n]+)\nTNS\s*:\s*([^\n]+)", text):
                check, corner = timing_context(kind)
                clock = (re.search(r"'(.+)'", kind) or ['', 'unavailable'])[1]
                data['Timing'].append(dict(kind='clock summary', check=check, corner=corner, clock=clock,
                                           slack=number(slack), TNS=number(tns), source=source))
        raw_panel = ''
        for line in text.splitlines():
            if line.startswith(';') and len(line.strip().strip(';').split(';')) == 1:
                raw_panel = line.strip().strip(';').strip()
            if stage != 'map' and ('Analysis & Synthesis' in raw_panel or '.map.' in path.name):
                continue
            pair = re.match(r'\s*([^:;]+)\s*:\s*(.+)', line) if path.suffix == '.summary' else None
            resource = re.match(r';\s*([^;]+);\s*([\d,]+\s*/\s*[\d,]+\s*\([^;]*)', line)
            if (pair or resource) and not (stage != 'map' and '.map.' in path.name):
                label, value = (pair or resource).groups()
                label = label.strip()
                resource_label = bool(re.search(r'logic|register|memory|\bM9Ks?\b|\bPLLs?\b|pins|DSP|multiplier|UFM|ADC|LABs', label, re.I))
                usage = re.match(r'\s*([\d,]+)\s*/\s*([\d,]+)(?:\s|$)', value)
                if usage and resource_label:
                    data['resources'][label] = dict(used=int(usage[1].replace(',', '')), available=int(usage[2].replace(',', '')), source=source)
                elif resource_label and number(value) is not None:
                    data['resources'][label] = dict(used=number(value), available=None, source=source)
                if pair and not path.name.endswith('.sta.summary'):
                    data['Summary'].append(dict(metric=label, value=value.strip(), source=source))
                    data['Settings'].append(dict(setting=label, value=value.strip(), source=source))
            if re.search(r'\b(?:Warning|Error|Critical Warning)\s*(?:\(|:)', line, re.I):
                data['Diagnostics'].append({'severity': 'error' if 'error' in line.lower() else 'warning', 'message': line.strip(), 'source': source})
        for title, fields in tables(text):
            if stage != 'map' and ('Analysis & Synthesis' in title or '.map.' in path.name):
                continue
            if stage == 'map' and ('Fitter' in title or '.fit.' in path.name):
                continue
            row = dict(fields, source=source, panel=title)
            keys = ' '.join(fields).lower()
            if 'Full Hierarchy Name' in fields:
                row['hierarchy'] = hierarchy_name(fields['Full Hierarchy Name'])
                for target, names in {'logic': ['Logic Cells', 'ALMs'], 'registers': ['Dedicated Logic Registers'], 'M9Ks': ['M9Ks'], 'bits': ['Memory Bits'], 'DSP': ['DSP Elements'], 'pins': ['Pins']}.items():
                    value = next((fields[n] for n in names if n in fields), None)
                    row[target] = number(value)
                    own = re.search(r'\((\d[\d,]*)\)', value or '')
                    row[target + ' own'] = int(own[1].replace(',', '')) if own else None
                data['Hierarchy'].append(row)
            elif ('ram summary' in title.lower() or ('Port A Depth' in fields and 'Name' in fields)):
                row['hierarchy'] = fields.get('Name', fields.get('RAM Name', next(iter(fields.values()))))
                for target, names in {'M9Ks': ['M9Ks', 'M9K'], 'bits': ['Size', 'Total Bits'], 'width': ['Port A Width'], 'depth': ['Port A Depth']}.items():
                    row[target] = number(next((fields[n] for n in names if n in fields), None))
                data['RAMs'].append(row)
            elif 'slack' in keys and ('clock' in keys or 'from' in keys):
                row['slack'] = number(next((v for k, v in fields.items() if 'slack' in k.lower()), ''))
                row['TNS'] = number(fields.get('TNS', fields.get('End Point TNS',fields.get('Endpoint TNS'))))
                row['check'], row['corner'] = timing_context(title + source)
                row['kind'] = 'sample summary' if 'From Node' in fields else 'clock summary'
                row['clock'] = fields.get('Clock', fields.get('Clock Name', 'unavailable'))
                if 'From Node' in fields:
                    row.update({'from': fields['From Node'], 'to': fields.get('To Node', 'unavailable'), 'launch clock': fields.get('Launch Clock'), 'latch clock': fields.get('Latch Clock')})
                if row['kind'] != 'sample summary' and 'worst-case timing paths' not in title.lower():
                    data['Timing'].append(row)
            elif any(x in (title + source).lower() for x in ('unconstrained', 'ignored', 'check_timing', 'diagnostic', 'no clock')):
                data['Diagnostics'].append(dict(row, severity='timing diagnostic'))
            elif any(x in title.lower() for x in ('setting', 'sdc', 'clock')):
                data['Settings'].append(row)
            elif any(x in title.lower() for x in ('resource', 'summary')) and 'metric' in row:
                data['Summary'].append(row)
                if any(k in row['metric'].lower() for k in ('device', 'family', 'version', 'revision', 'entity', 'status', 'seed')):
                    data['Settings'].append(row)
        # Keep complete path text, including every delay-step table, in details/export.
        blocks = re.split(r'(?=^[ \t]*;?[ \t]*Path #\d+:)', text, flags=re.M)
        for block in ([] if path.name.startswith('panel_') else blocks[1:]):
            slack = re.search(r'Path #\d+:\s*(?:\w+\s+)?([-+]?\d+(?:\.\d+)?)\s*(?:ns)?\s*(?:\(.*?\))?\s*slack', block, re.I)
            if not slack:
                slack = re.search(r'(?:Slack\s*;|slack\s*(?:[:=]|is))\s*([-+]?\d+(?:\.\d+)?)', block, re.I)
            def endpoint(label):
                m = re.search(r';\s*' + label + r'\s*;\s*([^;\n]+)', block, re.I)
                return m[1].strip() if m else 'unavailable: not reported'
            data['Timing'].append({'kind': 'sample path', 'slack': float(slack[1]) if slack else None,
                'from': endpoint('From Node'), 'to': endpoint('To Node'),
                'launch clock': endpoint('Launch Clock'), 'latch clock': endpoint('Latch Clock'),
                'check': next((c for c in ('setup', 'hold', 'recovery', 'removal') if c in (block[:150] + path.name).lower()), 'unavailable'),
                'corner': (re.search(r'(?:slow|fast)_[\-\d]+', path.name) or ['unavailable'])[0],
                'detail': block, 'source': source})
    for view in ('Hierarchy', 'RAMs'):
        unique_rows = {}
        for row in data[view]:
            unique_rows.setdefault(row['hierarchy'], row)
        data[view] = list(unique_rows.values())
    # Reports may repeat summary tables; retain unique evidence rows per clock/check/corner/slack.
    unique = {}
    for row in data['Timing']:
        key = (row.get('kind'), row.get('check'), row.get('corner'), row.get('clock'), row.get('slack'), row.get('from'), row.get('to'), row.get('detail'))
        unique.setdefault(key, row)
    data['Timing'] = list(unique.values())
    summaries = [r for r in data['Timing'] if r.get('kind') == 'clock summary' and r.get('slack') is not None]
    data['timing_summary'] = dict(rows=len(summaries), worst_slack=min((r['slack'] for r in summaries), default=None),
        tns=sum(number(r.get('TNS')) for r in summaries) if summaries and all(number(r.get('TNS')) is not None for r in summaries) else None,
        note='TNS sum of reported clock/check/corner rows; not unique endpoint count or hardware acceptance')
    summary_rows = {r['metric']:r for r in data['Summary'] if 'metric' in r}
    data['Summary'] = list(summary_rows.values()) + [dict(metric=k, used=v['used'], available=v['available'], source=v['source']) for k,v in data['resources'].items()]
    data['Timing'] = select_rows(data['Timing'], sort='slack')
    data['stage'] = stage
    data['evidence'] = 'synthesis estimate' if stage == 'map' else 'fitted report' if stage == 'fit' else 'timing report'
    return data


def report_files(folder):
    """Only recorded run files; never substitute live project settings."""
    folder = Path(folder)
    found = []
    for base, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in ('db', 'incremental_db', '.git')]
        if len(Path(base).relative_to(folder).parts) > 3:
            dirs[:] = []
            continue
        found.extend(Path(base) / f for f in files if f.endswith(('.rpt', '.summary', '.qsf', '.sdc')))
    return sorted(found)


def staged_root(folder):
    folder = Path(folder)
    return next((p for p in folder.parents if (p / 'src').is_dir() and (p / 'inputs.json').is_file()), folder)


def compiled_inputs(folder):
    root = staged_root(folder)
    return sorted(p for p in root.rglob('*') if p.is_file() and 'output_files' not in p.relative_to(root).parts
                  and p.suffix not in ('.rpt', '.summary', '.log'))


def report_identity(paths):
    return hashlib.sha256(json.dumps([(str(p), digest(p)) for p in paths], sort_keys=True).encode()).hexdigest()


class HWStore:
    def __init__(self, root, destination=None):
        self.root = Path(root)
        self.path = Path(destination) if destination else checkouts(root)[0] / 'workdir/dashboard/hw'

    def preferences(self):
        try:
            return json.loads((self.path / 'preferences.json').read_text())
        except (OSError, ValueError):
            return {}

    def save_preferences(self, prefs):
        atomic_json(self.path / 'preferences.json', prefs)

    def save(self, run, data, tool='passive'):
        key = hashlib.sha256(f"{run['id']}:{run['identity']}:{data['stage']}:{RECIPE}:{tool}".encode()).hexdigest()
        value = dict(run=run, data=data, recipe=RECIPE, tool=tool, saved=time.time(), key=key)
        atomic_json(self.path / 'snapshots' / (key + '.json'), value)
        return value

    def snapshots(self):
        result = []
        for path in (self.path / 'snapshots').glob('*.json'):
            try:
                result.append(json.loads(path.read_text()))
            except (OSError, ValueError):
                continue
        return sorted(result, key=lambda s: s['saved'], reverse=True)

    def export(self, rows, run, kind):
        dest = self.path / 'exports' / f"{time.time_ns()}.{kind}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        if kind == 'json':
            atomic_json(dest, run)
        else:
            columns = list(dict.fromkeys(k for r in rows for k in r))
            with dest.open('x', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=columns)
                writer.writeheader()
                writer.writerows(rows)
        return dest


def project_names(root):
    """Configuration supplies naming only, never historical settings or revision."""
    names = {}
    for cfg in (Path(root) / 'src').glob('*/cfg/*.json'):
        try:
            record = json.loads(cfg.read_text())
            project = cfg.parent.parent.name
            for key in ('project','top'):
                if isinstance(record.get(key),str):
                    names[record[key]] = project
            for name,target in record.get('targets',{}).items():
                names[name] = project
                if isinstance(target.get('top'),str):
                    names[target['top']] = project
        except (OSError,ValueError,AttributeError):
            continue
    return names


def recorded_project(folder, paths, names):
    identities = {p.stem for p in Path(folder).glob('*.qpf')}
    for path in paths:
        if path.suffix == '.summary':
            text = path.read_text(errors='replace')[:65536]
            identities.update(re.findall(r'(?:Revision Name|Top-level Entity Name)\s*:\s*(\S+)',text))
        elif path.name.endswith(('.fit.rpt','.map.rpt')):
            with path.open(errors='replace') as f:
                text = f.read(65536)
            identities.update(re.findall(r';\s*(?:Revision Name|Top-level Entity Name)\s*;\s*([^;\s]+)',text))
    matched = {names[name] for name in identities if name in names}
    if len(matched) == 1:
        return matched.pop()
    path_projects = set(Path(folder).parts) & set(names.values())
    return path_projects.pop() if len(path_projects) == 1 else 'Unassigned'


def discover(root, added=()):
    runs, folders, visited = [], set(), 0
    names = project_names(root)
    for scope in [p / 'workdir' for p in checkouts(root)] + [Path(p) for p in added]:
        for base, dirs, files in os.walk(scope):
            dirs[:] = [d for d in dirs if d not in ('db', 'incremental_db', 'venv', 'node_modules', '.git', 'hw', 'hw-extraction', 'obj_dir', 'hw-01', 'local-issues', 'dashboard', 'fixtures') and not d.startswith('extract-') and 'fixture' not in d]
            visited += 1
            if visited > 50000:
                break
            if any(f.endswith(('.fit.rpt', '.map.rpt', '.sta.rpt', '.qpf')) for f in files) or (Path(base) == scope and scope in [Path(p) for p in added] and any(f.endswith('.rpt') for f in files)):
                folder = Path(base)
                if folder.name == 'output_files':
                    folder = folder.parent
                folders.add(folder.resolve())
    for folder in sorted(folders):
        paths = report_files(folder)
        if not paths:
            paths = sorted(folder.glob('*.qpf'))
        if not paths:
            continue
        project = recorded_project(folder,paths,names)
        stages = [s for s in STAGES if any(p.name.endswith((f'.{s}.rpt', f'.{s}.summary')) for p in paths)] or ['incomplete']
        identity = report_identity([*paths, *compiled_inputs(folder)])
        revision = 'unavailable: no historical revision record'
        for parent in [folder, *list(folder.parents)[:5]]:
            for name in ('run.json', 'result.json', 'manifest.json', 'cached-staging.json'):
                try:
                    record = json.loads((parent / name).read_text())
                    candidate = record.get('revision') or record.get('git_sha') or record.get('source_revision')
                    if isinstance(candidate, str) and re.fullmatch('[0-9a-f]{7,40}', candidate):
                        revision = candidate
                except (OSError, ValueError):
                    pass
        summaries = '\n'.join(p.read_text(errors='replace') for p in paths if p.suffix == '.summary')
        status = 'failed' if re.search(r'(?:Status\s*:\s*Failed|unsuccessful)', summaries, re.I) else 'successful' if re.search(r'Status\s*:\s*Successful', summaries, re.I) else 'incomplete'
        date = datetime.fromtimestamp(max(p.stat().st_mtime for p in paths), timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
        runs.append(dict(status=status, date=date, date_source='latest recorded report/input modification time', id=hashlib.sha256(str(folder).encode()).hexdigest(), folder=str(folder),
                         project=project, build=str(folder), stages=stages, identity=identity,
                         modified=max(p.stat().st_mtime for p in paths), revision=revision,
                         files=[str(p) for p in paths]))
    return sorted(runs, key=lambda r: r['modified'], reverse=True)
