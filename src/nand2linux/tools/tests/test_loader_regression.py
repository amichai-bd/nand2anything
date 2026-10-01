"""Fresh loader preparation boundaries, without invoking an HDL tool."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import abi_regression, loader_regression as adapter


class LoaderPreparationTests(unittest.TestCase):
    def test_missing_compiler_stops_before_any_command(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(adapter.shutil, 'which', return_value=None), \
                patch.object(adapter.subprocess, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'missing RISC-V'):
                adapter.prepare(Path(tmp))
            run.assert_not_called()

    def test_failed_or_diagnostic_command_is_retained_and_stops(self):
        for rc, stdout, stderr in [(1, '', ''), (0, '', 'warning'), (0, 'warning: bad', '')]:
            with self.subTest(rc=rc, stdout=stdout, stderr=stderr), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(adapter.shutil, 'which', return_value='/compiler'), \
                    patch.object(adapter.subprocess, 'run', return_value=subprocess.CompletedProcess([], rc, stdout, stderr)) as run:
                with self.assertRaisesRegex(ValueError, 'diagnostics'):
                    adapter.prepare(Path(tmp))
                self.assertEqual(run.call_count, 1)
                self.assertEqual(run.call_args.kwargs['timeout'], 15)
                record = json.loads((Path(tmp)/'command-0.json').read_text())
                self.assertEqual((record['returncode'], record['stdout'], record['stderr']), (rc, stdout, stderr))
                self.assertFalse((Path(tmp)/'n2l_boot_rom.hex').exists())

    def test_registry_preserves_original_oracle_and_only_adds_fresh_inputs(self):
        target = adapter.TARGETS[0]
        original = json.loads((adapter.ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets'][target]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = root/'src/nand2linux/cfg/targets.json'
            registry.parent.mkdir(parents=True)
            registry.write_text(json.dumps({'targets': {target: original}}))
            output, simulation = root/'workdir/image', root/'workdir/simulation'
            def prepare(path):
                (path/'boot_loader.bin').write_bytes(b'fake-binary')
                (path/'n2l_boot_rom.hex').write_text('fake-rom')
                return 0
            with patch.object(adapter, 'ROOT', root), patch.object(abi_regression, 'ROOT', root), \
                    patch.object(adapter, 'prepare', side_effect=prepare), \
                    patch.object(adapter.run_history, 'call_step', side_effect=lambda name, fn: fn()), \
                    patch.object(adapter.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
                self.assertEqual(adapter.execute(target, output, simulation), 0)
                staged = json.loads((output/'registry.json').read_text())['targets'][target]
                self.assertEqual(staged.pop('runtime_inputs'), ['workdir/image/boot_loader.bin', 'workdir/image/n2l_boot_rom.hex'])
                self.assertEqual(staged, original)
                self.assertEqual(run.call_args.args[0][-2:], ['test', target])
                self.assertEqual(run.call_args.kwargs['timeout'], original['timeout_seconds'] + 5)
                with self.assertRaises(ValueError):
                    adapter.execute(target, output, simulation)

    def test_preparation_failure_cannot_launch_simulator(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = adapter.TARGETS[0]
            registry = root/'src/nand2linux/cfg/targets.json'
            registry.parent.mkdir(parents=True)
            registry.write_text(json.dumps({'targets': {target: {'timeout_seconds': 1}}}))
            with patch.object(adapter, 'ROOT', root), patch.object(abi_regression, 'ROOT', root), \
                    patch.object(adapter, 'prepare', return_value=3), \
                    patch.object(adapter.run_history, 'call_step', side_effect=lambda name, fn: fn()), \
                    patch.object(adapter.subprocess, 'run') as run:
                self.assertEqual(adapter.execute(target, root/'workdir/image', root/'workdir/sim'), 3)
                run.assert_not_called()

    def test_historical_loader_is_not_silently_replaced(self):
        with self.assertRaisesRegex(ValueError, 'unsupported'):
            adapter.execute('n2l_loader_smoke', Path('unused'), Path('unused'))


if __name__ == '__main__':
    unittest.main()
