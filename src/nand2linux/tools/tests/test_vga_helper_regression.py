"""Bounded fake preparation checks; no compiler, target or UART execution."""
from pathlib import Path
import subprocess
import hashlib
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import vga_helper_regression as adapter


class PreparationTests(unittest.TestCase):
    def test_compile_flags_match_documented_contract(self):
        argv = adapter.compile_argv('/clang', '/lld', Path('/out'))
        for flag in ('--target=riscv32-linux-gnu', '-mabi=ilp32', '-static', '-nostdlib',
                     '-Werror', '-mno-relax', '-msmall-data-limit=0', '--ld-path=/lld'):
            self.assertIn(flag, argv)
        self.assertEqual(argv[-2:], ['-o', '/out'])

    def test_missing_or_wrong_tools_rejected(self):
        with patch.object(adapter.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(ValueError, 'missing'):
                adapter.tool('N2L_CLANG')
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / 'compiler'
            path.write_bytes(b'wrong tool')
            with patch.object(adapter.shutil, 'which', return_value=str(path)):
                with self.assertRaisesRegex(ValueError, 'pin'):
                    adapter.tool('N2L_CLANG')

    def test_linker_driver_name_survives_resolved_hash_check(self):
        with tempfile.TemporaryDirectory() as name:
            binary = Path(name)/'lld'
            binary.write_bytes(b'linker')
            driver = Path(name)/'ld.lld'
            driver.symlink_to(binary.name)
            with patch.dict(adapter.PINS, N2L_LLD=('ld.lld', hashlib.sha256(b'linker').hexdigest())), \
                    patch.object(adapter.shutil, 'which', return_value=str(driver)):
                self.assertEqual(adapter.tool('N2L_LLD'), str(driver))

    def test_compile_then_unchanged_test_and_no_target_execution(self):
        with tempfile.TemporaryDirectory() as name, patch.object(adapter, 'ROOT', Path(name)), \
                patch.object(adapter, 'tool', side_effect=lambda key: '/'+key), \
                patch.object(adapter.run_history, 'call_step', side_effect=lambda _, action: action()):
            output = Path(name) / 'workdir/fresh'
            def run(argv, **kwargs):
                if argv[0] == '/N2L_CLANG':
                    Path(argv[-1]).write_bytes(b'ELF')
                return subprocess.CompletedProcess(argv, 0, b'', b'')
            with patch.object(adapter.subprocess, 'run', side_effect=run) as command:
                self.assertEqual(adapter.execute(adapter.MODULES[0], output), 0)
                self.assertEqual(command.call_count, 2)
                argv = command.call_args.args[0]
                self.assertEqual(argv[-2:], [adapter.MODULES[0], '-v'])
                self.assertEqual(command.call_args.kwargs['env']['N2L_VGA_ELF'], str(output/'vga_text_read'))
                with self.assertRaises(FileExistsError):
                    adapter.execute(adapter.MODULES[0], output)

    def test_compile_diagnostic_stops_before_tests(self):
        with tempfile.TemporaryDirectory() as name, patch.object(adapter, 'ROOT', Path(name)), \
                patch.object(adapter, 'tool', return_value='/compiler'), \
                patch.object(adapter.run_history, 'call_step', side_effect=lambda _, action: action()), \
                patch.object(adapter.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'', b'warning')) as run:
            self.assertEqual(adapter.execute(adapter.MODULES[1], Path(name)/'workdir/fresh'), 1)
            self.assertEqual(run.call_count, 1)

    def test_unowned_or_escaping_output_rejected(self):
        with self.assertRaises(ValueError):
            adapter.execute(adapter.MODULES[0], '/tmp/unowned')
        with self.assertRaises(ValueError):
            adapter.execute(adapter.MODULES[0], adapter.ROOT/'workdir/../../escape')


if __name__ == '__main__':
    unittest.main()
