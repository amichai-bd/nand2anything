"""Fresh loader preparation boundaries, without invoking an HDL tool."""
import json
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import abi_regression, loader_regression as adapter


ROM = (adapter.ROOT/'src/nand2linux/dv/other/rom_images/n2l_boot_dma_rom_uart.hex').read_bytes()
BINARY = b''.join(bytes.fromhex(line)[::-1] for line in ROM.decode().splitlines())[:1424]


def write_inputs(path):
    (path/'boot_loader.bin').write_bytes(BINARY)
    (path/'n2l_boot_rom.hex').write_bytes(ROM)
    return 0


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
        for target in adapter.TARGETS:
            with self.subTest(target=target):
                original = json.loads((adapter.ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets'][target]
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    registry = root/'src/nand2linux/cfg/targets.json'
                    registry.parent.mkdir(parents=True)
                    registry.write_text(json.dumps({'targets': {target: original}}))
                    output, simulation = root/'workdir/image', root/'workdir/simulation'
                    with patch.object(adapter, 'ROOT', root), patch.object(abi_regression, 'ROOT', root), \
                            patch.object(adapter, 'prepare', side_effect=write_inputs), \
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

    def test_prepared_input_identity_failures_never_launch_rtl(self):
        cases = ('missing-rom', 'short-rom', 'changed-rom', 'missing-binary', 'changed-binary')
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                target = 'n2l_loader_smoke'
                registry = root/'src/nand2linux/cfg/targets.json'
                registry.parent.mkdir(parents=True)
                registry.write_text(json.dumps({'targets': {target: {'timeout_seconds': 300}}}))
                def prepare(path):
                    write_inputs(path)
                    if case == 'missing-rom':
                        (path/'n2l_boot_rom.hex').unlink()
                    elif case == 'short-rom':
                        (path/'n2l_boot_rom.hex').write_bytes(ROM[:-1])
                    elif case == 'changed-rom':
                        (path/'n2l_boot_rom.hex').write_bytes(bytes([ROM[0] ^ 1]) + ROM[1:])
                    elif case == 'missing-binary':
                        (path/'boot_loader.bin').unlink()
                    else:
                        (path/'boot_loader.bin').write_bytes(bytes([BINARY[0] ^ 1]) + BINARY[1:])
                    return 0
                with patch.object(adapter, 'ROOT', root), patch.object(abi_regression, 'ROOT', root), \
                        patch.object(adapter, 'prepare', side_effect=prepare), \
                        patch.object(adapter.run_history, 'call_step', side_effect=lambda name, fn: fn()), \
                        patch.object(adapter.subprocess, 'run') as run:
                    with self.assertRaises((ValueError, AssertionError)):
                        adapter.execute(target, root/'workdir/image', root/'workdir/simulation')
                    run.assert_not_called()
                    self.assertFalse((root/'workdir/image/registry.json').exists())
                    self.assertFalse((root/'workdir/simulation').exists())

    def test_smoke_recipe_declares_preparation_and_its_inputs(self):
        config = json.loads((adapter.ROOT/'cfg/regression.json').read_text())
        entry = config['entries']['registry:n2l_loader_smoke:test']
        self.assertEqual(entry['argv'], ['python3', '-m', 'src.nand2linux.tools.loader_regression',
                         '--target', 'n2l_loader_smoke', '--output', '{output}'])
        self.assertEqual(entry['timeout'], 385)
        self.assertEqual(set(entry['tools']), {'N2L_RISCV_GCC', 'N2L_RISCV_OBJCOPY', 'N2L_RISCV_NM'})
        self.assertIn('n2l_loader_smoke', adapter.TARGETS)
        self.assertEqual(set(entry['inputs']), {
            'src/nand2linux/sw/firmware/boot_loader.c',
            'src/nand2linux/sw/firmware/boot_loader_start.S',
            'src/nand2linux/sw/include/n2l/memory_map.h',
            'src/nand2linux/sw/include/n2l/uart16550.h',
            'src/nand2linux/cfg/memory_map.yaml',
            'src/nand2linux/cfg/memory_map_pin.json',
            'src/nand2linux/cfg/cached/source_manifest.json',
            'src/nand2linux/tools/n2l_boot.py',
            'src/nand2linux/tools/loader_regression.py',
            'src/nand2linux/dv/fpga/loader_oe_oracle.py'})
        # This fixture only supplies unit-test inputs; real preparation compiles sources.
        self.assertEqual(len(ROM), 8448)
        self.assertEqual(hashlib.sha256(ROM).hexdigest(), adapter.ROM_SHA)
        adapter.check_binary(BINARY)

    def test_unsupported_loader_target_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'unsupported'):
            adapter.execute('n2l_not_a_loader', Path('unused'), Path('unused'))


if __name__ == '__main__':
    unittest.main()
