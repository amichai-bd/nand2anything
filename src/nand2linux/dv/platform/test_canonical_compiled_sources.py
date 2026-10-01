"""Offline ABI relocation/build boundary checks; never invokes a compiler."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from . import compiled_checkpoint

SW = Path(__file__).resolve().parents[2] / 'sw'


class Sources(unittest.TestCase):
    def test_owned_c_and_header_unchanged(self):
        for name, digest in {
            'machine_checkpoint.c': 'cbab8af489c1061d89d5c62e76d54f100fc9ad3c6c623db73471c11fa7e6add1',
            'csr.h': '08a97e1313ee4ff58a49b35bb700e45efe87c3a76f21283da74fcb5b927995da',
        }.items():
            self.assertEqual(hashlib.sha256((SW/name).read_bytes()).hexdigest(), digest)

    def test_relocation_and_preserved_scratch(self):
        ld = (SW / 'canonical_machine_checkpoint.ld').read_text()
        self.assertIn('checkpoint_base = 0x80000000;', ld)
        self.assertIn('signature = checkpoint_base + 0x300;', ld)
        self.assertIn('checkpoint_stack = checkpoint_base + 0x400;', ld)
        self.assertIn('ASSERT(. <= signature', ld)
        self.assertIn('SIZEOF(.data) == 0 && SIZEOF(.bss) == 0', ld)
        assembly = (SW / 'canonical_machine_checkpoint.S').read_text()
        self.assertLess(assembly.index('sw t1, 4(sp)'), assembly.index('la t1, signature'))
        self.assertIn('sw t0, 4(t1)', assembly)
        self.assertIn('sw t0, 8(t1)', assembly)
        self.assertIn('sw t0, 12(t1)', assembly)
        self.assertIn('lw t0, 0(sp)\n    lw t1, 4(sp)\n    addi sp, sp, 16\n    mret', assembly)

    def test_real_builder_invocation_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            calls = []
            def run(args, **kwargs):
                calls.append(args)
                if args[1:3] == ['-O', 'binary']:
                    Path(args[-1]).write_bytes(bytes.fromhex('13000000'))
                return subprocess.CompletedProcess(args, 0, 'compiler version\n', '')
            with patch.object(compiled_checkpoint.Path, 'cwd', return_value=Path(directory)), \
                    patch.object(compiled_checkpoint.shutil, 'which', side_effect=lambda value: '/usr/bin/' + value), \
                    patch.object(compiled_checkpoint.subprocess, 'run', side_effect=run):
                self.assertEqual(compiled_checkpoint.compile_checkpoint(canonical=True), [0x13])
                canonical = calls[0]
                calls.clear()
                self.assertEqual(compiled_checkpoint.compile_checkpoint(), [0x13])
                retained = calls[0]
            def normalized(args):
                return [a.replace('canonical_machine_checkpoint', 'machine_checkpoint') for a in args]
            self.assertEqual(normalized(canonical), retained)
            self.assertIn(str(SW / 'machine_checkpoint.c'), canonical)
            self.assertNotIn(str(SW / 'canonical_machine_checkpoint.c'), canonical)

    def test_builder_rejects_diagnostics(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(compiled_checkpoint.Path, 'cwd', return_value=Path(directory)), \
                patch.object(compiled_checkpoint.shutil, 'which', return_value='/compiler'), \
                patch.object(compiled_checkpoint.subprocess, 'run', return_value=
                    subprocess.CompletedProcess([], 0, '', 'warning: poisoned build')):
            with self.assertRaises(RuntimeError):
                compiled_checkpoint.compile_checkpoint(canonical=True)
