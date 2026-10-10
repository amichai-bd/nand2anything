"""Exact atomic-only307 diagnostics, not a project-wide package waiver."""
import copy
import hashlib
import json
from pathlib import Path
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/memory/n2l_atomic_boundary_lint.v'
CONTROL_SHA = 'bfaaea5e4d240c40ae377d0e774473e6ad93a64ead91c3089e5800599dbf2a26'
# The closure includes the Q105 port and READ/WAIT/MODIFY timing.
# These pins bind the lint input, not a behavioral PASS.
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = {
    'src/nand2linux/rtl/core/n2l_pkg.sv': '111c6c22fb31527d305b407ee9ec79219476eb6d6656ede7d6d8c0597f340053',
    'src/nand2linux/rtl/ls/n2l_atomic.sv': 'f8c94213d5765596a822474254419965bdd3cd98b1dda3a3722c3396e19041b4',
    'src/nand2linux/dv/memory/n2l_atomic_boundary_fixture.sv': '9793a5afe479c84b62927b21c7de629fc454d5c93b5fa4e69bc4ba31ba8566de',
    'src/common/rtl/macros.vh': '6012fe80b2e8ad2f2db612481774e28d6583385ece81374b2b491e99aca3bebd',
    'src/common/rtl/assertion_macros.vh': 'cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210',
}


def rules(text):
    rows = []
    for line in text.splitlines():
        if line.startswith('//') or line == '`verilator_config': continue
        t = shlex.split(line)
        assert len(t) == 7 and t[0] == 'lint_off' and t[1::2] == ['-rule','-file','-match']
        rows.append((t[2],t[4],t[6]))
    return rows


def check_control(text):
    assert hashlib.sha256(text.encode()).hexdigest() == CONTROL_SHA
    rows = rules(text)
    assert len(rows) == len(set(rows)) == 620
    for a,b in zip(rows[::2],rows[1::2]):
        assert a[1] == 'src/nand2linux/rtl/core/n2l_pkg.sv'
        assert b == (a[0], '*/' + a[1], a[2])
        assert a[0] in ('UNUSEDPARAM','UNUSEDSIGNAL')
        assert a[2].startswith('*') and a[2].endswith('*')
        assert '*' not in a[2][1:-1] and '?' not in a[2]
    return rows


def check(targets, reader):
    check_control(reader(CONTROL).decode())
    assert [name for name,t in targets.items() if CONTROL in t['sources']] == ['n2l_atomic_boundary']
    t = targets['n2l_atomic_boundary']
    assert t['sources'] == [CONTROL] + list(PINS)[:3]
    assert (t['kind'], t['top'], t['test_module'], t['testcase'], t['clock_hz'],
            t['max_cycles'], t['timeout_seconds'], t['default_seed'], t['public_depth']) == (
        'cocotb', 'n2l_atomic_boundary_fixture', 'src.nand2linux.dv.memory.test_atomic_boundary',
        'atomic_boundary', 25000000, 2000, 60, 85, 1)
    assert set(t) == {'kind','description','top','sources','test_module','testcase',
                      'clock_hz','max_cycles','timeout_seconds','default_seed','public_depth'}
    for path,digest in PINS.items():
        assert hashlib.sha256(reader(path)).hexdigest() == digest, path


class AtomicBoundaryLint(unittest.TestCase):
    def setUp(self):
        self.targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.reader = lambda p: (ROOT/p).read_bytes()

    def test_exact_source_control_and_target(self):
        check(self.targets,self.reader)

    def test_exact_delta_from_mmu_inventory(self):
        current = set(check_control(self.reader(CONTROL).decode())[::2])
        old = set(rules(self.reader('src/nand2linux/dv/memory/n2l_mmu_epoch_lint.v').decode())[::2])
        added = {'SV32_VPN1_MSB','SV32_VPN1_LSB','SV32_PTE_V_BIT',
                 'SV32_PPN_UNREACHABLE_LSB','SV32_VPN0_W','TLB_ENTRIES'}
        self.assertEqual(current-old, {('UNUSEDPARAM',list(PINS)[0],f"*Parameter is not used: '{name}'*") for name in added})
        removed = old-current
        self.assertIn(('UNUSEDPARAM',list(PINS)[0],"*Parameter is not used: 'RV_SC_FAILURE_CODE'*"),removed)
        mailbox = {'N2L_MAILBOX_CAPABILITY_OFFSET', 'N2L_MAILBOX_OFFSET_OFFSET', 'N2L_MAILBOX_SHA256_OFFSET', 'N2L_MAILBOX_NAME_OFFSET', 'N2L_MAILBOX_ACK_OFFSET', 'N2L_MAILBOX_PLIC_SOURCE', 'N2L_MAILBOX_STATUS_OFFSET', 'N2L_MAILBOX_SIZE_OFFSET', 'N2L_MAILBOX_SEQ_OFFSET', 'N2L_MAILBOX_CAPABILITY_VALUE'}
        extra = {('UNUSEDPARAM',list(PINS)[0],f"*Parameter is not used: '{name}'*") for name in mailbox}
        self.assertTrue(extra <= current & old)
        # #301 pruned the dead csr_mmu_Q102H[28] pair from the MMU control (5 -> 4, 4 -> 3)
        self.assertEqual(len(removed),4)
        self.assertEqual(sum(path.endswith(('n2l_mmu.sv','n2l_tlb.sv')) for _,path,_ in removed),3)

    def test_changed_missing_duplicate_widened_wrong_path_rejected(self):
        text = self.reader(CONTROL).decode()
        lines = text.splitlines(keepends=True)
        for bad in (text.replace('UNUSEDPARAM','WIDTH',1), ''.join(lines[:-1]),
                    text+lines[-1], text.replace('*/src/','*src/',1),
                    text.replace("'RV_REG_ZERO'","'*'",1),
                    text.replace('n2l_pkg.sv','n2l_atomic.sv',1)):
            with self.assertRaises(AssertionError): check_control(bad)

    def test_each_source_and_header_drift_rejected(self):
        for path in PINS:
            with self.subTest(path=path),self.assertRaises(AssertionError):
                check(self.targets,lambda p: self.reader(p)+(b'\n' if p==path else b''))

    def test_target_membership_order_budget_and_suppression_drift_rejected(self):
        for field,value in [('top','other'),('max_cycles',2001),('timeout_seconds',61),
                            ('clock_hz',12500000),('default_seed',86),('public_depth',2),
                            ('build_args',['-Wno-fatal'])]:
            bad = copy.deepcopy(self.targets);bad['n2l_atomic_boundary'][field]=value
            with self.subTest(field=field),self.assertRaises(AssertionError): check(bad,self.reader)
        bad = copy.deepcopy(self.targets);bad['n2l_mmu_epoch']['sources'].insert(0,CONTROL)
        with self.assertRaises(AssertionError): check(bad,self.reader)
        bad = copy.deepcopy(self.targets);bad['n2l_atomic_boundary']['sources'].reverse()
        with self.assertRaises(AssertionError): check(bad,self.reader)


if __name__ == '__main__': unittest.main()
