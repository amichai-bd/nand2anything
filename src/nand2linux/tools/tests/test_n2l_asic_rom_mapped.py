"""Fast synthetic fail-closed tests for exact mapped Linux ROM extraction."""
import copy
import json
import os
import subprocess
import tempfile
import time
from unittest import mock
from contextlib import redirect_stdout, redirect_stderr
import io
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import n2l_asic_rom_mapped as dut


def model(ports, primitive, connections):
    directions = {p: 'output' if p == 'Q' or p == 'X' else 'input' for p in ports}
    return {'ports': {p: {'bits': [i + 2], 'direction': directions[p]} for i, p in enumerate(ports)},
            'cells': {'function': {'type': primitive, 'connections': connections,
                                   'port_directions': {p: 'output' if p in ('Y', 'Q') else 'input' for p in connections}}}}


def fixture():
    models = {
        'sg13g2_or2_1': model(['A', 'B', 'X'], '$_OR_', {'A': [2], 'B': [3], 'Y': [4]}),
        'sg13g2_dfrbp_1': model(['CLK', 'D', 'Q', 'RESET_B'], '$_DFF_PN0_',
                               {'C': [2], 'D': [3], 'Q': [4], 'R': [5]})}
    cells, prev = {}, 3
    for i in range(7):
        conns = {'A': [prev], 'B': [4 + i], 'X': [20 + i]}
        cells[f'combine{i}'] = {'type': 'sg13g2_or2_1', 'parameters': {}, 'connections': conns,
                                'port_directions': {'A': 'input', 'B': 'input', 'X': 'output'}}
        prev = 20 + i
    cells['state'] = {'type': 'sg13g2_dfrbp_1', 'parameters': {},
                      'connections': {'CLK': [2], 'D': [prev], 'Q': [30], 'RESET_B': ['1']},
                      'port_directions': {'CLK': 'input', 'D': 'input', 'Q': 'output', 'RESET_B': 'input'}}
    nets = {dut.ALIASES['clk_i']: {'bits': [2]}, dut.ALIASES['address_i']: {'bits': list(range(3, 11))},
            dut.ALIASES['read_data_o']: {'bits': [30] * 128}}
    return {'modules': {dut.TOP: {'netnames': nets, 'cells': cells}}}, models


