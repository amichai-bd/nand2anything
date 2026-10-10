"""Read-only source binding/adversaries for the warm-reset fixture observers."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def check_observer(text):
    compact = re.sub(r'//[^\n]*', '', text)
    compact = re.sub(r'\s+', '', compact)
    assert ('assignwarm_live={|u_n2l_soc.u_rv_dcache.fill_owned,'
            'u_n2l_soc.u_n2l_mem_ctrl.wb_nonempty,'
            'u_n2l_soc.u_rv_cpu.mmu_Q102H.busy,'
            'u_n2l_soc.u_rv_cpu.u_rv_ma.u_rv_atomic.reservation_valid};') in compact
    expected = '''always @(posedge clk) begin
        if (rst) begin
            warm_accept_count <= 0;
            warm_accept_live <= '0;
            warm_accept_writes <= 0;
        end else if (u_n2l_soc.u_n2l_warm_reset.request_accept) begin
            warm_accept_count <= warm_accept_count + 1;
            warm_accept_live <= warm_live;
            warm_accept_writes <= model_writes;
        end
        if (rst_func) begin
            warm_first_seen <= 1'b0;
            warm_first_retire <= '0;
        end else if (!warm_first_seen && retire_valid) begin
            warm_first_seen <= 1'b1;
            warm_first_retire <= retire;
        end
    end'''
    assert re.sub(r'\s+', '', expected) in compact


class WarmStallFixtureTests(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT/'src/nand2linux/dv/platform/n2l_halt_fixture.sv').read_text()

    def test_exact_preedge_observer(self):
        check_observer(self.text)

    def test_reject_late_duplicate_wrong_baseline_or_reset_observation(self):
        variants = [('if (u_n2l_soc.u_n2l_warm_reset.request_accept)', 'if (warm_busy)'),
                    ('warm_accept_writes <= model_writes;', 'warm_accept_writes <= model_writes - 1;'),
                    ('!warm_first_seen && retire_valid', 'retire_valid'),
                    ('if (rst_func) begin', 'if (rst) begin'),
                    ('warm_first_retire <= retire;', "warm_first_retire <= '0;"),
                    ('u_n2l_soc.u_n2l_mem_ctrl.wb_nonempty', 'u_n2l_soc.sdram_writes_pending'),
                    ('u_n2l_soc.u_rv_cpu.mmu_Q102H.busy', 'warm_busy'),
                    ('warm_accept_count + 1', 'warm_accept_count + 2'),
                    ('always @(posedge clk) begin', 'always @(negedge clk) begin')]
        for old, new in variants:
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_observer(self.text.replace(old, new))

    def test_taps_are_architecturally_relevant_registered_state(self):
        owners = {
            'src/nand2linux/rtl/other/n2l_warm_reset.sv':
                'assign request_accept = accepting && (core_request || host_request);',
            'src/nand2linux/rtl/ls/n2l_mmu.sv':
                'assign mmu_Q102H.busy         = mmu_state_Q102H != n2l_pkg::MMU_IDLE;',
            'src/nand2linux/rtl/ls/n2l_mem_ctrl.sv':
                "assign wb_nonempty = wb_count_Q1H != '0;",
            'src/nand2linux/rtl/ls/n2l_atomic.sv':
                '`N2A_DFF_RST(reservation_valid, next_reservation_valid, clk, rst)',
        }
        for path, binding in owners.items():
            self.assertIn(binding, (ROOT/path).read_text())
        for name in ('warm_live', 'warm_accept_live', 'warm_accept_count', 'warm_accept_writes',
                     'warm_first_seen', 'warm_first_retire'):
            wrapper = (ROOT/'src/nand2linux/dv/platform/n2l_rom_shell_fixture.sv').read_text()
            self.assertIn(f'.{name}(unused_{name})', wrapper)

    def test_no_injection_or_private_python_read(self):
        helper = (ROOT/'src/nand2linux/dv/reset/stall_observation.py').read_text()
        oracle = (ROOT/'src/nand2linux/dv/reset/test_warm_reset_soc_stalls.py').read_text()
        for text in (helper, oracle):
            self.assertNotIn('dut.u_', text)
            self.assertNotIn('Force(', text)
        self.assertNotRegex(self.text, r'(?m)^\s*(?:force|release)\s')


if __name__ == '__main__': unittest.main()
