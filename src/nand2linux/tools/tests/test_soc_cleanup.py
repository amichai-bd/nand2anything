"""Current SoC architecture and four-state source contracts.

The executable platform/loader/halt tests own behavior. Source checks here
cover architecture isolation, logical-zero coercion and complete packed aliases;
they do not pin public-port or instance-token snapshots.
"""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[4]
SOC = 'src/nand2linux/rtl/other/n2l_soc.sv'
PKG = 'src/nand2linux/rtl/other/n2l_uart_ctrl_pkg.sv'
ARCHIVE = 'src/nand2linux/dv/retained/other/n2l_cached_uart_ctrl_pkg.sv'
CANONICAL = {'n2l_boot_dma_soc', 'n2l_boot_dma_rom_uart', 'n2l_boot_dma_rom', 'n2l_boot_dma_pin_rom', 'n2l_boot_dma_core_reset', 'n2l_linux_rom_shell', 'n2l_loader_smoke', 'n2l_loader_new_rom_smoke', 'n2l_loader_r_observed_oe', 'n2l_halt_regression',
             'n2l_linux_extensions', 'n2l_platform_registers', 'n2l_linux_shell',
             'n2l_g2_cache_events', 'n2l_ps2_soc_fault', 'n2l_host_write_rejection',
             'n2l_g2_composed', 'n2l_reset_reservation', 'n2l_warm_rom_handshake',
             'n2l_pipeline_composed', 'n2l_pipeline_trap',
             'n2l_pipeline_warm_permission', 'n2l_pipeline_dirty_fence',
             'n2l_pipeline_sfence_forms',
             'n2l_hostwin_soc',  # shared host window oracle over the halt closure
             'n2l_monitor_smoke',  # bring-up monitor over the halt closure (own control file first)
             'n2l_canonical_trap_vectors', 'n2l_canonical_baremetal', 'n2l_software_console',
             'n2l_branch_predict',  # branch prediction oracle over the halt closure
             'n2l_canonical_m_vectors',
             'n2l_warm_consumers_response', 'n2l_warm_consumers_refresh',
             'n2l_canonical_csr_vectors',
             'n2l_canonical_compiled_checkpoint', 'n2l_atomic_encoding_vectors',
             'n2l_interrupt_take',  # interrupt acceptance oracle over the halt closure
             'n2l_vipt_ipc',  # data-side cycle measurement over the halt closure
             'n2l_loader_w_observed_oe', 'n2l_loader_late_r_observed_oe',
             # composed warm-reset targets share the halt closure
             'n2l_warm_reset_soc', 'n2l_warm_reset_soc_stalls',
             # issue-175 pending-store witnesses over the halt/G2 closures
             'n2l_store_miss_soc', 'n2l_donut_soc', 'n2l_pending_stores_fault', 'n2l_pending_stores_maint',
             # issue-221 performance-analysis compositions wrap the halt closure
             'n2l_perf_linux', 'n2l_perf_linux_4k', 'n2l_perf_linux_off', 'n2l_perf_directed',
             'n2l_warm_reset_soc_fast', 'n2l_warm_reset_soc_stalls_fast',
             'n2l_linux_extensions_fast', 'n2l_linux_shell_fast', 'n2l_boot_dma_fast_soc',
             'n2l_asic_core_smoke', 'n2l_uart_mem_soc'}


def tokens(source):
    return re.sub(r'\s+', '', re.sub(r'//[^\n]*|/\*.*?\*/', '', source, flags=re.S))


