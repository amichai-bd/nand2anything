"""Canonical literal, M and CSR oracles over the exact qualified halt closure."""
import copy
import hashlib
import json
from pathlib import Path
import unittest
from .test_jtag_soc_lint import CONTROL as JTAG_SOC_LINT, ENDPOINT as JTAG_ENDPOINT
from .test_reset_reservation_lint import PINS
from .test_perf_lint import NAMES as PERF_TARGET_NAMES, SOURCES as PERF_SOURCES
from .test_rtl_paths import (HALT_LINT, HALT_LINT_SHA256, HALT_LINT_TARGET_NAMES,
                             PERF_SOC_TARGET_NAMES, check_halt_lint_control)

ROOT = Path(__file__).resolve().parents[4]
NAME = 'n2l_canonical_baremetal'
META = dict(kind='cocotb',
    description='Canonical relocated12-word RV32I exact architectural tuple and coherent signature',
    top='n2l_halt_fixture', clock_hz=25000000, timeout_seconds=120,
    test_module='src.nand2linux.dv.platform.test_canonical_baremetal',
    testcase='canonical_baremetal_soc', default_seed=85, max_cycles=7864, public_depth=1,
    timescale='1ns/1ps')
TRAP_NAME = 'n2l_canonical_trap_vectors'
TRAP_META = dict(META,
    description='Canonical precise traps, MRET alignment and both self-modifying FENCE.I forms',
    test_module='src.nand2linux.dv.platform.test_canonical_trap_vectors',
    testcase='canonical_trap_vectors', max_cycles=362700)
M_NAME = 'n2l_canonical_m_vectors'
M_META = dict(META,
    description='Canonical 81-pair RV32M matrix and x0 suppression',
    test_module='src.nand2linux.dv.platform.test_canonical_m_vectors',
    testcase='canonical_m_vectors', max_cycles=149110)
ABI_NAME = 'n2l_canonical_compiled_checkpoint'
ATOMIC_NAME = 'n2l_atomic_encoding_vectors'
ATOMIC_META = dict(META,
    description='Atomic x0 effects, four aq/rl encodings and signed versus unsigned MAX',
    test_module='src.nand2linux.dv.platform.test_atomic_encoding_vectors',
    testcase='atomic_encoding_vectors', max_cycles=19741)
ABI_META = dict(META,
    description='Canonical compiled ILP32 ABI full retirement trap resume and coherent signature',
    test_module='src.nand2linux.dv.platform.test_canonical_compiled_checkpoint',
    testcase='canonical_compiled_checkpoint', max_cycles=25144)

CSR_NAME = 'n2l_canonical_csr_vectors'
CSR_META = dict(META, description='Canonical CSR forms, counter epochs and implemented WARL',
    test_module='src.nand2linux.dv.platform.test_canonical_csr_vectors',
    testcase='canonical_csr_vectors', max_cycles=260480)


