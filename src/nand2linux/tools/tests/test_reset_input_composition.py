"""Source guards for the PS/2 + warm-reset merge; not HDL acceptance."""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[4]


def compact(path):
    text = (ROOT / path).read_text()
    return re.sub(r'\s+', '', re.sub(r'//[^\n]*|/\*.*?\*/', '', text, flags=re.S))


class ResetInputComposition(unittest.TestCase):
    def check_functional_reset(self, text):
        ps2 = text.split('u_n2l_ps2(', 1)[1].split(');', 1)[0]
        supervisor = text.split('u_n2l_warm_reset(', 1)[1].split(');', 1)[0]
        self.assertIn('.reset_i(rst_func_i)', ps2)
        self.assertIn('.rst_cold(rst)', supervisor)
        # The distinct bench epoch contributes functional reset. Its preboot
        # claim and persistent record exclude the legacy DMA hold term only.
        self.assertIn('assignrst_func_i=rst||warm_rst||bench_reset||'
                      '(BOOT_DMA_ENABLE&&!boot_cpu_run&&!bench_preboot&&!bench_record);', text)

    def test_fault_history_does_not_cross_cold_reset(self):
        text = compact('src/nand2linux/rtl/other/n2l_warm_reset.sv')
        self.assertIn('`N2A_ASSERT_ERROR(warm_reset_fault_sticky,clk,rst_cold,'
                      '($past(phase_q==PHASE_FAULT)&&$past(!rst_cold))|->', text)

    def test_uart_history_does_not_cross_functional_reset(self):
        # The UART and its PLIC source reset in the functional epoch (reset MAS
        # "rst_func"); the source-1 check is held by rst_func_i and samples no
        # history, or only history guarded by $past(!rst_func_i)
        text = compact('src/nand2linux/rtl/other/n2l_soc.sv')
        check = text.split('`N2A_ASSERT_ERROR(n2l_soc_ext_source1_masked,', 1)[1].split('`', 1)[0]
        self.assertTrue(check.startswith('clk,rst_func_i,'), check)
        self.assertTrue('$past' not in check or check.startswith('clk,rst_func_i,$past(!rst_func_i)|->'), check)

    def test_ps2_follows_functional_reset_supervisor_stays_cold(self):
        text = compact('src/nand2linux/rtl/other/n2l_soc.sv')
        self.check_functional_reset(text)

    def test_reject_wrong_functional_reset_domain(self):
        text = compact('src/nand2linux/rtl/other/n2l_soc.sv')
        for changed in (
                text.replace('||bench_reset||', '||bench_hold||'),
                text.replace('&&!bench_preboot', ''),
                text.replace('&&!bench_record', ''),
                text.replace('.rst_cold(rst)', '.rst_cold(rst_func_i)'),
                text.replace('.reset_i(rst_func_i)', '.reset_i(rst)')):
            self.assertNotEqual(changed, text)
            with self.assertRaises(AssertionError):
                self.check_functional_reset(changed)

    def test_bus_keeps_both_windows_and_ps2_validation(self):
        text = compact('src/nand2linux/rtl/other/n2l_bus.sv')
        fault = text.split('assigndata_access_fault_Q102H=', 1)[1].split(';', 1)[0]
        self.assertIn('N2L_N2L_WARM_RESET_BASE_ADDR', fault)
        self.assertTrue(fault.endswith('||(data_ps2_Q102H&&!data_ps2_legal_Q102H)'))
        for stage in ('Q103H', 'Q104H'):
            mapped = text.split('assigncore_mapped_' + stage + '=', 1)[1].split(';', 1)[0]
            self.assertIn('core_ps2_' + stage, mapped)
            self.assertIn('core_warm_reset_' + stage, mapped)
        read = text.split('assigncore_rd_word_Q104H=', 1)[1].split(';', 1)[0]
        self.assertIn('core_ps2_Q104H?ps2_rd_word_Q104H:', read)
        self.assertIn('core_warm_reset_Q104H?warm_reset_rd_word_Q104H:', read)

    def test_composed_targets_share_complete_source_order(self):
        targets = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets']
        halt = targets['n2l_halt_regression']['sources']
        for name in ('n2l_ps2_soc_fault', 'n2l_warm_reset_soc',
                     'n2l_warm_reset_soc_stalls', 'n2l_g2_cache_events'):
            # Warm targets alone own this exact reviewed diagnostic companion;
            # their HDL ordering is identical, not arbitrary *.v stripping.
            companion = ['src/nand2linux/dv/reset/n2l_warm_soc_lint.v'] if name.startswith('n2l_warm_reset_soc') else []
            self.assertEqual(targets[name]['sources'], halt[:1]+companion+halt[1:], name)
        # Lint-control and closure admission pins of these targets belong to
        # their owner test, test_warm_soc_admission (pin re-qualification: #203)
        for path in ('src/common/rtl/n2a_cdc_bit_sync.sv',
                     'src/common/rtl/n2a_types_pkg.sv',
                     'src/common/rtl/n2a_ps2_rx.sv',
                     'src/nand2linux/rtl/other/n2l_ps2.sv',
                     'src/nand2linux/rtl/other/n2l_warm_reset.sv'):
            self.assertEqual(halt.count(path), 1)


if __name__ == '__main__':
    unittest.main()
