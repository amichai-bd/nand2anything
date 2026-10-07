"""Exact UART diagnostic lint extension across package-only closures (DMA-00C)."""
import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
PACKAGE = 'src/nand2linux/rtl/core/n2l_pkg.sv'
UART = 'src/nand2linux/rtl/other/n2l_uart16550.sv'
BASE_CONTROL_SHA = {'src/nand2linux/dv/display/n2l_vga_bus_lint.v': 'a7519ab8c787733b79ca144e72133049c70567b4eb725b3edf4cf585e457a03c',
 'src/nand2linux/dv/memory/n2l_atomic_boundary_lint.v': '674c733f8d1e8184ab155da3f2c0e9cf0662c7cb127bdbe430ec73163b5d7979',
 'src/nand2linux/dv/memory/n2l_mmu_epoch_lint.v': 'd4dc89219636a7e00ff823651396db776279cc555747d8da4325f99c87173558',
 'src/nand2linux/dv/memory/n2l_sdram_board_lint.v': '346ae48a20ad8cb8734373c57572c758f438819de56a7310c5be0e45c3302aa2',
 'src/nand2linux/dv/memory/n2l_mc_g3_lint.v': '369989c3cb25242eadef4c21bc95c879d759f93569ed865608103e60010eb3d8',
 'src/nand2linux/dv/memory/n2l_sdram_g3_lint.v': 'a20e8fe26a2980a0c3ed2202c8167c31d90b75671d8c71d91affdff91fd11b5c',
 'src/nand2linux/dv/performance/n2l_cpu_perf_lint.v': '35209fd2d420b0b0008af6ae38fc380b7d6fd9bcc9bdd40da8f06498393dd7b3',
 'src/nand2linux/dv/pmon/n2l_pmon_core_lint.v': '5938d116f9cd82305215c6425c92e449db51737b9ec3a1a83558c10ff1a449be',
 'src/nand2linux/dv/pmon/n2l_pmon_cache_lint.v': '636bcfd18cf7f0a2bdd2cc1b1dafbc518fd580d7f9f60183583455badd64bcc6'}
CONTROL_TARGETS = {'src/nand2linux/dv/display/n2l_vga_bus_lint.v': ('n2l_vga_host_arbitration',
                                                                    'n2l_vga_bus_contract',
                                                                    'n2l_hostbridge_contention',
                                                                    'n2l_load_byte_mask'),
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
                                                     'n2l_sdram_phase_capture_25mhz',
                                                     'n2l_sdram_phase_in_phase_negative'),
 'src/nand2linux/dv/memory/n2l_mc_g3_lint.v': ('n2l_mc_g3_directed',
                                               'n2l_mc_queued_sdram'),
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
                                                  'n2l_pipeline_icache_set_pressure',
                                                  'n2l_pipeline_icache_sequential_stream',
                                                  'n2l_pipeline_icache_small',
                                                  'n2l_pipeline_icache_large',
                                                  'n2l_pipeline_icache_8way',
                                                  'n2l_pipeline_icache_64k8',
                                                  'n2l_pipeline_fetch_policy',
                                                  'n2l_pipeline_fetch_redirect',
                                                  'n2l_pipeline_dcache',
                                                  'n2l_pipeline_tq',
                                                  'n2l_pipeline_tq_8way',
                                                  'n2l_dcache_tq_admission',
                                                  'n2l_four_store_misses',
                                                  'n2l_tq_forward_byte',
                                                  'n2l_tq_forward_halfword',
                                                  'n2l_tq_forward_word',
                                                  'n2l_tq_forwarding_contract',
                                                  'n2l_tq_forwarding_contract_8way',
                                                  'n2l_forwarded_hold',
                                                  'n2l_dirty_store_pressure',
                                                  'n2l_dcache_fill_owners',
                                                  'n2l_dcache_mc_composed',
                                                  'n2l_dcache_mc_full_wb',
                                                  'n2l_dcache_fence_clean',
                                                  'n2l_icache_mc_owners')}

# #266 appended the product I-cache geometry rules after the extension in the cache control:
# exactly that many lines may follow it there; every other control still ends with it.
TRAILER_LINES = {'src/nand2linux/dv/pmon/n2l_pmon_cache_lint.v': 7}
# The transaction-queue compositions close over n2l_cache_pkg only, not n2l_pkg.
NO_PACKAGE = {'n2l_pipeline_tq', 'n2l_pipeline_tq_8way', 'n2l_dcache_tq_admission',
              'n2l_tq_forward_byte', 'n2l_tq_forward_halfword', 'n2l_tq_forward_word',
              'n2l_tq_forwarding_contract', 'n2l_tq_forwarding_contract_8way'}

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
        head, extension, tail = current.partition(EXTENSION)
        assert extension and EXTENSION not in tail, path
        assert tail.count(b'\n') == TRAILER_LINES.get(path, 0) and tail.endswith(b'\n') == bool(tail), path
        assert hashlib.sha256(head + tail).hexdigest() == old_sha, path


class UARTDiagnosticLintExtension(unittest.TestCase):
    def test_exact_prior_bytes_four_new_rules_and_membership(self):
        check_extension(lambda path: (ROOT/path).read_bytes())
        targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.assertEqual(len(CONTROL_TARGETS), 9)
        self.assertEqual(sum(map(len, CONTROL_TARGETS.values())), 73)
        for control, expected in CONTROL_TARGETS.items():
            actual = tuple(name for name, target in targets.items()
                           if control in target.get('sources', []))
            self.assertEqual(actual, expected, control)
            for name in expected:
                if name in NO_PACKAGE:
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
