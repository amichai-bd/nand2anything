"""Exact warm-consumer inventory admission; no runtime acceptance implied."""
import copy
import hashlib
import json
from pathlib import Path
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
NAME = 'n2l_warm_consumers_response'
NAMES = (NAME, 'n2l_warm_consumers_refresh')
CONTROL = 'src/nand2linux/dv/reset/n2l_warm_consumers_lint.v'
# #161 (UART host bridge): the control gains exactly the three TIMESCALEMOD waivers
# for n2l_hostbridge_pkg, n2l_uart_mux and n2l_hostbridge (386 -> 392 rules); the
# closure adds those three sources and re-pins n2l_ps2/n2l_soc.
# #167 (shared host window): n2l_hostwin.sv joins the closure right after n2l_hostbridge.sv, one more
# TIMESCALEMOD waiver pair in the control, and n2l_pkg (hostwin/mailbox constants and predicates),
# n2l_bus (hostwin/mailbox arms), n2l_hostbridge(_pkg) (WRITE op) and n2l_soc (u_n2l_hostwin, PLIC
# source 3) are re-pinned.
CONTROL_SHA = '3b103453ba8c76392cd0b5a545db114f9a1b01116848d0fcacd7b4ed12d5a921'
# JTAG-01 (84ba8942) added n2a_reset_sync.sv, n2l_jtag_keyboard.sv and n2l_jtag_soc_lint.v to the
# closure after n2l_soc.sv and changed n2l_ps2, n2l_hostbridge(_pkg), n2l_soc and the fixtures; the
# control and its waivers are unchanged. Values re-derived from that commit's tree (LINT-PIN-01).
CLOSURE_SHA = '0f4d2a28c5fcf9e1125a52a4c348f60ee4ee03c2aba3e82c5678e9a717f8962e'
EXPECTED = {'kind': 'cocotb', 'description': 'Full seeded warm consumer response coincidence scenario; simulation only', 'top': 'n2l_warm_consumers_fixture', 'sources': ['src/nand2linux/rtl/other/n2l_reset_sync.sv', 'src/nand2linux/rtl/core/n2l_pkg.sv', 'src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv', 'src/nand2linux/rtl/ls/n2l_cache_pkg.sv', 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv', 'src/common/rtl/n2a_sync_ram.sv', 'src/common/rtl/n2a_sync_ram_held.sv', 'src/common/rtl/n2a_sdp_ram_dc_portable.sv', 'src/common/rtl/n2a_sdp_ram_portable.sv', 'src/common/rtl/n2a_tdp_ram_portable.sv', 'src/common/rtl/n2a_rom_portable.sv', 'src/common/rtl/n2a_cdc_bit_sync.sv', 'src/common/rtl/n2a_ps2_rx.sv', 'src/nand2linux/rtl/core/n2l_regfile.sv', 'src/nand2linux/rtl/core/n2l_ctrl.sv', 'src/nand2linux/rtl/core/n2l_if.sv', 'src/nand2linux/rtl/core/n2l_dec.sv', 'src/nand2linux/rtl/core/n2l_exe.sv', 'src/nand2linux/rtl/core/n2l_muldiv.sv', 'src/nand2linux/rtl/ls/n2l_atomic.sv', 'src/nand2linux/rtl/ls/n2l_tlb.sv', 'src/nand2linux/rtl/ls/n2l_mmu.sv', 'src/nand2linux/rtl/core/n2l_csr.sv', 'src/nand2linux/rtl/ls/n2l_ma.sv', 'src/nand2linux/rtl/core/n2l_wb.sv', 'src/nand2linux/rtl/core/n2l_cpu.sv', 'src/nand2linux/rtl/ls/n2l_cache_array.sv', 'src/nand2linux/rtl/ls/n2l_cache_pipe.sv', 'src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv', 'src/nand2linux/rtl/ls/n2l_dcache_tq_entry.sv', 'src/nand2linux/rtl/ls/n2l_dcache_tq.sv', 'src/nand2linux/rtl/ls/n2l_icache_tq.sv', 'src/nand2linux/rtl/ls/n2l_cache_top.sv', 'src/nand2linux/rtl/ls/n2l_icache.sv', 'src/nand2linux/rtl/ls/n2l_dcache.sv', 'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv', 'src/nand2linux/rtl/ls/n2l_mem_ctrl.sv', 'src/nand2linux/rtl/other/n2l_boot_rom.sv', 'src/nand2linux/rtl/other/n2l_bus.sv', 'src/nand2linux/rtl/other/n2l_clint.sv', 'src/nand2linux/rtl/other/n2l_plic.sv', 'src/nand2linux/rtl/other/n2l_uart16550.sv', 'src/nand2linux/rtl/other/n2l_uart_phy.sv', 'src/nand2linux/rtl/other/n2l_vga_ram.sv', 'src/nand2linux/rtl/other/n2l_vga_sync_gen.sv', 'src/nand2linux/rtl/other/n2l_vga_engine.sv', 'src/nand2linux/rtl/other/n2l_vga.sv', 'src/nand2linux/rtl/other/n2l_ps2.sv', 'src/nand2linux/rtl/other/n2l_warm_reset.sv', 'src/nand2linux/rtl/other/n2l_uart_mux.sv', 'src/nand2linux/rtl/other/n2l_hostbridge.sv', 'src/nand2linux/rtl/other/n2l_hostwin.sv', 'src/nand2linux/rtl/other/n2l_soc.sv', 'src/common/rtl/n2a_reset_sync.sv', 'src/nand2linux/rtl/other/n2l_jtag_keyboard.sv', 'src/nand2linux/dv/input/n2l_jtag_soc_lint.v', 'src/nand2linux/dv/memory/n2l_sdram_model.sv', 'src/nand2linux/dv/fpga/n2l_loader_fixture.sv', 'src/nand2linux/dv/reset/n2l_warm_consumers_fixture.sv'], 'clock_hz': 12500000, 'timeout_seconds': 120, 'test_module': 'src.nand2linux.dv.reset.test_warm_consumers', 'testcase': 'warm_consumers_response', 'default_seed': 88, 'max_cycles': 319681, 'public_depth': 1}


def check(targets, read):
    assert {n for n, t in targets.items() if CONTROL in t['sources']} == set(NAMES)
    for name,kind in zip(NAMES,('response','refresh')):
        actual = copy.deepcopy(targets[name])
        assert actual['sources'][0] == CONTROL
        actual['sources'] = actual['sources'][1:]
        expected = dict(EXPECTED,description='Full seeded warm consumer '+kind+' coincidence scenario; simulation only',testcase='warm_consumers_'+kind)
        assert actual == expected
    paths = actual['sources'] + ['src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh']
    pins = [[p, hashlib.sha256(read(p)).hexdigest()] for p in paths]
    assert hashlib.sha256(json.dumps(pins, separators=(',', ':')).encode()).hexdigest() == CLOSURE_SHA
    body = read(CONTROL)
    assert hashlib.sha256(body).hexdigest() == CONTROL_SHA
    rules = [shlex.split(line) for line in body.decode().splitlines() if line.startswith('lint_off')]
    assert len(rules) == 396
    assert len({tuple(r) for r in rules}) == 396
    for a, b in zip(rules[::2], rules[1::2]):
        assert len(a) == 7 and a[1::2] == ['-rule', '-file', '-match']
        assert a[4].startswith('src/') and b == a[:4] + ['*/' + a[4]] + a[5:]
        assert a[6].startswith('*') and a[6].endswith('*')
        assert '*' not in a[6][1:-1] and '?' not in a[6]


class WarmConsumersLintTests(unittest.TestCase):
    def setUp(self):
        self.targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.read = lambda p: (ROOT/p).read_bytes()

    def test_exact(self):
        check(self.targets, self.read)

    def test_second_case_metadata_and_both_memberships_required(self):
        for name in NAMES:
            bad=copy.deepcopy(self.targets);bad.pop(name)
            with self.assertRaises(AssertionError):check(bad,self.read)
            for field,value in [('testcase','warm_consumers'),('max_cycles',639362),
                                ('timeout_seconds',240),('default_seed',85)]:
                bad=copy.deepcopy(self.targets);bad[name][field]=value
                with self.assertRaises(AssertionError):check(bad,self.read)

    def test_every_source_and_header_is_bound(self):
        for p in EXPECTED['sources'] + ['src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh']:
            with self.subTest(path=p), self.assertRaises(AssertionError):
                check(self.targets, lambda q: self.read(q) + (b' ' if p == q else b''))

    def test_scope_and_budget_mutations(self):
        for field, value in [('clock_hz', 25000000), ('max_cycles', 319682),
                             ('timeout_seconds', 121), ('default_seed', 85),
                             ('top', 'n2l_loader_fixture'), ('public_depth', 2),
                             ('testcase', 'other'), ('test_module', 'other')]:
            bad = copy.deepcopy(self.targets); bad[NAME][field] = value
            with self.subTest(field=field), self.assertRaises(AssertionError):
                check(bad, self.read)
        for source in (self.targets[NAME]['sources'][1:],
                       self.targets[NAME]['sources'] + [CONTROL],
                       list(reversed(self.targets[NAME]['sources']))):
            bad = copy.deepcopy(self.targets); bad[NAME]['sources'] = source
            with self.assertRaises(AssertionError): check(bad, self.read)
        bad = copy.deepcopy(self.targets)
        bad['n2l_loader_smoke']['sources'].insert(0, CONTROL)
        with self.assertRaises(AssertionError): check(bad, self.read)

    def test_subject_and_hierarchy_mutations(self):
        body = self.read(CONTROL)
        for changed in (body.replace(b'*/src/', b'*src/', 1),
                        body.replace(b'SYNCASYNCNET', b'WIDTH'),
                        body.replace(b'n2l_warm_consumers_fixture.u_loader.', b''),
                        body.replace(b'[112:35,33:0]', b'[112:0]'),
                        body.replace(b'Timescale missing', b'*', 1),
                        body + b'lint_off -rule WIDTH\n',
                        b'\n'.join(body.splitlines()[:-1]) + b'\n'):
            with self.assertRaises(AssertionError):
                check(self.targets, lambda p: changed if p == CONTROL else self.read(p))


if __name__ == '__main__':
    unittest.main()
