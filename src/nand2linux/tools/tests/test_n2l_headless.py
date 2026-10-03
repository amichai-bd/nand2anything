"""Headless boot/type CLI over fake sessions and transports; no device, UART or Quartus."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from src.nand2linux.tools import n2l_headless as headless
from src.nand2linux.tools import n2l_console_control as control
from src.nand2linux.tools import n2l_jtag_keyboard as real_jtag
from src.nand2linux.tools.n2l_hostbridge_client import keys_to_scancodes as real_jtag_translate

ROOT = Path(__file__).resolve().parents[4]


class FakeConsole:
    """Records the console Session calls the TUI's /dma-load + /confirm path makes."""
    def __init__(self, fail=None, disconnect_fails=False):
        self.calls, self.fail, self.disconnect_fails = [], fail, disconnect_fails

    def __call__(self, transport, *, rx, tx, events):
        self.calls.append(('session', transport))
        self.logs = (rx, tx, events)
        return self

    def dma_load(self, prepared, plan, *, confirmation, loader_ready):
        self.calls.append(('dma_load', prepared, confirmation, loader_ready))
        if self.fail == 'dma':
            raise RuntimeError('DMA clock/deadline violation')
        return {'boot_prompt': True, 'segments': ['big'], 'bytes': 3}

    def sync_linux(self):
        self.calls.append(('sync',))
        return {'state': 'shell'}

    def exec(self, cmd):
        self.calls.append(('exec', cmd))
        return f'ran {cmd}\n'.encode()

    def disconnect(self):
        self.calls.append(('disconnect',))
        if self.disconnect_fails:
            raise OSError('port gone')


