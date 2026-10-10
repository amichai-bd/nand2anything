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
 'src/nand2linux/dv/memory/n2l_mmu_epoch_lint.v': 'b93fe5d0e63419b41d57d68701adcdb34422124f02db02d30dc4d65100a9b6cf',
 'src/nand2linux/dv/memory/n2l_sdram_board_lint.v': '346ae48a20ad8cb8734373c57572c758f438819de56a7310c5be0e45c3302aa2',
 'src/nand2linux/dv/memory/n2l_mc_g3_lint.v': '5aa3a298f8e8651cd0cff18ca4e4592997df0db8fdd8c60d3faf92992b0d1d72',
 'src/nand2linux/dv/memory/n2l_sdram_g3_lint.v': 'f7d8b5eb84cac7ab96ded7fa4231cbc68af30fffd46c53c2f0a823838f037660',
 'src/nand2linux/dv/performance/n2l_cpu_perf_lint.v': '35209fd2d420b0b0008af6ae38fc380b7d6fd9bcc9bdd40da8f06498393dd7b3',
 'src/nand2linux/dv/pmon/n2l_pmon_core_lint.v': '45d129f938bc08a14afae44471eabce7f9aaa94edf1055f75d5fe9b173cb72ef',
 'src/nand2linux/dv/pmon/n2l_pmon_cache_lint.v': 'e82320ba8b12284a362e1408cfe3903004eaa544d03d0bff646efe13162610dc'}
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
                                                  'n2l_icache_mc_owners',
                                                  # #384 consumers, admitted under #203: the
                                                  # unchanged control leaves each exact closure
                                                  # warning-free.
                                                  'n2l_pipeline_fetch_ahead',
                                                  'n2l_icache_cancel',
                                                  'n2l_icache_cancel_hit_negative')}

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
        assert current.endswith(EXTENSION), path
        assert hashlib.sha256(current[:-len(EXTENSION)]).hexdigest() == old_sha, path


class UARTDiagnosticLintExtension(unittest.TestCase):
    def test_exact_prior_bytes_four_new_rules_and_membership(self):
        check_extension(lambda path: (ROOT/path).read_bytes())
        targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.assertEqual(len(CONTROL_TARGETS), 9)
        self.assertEqual(sum(map(len, CONTROL_TARGETS.values())), 76)
        # #361 adds these exact controller-only consumers; original controls
        # remain byte-identical and the fast admission guard binds their closure.
        from src.nand2linux.tools.tests.test_sdram_fast_lint import check as check_fast, MANIFEST
        check_fast(targets, lambda path: (ROOT/path).read_bytes(),
                   json.loads(MANIFEST.read_text()))
        fast_board_consumers = (
            'n2l_sdram_fast_io', 'n2l_sdram_fast_crossing', 'n2l_boot_dma_fast_pin',
            'n2l_sdram_fast_capture_early', 'n2l_sdram_fast_capture_late',
            'n2l_sdram_fast_hold_negative', 'n2l_sdram_crossing_response_error',
            'n2l_sdram_crossing_hold_error', 'n2l_sdram_crossing_stale_credit',
            'n2l_sdram_crossing_held_view_error')
        for control, expected in CONTROL_TARGETS.items():
            if control == 'src/nand2linux/dv/memory/n2l_sdram_board_lint.v':
                expected += fast_board_consumers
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
