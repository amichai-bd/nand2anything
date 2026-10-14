"""Finite physical-admission mutants; synthetic files never qualify a real run."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.asic.soc_baseline import bindings, evaluate as evaluator, physical
from tools.asic.tests.test_soc_timing_evaluate import fixture, report
from tools.asic.tests.test_soc_timing_bindings import fixture as binding_fixture, LIBERTY


def physical_facts(project='n2d'):
    ins, outs, _ = evaluator.PROFILES[project]['ports']
    rows = {'top': 'n2d_asic_soc' if project == 'n2d' else 'n2l_asic_core',
            'cells': 2, 'macros': 1, 'standard_cells': 1, 'placed_standard_cells': 1,
            'fixed_macros': 1, 'inputs': ins, 'outputs': outs, 'placed_signal_io': ins + outs,
            'odb_cap_nodes': 0, 'odb_rsegs': 0, 'odb_ccsegs': 0, 'signal_wires': 0, 'signal_special_wires': 0,
            'sta_parasitics_annotated': 0, 'sta_driver_pins_checked': 5}
    rows.update({'clock.' + clock: 'ideal' for clock in evaluator.PROFILES[project]['clocks']})
    return rows


def fact_text(rows):
    return ''.join(f'{key}\t{value}\n' for key, value in rows.items())


class PhysicalEvaluation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root/'out'
        self.out.mkdir()
        self.admission = {'schema': 'n2a-soc-execution-admission/1', 'result': 'PASS',
                          'prepared_sha256': 'fixture', 'view_receipt_sha256': 'fixture',
                          'source_files': 1, 'helper_files': 1}
        self.prepare = unittest.mock.Mock()
        self.prepare.verify.return_value = self.admission
        self.patch = patch.object(physical, 'helpers', return_value=(bindings, self.prepare))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.lock = {'schema': physical.SCHEMA, 'project': 'n2d', 'stage': physical.STAGE,
                     'top': 'n2d_asic_soc', 'source_commit': 'a'*40,
                     'prepared_admission': self.admission, 'files': {}}
        for name in physical.INPUTS | {'baseline_evidence_0'}:
            path = self.root/name
            path.write_text('synthetic ' + name)
            self.lock['files'][name] = physical.record(path)
        f = self.lock['files']
        prepared = {'project': 'n2d', 'top': 'n2d_asic_soc', 'source_commit': 'a'*40,
                    'root': str(self.root), 'orfs': str(self.root/'orfs'), 'sram': str(self.root/'sram')}
        for name, contents in [('prepared.json', json.dumps(prepared)), ('source.json', '{}'), ('views.json', '{}')]:
            path = self.root/name
            path.write_text(contents)
            f[name.partition('.')[0]] = physical.record(path)
        for key, path in physical.view_paths(prepared).items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('synthetic pinned view ' + key)
            f[key] = physical.record(path)
        common = {'reference_sdc': physical.REFERENCE/'n2d.sdc',
                  'common_tcl': physical.REFERENCE/'common.tcl',
                  'coverage_tcl': physical.REFERENCE/'coverage.tcl',
                  'physical_python': Path(physical.__file__),
                  'physical_tcl': Path(physical.__file__).with_suffix('.tcl'),
                  'master_tcl': Path(physical.__file__).with_name('physical-masters.tcl')}
        f.update({key: physical.record(path) for key, path in common.items()})
        self.mapped, self.contract = binding_fixture()
        self.mapped['modules']['n2d_asic_soc'] = self.mapped['modules'].pop('top')
        self.contract['top'] = 'n2d_asic_soc'
        contract_path = self.root/'contract.json'
        contract_path.write_text(json.dumps(self.contract))
        f['contract'] = physical.record(contract_path)
        self.binding_contract = self.root/'binding-contract.json'
        self.binding_contract.write_text(json.dumps(self.contract))
        self.binding_json = self.root/'binding-mapped.json'
        self.binding_json.write_text(json.dumps(self.mapped))
        for key, text in [('std_liberty', LIBERTY), ('macro_liberty', 'library(macro) { cell(MEM) { pin(A) { direction : input; } pin(Q) { direction : output; function : "A"; } } }')]:
            Path(f[key]['path']).write_text(text)
            f[key] = physical.record(f[key]['path'])
        bound = bindings.bind(self.mapped, self.contract, bindings.liberty_models(LIBERTY))
        paths = [self.binding_json, Path(f['mapped_verilog']['path']), self.binding_contract,
                 Path(f['std_liberty']['path']), Path(f['macro_liberty']['path'])]
        bound['inputs'] = [{'path': str(path), 'sha256': physical.digest(path)} for path in paths]
        bound['netlist_pair_verification'] = 'Synthetic fixture; never qualifies a real producer'
        Path(f['binding_receipt']['path']).write_text(json.dumps(bound))
        Path(f['bindings']['path']).write_text(bindings.binding_tcl(bound))
        identity = {'components': {key: f[key] for key in
                    ('openroad_launcher', 'openroad_binary', 'yosys_launcher', 'yosys_binary')}}
        Path(f['tool_identity']['path']).write_text(json.dumps(identity))
        for key in ('binding_receipt', 'bindings', 'tool_identity'):
            f[key] = physical.record(f[key]['path'])
        for mode in ('reference', 'physical'):
            path = self.out/f'{mode}.tcl'
            path.write_text(physical.producer(self.lock, self.out, mode == 'physical'))
            f[f'{mode}_producer'] = physical.record(path)
        path = self.out/'readback.ys'
        path.write_text(physical.readback_producer(self.lock, self.out))
        f['readback_producer'] = physical.record(path)
        self.sections, self.sdc = fixture()
        self.report = report(self.sections).replace(evaluator.STAGE, physical.STAGE).replace(
            'N2A_FULL_MAPPED_REFERENCE_STA_COMPLETE', 'N2A_PHYSICAL_REFERENCE_STA_COMPLETE')
        data = {'mapped-readback.json': self.binding_json.read_text(),
                'readback.log': 'N2A_PHYSICAL_READBACK_COMPLETE n2d\n',
                'readback-exit-status.txt': '0\n',
                'reference-masters.txt': 'same used master pin/geometry signature\n',
                'physical-masters.txt': 'same used master pin/geometry signature\n',
                'reference.log': 'N2A_PHYSICAL_REFERENCE_COMPLETE n2d\n',
                'physical.log': self.report, 'reference.v': 'module unchanged; endmodule\n',
                'physical.v': 'module unchanged; endmodule\n',
                'reference.sdc': self.sdc, 'expanded_reference.sdc': self.sdc,
                'reference-before.sdc': '# SDC fixture\ncurrent_design n2d_asic_soc\n',
                'physical-before.sdc': 'current_design n2d_asic_soc\n',
                'physical-facts.tsv': fact_text(physical_facts()),
                'reference-port_roles.tcl': 'same exact roles and pins\n',
                'port_roles.tcl': 'same exact roles and pins\n',
                'reference-exit-status.txt': '0\n', 'physical-exit-status.txt': '0\n'}
        for name, content in data.items():
            (self.out/name).write_text(content)
        self.receipt = {'schema': physical.SCHEMA, 'project': 'n2d', 'stage': physical.STAGE,
                        'top': 'n2d_asic_soc', 'exit_status': {'readback': 0, 'reference': 0, 'physical': 0},
                        'outputs': {name: physical.record(self.out/name) for name in physical.OUTPUTS},
                        'observed': physical.facts(data['physical-facts.tsv'], project='n2d', top='n2d_asic_soc')}
        self.save()

    def save(self):
        lock_path = self.out/'input-lock.json'
        lock_path.write_text(json.dumps(self.lock))
        self.receipt['lock'] = physical.record(lock_path)
        self.path = self.out/'physical-stage.json'
        self.path.write_text(json.dumps(self.receipt))

    def replace_output(self, name, text):
        (self.out/name).write_text(text)
        self.receipt['outputs'][name] = physical.record(self.out/name)
        self.save()

    def evaluate(self, **kwargs):
        return evaluator.evaluate(kwargs.get('report', self.report), kwargs.get('sdc', self.sdc),
                                  project='n2d', stage=kwargs.get('stage', physical.STAGE),
                                  expected_completion='N2A_PHYSICAL_REFERENCE_STA_COMPLETE n2d',
                                  exit_status=kwargs.get('exit_status', 0),
                                  physical_receipt=kwargs.get('receipt', self.path))

    def assert_blocked(self, **kwargs):
        result = self.evaluate(**kwargs)
        self.assertEqual('fail', result['gate'])
        self.assertEqual('blocked', result['timing']['status'])
        return result

    def test_admitted_synthetic_physical_protocol(self):
        result = self.evaluate()
        self.assertEqual('pass', result['gate'])
        self.assertEqual(physical.STAGE, result['stage'])
        self.assertEqual('absent', result['physical_admission']['observed']['rc_mode'])
        self.assertEqual(15, len(result['execution']['sections']))
        self.prepare.verify.assert_called_with(self.root, root=self.root)

    def test_required_receipt_stage_and_scope(self):
        self.assert_blocked(receipt=None)
        for stage in ('placed', 'cts_propagated_clocks_no_parasitics', 'routed_extracted_rc',
                      'placed_ideal_clocks_placement_estimated_rc', evaluator.STAGE):
            with self.subTest(stage=stage):
                self.assert_blocked(stage=stage)

    def test_all_stale_inputs_fail_closed(self):
        for key, row in self.lock['files'].items():
            if not Path(row['path']).is_relative_to(self.root):
                continue
            path = Path(row['path'])
            original = path.read_bytes()
            try:
                path.write_bytes(original + b' stale')
                with self.subTest(key=key):
                    self.assert_blocked()
            finally:
                path.write_bytes(original)

    def test_missing_role_and_source_admission_drift(self):
        del self.lock['files']['database']
        self.save()
        self.assert_blocked()

    def test_prepared_source_admission_drift(self):
        self.prepare.verify.return_value = {'result': 'PASS', 'changed': True}
        self.assert_blocked()

    def test_falsepath_multicycle_io_disable_and_case_mutants(self):
        for line in ('set_false_path -from [all_inputs]', 'set_multicycle_path 99 -setup',
                     'set_input_delay 0 -clock core [all_inputs]',
                     'set_case_analysis 0 [get_ports clk]', 'set_disable_timing [get_cells ff]'):
            with self.subTest(line=line):
                altered = self.sdc + line + '\n'
                self.replace_output('expanded_reference.sdc', altered)
                self.assert_blocked(sdc=altered)

    def test_retained_exceptions_before_reference_fail(self):
        self.replace_output('physical-before.sdc', 'current_design n2d_asic_soc\nset_false_path -from [all_inputs]\n')
        self.assert_blocked()

    def test_actual_signal_state_or_pin_coverage_drift(self):
        self.replace_output('physical.v', 'module changed; endmodule\n')
        self.assert_blocked()
        self.replace_output('physical.v', (self.out/'reference.v').read_text())
        self.replace_output('port_roles.tcl', 'missing exact bound pin\n')
        self.assert_blocked()

    def test_embedded_master_pin_geometry_mutation(self):
        self.replace_output('physical-masters.txt', 'modified master pin coordinates\n')
        result = self.assert_blocked()
        self.assertIn('Embedded ODB master pin/geometry differs', str(result['physical_admission']))

    def test_missing_contradictory_and_unplaced_facts(self):
        for key, value in [('cells', 3), ('macros', 0), ('inputs', 29),
                           ('placed_standard_cells', 0), ('fixed_macros', 0),
                           ('placed_signal_io', 89), ('sta_driver_pins_checked', 0),
                           ('clock.core', 'propagated'), ('odb_cap_nodes', 1),
                           ('odb_rsegs', 1), ('odb_ccsegs', 1), ('signal_wires', 1), ('signal_special_wires', 1),
                           ('sta_parasitics_annotated', 1)]:
            rows = physical_facts()
            rows[key] = value
            self.replace_output('physical-facts.tsv', fact_text(rows))
            with self.subTest(key=key):
                self.assert_blocked()
        rows = physical_facts()
        del rows['clock.core']
        self.replace_output('physical-facts.tsv', fact_text(rows))
        self.assert_blocked()

    def test_stale_report_hash_and_incomplete_reports(self):
        text = self.report.replace('N2A_REPORT_END hold.rpt', '')
        self.assert_blocked(report=text)
        self.replace_output('physical.log', text)
        self.assert_blocked(report=text)

    def test_valid_negative_timing_is_failure_not_parser_block(self):
        self.sections['wns_setup.rpt'] = 'wns max -123.0'
        text = report(self.sections).replace(evaluator.STAGE, physical.STAGE).replace(
            'N2A_FULL_MAPPED_REFERENCE_STA_COMPLETE', 'N2A_PHYSICAL_REFERENCE_STA_COMPLETE')
        self.replace_output('physical.log', text)
        result = self.evaluate(report=text)
        self.assertEqual('pass', result['execution']['status'])
        self.assertEqual('pass_with_exact_clock_role_exclusions', result['coverage']['status'])
        self.assertEqual('fail', result['timing']['status'])

    def test_finite_producer_scripts_cannot_be_overridden(self):
        script = Path(self.lock['files']['physical_producer']['path'])
        script.write_text(script.read_text().replace('source ', '# omitted source ', 1))
        self.lock['files']['physical_producer'] = physical.record(script)
        self.save()
        self.assert_blocked()

    def test_run_orders_readback_before_fresh_openroad_processes(self):
        logs = {mode: (self.out/f'{mode}.log').read_text() for mode in ('readback', 'reference', 'physical')}
        for mode in logs:
            (self.out/f'{mode}.log').unlink()
        seen = []
        def execute(command, *, stdout, **kwargs):
            mode = ('readback' if command[-1].endswith('readback.ys') else
                    'physical' if command[-1].endswith('physical.tcl') else 'reference')
            seen.append(mode)
            stdout.write(logs[mode])
            return SimpleNamespace(returncode=0)
        with patch.object(physical, 'initialize', return_value=(self.out, self.lock, self.out/'input-lock.json')), \
                patch.object(physical.subprocess, 'run', side_effect=execute), patch('builtins.print'):
            physical.run(SimpleNamespace(timeout_seconds=1))
        self.assertEqual(['readback', 'reference', 'physical'], seen)

    def resave_binding(self, bound):
        f = self.lock['files']
        Path(f['binding_receipt']['path']).write_text(json.dumps(bound))
        Path(f['bindings']['path']).write_text(bindings.binding_tcl(bound))
        for key in ('binding_receipt', 'bindings'):
            f[key] = physical.record(f[key]['path'])
        self.save()

    def test_self_consistent_wrong_existing_binding_endpoint(self):
        bound = json.loads(Path(self.lock['files']['binding_receipt']['path']).read_text())
        # Same-cardinality existing pin, fresh internally consistent Tcl/hashes.
        # Both OpenROAD processes could consume this wrong Tcl without disagreeing.
        bound['bindings']['first_d'] = deepcopy(bound['bindings']['second_d'])
        self.resave_binding(bound)
        result = self.assert_blocked()
        self.assertIn('strict recomputation', str(result['physical_admission']))

    def test_self_consistent_wrong_contract_and_binding(self):
        wrong = deepcopy(self.contract)
        wrong['bindings'][0]['signals'][0]['net'] = 'sync'
        wrong['chains'] = []
        wrong['fanout_checks'] = []
        self.binding_contract.write_text(json.dumps(wrong))
        old = json.loads(Path(self.lock['files']['binding_receipt']['path']).read_text())
        bound = bindings.bind(self.mapped, wrong, bindings.liberty_models(LIBERTY))
        bound.update(inputs=old['inputs'], netlist_pair_verification=old['netlist_pair_verification'])
        bound['inputs'][2]['sha256'] = physical.digest(self.binding_contract)
        self.resave_binding(bound)
        result = self.assert_blocked()
        self.assertIn('contract differs', str(result['physical_admission']))

    def test_fresh_readback_exact_bit_identity_required(self):
        mutated = deepcopy(self.mapped)
        mutated['modules']['n2d_asic_soc']['netnames']['unused'] = {'bits': [1000]}
        self.replace_output('mapped-readback.json', json.dumps(mutated))
        result = self.assert_blocked()
        self.assertIn('exact bit identity', str(result['physical_admission']))

    def test_readback_completion_exit_and_finite_script(self):
        self.replace_output('readback.log', 'N2A_PHYSICAL_READBACK_COMPLETE n2d\ninterrupted\n')
        self.assert_blocked()
        self.replace_output('readback.log', 'N2A_PHYSICAL_READBACK_COMPLETE n2d\n')
        self.replace_output('readback-exit-status.txt', '1\n')
        self.assert_blocked()
        self.replace_output('readback-exit-status.txt', '0\n')
        script = Path(self.lock['files']['readback_producer']['path'])
        script.write_text(script.read_text().replace('hierarchy -check', 'opt\nhierarchy -check'))
        self.lock['files']['readback_producer'] = physical.record(script)
        self.save()
        self.assert_blocked()

    def test_facts_project_profile_and_malformed_rows(self):
        for project in ('n2d', 'n2l'):
            rows = physical_facts(project)
            result = physical.facts(fact_text(rows), project=project, top=rows['top'])
            self.assertEqual('ideal', result['clock_mode'])
        text = fact_text(physical_facts())
        for bad in (text + 'cells\t2\n', text.replace('cells\t2', 'cells\tnan'), text + 'unknown\t0\n'):
            with self.assertRaises(ValueError):
                physical.facts(bad, project='n2d', top='n2d_asic_soc')


if __name__ == '__main__':
    unittest.main()
