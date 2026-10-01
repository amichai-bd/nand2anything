"""Offline launcher discovery and one-shot dependency fallback."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import dashboard as cli


class LauncherTests(unittest.TestCase):
    def test_remote_transports_are_owner_repo(self):
        for origin in ('https://example.test/owner/repo.git',
                       'ssh://git@example.test:12051/owner/repo.git',
                       'git@example.test:owner/repo.git', 'example.test:owner/repo'):
            self.assertEqual(cli.origin_project(origin), 'https://example.test/owner/repo')

    def test_invalid_remotes_are_sanitized(self):
        for origin in ('', '/tmp/repo', 'file:///repo', 'http://example.test/a/b',
                       'https://token:secret@example.test/a/b',
                       'ssh://git:secret@example.test/a/b',
                       'https://example.test/a/b?token=secret',
                       'https://example.test/a/b#secret',
                       'https://example.test:bad/a/b',
                       'https://example.test:8443/a/b',
                       'git@example.test:a/../b', 'git@example.test:repo',
                       'https://example.test/a/b/repo.git'):
            with self.subTest(origin=origin), self.assertRaises(ValueError) as error:
                cli.origin_project(origin)
            self.assertNotIn('secret', str(error.exception))

    def test_default_ignores_caller_cwd(self):
        with patch.object(Path, 'cwd', return_value=Path('/unrelated')):
            self.assertEqual(cli.parser().parse_args([]).root, cli.SCRIPT_ROOT)

    def test_demo_and_explicit_project_do_not_read_git(self):
        for args in (['--demo'], ['--root', '/tmp', '--project', 'https://host/a/b']):
            with patch.object(cli, 'git_value', side_effect=AssertionError('no discovery')):
                options = cli.resolve_options(cli.parser().parse_args(args))
                self.assertEqual(options.root, options.root.resolve())

    def test_selected_repository_origin(self):
        Path('workdir/dashboard').mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir='workdir/dashboard') as directory:
            subprocess.run(['git', 'init', '-q', directory], check=True)
            subprocess.run(['git', '-C', directory, 'remote', 'add', 'origin',
                            'ssh://git@example.test:12051/owner/repo.git'], check=True)
            options = cli.resolve_options(cli.parser().parse_args(['--root', directory]))
            self.assertEqual(options.project, 'https://example.test/owner/repo')
            self.assertEqual(options.root, Path(directory).resolve())

    def test_git_failure_and_timeout_do_not_echo_stderr(self):
        for failure in (subprocess.CalledProcessError(1, 'git', stderr='secret'),
                        subprocess.TimeoutExpired('git', 5), FileNotFoundError()):
            with patch.object(cli.subprocess, 'run', side_effect=failure) as run:
                with self.assertRaises(ValueError) as error:
                    cli.git_value(Path('/repo'), 'remote', 'get-url', 'origin')
                self.assertNotIn('secret', str(error.exception))
                self.assertEqual(run.call_args.kwargs['timeout'], 5)

    def test_installed_dependency_never_reexecutes(self):
        with patch.object(cli.importlib.util, 'find_spec', return_value=object()), \
                patch.object(cli.os, 'execve', side_effect=AssertionError('no exec')):
            cli.dependency_fallback()

    def test_main_checkout_environment_fallback_preserves_args(self):
        python = Path('/main/workdir/dashboard/venv/bin/python')
        with patch.object(cli.importlib.util, 'find_spec', return_value=None), \
                patch.dict(os.environ, {}, clear=True), \
                patch.object(cli, 'SCRIPT_ROOT', Path('/linked')), \
                patch.object(cli, 'git_value', return_value='/main/.git'), \
                patch.object(Path, 'is_file', lambda path: path == python), \
                patch.object(cli.os, 'access', return_value=True), \
                patch.object(cli.sys, 'argv', ['dashboard.py', '--demo', '--refresh', '0']), \
                patch.object(cli.os, 'execve', side_effect=SystemExit(19)) as execute:
            with self.assertRaises(SystemExit):
                cli.dependency_fallback()
            path, argv, env = execute.call_args.args
            self.assertEqual(path, str(python))
            self.assertEqual(argv[2:], ['--demo', '--refresh', '0'])
            self.assertEqual(Path(argv[1]), Path(cli.__file__).resolve())
            self.assertEqual(env['N2A_DASHBOARD_REEXEC'], '1')

    def test_missing_or_already_tried_environment_stops(self):
        for env in ({}, {'N2A_DASHBOARD_REEXEC': '1'}):
            with patch.dict(os.environ, env, clear=True), \
                    patch.object(cli.importlib.util, 'find_spec', return_value=None), \
                    patch.object(cli, 'git_value', side_effect=ValueError()), \
                    patch.object(Path, 'is_file', return_value=False), \
                    patch.object(cli.os, 'execve', side_effect=AssertionError('no exec')):
                with self.assertRaisesRegex(ValueError, 'needs Textual'):
                    cli.dependency_fallback()

    def test_broken_executable_stops_without_loop(self):
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(cli.importlib.util, 'find_spec', return_value=None), \
                patch.object(cli, 'git_value', side_effect=ValueError()), \
                patch.object(Path, 'is_file', return_value=True), \
                patch.object(cli.os, 'access', return_value=True), \
                patch.object(cli.os, 'execve', side_effect=OSError('broken')) as execute:
            with self.assertRaisesRegex(ValueError, 'needs Textual'):
                cli.dependency_fallback()
            self.assertEqual(execute.call_count, 1)

    def test_help_without_dependency_or_origin(self):
        with patch.object(cli.sys, 'argv', ['dashboard.py', '--help']), \
                patch.object(cli, 'git_value', side_effect=AssertionError('no git')), \
                patch.object(cli, 'dependency_fallback', side_effect=AssertionError('no import')), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                cli.main()
            self.assertEqual(result.exception.code, 0)
