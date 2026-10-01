#!/usr/bin/env python3
"""Native fitter/STA acceptance for the Linux DE10-Lite implementation (#102).

Pure, read-only: parses Quartus map/fit/STA report text and compares it with
the single implementation's declarative contract
(`cfg/fit_acceptance.json`; the former retained profile's contract was
retired with that profile and its selector is refused). It never launches a tool, never
rewrites a report, and never derives an expectation from the report under
review. Owning contract: wiki/tools/n2l-quartus/SPEC.md "Native acceptance".

Verdict is one of PASS / FAIL / BLOCKED. FAIL is a contradicted expectation
(wrong row, negative slack, missing path). BLOCKED is an observation the
contract has no disposition for (an undeclared check_timing subject, an
unattributed generated file, an undeclared SDC exception or clock transfer,
a compile that mutated the staged QSF without an exact evidence-scoped
disposition, an incomplete run record): it is
reported for review, never accepted. PASS requires zero failures AND zero
blocked items, a verified externally pinned snapshot, a working copy whose
files are byte-identical to that snapshot (or explicitly recorded as
mutated), an owned run record whose report hashes match the files read, and
Quartus's own version string in that record.

Malformed report tables (a row whose cell count differs from its header,
duplicate keyed rows, duplicate titled tables that must be unique) raise
rather than being dropped or overwritten.

Claims stay distinct: a PASS here is fitted mapping and static timing against
the declared constraints. It is not simulation, not diagnostics classification
(`n2l_quartus.py --check-warnings`), and not physical/board evidence.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'src/nand2linux/tools'))
import n2l_quartus  # noqa: E402  (verify_snapshot, MANIFEST)

PROFILE = 'cached'   # the single implementation's contract identity (renamed at C5)
CONFIGS = {PROFILE: ROOT / 'src/nand2linux/cfg/fit_acceptance.json'}
RETIRED_PROFILE = ('the "retained" board profile and its contract (then at cfg/fit_acceptance.json) were retired by issue #102 '
                   '(single implementation, never built here); only the single profile is accepted and no retired '
                   'input is mapped onto it')
AUDIT_DIR = 'output_files/audit'
# The owned native launch has exactly two phases: the full compile through the
# quartus_sh flow parent (map, fit, asm and the flow's own STA, whose child
# statuses the parent does not expose; the stage reports prove them) and the
# timing audit through quartus_sta with the staged audit.tcl.
RUN_PHASES = (('full_compile', 'quartus_sh', ('--flow', 'compile')), ('timing_audit', 'quartus_sta', ('-t', 'audit.tcl')))
# Beside the output_files reports, acceptance reads the generated
# db/altsyncram_<tag>.tdf header of every fitted RAM variant (the only record of
# the megafunction's DEVICE_FAMILY and POWER_UP_UNINITIALIZED); the run record's
# `reports` must therefore also list `db/altsyncram_<tag>.tdf` with its hash.
RAM_TAIL = re.compile(r'\|altsyncram_(\w+):auto_generated\|ALTSYNCRAM$')
KNOWN_SDC_TABLES = {'Create Clock', 'Create Generated Clock', 'Set Clock Uncertainty', 'Set Input Delay', 'Set Output Delay',
                    'Set False Path', 'Set Clock Groups', 'Set Maximum Delay', 'Set Minimum Delay', 'Derive PLL Clocks', 'Derive Clock Uncertainty'}


def load_config(profile=PROFILE):
    if profile not in CONFIGS:
        raise ValueError(f'profile {profile!r}: {RETIRED_PROFILE}')
    return json.loads(CONFIGS[profile].read_text())


def read_report(path):
    """Quartus reports carry a Latin-1 degree byte and, from a Windows tool,
    CRLF line ends; decode Latin-1 and normalise line ends for the parsers."""
    return Path(path).read_bytes().decode('latin-1').replace('\r\n', '\n')


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ----------------------------------------------------------------- tables
def _cells(line):
    line = line.strip()
    if not (line.startswith(';') and line.endswith(';')):
        return None
    return [c.strip() for c in line[1:-1].split(';')]


def tables(text):
    """Every titled Quartus table as (title, header, rows). A title is a
    one-cell `; Title ;` line followed by a `+` rule and a header line; rows
    run until the closing `+` rule. A row whose cell count differs from the
    header is malformed and raises (never silently dropped)."""
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        cells = _cells(lines[i])
        if cells is not None and len(cells) == 1 and i + 2 < len(lines) and lines[i + 1].lstrip().startswith('+'):
            header = _cells(lines[i + 2])
            if header and len(header) >= 2:
                title = cells[0]
                j = i + 3
                if j < len(lines) and lines[j].lstrip().startswith('+'):
                    j += 1
                rows = []
                while j < len(lines):
                    row = _cells(lines[j])
                    if row is None:
                        break
                    if len(row) != len(header):
                        raise ValueError(f'malformed row in table {title!r}: {len(row)} cells for {len(header)} columns')
                    rows.append(dict(zip(header, row)))
                    j += 1
                out.append((title, header, rows))
                i = j
                continue
        i += 1
    return out


def table(text, title):
    found = [t for t in tables(text) if t[0] == title]
    if len(found) != 1:
        raise ValueError(f'expected exactly one table titled {title!r}, found {len(found)}')
    return found[0][2]


def _keyed(rows, key, what):
    out = {}
    for row in rows:
        if row[key] in out:
            raise ValueError(f'duplicate {what} row: {row[key]}')
        out[row[key]] = row
    return out


# ------------------------------------------------------------ fit report
def _two_column(text, title):
    """A Quartus two-column summary table (its first entry sits in the header
    position) as key -> value. Exactly one table with that title may exist and
    keys are unique; a duplicated table or key is malformed and raises."""
    found = [(header, rows) for t, header, rows in tables(text) if t == title]
    if len(found) != 1:
        raise ValueError(f'expected exactly one table titled {title!r}, found {len(found)}')
    header, rows = found[0]
    out = {}
    for key, value in [tuple(header[:2])] + [tuple(list(row.values())[:2]) for row in rows]:
        if key in out:
            raise ValueError(f'duplicate {title} entry {key!r}')
        out[key] = value
    return out


def _resource_usage(text):
    """The one `Fitter Resource Usage Summary` table as top-level key -> value.
    The table is hierarchical: `-- ...` breakdown rows legitimately repeat under
    different parents and blank rows separate groups, so only top-level
    resource names must be unique; a repeated top-level name (for example a
    second, contradictory `M9Ks`) is malformed and raises. The header row is a
    real header (`Resource`/`Usage`), not an entry."""
    found = [(header, rows) for t, header, rows in tables(text) if t == 'Fitter Resource Usage Summary']
    if len(found) != 1:
        raise ValueError(f'expected exactly one Fitter Resource Usage Summary table, found {len(found)}')
    header, rows = found[0]
    if header[:2] != ['Resource', 'Usage']:
        raise ValueError(f'Fitter Resource Usage Summary header {header[:2]} is not [Resource, Usage]')
    out = {}
    for row in rows:
        key, value = list(row.values())[:2]
        if key == '' or key.startswith('--'):
            continue
        if key in out:
            raise ValueError(f'duplicate Fitter Resource Usage Summary resource {key!r}')
        out[key] = value
    return out


def _count(value):
    match = re.match(r'([\d,]+)\s*(?:/\s*([\d,]+))?', value or '')
    if not match:
        raise ValueError(f'unreadable resource value {value!r}')
    return int(match[1].replace(',', '')), (int(match[2].replace(',', '')) if match[2] else None)


def parse_fit(text):
    """RAM rows, resource totals, virtual pins, version/device/status/top. The
    critical resources (M9Ks, PLLs, virtual pins) come from the resource usage
    table; where the Fitter Summary states the same fact it must agree."""
    rams = table(text, 'Fitter RAM Summary')
    fit_summary = _two_column(text, 'Fitter Summary')
    usage = _resource_usage(text)
    for key in ('M9Ks', 'PLLs', 'Virtual pins'):
        if key not in usage:
            raise ValueError(f'fit report resource usage lacks {key!r}')
    for summary_key, usage_key in (('Total PLLs', 'PLLs'), ('Total virtual pins', 'Virtual pins')):
        if summary_key in fit_summary and _count(fit_summary[summary_key]) != _count(usage[usage_key]):
            raise ValueError(f'Fitter Summary {summary_key!r}={fit_summary[summary_key]!r} contradicts resource usage {usage_key!r}={usage[usage_key]!r}')
    for key, value in usage.items():
        fit_summary['usage:' + key] = value

    settings = [row for title, _, rows in tables(text) if title == 'Fitter Settings'
                for row in rows if row.get('Option') == 'Reserve all unused pins']
    return {'unused_pin_setting': settings[0].get('Setting') if len(settings) == 1 else None,
            'rams': rams, 'm9ks': _count(usage['M9Ks']), 'plls': _count(usage['PLLs']), 'virtual_pins': _count(usage['Virtual pins'])[0],
            'status': fit_summary.get('Fitter Status', ''), 'device': fit_summary.get('Device', ''),
            'version': fit_summary.get('Quartus Prime Version', ''), 'top': fit_summary.get('Top-level Entity Name', '')}


def exact_qsf_disposition(config, manifest_sha, before, after, version, fitted_setting, working_copy=None, qsf=None):
    """Evidence-scoped equivalence; never a general mutation permission."""
    observed = (manifest_sha, hashlib.sha256(before).hexdigest(), hashlib.sha256(after).hexdigest(),
                version, fitted_setting)
    specs = config.get('qsf_mutation_dispositions', [])
    matches = [spec for spec in specs if observed == tuple(spec[k] for k in
               ('snapshot_sha256', 'before_sha256', 'after_sha256', 'quartus_version', 'fitted_unused_pin_setting'))]
    if len(matches) != 1:
        return False
    old = before.decode('ascii').replace('\r\n', '\n')
    new = after.decode('ascii').replace('\r\n', '\n')
    policy = 'set_global_assignment -name RESERVE_ALL_UNUSED_PINS "AS INPUT TRI-STATED"'
    suffix = '\nset_global_assignment -name LAST_QUARTUS_VERSION "25.1std.0 Lite Edition"\nset_global_assignment -name RESERVE_ALL_UNUSED_PINS_NO_OUTPUT_GND "AS INPUT TRI-STATED"'
    if old.splitlines().count(policy) != 1:
        return False
    if not matches[0].get('same_file_aliases'):
        return new == old + suffix
    if not working_copy or not qsf or not new.startswith(old + suffix + '\n'):
        return False
    return same_file_qsf_aliases(old, new[len(old + suffix + '\n'):], working_copy, qsf)


def same_file_qsf_aliases(original, appended, working_copy, qsf):
    """Only ordered duplicate source references to this same WSL working copy.

    The caller additionally pins the whole before/after byte hashes. No source,
    library, constraint or setting can be introduced by this equivalence check.
    """
    import shlex
    expected = []
    for line in original.splitlines():
        words = shlex.split(line, comments=True)
        if words[:2] != ['set_global_assignment', '-name'] or len(words) < 4:
            continue
        if words[2] in ('SYSTEMVERILOG_FILE', 'SDC_FILE', 'VHDL_FILE'):
            relative = n2l_quartus._lexical_repo_path(Path(qsf).parent.as_posix(), words[3])
            expected.append((words[2], relative, words[4:]))
    rows = [shlex.split(line) for line in appended.splitlines() if line.strip()]
    if len(rows) != len(expected):
        return False
    prefixes = set()
    for row, (kind, relative, options) in zip(rows, expected):
        if len(row) < 4 or row[:3] != ['set_global_assignment', '-name', kind] or row[4:] != options:
            return False
        suffix = str(Path(working_copy) / relative)
        if not row[3].endswith(suffix):
            return False
        prefix = row[3][:-len(suffix)]
        if not re.fullmatch(r'//(?:wsl\.localhost|wsl\$)/[^/]+', prefix):
            return False
        prefixes.add(prefix)
    return len(prefixes) == 1


def parse_flow(text):
    """Flow Summary facts: the flow parent's status and version (two-column table)."""
    facts = _two_column(text, 'Flow Summary')
    if 'Flow Status' not in facts:
        raise ValueError('flow report lacks Flow Status')
    return facts


