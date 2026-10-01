"""ABI preparation boundary tests; no simulator or cross compiler required."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import abi_regression as adapter


class AbiPreparationTests(unittest.TestCase):
    def test_atomic_prepare_preserves_assembly_and_checks_linked_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            def run(argv, **kwargs):
                self.assertEqual(kwargs['timeout'], 15)
                if argv[0] == '/gcc':
                    self.assertIn('-march=rv32ima', argv)
                    Path(argv[-1]).write_bytes(b'elf')
                elif argv[0] == '/objcopy':
                    Path(argv[-1]).write_bytes(b'bin')
                return subprocess.CompletedProcess(argv, 0, '80000000 T _start\n' if argv[0] == '/nm' else '', '')
            with patch.object(adapter.shutil, 'which', side_effect=['/gcc', '/objcopy', '/nm']), \
                    patch.object(adapter.subprocess, 'run', side_effect=run), \
                    patch.object(adapter.atomic, 'check_image', return_value={'checked': True}) as check:
                self.assertEqual(adapter.prepare_atomic(output), 0)
                check.assert_called_once_with(b'elf', b'bin', {'_start': 0x80000000})
                self.assertEqual((output/'atomic/checkpoint.S').read_text(),
                    '.section .text.start\n.globl _start\n_start:\n'+adapter.atomic.vectors()['assembly'])
                linker = (output/'atomic/checkpoint.ld').read_text()
                self.assertIn('0x80000000', linker)
                self.assertIn('0x80000300', linker)
                self.assertNotIn('signature', linker)

    def test_atomic_command_failure_and_warning_stop(self):
        for rc, stdout, stderr in [(1, '', ''), (0, '', 'warning'), (0, 'warning: bad', '')]:
            with tempfile.TemporaryDirectory() as tmp, \
                    patch.object(adapter.shutil, 'which', return_value='/tool'), \
                    patch.object(adapter.subprocess, 'run', return_value=subprocess.CompletedProcess([], rc, stdout, stderr)) as run:
                with self.assertRaisesRegex(ValueError, 'diagnostics'):
                    adapter.prepare_atomic(Path(tmp))
                self.assertEqual(run.call_count, 1)
                self.assertFalse((Path(tmp)/'image-check.json').exists())

    def test_atomic_dispatch_uses_its_own_target_and_environment(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(adapter, 'ROOT', Path(tmp)), \
                patch.object(adapter.run_history, 'call_step', side_effect=lambda name, fn: fn()):
            output = Path(tmp)/'workdir/image'
            def prepare(path):
                (path/'atomic').mkdir()
                (path/'atomic/checkpoint.bin').write_bytes(b'1234')
                return 0
            with patch.object(adapter, 'prepare_atomic', side_effect=prepare), \
                    patch.object(adapter.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
                self.assertEqual(adapter.execute(output, Path(tmp)/'workdir/sim', kind='atomic'), 0)
                self.assertEqual(run.call_args.args[0][-1], 'n2l_atomic_encoding_vectors')
                self.assertEqual(run.call_args.kwargs['env']['N2L_ATOMIC_IMAGE'], str(output/'atomic/checkpoint.bin'))

    def test_fresh_checked_image_is_passed_to_original_target(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(adapter, 'ROOT', Path(tmp)), \
                patch.object(adapter.run_history, 'call_step', side_effect=lambda name, fn: fn()):
            output, workdir = Path(tmp)/'workdir/image', Path(tmp)/'workdir/sim'
            def prepare(path):
                image = path/'canonical_machine_checkpoint/checkpoint.bin'
                image.parent.mkdir()
                image.write_bytes(b'ABCD')
                return 0
            with patch.object(adapter, 'prepare', side_effect=prepare), \
                    patch.object(adapter.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
                self.assertEqual(adapter.execute(output, workdir), 0)
                self.assertEqual(run.call_args.args[0][-2:], ['test', 'n2l_canonical_compiled_checkpoint'])
                self.assertEqual(run.call_args.kwargs['env']['N2L_ABI_IMAGE_SHA256'], hashlib.sha256(b'ABCD').hexdigest())
                self.assertEqual(run.call_args.kwargs['timeout'], 120)
                with self.assertRaises(ValueError):
                    adapter.execute(output, workdir)

    def test_prepare_failure_stops_before_simulation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(adapter, 'ROOT', Path(tmp)), \
                patch.object(adapter.run_history, 'call_step', side_effect=lambda name, fn: fn()), \
                patch.object(adapter, 'prepare', return_value=3), patch.object(adapter.subprocess, 'run') as run:
            self.assertEqual(adapter.execute(Path(tmp)/'workdir/image', Path(tmp)/'workdir/sim'), 3)
            run.assert_not_called()

    def test_preparation_rejects_diagnostic_and_invalid_image(self):
        for stderr, invalid in [('warning', False), ('', True), ('', False)]:
            with self.subTest(stderr=stderr, invalid=invalid), tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp)
                image = output/'canonical_machine_checkpoint'
                image.mkdir()
                (image/'checkpoint.elf').write_bytes(b'elf')
                (image/'checkpoint.bin').write_bytes(b'bin')
                with patch.object(adapter.shutil, 'which', return_value='/nm'), \
                        patch.object(adapter.subprocess, 'run', side_effect=[
                            subprocess.CompletedProcess([], 0),
                            subprocess.CompletedProcess([], 0, '80000000 T _start\n', stderr)]), \
                        patch.object(adapter, 'check_image', side_effect=AssertionError('bad image') if invalid else None, return_value={'checked': True}) as check:
                    if stderr or invalid:
                        with self.assertRaises((ValueError, AssertionError)):
                            adapter.prepare(output)
                        self.assertFalse((output/'image-check.json').exists())
                    else:
                        self.assertEqual(adapter.prepare(output), 0)
                        check.assert_called_once_with(b'elf', b'bin', {'_start': 0x80000000})

    def test_paths_reject_escape_symlink_and_overlap(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(adapter, 'ROOT', Path(tmp)):
            root = Path(tmp)
            (root/'workdir').mkdir()
            (root/'workdir/link').symlink_to(root, target_is_directory=True)
            for path in (root/'outside', root/'workdir', root/'workdir/../escape', root/'workdir/link/new'):
                with self.assertRaises(ValueError):
                    adapter.fresh_path(path)
            with self.assertRaises(ValueError):
                adapter.execute(root/'workdir/a', root/'workdir/a/b')


if __name__ == '__main__':
    unittest.main()