def check(targets, read):
    assert {n for n,t in targets.items() if HALT_LINT in t['sources']} == (
        set(HALT_LINT_TARGET_NAMES) | PERF_TARGET_NAMES | set(PERF_SOC_TARGET_NAMES) |
        {'n2l_linux_shell_fast','n2l_linux_extensions_fast','n2l_warm_reset_soc_fast','n2l_warm_reset_soc_stalls_fast',
         # #362 MC50 virtual-source perf compositions over the halt closure
         'n2l_mc_virtual_source','n2l_mc_virtual_source_negative','n2l_mc_virtual_source_short_negative','n2l_mc_virtual_held_fill'})
    from .test_sdram_fast_lint import check as check_fast, MANIFEST
    check_fast(targets,read,json.loads(MANIFEST.read_text()))
    # CPU-only consumers retain their separate exact performance closure.
    for name in PERF_TARGET_NAMES:
        assert targets[name]['sources'] == PERF_SOURCES
    target = copy.deepcopy(targets[NAME])
    sources = target.pop('sources')
    assert target == META
    machine = copy.deepcopy(targets[M_NAME])
    assert machine.pop('sources') == sources
    assert machine == M_META

    csr = copy.deepcopy(targets[CSR_NAME])
    assert csr.pop('sources') == sources
    assert csr == CSR_META
    traps = copy.deepcopy(targets[TRAP_NAME])
    assert traps.pop('sources') == sources
    assert traps == TRAP_META
    abi = copy.deepcopy(targets[ABI_NAME])
    assert abi.pop('sources') == sources
    assert abi == ABI_META
    atomic = copy.deepcopy(targets[ATOMIC_NAME])
    assert atomic.pop('sources') == sources
    assert atomic == ATOMIC_META
    # PINS is the existing exact reset-reservation inventory binding, not a
    # newly computed digest of arbitrary current product files.
    hdl = [p for p in PINS if p.endswith('.sv')]
    expected = [HALT_LINT] + hdl
    # The idle-JTAG SoC lint companion (owned and pinned by test_jtag_soc_lint) follows the endpoint.
    expected.insert(expected.index(JTAG_ENDPOINT) + 1, JTAG_SOC_LINT)
    # 50 plus the three UART host bridge sources, n2l_hostwin, n2a_tdp_ram_portable,
    # n2l_mc_read_queue (#176), n2l_ps2_pkg (#273) and n2l_mc_crossing (#362)
    assert len(hdl) == 60 and sources == expected
    assert targets['n2l_halt_regression']['sources'] == sources
    assert [s for s in targets['n2l_reset_reservation']['sources'] if s.endswith('.sv')] == hdl
    for path, digest in PINS.items():
        assert hashlib.sha256(read(path)).hexdigest() == digest, path
    control = read(HALT_LINT)
    assert hashlib.sha256(control).hexdigest() == HALT_LINT_SHA256
    # 212 (#176, #266) less the 51 rule pairs that match nothing on any halt user (#301)
    assert len(check_halt_lint_control(control.decode())) == 163


