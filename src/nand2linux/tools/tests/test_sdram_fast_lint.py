"""Source/closure-bound #361 admission, without category or subject widening."""
import copy
import fnmatch
import hashlib
import json
from pathlib import Path
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/memory/n2l_sdram_fast_lint.v'
MANIFEST = Path(__file__).with_name('sdram_fast_lint_admission.json')
SUBJECTS = {
    'src/nand2linux/dv/memory/n2l_sdram_board_fixture.sv': ['n2l_sdram_board_fixture.rst'],
    'src/nand2linux/dv/memory/n2l_sdram_fast_fixture.sv': ['n2l_sdram_fast_fixture.qualified_rst'],
    'src/nand2linux/dv/performance/n2l_perf_fixture.sv': ['n2l_perf_fixture.rst'],
    'src/nand2linux/dv/platform/n2l_halt_fixture.sv': [
        'n2l_perf_fixture.u_fixture.soc_rst', 'n2l_halt_fixture.soc_rst', 'n2l_halt_fixture.rst'],
    'src/nand2linux/dv/memory/n2l_boot_dma_pin_fixture.sv': [
        'n2l_boot_dma_pin_fixture.rst', 'n2l_boot_dma_pin_fixture.g_fast_memory.unused_rst'],
    'src/nand2linux/dv/memory/n2l_boot_dma_soc_fixture.sv': [
        'n2l_boot_dma_soc_fixture.soc_rst', 'n2l_boot_dma_soc_fixture.rst'],
    # #362 FAST SoC response FFs: async functional reset plus SVA disable.
    'src/nand2linux/rtl/ls/n2l_mc_crossing.sv': [
        'n2l_perf_fixture.u_fixture.u_n2l_soc.g_mc_crossing.u_mc_crossing.response_reset',
        'n2l_boot_dma_soc_fixture.u_soc.g_mc_crossing.u_mc_crossing.response_reset',
        'n2l_halt_fixture.u_n2l_soc.g_mc_crossing.u_mc_crossing.response_reset'],
}


def rows(text):
    parsed = []
    for line in text.splitlines():
        if not line or line.startswith('//') or line == '`verilator_config':
            continue
        tokens = shlex.split(line)
        assert len(tokens) == 7 and tokens[0] == 'lint_off'
        assert tokens[1::2] == ['-rule', '-file', '-match']
        parsed.append(tuple(tokens[2::2]))
    expected = {('SYNCASYNCNET', spelling,
                 f"*Signal flopped as both synchronous and async: '{subject}'*")
                for path, subjects in SUBJECTS.items() for subject in subjects
                for spelling in (path, '*/'+path)}
    assert len(parsed) == len(set(parsed)) == len(expected)
    assert set(parsed) == expected
    return parsed


def admits(control, rule, path, subject):
    message = f"Signal flopped as both synchronous and async: '{subject}'"
    return any(rule == r and fnmatch.fnmatchcase(path, p) and fnmatch.fnmatchcase(message, m)
               for r,p,m in rows(control))


def check(targets, reader, manifest):
    selected = {name:t for name,t in targets.items() if CONTROL in t.get('sources', [])}
    assert set(selected) == set(manifest['targets'])
    for name, target in selected.items():
        digest = hashlib.sha256(json.dumps(target, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        assert digest == manifest['targets'][name], name
    rows(reader(CONTROL).decode())
    for path, digest in manifest['sources'].items():
        assert hashlib.sha256(reader(path)).hexdigest() == digest, path


class FastAdmission(unittest.TestCase):
    def setUp(self):
        self.targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.reader = lambda path:(ROOT/path).read_bytes()
        self.manifest = json.loads(MANIFEST.read_text())
        self.control = self.reader(CONTROL).decode()

    def test_exact_closure(self):
        check(self.targets,self.reader,self.manifest)

    def test_different_reset_subject_or_declaration_fails(self):
        for path, subjects in SUBJECTS.items():
            for subject in subjects:
                self.assertTrue(admits(self.control,'SYNCASYNCNET',path,subject))
                self.assertTrue(admits(self.control,'SYNCASYNCNET',str(ROOT/path),subject))
                self.assertFalse(admits(self.control,'SYNCASYNCNET',path,subject+'_different'))
                self.assertFalse(admits(self.control,'SYNCASYNCNET',path+'_different',subject))
                self.assertFalse(admits(self.control,'WIDTH',path,subject))

    def test_widened_control_rejected(self):
        for text in (self.control.replace('n2l_sdram_board_fixture.rst','*'),
                     self.control.replace('n2l_sdram_board_fixture.sv','*'),
                     self.control.replace('SYNCASYNCNET','WIDTH'),self.control+self.control.splitlines()[-1]):
            with self.subTest(text=text[-70:]),self.assertRaises(AssertionError):rows(text)

    def test_each_source_and_header_drift_rejected(self):
        for path in self.manifest['sources']:
            with self.subTest(path=path),self.assertRaises(AssertionError):
                check(self.targets,lambda p:self.reader(p)+(b'\n' if p==path else b''),self.manifest)

    def test_composition_drift_rejected(self):
        for name in self.manifest['targets']:
            bad=copy.deepcopy(self.targets);bad[name]['parameters']={'SDRAM_FAST':0}
            with self.subTest(target=name),self.assertRaises(AssertionError):
                check(bad,self.reader,self.manifest)
        bad=copy.deepcopy(self.targets);bad['unqualified']=copy.deepcopy(next(iter(self.targets.values())))
        bad['unqualified']['sources']=[CONTROL]
        with self.assertRaises(AssertionError):check(bad,self.reader,self.manifest)


if __name__=='__main__':
    unittest.main()
