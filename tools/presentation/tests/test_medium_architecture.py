import json
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
class MediumArchitectureTests(unittest.TestCase):
 def test_project_rows_preserve_independent_metric_values(self):
  data=json.loads((ROOT/'data/complexity-evidence.json').read_text())
  self.assertEqual([(p['rtl_nonblank_lines'],p['rtl_files'],p['fpga_fit']['logic_elements']) for p in data['projects']],[(1043,8,1546),(6243,46,9959),(9295,41,27715),(22749,70,67613)])
  source=(ROOT/'src/medium/shared.tsx').read_text()
  self.assertIn('Project rows, measurement columns',source)
  self.assertIn('280px repeat(3,1fr)',source)
  self.assertIn('File counts are not monotonic',source)
 def test_each_introduction_explains_its_own_architecture(self):
  scenes={s['key']:s for s in json.loads((ROOT/'data/medium-story.json').read_text())['scenes']}
  terms={'tetris':['A and D registers','two clocks per instruction'],'mario':['LR35902','triple frame buffer'],'doom':['six-stage, single-issue, in-order','Backpressure','no SDRAM bandwidth'],'linux':['Sv32','TLBs','queued stores and writebacks','boot DMA']}
  for key,required in terms.items():
   for term in required:self.assertIn(term,scenes[key]['narration'])
   self.assertGreaterEqual(len(scenes[key]['features']),6)
  source=(ROOT/'src/medium/shared.tsx').read_text()
  self.assertIn('MAIN RTL BLOCKS IN THIS IMPLEMENTATION',source)
if __name__=='__main__':unittest.main()