class BootTests(unittest.TestCase):
    def setUp(self):
        (ROOT / 'workdir').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'workdir')
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.images = {}
        for name in ('fw_jump.bin', 'Image', 'board.dtb'):
            (self.dir / name).write_bytes(name.encode() * 3)
            self.images[name] = self.dir / name
        self.plans = []

    def read_plan(self, arguments):
        self.plans.append(arguments)
        return 'prepared', {'confirmation': 'CONFIRM-123', 'roles': 3}

    def args(self, *extra):
        argv = ['boot', '--firmware', str(self.images['fw_jump.bin']), '--kernel', str(self.images['Image']),
                '--dtb', str(self.images['board.dtb']), *extra]
        args = headless.parser().parse_args(argv)
        args.run = args.run or ['uname -a']
        return args

    def run_boot(self, args, console, settings=None, guard=lambda: None):
        ports = []
        out = Path(tempfile.mkdtemp(dir=self.dir))
        code, result = headless.boot(args, {'port': '/dev/ttyUSB-settings'} if settings is None else settings,
                                     open_port=lambda p: ports.append(p) or f'port:{p}',
                                     session=console, read_plan=self.read_plan, out=out, guard=guard)
        return code, result, ports, out

    def test_boot_uses_the_console_dma_path_with_hashed_images_and_confirmation(self):
        console = FakeConsole()
        code, result, ports, out = self.run_boot(self.args('--yes', '--run', 'uname -a', '--run', 'cat /proc/cpuinfo'), console)
        self.assertEqual(code, 0)
        digest = lambda name: hashlib.sha256(self.images[name].read_bytes()).hexdigest()
        self.assertEqual(self.plans, [[str(self.images['fw_jump.bin']), digest('fw_jump.bin'), str(self.images['Image']),
                                       digest('Image'), str(self.images['board.dtb']), digest('board.dtb'), 'LOADER_READY']])
        self.assertEqual(ports, ['/dev/ttyUSB-settings'])
        self.assertEqual([c[0] for c in console.calls], ['session', 'dma_load', 'sync', 'exec', 'exec', 'disconnect'])
        self.assertEqual(console.calls[1], ('dma_load', 'prepared', 'CONFIRM-123', True))
        saved = json.loads((out / 'result.json').read_text())
        self.assertEqual(saved['status'], 'ok')
        self.assertNotIn('segments', saved['dma'])
        self.assertEqual(saved['exec'], {'uname -a': 'ran uname -a\n', 'cat /proc/cpuinfo': 'ran cat /proc/cpuinfo\n'})
        self.assertEqual(json.loads((out / 'plan.json').read_text())['confirmation'], 'CONFIRM-123')
        for name in ('rx.raw', 'tx.raw', 'events.jsonl'):
            self.assertTrue((out / name).is_file())

    def test_port_override_and_missing_port(self):
        console = FakeConsole()
        _, _, ports, _ = self.run_boot(self.args('--yes', '--port', '/dev/ttyUSB7'), console)
        self.assertEqual(ports, ['/dev/ttyUSB7'])
        with self.assertRaisesRegex(ValueError, 'no serial port'):
            self.run_boot(self.args('--yes'), FakeConsole(), settings={})
        self.assertEqual(self.plans[1:], [], 'no plan and no device effect without a port')

    def test_failure_is_recorded_and_the_port_is_still_released(self):
        console = FakeConsole(fail='dma')
        code, result, _, out = self.run_boot(self.args('--yes'), console)
        self.assertEqual(code, 1)
        self.assertEqual([c[0] for c in console.calls], ['session', 'dma_load', 'disconnect'])
        saved = json.loads((out / 'result.json').read_text())
        self.assertEqual(saved['status'], 'error')
        self.assertIn('DMA clock/deadline violation', saved['error'])

    def test_unconfirmed_disconnect_is_not_success(self):
        code, result, _, _ = self.run_boot(self.args('--yes'), FakeConsole(disconnect_fails=True))
        self.assertEqual(code, 1)
        self.assertIn('port gone', result['disconnect'])

    def test_default_is_an_offline_plan_that_opens_nothing(self):
        console = FakeConsole()
        code, result, ports, _ = self.run_boot(self.args(), console, guard=lambda: self.fail('guard reached in dry run'))
        self.assertEqual((code, ports, console.calls), (0, [], []))
        self.assertIn('add --yes', result['dry_run'])
        self.assertNotIn('confirmation', result['plan'])
        self.assertEqual(len(self.plans), 1)   # the offline plan still validates the images

    def test_a_console_owner_refuses_before_any_port_is_opened(self):
        def owned():
            raise ValueError('a console owns the board (inst-1); use its control CLI instead; nothing opened')
        console = FakeConsole()
        with self.assertRaisesRegex(ValueError, 'console owns the board'):
            self.run_boot(self.args('--yes'), console, guard=owned)
        self.assertEqual(console.calls, [])


class FakeTransport:
    def __init__(self, close='closed'):
        self.closed, self.result = 0, close

    def close(self):
        self.closed += 1
        return self.result


class FakeJtag:
    BATCH_SECONDS = 3.0

    class TransferError(RuntimeError):
        pass

    def __init__(self, accept=None, close='closed', fail_at=None):
        self.accept = accept or (lambda batch: len(batch))
        self.transport = FakeTransport(close)
        self.opened, self.batches, self.fail_at = [], [], fail_at

    settings = staticmethod(real_jtag.settings)

    def open_transport(self, data):
        self.opened.append(data)
        return self.transport

    def Session(self, transport):
        jtag = self

        class S:
            def send(self, data, *, deadline):
                jtag.batches.append(bytes(data))
                if jtag.fail_at is not None and len(jtag.batches) > jtag.fail_at:
                    raise jtag.TransferError('JTAG delivery uncertain; no replay')
                return jtag.accept(data)
        return S()


