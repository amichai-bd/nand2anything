"""DE2-115 electrical/source contract and target/image refusal checks."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import unittest

from src.nand2mario.tools import n2m_board as board, n2m_quartus as quartus
from src.nand2mario.tools.tests.test_n2m_board import ROOT, top_ports, Args, CLOCKS, SYSTEM_CLOCK, sdram_report


class De2Tests(unittest.TestCase):
    def setUp(self):
        self.config = quartus.load_config(ROOT, quartus.BOARD_CONFIGS['de2_115'])

    def test_pins_and_standards_match_reviewed_de2(self):
        self.assertEqual(top_ports(ROOT / 'src/nand2mario/fpga/n2m_de2_115.sv'), set(self.config['pins']))
        qsf = (ROOT / 'src/nand2linux/fpga/n2l_de2_115.qsf').read_text()
        pins = {port: pin for pin, port in re.findall(r'set_location_assignment PIN_(\w+) -to (\S+)', qsf)}
        doom = json.loads((ROOT / 'src/nand2doom/cfg/n2d_quartus.json').read_text())['boards']['de2_115']
        for port, pin in self.config['pins'].items():
            peer = {'UART_RXD': 'UART_RX', 'UART_TXD': 'UART_TX'}.get(port, port)
            if not port.startswith('SW['):
                self.assertEqual(pin, pins[peer], port)
                standards = doom['io_standards']
                self.assertEqual(quartus.io_standard(self.config, port),
                                 standards.get(peer, standards.get(peer.split('[')[0], '3.3-V LVTTL')), port)
        # Terasic 2013 manual table 4-1, JP7 supply = 2.5 V for this profile.
        for index, pin in enumerate(('AB28', 'AC28', 'AC27', 'AD27', 'AB27', 'AC26', 'AD26', 'AB26')):
            self.assertEqual(self.config['pins'][f'SW[{index}]'], pin)
            self.assertEqual(quartus.io_standard(self.config, f'SW[{index}]'), '2.5 V')
        self.assertNotIn('DRAM_DQ[16]', self.config['pins'])
        settings = (ROOT / self.config['settings']).read_text()
        self.assertIn('RESERVE_ALL_UNUSED_PINS "AS INPUT TRI-STATED"', settings)
        for bank in range(3):
            self.assertIn(f'n2a_sdp_ram:g_banks[{bank}].u_ram', settings)
        self.assertEqual(3, settings.count('INTEL_DEVICE_FAMILY "Cyclone IV E"'))

    def test_simulation_and_synthesis_closures(self):
        targets = json.loads((ROOT / 'src/nand2mario/cfg/targets.json').read_text())['targets']
        simulation = [s for s in targets['n2m_de2_115']['sources'] if '/dv/' not in s]
        synthesis = [s.replace('_intel.sv', '_portable.sv') for s in self.config['sources']
                     if not s.endswith('n2a_jtag_virtual.sv')]
        self.assertEqual(simulation, synthesis)
        self.assertEqual('EP4CE115F29C7', self.config['device'])
        self.assertEqual('Cyclone IV E', self.config['family'])

    def test_plans_and_target_mismatch(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, board.main(['compile', '--board', 'de2_115', '--plan']))
            self.assertEqual(0, board.main(['program', '--board', 'de2_115']))
            self.assertNotEqual(0, quartus.main(['--board', 'de2_115', '--config', quartus.DEFAULT_CONFIG, '--plan']))
            self.assertNotEqual(0, board.main(['program', '--board', 'de2_115', '--sof', board.DEFAULT_SOF]))
            self.assertNotEqual(0, board.main(['joypad', '--board', 'de2_115', '--device', '@1: MAX10 (0x031050DD)', 'start']))
            self.assertEqual(0, board.main(['joypad', '--board', 'de2_115', '--cable', 'USB-Blaster [1-1]', '--device', '@1: 10CL120(Y|Z)/EP3C120/.. (0x020F70DD)', 'start']))

    def test_forwarded_dac_clock_and_path_gates(self):
        clocks = CLOCKS.replace('MAX10_CLK1_50', 'CLOCK_50')
        row = next(line for line in clocks.splitlines() if '; sdram_clock ;' in line)
        clocks += row.replace('sdram_clock', 'vga_dac_clock').replace('DRAM_CLK', 'VGA_CLK') + '\n'
        self.assertIn('vga_dac_clock', quartus.fitted_clocks(clocks, SYSTEM_CLOCK, self.config))
        with self.assertRaises(RuntimeError):
            quartus.fitted_clocks(clocks.replace('vga_dac_clock ; Generated ; 40.000 ; 25.0 MHz ; 20.000',
                                                'vga_dac_clock ; Generated ; 40.000 ; 25.0 MHz ; 0.000'),
                                   SYSTEM_CLOCK, self.config)
        with tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as directory:
            reports = Path(directory)
            for corner in self.config['timing_corners']:
                label = corner.split()[0].lower() + '_' + corner.split()[-1].removesuffix('C')
                for kind in ('setup', 'hold'):
                    report = sdram_report(self.config, corner, 'write', kind,
                                          **{'To Node': 'VGA_R[3]', 'Latch Clock': 'vga_dac_clock'})
                    (reports / f'dac_{label}_{kind}.rpt').write_text(report)
            self.assertEqual(6, len(quartus.dac_timing(reports, self.config, SYSTEM_CLOCK)))
            path = reports / 'dac_slow_85_hold.rpt'
            original = path.read_text()
            for broken in (original.replace('5.000', '-0.001'),
                           original.replace('vga_dac_clock', 'sdram_clock'),
                           original.replace('VGA_R[3]', 'DRAM_DQ[3]'), ''):
                path.write_text(broken)
                with self.assertRaises(RuntimeError):
                    quartus.dac_timing(reports, self.config, SYSTEM_CLOCK)
            settings = (ROOT / self.config['constraints']).read_text()
            self.assertIn('VGA_R[*] VGA_G[*] VGA_B[*] VGA_HS VGA_VS VGA_BLANK_N VGA_SYNC_N', settings)
            self.assertNotIn('set_false_path -to', settings.split('# ADV7123:')[1])

    def test_identity_records_actual_image_and_input_hashes(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as directory:
            output = Path(directory)
            quartus.stage(ROOT, output, self.config)
            (output / 'output_files').mkdir()
            sof = output / 'output_files/n2m_de2_115.sof'
            sof.write_bytes(b'example native image')
            (output / 'evidence.json').write_text('{}\n')
            identity = quartus.image_identity(output, self.config, source_sha='a' * 40,
                                               quartus_version='Quartus test version')
            self.assertEqual(hashlib.sha256(sof.read_bytes()).hexdigest(), identity['sha256'])
            self.assertEqual(hashlib.sha256((output / 'inputs.json').read_bytes()).hexdigest(), identity['inputs_sha256'])
            self.assertEqual(identity, json.loads(sof.with_suffix('.json').read_text()))
            self.assertIn('vga_dac_clock', (output / 'audit.tcl').read_text())
            # A post-compile settings change cannot be accepted against old reports.
            (output / self.config['settings']).write_text('changed')
            with self.assertRaisesRegex(RuntimeError, 'staged input changed'):
                quartus.verify_reports(output, self.config)

    def test_receipt_hash_and_device_refusals(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as directory:
            sof = Path(directory) / 'image.sof'
            sof.write_bytes(b'image')
            args = Args(board='de2_115', sof=str(sof), yes=True, cable='mock')
            with self.assertRaisesRegex(ValueError, 'identity receipt'):
                board.run_program(args)
            identity = {'device': 'EP4CE115F29C7', 'project': 'n2m_de2_115',
                        'sha256': hashlib.sha256(b'image').hexdigest()}
            sof.with_suffix('.json').write_text(json.dumps(identity))
            args.yes = False
            self.assertEqual(0, board.run_program(args)[0])
            sof.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'identity/hash'):
                board.run_program(args)
            sof.write_bytes(b'image')
            args.board = 'de10_lite'
            with self.assertRaisesRegex(ValueError, 'identity/hash'):
                board.run_program(args)


if __name__ == '__main__':
    unittest.main()
