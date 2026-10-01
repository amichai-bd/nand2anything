"""Finite synthetic full-fit inventory checks, never native acceptance."""
import hashlib,json
from pathlib import Path
import unittest

from src.nand2linux.tools.rtl_mapping import historical_bytes

from src.nand2linux.tools.cached_full_warnings import match_inventory
from src.nand2linux.tools.cached_warnings import WarningMismatch

ROOT=Path(__file__).resolve().parents[3]
CFG=ROOT/'src/nand2linux/cfg/cached'


class CachedFullWarningsTests(unittest.TestCase):
    def setUp(self):
        self.c=json.loads((CFG/'quartus_full_warnings.json').read_text())
        self.lines=[f"Warning ({r['code']}): {r['message']}" for r in self.c['subjects']]
        self.text='Info: Version 25.1std.0 Build 1129 exact-test\n'+'\n'.join(self.lines)+'\n'
        self.text+='Info (293000): Quartus Prime Full Compilation was successful. 0 errors, 91 warnings\n'
        self.prefix='//wsl.localhost/Ubuntu/one-exact-tree/'

    def check(self,text,**kw):
        return match_inventory(self.c,text,returncode=kw.get('returncode',0),stage_prefix=kw.get('stage_prefix',self.prefix))

    def test_positive_stays_pending_and_counts_roles_pins(self):
        result=self.check(self.text)
        self.assertEqual(result['status'],'EXACT_INVENTORY_MATCH_ACCEPTANCE_PENDING')
        self.assertTrue(result['unresolved_acceptance'])
        self.assertEqual(sum(self.c['counts'].values()),91)
        self.assertEqual(sum(r.get('role')=='CPU_SINGLE_CLOCK' for r in self.c['subjects']),8)
        self.assertEqual(sum(r.get('role')=='PIXEL_DUAL_CLOCK' for r in self.c['subjects']),8)
        pins=self.c['effective_current_strength_pins']
        self.assertEqual(len({r['name'] for r in pins}),64)
        self.assertTrue(all(r['current_mA']==8 and not r['explicit_strength'] for r in pins))
        self.assertEqual(len({r['name'] for r in self.c['voltage_sensitive_pins']}),22)

    def test_all55_mapping_and_historical_source_hashes(self):
        old=json.loads((CFG/'quartus_elaboration_warnings.json').read_text())
        self.assertEqual([(r['code'],r['message']) for r in old['subjects']],
                         [(r['code'],r['message']) for r in self.c['subjects'][:55]])
        self.assertEqual(len(self.c['source_inputs']),47)
        for row in self.c['source_inputs']:
            if row['path'].endswith('/n2l_boot_rom.hex'):continue # generated ROM is bound in retained gate, not rebuilt here
            self.assertEqual(hashlib.sha256(historical_bytes(row['path'])).hexdigest(),row['sha256'])

    def test_each_of91_missing_changed_duplicate_rejects(self):
        for line in self.lines:
            for bad in (self.text.replace(line+'\n','',1),self.text.replace(line,line+' altered',1),self.text+line+'\n'):
                with self.assertRaises(WarningMismatch):self.check(bad)
        shuffled=self.text.replace(self.lines[0]+'\n'+self.lines[1],self.lines[1]+'\n'+self.lines[0],1)
        with self.assertRaises(WarningMismatch):self.check(shuffled)

    def test_new_error_critical_summary_tool_and_fatal_exit(self):
        for extra in ('Warning (999): new','Warning: malformed','%Warning-NEW: bad',
                      'Critical Warning (1): bad','Error (1): bad','Internal Error: bad','%Error: bad'):
            with self.assertRaises(WarningMismatch):self.check(self.text+extra+'\n')
        for bad in (self.text.replace('91 warnings','90 warnings'),self.text.replace('0 errors','1 errors'),
                    self.text.replace('25.1std.0','25.2std.0'),self.text+self.text.splitlines()[-1]+'\n'):
            with self.assertRaises(WarningMismatch):self.check(bad)
        with self.assertRaises(WarningMismatch):self.check(self.text,returncode=1)

    def test_exact_prefix_no_other_path_normalization(self):
        text=self.text.replace('File: src/','File: '+self.prefix+'src/')
        self.assertEqual(self.check(text)['warnings'],91)
        for prefix in ('','//wrong-tree/'):
            with self.assertRaises(WarningMismatch):self.check(text,stage_prefix=prefix)


if __name__=='__main__':unittest.main()
