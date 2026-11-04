"""Hardware-free tests of the bench registry, presence, ownership, login primitives and action log.

Standard library only. Devices are faked: jtagconfig output is the recorded
two-board chain (or synthesized error text), by-id paths are a stat stub, and
/proc is a temporary directory tree.
"""
import asyncio
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import actionlog  # noqa: E402
import auth  # noqa: E402
import bench  # noqa: E402
import presence  # noqa: E402
import registry  # noqa: E402
from ownership import Ownership, Refused  # noqa: E402

# Omarchy, both boards connected; the trailing blank line jtagconfig prints is trimmed.
RECORDED = (HERE / 'fixtures/jtagconfig_two_boards.txt').read_text()
DE2 = dict(cable='USB-Blaster [1-3.2]', uart='/dev/serial/by-id/usb-FTDI_TTL232R-3V3_FTATQ14W-if00-port0',
           camera='/dev/v4l/by-id/usb-Jieli_Technology_USB_Composite_Device-video-index0')
DE10 = dict(cable='USB-Blaster [1-3.1]', uart='/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_A10PIYJT-if00-port0')
FAST = dict(log2_n=10)   # test-only scrypt cost; production uses the module default


def local_config(root, boards=None, **settings):
    directory = Path(tempfile.mkdtemp(dir=root)) / 'bench'
    directory.mkdir(mode=0o700)
    data = dict(schema_version=1, boards=boards if boards is not None else {'de2-115': DE2, 'de10-lite': DE10},
                **settings)
    path = directory / registry.LOCAL_FILE
    path.write_text(json.dumps(data))
    path.chmod(0o600)
    return directory


class Temp(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='bench-test-', dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, self.root)

    def registry(self, **kwargs):
        return registry.load(directory=local_config(self.root, **kwargs))


class FakeProc:
    """A /proc tree: processes with a comm, a cmdline and open device links."""

    def __init__(self, root):
        self.root = Path(root) / 'proc'
        self.root.mkdir()

    def add(self, pid, comm, cmdline=(), fds=()):
        entry = self.root / str(pid)
        (entry / 'fd').mkdir(parents=True)
        (entry / 'comm').write_text(comm + '\n')
        (entry / 'cmdline').write_bytes(b'\0'.join(arg.encode() for arg in cmdline))
        for number, target in enumerate(fds):
            os.symlink(target, entry / 'fd' / str(number))


def runner(text=RECORDED, error=None):
    calls = []

    async def run():
        calls.append(1)
        return (None, error) if error else (text, None)
    run.calls = calls
    return run


