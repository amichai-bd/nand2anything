"""Small explicit protocol fixtures and negative report mutants; no EDA needed."""
from copy import deepcopy
from pathlib import Path
import contextlib
import io
import json
import tempfile
import unittest

from tools.asic.soc_baseline import evaluate as evaluator


def path(mode='max', slack='1.00', status='MET', annotation=None):
    annotation = annotation or 'rising edge-triggered flip-flop clocked by core'
    return f'''Startpoint: src
            (rising edge-triggered flip-flop clocked by core)
Endpoint: dst
          ({annotation})
Path Group: core
Path Type: {mode}
    0.00 0.00 clock core (rise edge)
    0.00 0.00 clock core (rise edge)
    {slack} slack ({status})'''


def fixture(project='n2d'):
    profile = evaluator.PROFILES[project]
    clocks = '\n'.join(clock + ' ' + ' '.join(f'{v:.2f}' for v in evaluator.CLOCKS_NS[project][clock]) +
                       (' (generated)' if clock in ('sdram_device', 'vga_dac') else '')
                       for clock in profile['clocks'])
    sections = {
        'units.rpt': ' time 1ns\n capacitance 1pF',
        'clocks.rpt': clocks,
        'clock_latency.rpt': 'Clock core\n 0.00 0.00 source latency\n 0.00 0.00 latency',
        'clock_skew_setup.rpt': 'Clock core\n 0.20 setup skew',
        'clock_skew_hold.rpt': 'Clock core\n -0.10 hold skew',
        'coverage.rpt': evaluator.coverage_text(project).rstrip(),
        'setup.rpt': path(), 'hold.rpt': path('min'),
        'endpoint_paths.rpt': 'min_delay/hold group core\ndst (FF) 0.0 1.0 1.0 (MET)\n'
                              'max_delay/setup group core\ndst (FF) 2.0 1.0 1.0 (MET)',
        'violations.rpt': '', 'wns_setup.rpt': 'wns max 0.00',
        'wns_hold.rpt': 'wns min 0.00', 'tns_setup.rpt': 'tns max 0.00',
        'tns_hold.rpt': 'tns min 0.00', 'disabled_edges.rpt': '',
    }
    sdc = 'current_design fixture\ncreate_clock -name core -period 40 [get_ports {clk}]\n'
    for port, (clock, source) in profile['forwards'].items():
        sdc += f'create_generated_clock -name {clock} -source [get_ports {{{source}}}] -divide_by 1 [get_ports {{{port}}}]\n'
    return sections, sdc


def report(sections, project='n2d'):
    inventory = evaluator.PROFILES[project]['ports']
    result = f'N2A_TIMING_SCOPE {evaluator.STAGE}\n'
    result += 'N2A_REFERENCE_PORT_COVERAGE inputs=%d outputs=%d clocks=%d\n' % inventory
    for name, text in sections.items():
        result += f'N2A_REPORT_BEGIN {name}\n{text}\nN2A_REPORT_END {name}\n'
    return result + f'N2A_FULL_MAPPED_REFERENCE_STA_COMPLETE {project}\n'