class BaremetalAdmission(unittest.TestCase):
    def test_atomic_metadata_and_order_are_bound(self):
        for field, value in [('max_cycles', 19742), ('default_seed', 86),
                             ('testcase', 'other'), ('build_args', ['--Wno-fatal']),
                             ('top', 'other'), ('timeout_seconds', 121)]:
            bad = copy.deepcopy(self.targets); bad[ATOMIC_NAME][field] = value
            with self.assertRaises(AssertionError): check(bad, self.read)
        bad = copy.deepcopy(self.targets)
        bad[ATOMIC_NAME]['sources'] = list(reversed(bad[ATOMIC_NAME]['sources']))
        with self.assertRaises(AssertionError): check(bad, self.read)

    def test_abi_metadata_and_order_are_bound(self):
        for field, value in [('max_cycles', 25145), ('default_seed', 86),
                             ('testcase', 'other'), ('build_args', ['--Wno-fatal']),
                             ('top', 'other'), ('timeout_seconds', 121)]:
            bad = copy.deepcopy(self.targets); bad[ABI_NAME][field] = value
            with self.assertRaises(AssertionError): check(bad, self.read)
        bad = copy.deepcopy(self.targets)
        bad[ABI_NAME]['sources'] = list(reversed(bad[ABI_NAME]['sources']))
        with self.assertRaises(AssertionError): check(bad, self.read)

    def setUp(self):
        self.targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.read = lambda p: (ROOT/p).read_bytes()

    def test_exact_shared_closure(self):
        check(self.targets, self.read)

    def test_csr_scope_and_budget_drift(self):
        for field,value in [('max_cycles',260481),('default_seed',88),('timeout_seconds',121),
                            ('clock_hz',12500000),('public_depth',2),('top','other'),
                            ('test_module','other'),('testcase','other'),('defines',['X']),
                            ('build_args',['--Wno-fatal']),('parameters',{'X':1}),
                            ('include_dirs',['other']),('timescale','1ns/1ns')]:
            bad=copy.deepcopy(self.targets);bad[CSR_NAME][field]=value
            with self.subTest(field=field),self.assertRaises(AssertionError):check(bad,self.read)
        sources=self.targets[CSR_NAME]['sources']
        for changed in (sources[1:],sources+[HALT_LINT],list(reversed(sources))):
            bad=copy.deepcopy(self.targets);bad[CSR_NAME]['sources']=changed
            with self.assertRaises(AssertionError):check(bad,self.read)

    def test_trap_scope_frontend_and_bounds(self):
        for field,value in [('top','other'),('max_cycles',362701),('clock_hz',12500000),
                            ('timeout_seconds',121),('default_seed',88),('public_depth',2),
                            ('testcase','other'),('test_module','other'),('defines',['X']),
                            ('parameters',{'X':1}),('timescale','1ns/1ns'),
                            ('build_args',['--Wno-fatal']),('include_dirs',['other'])]:
            bad=copy.deepcopy(self.targets);bad[TRAP_NAME][field]=value
            with self.subTest(field=field),self.assertRaises(AssertionError):check(bad,self.read)
        sources=self.targets[TRAP_NAME]['sources']
        for changed in (sources[1:],sources+[HALT_LINT],list(reversed(sources))):
            bad=copy.deepcopy(self.targets);bad[TRAP_NAME]['sources']=changed
            with self.assertRaises(AssertionError):check(bad,self.read)

    def test_every_source_header_and_control_bound(self):
        for path in [*PINS, HALT_LINT]:
            with self.subTest(path=path), self.assertRaises(AssertionError):
                check(self.targets, lambda p: self.read(p)+(b' ' if p == path else b''))

    def test_target_and_frontend_drift(self):
        for field, value in [('top','other'), ('clock_hz',12500000), ('default_seed',88),
                             ('max_cycles',7865), ('timeout_seconds',121), ('public_depth',2),
                             ('test_module','other'), ('testcase','other'),
                             ('defines',['OTHER']), ('parameters',{'X':1}),
                             ('timescale','1ns/1ns'), ('build_args',['--Wno-fatal']),
                             ('include_dirs',['other'])]:
            bad = copy.deepcopy(self.targets); bad[NAME][field] = value
            with self.subTest(field=field), self.assertRaises(AssertionError): check(bad,self.read)
        sources = self.targets[NAME]['sources']
        for changed in (sources[1:], sources+[HALT_LINT], list(reversed(sources))):
            bad = copy.deepcopy(self.targets); bad[NAME]['sources'] = changed
            with self.assertRaises(AssertionError): check(bad,self.read)
        bad = copy.deepcopy(self.targets)
        bad['unexpected_consumer']=copy.deepcopy(bad['n2l_canonical_baremetal'])
        with self.assertRaises(AssertionError): check(bad,self.read)

    def test_m_vector_scope_frontend_and_runtime_drift(self):
        for field,value in [('top','other'),('max_cycles',149111),('clock_hz',12500000),
                            ('timeout_seconds',121),('default_seed',88),('public_depth',2),
                            ('testcase','other'),('test_module','other'),('defines',['X']),
                            ('parameters',{'X':1}),('timescale','1ns/1ns'),
                            ('build_args',['--Wno-fatal']),('include_dirs',['other'])]:
            bad=copy.deepcopy(self.targets);bad[M_NAME][field]=value
            with self.subTest(field=field),self.assertRaises(AssertionError):check(bad,self.read)
        sources=self.targets[M_NAME]['sources']
        for changed in (sources[1:],sources+[HALT_LINT],list(reversed(sources))):
            bad=copy.deepcopy(self.targets);bad[M_NAME]['sources']=changed
            with self.assertRaises(AssertionError):check(bad,self.read)


if __name__ == '__main__': unittest.main()
