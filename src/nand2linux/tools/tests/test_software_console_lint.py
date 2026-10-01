"""Software target-only exact reset hierarchy plus unchanged halt controls."""
import copy
import hashlib
import json
from pathlib import Path
import unittest
from .test_reset_reservation_lint import PINS as HALT_PINS
from .test_rtl_paths import HALT_LINT, HALT_LINT_SHA256

ROOT=Path(__file__).resolve().parents[4]
NAME='n2l_software_console'
CONTROL='src/nand2linux/dv/input/n2l_software_console_lint.v'
WRAPPER='src/nand2linux/dv/input/n2l_software_console_fixture.sv'
JTAG_KEYBOARD='src/nand2linux/rtl/other/n2l_jtag_keyboard.sv'
JTAG_LINT='src/nand2linux/dv/input/n2l_jtag_soc_lint.v'
META={'kind': 'cocotb', 'description': 'CPU software VGA text/font byte lanes and six physical PS2 frames through source-2 PLIC with full retirement and coherent signature', 'top': 'n2l_software_console_fixture', 'clock_hz': 25000000, 'timeout_seconds': 120, 'test_module': 'src.nand2linux.dv.input.test_software_console', 'testcase': 'software_console', 'default_seed': 74, 'max_cycles': 147053, 'public_depth': 1}
# #161 (UART host bridge): closure gains the three bridge sources and re-pins n2l_ps2/n2l_soc;
# the software-console control itself is unchanged.
# #167 (shared host window): n2l_hostwin.sv joins the closure right after n2l_hostbridge.sv, one more
# TIMESCALEMOD waiver pair in the control, and n2l_pkg (hostwin/mailbox constants and predicates),
# n2l_bus (hostwin/mailbox arms), n2l_hostbridge(_pkg) (WRITE op) and n2l_soc (u_n2l_hostwin, PLIC
# source 3) are re-pinned.
# JTAG-01 (84ba8942) added n2a_reset_sync.sv, n2l_jtag_keyboard.sv and n2l_jtag_soc_lint.v to the
# closure after n2l_soc.sv and changed n2l_ps2, n2l_hostbridge(_pkg), n2l_soc and the fixtures; the
# control and its waivers are unchanged. Values re-derived from that commit's tree (LINT-PIN-01).
CLOSURE_SHA = 'ffd60b0d017800ced6f77e0e56e75056d4bc717c968835d70f0828446e6d7fdf'
CONTROL_SHA='0ee7f971e1ab8df3c5ea159a30361183bf59e28cfee9ccb91cb3bc11aacdad5a'
RUNTIME={'src/nand2linux/dv/input/software_console.py': 'ea5ced6ed7d6124c1c65a20c864f82b1a2f75f6ff4cb171a50358a283975d7e3', 'src/nand2linux/dv/input/software_console_driver.py': 'c248ed13f3f6647c286898803f352fd41247537d3b92636b1461f0ea48415903', 'src/nand2linux/dv/input/test_software_console.py': 'af1f829b778630c20961d0c6908f421061f8b2986eaebd2b0b371a651a4c500c', 'src/nand2linux/dv/input/ps2_model.py': '964f830c5f623db73be722f075e7c7a25286e91abd687e3a14f21d25f2f032bf', 'src/nand2linux/dv/input/ps2_bus_model.py': 'c4b4f3701b70c749dfec050dddf92731570ded1895a99e25d8d59592e9abc218', 'src/nand2linux/dv/platform/linux_driver.py': '3852771a0cc635aa3e16860b5a1f0f7f998076cc2b85130ea80a9c21ac42af0b', 'src/nand2linux/dv/platform/canonical_baremetal.py': 'b43ca7b677b82c2f289394623617aa789e57db0419238ca4f90cc15462aaff9e'}

def check(targets,read):
    target=copy.deepcopy(targets[NAME]);sources=target.pop('sources')
    assert target==META
    halt=[p for p in HALT_PINS if p.endswith('.sv')]
    halt.insert(halt.index(JTAG_KEYBOARD)+1,JTAG_LINT)
    assert sources==[HALT_LINT,CONTROL]+halt+[WRAPPER]
    assert [n for n,t in targets.items() if CONTROL in t['sources']]==[NAME]
    assert hashlib.sha256(read(HALT_LINT)).hexdigest()==HALT_LINT_SHA256
    assert hashlib.sha256(read(CONTROL)).hexdigest()==CONTROL_SHA
    paths=sources[2:]+['src/common/rtl/macros.vh','src/common/rtl/assertion_macros.vh']
    bindings=[[p,hashlib.sha256(read(p)).hexdigest()] for p in paths]
    assert hashlib.sha256(json.dumps(bindings,separators=(',',':')).encode()).hexdigest()==CLOSURE_SHA
    for p,digest in RUNTIME.items():assert hashlib.sha256(read(p)).hexdigest()==digest,p

class SoftwareAdmission(unittest.TestCase):
    def setUp(self):
        self.targets=json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.read=lambda p:(ROOT/p).read_bytes()

    def test_exact_admission(self):check(self.targets,self.read)

    def test_source_runtime_and_control_drift(self):
        paths=self.targets[NAME]['sources']+list(RUNTIME)+['src/common/rtl/macros.vh','src/common/rtl/assertion_macros.vh']
        for p in paths:
            with self.subTest(path=p),self.assertRaises(AssertionError):
                check(self.targets,lambda q:self.read(q)+(b' ' if q==p else b''))

    def test_metadata_order_and_extra_consumer(self):
        for key,value in [('max_cycles',147054),('default_seed',85),('timeout_seconds',121),
                          ('top','n2l_halt_fixture'),('public_depth',2),('defines',['BAD']),
                          ('testcase','other'),('clock_hz',12500000)]:
            bad=copy.deepcopy(self.targets);bad[NAME][key]=value
            with self.assertRaises(AssertionError):check(bad,self.read)
        bad=copy.deepcopy(self.targets);bad[NAME]['sources'].reverse()
        with self.assertRaises(AssertionError):check(bad,self.read)
        bad=copy.deepcopy(self.targets);bad['n2l_ps2_soc_fault']['sources'].insert(0,CONTROL)
        with self.assertRaises(AssertionError):check(bad,self.read)

    def test_exact_reset_subject_not_category_waiver(self):
        text=self.read(CONTROL).decode()
        lines=[l for l in text.splitlines() if l.startswith('lint_off')]
        self.assertEqual(len(lines),2)
        message="Signal flopped as both synchronous and async: 'n2l_software_console_fixture.u_fixture.u_n2l_soc.rst_func_i'"
        self.assertEqual(lines,[f'lint_off -rule SYNCASYNCNET -file "{prefix}src/nand2linux/rtl/other/n2l_soc.sv" -match "{message}"' for prefix in ('','*/')])
        for bad in (text.replace(message,'*'),text.replace('SYNCASYNCNET','UNUSEDSIGNAL'),
                    text.replace('n2l_soc.sv','*.sv'),text.replace('u_fixture','u_other'),
                    text+lines[0]+'\n',text.replace(lines[0]+'\n','')):
            with self.assertRaises(AssertionError):
                check(self.targets,lambda p:bad.encode() if p==CONTROL else self.read(p))
