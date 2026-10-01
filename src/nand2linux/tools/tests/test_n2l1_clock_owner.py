"""Clock-owner migration, independent of current hardware's historical ROM pin."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from src.nand2linux.tools import n2l1 as n

ROOT = Path(__file__).resolve().parents[4]


class ClockOwnerTests(unittest.TestCase):
    def setUp(self):
        self.ns = vars(n)

    def test_profile_uses_platform_facts_without_recipe_clock_duplicates(self):
        profile = json.loads(self.ns['CONFIG'].read_text())
        recipe = json.loads((ROOT/'src/nand2linux/cfg/software.json').read_text())
        self.assertNotIn('clock_hz',recipe)
        self.assertNotIn('uart_clock_hz',recipe)
        (ROOT/'workdir').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'workdir') as d:
            path=Path(d)/'profile.json';path.write_text(json.dumps(profile))
            actual=self.ns['load_profile'](path)
            self.assertEqual(actual['fast_divisor'],25)
            self.assertEqual(actual['uart']['clock_source'],'src/nand2linux/cfg/platform.json')
            profile['uart']['clock_source']='src/nand2linux/cfg/software.json'
            path.write_text(json.dumps(profile))
            with self.assertRaisesRegex(ValueError,'canonical platform facts'):
                self.ns['load_profile'](path)

    def test_wrong_platform_clock_is_not_accepted_or_fallback(self):
        original=self.ns['_read']
        def bad(path,*args,**kwargs):
            raw=original(path,*args,**kwargs)
            if Path(path)==self.ns['linux_software'].CONFIG:
                value=json.loads(raw);value['uart_clock_hz']=25000000
                return json.dumps(value).encode()
            return raw
        with patch.dict(self.ns,{'_read':bad}):
            with self.assertRaisesRegex(ValueError,'UART reference clock mismatch'):
                self.ns['load_profile']()

    def test_actual_pure_imports_succeed_without_hardware_evidence(self):
        for module in ('n2l1','n2l_console_loader'):
            run=subprocess.run([sys.executable,'-B','-c',f'from src.nand2linux.tools import {module}'],
                               cwd=ROOT,capture_output=True,text=True,timeout=10)
            self.assertEqual(run.returncode,0,run.stderr)

    def test_current_source_baud_still_checked_after_hash_validation(self):
        original=n._read
        def changed(path,*args,**kwargs):
            raw=original(path,*args,**kwargs)
            if Path(path)==ROOT/'src/nand2linux/sw/firmware/boot_loader.c':
                return raw.replace(b'#define LOADER_BAUD         115200u',
                                   b'#define LOADER_BAUD         115201u')
            return raw
        with patch.object(n,'_read',changed):
            with self.assertRaisesRegex(ValueError,'control baud'):n.load_profile()


if __name__=='__main__':unittest.main()