class TypeTests(unittest.TestCase):
    SETTINGS = {'jtag_cable': 'USB-Blaster [1-1]', 'jtag_device': '@1: EP4CE115 (0x020F70DD)',
                'quartus_bin': '/opt/quartus/bin', 'port': '/dev/ttyUSB0', 'unrelated': 'x'}

    def run_type(self, argv, jtag, settings=None, translate=None, guard=lambda: None, yes=True):
        args = headless.parser().parse_args(['type', *argv, *(['--yes'] if yes else [])])
        return headless.type_line(args, self.SETTINGS if settings is None else settings, jtag=jtag,
                                  translate=translate or (lambda data: (data, b'')), sleep=lambda s: None, guard=guard)

    def test_line_and_enter_go_out_in_four_code_batches_with_settings_names(self):
        jtag = FakeJtag()
        code, result = self.run_type(['uname -a'], jtag)
        self.assertEqual(code, 0)
        self.assertEqual(b''.join(jtag.batches), b'uname -a\n')
        self.assertTrue(all(1 <= len(b) <= 4 for b in jtag.batches))
        self.assertEqual(result, {'scancodes': 9, 'sent': 9, 'status': 'ok', 'close': 'closed'})
        self.assertEqual(jtag.opened[0]['jtag_cable'], 'USB-Blaster [1-1]')
        self.assertNotIn('port', jtag.opened[0])
        self.assertNotIn('unrelated', jtag.opened[0])

    def test_command_line_names_override_settings_and_no_enter(self):
        jtag = FakeJtag()
        self.run_type(['ls', '--no-enter', '--cable', 'USB-Blaster [2-1]', '--device', 'dev2', '--quartus-bin', '/q'], jtag)
        self.assertEqual(b''.join(jtag.batches), b'ls')
        self.assertEqual({k: jtag.opened[0][k] for k in ('jtag_cable', 'jtag_device', 'quartus_bin')},
                         {'jtag_cable': 'USB-Blaster [2-1]', 'jtag_device': 'dev2', 'quartus_bin': '/q'})

    def test_partial_acceptance_resubmits_only_the_refused_suffix(self):
        jtag = FakeJtag(accept=lambda batch: min(2, len(batch)))
        code, result = self.run_type(['abcdef', '--no-enter'], jtag)
        self.assertEqual(code, 0)
        self.assertEqual(jtag.batches, [b'abcd', b'cdef', b'ef'])
        self.assertEqual(result['sent'], 6)

    def test_untypeable_text_sends_nothing(self):
        jtag = FakeJtag()
        with self.assertRaisesRegex(ValueError, 'no scan code'):
            self.run_type(['café'], jtag, translate=lambda data: (b'caf', b'\xc3\xa9'))
        self.assertEqual((jtag.opened, jtag.batches), ([], []))

    def test_uncertain_delivery_and_unconfirmed_close_fail_without_replay(self):
        jtag = FakeJtag(fail_at=1)
        code, result = self.run_type(['abcdefgh'], jtag)
        self.assertEqual(code, 1)
        self.assertEqual(len(jtag.batches), 2)
        self.assertIn('no replay', result['error'])
        self.assertEqual(jtag.transport.closed, 1)
        code, result = self.run_type(['a'], FakeJtag(close='abort'))
        self.assertEqual((code, result['status']), (1, 'error'))

    def test_delivery_bound(self):
        jtag = FakeJtag(accept=lambda batch: 0)
        times = iter(range(0, 100))
        args = headless.parser().parse_args(['type', 'abc', '--seconds', '5', '--yes'])
        code, result = headless.type_line(args, self.SETTINGS, jtag=jtag, translate=lambda d: (d, b''),
                                          clock=lambda: next(times), sleep=lambda s: None, guard=lambda: None)
        self.assertEqual(code, 1)
        self.assertIn('unsent at the 5.0 s bound', result['error'])


    def test_type_default_is_a_translation_preview_that_opens_nothing(self):
        jtag = FakeJtag()
        code, result = self.run_type(['uname -a'], jtag, yes=False, guard=lambda: self.fail('guard reached in dry run'))
        self.assertEqual((code, jtag.opened, jtag.batches), (0, [], []))
        self.assertEqual((result['scancodes'], result['jtag_cable']), (9, 'USB-Blaster [1-1]'))
        self.assertIn('add --yes', result['dry_run'])

    def test_blank_jtag_names_refuse_even_in_dry_run(self):
        for yes in (False, True):
            jtag = FakeJtag()
            with self.subTest(yes=yes), self.assertRaisesRegex(ValueError, 'JTAG input unavailable'):
                self.run_type(['ls'], jtag, settings={}, yes=yes)
            self.assertEqual(jtag.opened, [])

    def test_an_explicit_empty_name_never_falls_back_to_saved_settings(self):
        for option in ('--cable', '--device'):
            for value in ('', '  '):
                for yes in (False, True):
                    jtag = FakeJtag()
                    with self.subTest(option=option, value=value, yes=yes), \
                            self.assertRaisesRegex(ValueError, 'JTAG input unavailable: blank'):
                        self.run_type(['ls', option, value], jtag, yes=yes,
                                      translate=real_jtag_translate)
                    self.assertEqual((jtag.opened, jtag.batches), ([], []))

    def test_a_console_owner_refuses_before_quartus_starts(self):
        jtag = FakeJtag()
        def owned():
            raise ValueError('a console owns the board (inst-1); nothing opened')
        with self.assertRaisesRegex(ValueError, 'console owns the board'):
            self.run_type(['ls'], jtag, guard=owned)
        self.assertEqual((jtag.opened, jtag.batches), ([], []))