class Extraction(unittest.TestCase):
    def setUp(self):
        self.design, self.models = fixture()
        self.module = self.design['modules'][dut.TOP]

    def reject(self, text):
        with self.assertRaisesRegex(ValueError, text):
            dut.extract(self.design, self.models)

    def test_exact_cells_and_pins_preserved(self):
        cone = dut.extract(self.design, self.models)
        self.assertEqual(cone['cells'], self.module['cells'])
        self.assertEqual(cone['stateful_cells'], ['state'])
        text = dut.verilog(cone)
        for name in self.module['cells']:
            self.assertIn('\\' + name + ' ', text)
        self.assertNotIn('always', text)

    def test_missing_alias(self):
        self.module['netnames']['similar.output'] = self.module['netnames'].pop(dut.ALIASES['read_data_o'])
        self.reject('missing exact boundary alias')

    def test_width_drift(self):
        self.module['netnames'][dut.ALIASES['address_i']]['bits'].pop()
        self.reject('boundary width/order drift')

    def test_order_drift(self):
        self.module['netnames'][dut.ALIASES['address_i']]['upto'] = 1
        self.reject('boundary width/order drift')

    def test_input_alias_overlap(self):
        self.module['netnames'][dut.ALIASES['address_i']]['bits'][0] = 2
        self.reject('nine distinct')

    def test_output_cell_omitted(self):
        del self.module['cells']['state']
        self.reject('missing/multiple driver')

    def test_transitive_cell_omitted(self):
        del self.module['cells']['combine3']
        self.reject('missing/multiple driver')

    def test_hidden_storage_input(self):
        self.module['cells']['state']['connections']['RESET_B'] = [99]
        self.reject('missing/multiple driver')

    def test_missing_pin(self):
        del self.module['cells']['state']['connections']['RESET_B']
        del self.module['cells']['state']['port_directions']['RESET_B']
        self.reject('missing/extra cell pin')

    def test_extra_pin(self):
        self.module['cells']['state']['connections']['ENABLE'] = ['1']
        self.module['cells']['state']['port_directions']['ENABLE'] = 'input'
        self.reject('missing/extra cell pin')

    def test_original_unused_output_omission_preserved(self):
        self.models['sg13g2_dfrbp_1']['ports']['Q_EXTRA'] = {'bits': [4], 'direction': 'output'}
        cone = dut.extract(self.design, self.models)
        self.assertNotIn('Q_EXTRA', cone['cells']['state']['connections'])
        self.assertNotIn('Q_EXTRA', dut.verilog(cone))

    def test_original_empty_output_preserved(self):
        self.models['sg13g2_dfrbp_1']['ports']['Q_EXTRA'] = {'bits': [4], 'direction': 'output'}
        self.module['cells']['state']['connections']['Q_EXTRA'] = []
        self.module['cells']['state']['port_directions']['Q_EXTRA'] = 'output'
        cone = dut.extract(self.design, self.models)
        self.assertIn('Q_EXTRA', cone['cells']['state']['connections'])
        self.assertIn('.\\Q_EXTRA ()', dut.verilog(cone))

    def test_unknown_cell(self):
        self.module['cells']['state']['type'] = 'some_guessed_ff'
        self.reject('unsupported mapped cell')

    def test_unknown_model_function(self):
        self.models['sg13g2_dfrbp_1']['cells']['function']['type'] = '$_DFF_NN0_'
        self.reject('unsupported Liberty model')

    def test_clock_disconnected(self):
        self.module['cells']['state']['connections']['CLK'] = ['0']
        self.reject('storage clock not exact')

    def test_unknown_output(self):
        self.module['netnames'][dut.ALIASES['read_data_o']]['bits'][0] = 'x'
        self.reject('unknown boundary bit')

    def test_duplicate_driver(self):
        self.module['cells']['other'] = copy.deepcopy(self.module['cells']['state'])
        self.reject('missing/multiple driver')

    def test_missing_function_model(self):
        self.models['sg13g2_dfrbp_1']['cells'] = {}
        self.reject('missing Liberty output function')

    def test_blackbox_model(self):
        self.models['sg13g2_dfrbp_1']['attributes'] = {'blackbox': '1'}
        self.reject('blackbox model')


class Emission(unittest.TestCase):
    def setUp(self):
        design, models = fixture()
        self.cone = dut.extract(design, models)
        nets = {b for cell in self.cone['cells'].values() for bs in cell['connections'].values()
                for b in bs if type(b) is int}
        self.module = {'cells': copy.deepcopy(self.cone['cells']),
                       'netnames': {f'n_{b}': {'bits': [b]} for b in nets},
                       'ports': {p: {'bits': data['bits']} for p, data in self.cone['boundary'].items()}}
        self.readback = {'modules': {'n2l_mapped_rom_cone': self.module}}

    def test_exact_roundtrip(self):
        self.assertEqual(dut.verify_emitted(self.cone, self.readback)['cells_compared'], 8)

    def test_cell_omission(self):
        del self.module['cells']['state']
        with self.assertRaisesRegex(ValueError, 'cell set differs'):
            dut.verify_emitted(self.cone, self.readback)

    def test_sequential_pin_change(self):
        self.module['cells']['state']['connections']['CLK'] = [3]
        with self.assertRaisesRegex(ValueError, 'pin/bit connections differ'):
            dut.verify_emitted(self.cone, self.readback)

    def test_output_bit_mutation(self):
        self.module['ports']['read_data_o']['bits'] = ['0'] * 128
        with self.assertRaisesRegex(ValueError, 'boundary bit mapping differs'):
            dut.verify_emitted(self.cone, self.readback)

    def test_original_nets_collapsed(self):
        self.module['netnames']['n_3']['bits'] = [2]
        with self.assertRaisesRegex(ValueError, 'nets became aliased'):
            dut.verify_emitted(self.cone, self.readback)


