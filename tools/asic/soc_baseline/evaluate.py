#!/usr/bin/env python3
"""Fail-closed evaluator for the bounded reference/coverage.tcl stdout protocol.

No Tcl is executed. A valid report is evidence about the supplied run, not proof
of producer provenance, RTL equivalence, physical timing, or tapeout readiness.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re

try:
    from . import physical, physical_preservation
except ImportError:  # Direct CLI invocation.
    import physical, physical_preservation

SECTIONS = (
    'units.rpt', 'clocks.rpt', 'clock_latency.rpt', 'clock_skew_setup.rpt',
    'clock_skew_hold.rpt', 'coverage.rpt', 'setup.rpt', 'hold.rpt',
    'endpoint_paths.rpt', 'violations.rpt', 'wns_setup.rpt', 'wns_hold.rpt',
    'tns_setup.rpt', 'tns_hold.rpt', 'disabled_edges.rpt',
)
CHECK_TYPES = (
    'max_delay', 'min_delay', 'recovery', 'removal', 'clock_gating_setup',
    'clock_gating_hold', 'min_pulse_width', 'min_period', 'max_slew',
    'max_capacitance', 'max_fanout',
)
PROFILES = {
    'n2d': {'ports': (30, 60, 4), 'clocks': ('core', 'jtag', 'sdram_device', 'vga_dac'),
            'forwards': {'sdram_clk_o': ('sdram_device', 'clk_i'),
                         'vga_clk_o': ('vga_dac', 'clk_i')}},
    'n2l': {'ports': (51, 172, 8),
            'clocks': ('core', 'mem', 'sdram_in', 'pixel', 'dac_in', 'jtag',
                       'sdram_device', 'vga_dac'),
            'forwards': {'DRAM_CLK': ('sdram_device', 'clk_sdram'),
                         'VGA_CLK': ('vga_dac', 'clk_vga_dac')}},
}
# Fixed ns conditions in reference/n2d.sdc and reference/n2l.sdc.
CLOCKS_NS = {
    'n2d': {'core': (40, 0, 20), 'jtag': (100, 0, 50),
            'sdram_device': (40, 20, 40), 'vga_dac': (40, 20, 40)},
    'n2l': {'core': (40, 0, 20), 'mem': (10, 0, 5),
            'sdram_in': (10, 7, 12), 'pixel': (40, 0, 20),
            'dac_in': (40, 20, 40), 'jtag': (100, 0, 50),
            'sdram_device': (10, 7, 12), 'vga_dac': (40, 20, 40)},
}
STAGE = 'synthesis_mapped_ideal_clocks_no_parasitics'
NUMBER = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?'
DIAGNOSTIC = re.compile(r'\b(?:warning|warn|error|fatal)\b', re.I)
MARKER = re.compile(r'N2A_REPORT_(BEGIN|END) (\S+)')
STATUS = re.compile(r'\((VIOLATED|MET)\)')
SLACK = re.compile(rf'(?:^\s*({NUMBER})\s+slack|^\s*Slack\s+({NUMBER}))\s+\((VIOLATED|MET)\)\s*$', re.I)
TIME_FACTORS = {'s': 1e9, 'ms': 1e6, 'us': 1e3, 'ns': 1, 'ps': 1e-3, 'fs': 1e-6}
CAP_FACTORS = {'F': 1e12, 'mF': 1e9, 'uF': 1e6, 'nF': 1e3, 'pF': 1, 'fF': 1e-3}
REFERENCE = Path(__file__).with_name('reference')


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def finite(raw: str) -> float:
    if not re.fullmatch(NUMBER, raw):
        raise ValueError(f'Not a finite decimal: {raw!r}')
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError(f'Not finite: {raw!r}')
    return value


def coverage_text(project: str) -> str:
    ports = ''.join(f'  {port}\n' for port in PROFILES[project]['forwards'])
    return ('Warning: There are 2 output ports missing set_output_delay.\n' + ports
            + 'Warning: There are 2 unconstrained endpoints.\n' + ports)


def protocol(text: str, completion: str) -> tuple[dict, list, list]:
    """Do not let dict replacement hide duplicate/reordered or truncated reports."""
    sections, errors, outside = {}, [], []
    current, body, next_index = None, [], 0
    completion_lines = []
    for line_number, line in enumerate(text.splitlines(), 1):
        match = MARKER.fullmatch(line)
        if match:
            action, name = match.groups()
            if action == 'BEGIN':
                if current is not None:
                    errors.append(f'Nested/incomplete section at line {line_number}: {current}')
                if next_index >= len(SECTIONS) or name != SECTIONS[next_index]:
                    errors.append(f'Duplicate/unknown/reordered section at line {line_number}: {name}')
                if name in sections:
                    errors.append(f'Duplicate section: {name}')
                current, body = name, []
            else:
                if current != name:
                    errors.append(f'Unmatched section end at line {line_number}: {name}')
                elif name not in sections:
                    sections[name] = body
                    next_index += 1
                current, body = None, []
            continue
        if 'N2A_REPORT_' in line:
            errors.append(f'Malformed report marker at line {line_number}')
        if line == completion:
            completion_lines.append(line_number)
            if current is not None or next_index != len(SECTIONS):
                errors.append(f'Premature completion at line {line_number}')
        if current is None:
            outside.append((line_number, line))
        else:
            body.append((line_number, line))
    if current is not None:
        errors.append(f'Incomplete section: {current}')
    if list(sections) != list(SECTIONS):
        errors.append('Missing/duplicate/reordered sections: expected exactly the 15 reference sections')
    if len(completion_lines) != 1:
        errors.append('Expected exactly one explicit completion marker')
    elif any(line.strip() for number, line in outside if number > completion_lines[0]):
        errors.append('Nonempty output after completion marker')
    return sections, errors, outside


def section_text(sections: dict, name: str) -> str:
    return '\n'.join(line for _, line in sections.get(name, []))


def unit_scale(sections: dict, name: str, factors: dict) -> tuple[float, str]:
    body = section_text(sections, 'units.rpt')
    candidates = re.findall(rf'^\s*{name}\b.*$', body, re.M)
    matches = re.findall(rf'^\s*{name}\s+({NUMBER})(\w+)\s*$', body, re.M)
    if len(candidates) != 1 or len(matches) != 1 or matches[0][1] not in factors:
        raise ValueError(f'Missing/unknown/duplicate {name} unit')
    raw, unit = matches[0]
    scale = finite(raw) * factors[unit]
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError(f'Invalid {name} unit scale')
    return scale, raw + unit


def audit_sdc(sdc: str, project: str, stage: str = STAGE) -> tuple[dict, list]:
    """Accept only write_sdc's declarative command subset, never evaluate Tcl."""
    errors, commands = [], Counter()
    if stage == physical.RC_STAGE:
        from tools.asic.soc_baseline import placement_rc
        try:
            sdc = placement_rc.without_propagation(sdc, PROFILES[project]['clocks'])
            commands['set_propagated_clock'] = len(PROFILES[project]['clocks'])
        except ValueError as exc:
            errors.append(str(exc))
    allowed = {'current_design', 'create_clock', 'create_generated_clock',
               'set_clock_transition', 'set_clock_uncertainty', 'set_clock_latency',
               'set_input_delay', 'set_output_delay', 'set_input_transition',
               'set_load', 'set_false_path', 'set_multicycle_path', 'set_min_delay',
               'set_max_delay'}
    lines = [line.strip() for line in re.sub(r'\\\r?\n', ' ', sdc).splitlines()
             if line.strip() and not line.lstrip().startswith('#')]
    for line in lines:
        cmd = line.split()[0]
        commands[cmd] += 1
        if cmd not in allowed or ';' in line or re.search(r'\bset_(?:disable_timing|case_analysis)\b', line):
            errors.append(f'Unsupported or timing-disabling expanded SDC command: {line[:180]}')
    if commands['current_design'] != 1 or not commands['create_clock']:
        errors.append('Expanded SDC lacks current_design or primary clocks')
    forwards = {}
    for port, (clock, source) in PROFILES[project]['forwards'].items():
        found = [line for line in lines if line.startswith('create_generated_clock ')
                 and re.search(rf'-name\s+{re.escape(clock)}(?:\s|$)', line)]
        if (len(found) != 1 or f'-source [get_ports {{{source}}}]' not in found[0]
                or not found[0].endswith(f'[get_ports {{{port}}}]')):
            errors.append(f'Missing exact generated-clock path for exclusion {port}')
        else:
            forwards[port] = found[0]
    return {'command_counts': dict(commands), 'forward_clock_evidence': forwards,
            'user_disabled_arcs': 0 if not errors else None,
            'case_analysis': 0 if not errors else None}, errors