class GuardTests(unittest.TestCase):
    """Only an endpoint-free runtime directory and no ownership records admit hardware access."""
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.runtime = Path(self.temp.name) / 'runtime'; self.runtime.mkdir()
        self.owners = Path(self.temp.name) / 'owners'; self.owners.mkdir()

    def guard(self, rpc=None):
        return headless.hardware_free(runtime=self.runtime, owners=self.owners,
                                      rpc=rpc or (lambda *a, **k: self.fail('no endpoint, no RPC')))

    def test_free_only_without_endpoints_or_records(self):
        self.assertIsNone(self.guard())
        self.assertIsNone(headless.hardware_free(runtime=self.runtime, owners=self.owners / 'absent'))
        (self.owners / 'COM7.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, r'ownership records remain .*\(COM7\.json\)'):
            self.guard()

    def test_every_endpoint_outcome_refuses(self):
        (self.runtime / 'console.sock').write_text('')   # inert stand-in; the RPC is faked
        def raising(exc):
            def rpc(path, request, timeout):
                self.assertEqual((path.name, request['op']), ('console.sock', 'discover'))
                raise exc
            return rpc
        outcomes = [(raising(ConnectionResetError('reset')), 'unresolved: ConnectionResetError'),
                    (raising(ValueError('malformed reply')), 'unresolved: ValueError'),
                    (raising(control.ControlError('unsafe_endpoint', 'endpoint check failed')), 'unresolved: ControlError'),
                    (raising(TimeoutError()), 'unresolved: TimeoutError'),
                    (lambda *a, **k: {'ok': False, 'error': 'busy'}, 'unresolved: refused reply'),
                    (lambda *a, **k: {'ok': True, 'result': {'instance': 'inst-7'}}, 'inst-7 live')]
        for rpc, reason in outcomes:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, f'endpoint.*present.*{reason}.*nothing opened'):
                self.guard(rpc)

    def test_default_rpc_errors_also_refuse(self):
        (self.runtime / 'console.sock').write_text('')
        from unittest.mock import patch
        for exc in (ConnectionResetError('reset'), ValueError('bad json'), control.ControlError('unsafe_endpoint', 'x')):
            with self.subTest(exc=type(exc).__name__), patch.object(control, 'rpc', side_effect=exc), \
                    self.assertRaisesRegex(ValueError, 'endpoint.*present'):
                headless.hardware_free(runtime=self.runtime, owners=self.owners)

    def test_unlistable_or_non_directory_paths_refuse(self):
        import os
        from unittest.mock import patch
        not_dir = Path(self.temp.name) / 'file'; not_dir.write_text('')
        for runtime, owners in ((not_dir, self.owners), (self.runtime, not_dir), (Path(self.temp.name) / 'gone', self.owners)):
            with self.subTest(runtime=runtime.name, owners=owners.name), \
                    self.assertRaisesRegex(ValueError, 'ownership inconclusive.*nothing opened'):
                headless.hardware_free(runtime=runtime, owners=owners, rpc=lambda *a, **k: self.fail('no RPC'))
        real = os.scandir
        for blocked in (self.runtime, self.owners):
            def scandir(path, blocked=blocked):
                if Path(path) == blocked:
                    raise PermissionError(13, 'Permission denied', str(path))
                return real(path)
            with self.subTest(blocked=blocked.name), patch.object(os, 'scandir', scandir), \
                    self.assertRaisesRegex(ValueError, 'ownership inconclusive.*PermissionError'):
                headless.hardware_free(runtime=self.runtime, owners=self.owners)
        if os.geteuid() != 0:   # a real unreadable directory, not only a patched one
            self.owners.chmod(0)
            self.addCleanup(self.owners.chmod, 0o700)
            with self.assertRaisesRegex(ValueError, 'ownership inconclusive.*PermissionError'):
                headless.hardware_free(runtime=self.runtime, owners=self.owners)

    def test_only_a_plainly_missing_ownership_directory_counts_as_absent(self):
        import os
        free = lambda owners, runtime=None: headless.hardware_free(runtime=runtime or self.runtime, owners=owners,
                                                                  rpc=lambda *a, **k: self.fail('no RPC'))
        self.assertIsNone(free(self.owners / 'absent'))                       # missing, readable parent: absent
        loop = Path(self.temp.name) / 'loop'; loop.symlink_to(loop)           # symlink loop
        link = Path(self.temp.name) / 'link'; link.symlink_to(self.owners)    # even a symlink to a real directory
        holder = Path(self.temp.name) / 'holder'; holder.mkdir()
        behind_file = Path(self.temp.name) / 'plainfile'; behind_file.write_text('')
        cases = [('owner symlink loop', loop, None), ('owner symlink', link, None),
                 ('runtime symlink loop', self.owners / 'absent', loop),
                 ('parent is a file', behind_file / 'owners', None)]
        if os.geteuid() != 0:   # an unreadable parent hides an existing record from lexists()
            (holder / 'owners').mkdir(); (holder / 'owners' / 'COM7.json').write_text('{}')
            holder.chmod(0)
            self.addCleanup(holder.chmod, 0o700)
            cases.append(('unreadable parent', holder / 'owners', None))
        for name, owners, runtime in cases:
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'ownership inconclusive.*nothing opened'):
                free(owners, runtime)

    def test_unreadable_runtime_directory_refuses(self):
        from unittest.mock import patch
        with patch.object(control, 'runtime_directory', side_effect=control.ControlError('unsafe_path', 'not private')), \
                self.assertRaisesRegex(ValueError, 'ownership inconclusive.*nothing opened'):
            headless.hardware_free(owners=self.owners)


class CliTests(unittest.TestCase):
    def test_help_and_refusals_exit_without_device_effects(self):
        for argv in (['--help'], ['boot', '--help'], ['type', '--help']):
            with self.subTest(argv=argv), contextlib.redirect_stdout(io.StringIO()) as out, \
                    self.assertRaises(SystemExit) as raised:
                headless.main(argv, settings={})
            self.assertEqual(raised.exception.code, 0)
            self.assertIn('usage:', out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as err:
            # Blank JTAG names refuse before any transport exists, with or without --yes.
            self.assertEqual(headless.main(['type', 'ls'], settings={}), 2)
        self.assertIn('JTAG input unavailable', err.getvalue())

    def test_settings_reader_keeps_strings_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'n2l_tui.json'
            path.write_text(json.dumps({'port': '/dev/ttyUSB0', 'jtag_tck_hz': 6000000}))
            self.assertEqual(headless.read_settings(path), {'port': '/dev/ttyUSB0'})
            path.write_text('{')
            self.assertEqual(headless.read_settings(path), {})
            self.assertEqual(headless.read_settings(Path(tmp) / 'absent.json'), {})


if __name__ == '__main__':
    unittest.main()