def _typed_parameter_value(row):
    """One map-report parameter cell as the contract states it. Quartus prints
    integer megafunction parameters (WIDTH_A, NUMWORDS_A, ...) as 32-bit
    `Unsigned Binary` strings and some as `Signed Integer`; the contract
    states decimal text, so the typed forms are decoded exactly and every
    other type is the literal cell without surrounding quotes."""
    value = row['Value'].strip('"')
    kind = (row.get('Type') or '').strip()
    if kind == 'Unsigned Binary':
        if not re.fullmatch(r'[01]{1,64}', value):
            raise ValueError(f'parameter {row["Parameter Name"]} is typed Unsigned Binary but reads {value!r}')
        return str(int(value, 2))
    if kind == 'Signed Integer':
        if not re.fullmatch(r'-?\d+', value):
            raise ValueError(f'parameter {row["Parameter Name"]} is typed Signed Integer but reads {value!r}')
        return str(int(value))
    return value


def parse_map_parameters(text):
    """instance -> {PARAMETER: value} for every user/inferred entity block,
    values decoded by their reported Type (see _typed_parameter_value)."""
    out = {}
    for title, header, rows in tables(text):
        match = re.match(r'Parameter Settings for (User|Inferred) Entity Instance: (.+)$', title)
        if match and header[:2] == ['Parameter Name', 'Value']:
            instance = match[2].strip()
            if instance in out:
                raise ValueError(f'duplicate Parameter Settings block for {instance}')
            out[instance] = {r['Parameter Name']: _typed_parameter_value(r) for r in _keyed(rows, 'Parameter Name', 'parameter').values()}
    return out


GENERATED_TOKEN_RE = re.compile(r'^([A-Za-z_]\w*)=("[^"]*"|[^"\s]+)$')
GENERATED_PORT_RE = re.compile(r'^[A-Za-z_]\w*(\[\d+\])?$')


def parse_generated_header(text):
    """(megafunction, {PARAMETER: value}) from the first line of a generated
    db/altsyncram_<tag>.tdf: `--altsyncram KEY="quoted" KEY=123 ... port port`.
    Quartus writes this file for each parameter set it generates; it is the
    only report of the megafunction's DEVICE_FAMILY and POWER_UP_UNINITIALIZED,
    which the map report's Parameter Settings table omits. Every token must be
    a well-formed KEY=VALUE or a bare port name; a duplicated KEY (equal or
    contradictory) or a malformed token is a parse error, never dropped."""
    first = text.splitlines()[0] if text.strip() else ''
    if not first.startswith('--'):
        raise ValueError('generated altsyncram file has no megafunction header line')
    kind, _sep, rest = first[2:].partition(' ')
    if not re.fullmatch(r'[A-Za-z_]\w*', kind):
        raise ValueError(f'generated header names no megafunction: {first[:60]!r}')
    tokens = re.findall(r'[^\s"]+(?:"[^"]*"[^\s"]*)*|"[^"]*"', rest)
    if '"' in rest and rest.count('"') % 2:
        raise ValueError('generated header has an unbalanced quote')
    params = {}
    for token in tokens:
        match = GENERATED_TOKEN_RE.match(token)
        if match:
            # Quartus writes some keys in lower case (read_during_write_mode_port_a);
            # the map report and the contract use upper case, so keys are normalised
            # and a key repeated in any case is a parse error.
            key, value = match.group(1).upper(), match.group(2).strip('"')
            if key in params:
                raise ValueError(f'generated header repeats parameter {key} ({params[key]!r} then {value!r})')
            params[key] = value
        elif not GENERATED_PORT_RE.match(token):
            raise ValueError(f'generated header has a malformed token {token!r}')
    return kind, params


# ------------------------------------------------------------- STA reports
def parse_clocks(text):
    return _keyed(table(text, 'Clocks'), 'Clock Name', 'clock')


def parse_sta_summary(text):
    """[(model, type, clock, slack, tns)] from `Type/Slack/TNS` triples."""
    rows = []
    for match in re.finditer(r"^Type\s*:\s*(.+?) (Setup|Hold|Recovery|Removal|Minimum Pulse Width) '([^']*)'\s*\nSlack\s*:\s*(\S+)\s*\nTNS\s*:\s*(\S+)", text, re.M):
        rows.append((match[1].strip(), match[2], match[3], match[4], match[5]))
    return rows


def parse_check_timing(text):
    counts = {r['Check']: int(r['Number of Issues Found']) for r in _keyed(table(text, 'Summary'), 'Check', 'check_timing').values()}
    details = {}
    for title, header, rows in tables(text):
        if title == 'Summary':
            continue
        if title in details:
            raise ValueError(f'duplicate check_timing detail table {title!r}')
        details[title] = rows
    return {'counts': counts, 'details': details}


def parse_ucp(text):
    summary = {r['Property']: (int(r['Setup']), int(r['Hold'])) for r in _keyed(table(text, 'Unconstrained Paths Summary'), 'Property', 'ucp').values()}
    status = {r['Target']: (r['Clock'], r['Type'], r['Status']) for r in _keyed(table(text, 'Clock Status Summary'), 'Target', 'clock status').values()}
    return {'summary': summary, 'clock_status': status}


def parse_clock_transfers(text):
    """{'setup': {(from, to): 'RR Paths' cell}, 'hold': {...}}"""
    out = {}
    for kind, title in (('setup', 'Setup Transfers'), ('hold', 'Hold Transfers')):
        pairs = {}
        for r in table(text, title):
            key = (r['From Clock'], r['To Clock'])
            if key in pairs:
                raise ValueError(f'duplicate clock transfer row {key}')
            pairs[key] = r['RR Paths']
        out[kind] = pairs
    return out


def parse_timing_reports(text):
    """Every appended `report_timing` block: the check kind, found/violated
    counts, exactly `found` summary rows (else malformed) and the Path Summary
    properties of path #1. A block reporting no paths yields found 0."""
    blocks = re.split(r'(?m)^Report Timing: ', text)[1:]
    out = []
    for block in blocks:
        head = re.match(r'Found (\d+) (setup|hold|recovery|removal) paths? \((\d+) violated\)\.\s*Worst case slack is (\S+)', block)
        if not head:
            if re.match(r'(No paths|Nothing to report)', block):
                out.append({'found': 0, 'violated': 0, 'check': None, 'paths': [], 'path_summary': {}})
                continue
            raise ValueError(f'unreadable report_timing block head: {block.splitlines()[0]!r}')
        found, check = int(head[1]), head[2]
        paths, props = None, {}
        for title, header, rows in tables(block):
            if title == 'Summary of Paths':
                if paths is not None:
                    raise ValueError('two Summary of Paths tables in one report_timing block')
                paths = rows
            elif title == 'Path Summary' and not props:
                props = {r['Property']: r['Value'] for r in rows}
        paths = paths or []
        if len(paths) != found:
            raise ValueError(f'report_timing block claims {found} {check} paths but lists {len(paths)}')
        kind_line = re.search(r'^Path #1: (\w+) slack is (\S+)', block, re.M)
        if found and (not kind_line or kind_line[1].lower() != check):
            raise ValueError(f'report_timing block check {check} has no matching "Path #1: ... slack" line')
        out.append({'found': found, 'check': check, 'violated': int(head[3]), 'worst': head[4], 'paths': paths, 'path_summary': props})
    return out


def parse_summary_report(text):
    """Empty, legacy per-clock, or actual endpoint `Report Timing` summary.
    Formats are exclusive; an empty marker cannot conceal populated rows.
    """
    parsed = list(tables(text))
    if re.search(r'^Nothing to report\.?$', text, re.M):
        if any(rows for _, _, rows in parsed):
            raise ValueError('Nothing to report conflicts with populated timing table')
        return None
    paths = [(header, rows) for title, header, rows in parsed if title == 'Report Timing']
    if paths:
        required = {'Slack', 'From Node', 'To Node', 'Launch Clock', 'Latch Clock',
                    'Relationship', 'Clock Skew', 'Data Delay'}
        if (len(parsed) != 1 or len(paths) != 1 or len(paths[0][0]) != len(required)
                or set(paths[0][0]) != required or not paths[0][1]):
            raise ValueError('malformed endpoint timing summary')
        return {'paths': paths[0][1]}
    found = [(title, rows) for title, header, rows in parsed if 'Clock' in header and 'Slack' in header]
    if len(found) != 1:
        raise ValueError('summary report has neither "Nothing to report" nor exactly one clock/slack table')
    return _keyed(found[0][1], 'Clock', 'summary clock')


def parse_domain_summary(text):
    counts, rows = {}, {}
    for line in text.splitlines():
        m = re.match(r'^(\S+) (setup|hold|recovery|removal) DOMAIN_COUNT (\d+)$', line)
        if m:
            if (m[1], m[2]) in counts:
                raise ValueError(f'duplicate domain count {m[1]} {m[2]}')
            counts[(m[1], m[2])] = int(m[3])
            continue
        m = re.match(r'^(\S+) (setup|hold|recovery|removal) \{(.*)\}$', line)
        if m:
            rows.setdefault((m[1], m[2]), []).append(m[3])
    return counts, rows


def parse_endpoints(text):
    """audit endpoints.list: COUNT kind label n EXPECTED e; NODE kind label name."""
    counts, nodes = {}, {}
    for line in text.splitlines():
        m = re.match(r'^COUNT (\S+) (\S+) (\d+) EXPECTED (-?\d+)$', line)
        if m:
            if m[2] in counts:
                raise ValueError(f'duplicate endpoint collection {m[2]}')
            counts[m[2]] = (int(m[3]), int(m[4]))
            continue
        m = re.match(r'^NODE (\S+) (\S+) (.+)$', line)
        if m:
            nodes.setdefault(m[2], []).append(m[3].strip().strip('{}'))
    for label, (count, expected) in counts.items():
        if len(nodes.get(label, [])) != count or (expected >= 0 and count != expected):
            raise ValueError(f'endpoint collection {label}: {len(nodes.get(label, []))} nodes, COUNT {count}, EXPECTED {expected}')
    return counts, nodes


def parse_reset_groups(text):
    """audit reset_groups.list: GROUP index group count; MEMBER index name.
    Returns [(group, [members])] in index order; counts must match exactly."""
    groups, members = {}, {}
    for line in text.splitlines():
        m = re.match(r'^GROUP (\d+) \{?(.+?)\}? (\d+)$', line)
        if m:
            if int(m[1]) in groups:
                raise ValueError(f'duplicate reset group {m[1]}')
            groups[int(m[1])] = (m[2], int(m[3]))
            continue
        m = re.match(r'^MEMBER (\d+) (.+)$', line)
        if m:
            members.setdefault(int(m[1]), []).append(m[2].strip().strip('{}'))
        elif line.strip():
            raise ValueError(f'unreadable reset group line {line!r}')
    if sorted(groups) != list(range(len(groups))) or set(members) - set(groups):
        raise ValueError('reset group indices are not 0..n-1 or a member names an unknown group')
    out = []
    for index in range(len(groups)):
        group, count = groups[index]
        names = members.get(index, [])
        if len(names) != count or len(set(names)) != count:
            raise ValueError(f'reset group {group}: {len(names)} members listed, COUNT {count}')
        out.append((group, names))
    return out


