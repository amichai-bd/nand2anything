"""Pure candidate-contract tests. Synthetic streams are not tool executions."""
import copy
import hashlib
import json
from pathlib import Path
import unittest

from src.nand2linux.tools.rtl_mapping import historical_bytes

from src.nand2linux.tools import cached_warnings as gate

ROOT = Path(__file__).resolve().parents[3]
CFG = ROOT / 'src/nand2linux/cfg/cached'


class LoaderWarningsTests(unittest.TestCase):
    def setUp(self):
        self.original = gate.load_contract(CFG / 'loader_warnings.json')
        self.contract = copy.deepcopy(self.original)
        self.text = ''.join(f'%Warning-{c}: {p}:{n}:{col}: {m}\n' for c,p,n,col,m in
                            (x['subject'] for x in self.contract['warnings']))
        self.contract['stderr_sha256'] = hashlib.sha256(self.text.encode()).hexdigest()

    def test_mapping_and_historical_source_identities(self):
        old = gate.load_contract(CFG / 'verilator_warnings.json')
        before = {tuple(x['subject']): x for x in old['warnings']}
        after = {tuple(x['subject']): x for x in self.original['warnings']}
        self.assertEqual(len(before.keys() & after.keys()),193)
        self.assertEqual(len(after.keys() - before.keys()),68)
        self.assertEqual([s[4] for s in before.keys()-after.keys()],
                         ["Parameter is not used: 'SDRAM_HALF_ADDR_W'"])
        for s in before.keys() & after.keys():
            self.assertEqual(before[s]['source_sha256'],after[s]['source_sha256'])
        for row in self.original['source_inputs']:
            self.assertEqual(hashlib.sha256(historical_bytes(row['path'])).hexdigest(),row['sha256'])
        self.assertEqual(gate.match_diagnostics(self.contract,self.text)['warnings'],261)

    def test_every_subject_sensitive_and_extra_context(self):
        for line in self.text.splitlines():
            for mutation in (self.text.replace(line+'\n','',1),self.text.replace(line,line+' changed',1),self.text+line+'\n'):
                with self.assertRaises(gate.WarningMismatch):
                    gate.match_diagnostics(self.contract,mutation)
        for text in (self.text+'new context\n', self.text+'%Error: real failure\n',
                     self.text+'%Warning-NEW: x.sv:1:1: new\n'):
            with self.assertRaises(gate.WarningMismatch):
                gate.match_diagnostics(self.contract,text)
        for kwargs in ({'returncode':1},{'stdout':'unexpected'}):
            with self.assertRaises(gate.WarningMismatch):
                gate.match_diagnostics(self.contract,self.text,**kwargs)
        with self.assertRaises(gate.WarningMismatch):
            gate.match_diagnostics(self.original,self.text)


class NativeWarningsTests(unittest.TestCase):
    def setUp(self):
        self.contract=json.loads((CFG/'quartus_elaboration_warnings.json').read_text())
        self.prefix='//wsl.localhost/Ubuntu/exact-stage/'
        self.text='Info: Version 25.1std.0 Build 1129\n'
        self.text+=''.join(f"Warning ({r['code']}): {r['message']}\n" for r in self.contract['subjects'])
        self.text+='Info: Quartus Prime Analysis & Elaboration was successful. 0 errors, 55 warnings\n'

    def check(self,text,**kwargs):
        return gate.match_native_diagnostics(self.contract,text,returncode=kwargs.get('returncode',0),
                                              stage_prefix=kwargs.get('stage_prefix',self.prefix))

    def test_exact_and_literal_prefix_only(self):
        self.assertEqual(self.check(self.text)['warnings'],55)
        absolute=self.text.replace('File: src/','File: '+self.prefix+'src/')
        self.assertEqual(self.check(absolute)['warnings'],55)
        with self.assertRaises(gate.WarningMismatch):
            self.check(absolute,stage_prefix='//wrong/')
        for row in self.contract['subjects']:
            if 'path' in row:
                self.assertEqual(hashlib.sha256(historical_bytes(row['path'])).hexdigest(),row['source_sha256'])

    def test_every_native_subject_sensitive(self):
        for row in self.contract['subjects']:
            line=f"Warning ({row['code']}): {row['message']}\n"
            for text in (self.text.replace(line,'',1),self.text+line,self.text.replace(line,line.rstrip()+' changed\n',1)):
                with self.assertRaises(gate.WarningMismatch): self.check(text)

    def test_errors_version_summary_and_unknown_warning(self):
        for extra in ('Error (1): failure','Internal Error: failure','%Error: failure',
                      'Critical Warning (1): failure','Warning: malformed','Warning (123): extra'):
            with self.assertRaises(gate.WarningMismatch): self.check(self.text+extra+'\n')
        for text in (self.text.replace('0 errors','1 errors'),self.text.replace('55 warnings','54 warnings'),
                     self.text.replace('25.1std.0','25.2std.0'),self.text+self.text.splitlines()[-1]+'\n'):
            with self.assertRaises(gate.WarningMismatch): self.check(text)
        with self.assertRaises(gate.WarningMismatch): self.check(self.text,returncode=1)
        with self.assertRaises(gate.WarningMismatch): self.check(self.text,stage_prefix='')


if __name__ == '__main__':
    unittest.main()
