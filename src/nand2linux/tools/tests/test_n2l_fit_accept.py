"""n2l_fit_accept: parser and acceptance tests on self-contained synthetic
Quartus report fixtures rendered from each profile's declarative contract.
No captured report, no tool output and no native run is used or needed."""
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import n2l_fit_accept as accept  # noqa: E402
import n2l_quartus as quartus  # noqa: E402

ROOT = accept.ROOT
MODELS = {'slow_85': 'Slow 1200mV 85C Model', 'slow_0': 'Slow 1200mV 0C Model', 'fast_0': 'Fast 1200mV 0C Model'}


# Preserve the native-fit acceptance cases at their recorded contract: a checked-in
# copy of the cached profile's contract, so the synthetic fixtures, exact facts and
# golden audit body below do not drift with later edits to cfg/fit_acceptance.json.
# The live contract is exercised separately through accept.load_config().
from functools import lru_cache
import copy

RECORDED_CONTRACT = Path(__file__).resolve().parent / 'fit_acceptance_recorded.json'


@lru_cache(maxsize=1)
def _legacy_contract():
    return json.loads(RECORDED_CONTRACT.read_text())

def legacy_config(profile='cached'):
    if profile != 'cached':
        return accept.load_config(profile)
    return copy.deepcopy(_legacy_contract())


# ------------------------------------------------------------ fixture rendering
def box(title, header, rows):
    """A Quartus-style titled semicolon table."""
    widths = [max(len(str(h)), *(len(str(r[i])) for r in rows)) if rows else len(str(h)) for i, h in enumerate(header)]
    rule = '+' + '+'.join('-' * (w + 2) for w in widths) + '+'
    def line(cells):
        return '; ' + ' ; '.join(str(c).ljust(w) for c, w in zip(cells, widths)) + ' ;'
    total = len(rule) - 2
    return '\n'.join(['+' + '-' * total + '+', '; ' + title.ljust(total - 2) + ' ;', rule, line(header), rule]
                     + [line(r) for r in rows] + [rule, ''])


def reset_path_report(cfg, mutate=None, check='recovery', snapshot=None):
    """The worst-N endpoint `Report Timing` summary for one reset check: the
    snapshot's exact additional pairs first, then every declared arc class row
    (each source to its first declared destination), then the SoC source x
    destination grid, then group-scoped class rows (synthetic registers directly
    inside their groups), truncated to the contract's reported path count."""
    contract = cfg['reset_timing_paths']
    sources = contract.get('sources_by_check', {}).get(check, contract['sources'])
    destinations = contract['destinations']
    first = [next(d for d in destinations if d.rsplit('|', 1)[0] == g)
             for g in contract['destination_groups']]
    destinations = first + [d for d in destinations if d not in first]
    exact = [tuple(pair) for pair in contract.get('additional_pairs_by_snapshot', {}).get(snapshot, {}).get(check, [])]
    rows = [[s, d, contract['clock'], contract['clock']] for s, d in exact]
    classes = [c for c in contract.get('classes', []) if check in c['checks']]
    for c in classes:
        if c.get('destinations'):
            rows += [[s, c['destinations'][0], c['launch'], c['latch']] for s in c['sources']]
    rows += [[s, d, contract['clock'], contract['clock']] for d in destinations for s in sources if (s, d) not in exact]
    # Group-scoped classes fill the remaining rows (one row per synthetic register).
    grouped = [c for c in classes if not c.get('destinations')]
    index = 0
    while grouped and len(rows) < contract['reported_paths']:
        for c in grouped:
            for g in c['destination_groups']:
                for s in c['sources']:
                    if len(rows) < contract['reported_paths']:
                        rows.append([s, f'{g}|reset_q{index}', c['launch'], c['latch']])
        index += 1
    rows = rows[:contract['reported_paths']]
    table = [['1.000', s, d, launch, latch, '80.000', '0.000', '1.000'] for s, d, launch, latch in rows]
    return box('Report Timing', ['Slack', 'From Node', 'To Node', 'Launch Clock', 'Latch Clock',
                                 'Relationship', 'Clock Skew', 'Data Delay'], mutate(table) if mutate else table)


def reset_group_reports(cfg, label, check):
    """The untruncated per-group reports: the group inventory (one declared
    destination plus one register without a reset arc per group), PATH/NOPATH
    results and one `-npaths 1` block per PATH member."""
    contract = cfg['reset_timing_paths']
    source = contract['group_report']['sources'][0]
    groups = []
    for group in contract['destination_groups']:
        timed = next(d for d in contract['destinations'] if d.rsplit('|', 1)[0] == group)
        groups.append((group, sorted([timed, group + '|no_reset_q'])))
    inventory = ''.join(f'GROUP {i} {{{g}}} {len(m)}\n' + ''.join(f'MEMBER {i} {n}\n' for n in m)
                        for i, (g, m) in enumerate(groups))
    files = {'audit/reset_groups.list': inventory}
    results = ''
    for i, (g, members) in enumerate(groups):
        results += ''.join(f'{"NOPATH" if m.endswith("|no_reset_q") else "PATH"} {i} {m}\n' for m in members)
        files[f'audit/reset_group_{label}_{check}_{i}.rpt'] = ''.join(
            timing_block(check, '70.000', source, m, contract['clock'], contract['clock'])
            for m in members if not m.endswith('|no_reset_q'))
    files[f'audit/reset_group_{label}_{check}.list'] = results
    return files


class ResetEndpointSummaryTests(unittest.TestCase):
    def test_exact_qsf_suffix_not_a_general_mutation_rule(self):
        import copy
        import hashlib
        cfg = copy.deepcopy(legacy_config())
        before = b'set_global_assignment -name RESERVE_ALL_UNUSED_PINS "AS INPUT TRI-STATED"\n'
        after = before + b'\nset_global_assignment -name LAST_QUARTUS_VERSION "25.1std.0 Lite Edition"\nset_global_assignment -name RESERVE_ALL_UNUSED_PINS_NO_OUTPUT_GND "AS INPUT TRI-STATED"'
        specs = cfg['qsf_mutation_dispositions']
        # Each disposition is scoped to exactly one staged snapshot.
        self.assertEqual(len({spec['snapshot_sha256'] for spec in specs}), len(specs))
        # This test owns the exact-suffix form; same-file alias dispositions add
        # a working-copy check and are exercised with a staged copy.
        plain = [i for i, spec in enumerate(specs) if not spec.get('same_file_aliases')]
        self.assertEqual(len(plain), 3)
        for selected in plain:
            with self.subTest(disposition=selected):
                scoped = copy.deepcopy(cfg)
                spec = scoped['qsf_mutation_dispositions'][selected]
                spec['before_sha256'] = hashlib.sha256(before).hexdigest()
                spec['after_sha256'] = hashlib.sha256(after).hexdigest()
                args = [scoped, spec['snapshot_sha256'], before, after, spec['quartus_version'], spec['fitted_unused_pin_setting']]
                self.assertTrue(accept.exact_qsf_disposition(*args))
                for index, value in [(1, '0'*64), (2, before+b'\n'), (3, after+b'\n'), (4, 'wrong version'), (5, 'As output driving ground')]:
                    bad = args.copy();bad[index] = value
                    self.assertFalse(accept.exact_qsf_disposition(*bad))
                for changed in [after+b'\nset_global_assignment -name FOO BAR', after.replace(b'TRI-STATED', b'OUTPUT LOW'),
                                after.replace(b'LAST_QUARTUS_VERSION', b'OTHER_ATTRIBUTE')]:
                    spec['after_sha256'] = hashlib.sha256(changed).hexdigest()
                    bad = args.copy();bad[3] = changed
                    self.assertFalse(accept.exact_qsf_disposition(*bad))  # even a repinned arbitrary suffix is forbidden

    def test_actual_shape_and_adversaries(self):
        cfg = legacy_config()
        boot_owner = 'n2l_soc:u_n2l_soc|n2l_boot_sdram_mux:gen_boot_dma_owner.u_n2l_boot_sdram_mux|owner_Q1H.BOOT_CPU'
        # The boot-DMA owner launches recovery arcs only: it is a per-check source,
        # never a general reset source, and the removal check has no SoC sources.
        self.assertNotIn(boot_owner, cfg['reset_timing_paths']['sources'])
        self.assertIn(boot_owner, cfg['reset_timing_paths']['sources_by_check']['recovery'])
        self.assertEqual(cfg['reset_timing_paths']['sources_by_check']['removal'], [])
        snapshot = '56ce833761c42cd272c9decb7904a18dc5a1aedeca254dcd0827115b8aadef48'
        exact = cfg['reset_timing_paths']['additional_pairs_by_snapshot'][snapshot]['recovery']
        self.assertEqual({pair[1].split('response_data')[1] for pair in exact}, {'[0]', '[1]', '[10]', '[11]'})
        self.assertEqual({pair[0] for pair in exact}, {boot_owner})
        removal = accept.Acceptance(cfg)
        removal.accept_recovery_removal(accept.parse_summary_report(reset_path_report(cfg, check='removal')),
                                        {('slow_85', 'removal'): len(cfg['sta_summary']['removal'])}, 'removal', 'slow_85')
        self.assertFalse(removal.failures)
        recovery = accept.Acceptance(cfg)
        recovery.facts['snapshot_manifest_sha256'] = snapshot
        recovery.accept_recovery_removal(accept.parse_summary_report(reset_path_report(cfg, check='removal')),
                                         {('slow_85', 'recovery'): len(cfg['sta_summary']['recovery'])}, 'recovery', 'slow_85')
        self.assertTrue(any('outside contract' in failure for failure in recovery.failures))
        counts = {('slow_85', 'recovery'): len(cfg['sta_summary']['recovery'])}
        def check(text):
            acc = accept.Acceptance(cfg)
            acc.facts['snapshot_manifest_sha256'] = snapshot
            acc.accept_recovery_removal(accept.parse_summary_report(text), counts, 'recovery', 'slow_85')
            return acc.failures
        current = lambda mutate=None: reset_path_report(cfg, mutate, snapshot=snapshot)
        self.assertFalse(check(current()))
        prior = accept.Acceptance(cfg)
        prior.facts['snapshot_manifest_sha256'] = '40ad3b4d72faf48486b86508c0b743da96ed6e678f1e8f5893c469b7c65907a3'
        prior.accept_recovery_removal(accept.parse_summary_report(reset_path_report(cfg)), counts, 'recovery', 'slow_85')
        self.assertFalse(prior.failures)
        # A recovery-only source presented in the removal check is outside contract.
        boot_removal = accept.Acceptance(cfg)
        boot_removal.accept_recovery_removal(accept.parse_summary_report(reset_path_report(cfg, check='removal', mutate=lambda rows: (
            rows.__setitem__(0, ['1.000', boot_owner, cfg['reset_timing_paths']['destinations'][0], cfg['reset_timing_paths']['clock'],
                                 cfg['reset_timing_paths']['clock'], '80.000', '0.000', '1.000']) or rows))),
            {('slow_85', 'removal'): len(cfg['sta_summary']['removal'])}, 'removal', 'slow_85')
        self.assertTrue(any('outside contract' in f for f in boot_removal.failures), boot_removal.failures)
        self.assertTrue(any('missing exact additional' in f for f in
                            check(current(lambda rows: rows[1:] + [rows[1].copy()]))))
        for col, value in [(0, '0'), (0, '-1'), (0, 'nan'), (0, 'inf'),
                           (1, 'foreign_reset'), (2, 'foreign_destination'),
                           (3, 'other_clock'), (4, 'other_clock')]:
            def mutate(rows):
                rows[0][col] = value
                return rows
            self.assertTrue(check(current(mutate)), (col, value))
        self.assertTrue(check(current(lambda rows: rows[:-1])))
        self.assertTrue(check(current(lambda rows: [rows[1]] + rows[1:])))
        self.assertTrue(check('Nothing to report.\n'))
        with self.assertRaises(ValueError):
            accept.parse_summary_report('Nothing to report.\n' + reset_path_report(cfg))
        with self.assertRaises(ValueError):
            accept.parse_summary_report(reset_path_report(cfg) * 2)
        with self.assertRaises(ValueError):
            accept.parse_summary_report(reset_path_report(cfg).replace('Latch Clock', 'Clock typo'))
        header = ['Slack', 'From Node', 'To Node', 'Launch Clock', 'Latch Clock',
                  'Relationship', 'Clock Skew', 'Data Delay']
        rows = accept.parse_summary_report(reset_path_report(cfg))['paths']
        for duplicate in header:
            for first in ('-999', '1.000'):
                with self.subTest(duplicate=duplicate, first=first):
                    text = box('Report Timing', [duplicate] + header,
                               [[first] + [r[k] for k in header] for r in rows])
                    with self.assertRaises(ValueError):
                        accept.parse_summary_report(text)


def fit_report(cfg, tag_of=None, mutate_rows=None, usage_rows=None):
    tag_of = tag_of or DEFAULT_TAG
    header = ['Name', 'Type', 'Mode', 'Clock Mode', 'Port A Depth', 'Port A Width', 'Port B Depth', 'Port B Width',
              'Port A Input Registers', 'Port A Output Registers', 'Port B Input Registers', 'Port B Output Registers',
              'Size', 'Implementation Port A Depth', 'Implementation Port A Width', 'Implementation Port B Depth',
              'Implementation Port B Width', 'Implementation Bits', 'M9Ks', 'MIF', 'Location', 'Mixed Width RDW Mode',
              'Port A RDW Mode', 'Port B RDW Mode', 'ECC Mode', 'ECC Pipeline Registers', 'Fits in MLABs']
    rows = []
    for e in cfg['rams']:
        b = e['port_b'] or ['--', '--']
        mif = 'None' if e['mif'] is None else ('boot.mif' if cfg['profile'] == 'retained' else 'n2l_boot_rom.mif')
        rdw_a = e['rdw'] if e['rdw_column'] == 'Port A RDW Mode' else 'New data with NBE Read'
        rdw_m = e['rdw'] if e['rdw_column'] == 'Mixed Width RDW Mode' else "Don't care"
        rows.append([f'{e["instance"]}|altsyncram_{tag_of(e)}:auto_generated|ALTSYNCRAM', e['type'], e['mode'], e['clock_mode'],
                     e['port_a'][0], e['port_a'][1], b[0], b[1], e['port_a_input_registers'], e['port_a_output_registers'],
                     e['port_b_input_registers'], e['port_b_output_registers'], e['port_a'][0] * e['port_a'][1],
                     e['port_a'][0], e['port_a'][1], b[0], b[1], e['port_a'][0] * e['port_a'][1], e['m9ks'], mif,
                     'M9K_X1_Y1', rdw_m, rdw_a, '--' if not e['port_b'] else 'New data', 'Disabled', '--', 'No'])
    if mutate_rows:
        rows = mutate_rows(rows)
    summary = box('Fitter Summary', ['Fitter Status', 'Successful - synthetic'],
                  [['Quartus Prime Version', '25.1std.0 Build 1129 synthetic'], ['Top-level Entity Name', cfg['top']],
                   ['Device', '10M50DAF484C7G'], ['Total virtual pins', str(cfg['resources']['virtual_pins'])],
                   ['Total PLLs', f'{cfg["resources"]["plls"]} / 4 ( 25 % )']])
    m9k = sum(int(r[18]) for r in rows)
    # Real hierarchical shape: `--` breakdown rows repeat under different parents
    # (`-- Register only` twice) and blank rows separate groups.
    usage = box('Fitter Resource Usage Summary', ['Resource', 'Usage'], usage_rows or [
        ['Total logic elements', '12,000 / 49,760 ( 24 % )'], ['    -- Combinational with no register', '6770'],
        ['    -- Register only', '706'], ['    -- Combinational with a register', '4747'], ['', ''],
        ['Logic element usage by number of LUT inputs', ''], ['    -- 4 input functions', '7072'], ['    -- Register only', '706'], ['', ''],
        ['Total registers*', '5,453 / 51,509 ( 11 % )'], ['    -- Dedicated logic registers', '5,453 / 49,760 ( 11 % )'], ['', ''],
        ['Virtual pins', str(cfg['resources']['virtual_pins'])], ['I/O pins', '61 / 360 ( 17 % )'], ['    -- Clock pins', '1 / 8 ( 13 % )'], ['', ''],
        ['M9Ks', f'{m9k} / 182 ( 26 % )'], ['UFM blocks', '0 / 1 ( 0 % )'], ['PLLs', f'{cfg["resources"]["plls"]} / 4 ( 25 % )'],
        ['Global signals', '4'], ['    -- Global clocks', '4 / 20 ( 20 % )']])
    return summary + '\n' + usage + '\n' + box('Fitter RAM Summary', header, rows)


