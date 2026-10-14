"""Synthetic schema4 admission controls; native/product evidence is separate."""
import json,unittest
from pathlib import Path
from tools.asic.soc_baseline import physical as b, physical_preservation as p, evaluate, placement_rc
from tools.asic.tests import test_soc_physical_preservation as preservation_tests
from tools.asic.tests.test_soc_physical_evaluate import physical_facts,fact_text


def rc(estimated, partial=False):
 rows=['schema\tn2a-native-placement-pi/1','estimated\t'+str(int(estimated))]
 for i in range(5):
  rows += [f'net\tn{i}\tn{i}\t2\t0\t1',f'driver\tn{i}\tgate{i}/X\t'+'\t'.join(['1e-15,2,3e-15' if estimated and not(partial and i==4) else 'none']*4)]
 return '\n'.join(rows)+'\n'

class StageTests(unittest.TestCase):
 write_proof_inputs = preservation_tests.PreservationAdmission.write_proof_inputs
 save = preservation_tests.PreservationAdmission.save

 def setUp(self):
  preservation_tests.PreservationAdmission.setUp(self)
  self.common['stage']=b.RC_STAGE
  self.common['files'].update({key:b.record(Path(b.__file__).with_name(name)) for key,name in [('placement_rc_python','placement_rc.py'),('placement_rc_tcl','placement-rc.tcl')]})
  for mode in ('reference','physical'):
   target=self.out/f'{mode}.tcl';target.write_text(b.producer(self.common,self.out,mode=='physical'))
   self.common['files'][mode+'_producer']=b.record(target)
  self.report=self.fixture.report.replace(b.STAGE,b.RC_STAGE)
  self.sdc=self.fixture.sdc+''.join(f'set_propagated_clock [get_clocks {{{clock}}}]\n' for clock in evaluate.PROFILES['n2d']['clocks'])
  (self.out/'physical.log').write_text(self.report)
  (self.out/'expanded_reference.sdc').write_text(self.sdc)
  (self.out/'physical-common.sdc').write_text(self.fixture.sdc)
  (self.out/'physical-rc-before.tsv').write_text(rc(False))
  (self.out/'physical-rc-after.tsv').write_text(rc(True))
  rows=physical_facts();rows.update(cells=6,standard_cells=5,placed_standard_cells=5)
  rows.update({'clock.'+clock:'propagated' for clock in evaluate.PROFILES['n2d']['clocks']})
  (self.out/'physical-facts.tsv').write_text(fact_text(rows))
  self.receipt.update(schema=p.RC_SCHEMA,stage=b.RC_STAGE,observed=p.observed(self.common,self.out))
  self.save_rc()
 def save_rc(self):
  self.save()
  self.receipt['outputs']={name:b.record(self.out/name) for name in p.stage_outputs(b.RC_STAGE)}
  self.path.write_text(json.dumps(self.receipt))
 def verify_rc(self):
  return p.verify_receipt(self.path,project='n2d',stage=b.RC_STAGE,report=self.report,expanded_sdc=self.sdc)
 def test_new_stage_positive(self):
  result=self.verify_rc();self.assertEqual('pass',result['status']);self.assertEqual('placement_estimated',result['observed']['rc_mode'])
  result=evaluate.evaluate(self.report,self.sdc,project='n2d',stage=b.RC_STAGE,expected_completion='N2A_PHYSICAL_REFERENCE_STA_COMPLETE n2d',exit_status=0,physical_receipt=self.path)
  self.assertEqual('pass',result['gate'],result)
 def test_new_stage_negatives(self):
  cases=[('physical-rc-after.tsv',rc(True,True),'complete'),('physical-rc-before.tsv',rc(True),'estimator'),('physical-facts.tsv',(self.out/'physical-facts.tsv').read_text().replace('propagated','ideal'),'propagated'),('physical-facts.tsv',(self.out/'physical-facts.tsv').read_text().replace('signal_wires\t0','signal_wires\t1'),'routing'),('physical-common.sdc',self.fixture.sdc+'# altered\n','reference')]
  for name,text,pattern in cases:
   f=self.out/name;old=f.read_text();f.write_text(text);self.save_rc()
   try:
    with self.subTest(name=name),self.assertRaisesRegex(ValueError,pattern):self.verify_rc()
   finally:f.write_text(old);self.save_rc()
 def test_propagation_constraints_exact(self):
  for bad in [self.sdc.replace('set_propagated_clock [get_clocks {core}]','set_propagated_clock [get_clocks {other}]'),self.sdc.replace('-period 40','-period 41'),self.sdc+'set_false_path -from [all_inputs]\n',self.sdc+'set_propagated_clock [get_clocks {core}]\n']:
   if bad==self.sdc:continue
   old=self.sdc;self.sdc=bad;(self.out/'expanded_reference.sdc').write_text(bad);self.save_rc()
   try:
    with self.subTest(bad=bad[-80:]),self.assertRaises(ValueError):self.verify_rc()
   finally:self.sdc=old;(self.out/'expanded_reference.sdc').write_text(old);self.save_rc()
 def test_schema_stage_crosslabel_rejected(self):
  self.receipt['schema']=p.SCHEMA;self.save_rc()
  with self.assertRaisesRegex(ValueError,'Unsupported preservation'):self.verify_rc()
  self.receipt['schema']=p.RC_SCHEMA;self.save_rc()
  with self.assertRaisesRegex(ValueError,'Unsupported preservation'):
   p.verify_receipt(self.path,project='n2d',stage=b.STAGE,report=self.report,expanded_sdc=self.sdc)
 def test_schema2_common_stage_crosslabel(self):
  projected=dict(self.receipt);projected.update(schema=b.SCHEMA,stage=b.STAGE,lock=b.record(self.out/'input-lock.json'))
  projected['outputs']={name:projected['outputs'][name] for name in b.OUTPUTS}
  projected['exit_status']={name:0 for name in ('readback','reference','physical')}
  target=self.out/'crosslabel-schema2.json';target.write_text(json.dumps(projected))
  with self.assertRaisesRegex(ValueError,'Physical lock identity differs'):
   b.verify_receipt(target,project='n2d',stage=b.STAGE,report=self.report,expanded_sdc=self.sdc)
 def test_wrong_rc_view_rejected(self):
  wrong=self.out/'wrong-rc.tcl';wrong.write_text('set_wire_rc -resistance 0 -capacitance 0\n');self.common['files']['rc_view']=b.record(wrong);self.save_rc()
  with self.assertRaisesRegex(ValueError,'Wrong common producer/reference input'):self.verify_rc()
 def test_state_semantics_still_recomputed(self):
  changed=json.loads((self.out/'candidate/mapped-readback.json').read_text());changed['modules']['n2d_asic_soc']['cells']['first']['connections']['RN']=[3]
  (self.out/'candidate/mapped-readback.json').write_text(json.dumps(changed));self.write_proof_inputs();self.save_rc()
  with self.assertRaisesRegex(ValueError,'connectivity'):self.verify_rc()

class ParserTests(unittest.TestCase):
 def test_native_rc_finite_controls(self):
  self.assertEqual(5,placement_rc.verify(rc(True),True)['eligible_connected_drivers'])
  for text in [rc(False),rc(True,True),rc(True).replace('1e-15','nan'),rc(True).replace('driver\tn4','driver\tn3')]:
   with self.subTest(text=text[:40]),self.assertRaises(ValueError):placement_rc.verify(text,True)
  with self.assertRaisesRegex(ValueError,'Retained'):placement_rc.verify(rc(True).replace('estimated\t1','estimated\t0'),False)

if __name__ == '__main__':
 unittest.main()
