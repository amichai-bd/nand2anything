"""Tiny synthetic schema3 protocol tests; never qualify full-product evidence."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from tools.asic.soc_baseline import bindings, evaluate, physical as base, physical_preservation as p
from tools.asic.tests import test_soc_physical_evaluate as exact_tests
from tools.asic.tests.test_soc_physical_evaluate import physical_facts, fact_text
from tools.asic.tests.test_soc_timing_bindings import LIBERTY

MACRO = '''library(memory) { cell(MEM) {
 memory(m) { address_width:1; word_width:1; }
 pin(CLK) { direction:input; } pin(A) { direction:input; }
 pin(D) { direction:input; } pin(Q) { direction:output; }
} }'''
EXTRA = '''library(extra) {
 cell(BUF4) { pin(A) { direction:input; } pin(Y) { direction:output; function:"A"; } }
 cell(AND4) { pin(A) { direction:input; } pin(B) { direction:input; }
 pin(Y) { direction:output; function:"B*A"; } }
}'''


class PreservationAdmission(unittest.TestCase):
    def setUp(self):
        f = exact_tests.PhysicalEvaluation()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.fixture = f
        self.out, self.common = f.out, f.lock
        files = self.common['files']
        Path(files['std_liberty']['path']).write_text(LIBERTY+EXTRA)
        Path(files['macro_liberty']['path']).write_text(MACRO)
        for key in ('std_liberty', 'macro_liberty'):
            files[key] = base.record(files[key]['path'])
        gold = deepcopy(f.mapped)
        top = gold['modules']['n2d_asic_soc']
        for cell in top['cells'].values(): cell['connections'].pop('QN')
        for i in range(27): top['ports'][f'i{i}'] = {'direction':'input','bits':[20+i]}
        for i in range(60): top['ports'][f'o{i}'] = {'direction':'output','bits':[12]}
        top['cells'].update(
            mem={'type':'MEM','connections':{'CLK':[2],'A':[201],'D':[11],'Q':[12]}},
            gate={'type':'AND','connections':{'A':[20],'B':[21],'Y':[200]}},
            old_buffer={'type':'BUF','connections':{'A':[200],'Y':[201]}})
        candidate = deepcopy(gold)
        cells = candidate['modules']['n2d_asic_soc']['cells']
        cells.pop('old_buffer')
        cells['gate'] = {'type':'AND4','connections':{'A':[21],'B':[20],'Y':[200]}}
        cells['new_buffer'] = {'type':'BUF4','connections':{'A':[200],'Y':[202]}}
        cells['mem']['connections']['A'] = [202]
        cells['tie'] = {'type':'TIE','connections':{'Y':[203]}}
        self.gold, self.candidate = gold, candidate
        f.binding_json.write_text(json.dumps(gold))
        (self.out/'mapped-readback.json').write_text(json.dumps(gold))
        models = bindings.liberty_models(LIBERTY+EXTRA)
        models.update(bindings.liberty_models(MACRO))
        bound = bindings.bind(gold, f.contract, models)
        paths = [f.binding_json,Path(files['mapped_verilog']['path']),f.binding_contract,
                 Path(files['std_liberty']['path']),Path(files['macro_liberty']['path'])]
        bound['inputs'] = [{'path':str(path),'sha256':base.digest(path)} for path in paths]
        bound['netlist_pair_verification'] = 'Synthetic protocol fixture only'
        Path(files['binding_receipt']['path']).write_text(json.dumps(bound))
        Path(files['bindings']['path']).write_text(bindings.binding_tcl(bound))
        for key in ('binding_receipt','bindings'): files[key] = base.record(files[key]['path'])
        (self.out/'input-lock.json').write_text(json.dumps(self.common))
        (self.out/'candidate').mkdir()
        (self.out/'candidate/readback.ys').write_text(p.candidate_readback(self.common,self.out))
        (self.out/'candidate/lef.tcl').write_text(p.candidate_lef(self.common,self.out))
        (self.out/'candidate/mapped-readback.json').write_text(json.dumps(candidate))
        (self.out/'candidate/readback.log').write_text('N2A_PHYSICAL_READBACK_COMPLETE n2d\n')
        (self.out/'candidate/readback-exit-status.txt').write_text('0\n')
        (self.out/'candidate/lef.log').write_text('N2A_CANDIDATE_LEF_COMPLETE n2d\n')
        (self.out/'candidate/lef-exit-status.txt').write_text('0\n')
        (self.out/'physical.v').write_text('different candidate graph; synthetic protocol only\n')
        for name in ('physical-masters.txt','candidate/independent-masters.txt'):
            (self.out/name).write_text('same candidate-used resized master geometry\n')
        rows = physical_facts()
        rows.update(cells=6,standard_cells=5,placed_standard_cells=5)
        (self.out/'physical-facts.tsv').write_text(fact_text(rows))
        self.lock = {'schema':p.LOCK_SCHEMA,'common':base.record(self.out/'input-lock.json'),
            'files':{key:base.record(path) for key,path in {
                'preservation_python':Path(p.__file__),'proof_python':Path(p.preserve_graph.__file__),
                'candidate_readback':self.out/'candidate/readback.ys','candidate_lef':self.out/'candidate/lef.tcl'}.items()}}
        self.receipt = {'schema':p.SCHEMA,'project':'n2d','stage':base.STAGE,'top':'n2d_asic_soc',
            'exit_status':{key:0 for key in ('readback','reference','physical','candidate/readback','candidate/lef')},
            'observed':base.facts(fact_text(rows),project='n2d',top='n2d_asic_soc')}
        self.write_proof_inputs()
        (self.out/'preservation.json').write_text(json.dumps(p.recompute_proof(self.common,self.out)))
        self.save()

    def write_proof_inputs(self):
        (self.out/'preservation-inputs.json').write_text(json.dumps(p.proof_inputs(self.common,self.out)))

    def save(self):
        (self.out/'input-lock.json').write_text(json.dumps(self.common))
        self.lock['common'] = base.record(self.out/'input-lock.json')
        path = self.out/'preservation-lock.json'
        path.write_text(json.dumps(self.lock))
        self.receipt['lock'] = base.record(path)
        self.receipt['outputs'] = {name:base.record(self.out/name) for name in p.OUTPUTS}
        self.path = self.out/'physical-preservation-stage.json'
        self.path.write_text(json.dumps(self.receipt))

    def verify(self):
        return p.verify_receipt(self.path,project='n2d',stage=base.STAGE,
                                report=self.fixture.report,expanded_sdc=self.fixture.sdc)

    def test_positive_recomputed_transform_with_changed_master(self):
        result = self.verify()
        self.assertEqual('pass',result['status'])
        self.assertEqual('bounded_preservation',result['graph_admission'])
        self.assertEqual([{'instance':'gate','before':'AND','after':'AND4'}],result['preservation']['resized'])
        self.assertFalse(result['preservation']['qualified_physical_stage'])
        self.assertNotEqual((self.out/'reference.v').read_bytes(),(self.out/'physical.v').read_bytes())
        self.assertNotEqual((self.out/'reference-masters.txt').read_bytes(),(self.out/'physical-masters.txt').read_bytes())

    def test_schema2_cannot_accept_schema3_or_changed_graph(self):
        with self.assertRaisesRegex(ValueError,'Unsupported physical stage'):
            base.verify_receipt(self.path,project='n2d',stage=base.STAGE,
                                report=self.fixture.report,expanded_sdc=self.fixture.sdc)

    def test_schema3_relabelled_schema2_cannot_bypass_either_verifier(self):
        self.receipt['schema']=base.SCHEMA
        self.save()
        with self.assertRaisesRegex(ValueError,'Unsupported preservation schema'):
            self.verify()
        with self.assertRaises((ValueError,KeyError)):
            base.verify_receipt(self.path,project='n2d',stage=base.STAGE,
                                report=self.fixture.report,expanded_sdc=self.fixture.sdc)
        result=evaluate.evaluate(self.fixture.report,self.fixture.sdc,project='n2d',stage=base.STAGE,
            expected_completion='N2A_PHYSICAL_REFERENCE_STA_COMPLETE n2d',exit_status=0,physical_receipt=self.path)
        self.assertEqual('blocked',result['physical_admission']['status'])
        self.assertEqual('blocked',result['timing']['status'])
        # Even an explicit schema2 projection cannot accept changed geometry/graph.
        projected=deepcopy(self.receipt)
        projected['lock']=base.record(self.out/'input-lock.json')
        projected['outputs']={key:projected['outputs'][key] for key in base.OUTPUTS}
        projected['exit_status']={key:0 for key in ('readback','reference','physical')}
        path=self.out/'relabelled-schema2.json';path.write_text(json.dumps(projected))
        with self.assertRaisesRegex(ValueError,'master pin/geometry differs|signal graph differs'):
            base.verify_receipt(path,project='n2d',stage=base.STAGE,
                                report=self.fixture.report,expanded_sdc=self.fixture.sdc)

    def test_stale_proof_candidate_and_input_hashes(self):
        for name in ('candidate/mapped-readback.json','preservation.json','preservation-inputs.json'):
            path=self.out/name;original=path.read_bytes()
            try:
                path.write_bytes(original+b' ')
                with self.subTest(name=name),self.assertRaisesRegex(ValueError,'Stale/missing'):
                    self.verify()
            finally:path.write_bytes(original)
        for key in self.lock['files']:
            old=self.lock['files'][key]['sha256'];self.lock['files'][key]['sha256']='0'*64;self.save()
            with self.subTest(key=key),self.assertRaises(ValueError):self.verify()
            self.lock['files'][key]['sha256']=old;self.save()

    def test_forged_self_consistent_pass_receipt_is_recomputed(self):
        path=self.out/'preservation.json';proof=json.loads(path.read_text())
        proof['resized']=[];path.write_text(json.dumps(proof));self.save()
        with self.assertRaisesRegex(ValueError,'full recomputation'):self.verify()

    def test_swapped_or_wrong_authoritative_proof_inputs(self):
        original=p.proof_inputs(self.common,self.out)
        variants=[]
        swapped=deepcopy(original);swapped['reference_json'],swapped['candidate_json']=swapped['candidate_json'],swapped['reference_json'];variants.append(swapped)
        wrong_macro=deepcopy(original);wrong_macro['macro_masters']=[];variants.append(wrong_macro)
        wrong_lib=deepcopy(original);wrong_lib['liberty'].reverse();variants.append(wrong_lib)
        wrong_contract=deepcopy(original);wrong_contract['contract']=deepcopy(wrong_contract['reference_json']);variants.append(wrong_contract)
        for wrong in variants:
            (self.out/'preservation-inputs.json').write_text(json.dumps(wrong));self.save()
            with self.subTest(wrong=wrong),self.assertRaisesRegex(ValueError,'authoritative producer inputs'):self.verify()

    def test_candidate_changed_reset_rejected_even_after_hash_refresh(self):
        changed=deepcopy(self.candidate);changed['modules']['n2d_asic_soc']['cells']['first']['connections']['RN']=[3]
        (self.out/'candidate/mapped-readback.json').write_text(json.dumps(changed))
        self.write_proof_inputs();self.save()
        with self.assertRaisesRegex(ValueError,'connectivity'):self.verify()

    def test_changed_master_geometry_is_not_waived(self):
        (self.out/'candidate/independent-masters.txt').write_text('different resized master width\n');self.save()
        with self.assertRaisesRegex(ValueError,'master geometry'):self.verify()

    def test_finite_candidate_scripts_and_source_roles(self):
        for key,name,old,new in (
            ('candidate_readback','candidate/readback.ys','physical.v','reference.v'),
            ('candidate_lef','candidate/lef.tcl','source ','# skipped source ')):
            path=self.out/name;original=path.read_text()
            path.write_text(original.replace(old,new));self.lock['files'][key]=base.record(path);self.save()
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'finite'):self.verify()
            path.write_text(original);self.lock['files'][key]=base.record(path);self.save()

    def test_incomplete_candidate_producers_reject(self):
        for name,text in [('candidate/readback-exit-status.txt','1\n'),('candidate/lef.log','incomplete\n')]:
            path=self.out/name;original=path.read_text();path.write_text(text);self.save()
            with self.subTest(name=name),self.assertRaises(ValueError):self.verify()
            path.write_text(original);self.save()

    def test_stage_clock_rc_and_retained_reference_guards(self):
        for stage in ('placed_ideal_clocks_placement_estimated_rc','routed_extracted_rc'):
            with self.subTest(stage=stage),self.assertRaises(ValueError):
                p.verify_receipt(self.path,project='n2d',stage=stage,report=self.fixture.report,expanded_sdc=self.fixture.sdc)
        (self.out/'physical-before.sdc').write_text('current_design n2d_asic_soc\nset_false_path -from [all_inputs]\n');self.save()
        with self.assertRaisesRegex(ValueError,'Retained constraints'):self.verify()

    def test_actual_rc_and_clock_facts_are_never_waived(self):
        original=(self.out/'physical-facts.tsv').read_text()
        for before,after in [('signal_special_wires\t0','signal_special_wires\t1'),
                             ('odb_cap_nodes\t0','odb_cap_nodes\t1'),
                             ('clock.core\tideal','clock.core\tpropagated')]:
            (self.out/'physical-facts.tsv').write_text(original.replace(before,after));self.save()
            with self.subTest(after=after),self.assertRaisesRegex(ValueError,'routing/parasitic|observed ideal clocks'):
                self.verify()
        (self.out/'physical-facts.tsv').write_text(original);self.save()

    def test_actual_inventory_must_cover_preserved_graph(self):
        rows=physical_facts();rows.update(cells=7,standard_cells=6,placed_standard_cells=6)
        (self.out/'physical-facts.tsv').write_text(fact_text(rows))
        self.receipt['observed']=base.facts(fact_text(rows),project='n2d',top='n2d_asic_soc');self.save()
        with self.assertRaisesRegex(ValueError,'database inventory'):self.verify()

    def test_serial_run_requires_all_five_producers(self):
        modes=('readback','reference','physical','candidate/readback','candidate/lef')
        logs={mode:(self.out/f'{mode}.log').read_text() for mode in modes}
        for mode in modes:(self.out/f'{mode}.log').unlink()
        seen=[]
        def execute(command,*,stdout,**kwargs):
            suffix=Path(command[-1]).relative_to(self.out).with_suffix('').as_posix()
            seen.append(suffix);stdout.write(logs[suffix]);return SimpleNamespace(returncode=0)
        with patch.object(p,'initialize',return_value=(self.out,self.lock,self.out/'preservation-lock.json')), \
                patch.object(p.subprocess,'run',side_effect=execute),patch('builtins.print'):
            p.run(SimpleNamespace(timeout_seconds=1))
        self.assertEqual(list(modes),seen)

    def test_common_evaluator_dispatches_schema3_without_relabeling(self):
        result=evaluate.evaluate(self.fixture.report,self.fixture.sdc,project='n2d',stage=base.STAGE,
            expected_completion='N2A_PHYSICAL_REFERENCE_STA_COMPLETE n2d',exit_status=0,physical_receipt=self.path)
        self.assertEqual('pass',result['gate'])
        self.assertEqual('bounded_preservation',result['physical_admission']['graph_admission'])
        self.assertIn('bounded-preserved',result['scope'])


if __name__=='__main__':unittest.main()