def DEFAULT_TAG(e):
    """Synthetic generated variant identity for one exact backend/parameter set."""
    identity = json.dumps([e['backend'], e['map_parameters']], sort_keys=True)
    return hashlib.sha256(identity.encode()).hexdigest()[:16]
BINARY_PARAMETERS = ('WIDTH_A', 'WIDTHAD_A', 'NUMWORDS_A', 'WIDTH_B', 'WIDTHAD_B', 'NUMWORDS_B')


def synthetic_contract():
    """A synthetic contract derived from the single implementation's contract that keeps the
    acceptor paths the single contract does not reach on its own: an added recovery/removal
    domain on the pixel clock, one unattributed clock-uncertainty pair (BLOCKED by design), and a
    32-bit frame-Gray source/sampler inventory. It stages and accepts against the real
    single-profile snapshot (same project, top, ROM record and profile identity)."""
    import copy
    cfg = copy.deepcopy(legacy_config())
    soc, pixel = cfg['clock_roles']['soc'], cfg['clock_roles']['pixel']
    for check in ('recovery', 'removal'):
        cfg['sta_summary'][check] = [c for c in cfg['sta_summary'][check] if c != pixel] + [pixel]
    cfg.pop('reset_timing_paths', None)  # exercise legacy per-clock report format separately
    cfg['sta_summary']['rows_per_corner'] = sum(len(cfg['sta_summary'][k]) for k in
                                                ('setup', 'hold', 'recovery', 'removal', 'minimum_pulse_width'))
    cfg['sta_summary']['total_rows'] = cfg['sta_summary']['rows_per_corner'] * len(cfg['corners'])
    pair = f'{soc}->{soc}'   # an existing analysed pair; its value is withheld to model "not yet attributed"
    assert pair in cfg['sdc']['uncertainty_pairs'], sorted(cfg['sdc']['uncertainty_pairs'])
    cfg['sdc']['uncertainty_pairs'][pair] = None
    cfg['frame_gray'] = {'source': '*|frame_gray_q', 'sampler': '*|frame_gray_meta_q', 'bits': 32, 'launch': pixel, 'latch': soc}
    # the frame-Gray pairs are constrained by a max delay and their pixel->SoC transfer is analysed
    # (the single implementation cuts that transfer as a false path through its synchroniser chains)
    cfg['sdc']['max_delays'] = [{'from': '*|frame_gray_q*', 'to': '*|frame_gray_meta_q*', 'value': '20.000', 'pairs': 32}]
    for transfer in cfg['clock_transfers']:
        if transfer['from'] == pixel and transfer['to'] == soc:
            transfer['status'] = 'analyzed'
    cfg['_comment'] = 'SYNTHETIC test contract (test_n2l_fit_accept.synthetic_contract); never an acceptance input'
    return cfg


def map_report(cfg, mutate=None, tag_of=None, typed=True, cbxi_of=None):
    """The map report's Parameter Settings blocks as Quartus 25.1 prints them
    (native02 fit): integer parameters as 32-bit `Unsigned Binary`,
    INTENDED_DEVICE_FAMILY reported as DEVICE_FAMILY, no LPM_TYPE or
    POWER_UP_UNINITIALIZED row, and CBXI_PARAMETER naming the generated
    variant. `typed=False` renders the older decimal `Untyped` form."""
    tag_of = tag_of or DEFAULT_TAG
    blocks = []
    if cfg.get('top_parameters'):
        rows = [[name, value, 'Untyped'] for name, value in cfg['top_parameters'].items()]
        blocks.append(box(f'Parameter Settings for User Entity Instance: Top-level Entity: |{cfg["top"]}',
                          ['Parameter Name', 'Value', 'Type'], rows))
    for e in cfg['rams']:
        params = dict(e['map_parameters'])
        if params.get('INIT_FILE') == '<staged .mif>':
            params['INIT_FILE'] = 'boot.mif' if cfg['profile'] == 'retained' else 'n2l_boot_rom.mif'
        if mutate:
            params = mutate(e, params)
        rows = []
        for k, v in params.items():
            if typed and k in ('LPM_TYPE', 'POWER_UP_UNINITIALIZED'):
                continue
            if typed and k == 'INTENDED_DEVICE_FAMILY':
                rows.append(['DEVICE_FAMILY', v, 'Untyped'])
            elif typed and k in BINARY_PARAMETERS:
                rows.append([k, format(int(v), '032b'), 'Unsigned Binary'])
            else:
                rows.append([k, v, 'Untyped'])
        rows.append(['CBXI_PARAMETER', (cbxi_of or (lambda e: f'altsyncram_{tag_of(e)}'))(e), 'Untyped'])
        blocks.append(box(f'Parameter Settings for User Entity Instance: {e["instance"]}', ['Parameter Name', 'Value', 'Type'], rows))
    return '\n'.join(blocks)


def generated_header(e, mutate=None, kind='altsyncram'):
    """First line of the generated db/altsyncram_<tag>.tdf for one contract row."""
    p = dict(e['map_parameters'])
    if mutate:
        p = mutate(e, p)
    tokens = []
    for k in sorted(p):
        if k == 'LPM_TYPE' or p[k] in ('UNUSED', '<staged .mif>'):
            continue
        name = 'DEVICE_FAMILY' if k == 'INTENDED_DEVICE_FAMILY' else k
        if name == 'READ_DURING_WRITE_MODE_PORT_A':
            name = name.lower()            # Quartus writes this key in lower case
        value = p[k]
        tokens.append(f'{name}={value}' if re.fullmatch(r'\d+', str(value)) else f'{name}="{value}"')
    return f'--{kind} ' + ' '.join(tokens) + ' address_a clock0 q_a\n\nSUBDESIGN synthetic\nEND;\n'


def write_generated(cfg, project, tag_of=None, mutate=None, kind='altsyncram'):
    """One generated header file per fitted variant under <project dir>/db;
    instances sharing a variant share the file, so a mutation of any of them
    is what that variant's header carries."""
    tag_of = tag_of or DEFAULT_TAG
    (project / 'db').mkdir(exist_ok=True)
    by_tag = {}
    for e in cfg['rams']:
        text = generated_header(e, mutate, kind)
        plain = generated_header(e, None, kind)
        if tag_of(e) not in by_tag or text != plain:
            by_tag[tag_of(e)] = text
    for tag, text in by_tag.items():
        (project / 'db' / f'altsyncram_{tag}.tdf').write_text(text)


def clocks_report(cfg):
    header = ['Clock Name', 'Type', 'Period', 'Frequency', 'Rise', 'Fall', 'Duty Cycle', 'Divide by', 'Multiply by', 'Phase',
              'Offset', 'Edge List', 'Edge Shift', 'Inverted', 'Master', 'Source', 'Targets']
    rows = []
    for name, c in cfg['clocks'].items():
        rows.append([name, c['type'], c['period'], '', c['rise'], c['fall'], '', c.get('divide_by', ''), c.get('multiply_by', ''),
                     c.get('phase', ''), '', '', '', c.get('inverted', ''), c.get('master', ''), '', c.get('targets', '{ x }')])
    return box('Clocks', header, rows)


def sta_summary(cfg, slack='10.000', tns='0.000', mutate=None):
    rows = []
    for label, model in MODELS.items():
        for kind, key in (('Setup', 'setup'), ('Hold', 'hold'), ('Recovery', 'recovery'), ('Removal', 'removal'),
                          ('Minimum Pulse Width', 'minimum_pulse_width')):
            for clock in cfg['sta_summary'][key]:
                rows.append((model, kind, clock, slack, tns))
    if mutate:
        rows = mutate(rows)
    return 'Timing Analyzer Summary\n\n' + ''.join(f"Type  : {m} {k} '{c}'\nSlack : {s}\nTNS   : {t}\n\n" for m, k, c, s, t in rows)


def check_timing_report(cfg, mutate=None):
    ct = cfg['check_timing']
    all_checks = ['no_clock', 'multiple_clock', 'pos_neg_clock_domain', 'generated_clock', 'virtual_clock', 'no_input_delay',
                  'no_output_delay', 'partial_input_delay', 'partial_output_delay', 'io_min_max_delay_consistency',
                  'reference_pin', 'generated_io_delay', 'latency_override', 'partial_multicycle', 'multicycle_consistency',
                  'loops', 'latches', 'pll_cross_check', 'uncertainty', 'partial_min_max_delay',
                  'clock_assignments_on_output_ports', 'input_delay_assigned_to_clock']
    counts = {c: (ct[c]['count'] if c in ct and isinstance(ct[c], dict) else 0) for c in all_checks}
    details = {'No Clock': (['Port or Register', 'Reason'], [[s, ct['no_clock']['reason']] for s in ct['no_clock']['subjects']]),
               'Virtual Clock': (['Clock', 'Reason'], [['', ct['virtual_clock']['reason']]]),
               'No Input Delay': (['Port', 'Reason'], [[s, 'No input delay was set on input port.'] for s in ct['no_input_delay']['subjects']]),
               'No Output Delay': (['Port', 'Reason'], [[s, 'No output delay was set on output port. This port has clock assignments.'] for s in ct['no_output_delay']['subjects']]),
               'Partial Min-Max Delay': (['Assignment', 'Reason'], [[s, ct['partial_min_max_delay']['reason']] for s in ct['partial_min_max_delay']['subjects']])}
    if mutate:
        counts, details = mutate(counts, details)
    text = box('Summary', ['Check', 'Number of Issues Found'], [[c, n] for c, n in counts.items()])
    for title, (header, rows) in details.items():
        if rows:
            text += '\n' + box(title, header, rows)
    return text


def ucp_report(cfg, mutate=None):
    summary = [[p, 0, 0] for p in cfg['ucp']['summary_zero']]
    status = [[t, c, 'Generated' if t != 'MAX10_CLK1_50' else 'Base', 'Constrained'] for t, c in cfg['ucp']['constrained_targets'].items()]
    if mutate:
        summary, status = mutate(summary, status)
    return box('Unconstrained Paths Summary', ['Property', 'Setup', 'Hold'], summary) + '\n' + \
        box('Clock Status Summary', ['Target', 'Clock', 'Type', 'Status'], status)


def timing_block(check, slack, src, dst, launch, latch, summary_dst=None):
    kind = 'Setup' if check == 'setup' else check.capitalize()
    return (f'Report Timing: Found 1 {check} paths (0 violated).  Worst case slack is {slack} \n\nTcl Command:\n    report_timing\n\n'
            + box('Summary of Paths', ['Slack', 'From Node', 'To Node', 'Launch Clock', 'Latch Clock', 'Relationship', 'Clock Skew', 'Data Delay'],
                  [[slack, src, dst, launch, latch, '40.000', '0.000', '5.000']])
            + f'\nPath #1: {kind} slack is {slack} \n'
            + box('Path Summary', ['Property', 'Value'], [['From Node', src], ['To Node', summary_dst or dst], ['Launch Clock', launch], ['Latch Clock', latch], ['Slack', slack]]) + '\n')


def worst_block(check, n):
    rows = [[f'{10 + i}.000', f'reg{i}', f'reg{i + 1}', 'clk', 'clk', '80.000', '0.000', '1.000'] for i in range(n)]
    kind = 'Setup' if check == 'setup' else check.capitalize()
    return (f'Report Timing: Found {n} {check} paths (0 violated).  Worst case slack is 10.000 \n\n'
            + box('Summary of Paths', ['Slack', 'From Node', 'To Node', 'Launch Clock', 'Latch Clock', 'Relationship', 'Clock Skew', 'Data Delay'], rows)
            + f'\nPath #1: {kind} slack is 10.000 \n')