class ReportEvaluation(unittest.TestCase):
    def setUp(self):
        self.sections, self.sdc = fixture()

    def evaluate(self, text=None, sdc=None, exit_status=0, project='n2d'):
        return evaluator.evaluate(text if text is not None else report(self.sections, project),
                                  sdc if sdc is not None else self.sdc,
                                  project=project, stage=evaluator.STAGE,
                                  expected_completion=f'N2A_FULL_MAPPED_REFERENCE_STA_COMPLETE {project}',
                                  exit_status=exit_status)

    def test_positive_explicit_minimal_fixtures(self):
        for project in ('n2d', 'n2l'):
            with self.subTest(project=project):
                sections, sdc = fixture(project)
                result = self.evaluate(report(sections, project), sdc, project=project)
                self.assertEqual('pass', result['gate'])
                self.assertEqual(15, len(result['execution']['sections']))
                self.assertEqual(2, len(result['timing']['full_paths']))

    def test_only_pulse_width_failure_blocks_clean_wns(self):
        self.sections['violations.rpt'] = '''Pin: ff/CLK
Check: sequential_clock_pulse_width
  0.0 0.0 clock core (rise edge)
  0.7 required pulse width (high)
  0.5 actual pulse width
 -0.2 slack (VIOLATED)'''
        result = self.evaluate()
        self.assertEqual('fail', result['timing']['status'])
        self.assertEqual(1, result['timing']['violation_counts']['min_pulse_width'])
        self.assertEqual(0.0, result['timing']['metrics']['wns_setup_ns'])

    def test_only_minimum_period_failure(self):
        self.sections['violations.rpt'] = 'Pin: ff/CLK\n 0.5 period\n -0.7 min period\n -0.2 slack (VIOLATED)'
        result = self.evaluate()
        self.assertEqual('fail', result['timing']['status'])
        self.assertEqual(1, result['timing']['violation_counts']['min_period'])

    def test_only_gating_failure_both_modes(self):
        for mode, cls in [('max', 'clock_gating_setup'), ('min', 'clock_gating_hold')]:
            with self.subTest(mode=mode):
                self.sections['violations.rpt'] = path(mode, '-0.1', 'VIOLATED',
                                                       'rising clock gating-check end-point clocked by core')
                result = self.evaluate()
                self.assertEqual('fail', result['timing']['status'])
                self.assertEqual(1, result['timing']['violation_counts'][cls])

    def test_recovery_removal_and_per_path_clocks(self):
        for mode, cls in [('max', 'recovery'), ('min', 'removal')]:
            self.sections['violations.rpt'] = path(mode, '-1', 'VIOLATED',
                                                   f'{cls} check against rising-edge clock jtag')
            result = self.evaluate()
            row = result['timing']['worst_violation_by_class'][cls]
            self.assertEqual('core', row['launch_clock'])
            self.assertEqual('jtag', row['capture_clock'])

    def test_all_electrical_events_including_omitted_fanout_slack(self):
        self.sections['violations.rpt'] = '''max slew
Pin ff/Q
Slack -1 (VIOLATED)
max capacitance
Pin ff/Q
Slack -2 (VIOLATED)
max fanout
Pin ff/Q
max fanout 8
fanout 9
Slack (VIOLATED)'''
        result = self.evaluate()
        self.assertEqual('fail', result['timing']['status'])
        for name in ('max_slew', 'max_capacitance', 'max_fanout'):
            self.assertEqual(1, result['timing']['violation_counts'][name])
        row = result['timing']['worst_violation_by_class']['max_fanout']
        self.assertIsNone(row['slack'])
        self.assertEqual('count', row['unit'])

    def test_negative_metrics_do_not_mean_bad_coverage(self):
        self.sections['wns_setup.rpt'] = 'wns max -154.42'
        self.sections['tns_setup.rpt'] = 'tns max -829568.31'
        result = self.evaluate()
        self.assertEqual('pass', result['execution']['status'])
        self.assertEqual('pass_with_exact_clock_role_exclusions', result['coverage']['status'])
        self.assertEqual('fail', result['timing']['status'])

    def test_warnings_errors_anywhere(self):
        for section in evaluator.SECTIONS:
            with self.subTest(section=section):
                mutated = deepcopy(self.sections)
                mutated[section] += '\n[WARNING STA-1234] Unexpected condition'
                result = self.evaluate(report(mutated))
                self.assertEqual('fail', result['execution']['status'])
        for diagnostic in ('Warning: outside', 'Error: failed', '[ERROR STA-1] failed', 'FATAL failure'):
            self.assertEqual('fail', self.evaluate(diagnostic + '\n' + report(self.sections))['execution']['status'])

    def test_only_exact_coverage_exclusions(self):
        for mutation in ('sdram_clk_o\n  data_out', 'sdram_clk_o\n  vga_clk_o\n  hidden',
                         'vga_clk_o\n  sdram_clk_o'):
            sections = deepcopy(self.sections)
            sections['coverage.rpt'] = sections['coverage.rpt'].replace('sdram_clk_o\n  vga_clk_o', mutation)
            self.assertEqual('blocked', self.evaluate(report(sections))['coverage']['status'])
        self.sections['coverage.rpt'] = ''
        self.assertEqual('blocked', self.evaluate()['coverage']['status'])

    def test_missing_duplicate_nested_reordered_and_incomplete_sections(self):
        text = report(self.sections)
        cases = [text.replace('N2A_REPORT_BEGIN units.rpt', 'N2A_REPORT_BEGIN clocks.rpt'),
                 text.replace('N2A_REPORT_END units.rpt', ''),
                 text.replace('N2A_REPORT_END units.rpt', 'N2A_REPORT_END clocks.rpt'),
                 text.replace('N2A_REPORT_BEGIN setup.rpt', 'N2A_REPORT_BEGIN stray.rpt'),
                 text.replace('N2A_REPORT_BEGIN hold.rpt', 'N2A_REPORT_BEGIN setup.rpt'),
                 text.replace('N2A_REPORT_BEGIN disabled_edges.rpt\n\nN2A_REPORT_END disabled_edges.rpt\n', '')]
        for mutated in cases:
            with self.subTest(mutated=mutated[:100]):
                self.assertEqual('fail', self.evaluate(mutated)['execution']['status'])
        reordered = dict(reversed(list(self.sections.items())))
        self.assertEqual('fail', self.evaluate(report(reordered))['execution']['status'])

    def test_completion_and_explicit_exit_status(self):
        text = report(self.sections)
        marker = 'N2A_FULL_MAPPED_REFERENCE_STA_COMPLETE n2d\n'
        for mutated in (text.replace(marker, ''), marker + text, text + marker,
                        text + 'later output\n', text.replace(marker, marker.rstrip())):
            if mutated == text.rstrip():  # A terminal newline is not required.
                self.assertEqual('pass', self.evaluate(mutated)['execution']['status'])
            else:
                self.assertEqual('fail', self.evaluate(mutated)['execution']['status'])
        for status in (1, 124, -9):
            self.assertEqual('fail', self.evaluate(exit_status=status)['execution']['status'])

    def test_port_inventory_exact_and_unique(self):
        text = report(self.sections)
        for mutated in (text.replace('inputs=30', 'inputs=31'),
                        text.replace('clocks=4', 'clocks=3'),
                        'N2A_REFERENCE_PORT_COVERAGE inputs=30 outputs=60 clocks=4\n' + text,
                        'N2A_REFERENCE_PORT_COVERAGE inputs=NaN\n' + text):
            self.assertEqual('blocked', self.evaluate(mutated)['coverage']['status'])

    def test_metrics_and_units_must_be_finite_and_unique(self):
        for metric in ('nan', 'inf', '-inf', '1e999', '0\nwns max 0', ''):
            self.sections['wns_setup.rpt'] = 'wns max ' + metric
            self.assertEqual('blocked', self.evaluate()['timing']['status'])
        self.sections, _ = fixture()
        for unit in ('time 1unknown', 'time 0ns', 'time 1e999ns', 'time 1ns\ntime 1ns', 'time 1ns\ntime NaNns'):
            self.sections['units.rpt'] = unit + '\ncapacitance 1pF'
            self.assertEqual('blocked', self.evaluate()['timing']['status'])

    def test_units_normalized(self):
        self.sections['units.rpt'] = 'time 1ps\ncapacitance 1fF'
        self.sections['clocks.rpt'] = '\n'.join(clock + ' ' + ' '.join(str(v * 1000) for v in values) +
                                               (' (generated)' if clock in ('sdram_device', 'vga_dac') else '')
                                               for clock, values in evaluator.CLOCKS_NS['n2d'].items())
        self.sections['wns_hold.rpt'] = 'wns min -2e3'
        self.sections['violations.rpt'] = 'max capacitance\nPin x/Q\nSlack -2000 (VIOLATED)'
        result = self.evaluate()
        self.assertEqual(-2, result['timing']['metrics']['wns_hold_ns'])
        self.assertEqual(-2, result['timing']['worst_violation_by_class']['max_capacitance']['slack'])

    def test_unknown_violations_never_pass(self):
        for body in ('New check\nSlack -1 (VIOLATED)',
                     'Pin: ff/CLK\nCheck: new_check\n -1 slack (VIOLATED)',
                     'max slew\nPin x/Q\nCheck: unknown\nSlack -1 (VIOLATED)'):
            self.sections['violations.rpt'] = body
            result = self.evaluate()
            self.assertEqual('blocked', result['timing']['status'])
            self.assertEqual(1, result['timing']['violation_counts']['unknown'])
        self.sections['violations.rpt'] = ''
        result = self.evaluate('Slack (VIOLATED)\n' + report(self.sections))
        self.assertEqual(1, result['timing']['violation_counts']['unknown'])

    def test_incomplete_full_paths_and_pin_checks_block(self):
        for section in ('setup.rpt', 'hold.rpt', 'endpoint_paths.rpt'):
            sections = deepcopy(self.sections)
            sections[section] = ''
            self.assertEqual('blocked', self.evaluate(report(sections))['timing']['status'])
        for body in (path().replace('Endpoint: dst', ''), path().replace('1.00 slack (MET)', ''),
                     'max slew\nPin x/Q\nmax slew 2.5\nslew 0.1', 'unexpected truncated text'):
            self.sections['violations.rpt'] = body
            self.assertEqual('blocked', self.evaluate()['timing']['status'])

    def test_sdc_rejects_disable_case_analysis_and_executable_commands(self):
        for command in ('set_disable_timing [get_cells x]', '  set_case_analysis 0 [get_ports x]',
                        'eval {set_disable_timing x}', 'source additional.sdc',
                        'current_design x; set_case_analysis 0 x'):
            self.assertEqual('blocked', self.evaluate(sdc=self.sdc + command)['coverage']['status'])
        self.assertEqual('blocked', self.evaluate(sdc=self.sdc.replace('{sdram_clk_o}', '{wrong}'))['coverage']['status'])

    def test_intrinsic_disabled_edges_preserved_user_disable_rejected(self):
        self.sections['disabled_edges.rpt'] = 'ff CLK RESET_B constant\nff RESET_B Q timing_enable_preset_clear_arcs\nff RESET_B Q constant RESET_B=1, timing_enable_preset_clear_arcs'
        result = self.evaluate()
        self.assertEqual('pass', result['gate'])
        self.assertEqual(3, sum(result['coverage']['intrinsic_disabled_edge_reasons'].values()))
        for text in ('ff CLK Q user', 'ff CLK Q constant user'):
            self.sections['disabled_edges.rpt'] = text
            self.assertEqual('blocked', self.evaluate()['coverage']['status'])

    def test_fixed_reference_clock_periods_and_waveforms(self):
        for project in ('n2d', 'n2l'):
            sections, sdc = fixture(project)
            for old, new in [('core 40.00', 'core 400.00'),
                             ('core 40.00 0.00 20.00', 'core 40.00 0.00 21.00'),
                             ('sdram_device 40.00 20.00 40.00', 'sdram_device 40.00 0.00 20.00')
                             if project == 'n2d' else
                             ('sdram_in 10.00 7.00 12.00', 'sdram_in 10.00 0.00 5.00')]:
                with self.subTest(project=project, change=new):
                    mutated = deepcopy(sections)
                    self.assertIn(old, mutated['clocks.rpt'])
                    mutated['clocks.rpt'] = mutated['clocks.rpt'].replace(old, new)
                    result = self.evaluate(report(mutated, project), sdc, project=project)
                    self.assertEqual('blocked', result['coverage']['status'])
        self.sections['clocks.rpt'] = self.sections['clocks.rpt'].replace('core 40.00', 'core 40.001')
        self.assertEqual('blocked', self.evaluate()['coverage']['status'])

    def test_clock_properties_role_and_scope_fail_closed(self):
        for name in ('clocks.rpt', 'clock_latency.rpt', 'clock_skew_setup.rpt', 'clock_skew_hold.rpt'):
            sections = deepcopy(self.sections)
            sections[name] = ''
            self.assertEqual('blocked', self.evaluate(report(sections))['coverage']['status'])
        sections = deepcopy(self.sections)
        sections['clocks.rpt'] += '\nextra nan 0.0 20.0'
        self.assertEqual('blocked', self.evaluate(report(sections))['coverage']['status'])
        text = report(self.sections).replace('(generated)', '')
        self.assertEqual('blocked', self.evaluate(text)['coverage']['status'])
        self.assertEqual('fail', self.evaluate(report(self.sections).replace(evaluator.STAGE, 'physical'))['execution']['status'])

    def test_cli_hashes_inputs_and_requires_fresh_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'sta.log').write_text(report(self.sections))
            (root/'expanded.sdc').write_text(self.sdc)
            (root/'exit.txt').write_text('0\n')
            (root/'extra.txt').write_text('provenance')
            argv = ['--report', str(root/'sta.log'), '--expanded-sdc', str(root/'expanded.sdc'),
                    '--project', 'n2d', '--stage', evaluator.STAGE,
                    '--expected-completion', 'N2A_FULL_MAPPED_REFERENCE_STA_COMPLETE n2d',
                    '--exit-status-file', str(root/'exit.txt'), '--input', str(root/'extra.txt'),
                    '--output', str(root/'receipt.json')]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, evaluator.main(argv))
            result = json.loads((root/'receipt.json').read_text())
            self.assertEqual(8, len(result['inputs']))
            self.assertTrue(all(len(item['sha256']) == 64 for item in result['inputs']))
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                evaluator.main(argv)
            self.assertEqual(2, caught.exception.code)


if __name__ == '__main__':
    unittest.main()