class SocCleanupTests(unittest.TestCase):
    def check_endpoint_composition(self, compact):
        self.assertIn('.debug_halt_req(debug_halt_req||bench_halt||warm_quiesce_req||bench_block)', compact)
        self.assertIn("parameterbitUART_MEM_ENABLE=1'b0", compact)
        disabled = compact.split('begin:g_no_uart_mem', 1)[1]
        for signal in ('bench_halt', 'bench_block'):
            self.assertIn(f"assign{signal}=1'b0;", disabled)
        # A live VGA request cannot overtake either existing host owner or
        # its outstanding response. The decoded bridge retains priority.
        self.assertIn('assignbench_screen_select=bench_screen_req.cmd!=n2l_pkg::MEM_CMD_NONE&&'
                      'hb_host_req.cmd==n2l_pkg::MEM_CMD_NONE&&host_mem_req.cmd==n2l_pkg::MEM_CMD_NONE&&'
                      '!host_pending_q;', compact)
        self.assertIn('assignselected_host_mem_req=bench_screen_select?bench_screen_req:'
                      '(hb_host_req.cmd!=n2l_pkg::MEM_CMD_NONE)?hb_host_req:host_mem_req;', compact)

    def setUp(self):
        self.source = (ROOT / SOC).read_text()
        self.targets = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets']

    def test_removed_selectors_and_dependencies(self):
        code = re.sub(r'//[^\n]*', '', self.source)
        for name in ('BOARD', 'MEM_BACKEND_SDRAM', 'cache_disable_plusarg', 'UART_CLKS_PER_BIT',
                     'RAM_UNWRITTEN_WORD', 'gen_sim_knobs', 'gen_flat_ram',
                     'gen_serial_host', 'n2l_ram', 'n2l_uart_host_ctrl',
                     'n2l_uart_ctrl_pkg', 'N2A_PLUSARG_INT', 'N2A_PLUSARG_CHOICE2'):
            self.assertNotRegex(code, r'\b' + name + r'\b')
        self.assertIn('assign caches_enable = CACHES_ENABLE;', code)
        self.assertIn(".PLUSARG_INIT      (1'b0)", code)
        self.assertIn("assign uart_tx = 1'b1;", code)

    def test_canonical_callers_and_source_identity(self):
        self.assertEqual({name for name, target in self.targets.items()
                          if SOC in target.get('sources', [])}, CANONICAL)
        sources = {path for name in CANONICAL for path in self.targets[name]['sources']}
        sources.add('src/nand2linux/rtl/other/n2l_de2_115.sv')
        callers = [path for path in sources if path != SOC and
                   re.search(r'\bn2l_soc\s*#\s*\(', (ROOT / path).read_text())]
        self.assertEqual(set(callers), {
            'src/nand2linux/rtl/other/n2l_asic_core.sv',
            'src/nand2linux/rtl/other/n2l_de2_115.sv',
            'src/nand2linux/dv/fpga/n2l_loader_fixture.sv',
            'src/nand2linux/dv/platform/n2l_halt_fixture.sv',
            'src/nand2linux/dv/memory/n2l_boot_dma_soc_fixture.sv',
            'src/nand2linux/dv/memory/n2l_boot_dma_rom_uart_fixture.sv',
        })
        for caller in callers:
            self.assertNotRegex((ROOT / caller).read_text(), r'\.(?:BOARD|MEM_BACKEND_SDRAM)\s*\(')
        for target in self.targets.values():
            sources = target.get('sources', [])
            self.assertFalse(SOC in sources and 'src/nand2linux/dv/retained/other/n2l_soc.sv' in sources)
            for old_caller in ('src/nand2linux/dv/platform/n2l_sim_top.sv',
                               'src/nand2linux/dv/memory/n2l_blocking_fixture.sv',
                               'src/nand2linux/dv/display/n2l_display_age_fixture.sv'):
                if old_caller in sources:
                    self.assertIn('src/nand2linux/dv/retained/other/n2l_soc.sv', sources)
                    self.assertNotIn(SOC, sources)

    def test_archive_is_exact_and_unselected(self):
        self.assertFalse((ROOT / ARCHIVE).exists())
        self.assertFalse((ROOT / PKG).exists())
        for target in self.targets.values():
            self.assertNotIn(PKG, target.get('sources', []))
            self.assertNotIn(ARCHIVE, target.get('sources', []))
        qsf = (ROOT / 'src/nand2linux/fpga/n2l_de2_115.qsf').read_text()
        self.assertNotIn('uart_ctrl_pkg', qsf)

    def test_four_state_coercion_and_complete_aliases(self):
        compact = tokens(self.source)
        # Unlike a bare wire, logical OR with known zero maps Z to X.
        for source in ('debug_pc_rst', 'rst'):
            self.assertIn(source + "||1'b0", compact)
        # The halt input still uses logical OR; with the endpoint disabled,
        # both new request terms are known zero, preserving Z-to-X coercion.
        self.check_endpoint_composition(compact)
        pairs = [(f'sdram_{kind}_line_req', f'mem_{kind}_line_req')
                 for kind in ('fetch', 'data', 'fill')]
        pairs += [('sdram_wr_req_Q103H', 'ram_wr_req_Q103H'),
                  ('sdram_wr_line_req', 'ram_wr_line_req')]
        for left, right in pairs:
            self.assertIn(f'assign{left}={right};', compact)
            self.assertIn(f'({left}==={right})', compact)
        for kind in ('fetch', 'data', 'fill'):
            for suffix in ('line_resp', 'late', 'late_line'):
                self.assertIn(f'assignmem_{kind}_{suffix}=sdram_{kind}_{suffix};', compact)
        self.assertIn('assignram_resp_same_cycle=sdram_resp_same_cycle;', compact)
        self.assertIn('assignram_wr_ready=sdram_wr_ready;', compact)

    def test_reject_endpoint_owner_and_priority_mutations(self):
        compact = tokens(self.source)
        for changed in (
                compact.replace('&&!host_pending_q;', ';'),
                compact.replace('&&host_mem_req.cmd==n2l_pkg::MEM_CMD_NONE', ''),
                compact.replace('?hb_host_req:host_mem_req;', '?host_mem_req:hb_host_req;'),
                compact.replace("assignbench_block=1'b0;", "assignbench_block=1'b1;"),
                compact.replace('.debug_halt_req(debug_halt_req||bench_halt||warm_quiesce_req||bench_block)',
                                '.debug_halt_req(debug_halt_req)')):
            self.assertNotEqual(changed, compact)
            with self.assertRaises(AssertionError):
                self.check_endpoint_composition(changed)


if __name__ == '__main__':
    unittest.main()