def applied_sdc(cfg, mutate_rows=None):
    """mutate_rows(title, rows) -> rows lets a test alter one table structurally."""
    sdc = cfg['sdc']
    g = sdc['generated_clock']
    def mbox(title, header, rows):
        return box(title, header, mutate_rows(title, rows) if mutate_rows else rows)
    text = mbox('Create Generated Clock', ['SDC Command', 'Name', 'Source', 'Duty Cycle', 'Edge List', 'Edge Shift', 'Multiply By', 'Divide By',
                                           'Offset', 'Phase', 'Master Clock', 'Invert', 'Targets'],
               [['create_generated_clock', g['name'], g['source'], '', g['edge_list'], g['edge_shift'], g['multiply_by'], g['divide_by'],
                 g['offset'], g['phase'], g['master'], g['invert'], f'[get_ports {{{g["targets"]}}}]']])
    header = ['SDC Command', 'Add Delay', 'Partition Boundary Port', 'Source Latency Included', 'Clock Fall', 'Flags', 'Clock Name',
              'Reference Pin', 'Delay', 'Ports', 'Location', 'Comments']
    for title, cmd, specs in (('Set Input Delay', 'set_input_delay', sdc['input_delays']), ('Set Output Delay', 'set_output_delay', sdc['output_delays'])):
        rows = []
        for spec in specs:
            for port in spec['ports']:
                for flag in ([''] if spec.get('single_row') else ['-max', '-min']):
                    rows.append([cmd, '-add_delay', '', '-source_latency_included' if spec.get('source_latency_included') else '',
                                 '-clock_fall' if spec.get('clock_fall') else '',
                                 flag, f'[get_clocks {spec["clock"]}]', '', spec[flag[1:] or 'max'], f'[get_ports {port}]', 'x.sdc:1', ''])
        text += '\n' + mbox(title, header, rows)
    unc = []
    for pair, value in sdc['uncertainty_pairs'].items():
        src, dst = pair.split('->')
        # A per-analysis value {"setup": s, "hold": h} is derived as separate -setup/-hold rows.
        per_analysis = [('-setup', value['setup']), ('-hold', value['hold'])] if isinstance(value, dict) else [('', value or '0.050')]
        for ff in ('-rise_from', '-fall_from'):
            for tf in ('-rise_to', '-fall_to'):
                for flag, amount in per_analysis:
                    unc.append(['set_clock_uncertainty', flag, ff, f'[get_clocks {{{src}}}]', tf, f'[get_clocks {{{dst}}}]', amount, 'Generated', ''])
    text += '\n' + mbox('Set Clock Uncertainty', ['SDC Command', 'Flags', 'From Flags', 'From', 'To Flags', 'To', 'Uncertainty', 'Source', 'Comments'], unc)
    fp = []
    if sdc['false_paths']['from_ports']:
        fp.append(['set_false_path', '[get_ports {' + ' '.join(sdc['false_paths']['from_ports']) + '}]', ''])
    if sdc['false_paths']['to_ports']:
        fp.append(['set_false_path', '', '[get_ports {' + ' '.join(sdc['false_paths']['to_ports']) + '}]'])
    fp += [['set_false_path', row['From'], row['To']] for row in sdc['false_paths'].get('register_rows', [])]
    if fp:
        text += '\n' + mbox('Set False Path', ['SDC Command', 'From', 'To'], fp)
    # Quartus 25.1 report_sdc vocabulary for register-to-register bounds: one
    # table per command, one row per exception.
    for title, cmd, key in (('Set Maximum Delay', 'set_max_delay', 'max_delays'),
                            ('Set Minimum Delay', 'set_min_delay', 'min_delays')):
        if sdc.get(key):
            text += '\n' + mbox(title, ['SDC Command', 'From Flags', 'From', 'Through', 'To Flags', 'To', 'Delay', 'Location', 'Comments'],
                                [[cmd, '-from', f'[get_registers {{{md["from"]}}}]', '', '-to', f'[get_registers {{{md["to"]}}}]',
                                  md['value'], 'n2l_de10_lite.sdc:1', ''] for md in sdc[key]])
    for group in sdc['clock_groups']:
        groups = ' '.join('{' + ' '.join(g) + '}' for g in group['groups'])
        text += '\n' + mbox('Set Clock Groups', ['SDC Command', 'Type', 'Groups'], [['set_clock_groups', '-asynchronous', groups]])
    return text


def with_generated(cfg, **fields):
    """A copy of the contract whose generated-clock row differs in `fields` (renders a wrong report)."""
    import copy
    other = copy.deepcopy(cfg)
    other['sdc']['generated_clock'].update(fields)
    return other


def clock_transfers_report(cfg, mutate=None):
    rows = [[t['from'], t['to'], 'false path' if t['status'] == 'false path' else '120', '0', '0', '0'] for t in cfg['clock_transfers']]
    if mutate:
        rows = mutate(rows)
    header = ['From Clock', 'To Clock', 'RR Paths', 'FR Paths', 'RF Paths', 'FF Paths']
    return box('Setup Transfers', header, rows) + '\n' + box('Hold Transfers', header, rows)


def cdc_names(cfg, chain):
    """Deterministic synthetic register names for a chain: same suffix on both
    sides (or the declared scalar stage pair). A bus selector `[*]` and a
    trailing `*` on a multi-bit chain become bit indices; any other glob is
    satisfied by the empty string."""
    def concrete(selector, bit):
        base = selector.lstrip('*')
        if '[*]' in base:
            return 'x|' + base.replace('[*]', f'[{bit}]').replace('*', '')
        if chain['bits'] == 1:
            return 'x|' + base.replace('*', '')
        return f"x|{base.rstrip('*').replace('*', '')}[{bit}]"
    return [(concrete(chain['from'], i), concrete(chain['to'], i)) for i in range(chain['bits'])]


def chain_clocks(chain):
    """A synchronizer chain declares one clock; a register crossing declares launch/latch."""
    return chain.get('launch', chain.get('clock')), chain.get('latch', chain.get('clock'))


def endpoints_list(cfg):
    lines = [f'COUNT clock all_clocks {len(cfg["clocks"])} EXPECTED {len(cfg["clocks"])}'] + [f'NODE clock all_clocks {c}' for c in cfg['clocks']]
    for kind in ('sdram_write', 'sdram_read', 'pixel_output'):
        ports = cfg['endpoints'][kind]['ports']
        lines.append(f'COUNT port {kind} {len(ports)} EXPECTED {len(ports)}')
        lines += [f'NODE port {kind} {{{p}}}' for p in ports]
    if cfg.get('frame_gray'):
        for label, base in (('frame_gray_source', 'd|frame_gray_q'), ('frame_gray_sampler', 'd|frame_gray_meta_q')):
            lines.append(f'COUNT register {label} 32 EXPECTED 32')
            lines += [f'NODE register {label} {{{base}[{b}]}}' for b in range(32)]
    for chain in cfg.get('cdc_chains') or []:
        names = cdc_names(cfg, chain)
        for label, index in ((f'cdc_{chain["label"]}_from', 0), (f'cdc_{chain["label"]}_to', 1)):
            lines.append(f'COUNT register {label} {len(names)} EXPECTED {len(names)}')
            lines += [f'NODE register {label} {{{n[index]}}}' for n in names]
    return '\n'.join(lines) + '\n'


def project_dir(copy, snapshot):
    """The working copy's project directory: where the staged QSF lives (cached: nested)."""
    return copy / Path(json.loads((snapshot / 'inputs.json').read_text())['qsf']).parent


def write_reports(cfg, out, overrides=None):
    """Render a complete passing report tree under <project dir>/output_files."""
    overrides = overrides or {}
    files = out / 'output_files'
    audit = files / 'audit'
    audit.mkdir(parents=True)
    write_generated(cfg, out)
    project = cfg['project']
    ep = cfg['endpoints']
    rendered = {f'{project}.fit.rpt': fit_report(cfg), f'{project}.map.rpt': map_report(cfg), f'{project}.sta.summary': sta_summary(cfg),
                f'{project}.flow.rpt': box('Flow Summary', ['Flow Status', 'Successful - synthetic'],
                                           [['Quartus Prime Version', '25.1std.0 Build 1129 synthetic'], ['Revision Name', project]]),
                'audit/corners.list': ''.join(f'{label} cond{i} {m} {t}\n' for i, (label, (m, t)) in enumerate(cfg['corners'].items())),
                'audit/collection_complete.txt': 'COLLECTION_COMPLETE_NOT_TIMING_ACCEPTANCE\n',
                'audit/endpoints.list': endpoints_list(cfg)}
    domain = ''
    for label in cfg['corners']:
        for check, key in (('setup', 'setup'), ('hold', 'hold'), ('recovery', 'recovery'), ('removal', 'removal')):
            clocks = cfg['sta_summary'][key]
            domain += f'{label} {check} DOMAIN_COUNT {len(clocks)}\n' + ''.join(f'{label} {check} {{{{{c}}} 10.000 0.000 0.000}}\n' for c in clocks)
        rendered[f'audit/clocks_{label}.rpt'] = clocks_report(cfg)
        rendered[f'audit/clock_transfers_{label}.rpt'] = clock_transfers_report(cfg)
        rendered[f'audit/check_timing_{label}.rpt'] = check_timing_report(cfg)
        rendered[f'audit/unconstrained_{label}.rpt'] = ucp_report(cfg)
        rendered[f'audit/ignored_{label}.rpt'] = '-------------------\n; SDC Assignments ;\n-------------------\nNo constraints were ignored.\n'
        rendered[f'audit/applied_sdc_{label}.rpt'] = applied_sdc(cfg)
        for check in ('setup', 'hold'):
            rendered[f'audit/sdram_write_{label}_{check}.rpt'] = ''.join(timing_block(check, '9.500', 'ctrl|reg', p, ep['sdram_write']['launch'], ep['sdram_write']['latch']) for p in ep['sdram_write']['ports'])
            rendered[f'audit/sdram_read_{label}_{check}.rpt'] = ''.join(timing_block(check, '9.500', p, 'ctrl|cap', ep['sdram_read']['launch'], ep['sdram_read']['latch']) for p in ep['sdram_read']['ports'])
            rendered[f'audit/pixel_output_{label}_{check}.rpt'] = ''.join(timing_block(check, '9.500', 'vga|reg', p, ep['pixel_output']['launch'], ep['pixel_output']['latch']) for p in ep['pixel_output']['ports'])
            rendered[f'audit/worst_{label}_{check}.rpt'] = worst_block(check, cfg['worst_paths'][check])
            if cfg.get('frame_gray'):
                fg = cfg['frame_gray']
                rendered[f'audit/frame_gray_{label}_{check}.rpt'] = ''.join(timing_block(check, '3.000', f'd|frame_gray_q[{b}]', f'd|frame_gray_meta_q[{b}]', fg['launch'], fg['latch']) for b in range(fg['bits']))
            for chain in cfg.get('cdc_chains') or []:
                rendered[f'audit/cdc_{chain["label"]}_{label}_{check}.rpt'] = ''.join(
                    timing_block(check, '2.000', src, dst, *chain_clocks(chain)) for src, dst in cdc_names(cfg, chain))
        for check in ('recovery', 'removal'):
            clocks = cfg['sta_summary'][check]
            rendered[f'audit/summary_{label}_{check}.rpt'] = (
                '-----------------\n; Report Timing ;\n-----------------\nNothing to report.\n' if not clocks else
                box(f'{check.capitalize()} Summary', ['Clock', 'Slack', 'End Point TNS'], [[c, '10.000', '0.000'] for c in clocks]))
            if cfg.get('reset_timing_paths'):
                rendered[f'audit/summary_{label}_{check}.rpt'] = reset_path_report(cfg, check=check)
                if 'group_report' in cfg['reset_timing_paths']:
                    rendered.update(reset_group_reports(cfg, label, check))
    rendered['audit/domain_summary.list'] = domain
    rendered.update(overrides)
    for name, text in rendered.items():
        (files / name).write_text(text, encoding='latin-1')
    return files


def report_hashes(files, generated=True):
    """What an owned run record lists: every output_files report and, keyed
    `db/altsyncram_<tag>.tdf`, every generated variant header the acceptance reads."""
    hashes = {p.relative_to(files).as_posix(): accept.sha256_file(p) for p in files.rglob('*') if p.is_file()}
    db = files.parent / 'db'
    if generated and db.is_dir():
        hashes.update({f'db/{p.name}': accept.sha256_file(p) for p in db.iterdir() if p.is_file()})
    return hashes