def classify_path(block: str, mode: str) -> str:
    if 'recovery check' in block:
        return 'recovery'
    if 'removal check' in block:
        return 'removal'
    if 'clock gating' in block or 'clock_gating' in block:
        return {'max': 'clock_gating_setup', 'min': 'clock_gating_hold'}.get(mode, 'unknown')
    if re.search(r'(?:data check|Check:)', block):
        return 'unknown'
    return {'max': 'max_delay', 'min': 'min_delay'}.get(mode, 'unknown')


def timing_reports(sections: dict, time_scale: float, cap_scale: float) -> dict:
    errors, paths, events = [], [], []
    accounted = set()
    full_path_lines = set()
    counts = Counter()
    worst = {}

    def event(section, number, line, cls, slack, context):
        key = (section, number)
        if key in accounted:
            errors.append(f'Duplicate parsed violation at {section}:{number}')
            return
        accounted.add(key)
        counts[cls] += 1
        row = {'section': section, 'line': number, 'class': cls, 'slack': slack,
               'unit': 'pF' if cls == 'max_capacitance' else 'count' if cls == 'max_fanout' else 'ns',
               **context}
        events.append(row)
        if cls not in worst or (slack is not None and (worst[cls]['slack'] is None or slack < worst[cls]['slack'])):
            worst[cls] = row
        if cls == 'unknown':
            errors.append(f'Unknown VIOLATED event at {section}:{number}: {line[:160]}')

    for section in ('setup.rpt', 'hold.rpt', 'violations.rpt'):
        rows = sections.get(section, [])
        starts = [i for i, (_, line) in enumerate(rows) if line.startswith('Startpoint: ')]
        for pos, start in enumerate(starts):
            end = starts[pos + 1] if pos + 1 < len(starts) else len(rows)
            # Nonpath checks follow paths in report_check_types. Do not attach
            # their Slack/VIOLATED rows to the final full timing path.
            for i in range(start + 1, end):
                if rows[i][1].startswith(('Pin ', 'Pin: ')) or rows[i][1] in ('max slew', 'max capacitance', 'max fanout'):
                    end = i
                    break
            block_rows = rows[start:end]
            full_path_lines.update((section, number) for number, _ in block_rows)
            block = '\n'.join(line for _, line in block_rows)
            fields = {}
            for key in ('Startpoint', 'Endpoint', 'Path Group', 'Path Type'):
                values = re.findall(rf'^{key}: (.+)$', block, re.M)
                if len(values) != 1:
                    errors.append(f'Incomplete/duplicate {key} at {section}:{rows[start][0]}')
                fields[key] = values[0] if len(values) == 1 else None
            slacks = [(number, line, SLACK.fullmatch(line)) for number, line in block_rows if SLACK.fullmatch(line)]
            if len(slacks) != 1:
                errors.append(f'Incomplete/ambiguous full path at {section}:{rows[start][0]}')
                continue
            number, line, match = slacks[0]
            slack = finite(match[1] or match[2]) * time_scale
            clocks = re.findall(r'\bclock (\S+) \((?:rise|fall) edge\)', block)
            annotations = re.findall(r'(?:clocked by|against (?:rising|falling)-edge clock) (\S+?)\)', block)
            if len(annotations) >= 2 or not clocks:
                clocks = annotations
            cls = classify_path(block, fields['Path Type'])
            context = {'startpoint': fields['Startpoint'], 'endpoint': fields['Endpoint'],
                       'path_group': fields['Path Group'], 'path_type': fields['Path Type'],
                       'launch_clock': clocks[0] if clocks else None,
                       'capture_clock': clocks[-1] if len(clocks) > 1 else None,
                       'clock_sequence': list(dict.fromkeys(clocks))}
            if not clocks:
                errors.append(f'Missing path clock evidence at {section}:{number}')
            row = {'section': section, 'line': number, 'class': cls,
                   'slack_ns': slack, 'status': match[3].upper(), **context}
            paths.append(row)
            if match[3].upper() == 'VIOLATED':
                event(section, number, line, cls, slack, context)
            elif slack < 0:
                errors.append(f'Negative MET path at {section}:{number}')
            if cls == 'unknown':
                errors.append(f'Unknown full-path check at {section}:{number}')
        if section in ('setup.rpt', 'hold.rpt') and not starts:
            errors.append(f'No full paths in required {section}')

    for section, rows in sections.items():
        heading, pin, check, group = None, None, None, None
        pin_open = False
        recognized_nonpath = False
        for number, line in rows:
            stripped = line.strip()
            if stripped in ('max slew', 'max capacitance', 'max fanout', 'min pulse width', 'min period'):
                if pin_open:
                    errors.append(f'Incomplete pin check before heading at {section}:{number}')
                heading = stripped.replace(' ', '_')
                pin, check = None, None
            if line.startswith(('Pin ', 'Pin: ')):
                if pin_open and section == 'violations.rpt':
                    errors.append(f'Incomplete pin check before {section}:{number}')
                pin = line.split(' ', 1)[1]
                check = None
                if line.startswith('Pin: '):
                    heading = None
                pin_open = True
                recognized_nonpath = True
            if stripped.startswith('Check:'):
                check = 'unknown'
            if 'Check: sequential_clock_pulse_width' in line or 'required pulse width' in line:
                check = 'min_pulse_width'
            if re.search(r'\bmin period\s*$', line):
                check = 'min_period'
            match_group = re.fullmatch(r'(max_delay/setup|min_delay/hold) group (.+)', stripped)
            if match_group:
                heading = match_group[1].split('/')[0]
                group = match_group[2]
            if re.search(r'\bslack\b', line, re.I) and STATUS.search(line):
                pin_open = False
                matched_slack = SLACK.fullmatch(line)
                if matched_slack and matched_slack[3].upper() == 'MET' and finite(matched_slack[1] or matched_slack[2]) < 0:
                    errors.append(f'Negative MET check at {section}:{number}')
            if (section == 'violations.rpt' and stripped and not recognized_nonpath
                    and (section, number) not in full_path_lines
                    and stripped not in ('max slew', 'max capacitance', 'max fanout', 'min pulse width', 'min period')):
                errors.append(f'Unrecognized violations content at line {number}: {line[:160]}')
            if 'VIOLATED' not in line or (section, number) in accounted:
                continue
            cls, slack = 'unknown', None
            match = SLACK.fullmatch(line)
            if section == 'violations.rpt' and pin is not None and (match or re.fullmatch(r'\s*Slack\s+\(VIOLATED\)\s*', line)):
                cls = check or heading or 'unknown'
                scale = cap_scale if cls == 'max_capacitance' else 1 if cls == 'max_fanout' else time_scale
                # OpenSTA's verbose max-fanout printer can omit the -1 value.
                # An explicit violation still fails; never invent numeric slack.
                if match:
                    slack = finite(match[1] or match[2]) * scale
            elif section == 'endpoint_paths.rpt' and heading in ('min_delay', 'max_delay'):
                match = re.search(rf'\s({NUMBER})\s+\(VIOLATED\)\s*$', line)
                if match:
                    cls, slack = heading, finite(match[1]) * time_scale
            event(section, number, line, cls, slack,
                  {'pin': pin, 'path_group': group, 'evidence': line})
        if pin_open and section == 'violations.rpt':
            errors.append('Incomplete final pin check in violations.rpt')
    endpoint_text = section_text(sections, 'endpoint_paths.rpt')
    for mode in ('min_delay/hold', 'max_delay/setup'):
        if not re.search(r'^' + mode + r' group .+', endpoint_text, re.M):
            errors.append(f'Missing endpoint summary mode: {mode}')
    if not STATUS.search(endpoint_text):
        errors.append('Missing endpoint summary rows')
    total = sum(line.count('VIOLATED') for rows in sections.values() for _, line in rows)
    if total != len(events):
        errors.append(f'VIOLATED token accounting mismatch: {total} tokens, {len(events)} events')
    by_section = {section: dict(Counter(row['class'] for row in events if row['section'] == section))
                  for section in SECTIONS}
    return {'errors': errors, 'full_paths': paths, 'violation_events': events,
            'violation_counts_by_section': by_section,
            'violation_event_count': len(events),
            'violation_counts': {key: counts[key] for key in (*CHECK_TYPES, 'unknown')},
            'worst_violation_by_class': worst}