def parse_reset_group_results(text):
    """audit reset_group_<corner>_<check>.list: PATH|NOPATH index name, in member order."""
    out = {}
    for line in text.splitlines():
        m = re.match(r'^(PATH|NOPATH) (\d+) (.+)$', line)
        if not m:
            if line.strip():
                raise ValueError(f'unreadable reset group result line {line!r}')
            continue
        out.setdefault(int(m[2]), []).append((m[3].strip().strip('{}'), m[1] == 'PATH'))
    return out


def parse_applied_sdc(text):
    """title -> rows; a duplicated SDC table is malformed (Quartus prints one)."""
    out = {}
    for title, header, rows in tables(text):
        if title in out:
            raise ValueError(f'duplicate applied-SDC table {title!r}')
        out[title] = rows
    return out


# ------------------------------------------------------------- acceptance
def _finite_positive(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and number > 0


def _zero(value):
    try:
        return math.isfinite(float(value)) and float(value) == 0.0
    except (TypeError, ValueError):
        return False


def _suffix(name):
    """The bit/field suffix of a register name after its last hierarchy
    separator: `..._Q1H[8]` -> `[8]`, `..._Q1H.visible` -> `.visible`, else ''."""
    leaf = name.rsplit('|', 1)[-1]
    match = re.search(r'(\[\d+\]|\.\w+)$', leaf)
    return match[1] if match else ''


def _has_symlink_component(path):
    node = Path(path.anchor) if path.is_absolute() else Path('.')
    for part in Path(path).parts[1 if path.is_absolute() else 0:]:
        node = node / part
        if node.is_symlink():
            return True
    return False


def _clock_of(text):
    """The clock name inside `[get_clocks {X}]` / `[get_clocks X]`, else the raw text."""
    match = re.match(r'\[get_clocks\s+\{?(.+?)\}?\]$', text.strip())
    return match[1] if match else text.strip()


def _matches_selector(name, pattern):
    """Quartus register glob: brackets are literal bus indices, * and ? glob."""
    expression = re.escape(pattern).replace(r'\*', '.*').replace(r'\?', '.')
    # Quartus reports typed hierarchy (module:instance), while get_registers
    # selectors may name the instance hierarchy without module prefixes.
    instance_name = '|'.join(part.rsplit(':', 1)[-1] for part in name.split('|'))
    return re.fullmatch(expression, name) is not None or (':' not in pattern and re.fullmatch(expression, instance_name) is not None)


def _expand_ports(text, declared):
    """Tokens of a `[get_ports {...}]` / `[get_ports X]` expression, with
    `NAME[*]` expanded against the declared port list."""
    inner = re.search(r'\{(.*?)\}', text)
    if inner:
        tokens = inner[1].split()
    else:
        bare = re.match(r'\[get_ports\s+(.+)\]$', text.strip())
        tokens = [bare[1]] if bare else []
    out = set()
    for token in tokens:
        if token.endswith('[*]'):
            out |= {p for p in declared if p.startswith(token[:-3] + '[')}
        else:
            out.add(token)
    return out


class Acceptance:
    def __init__(self, config):
        self.config = config
        self.failures, self.blocked, self.facts = [], [], {}
        self.consumed = {}  # relative report path -> sha256 actually read
        self.snapshot = None
        self.reports_dir = None
        self.project_dir = None

    def fail(self, message):
        self.failures.append(message)

    def block(self, message):
        self.blocked.append(message)

    def snapshot_file(self, relative):
        path = Path(self.snapshot) / relative if self.snapshot else None
        return path.read_text() if path and path.is_file() else None

    def read(self, reports_dir, relative):
        """Read one report from the output tree. Every component below the
        report directory (audit subdirectory, the file itself) must be a real
        directory or regular file, never a symlink, so no report can be served
        from outside the recorded working copy even with matching bytes."""
        base = Path(reports_dir)
        node = base
        for part in Path(relative).parts:
            node = node / part
            if node.is_symlink():
                raise ValueError(f'report path {relative} has a symlink component ({node.relative_to(base)}); reports must live in the recorded output tree')
        if not node.is_file():
            raise FileNotFoundError(f'report {relative} is not a regular file in the output tree')
        text = read_report(node)
        self.consumed[relative] = hashlib.sha256(node.read_bytes()).hexdigest()
        return text

    def read_generated(self, project_dir, tag):
        """The generated db/altsyncram_<tag>.tdf of the working copy's project
        directory, consumed like a report (its hash must be in the run record
        under `db/altsyncram_<tag>.tdf`); no symlink component is followed."""
        relative = f'db/altsyncram_{tag}.tdf'
        node = Path(project_dir)
        for part in Path(relative).parts:
            node = node / part
            if node.is_symlink():
                raise ValueError(f'generated {relative} has a symlink component; it must live in the recorded working copy')
        if not node.is_file():
            raise FileNotFoundError(f'generated {relative} is not a regular file in the working copy project directory')
        self.consumed[relative] = hashlib.sha256(node.read_bytes()).hexdigest()
        return parse_generated_header(read_report(node))

    # --- mapping
    def accept_fit(self, fit, map_parameters, snapshot_manifest, working_copy):
        cfg = self.config
        rows = fit['rams']
        expected_rows = cfg['rams']
        matched, tags, tag_of_instance = {}, {}, {}
        project_dir = (Path(working_copy) / Path(snapshot_manifest['qsf']).parent
                       if working_copy is not None and snapshot_manifest is not None else None)
        for row in rows:
            name = row['Name']
            tail = RAM_TAIL.search(name)
            if not tail or not row['M9Ks'].isdigit() or row['M9Ks'] == '0':
                self.fail(f'unexpected RAM summary row (not an M9K-allocated altsyncram instance): {name}')
                continue
            instance = name[:tail.start()]
            hits = [e for e in expected_rows if e['instance'] == instance]
            if len(hits) != 1:
                self.fail(f'fitted RAM row has no exact declaration: {instance}')
                continue
            if instance in matched:
                self.fail(f'fitted RAM row duplicated: {instance}')
                continue
            matched[instance] = row
            tags.setdefault(tail[1], set()).add(instance)
            tag_of_instance[instance] = tail[1]
        for e in expected_rows:
            if e['instance'] not in matched:
                self.fail(f'declared RAM instance not fitted: {e["instance"]}')
        for e in expected_rows:
            row = matched.get(e['instance'])
            if not row:
                continue
            checks = [('Type', e['type']), ('Mode', e['mode']), ('Clock Mode', e['clock_mode']),
                      ('Port A Depth', str(e['port_a'][0])), ('Port A Width', str(e['port_a'][1])),
                      ('Port B Depth', str(e['port_b'][0]) if e['port_b'] else '--'),
                      ('Port B Width', str(e['port_b'][1]) if e['port_b'] else '--'),
                      ('Port A Input Registers', e['port_a_input_registers']),
                      ('Port A Output Registers', e['port_a_output_registers']),
                      ('Port B Input Registers', e['port_b_input_registers']),
                      ('Port B Output Registers', e['port_b_output_registers']),
                      ('M9Ks', str(e['m9ks']))]
            if e['rdw_column']:
                checks.append((e['rdw_column'], e['rdw']))
            for column, expected in checks:
                if row.get(column) != expected:
                    self.fail(f'{e["instance"]}: {column} is {row.get(column)!r}, contract {expected!r}')
            if e['mif'] is None:
                if row.get('MIF') != 'None':
                    self.fail(f'{e["instance"]}: MIF {row.get("MIF")!r} on a RAM that must have none')
            else:
                self._bind_mif(e, row, map_parameters.get(e['instance'], {}), snapshot_manifest, working_copy)
            self._check_map_parameters(e, map_parameters, tag_of_instance.get(e['instance']), project_dir)
        total = sum(int(r['M9Ks']) for r in rows if r['M9Ks'].isdigit())
        if total != cfg['resources']['m9ks'] or fit['m9ks'][0] != cfg['resources']['m9ks']:
            self.fail(f'M9K total: rows {total}, resource usage {fit["m9ks"][0]}, contract {cfg["resources"]["m9ks"]}')
        if len(rows) != cfg['resources']['ram_instances']:
            self.fail(f'RAM instance count {len(rows)} differs from contract {cfg["resources"]["ram_instances"]}')
        if fit['plls'][0] != cfg['resources']['plls']:
            self.fail(f'PLL count {fit["plls"][0]} differs from contract {cfg["resources"]["plls"]}')
        if fit['virtual_pins'] != cfg['resources']['virtual_pins']:
            self.fail(f'virtual pins {fit["virtual_pins"]} differs from contract {cfg["resources"]["virtual_pins"]}')
        if not fit['status'].startswith('Successful'):
            self.fail(f'fitter status {fit["status"]!r}')
        if fit['top'] != cfg['top']:
            self.fail(f'fitted top {fit["top"]!r} is not {cfg["top"]!r}')
        if fit['device'] != cfg['device']:
            self.fail(f'fitted device {fit["device"]!r} is not the pinned {cfg["device"]!r}')
        top_parameters = map_parameters.get(f'Top-level Entity: |{cfg["top"]}', {})
        for parameter, expected in cfg.get('top_parameters', {}).items():
            if top_parameters.get(parameter) != expected:
                self.fail(f'mapped top parameter {parameter}={top_parameters.get(parameter)!r}, contract {expected!r}')
        if snapshot_manifest is not None:
            qsf_text = self.snapshot_file(snapshot_manifest['qsf'])
            devices = re.findall(r'^\s*set_global_assignment\s+-name\s+DEVICE\s+(\S+)\s*$', qsf_text or '', re.M)
            if devices != [cfg['device']]:
                self.fail(f'staged QSF DEVICE assignments {devices} differ from the pinned {cfg["device"]!r}')
            for parameter, expected in cfg.get('top_parameters', {}).items():
                values = re.findall(r'^\s*set_parameter\s+-name\s+' + re.escape(parameter) + r'\s+(\S+)\s*$', qsf_text or '', re.M)
                if values != [expected]:
                    self.fail(f'staged QSF {parameter} assignments {values} differ from the pinned {expected!r}')
        attribution = {}
        for tag, instances in sorted(tags.items()):
            backends = {next(e['backend'] for e in expected_rows if e['instance'] == i) for i in instances}
            params = {json.dumps(next(e['map_parameters'] for e in expected_rows if e['instance'] == i), sort_keys=True) for i in instances}
            if len(backends) != 1 or len(params) != 1:
                self.block(f'generated altsyncram_{tag} is shared by different backends/parameter sets: {sorted(instances)}')
            attribution[f'db/altsyncram_{tag}.tdf'] = {'backend': backends.pop() if len(backends) == 1 else sorted(backends),
                                                       'instances': sorted(instances)}
        self.facts['generated_altsyncram_files'] = attribution
        self.facts['ram_rows'] = len(rows)
        self.facts['m9ks'] = total

    def _bind_mif(self, e, row, params, snapshot_manifest, working_copy):
        """The ROM's image is the exact staged .mif: the map INIT_FILE and the
        fitted MIF column must name it, and the file at that exact path under
        the working copy's project directory must have the staged mif_sha256."""
        record = (snapshot_manifest or {}).get('rom_images', {}).get(e['mif']['rom_image'])
        if not record:
            self.block(f'{e["instance"]}: snapshot manifest has no rom_images record {e["mif"]["rom_image"]}')
            return
        init_file = params.get('INIT_FILE')
        if init_file != record['mif']:
            self.fail(f'{e["instance"]}: map INIT_FILE {init_file!r} is not the staged {record["mif"]!r}')
        if row.get('MIF') != record['mif']:
            self.block(f'{e["instance"]}: fitted MIF column {row.get("MIF")!r} is not the staged {record["mif"]!r}; needs attribution')
        if working_copy is None:
            self.block(f'{e["instance"]}: no working copy supplied to bind the MIF bytes')
            return
        path = Path(working_copy) / Path(snapshot_manifest['qsf']).parent / record['mif']
        if path.is_symlink() or not path.is_file() or sha256_file(path) != record['mif_sha256']:
            self.fail(f'{e["instance"]}: {path.relative_to(working_copy)} is missing, a symlink, or differs from the staged mif_sha256')

    def _check_map_parameters(self, e, map_parameters, tag, project_dir):
        """Every contract parameter against the map report's Parameter Settings
        block, with the report's own vocabulary: integer parameters arrive
        typed (decoded by the parser); INTENDED_DEVICE_FAMILY is reported as
        the megafunction's DEVICE_FAMILY; LPM_TYPE and POWER_UP_UNINITIALIZED
        are not reported at all and are taken from independent generated
        evidence, the entity type in the instance path plus the generated
        variant the map names in CBXI_PARAMETER (which must be the variant the
        fitter row names) and that variant's header line, whose parameters
        must also agree with the map block. Nothing is defaulted."""
        block = map_parameters.get(e['instance'])
        if block is None:
            self.fail(f'{e["instance"]}: no Parameter Settings block in the map report')
            return
        variant = f'altsyncram_{tag}' if tag else None
        cbxi = block.get('CBXI_PARAMETER')
        if variant is None or cbxi != variant:
            self.fail(f'{e["instance"]}: map CBXI_PARAMETER {cbxi!r} does not name the fitted generated variant {variant!r}')
        kind, header = None, None
        if project_dir is None:
            self.block(f'{e["instance"]}: no working copy project directory to bind the generated {variant} header')
        elif tag:
            try:
                kind, header = self.read_generated(project_dir, tag)
            except (OSError, ValueError) as exc:
                self.fail(f'{e["instance"]}: generated {variant}: {exc}')
        entity = e['instance'].rsplit('|', 1)[-1].split(':')[0]
        for name, expected in e['map_parameters'].items():
            if expected == '<staged .mif>':
                if not (block.get(name) or '').endswith('.mif'):
                    self.fail(f'{e["instance"]}: map {name}={block.get(name)!r} is not a .mif')
                continue
            if name == 'INTENDED_DEVICE_FAMILY':
                aliases = {block[k] for k in ('INTENDED_DEVICE_FAMILY', 'DEVICE_FAMILY') if k in block}
                if len(aliases) > 1:
                    self.fail(f'{e["instance"]}: map states conflicting device families {sorted(aliases)}')
                observed = block.get('INTENDED_DEVICE_FAMILY', block.get('DEVICE_FAMILY'))
            elif name in ('LPM_TYPE', 'POWER_UP_UNINITIALIZED') and name not in block:
                if header is None:
                    continue          # the missing generated header is already recorded (blocked or failed) above
                if name == 'LPM_TYPE':
                    observed = 'altsyncram' if (entity == 'altsyncram' and (cbxi or '').startswith('altsyncram_')
                                                and kind == 'altsyncram') else None
                else:
                    observed = header.get('POWER_UP_UNINITIALIZED')
            else:
                observed = block.get(name)
            if observed != expected:
                self.fail(f'{e["instance"]}: map parameter {name}={observed!r}, contract {expected!r}')
        if header is not None:
            # The generated variant must be the same megafunction the map block
            # describes, and must never contradict a parameter the map states
            # explicitly (whether or not the contract lists it).
            if kind != 'altsyncram' or ('LPM_TYPE' in block and block['LPM_TYPE'] != kind):
                self.fail(f'{e["instance"]}: generated {variant} is a {kind!r} megafunction, not the altsyncram the map block describes')
            # every parameter both the header and the map state (RDW modes, clock
            # selections, output registers, clock enables, geometry, family, ...)
            for hname in sorted(set(header) & set(block)):
                if header[hname] != block[hname]:
                    self.fail(f'{e["instance"]}: generated {variant} {hname}={header[hname]!r} differs from the map report {block[hname]!r}')
            # the family appears under either alias in the map
            for alias in ('INTENDED_DEVICE_FAMILY',):
                if 'DEVICE_FAMILY' in header and alias in block and header['DEVICE_FAMILY'] != block[alias]:
                    self.fail(f'{e["instance"]}: generated {variant} DEVICE_FAMILY={header["DEVICE_FAMILY"]!r} differs from the map report {alias}={block[alias]!r}')
            # every contract parameter the header states must be the contract's value
            for name, expected in e['map_parameters'].items():
                hname = 'DEVICE_FAMILY' if name == 'INTENDED_DEVICE_FAMILY' else name
                if expected != '<staged .mif>' and hname in header and hname != 'LPM_TYPE' and header[hname] != expected:
                    self.fail(f'{e["instance"]}: generated {variant} {hname}={header[hname]!r}, contract {expected!r}')

    # --- clocks
    def accept_clocks(self, clocks, label):
        cfg = self.config['clocks']
        if set(clocks) != set(cfg):
            self.fail(f'{label}: clock set {sorted(clocks)} differs from contract {sorted(cfg)}')
        for name, expected in cfg.items():
            row = clocks.get(name)
            if not row:
                continue
            for key, column in (('type', 'Type'), ('period', 'Period'), ('rise', 'Rise'), ('fall', 'Fall'),
                                ('divide_by', 'Divide by'), ('multiply_by', 'Multiply by'), ('phase', 'Phase'),
                                ('master', 'Master'), ('inverted', 'Inverted'), ('targets', 'Targets')):
                if key in expected and row.get(column, '') != expected[key]:
                    self.fail(f'{label}: clock {name}: {column} is {row.get(column)!r}, contract {expected[key]!r}')

    def accept_clock_transfers(self, transfers, label):
        declared = {(t['from'], t['to']): t['status'] for t in self.config['clock_transfers']}
        for kind in ('setup', 'hold'):
            observed = transfers.get(kind, {})
            for pair, cell in observed.items():
                status = declared.get(pair)
                if status is None:
                    self.block(f'{label}/{kind}: clock transfer {pair} = {cell!r} has no disposition')
                elif status == 'false path' and cell != 'false path':
                    self.fail(f'{label}/{kind}: transfer {pair} is {cell!r}, contract false path')
                elif status == 'analyzed' and not (cell.startswith('>') or (cell.isdigit() and int(cell) > 0)):
                    self.fail(f'{label}/{kind}: transfer {pair} is {cell!r}, contract analyzed with paths')
            for pair in declared:
                if pair not in observed:
                    self.fail(f'{label}/{kind}: declared clock transfer {pair} absent')

    # --- sta.summary tuples
    def accept_sta_summary(self, rows):
        cfg = self.config
        expected = set()
        for model in cfg['corner_models']:
            for kind, key in (('Setup', 'setup'), ('Hold', 'hold'), ('Recovery', 'recovery'), ('Removal', 'removal'),
                              ('Minimum Pulse Width', 'minimum_pulse_width')):
                for clock in cfg['sta_summary'][key]:
                    expected.add((model, kind, clock))
        seen = {}
        for model, kind, clock, slack, tns in rows:
            key = (model, kind, clock)
            if key in seen:
                self.fail(f'sta.summary duplicate row {key}')
            seen[key] = (slack, tns)
            if not _finite_positive(slack):
                self.fail(f'sta.summary {key}: slack {slack!r} is not finite positive')
            if not _zero(tns):
                self.fail(f'sta.summary {key}: TNS {tns!r} is not 0.000')
        for key in sorted(expected - set(seen)):
            self.fail(f'sta.summary row missing: {key}')
        for key in sorted(set(seen) - expected):
            self.fail(f'sta.summary row not in contract: {key}')
        if len(rows) != cfg['sta_summary']['total_rows']:
            self.fail(f'sta.summary has {len(rows)} rows, contract {cfg["sta_summary"]["total_rows"]}')
        self.facts['sta_summary_rows'] = len(rows)

    # --- check_timing
    def accept_check_timing(self, parsed, label):
        cfg = self.config['check_timing']
        counts, details = parsed['counts'], parsed['details']
        declared = {k: v for k, v in cfg.items() if isinstance(v, dict)}
        for check, count in counts.items():
            if check in declared:
                if count != declared[check]['count']:
                    self.fail(f'{label}: check_timing {check}={count}, disposition {declared[check]["count"]}')
            elif count != 0:
                self.block(f'{label}: check_timing {check}={count} has no documented disposition')
        titles = {'no_clock': 'No Clock', 'virtual_clock': 'Virtual Clock', 'no_input_delay': 'No Input Delay',
                  'no_output_delay': 'No Output Delay', 'partial_min_max_delay': 'Partial Min-Max Delay'}
        for check, spec in declared.items():
            if check not in counts:
                self.fail(f'{label}: check_timing summary lacks {check}')
            if spec['count'] == 0:
                if details.get(titles[check]):
                    self.fail(f'{label}: {titles[check]} detail rows present although the count must be 0')
                continue
            rows = details.get(titles[check])
            if rows is None:
                self.fail(f'{label}: check_timing lacks the {titles[check]} detail table')
                continue
            subjects = [list(r.values())[0] for r in rows]
            if sorted(subjects) != sorted(spec['subjects']):
                self.fail(f'{label}: {titles[check]} subjects {subjects} differ from disposition {spec["subjects"]}')
            if 'reason' in spec:
                reasons = {list(r.values())[1] for r in rows}
                if reasons != {spec['reason']}:
                    self.fail(f'{label}: {titles[check]} reasons {sorted(reasons)} differ from {spec["reason"]!r}')
        for title in details:
            if title not in titles.values():
                self.block(f'{label}: check_timing detail table {title!r} has no disposition')

    # --- ucp / ignored
    def accept_ucp(self, parsed, label):
        cfg = self.config['ucp']
        for prop in cfg['summary_zero']:
            if parsed['summary'].get(prop) != (0, 0):
                self.fail(f'{label}: unconstrained {prop} = {parsed["summary"].get(prop)}')
        status = {t: c for t, (c, _type, _s) in parsed['clock_status'].items()}
        if status != cfg['constrained_targets']:
            self.fail(f'{label}: clock status targets {status} differ from contract')
        for target, (clock, _type, state) in parsed['clock_status'].items():
            if state != 'Constrained':
                self.fail(f'{label}: clock target {target} is {state}')

    def accept_ignored(self, text, label):
        if self.config['ignored_text'] not in text or re.search(r'^\s*;\s*(set_|create_|derive_)', text, re.M):
            self.fail(f'{label}: ignored-constraint report is not exactly "{self.config["ignored_text"]}"')

    # --- timing reports
    def _one_path(self, report, check, label, what):
        """The block is a `check` report with exactly one path whose summary row
        and Path Summary agree; returns the row or None."""
        if report['check'] != check:
            self.fail(f'{label}: {what} report is a {report["check"]} report, expected {check}')
            return None
        if report['found'] != 1 or report['violated'] != 0 or len(report['paths']) != 1:
            self.fail(f'{label}: {what} has {report["found"]} {check} paths ({report["violated"]} violated)')
            return None
        path = report['paths'][0]
        props = report['path_summary']
        for column in ('From Node', 'To Node', 'Launch Clock', 'Latch Clock', 'Slack'):
            if props.get(column) != path.get(column):
                self.fail(f'{label}: {what} Path Summary {column} {props.get(column)!r} differs from the summary row {path.get(column)!r}')
                return None
        if not _finite_positive(path['Slack']):
            self.fail(f'{label}: {what} slack {path["Slack"]} is not finite positive')
        return path

    def accept_singletons(self, reports, ports, launch, latch, check, label, direction):
        if len(reports) != len(ports):
            self.fail(f'{label}: {len(reports)} reports for {len(ports)} pads')
        for port, report in zip(ports, reports):
            path = self._one_path(report, check, label, f'pad {port}')
            if not path:
                continue
            node = path['To Node'] if direction == 'to' else path['From Node']
            if node != port:
                self.fail(f'{label}: report for {port} ends at {node!r}')
            if path['Launch Clock'] != launch or path['Latch Clock'] != latch:
                self.fail(f'{label}: {port} clocks {path["Launch Clock"]}/{path["Latch Clock"]}, contract {launch}/{latch}')

    def accept_frame_gray(self, reports, check, label, endpoints):
        fg = self.config['frame_gray']
        sources, samplers = set(endpoints.get('frame_gray_source', [])), set(endpoints.get('frame_gray_sampler', []))
        if len(sources) != fg['bits'] or len(samplers) != fg['bits']:
            self.fail(f'{label}: frame-Gray inventories have {len(sources)}/{len(samplers)} registers, contract {fg["bits"]}')
        for kind, names, selector in (('source', sources, fg['source'] + '*'), ('sampler', samplers, fg['sampler'] + '*')):
            strays = sorted(n for n in names if not _matches_selector(n, selector) or _suffix(n) not in {f'[{b}]' for b in range(fg['bits'])})
            if strays:
                self.fail(f'{label}: frame-Gray {kind} inventory has registers outside the selector {selector!r}: {strays[:3]}')
        if len(reports) != fg['bits']:
            self.fail(f'{label}: {len(reports)} frame-Gray reports for {fg["bits"]} bits')
        seen_to = set()
        for bit, report in enumerate(reports):
            path = self._one_path(report, check, label, f'frame-Gray bit {bit}')
            if not path:
                continue
            src, dst = path['From Node'], path['To Node']
            if src not in sources or dst not in samplers:
                self.fail(f'{label}: frame-Gray path {src} -> {dst} is not a source/sampler pair from the inventory')
            if _suffix(src) != f'[{bit}]' or _suffix(dst) != f'[{bit}]':
                self.fail(f'{label}: frame-Gray path {src} -> {dst} is not same-index bit {bit}')
            if dst in seen_to:
                self.fail(f'{label}: frame-Gray sampler {dst} reported twice')
            seen_to.add(dst)
            if path['Launch Clock'] != fg['launch'] or path['Latch Clock'] != fg['latch']:
                self.fail(f'{label}: frame-Gray bit {bit} clocks {path["Launch Clock"]}/{path["Latch Clock"]}')

    def accept_cdc_chain(self, chain, reports, check, label, endpoints):
        froms = set(endpoints.get(f'cdc_{chain["label"]}_from', []))
        tos = set(endpoints.get(f'cdc_{chain["label"]}_to', []))
        if len(froms) != chain['bits'] or len(tos) != chain['bits']:
            self.fail(f'{label}: cdc {chain["label"]} inventories have {len(froms)}/{len(tos)} registers, contract {chain["bits"]}')
        for kind, names, selector in (('from', froms, chain['from']), ('to', tos, chain['to'])):
            strays = sorted(n for n in names if not _matches_selector(n, selector))
            if strays:
                self.fail(f'{label}: cdc {chain["label"]} {kind} inventory has registers outside the selector {selector!r}: {strays[:3]}')
        if len(reports) != chain['bits']:
            self.fail(f'{label}: cdc {chain["label"]} has {len(reports)} reports for {chain["bits"]} bits')
        seen_to = set()
        for report in reports:
            path = self._one_path(report, check, label, f'cdc {chain["label"]}')
            if not path:
                continue
            src, dst = path['From Node'], path['To Node']
            if src not in froms or dst not in tos:
                self.fail(f'{label}: cdc {chain["label"]} path {src} -> {dst} is not a from/to pair from the inventory')
            stage_pair = chain.get('stage_pair')
            if stage_pair is not None and (chain['bits'] != 1 or [_suffix(src), _suffix(dst)] != stage_pair):
                self.fail(f'{label}: cdc {chain["label"]} path is not the declared scalar stage pair')
            if stage_pair is None and _suffix(src) != _suffix(dst):
                self.fail(f'{label}: cdc {chain["label"]} path {src} -> {dst} is not same-bit')
            if dst in seen_to:
                self.fail(f'{label}: cdc {chain["label"]} destination {dst} reported twice')
            seen_to.add(dst)
            launch, latch = chain.get('launch', chain.get('clock')), chain.get('latch', chain.get('clock'))
            if path['Launch Clock'] != launch or path['Latch Clock'] != latch:
                self.fail(f'{label}: cdc {chain["label"]} clocks {path["Launch Clock"]}/{path["Latch Clock"]}, contract {launch}/{latch}')
        if len(reports) == chain['bits'] and len(seen_to) == chain['bits'] and seen_to != tos:
            self.fail(f'{label}: cdc {chain["label"]} destinations {sorted(seen_to)} differ from the inventory')

    def accept_worst(self, reports, check, label):
        expected = self.config['worst_paths'][check]
        if len(reports) != 1:
            self.fail(f'{label}: worst-{check} file holds {len(reports)} report blocks, expected 1')
            return
        report = reports[0]
        if report['check'] != check:
            self.fail(f'{label}: worst-{check} report is a {report["check"]} report')
        if report['violated'] != 0 or report['found'] != expected or len(report['paths']) != expected:
            self.fail(f'{label}: worst-{check} report has {report["found"]} paths ({len(report["paths"])} listed, {report["violated"]} violated), contract {expected}')
        if not report['paths'] or not all(_finite_positive(p['Slack']) for p in report['paths']):
            self.fail(f'{label}: worst-{check} report has no paths or a non-positive slack')

    def accept_recovery_removal(self, summary, counts, check, label):
        """`summary` is parse_summary_report's result: None (Nothing to report)
        or per-clock rows. Profiles with no recovery/removal domains require
        None; profiles with domains require exactly those clocks, finite
        positive slack and zero TNS."""
        expected_clocks = self.config['sta_summary'][check]
        if counts.get((label, check)) != len(expected_clocks):
            self.fail(f'{label}: {check} domain count {counts.get((label, check))}, contract {len(expected_clocks)}')
        if not expected_clocks:
            if summary is not None:
                self.fail(f'{label}: {check} must be empty (Nothing to report) for this profile')
            return
        if summary is None:
            self.fail(f'{label}: {check} summary reports nothing although {len(expected_clocks)} domains are declared')
            return
        contract = self.config.get('reset_timing_paths')
        if contract:
            exact_pairs = {tuple(pair) for pair in contract.get('additional_pairs_by_snapshot', {})
                           .get(self.facts.get('snapshot_manifest_sha256'), {}).get(check, [])}
            sources = set(contract.get('sources_by_check', {}).get(check, contract['sources']))
            sources.update(pair[0] for pair in exact_pairs)
            # Additional declared arcs (other clock pairs, or reset domains beyond the SoC
            # contract): each row matches exactly its launch/latch, a declared source and a
            # destination that is exact or directly inside a declared hierarchy group.
            classes = [c for c in contract.get('classes', []) if check in c['checks']]
            class_seen = [set() for _ in classes]
            paths = summary.get('paths', [])
            if len(paths) != contract['reported_paths']:
                self.fail(f'{label}: {check} endpoint path count {len(paths)}, contract {contract["reported_paths"]}')
            seen, all_pairs = set(), set()
            for row in paths:
                pair = (row['From Node'], row['To Node'])
                if pair in all_pairs:
                    self.fail(f'{label}: {check} duplicate reset endpoint pair {pair}')
                all_pairs.add(pair)
                match = next((i for i, c in enumerate(classes)
                              if (row['Launch Clock'], row['Latch Clock']) == (c['launch'], c['latch'])
                              and pair[0] in c['sources']
                              and (pair[1] in c.get('destinations', [])
                                   or pair[1].rsplit('|', 1)[0] in c.get('destination_groups', []))), None)
                if match is not None:
                    class_seen[match].add(pair)
                    if not _finite_positive(row['Slack']):
                        self.fail(f'{label}: {check} reset endpoint slack is not finite positive')
                    continue
                seen.add(pair)
                if (pair[0] not in sources or pair[1] not in contract['destinations']
                        or (pair[0] not in contract.get('sources_by_check', {}).get(check, contract['sources'])
                            and pair not in exact_pairs)):
                    self.fail(f'{label}: {check} reset endpoint outside contract: {pair}')
                if row['Launch Clock'] != contract['clock'] or row['Latch Clock'] != contract['clock']:
                    self.fail(f'{label}: {check} wrong reset path clocks')
                if not _finite_positive(row['Slack']):
                    self.fail(f'{label}: {check} reset endpoint slack is not finite positive')
            if {p[0] for p in seen} != sources:
                self.fail(f'{label}: {check} missing reset source coverage')
            if not exact_pairs.issubset(seen):
                self.fail(f'{label}: {check} missing exact additional reset endpoints')
            # A check whose SoC source list is empty has no SoC rows among the reported worst paths.
            groups_seen = {p[1].rsplit('|', 1)[0] for p in seen}
            allowed = set(contract['destination_groups']) if sources else set()
            if 'group_report' in contract:
                # Coverage comes from the untruncated per-group report; the worst paths only bound it.
                if not groups_seen <= allowed:
                    self.fail(f'{label}: {check} reset destination group outside contract: {sorted(groups_seen - allowed)}')
            elif groups_seen != allowed:
                self.fail(f'{label}: {check} missing reset destination group coverage')
            # Every declared source must appear. The 200-worst truncation decides which of a
            # class's destinations are reported, so its destinations bound rows but are not all required.
            for c, pairs in zip(classes, class_seen):
                if {p[0] for p in pairs} != set(c['sources']):
                    self.fail(f'{label}: {check} reset arc class {c["label"]} source coverage differs from contract')
            return
        if 'paths' in summary:
            self.fail(f'{label}: {check} endpoint table has no owning reset-path contract')
            return
        if set(summary) != set(expected_clocks):
            self.fail(f'{label}: {check} summary clocks {sorted(summary)} differ from contract {sorted(expected_clocks)}')
        for clock, row in summary.items():
            tns = next((v for k, v in row.items() if 'TNS' in k), None)
            if not _finite_positive(row.get('Slack')) or not _zero(tns):
                self.fail(f'{label}: {check} {clock} slack {row.get("Slack")!r} / TNS {tns!r} not positive/zero')

    def accept_reset_groups(self, groups, results, reports, check, label):
        """Every declared reset destination group is timed at this corner/check.

        `groups` is parse_reset_groups output: every register directly inside
        each declared group. `results[i]` marks each member of group i PATH or
        NOPATH (no reset arc), in member order; `reports[i]` holds one
        `-npaths 1` block per PATH member. No worst-N truncation decides
        coverage, and every reported path must be exact."""
        contract = self.config['reset_timing_paths']
        declared = contract['destination_groups']
        if [g for g, _ in groups] != declared:
            self.fail(f'{label}: reset group inventory {[g for g, _ in groups]} differs from contract {declared}')
            return
        sources = set(contract['group_report']['sources'])
        destinations = set(contract['destinations'])
        if len(reports) != len(groups) or set(results) - set(range(len(groups))):
            self.fail(f'{label}: {check} reset group reports/results do not match the {len(groups)} groups')
            return
        for index, ((group, members), blocks) in enumerate(zip(groups, reports)):
            what = f'{check} reset group {group}'
            if not members or any(m.rsplit('|', 1)[0] != group for m in members):
                self.fail(f'{label}: {what} inventory is empty or names a register outside the group')
                continue
            marks = results.get(index, [])
            if [m for m, _ in marks] != members:
                self.fail(f'{label}: {what} PATH/NOPATH results do not list exactly its {len(members)} registers in order')
                continue
            timed_members = [m for m, has_path in marks if has_path]
            if len(blocks) != len(timed_members):
                self.fail(f'{label}: {what} has {len(blocks)} report blocks for {len(timed_members)} PATH registers')
                continue
            timed = 0
            for member, block in zip(timed_members, blocks):
                path = self._one_path(block, check, label, f'{what} register {member}')
                if not path:
                    continue
                timed += 1
                if path['To Node'] != member or member not in destinations:
                    self.fail(f'{label}: {what} path ends at {path["To Node"]!r}, not the declared destination {member!r}')
                if path['From Node'] not in sources:
                    self.fail(f'{label}: {what} path from undeclared source {path["From Node"]!r}')
                if path['Launch Clock'] != contract['clock'] or path['Latch Clock'] != contract['clock']:
                    self.fail(f'{label}: {what} clocks {path["Launch Clock"]}/{path["Latch Clock"]}, contract {contract["clock"]}')
            if not timed:
                self.fail(f'{label}: {what} has no timed path in its per-group report')

    # --- applied SDC values
    def accept_applied_sdc(self, applied, label):
        sdc = self.config['sdc']
        for title in applied:
            if title not in KNOWN_SDC_TABLES:
                self.block(f'{label}: applied SDC table {title!r} is an exception with no disposition')

        def delays(title, spec_list):
            observed = {}
            declared = [p for spec in spec_list for p in spec['ports']]
            for r in applied.get(title, []):
                ports = _expand_ports(r['Ports'], declared)
                if len(ports) != 1:
                    self.fail(f'{label}: {title} row is not one exact port: {r["Ports"]!r}')
                    continue
                port = ports.pop()
                # A blank Flags cell is Quartus's form of a delay given with neither -max nor -min: it applies to both.
                flags = ['-max', '-min'] if r['Flags'] == '' else [r['Flags']]
                expected_fall = next((s.get('clock_fall', False) for s in spec_list if port in s['ports']), False)
                if r.get('Clock Fall', '') != ('-clock_fall' if expected_fall else '') or r.get('Reference Pin', '') != '':
                    self.fail(f'{label}: {title} {port} {r["Flags"]} -clock_fall or a reference pin differs from the SDC')
                for flag in flags:
                    if flag in observed.setdefault(port, {}):
                        self.fail(f'{label}: {title} {port} {flag} constrained twice')
                    observed[port][flag] = (r['Clock Name'], r['Delay'], r.get('Source Latency Included', ''), r['Flags'] == '')
            for spec in spec_list:
                for port in spec['ports']:
                    got = observed.get(port)
                    if not got or set(got) != {'-max', '-min'}:
                        self.fail(f'{label}: {title} lacks both -max and -min for {port}')
                        continue
                    for flag in ('-max', '-min'):
                        clock, delay, latency, single_row = got[flag]
                        if single_row != bool(spec.get('single_row')):
                            self.fail(f'{label}: {title} {port}: {"one blank-flag row" if single_row else "separate -max/-min rows"} where the SDC states the opposite')
                        if clock not in (f'[get_clocks {spec["clock"]}]', f'[get_clocks {{{spec["clock"]}}}]'):
                            self.fail(f'{label}: {title} {port} {flag} clock {clock!r}, contract {spec["clock"]}')
                        if not re.fullmatch(r'-?\d+(\.\d+)?', delay or '') or float(delay) != float(spec[flag[1:]]):
                            self.fail(f'{label}: {title} {port} {flag} delay {delay!r}, contract {spec[flag[1:]]}')
                        if bool(spec.get('source_latency_included')) != (latency.strip() != ''):
                            self.fail(f'{label}: {title} {port} {flag} -source_latency_included differs from contract')
            extra = set(observed) - set(declared)
            if extra:
                self.fail(f'{label}: {title} constrains undeclared ports {sorted(extra)}')
        delays('Set Input Delay', sdc['input_delays'])
        delays('Set Output Delay', sdc['output_delays'])
        spec = sdc['generated_clock']
        gen = [r for r in applied.get('Create Generated Clock', []) if r.get('Name') == spec['name']]
        if len(gen) != 1:
            self.fail(f'{label}: generated clock {spec["name"]} applied {len(gen)} times')
        else:
            row = gen[0]
            for key, column in (('master', 'Master Clock'), ('source', 'Source'), ('divide_by', 'Divide By'), ('multiply_by', 'Multiply By'),
                                ('phase', 'Phase'), ('offset', 'Offset'), ('edge_list', 'Edge List'), ('edge_shift', 'Edge Shift'), ('invert', 'Invert')):
                if row.get(column, '') != spec[key]:
                    self.fail(f'{label}: generated clock {column} {row.get(column, "")!r}, contract {spec[key]!r}')
            if _expand_ports(row.get('Targets', ''), []) != {spec['targets']}:
                self.fail(f'{label}: generated clock targets {row.get("Targets")!r}, contract {spec["targets"]}')
        # derive_clock_uncertainty: full pair/edge coverage at the declared value per pair.
        # Coverage is per (pair, edge, analysis): a blank Flags cell applies to
        # setup AND hold, `-setup` / `-hold` to one; each must be covered exactly once.
        seen = {}
        for r in applied.get('Set Clock Uncertainty', []):
            src = _clock_of(r.get('From', ''))
            dst = _clock_of(r.get('To', ''))
            key = f'{src}->{dst}'
            edge = (r.get('From Flags', ''), r.get('To Flags', ''))
            flags = r.get('Flags', '').split()
            analyses = {'setup', 'hold'} if not flags else {f.lstrip('-') for f in flags}
            if not analyses <= {'setup', 'hold'}:
                self.fail(f'{label}: clock uncertainty {key} {edge} has unknown flags {flags}')
                continue
            if key not in sdc['uncertainty_pairs']:
                self.block(f'{label}: clock uncertainty for {key} has no disposition')
                continue
            for analysis in analyses:
                if (edge, analysis) in seen.setdefault(key, {}):
                    self.fail(f'{label}: clock uncertainty {key} {edge} {analysis} applied twice')
                seen[key][(edge, analysis)] = r.get('Uncertainty')
        edges_required = {('-rise_from', '-rise_to'), ('-rise_from', '-fall_to'), ('-fall_from', '-rise_to'), ('-fall_from', '-fall_to')}
        for key, value in sdc['uncertainty_pairs'].items():
            covered = seen.get(key, {})
            for analysis in ('setup', 'hold'):
                edges = {edge for (edge, a) in covered if a == analysis}
                if edges != edges_required:
                    self.fail(f'{label}: clock uncertainty {key} lacks {analysis} coverage of the four edge combinations: {sorted(edges)}')
            for (edge, analysis), observed in covered.items():
                # Derived uncertainty between unrelated clocks differs by analysis: {"setup": s, "hold": h}.
                expected = value.get(analysis) if isinstance(value, dict) else value
                if expected is None:
                    self.block(f'{label}: clock uncertainty {key} {edge} {analysis} = {observed!r} is not yet attributed in the contract')
                elif observed != expected:
                    self.fail(f'{label}: clock uncertainty {key} {edge} {analysis} = {observed!r}, contract {expected!r}')
        for title, key in (('Set Maximum Delay', 'max_delays'), ('Set Minimum Delay', 'min_delays')):
            delay_rows = applied.get(title, [])
            if len(delay_rows) != len(sdc.get(key, [])):
                self.fail(f'{label}: {len(delay_rows)} {key} exceptions applied, contract {len(sdc.get(key, []))}')
            for spec in sdc.get(key, []):
                rows = [r for r in delay_rows if r.get('From') == f'[get_registers {{{spec["from"]}}}]'
                        and r.get('To') == f'[get_registers {{{spec["to"]}}}]']
                if len(rows) != 1 or float(rows[0].get('Delay', 'nan')) != float(spec['value']):
                    self.fail(f'{label}: {key[:3]} delay {spec["from"]} -> {spec["to"]} = {spec["value"]} not applied exactly once')
                elif (rows[0].get('From Flags') != '-from' or rows[0].get('To Flags') != '-to'
                      or rows[0].get('Flags', '') or rows[0].get('Through', '')):
                    self.fail(f'{label}: {key} contains undeclared flags or through selectors')
        fp_rows = applied.get('Set False Path', [])
        register_cuts = sdc['false_paths'].get('register_rows', [])
        expected_rows = (1 if sdc['false_paths']['from_ports'] else 0) + (1 if sdc['false_paths']['to_ports'] else 0) + len(register_cuts)
        if len(fp_rows) != expected_rows:
            self.block(f'{label}: {len(fp_rows)} false-path exceptions applied, contract {expected_rows}')
        froms, tos = set(), set()
        seen_registers = []
        for r in fp_rows:
            if r.get('Flags', '') or r.get('Through', ''):
                self.fail(f'{label}: false path contains undeclared flags or through selectors')
            if any('get_registers' in r.get(k, '') for k in ('From', 'To')):
                observed = {k: r.get(k, '') for k in ('From', 'To')}
                if observed not in register_cuts or observed in seen_registers:
                    self.fail(f'{label}: undeclared or duplicate register false path {observed}')
                seen_registers.append(observed)
                continue
            froms |= _expand_ports(r.get('From', ''), sdc['false_paths']['from_ports']) if r.get('From') else set()
            tos |= _expand_ports(r.get('To', ''), sdc['false_paths']['to_ports']) if r.get('To') else set()
        if len(seen_registers) != len(register_cuts):
            self.fail(f'{label}: register false-path inventory differs from contract')
        if froms != set(sdc['false_paths']['from_ports']) or tos != set(sdc['false_paths']['to_ports']):
            self.fail(f'{label}: false paths from {sorted(froms)} / to {sorted(tos)} differ from contract')
        groups = applied.get('Set Clock Groups', [])
        if len(groups) != len(sdc['clock_groups']):
            self.block(f'{label}: {len(groups)} clock-group exceptions applied, contract {len(sdc["clock_groups"])}')
        for spec, row in zip(sdc['clock_groups'], groups):
            text = ' '.join(row.values())
            partition = [frozenset(g.split()) for g in re.findall(r'\{([^{}]*)\}', row.get('Groups', ''))]
            expected = [frozenset(g) for g in spec['groups']]
            if ('-asynchronous' in text) != spec['asynchronous'] or sorted(partition, key=sorted) != sorted(expected, key=sorted):
                self.fail(f'{label}: clock group partition {partition!r} differs from contract {expected!r}')

    # --- provenance
    def accept_provenance(self, snapshot, expected_manifest_sha256, run_record, fit_version=None, fitted_unused_pin_setting=None):
        """Verified snapshot + recorded mutations (BLOCKED unless an exact
        evidence-scoped disposition applies) + strictly typed owned run record."""
        try:
            verified = n2l_quartus.verify_snapshot(Path(snapshot), expected_manifest_sha256)
        except ValueError as exc:
            self.fail(f'snapshot verification: {exc}')
            return None
        if verified.get('profile') != self.config['profile']:
            self.fail(f'snapshot profile {verified.get("profile")} is not {self.config["profile"]}')
        manifest = json.loads((Path(snapshot) / n2l_quartus.MANIFEST).read_text())
        if not isinstance(run_record, dict):
            self.block('run record is not a JSON object')
            return manifest
        for key in ('snapshot_manifest_sha256', 'commit', 'quartus_version', 'working_copy', 'qsf_diff', 'mutated_files', 'steps', 'reports'):
            if key not in run_record:
                self.block(f'run record lacks {key}')
        if run_record.get('snapshot_manifest_sha256') != expected_manifest_sha256:
            self.fail('run record is bound to a different snapshot manifest hash')
        if 'commit' in run_record and not re.fullmatch(r'[0-9a-f]{40}', str(run_record['commit'])):
            self.fail(f'run record commit {run_record["commit"]!r} is not a full git SHA')
        version = str(run_record.get('quartus_version', ''))
        if fit_version is not None and (not version or version != fit_version):
            self.fail(f'run record quartus_version {version!r} differs from the fit report {fit_version!r}')
        working_copy = run_record.get('working_copy')
        copy = Path(str(working_copy)) if working_copy else None
        qsf_disposition = False
        if not copy or not copy.is_absolute() or copy.is_symlink() or not copy.is_dir() or _has_symlink_component(copy):
            self.fail(f'run record working_copy {working_copy!r} is not an existing absolute directory free of symlinks')
            copy = None
        else:
            # The reports under review must be this copy's own project output.
            project_dir = copy / Path(manifest['qsf']).parent
            self.project_dir = project_dir
            if self.reports_dir is not None:
                reports = Path(self.reports_dir)
                if not reports.is_absolute() or _has_symlink_component(reports) or reports != project_dir / 'output_files':
                    self.fail(f'reports directory {self.reports_dir!s} is not {project_dir / "output_files"} of the recorded working copy')
            mutated = run_record.get('mutated_files') or {}
            for relative, digest in manifest['files'].items():
                target = copy / relative
                if target.is_symlink() or not target.is_file():
                    self.fail(f'working copy lacks snapshot file {relative}')
                    continue
                actual = sha256_file(target)
                if actual == digest:
                    if relative in mutated:
                        self.fail(f'run record claims {relative} mutated but it equals the snapshot')
                    continue
                record = mutated.get(relative)
                if not record or record.get('before') != digest or record.get('after') != actual:
                    self.fail(f'working copy {relative} differs from the snapshot without an exact mutation record')
                elif relative == manifest['qsf'] and exact_qsf_disposition(
                        self.config, expected_manifest_sha256, (Path(snapshot)/relative).read_bytes(),
                        target.read_bytes(), fit_version, fitted_unused_pin_setting, copy, manifest['qsf']):
                    qsf_disposition = True
                    self.facts['qsf_mutation_disposition'] = dict(record, scope='exact snapshot/tool/bytes/fitted-policy; original mutation retained')
                else:
                    self.block(f'compile mutated {relative} (recorded); review before acceptance')
            if manifest['qsf'] in mutated and not run_record.get('qsf_diff'):
                self.fail('QSF recorded as mutated but the run record carries no qsf_diff')
        if run_record.get('qsf_diff') and not qsf_disposition:
            self.block(f'compile mutated the staged QSF; review the recorded diff: {str(run_record["qsf_diff"])[:200]!r}')
        phases = {}
        for step in run_record.get('steps', []) or []:
            if not isinstance(step, dict):
                self.block(f'run record step is not an object: {step!r}')
                continue
            spec = next((p for p in RUN_PHASES if p[0] == step.get('phase')), None)
            argv = step.get('argv')
            cwd = step.get('cwd')
            cwd_ok = isinstance(cwd, str) and cwd != '' and self.project_dir is not None and Path(cwd) == self.project_dir
            ok = (spec is not None and step.get('tool') == spec[1]
                  and isinstance(argv, list) and len(argv) >= 3 and all(isinstance(a, str) for a in argv)
                  and Path(argv[0]).name.split('.')[0] == spec[1] and tuple(argv[1:3]) == spec[2]
                  and (spec[0] != 'full_compile' or argv[3:] == [self.config['project']])
                  and all(isinstance(step.get(k), int) and step[k] > 0 for k in ('launcher_pid', 'launcher_pgid', 'windows_pid'))
                  and isinstance(step.get('windows_start'), str) and step['windows_start'].strip() != ''
                  and isinstance(step.get('start'), (int, float)) and math.isfinite(step['start']) and step['start'] > 0
                  and isinstance(step.get('end'), (int, float)) and math.isfinite(step['end']) and step['end'] >= step['start']
                  and isinstance(step.get('exit_code'), int))
            if not ok:
                self.block(f'run record step is not a complete owned phase record: {step!r}')
                continue
            if not cwd_ok:
                self.fail(f'run record phase {spec[0]} cwd {cwd!r} is not the recorded project directory {self.project_dir!s}')
            if spec[0] in phases:
                self.fail(f'run record has two {spec[0]} phases; a rerun needs a fresh record')
            phases[spec[0]] = step
            if step['exit_code'] != 0:
                self.fail(f'run record phase {spec[0]} exit code {step["exit_code"]}')
        for phase, _tool, _args in RUN_PHASES:
            if phase not in phases:
                self.block(f'run record has no {phase} phase')
        if len(phases) == 2 and phases['timing_audit']['start'] < phases['full_compile']['end']:
            self.fail('timing audit started before the full compile ended')
        self.facts['snapshot_manifest_sha256'] = expected_manifest_sha256
        self.facts['commit'] = run_record.get('commit')
        return manifest

    def accept_report_hashes(self, run_record):
        """Every report read must be listed in the run record with its hash."""
        recorded = (run_record or {}).get('reports') or {}
        for relative, actual in sorted(self.consumed.items()):
            if relative not in recorded:
                self.block(f'report {relative} was read but is not in the run record')
            elif recorded[relative] != actual:
                self.fail(f'report {relative} differs from the run record hash')
        self.facts['reports_consumed'] = len(self.consumed)

    def verdict(self):
        status = 'PASS' if not self.failures and not self.blocked else ('FAIL' if self.failures else 'BLOCKED')
        return {'profile': self.config['profile'], 'status': status, 'failures': self.failures, 'blocked': self.blocked,
                'facts': self.facts, 'claim': 'fitted mapping and static timing against the declared constraints only; '
                'not simulation, not diagnostics classification, not physical evidence'}


def accept(reports_dir, config, snapshot=None, expected_manifest_sha256=None, run_record=None):
    """Full acceptance over a compiled working copy's `output_files` directory
    (audit reports under `output_files/audit`). The working copy root is the
    run record's `working_copy`."""
    acc = Acceptance(config)
    acc.reports_dir = Path(os.path.abspath(reports_dir))
    acc.snapshot = Path(snapshot) if snapshot is not None else None
    project = config['project']
    fit = None
    try:
        fit = parse_fit(acc.read(reports_dir, f'{project}.fit.rpt'))
    except (OSError, ValueError) as exc:
        acc.fail(f'fit report: {exc}')
    try:
        flow = parse_flow(acc.read(reports_dir, f'{project}.flow.rpt'))
        if not flow['Flow Status'].startswith('Successful'):
            acc.fail(f'flow status {flow["Flow Status"]!r}')
        if fit and flow.get('Quartus Prime Version') != fit['version']:
            acc.fail('flow and fit reports state different Quartus versions')
    except (OSError, ValueError) as exc:
        acc.fail(f'flow report: {exc}')
    manifest = None
    if snapshot is None or expected_manifest_sha256 is None or run_record is None:
        acc.block('provenance requires snapshot, expected manifest hash and run record together')
    else:
        manifest = acc.accept_provenance(snapshot, expected_manifest_sha256, run_record,
                                         fit['version'] if fit else None, fit.get('unused_pin_setting') if fit else None)
    working_copy = run_record.get('working_copy') if isinstance(run_record, dict) else None
    if fit:
        try:
            acc.accept_fit(fit, parse_map_parameters(acc.read(reports_dir, f'{project}.map.rpt')), manifest,
                           working_copy if working_copy and Path(str(working_copy)).is_dir() else None)
        except (OSError, ValueError) as exc:
            acc.fail(f'map report: {exc}')
    try:
        acc.accept_sta_summary(parse_sta_summary(acc.read(reports_dir, f'{project}.sta.summary')))
    except (OSError, ValueError) as exc:
        # A symlinked or missing summary is a structured FAIL like every other report boundary.
        acc.fail(f'sta.summary: {exc}')
    corners, counts, endpoints = {}, {}, {}
    try:
        for line in acc.read(reports_dir, 'audit/corners.list').splitlines():
            parts = line.split()
            if len(parts) >= 3:
                corners[parts[0]] = (parts[-2], parts[-1])
        expected = {label: tuple(v) for label, v in config['corners'].items()}
        if corners != expected:
            acc.fail(f'corners {corners} differ from contract {expected}')
        counts, _rows = parse_domain_summary(acc.read(reports_dir, 'audit/domain_summary.list'))
        _counts, endpoints = parse_endpoints(acc.read(reports_dir, 'audit/endpoints.list'))
        done = Path(reports_dir) / 'audit/collection_complete.txt'
        if not done.is_file() or 'COLLECTION_COMPLETE' not in acc.read(reports_dir, 'audit/collection_complete.txt'):
            acc.fail('audit collection did not complete')
    except (OSError, ValueError) as exc:
        acc.fail(f'audit inventory: {exc}')
    ep = config['endpoints']
    for label in config['corners']:
        try:
            acc.accept_clocks(parse_clocks(acc.read(reports_dir, f'audit/clocks_{label}.rpt')), label)
            acc.accept_clock_transfers(parse_clock_transfers(acc.read(reports_dir, f'audit/clock_transfers_{label}.rpt')), label)
            acc.accept_check_timing(parse_check_timing(acc.read(reports_dir, f'audit/check_timing_{label}.rpt')), label)
            acc.accept_ucp(parse_ucp(acc.read(reports_dir, f'audit/unconstrained_{label}.rpt')), label)
            acc.accept_ignored(acc.read(reports_dir, f'audit/ignored_{label}.rpt'), label)
            acc.accept_applied_sdc(parse_applied_sdc(acc.read(reports_dir, f'audit/applied_sdc_{label}.rpt')), label)
            for check in ('setup', 'hold'):
                tag = f'{label}/{check}'
                acc.accept_singletons(parse_timing_reports(acc.read(reports_dir, f'audit/sdram_write_{label}_{check}.rpt')),
                                      ep['sdram_write']['ports'], ep['sdram_write']['launch'], ep['sdram_write']['latch'], check, tag, 'to')
                acc.accept_singletons(parse_timing_reports(acc.read(reports_dir, f'audit/sdram_read_{label}_{check}.rpt')),
                                      ep['sdram_read']['ports'], ep['sdram_read']['launch'], ep['sdram_read']['latch'], check, tag, 'from')
                acc.accept_singletons(parse_timing_reports(acc.read(reports_dir, f'audit/pixel_output_{label}_{check}.rpt')),
                                      ep['pixel_output']['ports'], ep['pixel_output']['launch'], ep['pixel_output']['latch'], check, tag, 'to')
                acc.accept_worst(parse_timing_reports(acc.read(reports_dir, f'audit/worst_{label}_{check}.rpt')), check, label)
                if config.get('frame_gray'):
                    acc.accept_frame_gray(parse_timing_reports(acc.read(reports_dir, f'audit/frame_gray_{label}_{check}.rpt')), check, tag, endpoints)
                for chain in config.get('cdc_chains') or []:
                    acc.accept_cdc_chain(chain, parse_timing_reports(acc.read(reports_dir, f'audit/cdc_{chain["label"]}_{label}_{check}.rpt')), check, tag, endpoints)
        except (OSError, ValueError) as exc:
            acc.fail(f'{label}: {exc}')
        for check in ('recovery', 'removal'):
            try:
                acc.accept_recovery_removal(parse_summary_report(acc.read(reports_dir, f'audit/summary_{label}_{check}.rpt')), counts, check, label)
            except (OSError, ValueError) as exc:
                acc.fail(f'{label}/{check}: {exc}')
            if 'group_report' in (config.get('reset_timing_paths') or {}):
                try:
                    groups = parse_reset_groups(acc.read(reports_dir, 'audit/reset_groups.list'))
                    results = parse_reset_group_results(acc.read(reports_dir, f'audit/reset_group_{label}_{check}.list'))
                    acc.accept_reset_groups(groups, results, [parse_timing_reports(acc.read(
                        reports_dir, f'audit/reset_group_{label}_{check}_{index}.rpt')) for index in range(len(groups))],
                        check, label)
                except (OSError, ValueError) as exc:
                    acc.fail(f'{label}/{check} reset groups: {exc}')
    acc.accept_report_hashes(run_record if isinstance(run_record, dict) else None)
    return acc.verdict()


# ------------------------------------------------------- audit generator
def render_audit_tcl(config):
    """quartus_sta script collecting exactly the reports `accept` consumes:
    exact endpoint inventories (fail closed on count mismatch), per-pad
    singleton paths, frame-Gray pairs / CDC chains, worst paths, clocks,
    clock transfers, applied and ignored SDC, UCP, check_timing, domain
    summaries, per corner labelled `<model>_<temperature>`."""
    c = config
    ep = c['endpoints']

    def tcl_list(items):
        # Brace every name: `[0]` inside an unbraced Tcl word is command substitution.
        return ' '.join('{' + item + '}' for item in items)
    # Presentation only: retain the historical contract profile identity unchanged.
    lines = ['# Generated by n2l_fit_accept.render_audit_tcl for canonical nand2linux; do not edit.',
             f'project_open {c["project"]}', 'create_timing_netlist', 'read_sdc', 'update_timing_netlist',
             f'set dest [file join [pwd] {AUDIT_DIR}]',
             'if {[file exists $dest]} { error "fresh audit directory required; no retry/overwrite" }',
             'file mkdir $dest',
             'proc inventory {stream kind label nodes expected} {',
             '    set count [get_collection_size $nodes]',
             '    puts $stream [list COUNT $kind $label $count EXPECTED $expected]',
             '    foreach_in_collection node $nodes {',
             '        if {$kind eq "clock"} { set name [get_clock_info -name $node] } else { set name [get_node_info -name $node] }',
             '        puts $stream [list NODE $kind $label $name]',
             '    }',
             '    flush $stream',
             '    if {$count != $expected} { error "endpoint collection $label has $count members, expected $expected" }',
             '}',
             'proc singleton {kind name} {',
             '    if {$kind eq "port"} { set result [get_ports $name] } else { set result [get_registers $name] }',
             '    if {[get_collection_size $result] != 1} { error "non-unique exact endpoint: $name" }',
             '    return $result',
             '}',
             'set inv [open [file join $dest endpoints.list] {WRONLY CREAT EXCL}]',
             f'inventory $inv clock all_clocks [get_clocks *] {len(c["clocks"])}']
    for kind in ('sdram_write', 'sdram_read', 'pixel_output'):
        lines.append(f'set {kind} [list {tcl_list(ep[kind]["ports"])}]')
        lines.append(f'inventory $inv port {kind} [get_ports [list {tcl_list(ep[kind]["ports"])}]] {len(ep[kind]["ports"])}')
    if c.get('frame_gray'):
        fg = c['frame_gray']
        lines += [f'inventory $inv register frame_gray_source [get_registers {{{fg["source"]}*}}] {fg["bits"]}',
                  f'inventory $inv register frame_gray_sampler [get_registers {{{fg["sampler"]}*}}] {fg["bits"]}']
    for chain in c.get('cdc_chains') or []:
        lines += [f'inventory $inv register cdc_{chain["label"]}_from [get_registers {{{chain["from"]}}}] {chain["bits"]}',
                  f'inventory $inv register cdc_{chain["label"]}_to [get_registers {{{chain["to"]}}}] {chain["bits"]}']
    lines += ['close $inv']
    reset = c.get('reset_timing_paths') or {}
    if 'group_report' in reset:
        # Registers directly inside each declared group (typed names, as reports print them).
        lines += ['proc reset_group_members {pattern group} {',
                  '    set names {}',
                  '    foreach_in_collection node [get_registers $pattern] {',
                  '        set name [get_node_info -name $node]',
                  '        if {[string range $name 0 [expr {[string last "|" $name] - 1}]] eq $group} { lappend names $name }',
                  '    }',
                  '    if {[llength $names] == 0} { error "empty reset destination group: $group" }',
                  '    return [lsort $names]',
                  '}',
                  'set rg [open [file join $dest reset_groups.list] {WRONLY CREAT EXCL}]',
                  'set reset_groups {}']
        for index, group in enumerate(reset['destination_groups']):
            pattern = '*' + '|'.join(part.rsplit(':', 1)[-1] for part in group.split('|')) + '|*'
            lines += [f'set members [reset_group_members {{{pattern}}} {{{group}}}]',
                      f'lappend reset_groups {index} $members',
                      f'puts $rg [list GROUP {index} {{{group}}} [llength $members]]',
                      f'foreach member $members {{ puts $rg [list MEMBER {index} $member] }}']
        lines += ['close $rg']
    lines += ['set cf [open [file join $dest corners.list] {WRONLY CREAT EXCL}]',
              'set sf [open [file join $dest domain_summary.list] {WRONLY CREAT EXCL}]',
              'set corners [get_available_operating_conditions]',
              f'if {{[get_collection_size $corners] != {len(c["corners"])}}} {{ error "expected {len(c["corners"])} operating conditions" }}',
              'foreach_in_collection corner $corners {',
              '    set_operating_conditions $corner',
              '    update_timing_netlist',
              '    set model [get_operating_conditions_info -model $corner]',
              '    set temp [get_operating_conditions_info -temperature $corner]',
              '    set label "${model}_${temp}"',
              '    puts $cf [list $label $corner $model $temp]',
              '    flush $cf',
              '    report_clocks -file [file join $dest clocks_${label}.rpt]',
              '    report_clock_transfers -file [file join $dest clock_transfers_${label}.rpt]',
              '    report_sdc -file [file join $dest applied_sdc_${label}.rpt]',
              '    report_sdc -ignored -file [file join $dest ignored_${label}.rpt]',
              '    report_ucp -file [file join $dest unconstrained_${label}.rpt]',
              '    check_timing -file [file join $dest check_timing_${label}.rpt]',
              '    foreach check {setup hold recovery removal} {',
              '        set domains [get_clock_domain_info -$check]',
              '        puts $sf [list $label $check DOMAIN_COUNT [llength $domains]]',
              '        foreach domain $domains { puts $sf [list $label $check $domain] }',
              '        flush $sf',
              '        report_timing -$check -summary -npaths 200 -file [file join $dest summary_${label}_${check}.rpt]',
              '    }']
    if 'group_report' in reset:
        # A register without a reset arc writes no report block, so every member
        # gets an explicit PATH/NOPATH result and only PATH members append a block.
        lines += ['    foreach check {recovery removal} {',
                  '        set gl [open [file join $dest reset_group_${label}_${check}.list] {WRONLY CREAT EXCL}]',
                  '        foreach {index members} $reset_groups {',
                  '            set file [file join $dest reset_group_${label}_${check}_${index}.rpt]',
                  '            close [open $file {WRONLY CREAT EXCL}]',
                  '            foreach member $members {',
                  '                set target [singleton register $member]',
                  '                if {[get_collection_size [get_timing_paths -$check -to $target -npaths 1]] > 0} {',
                  '                    puts $gl [list PATH $index $member]',
                  '                    report_timing -$check -to $target -npaths 1 -detail full_path -append -file $file',
                  '                } else {',
                  '                    puts $gl [list NOPATH $index $member]',
                  '                }',
                  '            }',
                  '        }',
                  '        close $gl',
                  '    }']
    lines += [
              '    foreach check {setup hold} {',
              f'        set n [expr {{$check eq "setup" ? {c["worst_paths"]["setup"]} : {c["worst_paths"]["hold"]}}}]',
              '        report_timing -$check -npaths $n -detail full_path -file [file join $dest worst_${label}_${check}.rpt]',
              '        foreach pad $sdram_read { report_timing -$check -from [singleton port $pad] -npaths 1 -detail full_path -append -file [file join $dest sdram_read_${label}_${check}.rpt] }',
              '        foreach pad $sdram_write { report_timing -$check -to [singleton port $pad] -npaths 1 -detail full_path -append -file [file join $dest sdram_write_${label}_${check}.rpt] }',
              '        foreach pad $pixel_output { report_timing -$check -to [singleton port $pad] -npaths 1 -detail full_path -append -file [file join $dest pixel_output_${label}_${check}.rpt] }']
    if c.get('frame_gray'):
        fg = c['frame_gray']
        lines += [f'        for {{set bit 0}} {{$bit < {fg["bits"]}}} {{incr bit}} {{',
                  f'            report_timing -$check -from [singleton register "{fg["source"]}\\[$bit\\]"] -to [singleton register "{fg["sampler"]}\\[$bit\\]"] -npaths 1 -detail full_path -append -file [file join $dest frame_gray_${{label}}_${{check}}.rpt]',
                  '        }']
    for chain in c.get('cdc_chains') or []:
        lines += [f'        foreach_in_collection endpoint [get_registers {{{chain["to"]}}}] {{',
                  f'            report_timing -$check -from [get_registers {{{chain["from"]}}}] -to [singleton register [get_node_info -name $endpoint]] -npaths 1 -detail full_path -append -file [file join $dest cdc_{chain["label"]}_${{label}}_${{check}}.rpt]',
                  '        }']
    lines += ['    }', '}', 'close $sf', 'close $cf',
              'set done [open [file join $dest collection_complete.txt] {WRONLY CREAT EXCL}]',
              'puts $done COLLECTION_COMPLETE_NOT_TIMING_ACCEPTANCE', 'close $done', 'project_close', '']
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # `--profile cached` names the only profile (kept so the recorded native02 commands stay
    # valid); any other value is refused by load_config as a retired selector, never remapped.
    parser.add_argument('--profile', default=PROFILE, help=argparse.SUPPRESS)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--accept', metavar='REPORTS_DIR', help="the compiled working copy's output_files directory")
    action.add_argument('--render-audit', action='store_true', help='print the audit.tcl for the profile')
    parser.add_argument('--snapshot', help='staged snapshot directory (n2l_quartus --stage output)')
    parser.add_argument('--expected-manifest-sha256', help='externally pinned snapshot manifest hash')
    parser.add_argument('--run-record', type=Path, help='owned compile/STA run record JSON (working copy, steps, report hashes)')
    parser.add_argument('--json', type=Path, help='write the verdict JSON here (must not exist)')
    args = parser.parse_args(argv)
    try:
        config = load_config(args.profile)
    except ValueError as error:
        parser.error(str(error))
    if args.render_audit:
        print(render_audit_tcl(config), end='')
        return 0
    if not (args.snapshot and args.expected_manifest_sha256 and args.run_record):
        parser.error('--accept requires --snapshot, --expected-manifest-sha256 and --run-record (provenance is mandatory)')
    record = json.loads(args.run_record.read_text())
    verdict = accept(args.accept, config, args.snapshot, args.expected_manifest_sha256, record)
    text = json.dumps(verdict, indent=2) + '\n'
    if args.json:
        if args.json.exists():
            parser.error(f'{args.json} exists; evidence is never overwritten')
        args.json.write_text(text)
    print(text, end='')
    return 0 if verdict['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