class SharedDriver(unittest.TestCase):
    def test_exact_shared_driver_argv(self):
        argv = dut.gatesim_command(Path('/repo'), Path('/repo/workdir/cone.v'),
                                   Path('/repo/workdir/cells.v'), Path('/repo/workdir/proof'),
                                   Path('/tools/verilator'),
                                   'src.nand2linux.dv.other.test_n2l_asic_rom_mapped')
        self.assertEqual(argv[1], '/repo/tools/build/cocotb_driver.py')
        self.assertNotIn('--compile-jobs', argv)
        self.assertEqual(argv[argv.index('--max-cycles') + 1], '131585')
        sources = [argv[i + 1] for i, a in enumerate(argv) if a == '--source']
        self.assertEqual(sources, ['/repo/workdir/proof/generated.vlt',
                                   '/repo/workdir/cells.v', '/repo/workdir/cone.v'])

    def test_output_outside_workdir_rejected(self):
        with self.assertRaisesRegex(ValueError, 'below workdir'):
            dut.gatesim_command(Path('/repo'), Path('/repo/workdir/cone.v'),
                                Path('/repo/workdir/cells.v'), Path('/repo/src/proof'),
                                Path('/tools/verilator'), 'test_rom')


class DriverLifecycle(unittest.TestCase):
    def test_regular_failure_preserves_stdout_stderr_and_reaps(self):
        result, life = dut._run_driver([sys.executable, '-c',
            "import sys;print('ordinary stdout');print('ordinary stderr',file=sys.stderr);sys.exit(7)"],
            cwd=Path.cwd(), env=os.environ.copy(), timeout=10)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, 'ordinary stdout\n')
        self.assertEqual(result.stderr, 'ordinary stderr\n')
        self.assertFalse(life['timed_out'])
        self.assertTrue(life['driver_reaped'])
        self.assertEqual(life['signals_sent'], [])

    def test_timeout_kills_ignoring_grandchild_and_reaps_driver(self):
        with tempfile.TemporaryDirectory() as directory:
            ready = Path(directory) / 'driver-and-grandchild-ready'
            child = ("import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);"
                     "print('child-ready',flush=True);time.sleep(60)")
            parent = ("import subprocess,sys,time;from pathlib import Path;"
                      f"p=subprocess.Popen([sys.executable,'-c',{child!r}],stdout=subprocess.PIPE,text=True);"
                      "print(p.stdout.readline().strip(),flush=True);print(p.pid,flush=True);"
                      f"Path({str(ready)!r}).write_text('ready');time.sleep(60)")
            real_popen = subprocess.Popen

            def launch(*args, **kwargs):
                process = real_popen(*args, **kwargs)
                communicate = process.communicate
                first_call = True

                def expire_after_readiness(*a, **kw):
                    nonlocal first_call
                    if first_call:
                        first_call = False
                        # Bound startup independently. The mocked deadline does
                        # not fire until both real processes are demonstrably
                        # ready, the child ignores TERM, and output is flushed.
                        deadline = time.monotonic() + 10
                        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                            time.sleep(0.01)
                        self.assertTrue(ready.exists(), 'bounded driver/grandchild startup failed')
                        raise subprocess.TimeoutExpired(process.args, kw['timeout'])
                    return communicate(*a, **kw)

                process.communicate = expire_after_readiness
                return process

            with mock.patch.object(dut.subprocess, 'Popen', side_effect=launch):
                result, life = dut._run_driver([sys.executable, '-c', parent],
                    cwd=Path.cwd(), env=os.environ.copy(), timeout=0.01, terminate_grace=0.05)
        self.assertEqual(result.returncode, 124)
        self.assertIn('child-ready', result.stdout)
        child_pid = int(result.stdout.splitlines()[1])
        self.assertTrue(life['timed_out'])
        self.assertTrue(life['driver_reaped'])
        self.assertIn('SIGTERM', life['signals_sent'])
        self.assertIn('SIGKILL', life['signals_sent'])
        # The orphan may briefly be a zombie awaiting the host reaper, but
        # it must never remain a runnable compiler/simulator descendant.
        state = None
        for _ in range(100):
            try:
                record = Path(f'/proc/{child_pid}/stat').read_text()
            except (FileNotFoundError, ProcessLookupError):
                # Reaped between polls, possibly mid-read: /proc raises either.
                state = 'gone'
                break
            state = record.split(') ', 1)[1].split()[0]
            if state == 'Z':
                break
            time.sleep(0.01)
        self.assertIn(state, ('gone', 'Z'))

    def test_timeout_receipt_is_written_before_error(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            work = root / 'workdir'
            work.mkdir()
            files = [work / n for n in ('cone.v', 'cells.v', 'expected.json')]
            for f in files:
                f.write_text('fixture')
            life = {'timed_out': True, 'driver_returncode': -15,
                    'owned_process_group': 123, 'signals_sent': ['SIGTERM', 'SIGKILL'],
                    'driver_reaped': True}
            completed = subprocess.CompletedProcess(['fixture'], 124, 'partial stdout', 'partial stderr')
            output = work / 'run'
            with mock.patch.object(dut, '_run_driver', return_value=(completed, life)), \
                 self.assertRaisesRegex(ValueError, 'recommended 1s bound'):
                dut.run_gatesim(root, *files, output, Path('/tool/verilator'), timeout=1)
            receipt = json.loads((output / 'run.json').read_text())
            self.assertTrue(receipt['timed_out'])
            self.assertTrue(receipt['driver_reaped'])
            self.assertEqual(receipt['compile_jobs'], 2)
            self.assertEqual(receipt['exit_code'], 124)
            self.assertEqual((output / 'driver.log').read_text(), 'partial stdoutpartial stderr')


class CommandLine(unittest.TestCase):
    def test_help_lists_each_bounded_step(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as raised:
            dut.main(['--help'])
        self.assertEqual(raised.exception.code, 0)
        for command in ('extract', 'verify-emitted', 'simulate'):
            self.assertIn(command, out.getvalue())

    def test_subcommand_and_required_inputs(self):
        for argv in ([], ['extract'], ['verify-emitted'], ['simulate']):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()), \
                 self.assertRaises(SystemExit) as raised:
                dut.main(argv)
            self.assertEqual(raised.exception.code, 2)

    def test_simulate_parser_uses_shared_driver_defaults(self):
        args = dut.create_parser().parse_args(['simulate', '--root', '/repo',
            '--cone', 'cone.v', '--models', 'cells.v', '--expected', 'expected.json',
            '--output', '/repo/workdir/test', '--verilator', '/tool/verilator'])
        self.assertEqual(args.timeout_seconds, 600)
        self.assertFalse(hasattr(args, 'compile_jobs'))

    def test_missing_artifact_is_nonzero(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'workdir/receipt.json'
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                dut.main(['verify-emitted', '--root', directory, '--manifest', 'missing-manifest.json',
                          '--readback', 'missing-readback.json', '--output', str(out)])
            self.assertEqual(raised.exception.code, 1)
            self.assertFalse(out.exists())

    def test_outside_workdir_rejected_before_launch(self):
        with mock.patch.object(dut, 'run_gatesim') as launch, \
             redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            dut.main(['simulate', '--root', '/repo', '--cone', 'cone.v', '--models', 'cells.v',
                      '--expected', 'expected.json', '--output', '/repo/src/test',
                      '--verilator', '/tool/verilator'])
        self.assertEqual(raised.exception.code, 1)
        launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
