"""Timing identity records actual binaries and distinguishes dirty snapshots."""
from pathlib import Path
import subprocess
import sys
from dataclasses import replace
import tempfile
import unittest
from unittest.mock import patch
from tools.build.execution_identity import snapshot, resolve_tool
from tools.build.regression import Entry, recipe_digest


class IdentityTests(unittest.TestCase):
    def test_relative_tools_and_path_use_execution_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'bin').mkdir()
            tool = root / 'bin/compiler'
            tool.write_text('#!/bin/sh\nexit 0\n')
            tool.chmod(0o755)
            self.assertEqual(resolve_tool(root, 'bin/compiler'), str(tool))
            with patch.dict('os.environ', {'PATH': 'bin'}):
                self.assertEqual(resolve_tool(root, 'compiler'), str(tool))
                self.assertIsNone(resolve_tool(root, 'missing'))

    def test_dirty_checkout_and_resource_changes_are_not_hidden(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            (root / 'source.py').write_text('pass\n')
            subprocess.run(['git', '-C', str(root), 'add', 'source.py'], check=True)
            subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                            'commit', '-qm', 'fixture'], check=True)
            entry = Entry('python:x', 'infra', None, ('python3', '-B', 'source.py'), 5)
            with patch('tools.build.execution_identity.importlib.metadata.distributions', return_value=[]):
                before = snapshot(root, entry)
                (root / 'source.py').write_text('raise SystemExit(1)\n')
                after = snapshot(root, entry)
            self.assertTrue(before['clean_checkout'])
            self.assertFalse(after['clean_checkout'])
            self.assertEqual(before['tree'], after['tree'])
            self.assertEqual(before['recipe_sha256'], recipe_digest(entry))
            self.assertEqual(before['recipe_sha256'], after['recipe_sha256'])
            self.assertNotEqual(before['snapshot_sha256'], after['snapshot_sha256'])
            self.assertEqual(len(before['tools']['launcher_python']['sha256']), 64)
            self.assertEqual(before['effective_argv'][0], sys.executable)
            with patch('tools.build.execution_identity.importlib.metadata.distributions', return_value=[]):
                alternate = snapshot(root, replace(entry, argv=('/bin/sh', '-c', 'true')),
                                     effective_argv=['/bin/sh', '-c', 'true'])
            self.assertEqual(alternate['tools']['command']['path'], str(Path('/bin/sh').resolve()))
            self.assertNotEqual(before['recipe_sha256'], alternate['recipe_sha256'])
            self.assertEqual(alternate['tools']['launcher_python'], before['tools']['launcher_python'])
            self.assertIn('launcher_python_packages', alternate)
            self.assertIn('pending', before['qualification'])
            self.assertEqual(before['compiler_cache_environment'],
                             {'CCACHE_DISABLE': '1', 'SCCACHE_DISABLE': '1'})