def evaluate(report: str, expanded_sdc: str, *, project: str, stage: str,
             expected_completion: str, exit_status: int, physical_receipt: Path | None = None) -> dict:
    sections, protocol_errors, outside = protocol(report, expected_completion)
    execution_errors = list(protocol_errors)
    if exit_status != 0:
        execution_errors.append(f'Nonzero explicit process exit status: {exit_status}')
    if not expected_completion or '\n' in expected_completion or expected_completion.startswith('N2A_REPORT_'):
        execution_errors.append('Invalid explicit completion marker')
    expected_scope = f'N2A_TIMING_SCOPE {stage}'
    scopes = [line for _, line in outside if line.startswith('N2A_TIMING_SCOPE')]
    admission = None
    if stage not in (STAGE, *physical.STAGES) or scopes != [expected_scope]:
        execution_errors.append('Missing/duplicate/unsupported timing scope')
    if stage == STAGE and physical_receipt is not None:
        execution_errors.append('Physical receipt cannot qualify the synthesis-only scope')
    if stage in physical.STAGES:
        try:
            if physical_receipt is None:
                raise ValueError('Physical scope requires an independently admitted producer receipt')
            schema = json.loads(physical_receipt.read_text()).get('schema')
            verifier = physical_preservation if schema in (physical_preservation.SCHEMA, physical_preservation.RC_SCHEMA) else physical
            admission = verifier.verify_receipt(physical_receipt, project=project, stage=stage,
                                                report=report, expanded_sdc=expanded_sdc)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            admission = {'status': 'blocked', 'errors': [str(exc)]}
            execution_errors.append(f'Physical stage admission blocked: {exc}')
    coverage_errors = []
    expected_coverage = coverage_text(project).strip()
    if section_text(sections, 'coverage.rpt').strip() != expected_coverage:
        coverage_errors.append('Coverage differs from the exact two documented clock-role exclusions')
    diagnostic_rows = []
    for name, rows in [('outside', outside), *sections.items()]:
        for number, line in rows:
            if DIAGNOSTIC.search(line):
                allowed = name == 'coverage.rpt' and section_text(sections, name).strip() == expected_coverage
                if not allowed:
                    diagnostic_rows.append({'section': name, 'line': number, 'text': line})
    if diagnostic_rows:
        execution_errors.append('Unexpected warning/error anywhere in report')
    inventory = [tuple(map(int, match.groups())) for _, line in outside
                 if (match := re.fullmatch(r'N2A_REFERENCE_PORT_COVERAGE inputs=(\d+) outputs=(\d+) clocks=(\d+)', line))]
    inventory_lines = [line for _, line in outside if line.startswith('N2A_REFERENCE_PORT_COVERAGE')]
    if len(inventory_lines) != 1 or inventory != [PROFILES[project]['ports']]:
        coverage_errors.append('Missing/duplicate/wrong exact reference port and clock counts')
    units, metrics, timing_errors = {}, {}, []
    time_scale, cap_scale = 1.0, 1.0
    try:
        time_scale, units['time'] = unit_scale(sections, 'time', TIME_FACTORS)
        cap_scale, units['capacitance'] = unit_scale(sections, 'capacitance', CAP_FACTORS)
    except ValueError as exc:
        timing_errors.append(str(exc))
    clocks = []
    clock_properties = []
    for _, line in sections.get('clocks.rpt', []):
        match = re.fullmatch(rf'(\S+)\s+({NUMBER})\s+({NUMBER})\s+({NUMBER})(?:\s+(\(generated\)))?', line.strip())
        if not match and line.strip() and not (line.startswith('Clock ') or set(line.strip()) == {'-'}):
            coverage_errors.append(f'Unrecognized clock properties row: {line[:160]}')
        if match:
            clocks.append(match[1])
            try:
                values = [finite(match[i]) for i in (2, 3, 4)]
                if values[0] <= 0 or values[2] <= values[1]:
                    raise ValueError('Invalid clock period/waveform')
                normalized = [value * time_scale for value in values]
                expected = CLOCKS_NS[project].get(match[1])
                if expected is None:
                    raise ValueError(f'Unknown reference clock: {match[1]}')
                # The native report prints two decimals. Bound tolerance to
                # half that display quantum, never a percentage of a period.
                # Finer printed precision receives a correspondingly tighter
                # bound; coarse units cannot admit an unrelated phase.
                for raw, value, target in zip((match[2], match[3], match[4]), normalized, expected):
                    mantissa, _, exponent = raw.lower().partition('e')
                    decimals = len(mantissa.partition('.')[2])
                    quantum = 10.0 ** max(-300, min(300, int(exponent or '0') - decimals)) * time_scale
                    tolerance = min(0.005, quantum / 2) + 1e-9
                    if not math.isfinite(value) or abs(value - target) > tolerance:
                        raise ValueError(f'Clock {match[1]} period/waveform differs from fixed reference ns {expected}: {normalized}')
                generated = bool(match[5])
                if generated != (match[1] in ('sdram_device', 'vga_dac')):
                    raise ValueError('Wrong generated-clock role')
                clock_properties.append({'name': match[1], 'period_ns': normalized[0],
                                         'waveform_ns': normalized[1:], 'generated': generated})
            except ValueError as exc:
                coverage_errors.append(str(exc))
    if clocks != list(PROFILES[project]['clocks']):
        coverage_errors.append('Missing/duplicate/wrong clock properties inventory')
    for name in ('clock_latency.rpt', 'clock_skew_setup.rpt', 'clock_skew_hold.rpt'):
        if not section_text(sections, name).strip():
            coverage_errors.append(f'Empty required {name}')
    sdc, sdc_errors = audit_sdc(expanded_sdc, project, stage)
    coverage_errors.extend(sdc_errors)
    for name, prefix in [('wns_setup', 'wns max'), ('wns_hold', 'wns min'),
                         ('tns_setup', 'tns max'), ('tns_hold', 'tns min')]:
        match = re.fullmatch(rf'{prefix}\s+({NUMBER})', section_text(sections, name + '.rpt').strip())
        try:
            if not match:
                raise ValueError(f'Missing/invalid/duplicate finite {prefix} metric')
            value = finite(match[1]) * time_scale
            if not math.isfinite(value):
                raise ValueError(f'Non-finite normalized {prefix}')
            metrics[name + '_ns'] = value
        except ValueError as exc:
            timing_errors.append(str(exc))
    parsed = timing_reports(sections, time_scale, cap_scale)
    timing_errors.extend(parsed.pop('errors'))
    disabled = sections.get('disabled_edges.rpt', [])
    disabled_reasons = Counter()
    for number, line in disabled:
        if not line.strip():
            continue
        # Constant-tied Liberty arcs are intrinsic netlist evidence, not user
        # set_disable_timing. Unknown/user-disabled reasons must never disappear.
        match = re.search(r'\s(constant(?:\s|$)|timing_enable_preset_clear_arcs$)', line)
        reason = line[match.start():].strip() if match else ''
        intrinsic = re.fullmatch(r'constant(?:\s+[^ =,]+=[01],?)*(?:\s+timing_enable_preset_clear_arcs)?|timing_enable_preset_clear_arcs', reason)
        if not intrinsic:
            coverage_errors.append(f'Unknown/user disabled-edge reason at line {number}: {line[:160]}')
        else:
            disabled_reasons[line[match.start():].strip()] += 1
    outside_violations = [(number, line) for number, line in outside if 'VIOLATED' in line]
    if outside_violations:
        timing_errors.append('VIOLATED event outside named sections')
        for number, line in outside_violations:
            for _ in range(line.count('VIOLATED')):
                parsed['violation_events'].append({'section': 'outside', 'line': number,
                                                   'class': 'unknown', 'slack': None, 'evidence': line})
                parsed['violation_counts']['unknown'] += 1
                parsed['violation_event_count'] += 1
    valid_execution = not execution_errors
    coverage_ok = valid_execution and not coverage_errors
    negative = parsed['violation_event_count'] > 0 or any(value < 0 for value in metrics.values())
    timing_status = 'blocked' if not coverage_ok or timing_errors else 'fail' if negative else 'pass'
    return {
        'schema': 'n2a-soc-timing-evaluation/1', 'project': project, 'stage': stage,
        'scope': ('Placed bounded-preserved graph; propagated clocks and native placement-estimated RC. No CTS-topology, routed/extracted closure or signoff qualification.'
                  if stage == physical.RC_STAGE else 'Mapped ideal prelayout report only; no extracted RC, CTS, physical closure, or tapeout qualification.'
                  if stage == STAGE else
                  ('Placed bounded-preserved signal graph; ideal clocks and absent RC only. No CTS, route, extracted closure or signoff.'
                   if admission and admission.get('graph_admission') == 'bounded_preservation' else
                   'Placed unchanged signal graph; ideal clocks and absent RC only. No CTS, route, extracted closure or signoff.')),
        **({'physical_admission': admission} if admission is not None else {}),
        'execution': {'status': 'pass' if valid_execution else 'fail', 'exit_status': exit_status,
                      'expected_completion': expected_completion, 'errors': execution_errors,
                      'unexpected_diagnostics': diagnostic_rows, 'sections': list(sections)},
        'coverage': {'status': 'pass_with_exact_clock_role_exclusions' if coverage_ok else 'blocked',
                     'errors': coverage_errors, 'clock_role_exclusions': list(PROFILES[project]['forwards']),
                     'reported_port_counts': inventory, 'reported_clocks': clocks,
                     'clock_properties': clock_properties,
                     'clock_reports': {name: section_text(sections, name) for name in
                                       ('clock_latency.rpt', 'clock_skew_setup.rpt', 'clock_skew_hold.rpt')},
                     'expanded_sdc': sdc, 'intrinsic_disabled_edge_reasons': dict(disabled_reasons)},
        'timing': {'status': timing_status, 'errors': timing_errors, 'units': units,
                   'metrics': metrics, **parsed},
        'gate': 'pass' if timing_status == 'pass' else 'fail',
        'limitations': ['VIOLATED counts are report events, not deduplicated physical checks.',
                       'Endpoint summaries provide delay envelopes; full paths preserve recovery/removal/gating and clock classes.',
                       'Report authenticity and binding/netlist/library provenance must be qualified by the producer.'],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', required=True, type=Path)
    parser.add_argument('--expanded-sdc', required=True, type=Path)
    parser.add_argument('--project', choices=PROFILES, required=True)
    parser.add_argument('--stage', choices=[STAGE, *physical.STAGES], required=True)
    parser.add_argument('--physical-receipt', type=Path,
                        help='Required finite producer admission for the placed stage only.')
    parser.add_argument('--expected-completion', required=True)
    status = parser.add_mutually_exclusive_group(required=True)
    status.add_argument('--exit-status', type=int)
    status.add_argument('--exit-status-file', type=Path)
    parser.add_argument('--input', type=Path, action='append', default=[],
                        help='Additional producer provenance input to hash; repeat as needed.')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.output.exists():
            raise ValueError('Output already exists; use a fresh receipt path')
        files = [args.report, args.expanded_sdc, Path(__file__),
                 REFERENCE/'coverage.tcl', REFERENCE/'common.tcl',
                 REFERENCE/f'{args.project}.sdc', *args.input]
        if args.physical_receipt:
            files.append(args.physical_receipt)
        if args.exit_status_file:
            files.append(args.exit_status_file)
            raw = args.exit_status_file.read_text().strip()
            if not re.fullmatch(r'\d+', raw):
                raise ValueError('Exit-status file must contain exactly one nonnegative integer')
            args.exit_status = int(raw)
        report_bytes = args.report.read_bytes()
        sdc_bytes = args.expanded_sdc.read_bytes()
        inputs = []
        for path in dict.fromkeys(files):
            data = report_bytes if path == args.report else sdc_bytes if path == args.expanded_sdc else path.read_bytes()
            inputs.append({'path': str(path.resolve()), 'sha256': digest(data), 'bytes': len(data)})
        script = (REFERENCE/'coverage.tcl').read_text()
        check_commands = [line for line in script.splitlines() if line.startswith('report_check_types ')]
        if len(check_commands) != 1 or set(check_commands[0].split()[1:]) != {'-violators', '-verbose', *('-' + c for c in CHECK_TYPES)}:
            raise ValueError('Packaged coverage protocol does not request exactly all required check types')
        result = evaluate(report_bytes.decode('utf-8'), sdc_bytes.decode('utf-8'),
                          project=args.project, stage=args.stage,
                          expected_completion=args.expected_completion, exit_status=args.exit_status,
                          physical_receipt=args.physical_receipt)
        result['inputs'] = inputs
        result['invocation'] = {'project': args.project, 'stage': args.stage,
                                'expected_completion': args.expected_completion,
                                'exit_status': args.exit_status}
        result['invocation_sha256'] = digest(json.dumps(result['invocation'], sort_keys=True).encode())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x') as stream:
            stream.write(json.dumps(result, indent=2, allow_nan=False) + '\n')
        print(json.dumps({'output': str(args.output), 'gate': result['gate'],
                          'execution': result['execution']['status'],
                          'coverage': result['coverage']['status'], 'timing': result['timing']['status'],
                          'violation_events': result['timing']['violation_event_count']}))
        return 0 if result['gate'] == 'pass' else 1
    except (OSError, UnicodeError, ValueError) as exc:
        parser.exit(2, f'evaluate: blocked: {exc}\n')


if __name__ == '__main__':
    raise SystemExit(main())