class RegistryTests(Temp):
    def test_committed_registry_names_both_boards_and_their_idcodes(self):
        boards, projects, gate = registry.load_committed()
        self.assertEqual({b: boards[b].idcode for b in boards}, {'de2-115': '020F70DD', 'de10-lite': '031050DD'})
        self.assertTrue(boards['de2-115'].has_camera)
        self.assertFalse(boards['de10-lite'].has_camera)
        self.assertEqual(gate, dict(mem_available_gib=2, swap_free_gib=4, disk_free_gib=15))
        self.assertEqual(set(projects), {'n2t', 'n2m', 'n2d', 'n2l'})
        # The SPEC's board support table: n2t and n2l are DE2-115 only.
        self.assertEqual(set(projects['n2t']['boards']), {'de2-115'})
        self.assertEqual(set(projects['n2l']['boards']), {'de2-115'})
        self.assertEqual(set(projects['n2m']['boards']), {'de2-115', 'de10-lite'})

    def test_local_identities_compose_with_committed_boards(self):
        reg = self.registry(bind='192.168.1.20', port=9443, origins=['https://omarchy.lan:9443'])
        self.assertEqual(reg.board('de2-115').cable, DE2['cable'])
        self.assertEqual(reg.board('de10-lite').camera, None)
        self.assertEqual(reg.allowed_origins(), ('https://192.168.1.20:9443', 'https://omarchy.lan:9443'))
        self.assertEqual([p['id'] for p in reg.projects_for('de10-lite')], ['n2m', 'n2d'])
        self.assertTrue(all(p['adopted'] is False for p in reg.projects_for('de2-115')))

    def test_devices_must_be_named_by_stable_identity(self):
        for key, value in (('cable', 'USB-Blaster'), ('cable', 'USB-Blaster [1]'), ('uart', '/dev/ttyUSB0'),
                           ('camera', '/dev/video2'), ('uart', '/dev/serial/by-id/../ttyUSB0x/y')):
            with self.subTest(key=key, value=value):
                directory = local_config(Path(tempfile.mkdtemp(dir=self.root)),
                                         {'de2-115': dict(DE2, **{key: value})})
                with self.assertRaisesRegex(registry.RegistryError, 'stable identity'):
                    registry.load(directory=directory)

    def test_rejects_shared_identity_unknown_board_and_camera_on_cameraless_board(self):
        cases = [({'de2-115': DE2, 'de10-lite': dict(DE10, uart=DE2['uart'])}, 'already registered'),
                 ({'de1-soc': DE10}, 'unknown board'),
                 ({'de10-lite': dict(DE10, camera=DE2['camera'])}, 'no camera'),
                 ({'de10-lite': dict(DE10, jtag='x')}, 'unknown')]
        for boards, message in cases:
            with self.subTest(message=message):
                directory = local_config(Path(tempfile.mkdtemp(dir=self.root)), boards)
                with self.assertRaisesRegex(registry.RegistryError, message):
                    registry.load(directory=directory)

    def test_bind_is_lan_only(self):
        for bind in ('0.0.0.0', '8.8.8.8', '::', 'omarchy.local'):
            with self.subTest(bind=bind):
                directory = local_config(Path(tempfile.mkdtemp(dir=self.root)), bind=bind)
                with self.assertRaises(registry.RegistryError):
                    registry.load(directory=directory)
        for bind in ('127.0.0.1', '192.168.1.20', '10.0.0.5', 'fe80::1'):
            directory = local_config(Path(tempfile.mkdtemp(dir=self.root)), bind=bind)
            self.assertEqual(registry.load(directory=directory).bind, bind)

    def test_local_directory_and_secrets_must_be_private(self):
        directory = local_config(self.root)
        directory.chmod(0o750)
        with self.assertRaisesRegex(registry.RegistryError, 'chmod 700'):
            registry.load(directory=directory)
        directory.chmod(0o700)
        (directory / registry.LOCAL_FILE).chmod(0o644)
        with self.assertRaisesRegex(registry.RegistryError, 'chmod 600'):
            registry.load(directory=directory)

    def test_missing_local_directory_keeps_tabs_with_unregistered_devices(self):
        reg = registry.load(directory=self.root / 'absent')
        self.assertEqual(list(reg.boards), ['de2-115', 'de10-lite'])
        self.assertIsNone(reg.board('de2-115').cable)
        self.assertTrue(reg.warnings)

    def test_missing_setup_names_commands_and_refuses_unsafe_secrets(self):
        directory = local_config(self.root)
        self.assertEqual(registry.missing_setup(directory), ['bin/bench --set-password', 'bin/bench --make-cert'])
        for name in (registry.PASSWORD_FILE, registry.CERT_FILE, registry.KEY_FILE):
            (directory / name).write_text('x')
            (directory / name).chmod(0o600)
        self.assertEqual(registry.missing_setup(directory), [])
        (directory / registry.KEY_FILE).chmod(0o640)
        with self.assertRaises(registry.RegistryError):
            registry.missing_setup(directory)

    def test_serve_exits_nonzero_with_setup_command_before_any_import_of_the_server(self):
        directory = local_config(self.root)
        with mock.patch('sys.stderr') as stderr, mock.patch.object(bench, 'dependency_fallback') as fallback:
            self.assertEqual(bench.main(['--config-dir', str(directory)]), 2)
        fallback.assert_not_called()
        printed = ''.join(call.args[0] for call in stderr.write.call_args_list)
        self.assertIn('bin/bench --set-password', printed)
        self.assertIn('bin/bench --make-cert', printed)

    def test_set_password_writes_private_scrypt_hash(self):
        directory = self.root / 'fresh'
        with mock.patch('getpass.getpass', side_effect=['correct horse battery', 'correct horse battery']), \
                mock.patch.object(bench, 'hash_password', lambda p: auth.hash_password(p, **FAST)), \
                mock.patch('builtins.print'):
            bench.main(['--config-dir', str(directory), '--set-password'])
        stored = directory / registry.PASSWORD_FILE
        self.assertEqual(stat.S_IMODE(stored.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
        self.assertTrue(stored.read_text().startswith('scrypt$'))
        self.assertNotIn('correct horse', stored.read_text())
        self.assertTrue(auth.verify_password('correct horse battery', stored.read_text()))


class DependencyTests(Temp):
    """bin/bench picks a compatible aiohttp: this Python's when >= 3.14, else the bench venv, else refuses."""

    class Exec(Exception):
        """Stands in for os.execve, which never returns."""

    def checkout(self, venv):
        root = Path(tempfile.mkdtemp(dir=self.root)) / 'checkout'
        if venv:
            python = root / bench.VENV
            python.parent.mkdir(parents=True)
            python.write_text('#!/bin/sh\n')
            python.chmod(0o700)
        return root

    def fallback(self, version, venv, environ=None, textual=None):
        def installed(name):
            if version is None:
                raise bench.importlib.metadata.PackageNotFoundError(name)
            return version
        root = self.checkout(venv)
        with mock.patch.object(bench.importlib.metadata, 'version', installed), \
                mock.patch.object(bench.registry, 'ROOT', root), \
                mock.patch.object(bench.subprocess, 'run', side_effect=OSError), \
                mock.patch.dict(os.environ, environ or {}, clear=False), \
                mock.patch.object(bench.importlib.util, 'find_spec', lambda name: object() if textual else None), \
                mock.patch.object(bench.os, 'execve', side_effect=self.Exec) as execve:
            if environ is None:
                os.environ.pop('N2A_BENCH_REEXEC', None)
            try:
                bench.dependency_fallback(textual=textual is not None)
            except self.Exec:
                pass
        return root, execve

    def test_compatible_aiohttp_runs_in_place(self):
        for version in ('3.14.0', '3.14.5', '4.0.0'):
            _root, execve = self.fallback(version, venv=True)
            execve.assert_not_called()

    def test_incompatible_or_missing_aiohttp_selects_the_bench_venv(self):
        for version in ('3.9.1', '3.13.3', None):
            with self.subTest(version=version):
                root, execve = self.fallback(version, venv=True)
                self.assertEqual(execve.call_args.args[0], str(root / bench.VENV))
                self.assertEqual(execve.call_args.args[2]['N2A_BENCH_REEXEC'], '1')

    def test_incompatible_or_missing_aiohttp_without_venv_refuses_with_the_fix(self):
        for version, found in (('3.9.1', 'aiohttp 3.9.1 is too old'), (None, 'aiohttp is not installed')):
            with self.subTest(version=version):
                with self.assertRaises(SystemExit) as refused:
                    self.fallback(version, venv=False)
                self.assertIn('needs aiohttp >= 3.14', str(refused.exception))
                self.assertIn(found, str(refused.exception))
                self.assertIn('tools/bench/requirements.txt', str(refused.exception))
        with self.assertRaises(SystemExit):   # a re-exec never loops into the same venv again
            self.fallback('3.9.1', venv=True, environ={'N2A_BENCH_REEXEC': '1'})

    def test_tui_without_textual_selects_the_bench_venv_or_names_the_fix(self):
        _root, execve = self.fallback('3.14.5', venv=True, textual=True)
        execve.assert_not_called()
        root, execve = self.fallback('3.14.5', venv=True, textual=False)
        self.assertEqual(execve.call_args.args[0], str(root / bench.VENV))
        with self.assertRaises(SystemExit) as refused:
            self.fallback('3.14.5', venv=False, textual=False)
        self.assertIn('bench tui needs aiohttp >= 3.14 and Textual', str(refused.exception))
        self.assertIn('Textual is not installed', str(refused.exception))

    def test_tui_flags_are_checked(self):
        with mock.patch('sys.stderr'):
            for argv in (['--url', 'https://10.0.0.2:8443'], ['tui', '--status'], ['tui', '--make-cert']):
                with self.subTest(argv=argv), self.assertRaises(SystemExit):
                    bench.main(argv)


class PresenceTests(Temp):
    def test_recorded_jtagconfig_shows_both_boards_by_port_path(self):
        chains = presence.parse_jtagconfig(RECORDED)
        self.assertEqual(chains['USB-Blaster [1-3.2]']['idcodes'], ['020F70DD'])
        self.assertEqual(chains['USB-Blaster [1-3.1]']['idcodes'], ['031050DD'])
        progress = 'Connecting to server(s) [.                   ]          ' + RECORDED
        self.assertEqual(presence.parse_jtagconfig(progress), chains)

    def probe(self, text=RECORDED, error=None, exists=lambda path: True, proc=None, reg=None):
        reg = reg or self.registry()
        root = proc.root if proc else self.root / 'empty-proc'
        Path(root).mkdir(exist_ok=True)
        return asyncio.run(presence.Presence(reg, runner(text, error), root, exists).probe())

    def test_both_boards_ready_with_correct_idcodes(self):
        snapshot = self.probe()
        for bid, idcode in (('de2-115', '020F70DD'), ('de10-lite', '031050DD')):
            self.assertTrue(snapshot[bid]['ready'], snapshot[bid])
            self.assertEqual(snapshot[bid]['idcode']['state'], 'match')
            self.assertEqual(snapshot[bid]['idcode']['observed'], [idcode])
        self.assertEqual(snapshot['de10-lite']['camera']['state'], 'none')

    def test_swapped_cables_show_idcode_mismatch(self):
        swapped = RECORDED.replace('[1-3.1]', '[X]').replace('[1-3.2]', '[1-3.1]').replace('[X]', '[1-3.2]')
        snapshot = self.probe(swapped)
        self.assertEqual(snapshot['de2-115']['idcode']['state'], 'mismatch')
        self.assertIn('expected 020F70DD, observed 031050DD', snapshot['de2-115']['idcode']['reason'])
        self.assertEqual(presence.refusal(snapshot['de2-115'])[0], 'mismatch')

    def test_honest_reasons_for_absent_resources(self):
        # Synthesized: only the DE10-Lite cable listed, a broken chain note, and no DE2-115 UART link.
        text = '1) USB-Blaster [1-3.1]\n  Unable to read device chain - JTAG chain broken\n\n'
        snapshot = self.probe(text, exists=lambda path: 'FTATQ14W' not in path)
        de2, de10 = snapshot['de2-115'], snapshot['de10-lite']
        self.assertEqual(de2['cable']['state'], 'absent')
        self.assertIn('not listed by jtagconfig', de2['cable']['reason'])
        self.assertEqual(de2['uart']['state'], 'absent')
        self.assertEqual(de10['idcode']['state'], 'mismatch')
        self.assertIn('JTAG chain broken', de10['idcode']['reason'])
        self.assertFalse(de2['ready'] or de10['ready'])
        snapshot = self.probe(error='jtagconfig not found on PATH')
        self.assertEqual(snapshot['de2-115']['cable'], dict(state='error', name=DE2['cable'],
                                                            reason='jtagconfig not found on PATH'))

    def test_unregistered_devices_are_reported_not_discovered(self):
        snapshot = self.probe(reg=registry.load(directory=self.root / 'absent'))
        for part in ('cable', 'uart', 'camera'):
            self.assertEqual(snapshot['de2-115'][part]['state'], 'unregistered')
        self.assertFalse(snapshot['de2-115']['ready'])

    def test_busy_resources_name_the_holding_process(self):
        proc = FakeProc(self.root)   # fd links point at device names that need not exist here
        proc.add(4101, 'picocom', ['picocom', '/dev/ttyUSB0'], ['/dev/ttyUSB0', '/dev/null'])
        proc.add(4102, 'quartus_stp', ['quartus_stp', '-t', 'keyboard.tcl', '--cable', 'USB-Blaster [1-3.1]'])
        proc.add(4103, 'jtagd', ['jtagd', '--user-start'])
        links = {DE2['uart']: '/dev/ttyUSB0', DE2['camera']: '/dev/video2'}
        real = os.path.realpath
        with mock.patch('os.path.realpath', lambda p: links[p] if p in links else real(p)):
            snapshot = self.probe(proc=proc)
        self.assertEqual(snapshot['de2-115']['uart']['state'], 'busy')
        self.assertIn('picocom (pid 4101)', snapshot['de2-115']['uart']['reason'])
        self.assertEqual(snapshot['de2-115']['camera']['state'], 'present')
        self.assertEqual(snapshot['de10-lite']['cable']['state'], 'busy')
        self.assertIn('quartus_stp (pid 4102', snapshot['de10-lite']['cable']['reason'])
        self.assertEqual(snapshot['de2-115']['cable']['state'], 'present')   # jtagd is the shared server
        self.assertEqual(presence.refusal(snapshot['de2-115'])[0], 'busy')

    def test_jtag_client_without_a_named_cable_blocks_both_boards(self):
        proc = FakeProc(self.root)
        proc.add(4200, 'system-console', ['system-console', '--script', 'x.tcl'])
        snapshot = self.probe(proc=proc)
        for bid in ('de2-115', 'de10-lite'):
            self.assertEqual(snapshot[bid]['cable']['state'], 'busy')
            self.assertIn('unnamed cable', snapshot[bid]['cable']['reason'])

    def test_daemon_children_are_not_foreign_holders(self):
        proc = FakeProc(self.root)
        proc.add(4300, 'quartus_pgm', ['quartus_pgm', '-c', 'USB-Blaster [1-3.2]', '-m', 'jtag'])
        probe = presence.Presence(self.registry(), runner(), proc.root, lambda p: True)
        probe.own_pids.add(4300)
        self.assertTrue(asyncio.run(probe.probe())['de2-115']['ready'])

    def test_jtagconfig_runner_reports_missing_tool_and_timeout_without_opening_devices(self):
        text, error = asyncio.run(presence.run_jtagconfig(executable=str(self.root / 'no-such-jtagconfig')))
        self.assertIsNone(text)
        self.assertIn('failed to start', error)
        slow = self.root / 'jtagconfig'
        slow.write_text('#!/bin/sh\nexec sleep 30\n')
        slow.chmod(0o700)
        text, error = asyncio.run(presence.run_jtagconfig(executable=str(slow), timeout=0.2))
        self.assertIn('did not finish', error)
        fake = self.root / 'jtagconfig-ok'
        fake.write_text('#!/bin/sh\ncat "$0.txt"\n')
        fake.chmod(0o700)
        Path(str(fake) + '.txt').write_text(RECORDED)
        text, error = asyncio.run(presence.run_jtagconfig(executable=str(fake)))
        self.assertEqual((text, error), (RECORDED, None))


class FakeHook:
    def __init__(self, log, name, fail=False):
        self.log, self.name, self.fail = log, name, fail

    async def acquire(self, board):
        if self.fail:
            raise Refused('busy', f'{self.name} busy')
        self.log.append(('acquire', self.name, board.id))

    async def release(self, board):
        self.log.append(('release', self.name, board.id))


class OwnershipTests(Temp):
    def ownership(self, text=RECORDED, exists=lambda p: True):
        (self.root / 'proc').mkdir(exist_ok=True)
        self.run = runner(text)
        return Ownership(self.registry(), presence.Presence(self.registry(), self.run, self.root / 'proc', exists))

    def test_attach_detach_and_double_attach(self):
        async def scenario():
            own = self.ownership()
            await own.attach('de2-115')
            with self.assertRaises(Refused) as again:
                await own.attach('de2-115')
            self.assertEqual(again.exception.category, 'state')
            await own.detach('de2-115')
            self.assertEqual(own.attached, {})
            with self.assertRaises(Refused):
                await own.detach('de2-115')
        asyncio.run(scenario())

    def test_attach_without_side_effects_when_a_resource_is_missing_or_a_holder_fails(self):
        async def scenario():
            own = self.ownership(exists=lambda p: 'FTATQ14W' not in p)
            log = []
            own.hooks = [FakeHook(log, 'uart'), FakeHook(log, 'camera')]
            with self.assertRaises(Refused) as missing:
                await own.attach('de2-115')
            self.assertEqual(missing.exception.category, 'absent')
            self.assertIn('UART', missing.exception.reason)
            self.assertEqual((own.attached, log), ({}, []))
            await own.attach('de10-lite')   # the other board is independent
            log.clear()
            own.hooks = [FakeHook(log, 'cable'), FakeHook(log, 'uart', fail=True)]
            own.presence.exists = lambda p: True
            with self.assertRaises(Refused):
                await own.attach('de2-115')
            self.assertEqual(log, [('acquire', 'cable', 'de2-115'), ('release', 'cable', 'de2-115')])
            self.assertEqual(list(own.attached), ['de10-lite'])
        asyncio.run(scenario())

    def test_physical_steps_require_attach_and_recheck_idcode_each_time(self):
        async def scenario():
            own = self.ownership()
            with self.assertRaises(Refused):
                async with own.cable('de2-115'):
                    pass
            await own.attach('de2-115')
            before = len(self.run.calls)
            async with own.cable('de2-115') as status:
                self.assertEqual(status['idcode']['state'], 'match')
            async with own.uart('de2-115'):
                pass
            self.assertEqual(len(self.run.calls), before + 2)
            own.presence.runner = runner(RECORDED.replace('020F70DD', '020F70DE'))
            with self.assertRaises(Refused) as changed:
                async with own.cable('de2-115'):
                    self.fail('physical step ran after the IDCODE changed')
            self.assertEqual(changed.exception.category, 'mismatch')
        asyncio.run(scenario())

    def test_per_cable_serialization_and_independent_boards(self):
        async def scenario():
            own = self.ownership()
            await own.attach('de2-115')
            await own.attach('de10-lite')
            order = []
            gate = asyncio.Event()

            async def step(board, name, lock, wait=False):
                async with lock(board):
                    order.append(('in', name))
                    if wait:
                        await gate.wait()
                    order.append(('out', name))

            program = asyncio.create_task(step('de2-115', 'program', own.cable, wait=True))
            await asyncio.sleep(0.01)
            keyboard = asyncio.create_task(step('de2-115', 'keyboard', own.cable))
            other = asyncio.create_task(step('de10-lite', 'other-board', own.cable))
            load = asyncio.create_task(step('de2-115', 'load', own.uart))
            await asyncio.wait_for(asyncio.gather(other, load), 2)   # no shared lock with the held cable
            self.assertNotIn(('in', 'keyboard'), order)
            gate.set()
            await asyncio.gather(program, keyboard)
            self.assertLess(order.index(('out', 'program')), order.index(('in', 'keyboard')))
        asyncio.run(scenario())

    def test_detach_closes_sessions_waits_for_steps_and_releases_devices(self):
        async def scenario():
            own = self.ownership()
            log = []
            own.hooks = [FakeHook(log, 'uart')]
            await own.attach('de2-115')
            closed = []

            async def close():
                closed.append('keyboard')
            own.add_session('de2-115', close)
            entered = asyncio.Event()
            release = asyncio.Event()

            async def step():
                async with own.cable('de2-115'):
                    entered.set()
                    await release.wait()
            running = asyncio.create_task(step())
            await entered.wait()
            detaching = asyncio.create_task(own.detach('de2-115'))
            await asyncio.sleep(0.01)
            self.assertEqual(closed, ['keyboard'])
            self.assertIn('de2-115', own.attached)   # still waiting for the step
            release.set()
            await asyncio.gather(running, detaching)
            self.assertEqual(own.attached, {})
            self.assertEqual(log[-1], ('release', 'uart', 'de2-115'))
        asyncio.run(scenario())

    def test_attach_confirmation_text_names_board_and_devices(self):
        subject = self.ownership().subject('de2-115')
        for part in ('DE2-115', '020F70DD', DE2['cable'], DE2['uart'], DE2['camera']):
            self.assertIn(part, subject)


class Socket:
    def __init__(self):
        self.closed = None

    async def close(self, code, message):
        self.closed = code


class AuthTests(unittest.TestCase):
    def test_scrypt_hash_verifies_and_rejects(self):
        encoded = auth.hash_password('correct horse battery', **FAST)
        self.assertTrue(encoded.startswith('scrypt$10$8$1$'))
        self.assertTrue(auth.verify_password('correct horse battery', encoded))
        self.assertFalse(auth.verify_password('correct horse batterz', encoded))
        self.assertNotEqual(encoded, auth.hash_password('correct horse battery', **FAST))   # salted
        for broken in ('', 'plain', encoded.replace('scrypt', 'bcrypt'), encoded.replace('$10$', '$40$'),
                       encoded[:-4]):
            self.assertFalse(auth.verify_password('correct horse battery', broken))
        with self.assertRaises(ValueError):
            auth.hash_password('short')

    def test_sessions_expire_after_twelve_hours_and_close_their_sockets(self):
        async def scenario():
            now = [1000.0]
            sessions = auth.Sessions(lambda: now[0])
            self.assertEqual(sessions.ttl, 12 * 3600)
            token, session = sessions.create()
            self.assertNotIn(token, session.id)
            socket = Socket()
            session.sockets.add(socket)
            self.assertIs(await sessions.get(token), session)
            now[0] += 12 * 3600 - 1
            await sessions.sweep()
            self.assertIsNone(socket.closed)
            now[0] += 1
            await sessions.sweep()
            self.assertEqual(socket.closed, auth.CLOSE_SESSION_ENDED)
            self.assertIsNone(await sessions.get(token))
            self.assertEqual(len(sessions), 0)
        asyncio.run(scenario())

    def test_logout_ends_session_and_closes_sockets(self):
        async def scenario():
            sessions = auth.Sessions()
            token, session = sessions.create()
            other_token, other = sessions.create()
            sockets = [Socket(), Socket()]
            session.sockets.update(sockets)
            await sessions.end(session)
            self.assertEqual([s.closed for s in sockets], [auth.CLOSE_SESSION_ENDED] * 2)
            self.assertIsNone(await sessions.get(token))
            self.assertIs(await sessions.get(other_token), other)
            self.assertIsNone(await sessions.get('forged'))
        asyncio.run(scenario())

    def test_rate_limit_per_client_and_overall(self):
        now = [0.0]
        limiter = auth.RateLimiter(lambda: now[0], window=300, per_client=5, overall=8)
        for _ in range(5):
            self.assertTrue(limiter.allowed('a'))
            limiter.failed('a')
        self.assertFalse(limiter.allowed('a'))
        self.assertTrue(limiter.allowed('b'))
        for _ in range(3):
            limiter.failed('b')
        self.assertFalse(limiter.allowed('c'))   # overall bound across clients
        now[0] = 301
        self.assertTrue(limiter.allowed('a'))
        limiter.failed('a')
        limiter.succeeded('a')
        self.assertTrue(limiter.allowed('a'))

    def test_confirmation_is_single_use_and_bound(self):
        now = [0.0]
        confirmations = auth.Confirmations(lambda: now[0])
        session, other = auth.Session('s1', 1e9), auth.Session('s2', 1e9)
        token = confirmations.issue(session, 'de2-115', 'attach', 'Attach DE2-115')
        self.assertFalse(confirmations.take(token, other, 'de2-115', 'attach', 'Attach DE2-115'))
        for args in ((session, 'de10-lite', 'attach', 'Attach DE2-115'),
                     (session, 'de2-115', 'program', 'Attach DE2-115'),
                     (session, 'de2-115', 'attach', 'Attach DE2-115 changed')):
            token = confirmations.issue(session, 'de2-115', 'attach', 'Attach DE2-115')
            self.assertFalse(confirmations.take(token, *args))
        token = confirmations.issue(session, 'de2-115', 'attach', 'Attach DE2-115')
        self.assertTrue(confirmations.take(token, session, 'de2-115', 'attach', 'Attach DE2-115'))
        self.assertFalse(confirmations.take(token, session, 'de2-115', 'attach', 'Attach DE2-115'))
        token = confirmations.issue(session, 'de2-115', 'attach', 'Attach DE2-115')
        now[0] += auth.CONFIRM_SECONDS
        self.assertFalse(confirmations.take(token, session, 'de2-115', 'attach', 'Attach DE2-115'))

    def test_write_private_never_follows_a_symlink(self):
        root = Path(tempfile.mkdtemp(dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, root)
        auth.write_private(root / 'password.scrypt', 'x\n')
        self.assertEqual(stat.S_IMODE((root / 'password.scrypt').stat().st_mode), 0o600)
        target = root / 'elsewhere'
        target.write_text('keep')
        os.symlink(target, root / 'link')
        auth.write_private(root / 'link', 'y\n')   # replaces the link itself
        self.assertEqual(target.read_text(), 'keep')
        self.assertFalse((root / 'link').is_symlink())


class ActionLogTests(Temp):
    SECRETS = ['correct horse battery', 'scrypt$15$8$1$c2FsdA$aGFzaA', 'session-cookie-token-value',
               'confirmation-token-value', 'KeyA', 'hello typed text', '\x1b[2J screen', 'deadbeef' * 9,
               '--force arbitrary argument']

    def log(self):
        return actionlog.ActionLog(['de2-115', 'de10-lite'], ['n2t', 'n2l'], self.root / 'actions.jsonl',
                                   clock=lambda: 1.0)

    def test_allowlisted_record_shape(self):
        log = self.log()
        log.record('attach', 'ok', board='de2-115')
        log.record('login', 'refused-credentials')
        log.record('attach', 'refused-busy', board='de10-lite', project='n2t', image_sha256='a' * 64)
        lines = [json.loads(line) for line in (self.root / 'actions.jsonl').read_text().splitlines()]
        self.assertEqual(lines[0], dict(time=1.0, action='attach', board='de2-115', result='ok'))
        self.assertEqual(lines[1], dict(time=1.0, action='login', result='refused-credentials'))
        self.assertEqual(set(lines[2]), {'time', 'action', 'board', 'project', 'image_sha256', 'result'})
        self.assertEqual(stat.S_IMODE((self.root / 'actions.jsonl').stat().st_mode), 0o600)

    def test_no_excluded_class_reaches_the_log_through_any_field(self):
        log = self.log()
        for secret in self.SECRETS:
            for fields in (dict(action=secret, result='ok'), dict(action='login', result=secret),
                           dict(action='attach', result='ok', board=secret),
                           dict(action='attach', result='ok', project=secret),
                           dict(action='attach', result='ok', image_sha256=secret)):
                with self.subTest(secret=secret, fields=list(fields)):
                    with self.assertRaises(ValueError) as rejected:
                        log.record(**fields)
                    self.assertNotIn(secret, str(rejected.exception))
            with self.assertRaises(TypeError):
                log.record('attach', 'ok', board='de2-115', detail=secret)   # no free-form field exists
        self.assertFalse((self.root / 'actions.jsonl').exists())


if __name__ == '__main__':
    unittest.main()
