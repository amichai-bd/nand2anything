"""Fake compiler checks for fresh offline relay preparation."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import host_relay_regression as adapter


class PreparationTests(unittest.TestCase):
    def test_current_workbench_oracle_requires_exact_delete_capability(self):
        from src.nand2linux.tools.tests import test_n2l_workbench_relay as oracle
        expected = (b'N2LW2\0file-v1;idle-child-v1;no-replace-publish-v1;'
                    b'file-burst-v1/4;file-hash-v1/55/60;file-delete-v1\0IDLE')
        self.assertEqual(oracle.READY, expected)

    def test_flags_and_sources(self):
        for kind in adapter.RECIPES:
            argv = adapter.compile_argv(kind, '/clang', Path('/out'))
            for flag in ('-DN2L_LIVE_HOST_TEST', '-Werror', '-fsanitize=address,undefined'):
                self.assertIn(flag, argv)
            self.assertEqual('-DN2L_LIVE_WORKBENCH' in argv, kind == 'workbench')
            self.assertEqual('-D_GNU_SOURCE' in argv, kind == 'workbench')
            self.assertEqual(argv[-2:], ['-o', '/out/relay-host'])
        with self.assertRaises(ValueError):
            adapter.compile_argv('invalid', '/clang', Path('/out'))

    def test_fresh_headers_compile_then_original_oracle(self):
        for kind, (module, variable) in adapter.RECIPES.items():
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as name, \
                    patch.object(adapter, 'ROOT', Path(name)), \
                    patch.object(adapter, 'tool', return_value='/clang'), \
                    patch.object(adapter.run_history, 'call_step', side_effect=lambda _, action: action()):
                output = Path(name)/'workdir/fresh'
                def run(argv, **kwargs):
                    if argv[0] == '/clang':
                        Path(argv[-1]).write_bytes(b'fake executable')
                    return subprocess.CompletedProcess(argv, 0, b'', b'')
                with patch.object(adapter.subprocess, 'run', side_effect=run) as command:
                    self.assertEqual(adapter.execute(kind, output), 0)
                    self.assertEqual(command.call_count, 2)
                    self.assertEqual(command.call_args.args[0][-2:], [module, '-v'])
                    self.assertEqual(command.call_args.kwargs['env'][variable], str(output/'relay-host'))
                    self.assertEqual((output/'wire.h').read_text(), adapter.n2l_live.c_definitions())
                    if kind == 'workbench':
                        self.assertEqual((output/'workbench_wire_generated.h').read_text(), adapter.n2l_workbench_wire.c_definitions())
                        self.assertEqual((output/'workbench_child_generated.h').read_text(), adapter.n2l_workbench_child_wire.c_definitions())
                    with self.assertRaises(FileExistsError):
                        adapter.execute(kind, output)

    def test_diagnostics_stop_before_oracle(self):
        with tempfile.TemporaryDirectory() as name, patch.object(adapter, 'ROOT', Path(name)), \
                patch.object(adapter, 'tool', return_value='/clang'), \
                patch.object(adapter.run_history, 'call_step', side_effect=lambda _, action: action()), \
                patch.object(adapter.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'', b'warning')) as command:
            self.assertEqual(adapter.execute('live', Path(name)/'workdir/fresh'), 1)
            self.assertEqual(command.call_count, 1)

    def test_output_boundary(self):
        for output in ('/tmp/unowned', adapter.ROOT/'workdir/../../escape'):
            with self.assertRaises(ValueError):
                adapter.execute('live', output)
        with tempfile.TemporaryDirectory() as name, patch.object(adapter, 'ROOT', Path(name)):
            (Path(name)/'workdir').symlink_to('/tmp', target_is_directory=True)
            with self.assertRaises(ValueError):
                adapter.execute('live', Path(name)/'workdir/fresh')


if __name__ == '__main__':
    unittest.main()
