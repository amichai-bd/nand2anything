"""Synthesis preparation uses temporary files only; no vendor tool is run.

Single-implementation preparation (#102 R0): the retained board profile, its
JSON pin table, ROM staging and warning classifier are retired, so this file
covers (a) the single profile's plan/stage/verify surface through the CLI,
(b) the explicit rejection of the retired selector and of a snapshot that
recorded it (never a silent remap), and (c) the retained *simulation* facts
that survive in the relocated retained tree and the retained registry. The
former retained-only negatives (JSON pin coverage/duplicate pads, N2A1 boot
manifest shape, display DTS projection) retired with that flow; their
single-implementation counterparts live in test_n2l_quartus_staging.py
(N2L1 producer manifest, QSF adversaries, snapshot tampering) and the
warning classification in test_cached_full_warnings_native02.py.
"""
import contextlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import n2l_quartus as quartus
from test_n2l_quartus_staging import _cached_boot, fake_quartus

ROOT = quartus.ROOT
RETAINED = 'src/nand2linux/dv/retained'


class QuartusPreparationTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'workdir').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT/'workdir')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        fake_quartus(self, self.root)
        self.boot, _ = _cached_boot(self.root)

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = quartus.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_plan_does_not_create_output_and_names_the_single_profile(self):
        output = self.root/'plan-output'
        rc, out, _ = self.run_cli(['--plan', '--boot', str(self.boot), '--output', str(output)])
        self.assertEqual(rc, 0)
        self.assertFalse(output.exists())
        plan = json.loads(out)
        self.assertEqual(plan['profile'], quartus.PROFILE)
        self.assertEqual(plan['qsf'], 'src/nand2linux/fpga/n2l_de10_lite.qsf')
        self.assertEqual(plan['scheduled_commands'][-2:], [['quartus_sh', '--flow', 'compile', 'n2l_de10_lite'], ['quartus_sta', '-t', 'audit.tcl']])
        # `--profile cached` is the recorded evidence spelling of the only profile: identical plan.
        rc2, out2, _ = self.run_cli(['--plan', '--profile', 'cached', '--boot', str(self.boot), '--output', str(output)])
        self.assertEqual((rc2, json.loads(out2)), (0, plan))

    def test_retired_profile_selector_is_refused_not_remapped(self):
        for argv in (['--plan', '--profile', 'retained', '--boot', str(self.boot)],
                     ['--stage', '--profile', 'retained', '--boot', str(self.boot), '--output', str(self.root/'never')],
                     ['--verify', str(self.root), '--profile', 'retained', '--expected-manifest-sha256', '0'*64],
                     ['--plan', '--profile', 'flat', '--boot', str(self.boot)]):
            with self.subTest(argv=argv[:3]):
                rc, out, err = self.run_cli(argv)
                self.assertEqual(rc, 1)
                self.assertEqual(out, '')
                self.assertIn('retired by issue #102', err)
                self.assertIn('does not map retired inputs', err)
        self.assertFalse((self.root/'never').exists())
        self.assertFalse(hasattr(quartus, 'CONFIG'), 'the retained board configuration must not be a tool constant any more')
        self.assertFalse(hasattr(quartus, 'validate') or hasattr(quartus, 'stage') or hasattr(quartus, 'check_warnings'))

    def test_snapshot_recording_the_retired_profile_is_refused_with_its_hash_preserved(self):
        owner = quartus.validate_cached(self.boot)
        staged = quartus.stage_cached(self.root/'snap', owner)
        manifest_path = self.root/'snap'/quartus.MANIFEST
        recorded = json.loads(manifest_path.read_text())
        recorded['profile'] = 'retained'
        manifest_bytes = (json.dumps(recorded, indent=2, sort_keys=True) + '\n').encode()
        manifest_path.write_bytes(manifest_bytes)
        pinned = quartus.digest(manifest_bytes)
        with self.assertRaisesRegex(ValueError, "records profile 'retained'.*retired by issue #102.*preserved, not verified"):
            quartus.verify_snapshot(self.root/'snap', pinned)
        # The original snapshot still verifies under its own pin.
        manifest_path.write_bytes((json.dumps(json.loads(json.dumps(recorded)) | {'profile': quartus.PROFILE}, indent=2, sort_keys=True) + '\n').encode())
        self.assertEqual(quartus.verify_snapshot(self.root/'snap', staged['manifest_sha256'])['profile'], quartus.PROFILE)

    def test_symlink_output_rejected(self):
        owner = quartus.validate_cached(self.boot)
        (self.root/'alias').symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            quartus.stage_cached(self.root/'alias'/'staged', owner)