class FitAcceptTests(unittest.TestCase):
    def setUp(self):
        (ROOT / 'workdir').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'workdir')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        from test_n2l_quartus_staging import fake_quartus
        fake_quartus(self, self.root)

    def test_bad_recovery_does_not_hide_bad_removal(self):
        cfg = legacy_config()
        snapshot, digest = self._snapshot('cached')
        copy = self._working_copy(snapshot, 'cached')
        reports = write_reports(cfg, copy, {
            'audit/summary_slow_85_recovery.rpt': 'malformed recovery\n',
            'audit/summary_slow_85_removal.rpt': 'malformed removal\n'})
        verdict = accept.accept(reports, cfg, snapshot, digest, self._run_record(digest, reports))
        self.assertTrue(any('slow_85/recovery:' in f for f in verdict['failures']))
        self.assertTrue(any('slow_85/removal:' in f for f in verdict['failures']))

    # ---- structural facts of the two contracts
    def test_contracts_are_explicit_and_consistent(self):
        for profile, rows, m9k in (('cached', 33, 113),):
            cfg = legacy_config(profile)
            with self.subTest(profile=profile):
                self.assertEqual(len(cfg['rams']), rows)
                self.assertEqual(sum(e['m9ks'] for e in cfg['rams']), m9k)
                self.assertEqual(cfg['resources'], {'m9ks': m9k, 'ram_instances': rows, 'plls': 1, 'virtual_pins': 0})
                instances = [e['instance'] for e in cfg['rams']]
                self.assertEqual(len(set(instances)), rows, 'duplicate instance declaration')
                self.assertTrue(all((i.endswith('|altsyncram:u_ram') or '|altsyncram:' in i) and '*' not in i for i in instances))
                self.assertTrue(all(e['type'] in ('M9K', 'AUTO') for e in cfg['rams']))
                for e in cfg['rams']:
                    self.assertEqual(e['map_parameters']['RAM_BLOCK_TYPE'], e['type'])
                    self.assertEqual(e['map_parameters']['OUTDATA_REG_A'], 'UNREGISTERED')
                    if e['backend'] == 'n2a_sdp_ram_dc_intel':
                        self.assertEqual((e['map_parameters']['ADDRESS_REG_B'], e['map_parameters']['READ_DURING_WRITE_MODE_MIXED_PORTS']), ('CLOCK1', 'DONT_CARE'))
                    if e['backend'] == 'n2a_sdp_ram_intel':
                        self.assertEqual((e['map_parameters']['ADDRESS_REG_B'], e['map_parameters']['READ_DURING_WRITE_MODE_MIXED_PORTS']), ('CLOCK0', 'OLD_DATA'))
                    if e['backend'] == 'n2a_sync_ram_intel':
                        self.assertEqual((e['mode'], e['rdw']), ('Single Port', 'Old data'))
                self.assertEqual(len(cfg['endpoints']['sdram_write']['ports']), 38)
                self.assertEqual(len(cfg['endpoints']['sdram_read']['ports']), 16)
                self.assertEqual(len(cfg['endpoints']['pixel_output']['ports']), 14)
                per_corner = sum(len(cfg['sta_summary'][k]) for k in ('setup', 'hold', 'recovery', 'removal', 'minimum_pulse_width'))
                self.assertEqual(per_corner, cfg['sta_summary']['rows_per_corner'])
                self.assertEqual(per_corner * 3, cfg['sta_summary']['total_rows'])
                self.assertEqual(cfg['clocks'][cfg['clock_roles']['soc']]['period'], '80.000')
                self.assertEqual(cfg['clocks'][cfg['clock_roles']['sdram_pad']]['rise'], '40.000')
                self.assertEqual(cfg['clocks'][cfg['clock_roles']['pixel']]['period'], '40.000')
        synthetic, cached = synthetic_contract(), legacy_config('cached')
        self.assertEqual(cached['sta_summary']['total_rows'], 60)
        self.assertEqual(cached['sta_summary']['recovery'], [cached['clock_roles']['soc'], cached['clock_roles']['jtag']])
        # The synthetic contract adds recovery/removal on the pixel clock (an acceptor path the
        # single contract does not reach), one unattributed uncertainty and frame-Gray.
        self.assertEqual(synthetic['sta_summary']['total_rows'], 66)
        self.assertEqual(synthetic['sta_summary']['recovery'], cached['sta_summary']['recovery'] + [synthetic['clock_roles']['pixel']])
        self.assertEqual([k for k, v in synthetic['sdc']['uncertainty_pairs'].items() if v is None],
                         [f"{synthetic['clock_roles']['soc']}->{synthetic['clock_roles']['soc']}"])
        self.assertEqual(synthetic['frame_gray']['bits'], 32)
        self.assertEqual((synthetic['profile'], synthetic['project'], synthetic['top'], synthetic['rams']),
                         (cached['profile'], cached['project'], cached['top'], cached['rams']))
        # Only the single profile is loadable; its contract lives at cfg/fit_acceptance.json.
        self.assertFalse((ROOT / 'src/nand2linux/cfg/cached/fit_acceptance.json').exists())
        self.assertEqual(json.loads((ROOT / 'src/nand2linux/cfg/fit_acceptance.json').read_text())['profile'], 'cached')
        with self.assertRaisesRegex(ValueError, 'not supported'):
            legacy_config('retained')
        self.assertEqual(sorted(accept.CONFIGS), ['cached'])
        # Cached bus lanes are the held composition's single-port storage, never a dual-port shape.
        bus = [e for e in cached['rams'] if '.u_bus|' in e['instance']]
        self.assertEqual(len(bus), 8)
        self.assertTrue(all(e['mode'] == 'Single Port' and e['rdw'] == 'Old data' for e in bus))
        # Every declared instance chain names modules that exist in the profile closure.
        qsf = ROOT / 'src/nand2linux/fpga/n2l_de10_lite.qsf'
        ctext = ''.join((ROOT / s).read_text() for s in quartus._qsf_rows(qsf.read_text(), qsf.parent)[0])
        for e in cached['rams']:
            for module in re.findall(r'(\w+):', e['instance'].split('|altsyncram')[0]):
                self.assertIn(f'module {module}', ctext, module)

    # ---- parsers on synthetic text
    def test_parsers_read_synthetic_reports(self):
        cfg = synthetic_contract()
        fit = accept.parse_fit(fit_report(cfg))
        self.assertEqual((len(fit['rams']), fit['m9ks'][0], fit['plls'][0], fit['virtual_pins']), (33, 113, 1, 0))
        # The hierarchical resource table repeats `-- Register only` and has blank separators: legitimate.
        self.assertEqual(fit_report(cfg).count('-- Register only'), 2)
        with self.assertRaisesRegex(ValueError, 'duplicate Fitter Resource Usage Summary resource'):
            accept.parse_fit(fit_report(cfg, usage_rows=[['M9Ks', '48 / 182'], ['Virtual pins', '0'], ['PLLs', '1 / 4'], ['Total registers*', '1'], ['Total registers*', '2']]))
        params = accept.parse_map_parameters(map_report(cfg))
        self.assertEqual(len(params), 34)  # 33 RAM instances and the DMA-enabled top
        rom = next(e for e in cfg['rams'] if e['backend'] == 'n2a_rom_intel')
        bus = next(e for e in cfg['rams'] if e['backend'] == 'n2a_sync_ram_intel')
        self.assertEqual(params[rom['instance']]['OPERATION_MODE'], 'ROM')
        self.assertEqual(params[bus['instance']]['OPERATION_MODE'], 'SINGLE_PORT')
        self.assertEqual(len(accept.parse_sta_summary(sta_summary(cfg))), 66)
        ct = accept.parse_check_timing(check_timing_report(cfg))
        self.assertEqual(ct['counts']['no_clock'], 1)
        self.assertEqual(list(ct['details']['No Clock'][0].values())[0], cfg['check_timing']['no_clock']['subjects'][0])
        reports = accept.parse_timing_reports(timing_block('setup', '1.5', 'a', 'DRAM_DQ[3]', 'c0', 'sd') * 2)
        self.assertEqual([r['paths'][0]['To Node'] for r in reports], ['DRAM_DQ[3]', 'DRAM_DQ[3]'])
        self.assertEqual(accept.parse_timing_reports('Report Timing: Nothing to report.\n')[0]['found'], 0)
        counts, rows = accept.parse_domain_summary('slow_85 setup DOMAIN_COUNT 2\nslow_85 setup {{c0} 1.0 0.0 0.0}\nslow_85 recovery DOMAIN_COUNT 0\n')
        self.assertEqual(counts[('slow_85', 'recovery')], 0)
        self.assertEqual(len(rows[('slow_85', 'setup')]), 1)
        # Latin-1 degree byte and Windows CRLF line ends must not break decoding or parsing.
        path = self.root / 'deg.rpt'
        path.write_bytes(fit_report(cfg).replace('\n', '\r\n').encode('latin-1') + b' 85\xb0C\r\n')
        self.assertEqual(len(accept.parse_fit(accept.read_report(path))['rams']), 33)
        crlf = self.root / 'summary.rpt'
        crlf.write_bytes(b'-----------------\r\n; Report Timing ;\r\n-----------------\r\nNothing to report.\r\n')
        self.assertIsNone(accept.parse_summary_report(accept.read_report(crlf)))
        crlf.write_bytes(sta_summary(cfg).replace('\n', '\r\n').encode('latin-1'))
        self.assertEqual(len(accept.parse_sta_summary(accept.read_report(crlf))), 66)

    # ---- full acceptance: passing fixture then adversaries
    def _snapshot(self, profile=None):
        """A real staged snapshot of the single implementation for provenance; the synthetic
        contract shares its profile identity, project, top and ROM record, so one snapshot
        serves both contracts."""
        from test_n2l_quartus_staging import _cached_boot
        boot, _ = _cached_boot(self.root)
        staged = quartus.stage_cached(self.root / 'snap', quartus.validate_cached(boot))
        return self.root / 'snap', staged['manifest_sha256']

    @staticmethod
    def _baseline(cfg):
        """A complete, correct report tree is PASS unless the contract still carries an
        unattributed uncertainty value (retained pixel->SoC), which is BLOCKED by design."""
        return 'BLOCKED' if any(v is None for v in cfg['sdc']['uncertainty_pairs'].values()) else 'PASS'

    def _step(self, phase, cwd=None, **kw):
        argv = {'full_compile': ['/mnt/c/altera_lite/25.1std/quartus/bin64/quartus_sh.exe', '--flow', 'compile', 'n2l_de10_lite'],
                'timing_audit': ['/mnt/c/altera_lite/25.1std/quartus/bin64/quartus_sta.exe', '-t', 'audit.tcl']}[phase]
        start = 1789900000.0 if phase == 'full_compile' else 1789900200.0
        step = {'phase': phase, 'tool': Path(argv[0]).name[:-4], 'argv': argv, 'cwd': str(cwd or self.project), 'launcher_pid': 4242,
                'launcher_pgid': 4242, 'windows_pid': 9001, 'windows_start': '2026-09-20T10:00:00Z', 'start': start, 'end': start + 150.0,
                'exit_code': 0}
        step.update(kw)
        return step

    def _run_record(self, manifest_sha256, files=None, **overrides):
        record = {'snapshot_manifest_sha256': manifest_sha256, 'commit': 'a' * 40, 'quartus_version': '25.1std.0 Build 1129 synthetic',
                  'working_copy': str(self.root / 'copy'), 'qsf_diff': '', 'mutated_files': {},
                  'steps': [self._step('full_compile'), self._step('timing_audit')],
                  'reports': report_hashes(files) if files is not None else {}}
        record.update(overrides)
        return record

    def _working_copy(self, snapshot, profile=None):
        """A byte-identical copy of the snapshot (what a compile working copy must be);
        remembers its project directory, where the phases run and reports land."""
        import shutil
        copy = self.root / 'copy'
        shutil.copytree(snapshot, copy)
        self.project = project_dir(copy, snapshot)
        return self.project

    def test_full_acceptance_passes_and_reports_facts(self):
        for label, cfg in (('synthetic', synthetic_contract()), ('cached', legacy_config('cached'))):
            with self.subTest(contract=label), tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as tmp:
                self.root = Path(tmp)
                snapshot, digest = self._snapshot()
                copy = self._working_copy(snapshot)
                reports = write_reports(cfg, copy)
                verdict = accept.accept(reports, cfg, snapshot, digest, self._run_record(digest, reports))
                unattributed = [k for k, v in cfg['sdc']['uncertainty_pairs'].items() if v is None]
                if unattributed:
                    # An unattributed uncertainty value (synthetic pixel->SoC): a complete run is BLOCKED, never PASS.
                    self.assertEqual(label, 'synthetic')
                    self.assertEqual(verdict['status'], 'BLOCKED', verdict)
                    self.assertTrue(all('not yet attributed' in b for b in verdict['blocked']), verdict['blocked'])
                    self.assertEqual(verdict['failures'], [])
                else:
                    self.assertEqual(verdict['status'], 'PASS', verdict)
                self.assertGreater(verdict['facts']['reports_consumed'], 60)
                self.assertEqual(verdict['facts']['ram_rows'], cfg['resources']['ram_instances'])
                self.assertEqual(verdict['facts']['m9ks'], cfg['resources']['m9ks'])
                self.assertEqual(len(verdict['facts']['generated_altsyncram_files']), 11)
                for attribution in verdict['facts']['generated_altsyncram_files'].values():
                    self.assertIsInstance(attribution['backend'], str)

    def test_provenance_is_mandatory_and_strict(self):
        cfg = synthetic_contract()
        snapshot, digest = self._snapshot()
        copy = self._working_copy(snapshot)
        reports = write_reports(cfg, copy)
        good = self._run_record(digest, reports)
        self.assertEqual(accept.accept(reports, cfg, snapshot, digest, good)['status'], self._baseline(cfg))
        self.assertEqual(accept.accept(reports, cfg)['status'], 'BLOCKED')
        wrong = accept.accept(reports, cfg, snapshot, '0' * 64, dict(good, snapshot_manifest_sha256='0' * 64))
        self.assertEqual(wrong['status'], 'FAIL')
        self.assertTrue(any('snapshot verification' in f for f in wrong['failures']))
        steps = good['steps']
        cases = (
            ('record bound to another snapshot', dict(good, snapshot_manifest_sha256='1' * 64), 'FAIL', 'different snapshot manifest'),
            ('commit not a SHA', dict(good, commit='not-a-commit'), 'FAIL', 'not a full git SHA'),
            ('quartus version differs from the fit report', dict(good, quartus_version='wrong-version'), 'FAIL', 'quartus_version'),
            ('working copy nonexistent', dict(good, working_copy='/nonexistent'), 'FAIL', 'not an existing absolute directory'),
            ('missing timing_audit phase', dict(good, steps=steps[:1]), 'BLOCKED', 'no timing_audit phase'),
            ('missing full_compile phase', dict(good, steps=steps[1:]), 'BLOCKED', 'no full_compile phase'),
            ('compile exit nonzero', dict(good, steps=[dict(s, exit_code=1) if s['phase'] == 'full_compile' else s for s in steps]), 'FAIL', 'exit code 1'),
            ('empty argv', dict(good, steps=[dict(s, argv=[]) for s in steps]), 'BLOCKED', 'not a complete owned phase record'),
            ('argv names another tool', dict(good, steps=[dict(s, argv=['C:/x/quartus_fit.exe', '--flow', 'compile', 'n2l_de10_lite']) if s['phase'] == 'full_compile' else s for s in steps]), 'BLOCKED', 'not a complete owned'),
            ('compile of another project', dict(good, steps=[dict(s, argv=s['argv'][:3] + ['other_project']) if s['phase'] == 'full_compile' else s for s in steps]), 'BLOCKED', 'not a complete owned'),
            ('audit with another script', dict(good, steps=[dict(s, argv=s['argv'][:2] + ['other.tcl']) if s['phase'] == 'timing_audit' else s for s in steps]), 'BLOCKED', 'not a complete owned'),
            ('per-tool fictional map step', dict(good, steps=steps + [dict(steps[0], phase='map', tool='quartus_map')]), 'BLOCKED', 'not a complete owned'),
            ('windows pid missing', dict(good, steps=[{k: v for k, v in s.items() if k != 'windows_pid'} for s in steps]), 'BLOCKED', 'not a complete owned'),
            ('windows start blank', dict(good, steps=[dict(s, windows_start='') for s in steps]), 'BLOCKED', 'not a complete owned'),
            ('launcher pid -1', dict(good, steps=[dict(s, launcher_pid=-1) for s in steps]), 'BLOCKED', 'not a complete owned'),
            ('start not a time', dict(good, steps=[dict(s, start='not-a-time') for s in steps]), 'BLOCKED', 'not a complete owned'),
            ('end before start', dict(good, steps=[dict(s, end=1.0) for s in steps]), 'BLOCKED', 'not a complete owned'),
            ('audit started before compile ended', dict(good, steps=[steps[0], dict(steps[1], start=steps[0]['start'] + 1, end=steps[0]['end'] + 1)]), 'FAIL', 'started before the full compile ended'),
            ('duplicated compile phase (rerun)', dict(good, steps=steps + [self._step('full_compile')]), 'FAIL', 'two full_compile phases'),
            ('QSF mutated by the compile', dict(good, qsf_diff='+set_global_assignment -name LAST_QUARTUS_VERSION x'), 'BLOCKED', 'mutated the staged QSF'),
            ('record lacks commit', {k: v for k, v in good.items() if k != 'commit'}, 'BLOCKED', 'lacks commit'),
            ('record lacks reports', {k: v for k, v in good.items() if k != 'reports'}, 'BLOCKED', 'lacks reports'),
            ('report hash stale', dict(good, reports={**good['reports'], f'{cfg["project"]}.fit.rpt': '0' * 64}), 'FAIL', 'differs from the run record hash'),
            ('report unlisted', dict(good, reports={k: v for k, v in good['reports'].items() if not k.startswith('audit/worst')}), 'BLOCKED', 'not in the run record'),
        )
        # A failed flow parent is visible in the flow report even when the record claims exit 0.
        flow = reports / f'{cfg["project"]}.flow.rpt'
        saved = flow.read_bytes()
        flow.write_text(box('Flow Summary', ['Flow Status', 'Flow Failed - synthetic'], [['Quartus Prime Version', '25.1std.0 Build 1129 synthetic']]), encoding='latin-1')
        verdict = accept.accept(reports, cfg, snapshot, digest, self._run_record(digest, reports))
        self.assertTrue(any('flow status' in f for f in verdict['failures']), verdict['failures'][:3])
        flow.write_bytes(saved)
        for name, record, status, needle in cases:
            with self.subTest(case=name):
                verdict = accept.accept(reports, cfg, snapshot, digest, record)
                self.assertEqual(verdict['status'], status, (name, verdict['failures'][:3], verdict['blocked'][:3]))
                self.assertTrue(any(needle in m for m in verdict['failures'] + verdict['blocked']), (name, verdict))
        # Working copy identity: a snapshot file that differs without a mutation record fails; a recorded
        # mutation is BLOCKED for review; a false mutation claim fails.
        sdc = next(p for p in copy.rglob('*.sdc'))
        original = sdc.read_bytes()
        sdc.write_bytes(original + b'# appended\n')
        verdict = accept.accept(reports, cfg, snapshot, digest, good)
        self.assertEqual(verdict['status'], 'FAIL')
        self.assertTrue(any('without an exact mutation record' in f for f in verdict['failures']))
        rel = sdc.relative_to(self.root / 'copy').as_posix()   # snapshot-relative path (the QSF directory is nested)
        recorded = dict(good, mutated_files={rel: {'before': accept.sha256_file(snapshot / rel), 'after': accept.sha256_file(sdc)}})
        verdict = accept.accept(reports, cfg, snapshot, digest, recorded)
        self.assertEqual(verdict['status'], 'BLOCKED', verdict)
        self.assertTrue(any('recorded); review' in b for b in verdict['blocked']))
        sdc.write_bytes(original)
        verdict = accept.accept(reports, cfg, snapshot, digest, recorded)
        self.assertTrue(any('claims' in f and 'mutated but it equals' in f for f in verdict['failures']))
        # ROM MIF bytes: the exact staged path under the working copy must match the staged hash.
        mif = copy / 'n2l_boot_rom.mif'
        self.assertTrue(mif.is_file())
        mif.write_bytes(b'corrupt')
        verdict = accept.accept(reports, cfg, snapshot, digest, good)
        self.assertTrue(any('mif_sha256' in f for f in verdict['failures']))
        mif.unlink()
        (copy / 'elsewhere').mkdir()
        (copy / 'elsewhere/n2l_boot_rom.mif').write_bytes((snapshot / 'src/nand2linux/fpga/n2l_boot_rom.mif').read_bytes())
        verdict = accept.accept(reports, cfg, snapshot, digest, good)
        self.assertTrue(any('n2l_boot_rom.mif is missing' in f for f in verdict['failures']), verdict['failures'][:5])

    def test_full_directory_false_accept_mutations(self):
        """Five full-directory false-accept mutations plus the related bindings: each
        mutation must change bytes and must not PASS."""
        import shutil
        cfg = legacy_config('cached')
        snapshot, digest = self._snapshot('cached')
        proj = self._working_copy(snapshot, 'cached')
        reports = write_reports(cfg, proj)
        base = {p: p.read_bytes() for p in reports.rglob('*') if p.is_file()}
        self.assertEqual(accept.accept(reports, cfg, snapshot, digest, self._run_record(digest, reports))['status'], 'PASS')

        def restore():
            for p, b in base.items():
                p.write_bytes(b)

        def uncertainty_flags(flag):
            for label in cfg['corners']:
                (reports / f'audit/applied_sdc_{label}.rpt').write_text(applied_sdc(cfg, lambda title, rows: [[r[0], flag, *r[2:]] for r in rows] if title == 'Set Clock Uncertainty' else rows), encoding='latin-1')

        def swapped_cdc():
            for p in [reports / 'audit/endpoints.list', *reports.glob('audit/cdc_*.rpt')]:
                text = p.read_text(encoding='latin-1')
                for i, chain in enumerate(cfg['cdc_chains']):
                    for src, dst in cdc_names(cfg, chain):
                        text = text.replace(src, f'unrelated_source_{i}' + accept._suffix(src)).replace(dst, f'unrelated_dest_{i}' + accept._suffix(dst))
                p.write_text(text, encoding='latin-1')

        fit = reports / f'{cfg["project"]}.fit.rpt'
        flow = reports / f'{cfg["project"]}.flow.rpt'
        cases = {
            '1 uncertainty rows setup-only (no hold coverage)': (lambda: uncertainty_flags('-setup'), 'FAIL', 'lacks hold coverage'),
            '1 uncertainty rows hold-only': (lambda: uncertainty_flags('-hold'), 'FAIL', 'lacks setup coverage'),
            '1 uncertainty unknown flag': (lambda: uncertainty_flags('-recovery'), 'FAIL', 'unknown flags'),
            '4 wrong fitter device': (lambda: fit.write_text(fit.read_text(encoding='latin-1').replace('10M50DAF484C7G', '10M50DAF484C6GES'), encoding='latin-1'), 'FAIL', 'fitted device'),
            '4 fitter device missing': (lambda: fit.write_text(fit.read_text(encoding='latin-1').replace('; Device ', '; Devise ', 1), encoding='latin-1'), 'FAIL', 'fitted device'),
            '5 conflicting duplicate Flow Summary': (lambda: flow.write_text(flow.read_text(encoding='latin-1') + '\n' + box('Flow Summary', ['Flow Status', 'Failed - conflicting duplicate'], [['Quartus Prime Version', '25.1std.0 Build 1129 synthetic']]), encoding='latin-1'), 'FAIL', 'exactly one table titled'),
            '5 duplicate Flow Summary key': (lambda: flow.write_text(box('Flow Summary', ['Flow Status', 'Successful - synthetic'], [['Quartus Prime Version', '25.1std.0 Build 1129 synthetic'], ['Flow Status', 'Failed']]), encoding='latin-1'), 'FAIL', 'duplicate Flow Summary entry'),
            '5 duplicate Fitter Summary table': (lambda: fit.write_text(fit.read_text(encoding='latin-1') + '\n' + box('Fitter Summary', ['Fitter Status', 'Failed - duplicate'], [['Device', '10M50DAF484C7G']]), encoding='latin-1'), 'FAIL', 'exactly one table titled'),
            '3 self-consistent unrelated CDC inventory and paths': (swapped_cdc, 'FAIL', 'outside the selector'),
        }
        for name, (mutate, status, needle) in cases.items():
            with self.subTest(case=name):
                restore()
                mutate()
                self.assertNotEqual({p: p.read_bytes() for p in reports.rglob('*') if p.is_file()}, base, f'{name}: mutation changed nothing')
                verdict = accept.accept(reports, cfg, snapshot, digest, self._run_record(digest, reports))
                self.assertEqual(verdict['status'], status, (name, verdict['failures'][:4], verdict['blocked'][:4]))
                self.assertTrue(any(needle in m for m in verdict['failures'] + verdict['blocked']), (name, verdict['failures'][:6]))
        restore()
        # 2: a pristine second copy that never produced reports cannot vouch for this report tree.
        clean = self.root / 'never_compiled'
        shutil.copytree(snapshot, clean)
        good = self._run_record(digest, reports)
        verdict = accept.accept(reports, cfg, snapshot, digest, dict(good, working_copy=str(clean)))
        self.assertEqual(verdict['status'], 'FAIL', verdict)
        self.assertTrue(any('is not' in f and 'output_files of the recorded working copy' in f for f in verdict['failures']), verdict['failures'][:4])
        # 2: reports offered through a symlink to the real project output are refused.
        link = self.root / 'linked_reports'
        link.symlink_to(reports)
        verdict = accept.accept(link, cfg, snapshot, digest, good)
        self.assertTrue(any('output_files of the recorded working copy' in f for f in verdict['failures']), verdict['failures'][:4])
        # 2: the nested audit directory moved outside the working copy and symlinked back, bytes and
        # hashes unchanged, must fail; so must a single report file replaced by a symlink to identical bytes.
        moved = self.root / 'audit_outside'
        shutil.move(str(reports / 'audit'), str(moved))
        (reports / 'audit').symlink_to(moved)
        verdict = accept.accept(reports, cfg, snapshot, digest, good)
        self.assertEqual(verdict['status'], 'FAIL', verdict['blocked'][:3])
        self.assertTrue(any('symlink component (audit)' in f for f in verdict['failures']), verdict['failures'][:4])
        (reports / 'audit').unlink()
        shutil.move(str(moved), str(reports / 'audit'))
        target = reports / 'audit/clocks_slow_85.rpt'
        aside = self.root / 'clocks_outside.rpt'
        shutil.move(str(target), str(aside))
        target.symlink_to(aside)
        verdict = accept.accept(reports, cfg, snapshot, digest, good)
        self.assertTrue(any('symlink component (audit/clocks_slow_85.rpt)' in f for f in verdict['failures']), verdict['failures'][:4])
        target.unlink()
        shutil.move(str(aside), str(target))
        # A symlinked sta.summary must be a structured FAIL, never an uncaught exception.
        summary = reports / f'{cfg["project"]}.sta.summary'
        aside = self.root / 'sta_outside.summary'
        shutil.move(str(summary), str(aside))
        summary.symlink_to(aside)
        verdict = accept.accept(reports, cfg, snapshot, digest, good)
        self.assertEqual(verdict['status'], 'FAIL')
        self.assertTrue(any(f.startswith('sta.summary: ') and 'symlink component' in f for f in verdict['failures']), verdict['failures'][:4])
        summary.unlink()
        shutil.move(str(aside), str(summary))
        self.assertEqual(accept.accept(reports, cfg, snapshot, digest, good)['status'], 'PASS')
        # 2: phases must have run in the recorded project directory (cached: the nested QSF directory).
        for phase in ('full_compile', 'timing_audit'):
            with self.subTest(phase=phase):
                record = dict(good, steps=[dict(s, cwd=str(self.root / 'copy')) if s['phase'] == phase else s for s in good['steps']])
                verdict = accept.accept(reports, cfg, snapshot, digest, record)
                self.assertTrue(any(f'phase {phase} cwd' in f for f in verdict['failures']), verdict['failures'][:4])
        record = dict(good, steps=[{k: v for k, v in s.items() if k != 'cwd'} for s in good['steps']])
        verdict = accept.accept(reports, cfg, snapshot, digest, record)
        self.assertTrue(any('cwd' in f for f in verdict['failures']), verdict['failures'][:4])
        # 4: the staged QSF's DEVICE must equal the pinned device (a tampered snapshot fails verification first;
        # a contract with another device fails against the verified QSF).
        other = dict(cfg, device='10M50DAF484C6GES')
        verdict = accept.accept(reports, other, snapshot, digest, good)
        self.assertTrue(any('staged QSF DEVICE' in f for f in verdict['failures']), verdict['failures'][:4])
        self.assertEqual(accept.accept(reports, cfg, snapshot, digest, good)['status'], 'PASS')
        self.assertEqual(cfg['device'], '10M50DAF484C7G')

    def test_map_parameter_forms_typed_and_legacy_both_accept(self):
        cfg = legacy_config('cached')
        snapshot, digest = self._snapshot('cached')
        copy = self._working_copy(snapshot, 'cached')
        base = write_reports(cfg, copy)
        project = cfg['project']
        for label, text in (('typed 32-bit binary (Quartus 25.1)', map_report(cfg)), ('legacy decimal Untyped', map_report(cfg, typed=False))):
            with self.subTest(form=label):
                (base / f'{project}.map.rpt').write_text(text, encoding='latin-1')
                verdict = accept.accept(base, cfg, snapshot, digest, self._run_record(digest, base))
                self.assertEqual(verdict['status'], 'PASS', (label, verdict['failures'][:3], verdict['blocked'][:3]))
        parsed = accept.parse_map_parameters(map_report(cfg))
        way = next(e for e in cfg['rams'] if 'u_rv_cache_array_data' in e['instance'] and 'u_rv_icache' in e['instance'])
        self.assertEqual(parsed[way['instance']]['WIDTH_A'], way['map_parameters']['WIDTH_A'])
        self.assertEqual(parsed[way['instance']]['DEVICE_FAMILY'], 'MAX 10')
        self.assertNotIn('LPM_TYPE', parsed[way['instance']])
        with self.assertRaises(ValueError):
            accept.parse_map_parameters(map_report(cfg).replace('00000000000000000000000010000000', '0000000000000000000000001000000x', 1))

    def test_generated_header_evidence(self):
        """LPM_TYPE and POWER_UP_UNINITIALIZED come only from the generated
        variant header, hash-bound through the run record; nothing is defaulted."""
        cfg = legacy_config('cached')
        snapshot, digest = self._snapshot('cached')
        copy = self._working_copy(snapshot, 'cached')
        base = write_reports(cfg, copy)
        way = next(e for e in cfg['rams'] if 'u_rv_cache_array_data' in e['instance'] and 'u_rv_icache' in e['instance'])
        def run(record=None):
            return accept.accept(base, cfg, snapshot, digest, record or self._run_record(digest, base))
        self.assertEqual(run()['status'], 'PASS')
        cases = {
            'header says POWER_UP_UNINITIALIZED TRUE': (lambda: write_generated(cfg, copy, mutate=lambda e, p: {**p, 'POWER_UP_UNINITIALIZED': 'TRUE'} if e is way else p), 'FAIL', "POWER_UP_UNINITIALIZED='TRUE'"),
            'header lacks POWER_UP_UNINITIALIZED': (lambda: write_generated(cfg, copy, mutate=lambda e, p: {k: v for k, v in p.items() if k != 'POWER_UP_UNINITIALIZED'} if e is way else p), 'FAIL', 'POWER_UP_UNINITIALIZED=None'),
            'header WIDTH_A disagrees with the map': (lambda: write_generated(cfg, copy, mutate=lambda e, p: {**p, 'WIDTH_A': '64'} if e is way else p), 'FAIL', 'differs from the map report'),
            'header DEVICE_FAMILY disagrees with the map': (lambda: write_generated(cfg, copy, mutate=lambda e, p: {**p, 'INTENDED_DEVICE_FAMILY': 'Cyclone V'} if e is way else p), 'FAIL', 'differs from the map report'),
            'header is another megafunction': (lambda: write_generated(cfg, copy, kind='lpm_ram_dq'), 'FAIL', "LPM_TYPE=None"),
            'header file missing': (lambda: (copy / 'db' / f'altsyncram_{DEFAULT_TAG(way)}.tdf').unlink(), 'FAIL', 'not a regular file'),
            'header repeats a key with the same value': (lambda: header_text(way, lambda h: h.replace(' WIDTH_A=', ' WIDTH_A=128 WIDTH_A=', 1)), 'FAIL', 'repeats parameter WIDTH_A'),
            'header repeats a key contradictorily': (lambda: header_text(way, lambda h: h.replace(' POWER_UP_UNINITIALIZED="FALSE"', ' POWER_UP_UNINITIALIZED="FALSE" POWER_UP_UNINITIALIZED="TRUE"', 1)), 'FAIL', 'repeats parameter POWER_UP_UNINITIALIZED'),
            'header malformed token (KEY= without value)': (lambda: header_text(way, lambda h: h.replace(' WIDTH_A=', ' WIDTH_A= WIDTHX=', 1)), 'FAIL', 'malformed token'),
            'header unbalanced quote': (lambda: header_text(way, lambda h: h.replace('DEVICE_FAMILY="MAX 10"', 'DEVICE_FAMILY="MAX 10', 1)), 'FAIL', 'unbalanced quote'),
            'header repeats a key in another case': (lambda: header_text(way, lambda h: h.replace(' WIDTH_A=', ' width_a=64 WIDTH_A=', 1)), 'FAIL', 'repeats parameter WIDTH_A'),
            'header RDW mixed ports DONT_CARE vs map OLD_DATA (sdp lane)': (lambda: write_generated(cfg, copy, mutate=lambda e, p: {**p, 'READ_DURING_WRITE_MODE_MIXED_PORTS': 'DONT_CARE'} if e is way else p), 'FAIL', "READ_DURING_WRITE_MODE_MIXED_PORTS='DONT_CARE' differs from the map report"),
            'header port-B address clock CLOCK1 vs map CLOCK0 (sdp lane)': (lambda: write_generated(cfg, copy, mutate=lambda e, p: {**p, 'ADDRESS_REG_B': 'CLOCK1'} if e is way else p), 'FAIL', "ADDRESS_REG_B='CLOCK1' differs from the map report"),
            'header registered output vs map unregistered': (lambda: write_generated(cfg, copy, mutate=lambda e, p: {**p, 'OUTDATA_REG_A': 'CLOCK0'} if e is way else p), 'FAIL', "OUTDATA_REG_A='CLOCK0' differs from the map report"),
            'header clock enable NORMAL vs map BYPASS': (lambda: write_generated(cfg, copy, mutate=lambda e, p: {**p, 'CLOCK_ENABLE_INPUT_A': 'NORMAL'} if e is way else p), 'FAIL', "CLOCK_ENABLE_INPUT_A='NORMAL' differs from the map report"),
            'header lower-case read_during_write_mode_port_a contradicts the contract (bus lane)': (lambda: write_generated(cfg, copy, mutate=lambda e, p: {**p, 'READ_DURING_WRITE_MODE_PORT_A': 'NEW_DATA_NO_NBE_READ'} if e is bus else p), 'FAIL', "READ_DURING_WRITE_MODE_PORT_A='NEW_DATA_NO_NBE_READ' differs from the map report"),
        }
        bus = next(e for e in cfg['rams'] if '.u_bus|' in e['instance'])
        def header_text(e, fn):
            path = copy / 'db' / f'altsyncram_{DEFAULT_TAG(e)}.tdf'
            path.write_text(fn(path.read_text()))
        for name, (mutate, status, needle) in cases.items():
            with self.subTest(case=name):
                write_generated(cfg, copy)
                mutate()
                verdict = run(self._run_record(digest, base))
                self.assertEqual(verdict['status'], status, (name, verdict['failures'][:3], verdict['blocked'][:3]))
                self.assertTrue(any(needle in m for m in verdict['failures'] + verdict['blocked']), (name, verdict['failures'][:3]))
        # explicit map rows (legacy form) must not be contradicted by the generated header
        (base / f'{cfg["project"]}.map.rpt').write_text(map_report(cfg, typed=False), encoding='latin-1')
        write_generated(cfg, copy)
        self.assertEqual(run()['status'], 'PASS')
        # legacy map with INTENDED_DEVICE_FAMILY only: a header family conflict must fail
        write_generated(cfg, copy, mutate=lambda e, p: {**p, 'INTENDED_DEVICE_FAMILY': 'Cyclone V'} if e is way else p)
        verdict = run(); self.assertEqual(verdict['status'], 'FAIL')
        self.assertTrue(any("DEVICE_FAMILY='Cyclone V' differs from the map report INTENDED_DEVICE_FAMILY='MAX 10'" in f for f in verdict['failures']), verdict['failures'][:3])
        # a map stating both aliases with different values is a conflict even when one equals the contract
        write_generated(cfg, copy)
        (base / f'{cfg["project"]}.map.rpt').write_text(map_report(cfg, typed=False, mutate=lambda e, p: {**p, 'DEVICE_FAMILY': 'Cyclone V'} if e is way else p), encoding='latin-1')
        verdict = run(); self.assertEqual(verdict['status'], 'FAIL')
        self.assertTrue(any('conflicting device families' in f for f in verdict['failures']), verdict['failures'][:3])
        (base / f'{cfg["project"]}.map.rpt').write_text(map_report(cfg, typed=False), encoding='latin-1')
        write_generated(cfg, copy, mutate=lambda e, p: {**p, 'POWER_UP_UNINITIALIZED': 'TRUE'} if e is way else p)
        verdict = run(); self.assertEqual(verdict['status'], 'FAIL'); self.assertTrue(any("POWER_UP_UNINITIALIZED='TRUE' differs from the map report" in f for f in verdict['failures']), verdict['failures'][:3])
        write_generated(cfg, copy, kind='lpm_ram_dq')
        verdict = run(); self.assertEqual(verdict['status'], 'FAIL'); self.assertTrue(any("is a 'lpm_ram_dq' megafunction" in f for f in verdict['failures']), verdict['failures'][:3])
        (base / f'{cfg["project"]}.map.rpt').write_text(map_report(cfg), encoding='latin-1')
        write_generated(cfg, copy)
        # the header was read: a run record without the db/ hashes is BLOCKED, a tampered hash FAILs
        without = self._run_record(digest, base); without['reports'] = report_hashes(base, generated=False)
        verdict = run(without)
        self.assertEqual(verdict['status'], 'BLOCKED', verdict['blocked'][:3])
        self.assertTrue(any('db/altsyncram_' in b and 'not in the run record' in b for b in verdict['blocked']))
        tampered = self._run_record(digest, base); tampered['reports'][f'db/altsyncram_{DEFAULT_TAG(way)}.tdf'] = '0' * 64
        self.assertEqual(run(tampered)['status'], 'FAIL')
        kind, header = accept.parse_generated_header('--altsyncram DEVICE_FAMILY="MAX 10" NUMWORDS_A=256 POWER_UP_UNINITIALIZED="FALSE" WIDTH_A=128 address_a clock0 q_a\n')
        self.assertEqual((kind, header['DEVICE_FAMILY'], header['NUMWORDS_A'], header['POWER_UP_UNINITIALIZED']), ('altsyncram', 'MAX 10', '256', 'FALSE'))
        for bad in ('SUBDESIGN x\n', '-- \n', '--altsyncram A=1 A=1\n', '--altsyncram A=1 A=2\n', '--altsyncram A= \n', '--altsyncram B="x\n', '--altsyncram 9x=1\n'):
            with self.subTest(header=bad), self.assertRaises(ValueError):
                accept.parse_generated_header(bad)
        kind, header = accept.parse_generated_header('--altsyncram X="a b" Y=2 address_a[3] q_a\n')
        self.assertEqual((kind, header), ('altsyncram', {'X': 'a b', 'Y': '2'}))

    def test_mapping_adversaries(self):
        cfg = legacy_config('cached')
        snapshot, digest = self._snapshot('cached')
        copy = self._working_copy(snapshot, 'cached')
        base = write_reports(cfg, copy)
        project = cfg['project']
        record_for = lambda: self._run_record(digest, base)
        good_fit = (base / f'{project}.fit.rpt').read_text(encoding='latin-1')
        good_map = (base / f'{project}.map.rpt').read_text(encoding='latin-1')
        bus = next(e for e in cfg['rams'] if '.u_bus|' in e['instance'])
        way = next(e for e in cfg['rams'] if 'u_rv_cache_array_data' in e['instance'] and 'u_rv_icache' in e['instance'])
        def rows_mut(fn):
            return fit_report(cfg, mutate_rows=fn)
        def bus_row(rows):
            return next(r for r in rows if r[0].startswith(bus['instance']))
        cases = {
            'bus lane fitted as Simple Dual Port / Dont care': (rows_mut(lambda rows: [([r[0], r[1], 'Simple Dual Port', r[3], r[4], r[5], 1024, 8] + r[8:22] + ["Don't care", 'New data with NBE Read'] + r[24:]) if r is bus_row(rows) else r for r in rows]), good_map, 'FAIL', 'Mode is'),
            'type AUTO instead of explicit M9K': (rows_mut(lambda rows: [[r[0], 'AUTO'] + r[2:] for r in rows]), good_map, 'FAIL', 'Type is'),
            'dual clock on the single-clock cache way': (rows_mut(lambda rows: [([r[0], r[1], r[2], 'Dual Clocks'] + r[4:]) if r[0].startswith(way['instance']) else r for r in rows]), good_map, 'FAIL', 'Clock Mode'),
            'depth changed': (rows_mut(lambda rows: [([r[0], r[1], r[2], r[3], 128] + r[5:]) if r[0].startswith(way['instance']) else r for r in rows]), good_map, 'FAIL', 'Port A Depth'),
            'M9K per row changed': (rows_mut(lambda rows: [(r[:18] + [8] + r[19:]) if r[0].startswith(way['instance']) else r for r in rows]), good_map, 'FAIL', 'M9Ks is'),
            'row missing': (rows_mut(lambda rows: [r for r in rows if not r[0].startswith(way['instance'])]), good_map, 'FAIL', 'not fitted'),
            'row duplicated': (rows_mut(lambda rows: rows + [next(r for r in rows if r[0].startswith(way['instance']))]), good_map, 'FAIL', 'duplicated'),
            'extra undeclared array': (rows_mut(lambda rows: rows + [['n2l_soc:u_n2l_soc|n2l_x:u_x|altsyncram:u_ram|altsyncram_zzz1:auto_generated|ALTSYNCRAM'] + rows[0][1:]]), good_map, 'FAIL', 'no exact declaration'),
            'leading hierarchy omitted': (rows_mut(lambda rows: [([r[0].replace('n2l_soc:u_n2l_soc|', '', 1)] + r[1:]) if r[0].startswith(way['instance']) else r for r in rows]), good_map, 'FAIL', 'no exact declaration'),
            'port B input registers not registered': (rows_mut(lambda rows: [(r[:10] + ['no'] + r[11:]) if r[0].startswith(way['instance']) else r for r in rows]), good_map, 'FAIL', 'Port B Input Registers'),
            'ROM without MIF': (rows_mut(lambda rows: [(r[:19] + ['None'] + r[20:]) if r[2] == 'ROM' else r for r in rows]), good_map, 'BLOCKED', 'not the staged'),
            'RAM with a MIF': (rows_mut(lambda rows: [(r[:19] + ['x.mif'] + r[20:]) if r[0].startswith(way['instance']) else r for r in rows]), good_map, 'FAIL', 'must have none'),
            'map: dc lane parameterised CLOCK0': (good_fit, map_report(cfg, mutate=lambda e, p: {**p, 'ADDRESS_REG_B': 'CLOCK0'} if e['backend'] == 'n2a_sdp_ram_dc_intel' else p), 'FAIL', 'ADDRESS_REG_B'),
            'map: sdp lane DONT_CARE': (good_fit, map_report(cfg, mutate=lambda e, p: {**p, 'READ_DURING_WRITE_MODE_MIXED_PORTS': 'DONT_CARE'} if e['backend'] == 'n2a_sdp_ram_intel' else p), 'FAIL', 'READ_DURING_WRITE_MODE_MIXED_PORTS'),
            'map: registered output': (good_fit, map_report(cfg, mutate=lambda e, p: {**p, 'OUTDATA_REG_A': 'CLOCK0'}), 'FAIL', 'OUTDATA_REG_A'),
            'map: clock enable not bypassed': (good_fit, map_report(cfg, mutate=lambda e, p: {**p, 'CLOCK_ENABLE_INPUT_A': 'NORMAL'}), 'FAIL', 'CLOCK_ENABLE_INPUT_A'),
            'map: ROM layout changed': (good_fit, map_report(cfg, mutate=lambda e, p: {**p, 'INIT_FILE_LAYOUT': 'PORT_B'} if e['backend'] == 'n2a_rom_intel' else p), 'FAIL', 'INIT_FILE_LAYOUT'),
            'map: ROM init is not a mif': (good_fit, map_report(cfg, mutate=lambda e, p: {**p, 'INIT_FILE': 'UNUSED'} if e['backend'] == 'n2a_rom_intel' else p), 'FAIL', 'not a .mif'),
            'map: ROM init names another mif': (good_fit, map_report(cfg, mutate=lambda e, p: {**p, 'INIT_FILE': 'other.mif'} if e['backend'] == 'n2a_rom_intel' else p), 'FAIL', 'is not the staged'),
            'malformed RAM row (cell count)': (good_fit.replace('; M9K_X1_Y1 ;', '; M9K_X1_Y1 ; extra ;', 1), good_map, 'FAIL', 'malformed row'),
            'duplicate map block': (good_fit, good_map + '\n' + good_map.split('\n\n')[0] if False else good_map + '\n' + map_report(cfg).split('+---')[0] + map_report(cfg)[map_report(cfg).index('+---'):map_report(cfg).index('+---', map_report(cfg).index('Parameter Settings') + 10)] if False else good_fit, 'FAIL', 'duplicate Parameter Settings') if False else (good_fit, good_map + '\n' + box(f'Parameter Settings for User Entity Instance: {way["instance"]}', ['Parameter Name', 'Value', 'Type'], [['OPERATION_MODE', 'DUAL_PORT', 'Untyped']]), 'FAIL', 'duplicate Parameter Settings'),
            'map: DMA parameter absent': (good_fit, good_map.replace('BOOT_DMA_ENABLE', 'BOOT_DMA_DISABLED', 1), 'FAIL', 'mapped top parameter BOOT_DMA_ENABLE'),
            'map: DMA disabled': (good_fit, good_map.replace(
                box(f'Parameter Settings for User Entity Instance: Top-level Entity: |{cfg["top"]}',
                    ['Parameter Name', 'Value', 'Type'], [['BOOT_DMA_ENABLE', '1', 'Untyped']]),
                box(f'Parameter Settings for User Entity Instance: Top-level Entity: |{cfg["top"]}',
                    ['Parameter Name', 'Value', 'Type'], [['BOOT_DMA_ENABLE', '0', 'Untyped']])),
                'FAIL', 'mapped top parameter BOOT_DMA_ENABLE'),
            'map: block missing': (good_fit, map_report(cfg).replace(f'Parameter Settings for User Entity Instance: {way["instance"]}', 'Parameter Settings for User Entity Instance: nope'), 'FAIL', 'no Parameter Settings'),
            'map: binary WIDTH_A decodes to another width': (good_fit, map_report(cfg, mutate=lambda e, p: {**p, 'WIDTH_A': '64'} if e is way else p), 'FAIL', "WIDTH_A='64'"),
            'map: binary NUMWORDS_B decodes to another depth': (good_fit, map_report(cfg, mutate=lambda e, p: {**p, 'NUMWORDS_B': '32'} if e is way else p), 'FAIL', "NUMWORDS_B='32'"),
            'map: DEVICE_FAMILY differs': (good_fit, map_report(cfg, mutate=lambda e, p: {**p, 'INTENDED_DEVICE_FAMILY': 'Cyclone V'} if e is way else p), 'FAIL', "INTENDED_DEVICE_FAMILY='Cyclone V'"),
            'map: CBXI names another generated variant': (good_fit, map_report(cfg, cbxi_of=lambda e: 'altsyncram_zzz9' if e is way else f'altsyncram_{DEFAULT_TAG(e)}'), 'FAIL', 'CBXI_PARAMETER'),
            'map: CBXI is not an altsyncram variant': (good_fit, map_report(cfg, cbxi_of=lambda e: 'lpm_ram_dq_x1' if e is way else f'altsyncram_{DEFAULT_TAG(e)}'), 'FAIL', 'CBXI_PARAMETER'),
            'one generated file shared by two backends': (fit_report(cfg, tag_of=lambda e: 'same'), good_map, 'FAIL', 'shared by different backends'),
            'resource usage: duplicate contradictory M9Ks row': (fit_report(cfg, usage_rows=[['M9Ks', '113 / 182 ( 32 % )'], ['Virtual pins', '0'], ['PLLs', '1 / 4 ( 25 % )'], ['M9Ks', '112 / 182 ( 31 % )']]), good_map, 'FAIL', 'duplicate Fitter Resource Usage Summary resource'),
            'resource usage: duplicate PLLs row': (fit_report(cfg, usage_rows=[['M9Ks', '113 / 182 ( 32 % )'], ['Virtual pins', '0'], ['PLLs', '1 / 4 ( 25 % )'], ['PLLs', '2 / 4 ( 50 % )']]), good_map, 'FAIL', 'duplicate Fitter Resource Usage Summary resource'),
            'resource usage: M9Ks missing': (fit_report(cfg, usage_rows=[['Virtual pins', '0'], ['PLLs', '1 / 4 ( 25 % )']]), good_map, 'FAIL', "lacks 'M9Ks'"),
            'resource usage: PLLs contradict the Fitter Summary': (fit_report(cfg, usage_rows=[['M9Ks', '113 / 182 ( 32 % )'], ['Virtual pins', '0'], ['PLLs', '2 / 4 ( 50 % )']]), good_map, 'FAIL', 'contradicts resource usage'),
            'resource usage: virtual pins contradict the Fitter Summary': (fit_report(cfg, usage_rows=[['M9Ks', '113 / 182 ( 32 % )'], ['Virtual pins', '3'], ['PLLs', '1 / 4 ( 25 % )']]), good_map, 'FAIL', 'contradicts resource usage'),
            'resource usage: two tables': (good_fit + '\n' + box('Fitter Resource Usage Summary', ['Resource', 'Usage'], [['M9Ks', '113 / 182 ( 32 % )']]), good_map, 'FAIL', 'exactly one Fitter Resource Usage Summary'),
            'resource usage: second same-title table with another header': (good_fit + '\n' + box('Fitter Resource Usage Summary', ['Statistic', 'Top'], [['M9Ks', '58']]), good_map, 'FAIL', 'exactly one Fitter Resource Usage Summary'),
            'resource usage: single table with the wrong header': (good_fit.replace('; Resource ', '; Statistic', 1), good_map, 'FAIL', 'is not [Resource, Usage]'),
            'resource usage: M9Ks total contradicts the RAM rows': (fit_report(cfg, usage_rows=[['M9Ks', '114 / 182 ( 32 % )'], ['Virtual pins', '0'], ['PLLs', '1 / 4 ( 25 % )']]), good_map, 'FAIL', 'M9K total'),
        }
        for name, (fit_text, map_text, status, needle) in cases.items():
            with self.subTest(case=name):
                self.assertTrue(fit_text != good_fit or map_text != good_map, f'{name}: mutation changed nothing')
                (base / f'{project}.fit.rpt').write_text(fit_text, encoding='latin-1')
                (base / f'{project}.map.rpt').write_text(map_text, encoding='latin-1')
                verdict = accept.accept(base, cfg, snapshot, digest, record_for())
                self.assertEqual(verdict['status'], status, (name, verdict['failures'][:3], verdict['blocked'][:3]))
                self.assertTrue(any(needle in m for m in verdict['failures'] + verdict['blocked']), (name, verdict))
        # M9K total mismatch between rows and the resource line.
        (base / f'{project}.fit.rpt').write_text(good_fit.replace('; 113 / 182 ( 26 % )', '; 114 / 182 ( 26 % )'), encoding='latin-1')
        (base / f'{project}.map.rpt').write_text(good_map, encoding='latin-1')
        verdict = accept.accept(base, cfg, snapshot, digest, record_for())
        self.assertTrue(any('M9K total' in f for f in verdict['failures']))

    def test_staged_dma_parameter_mismatch_fails(self):
        cfg = legacy_config('cached')
        snapshot, _digest = self._snapshot('cached')
        project = self._working_copy(snapshot, 'cached')
        reports = write_reports(cfg, project)
        fit = accept.parse_fit((reports / f'{cfg["project"]}.fit.rpt').read_text())
        mapped = accept.parse_map_parameters((reports / f'{cfg["project"]}.map.rpt').read_text())
        manifest = json.loads((snapshot / 'inputs.json').read_text())
        acc = accept.Acceptance(cfg)
        acc.snapshot = snapshot
        original = acc.snapshot_file
        def disabled_dma(relative):
            source = original(relative)
            if relative == manifest['qsf']:
                self.assertIn('set_parameter -name BOOT_DMA_ENABLE 1', source)
                return source.replace('set_parameter -name BOOT_DMA_ENABLE 1',
                                      'set_parameter -name BOOT_DMA_ENABLE 0')
            return source
        with patch.object(acc, 'snapshot_file', side_effect=disabled_dma):
            acc.accept_fit(fit, mapped, manifest, self.root / 'copy')
        self.assertTrue(any('staged QSF BOOT_DMA_ENABLE' in failure for failure in acc.failures))

    def test_timing_adversaries(self):
        cfg = synthetic_contract()
        snapshot, digest = self._snapshot()
        copy = self._working_copy(snapshot)
        base = write_reports(cfg, copy)
        audit = base / 'audit'
        c0, c2, sd = cfg['clock_roles']['soc'], cfg['clock_roles']['pixel'], cfg['clock_roles']['sdram_pad']
        base_clock = cfg['clock_roles']['base']
        ep = cfg['endpoints']
        def sta(mutate):
            return {f'{cfg["project"]}.sta.summary': sta_summary(cfg, mutate=mutate)}
        def ct(mutate):
            return {'audit/check_timing_slow_85.rpt': check_timing_report(cfg, mutate=mutate)}
        def pads(check='setup', **kw):
            ports = list(ep['sdram_write']['ports'])
            blocks = [timing_block(check, kw.get('slack', '9.5'), 'r', kw.get('dst', p), kw.get('launch', c0), kw.get('latch', sd)) for p in ports]
            return {f'audit/sdram_write_slow_0_{check}.rpt': ''.join(blocks)}
        cases = {
            'sta row missing': (sta(lambda rows: rows[1:]), 'FAIL', 'row missing'),
            'sta row duplicated': (sta(lambda rows: rows + rows[:1]), 'FAIL', 'duplicate row'),
            'sta extra recovery clock': (sta(lambda rows: rows + [(MODELS['slow_85'], 'Recovery', sd, '1.0', '0.000')]), 'FAIL', 'not in contract'),
            'sta zero slack': (sta(lambda rows: [(m, k, c, '0.000' if i == 0 else s, t) for i, (m, k, c, s, t) in enumerate(rows)]), 'FAIL', 'not finite positive'),
            'sta negative slack': (sta(lambda rows: [(m, k, c, '-0.100' if i == 3 else s, t) for i, (m, k, c, s, t) in enumerate(rows)]), 'FAIL', 'not finite positive'),
            'sta nonfinite slack': (sta(lambda rows: [(m, k, c, 'N/A' if i == 5 else s, t) for i, (m, k, c, s, t) in enumerate(rows)]), 'FAIL', 'not finite positive'),
            'sta nonzero TNS': (sta(lambda rows: [(m, k, c, s, '-1.500' if i == 2 else t) for i, (m, k, c, s, t) in enumerate(rows)]), 'FAIL', 'TNS'),
            'check_timing undocumented subject count': (ct(lambda c, d: ({**c, 'loops': 1}, d)), 'BLOCKED', 'no documented disposition'),
            'check_timing declared count changed': (ct(lambda c, d: ({**c, 'no_output_delay': 2}, {**d, 'No Output Delay': (d['No Output Delay'][0], d['No Output Delay'][1] + [['LEDR[0]', 'x']])})), 'FAIL', 'no_output_delay=2'),
            'check_timing wrong no_clock subject': (ct(lambda c, d: (c, {**d, 'No Clock': (d['No Clock'][0], [['some|other|reg', d['No Clock'][1][0][1]]])})), 'FAIL', 'No Clock subjects'),
            'check_timing wrong no_clock reason': (ct(lambda c, d: (c, {**d, 'No Clock': (d['No Clock'][0], [[d['No Clock'][1][0][0], 'Some other reason text.']])})), 'FAIL', 'reason'),
            'ucp unconstrained output path': ({'audit/unconstrained_fast_0.rpt': ucp_report(cfg, mutate=lambda s, st: ([r if r[0] != 'Unconstrained Output Port Paths' else [r[0], 1, 0] for r in s], st))}, 'FAIL', 'Unconstrained Output Port Paths'),
            'ucp clock target unconstrained': ({'audit/unconstrained_fast_0.rpt': ucp_report(cfg, mutate=lambda s, st: (s, [r[:3] + ['Unconstrained'] if r[0] == 'DRAM_CLK' else r for r in st]))}, 'FAIL', 'is Unconstrained'),
            'ignored constraint present': ({'audit/ignored_slow_85.rpt': '; SDC Assignments ;\n; set_output_delay -clock x ; ignored ;\n'}, 'FAIL', 'ignored-constraint'),
            'pad report missing one pad': ({'audit/sdram_write_slow_0_setup.rpt': ''.join(timing_block('setup', '9.5', 'r', p, c0, sd) for p in ep['sdram_write']['ports'][:-1])}, 'FAIL', '37 reports for 38 pads'),
            'pad report with no path': ({'audit/sdram_write_slow_0_setup.rpt': ''.join(timing_block('setup', '9.5', 'r', p, c0, sd) for p in ep['sdram_write']['ports'][:-1]) + 'Report Timing: No paths to report.\n'}, 'FAIL', 'is a None report, expected setup'),
            'pad report at wrong endpoint': (pads(dst='DRAM_ADDR[0]'), 'FAIL', 'ends at'),
            'pad report wrong latch clock': (pads(latch=c0), 'FAIL', 'clocks'),
            'pad report negative slack': (pads(slack='-0.010'), 'FAIL', 'not finite positive'),
            'pad report two paths in one block': ({'audit/sdram_write_slow_0_hold.rpt': ''.join(timing_block('hold', '9.5', 'r', p, c0, sd) for p in ep['sdram_write']['ports'][:-1]) + timing_block('hold', '9.5', 'r', ep['sdram_write']['ports'][-1], c0, sd).replace('Found 1 hold paths', 'Found 2 hold paths')}, 'FAIL', 'claims 2 hold paths but lists 1'),
            'frame gray index mismatch': ({'audit/frame_gray_slow_85_hold.rpt': ''.join(timing_block('hold', '3.0', f'd|frame_gray_q[{b}]', f'd|frame_gray_meta_q[{(b + 1) % 32}]', c2, c0) for b in range(32))}, 'FAIL', 'same-index'),
            'frame gray 31 paths': ({'audit/frame_gray_slow_85_setup.rpt': ''.join(timing_block('setup', '3.0', f'd|frame_gray_q[{b}]', f'd|frame_gray_meta_q[{b}]', c2, c0) for b in range(31))}, 'FAIL', '31 frame-Gray reports'),
            'frame gray wrong launch clock': ({'audit/frame_gray_slow_85_setup.rpt': ''.join(timing_block('setup', '3.0', f'd|frame_gray_q[{b}]', f'd|frame_gray_meta_q[{b}]', c0, c0) for b in range(32))}, 'FAIL', 'frame-Gray bit 0 clocks'),
            'recovery claimed empty while the contract declares recovery domains': ({'audit/summary_slow_85_recovery.rpt': 'Nothing to report.\n'}, 'FAIL', 'recovery summary reports nothing'),
            'recovery summary missing one clock': ({'audit/summary_slow_85_removal.rpt': box('Removal Summary', ['Clock', 'Slack', 'End Point TNS'], [[c0, '1.000', '0.000']])}, 'FAIL', 'removal summary clocks'),
            'recovery summary nonzero TNS': ({'audit/summary_slow_85_recovery.rpt': box('Recovery Summary', ['Clock', 'Slack', 'End Point TNS'], [[c0, '1.000', '-2.000'], [c2, '1.000', '0.000']])}, 'FAIL', 'TNS'),
            # --- SDC component probes reproduced by the firstmate
            'generated clock unrelated source': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(with_generated(cfg, source='[get_pins unrelated_pin]'))}, 'FAIL', 'generated clock Source'),
            'generated clock divide by 17': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(with_generated(cfg, divide_by='17'))}, 'FAIL', 'generated clock Divide By'),
            'generated clock inverted': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(with_generated(cfg, invert='-invert'))}, 'FAIL', 'generated clock Invert'),
            'generated clock other master': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(with_generated(cfg, master=c0))}, 'FAIL', 'generated clock Master Clock'),
            'input delay on the falling clock edge': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg, mutate_rows=lambda title, rows: [r[:4] + ['-clock_fall'] + r[5:] if title == 'Set Input Delay' and rows.index(r) == 0 else r for r in rows])}, 'FAIL', 'clock_fall'),
            'uncertainty single unrelated row only': ({'audit/applied_sdc_slow_85.rpt': re.sub(r'(?s)\n\+-+\+\n; Set Clock Uncertainty.*?\n\n', '\n' + box('Set Clock Uncertainty', ['SDC Command', 'Flags', 'From Flags', 'From', 'To Flags', 'To', 'Uncertainty', 'Source', 'Comments'], [['set_clock_uncertainty', '', '-rise_from', 'a', '-rise_to', 'b', '0.020', 'Generated', '']]) + '\n', applied_sdc(cfg))}, 'FAIL', 'coverage of the four edge combinations'),
            'uncertainty value changed for one pair': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg).replace('; 0.110       ;', '; 0.120       ;', 1)}, 'FAIL', 'clock uncertainty'),
            'clock period changed': ({'audit/clocks_slow_85.rpt': clocks_report(cfg).replace('; 40.000 ;', '; 20.000 ;', 1)}, 'FAIL', 'clock'),
            'clock missing': ({'audit/clocks_slow_85.rpt': '\n'.join(l for l in clocks_report(cfg).splitlines() if not l.startswith(f'; {sd} ')) + '\n'}, 'FAIL', 'clock set'),
            'output delay value changed': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg).replace('; 2.500 ', '; 2.400 ')}, 'FAIL', 'delay'),
            'duplicate applied SDC table': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg) + '\n' + box('Set Output Delay', ['SDC Command', 'Add Delay', 'Partition Boundary Port', 'Source Latency Included', 'Clock Fall', 'Flags', 'Clock Name', 'Reference Pin', 'Delay', 'Ports', 'Location', 'Comments'], [['set_output_delay', '', '', '', '', '-max', f'[get_clocks {c0}]', '', '1.000', '[get_ports KEY[9]]', 'x', '']])}, 'FAIL', 'duplicate applied-SDC table'),
            'output delay on an undeclared port': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg).replace('[get_ports DRAM_ADDR[12]]', '[get_ports KEY[9]]', 1)}, 'FAIL', 'undeclared ports'),
            'max delay value changed': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg).replace('; 20.000 ', '; 25.000 ')}, 'FAIL', 'max delay'),
            'corner missing': ({'audit/corners.list': 'slow_85 c slow 85\nslow_0 c slow 0\n'}, 'FAIL', 'corners'),
            'collection incomplete': ({'audit/collection_complete.txt': None}, 'FAIL', 'did not complete'),
            # --- probes reproduced by the firstmate
            'hold reports substituted for setup': ({'audit/sdram_write_slow_0_setup.rpt': ''.join(timing_block('hold', '9.5', 'r', p, c0, sd) for p in ep['sdram_write']['ports'])}, 'FAIL', 'is a hold report, expected setup'),
            'worst report claims 200 paths but lists none': ({'audit/worst_slow_85_setup.rpt': 'Report Timing: Found 200 setup paths (0 violated).  Worst case slack is 10.000 \n'}, 'FAIL', 'claims 200 setup paths but lists 0'),
            'worst report with fewer paths than declared': ({'audit/worst_slow_85_hold.rpt': worst_block('hold', 19)}, 'FAIL', 'contract 20'),
            'worst report is a hold report': ({'audit/worst_slow_85_setup.rpt': worst_block('hold', 200)}, 'FAIL', 'is a hold report'),
            'path summary disagrees with the summary row': ({'audit/pixel_output_slow_85_setup.rpt': ''.join(timing_block('setup', '9.5', 'vga|reg', p, c2, c2, summary_dst='VGA_XX' if p == 'VGA_HS' else None) for p in ep['pixel_output']['ports'])}, 'FAIL', 'Path Summary To Node'),
            'frame gray source outside the inventory': ({'audit/frame_gray_slow_85_setup.rpt': ''.join(timing_block('setup', '3.0', f'other|frame_gray_q[{b}]', f'd|frame_gray_meta_q[{b}]', c2, c0) for b in range(32))}, 'FAIL', 'not a source/sampler pair from the inventory'),
            'frame gray sampler reported twice': ({'audit/frame_gray_slow_85_setup.rpt': ''.join(timing_block('setup', '3.0', f'd|frame_gray_q[{b}]', f'd|frame_gray_meta_q[{0 if b == 1 else b}]', c2, c0) for b in range(32))}, 'FAIL', 'frame-Gray'),
            'clock transfer undeclared pair': ({'audit/clock_transfers_slow_85.rpt': clock_transfers_report(cfg, mutate=lambda rows: rows + [[base_clock, c0, '3', '0', '0', '0']])}, 'BLOCKED', 'has no disposition'),
            'clock transfer declared pair missing': ({'audit/clock_transfers_slow_85.rpt': clock_transfers_report(cfg, mutate=lambda rows: rows[1:])}, 'FAIL', 'absent'),
            'clock transfer cut where analysis is required': ({'audit/clock_transfers_slow_85.rpt': clock_transfers_report(cfg, mutate=lambda rows: [[r[0], r[1], 'false path'] + r[3:] if r[0] == c2 and r[1] == c0 else r for r in rows])}, 'FAIL', 'contract analyzed'),
            'duplicate clock row': ({'audit/clocks_slow_85.rpt': clocks_report(cfg) + clocks_report(cfg)}, 'FAIL', 'exactly one table'),
            'malformed clocks row': ({'audit/clocks_slow_85.rpt': clocks_report(cfg).replace('; Base ', '; Base ; x ', 1)}, 'FAIL', 'malformed row'),
            'undeclared applied SDC exception table': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg) + '\n' + box('Set Multicycle Path', ['SDC Command', 'From', 'To', 'Value'], [['set_multicycle_path', 'a', 'b', '2']])}, 'BLOCKED', 'exception with no disposition'),
            'extra false path row': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg).replace('[get_ports {' + ' '.join(cfg['sdc']['false_paths']['from_ports']) + '}]',
                                                                                             '[get_ports {' + ' '.join(cfg['sdc']['false_paths']['from_ports']) + ' EXTRA_PORT}]', 1)}, 'FAIL', 'false paths from'),
            'uncertainty pair replaced by an undeclared pair': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg, mutate_rows=lambda title, rows: [([r[0], r[1], r[2], f'[get_clocks {{{c2}}}]', r[4], f'[get_clocks {{{sd}}}]'] + r[6:]) if title == 'Set Clock Uncertainty' and rows.index(r) == 0 else r for r in rows])}, 'FAIL', 'coverage of the four edge combinations'),
            'uncertainty undeclared pair added': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg, mutate_rows=lambda title, rows: rows + [['set_clock_uncertainty', '', '-rise_from', f'[get_clocks {{{c2}}}]', '-rise_to', f'[get_clocks {{{sd}}}]', '0.020', 'Generated', '']] if title == 'Set Clock Uncertainty' else rows)}, 'BLOCKED', 'has no disposition'),
            'input delay missing -min for one pad': ({'audit/applied_sdc_slow_85.rpt': '\n'.join(l for l in applied_sdc(cfg).splitlines() if not ('-min' in l and 'DRAM_DQ[5]]' in l and 'set_input_delay' in l)) + '\n'}, 'FAIL', 'lacks both -max and -min for DRAM_DQ[5]'),
            'endpoint inventory count mismatch': ({'audit/endpoints.list': endpoints_list(cfg).replace('COUNT port sdram_read 16 EXPECTED 16', 'COUNT port sdram_read 15 EXPECTED 16')}, 'FAIL', 'endpoint collection'),
        }
        for name, (overrides, status, needle) in cases.items():
            with self.subTest(case=name):
                originals = {}
                for rel, text in overrides.items():
                    path = base / rel
                    originals[rel] = path.read_bytes() if path.exists() else None
                    if text is None:
                        path.unlink()
                    else:
                        self.assertNotEqual(text.encode('latin-1'), originals[rel], f'{name}: mutation of {rel} did not change the report')
                        path.write_text(text, encoding='latin-1')
                try:
                    verdict = accept.accept(base, cfg, snapshot, digest, self._run_record(digest, base))
                    self.assertEqual(verdict['status'], status, (name, verdict['failures'][:4], verdict['blocked'][:4]))
                    self.assertTrue(any(needle in m for m in verdict['failures'] + verdict['blocked']), (name, verdict))
                finally:
                    for rel, data in originals.items():
                        if data is None:
                            (base / rel).unlink(missing_ok=True)
                        else:
                            (base / rel).write_bytes(data)
        verdict = accept.accept(base, cfg, snapshot, digest, self._run_record(digest, base))
        self.assertEqual(verdict['status'], self._baseline(cfg), verdict)

    def test_cached_cdc_adversaries(self):
        """The probe: unrelated endpoints, wrong clocks, hold-as-setup and cross-bit pairs are rejected."""
        cfg = legacy_config('cached')
        snapshot, digest = self._snapshot('cached')
        copy = self._working_copy(snapshot, 'cached')
        base = write_reports(cfg, copy)
        chain = next(c for c in cfg['cdc_chains'] if c['bits'] == 9)
        one = next(c for c in cfg['cdc_chains'] if c['bits'] == 1)
        names = cdc_names(cfg, chain)
        def chain_file(blocks):
            return {f'audit/cdc_{chain["label"]}_slow_85_setup.rpt': ''.join(blocks)}
        cases = {
            'unrelated endpoints': (chain_file(timing_block('setup', '1.0', 'unrelated_source', f'unrelated_target{i}', chain['clock'], chain['clock']) for i in range(9)), 'not a from/to pair from the inventory'),
            'wrong clocks': (chain_file(timing_block('setup', '1.0', s, d, 'wrong', 'wrong') for s, d in names), 'clocks'),
            'hold supplied as setup': (chain_file(timing_block('hold', '1.0', s, d, chain['clock'], chain['clock']) for s, d in names), 'is a hold report, expected setup'),
            'cross-bit pairs': (chain_file(timing_block('setup', '1.0', names[i][0], names[(i + 1) % 9][1], chain['clock'], chain['clock']) for i in range(9)), 'not same-bit'),
            'one destination twice': (chain_file(timing_block('setup', '1.0', names[0][0], names[0][1], chain['clock'], chain['clock']) for _ in range(9)), 'reported twice'),
            'eight of nine bits': (chain_file(timing_block('setup', '1.0', s, d, chain['clock'], chain['clock']) for s, d in names[:8]), 'has 8 reports for 9 bits'),
            'single-bit chain wrong clock': ({f'audit/cdc_{one["label"]}_fast_0_hold.rpt': timing_block('hold', '1.0', *cdc_names(cfg, one)[0], cfg['clock_roles']['pixel'] if one['clock'] != cfg['clock_roles']['pixel'] else cfg['clock_roles']['soc'], one['clock'])}, 'clocks'),
            'per-clock substitute omits reset endpoints': ({'audit/summary_slow_85_recovery.rpt': box('Recovery Summary', ['Clock', 'Slack', 'End Point TNS'], [[cfg['clock_roles']['soc'], '1.000', '0.000']])}, 'endpoint path count'),
            'clock groups collapsed into one group': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg, mutate_rows=lambda title, rows: [[r[0], r[1], '{' + ' '.join(sum(cfg['sdc']['clock_groups'][0]['groups'], [])) + '}'] if title == 'Set Clock Groups' else r for r in rows])}, 'clock group partition'),
            'clock groups declared synchronous': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg, mutate_rows=lambda title, rows: [[r[0], '-exclusive', r[2]] if title == 'Set Clock Groups' else r for r in rows])}, 'clock group partition'),
            'VGA delay given as separate -max/-min rows': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg, mutate_rows=lambda title, rows: ([r for r in rows if r[5] != ''] + [r[:5] + [f] + r[6:] for r in rows if r[5] == '' for f in ('-max', '-min')]) if title == 'Set Output Delay' else rows)}, 'separate -max/-min rows where the SDC states the opposite'),
            'SDRAM delay given as one blank-flag row': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg, mutate_rows=lambda title, rows: ([r for r in rows if not (r[5] == '-max' and 'DRAM_ADDR[3]]' in r[9])] + [r[:5] + [''] + r[6:] for r in rows if r[5] == '-min' and 'DRAM_ADDR[3]]' in r[9]] if False else [r[:5] + [''] + r[6:] if ('DRAM_ADDR[3]]' in r[9] and r[5] == '-max') else r for r in rows if not ('DRAM_ADDR[3]]' in r[9] and r[5] == '-min')]) if title == 'Set Output Delay' else rows)}, 'one blank-flag row where the SDC states the opposite'),
            'false path set widened': ({'audit/applied_sdc_slow_85.rpt': applied_sdc(cfg, mutate_rows=lambda title, rows: [[r[0], r[1].replace('UART_RX', 'UART_RX VGA_HS'), r[2]] if title == 'Set False Path' and r[1] else r for r in rows])}, 'false paths from'),
        }
        for name, (overrides, needle) in cases.items():
            with self.subTest(case=name):
                originals = {}
                for rel, text in overrides.items():
                    originals[rel] = (base / rel).read_bytes()
                    self.assertNotEqual(text.encode('latin-1'), originals[rel], f'{name}: mutation of {rel} did not change the report')
                    (base / rel).write_text(text, encoding='latin-1')
                try:
                    verdict = accept.accept(base, cfg, snapshot, digest, self._run_record(digest, base))
                    self.assertEqual(verdict['status'], 'FAIL', (name, verdict['failures'][:4], verdict['blocked'][:4]))
                    self.assertTrue(any(needle in m for m in verdict['failures']), (name, verdict['failures'][:6]))
                finally:
                    for rel, data in originals.items():
                        (base / rel).write_bytes(data)
        self.assertEqual(accept.accept(base, cfg, snapshot, digest, self._run_record(digest, base))['status'], 'PASS')
        self.assertEqual(self._baseline(cfg), 'PASS')  # the cached contract is fully attributed

    # ---- audit generator
    def test_audit_header_is_presentation_only(self):
        cfg = legacy_config('cached')
        before = json.dumps(cfg, sort_keys=True)
        header, body = accept.render_audit_tcl(cfg).split('\n', 1)
        self.assertEqual(header, '# Generated by n2l_fit_accept.render_audit_tcl for canonical nand2linux; do not edit.')
        self.assertEqual(cfg['profile'], 'cached')
        self.assertEqual(json.dumps(cfg, sort_keys=True), before)
        # Exact canonical command body, excluding only its inert header.
        self.assertEqual(hashlib.sha256(body.encode()).hexdigest(),
                         '898ffaddbd27102f38553ab36e46ca0e39b1f4c891e65be8b4206a810865e740')

    def test_audit_script_is_generated_from_the_contract_and_staged(self):
        for profile, cfg in (('synthetic', synthetic_contract()), ('cached', legacy_config('cached'))):
            tcl = accept.render_audit_tcl(cfg)
            with self.subTest(profile=profile):
                self.assertIn(f'project_open {cfg["project"]}', tcl)
                for port in cfg['endpoints']['sdram_write']['ports'] + cfg['endpoints']['pixel_output']['ports']:
                    self.assertIn('{' + port + '}', tcl)  # braced: never Tcl command substitution
                self.assertNotIn(' DRAM_ADDR[0] ', tcl)
                self.assertIn(f'inventory $inv port sdram_write [get_ports [list', tcl)
                self.assertIn('] 38', tcl)
                self.assertIn('foreach check {setup hold recovery removal}', tcl)
                self.assertIn('report_sdc -file', tcl)
                self.assertIn('report_clock_transfers', tcl)
                self.assertIn('report_sdc -ignored', tcl)
                self.assertIn('check_timing -file', tcl)
                self.assertIn('report_ucp', tcl)
                self.assertIn('-npaths 1 -detail full_path -append', tcl)
                self.assertIn(f'!= {len(cfg["corners"])}', tcl)
                if profile == 'synthetic':
                    # frame-Gray inventory and per-bit paths render only when the contract declares them
                    self.assertIn('frame_gray_source', tcl)
                    self.assertIn('$bit < 32', tcl)
                else:
                    self.assertNotIn('frame_gray', tcl)
                for chain in cfg['cdc_chains']:
                    self.assertIn(f'cdc_{chain["label"]}', tcl)
        # Staging writes exactly the single profile's script.
        from test_n2l_quartus_staging import _cached_boot
        (self.root / 'c0').mkdir()
        cboot, _ = _cached_boot(self.root / 'c0')
        quartus.stage_cached(self.root / 'c', quartus.validate_cached(cboot))
        cached_tcl = next((self.root / 'c').rglob('audit.tcl'))
        self.assertEqual(cached_tcl.read_text(), accept.render_audit_tcl(accept.load_config('cached')))
        self.assertEqual(cached_tcl.parent.name, 'fpga')   # staged beside the single QSF (src/nand2linux/fpga)

    def test_cli_requires_provenance(self):
        with self.assertRaises(SystemExit):
            accept.main(['--profile', 'retained', '--accept', str(self.root)])
        self.assertEqual(accept.main(['--profile', 'cached', '--render-audit']), 0)


if __name__ == '__main__':
    unittest.main()
