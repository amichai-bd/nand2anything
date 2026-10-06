"""Exact UART diagnostic lint extension across package-only closures (DMA-00C)."""
import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
PACKAGE = 'src/nand2linux/rtl/core/n2l_pkg.sv'
UART = 'src/nand2linux/rtl/other/n2l_uart16550.sv'
BASE_CONTROL_SHA = {'src/nand2linux/dv/display/n2l_vga_bus_lint.v': 'c336111ae7e65c0a2372665bd2e9753d21499b124cea1327383bd083b7529b2f',
 'src/nand2linux/dv/memory/n2l_atomic_boundary_lint.v': 'f6a724f7b06c330960b46d790aa03fba8c905be7a4d3ef4b67d87c6bb78a3743',
 'src/nand2linux/dv/memory/n2l_mmu_epoch_lint.v': 'd005ac1a06cbe25a66ed44922dbf6c0a4c0c7d865efcece3983cb9063334871b',
 'src/nand2linux/dv/memory/n2l_sdram_board_lint.v': 'd2a6cd8c15297b3dfa0d54cfc01d49de203271f95efec22ddb2efcb8150827f0',
 'src/nand2linux/dv/memory/n2l_mc_g3_lint.v': '85fdc040de9006d976b358bd47f7e4be26faa13a6cda3282eadf4844b98ea823',
 'src/nand2linux/dv/memory/n2l_sdram_g3_lint.v': '146856f8a1cf3cf9a4bca7fcf17ad7f985a76c32c2d858e67501f89c6466769d',
 'src/nand2linux/dv/performance/n2l_cpu_perf_lint.v': '35209fd2d420b0b0008af6ae38fc380b7d6fd9bcc9bdd40da8f06498393dd7b3',
 'src/nand2linux/dv/pmon/n2l_pmon_core_lint.v': 'e05db1cd40f8795b94f757be66a60c2579956295d50ec53406e59aa26cdf5e62',
 'src/nand2linux/dv/pmon/n2l_pmon_cache_lint.v': 'a431a2461f9a28f9d684b03c13a9be3e0970bce58f7b87de9a2a888cb78612e4'}
CONTROL_TARGETS = {'src/nand2linux/dv/display/n2l_vga_bus_lint.v': ('n2l_vga_host_arbitration',
                                                  'n2l_vga_bus_contract',
                                                  'n2l_hostbridge_contention'),
 'src/nand2linux/dv/memory/n2l_atomic_boundary_lint.v': ('n2l_atomic_boundary',),
 'src/nand2linux/dv/memory/n2l_mmu_epoch_lint.v': ('n2l_mmu_epoch', 'n2l_pmon_mmu'),
 'src/nand2linux/dv/memory/n2l_sdram_board_lint.v': ('n2l_boot_sdram_board',
                                                     'n2l_boot_sdram_board_abort',
                                                     'n2l_boot_sdram_board_read_abort',
                                                     'n2l_sdram_board_capture',
                                                     'n2l_sdram_board_wrong_capture',
                                                     'n2l_boot_dma_board',
                                                     'n2l_boot_dma_scan_board',
                                                     'n2l_boot_dma_epoch_board',
                                                     'n2l_boot_dma_reply_board',
                                                     'n2l_boot_dma_handoff_board',
                                                     'n2l_boot_dma_pin_terminal',
                                                     'n2l_boot_dma_pin',
                                                     'n2l_boot_dma_warm_rearm',
                                                     'n2l_boot_dma_warm_incomplete',
                                                     'n2l_boot_dma_pin_full',
                                                     'n2l_boot_dma_pin_fault',
                                                     'n2l_boot_dma_pin_host',
                                                     'n2l_boot_dma_pin_bad_digest',
                                                     'n2l_boot_dma_pin_mutation',
                                                     'n2l_boot_dma_pin_scan_abort',
                                                     'n2l_boot_dma_pin_cold_500k',
                                                     'n2l_boot_dma_pin_25mhz',
                                                     'n2l_sdram_phase_capture_12m5',
                                                     'n2l_sdram_phase_capture_25mhz',
                                                     'n2l_sdram_phase_in_phase_negative'),
 'src/nand2linux/dv/memory/n2l_mc_g3_lint.v': ('n2l_mc_g3_directed',),
 'src/nand2linux/dv/memory/n2l_sdram_g3_lint.v': ('n2l_sdram_g3_directed',),
 'src/nand2linux/dv/performance/n2l_cpu_perf_lint.v': ('n2l_muldiv_fast',
                                                       'n2l_cpu_profile',
                                                       'n2l_donut_cpu'),
 'src/nand2linux/dv/pmon/n2l_pmon_core_lint.v': ('n2l_pmon_csr',
                                                 'n2l_pmon_core',
                                                 'n2l_pmon_control',
                                                 'n2l_irq_core',
                                                 'n2l_vipt_core',
                                                 'n2l_vipt_random'),
 'src/nand2linux/dv/pmon/n2l_pmon_cache_lint.v': ('n2l_pmon_icache',
                                                  'n2l_pmon_dcache',
                                                  'n2l_pmon_icache_queue',
                                                  'n2l_pmon_dcache_fill',
                                                  'n2l_pipeline_icache',
                                                  'n2l_pipeline_fetch_policy',
                                                  'n2l_pipeline_fetch_redirect',
                                                  'n2l_pipeline_dcache',
                                                  'n2l_pipeline_tq')}

EXTENSION = ''.join(
    f'lint_off -rule UNUSEDPARAM -file "{prefix}{PACKAGE}" '
    f"-match \"*Parameter is not used: '{name}'*\"\n"
    for name in ('UART16550_RX_DIAG_OFFSET',
                 'UART16550_MUX_RX_DROPPED_OFFSET')
    for prefix in ('', '*/')
).encode()


def check_extension(read):
    for path, old_sha in BASE_CONTROL_SHA.items():
        current = read(path)
        assert current.endswith(EXTENSION), path
        assert hashlib.sha256(current[:-len(EXTENSION)]).hexdigest() == old_sha, path


class UARTDiagnosticLintExtension(unittest.TestCase):
    def test_exact_prior_bytes_four_new_rules_and_membership(self):
        check_extension(lambda path: (ROOT/path).read_bytes())
        targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.assertEqual(len(CONTROL_TARGETS), 9)
        self.assertEqual(sum(map(len, CONTROL_TARGETS.values())), 50)
        for control, expected in CONTROL_TARGETS.items():
            actual = tuple(name for name, target in targets.items()
                           if control in target.get('sources', []))
            self.assertEqual(actual, expected, control)
            for name in expected:
                if name == 'n2l_pipeline_tq':
                    self.assertNotIn(PACKAGE, targets[name]['sources'])
                else:
                    self.assertIn(PACKAGE, targets[name]['sources'])
                self.assertNotIn(UART, targets[name]['sources'])

    def test_extra_or_widened_rule_rejected(self):
        for changed in BASE_CONTROL_SHA:
            with self.subTest(control=changed):
                original = (ROOT/changed).read_bytes()
                for altered in (original + b' ',
                                original.replace(b'UNUSEDPARAM', b'UNUSEDSIGNAL', 1),
                                original.replace(b"UART16550_RX_DIAG_OFFSET",
                                                 b"UART16550_*", 1)):
                    with self.assertRaises(AssertionError):
                        check_extension(lambda path: altered if path == changed
                                        else (ROOT/path).read_bytes())