class CanonicalSimulationFactsTests(unittest.TestCase):
    """Retired board implementations are absent; current board identity stays separate."""
    def test_retired_board_modules_absent(self):
        for name in ('other/n2l_de10_lite_clock_intel.sv', 'ls/n2l_sdram_pkg.sv',
                     'ls/n2l_board_memory.sv', 'other/n2l_de10_lite.sv'):
            self.assertFalse((ROOT/RETAINED/name).exists())
        self.assertNotIn('parameter string', (ROOT/'src/common/rtl/n2a_rom_intel.sv').read_text())

    def test_canonical_registry_clocks_are_not_board_metadata(self):
        targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.assertEqual(targets['n2l_linux_shell']['clock_hz'], 25000000)
        # E2 merged the single-implementation targets into this registry: exactly these select product RTL
        # (C8 added the two shell compositions over the same closure; #74 the PS/2 receiver, peripheral,
        # bus and SoC contracts; #161 the two UART host bridge unit contracts over the product mux/bridge; #167 the hostwin SoC oracle;
        # #171 the bring-up monitor smoke over the halt closure)
        canonical = {'n2l_atomic_encoding_vectors', 'n2l_reset_sync_contract', 'n2l_cache_array_contract', 'n2l_vga_ram_contract', 'n2l_boot_rom_contract', 'n2l_boot_rom_plusarg',
                     'n2l_hostbridge_contract', 'n2l_hostbridge_contract_paced', 'n2l_hostwin_soc', 'n2l_monitor_smoke',
                     'n2l_loader_smoke', 'n2l_loader_new_rom_smoke', 'n2l_warm_rom_handshake', 'n2l_warm_consumers_response', 'n2l_warm_consumers_refresh', 'n2l_loader_r_observed_oe', 'n2l_uart_observed_overrun',
                     'n2l_loader_w_observed_oe', 'n2l_loader_late_r_observed_oe', 'n2l_uart_b6_framing', 'n2l_uart_b5_framing',
                     'n2l_mem_ctrl_witness', 'n2l_halt_regression', 'n2l_linux_extensions',
                     'n2l_platform_registers', 'n2l_linux_shell', 'n2l_linux_rom_shell',
                     'n2l_canonical_compiled_checkpoint', 'n2l_canonical_m_vectors', 'n2l_canonical_csr_vectors', 'n2l_canonical_trap_vectors', 'n2l_canonical_baremetal', 'n2l_reset_reservation', 'n2l_g2_composed', 'n2l_g2_cache_events', 'n2l_mmu_epoch', 'n2l_atomic_boundary', 'n2l_sdram_g3_directed', 'n2l_mc_g3_directed', 'n2l_sdram_board_capture',
                     'n2l_sdram_board_wrong_capture', 'n2l_vga_scanout', 'n2l_vga_palette',
                     'n2l_vga_runtime_disabled', 'n2l_vga_structural_disabled',
                     'n2l_vga_color_before7', 'n2l_vga_color_after19',
                     'n2l_vga_disable_before19', 'n2l_vga_enable_after7',
                     'n2l_vga_reset_reacquire', 'n2l_vga_bus_contract',
                     'n2l_jtag_keyboard_contract', 'n2l_jtag_keyboard_contract_12m5',
                     'n2l_ps2_contract', 'n2l_ps2_contract_12m5', 'n2l_ps2_bus_contract', 'n2l_ps2_soc_fault', 'n2l_software_console',
                     'n2l_warm_reset_contract', 'n2l_warm_reset_soc', 'n2l_host_write_rejection',
                     'n2l_warm_reset_soc_stalls', 'n2l_sdram_warm_engine', 'n2l_sdram_warm_engine_board'}
        self.assertTrue(canonical <= set(targets))
        for name, target in targets.items():
            product = any(source.startswith('src/nand2linux/rtl/') for source in target['sources'])
            if name in canonical:
                self.assertTrue(product, f'{name}: canonical target must select product RTL')
                continue
            # New canonical targets are added by their owning issues. The invariant
            # is isolation from retained RTL, not membership in this historical list.
            retained = any(source.startswith(RETAINED + '/rtl/') for source in target['sources'])
            self.assertFalse(product and retained, f'{name}: mixes retained and product RTL')


if __name__ == '__main__':
    unittest.main()
