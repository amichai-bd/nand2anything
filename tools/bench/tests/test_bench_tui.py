"""Hardware-free tests of the bench TUI (`bin/bench tui`) against one fake daemon state.

Needs aiohttp and Textual (tools/bench/requirements.txt). One in-process
`Bench` with faked devices (as in test_bench_core) serves both views: the
TUI through the owner-only local socket or the HTTPS login path, and a
GUI-like client through the LAN app. Screen messages are pushed by the test
the way the readback sub-issue's daemon will push them.
"""
import asyncio
import os
import shutil
import socket
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

try:
    import textual  # noqa: F401
except ImportError:
    raise unittest.SkipTest('needs Textual (tools/bench/requirements.txt)')

from aiohttp import DummyCookieJar, WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import auth  # noqa: E402
import presence  # noqa: E402
import registry  # noqa: E402
import server  # noqa: E402
import tui  # noqa: E402
from actionlog import ActionLog  # noqa: E402
from test_bench_core import FAST, FakeProc, local_config, runner  # noqa: E402
from test_bench_server import PASSWORD, free_port  # noqa: E402

BOARD = 'de2-115'
N2L_PROMPT = ['Welcome to nand2linux', '# ls /', 'bin  dev  etc  proc  sys', '# ']


async def until(pilot, predicate, timeout=5.0):
    for _ in range(int(timeout / 0.02)):
        if predicate():
            return
        await pilot.pause(0.02)
    raise AssertionError('condition not reached')


class TextScreenTests(unittest.TestCase):
    def test_text_is_exactly_80x30_characters(self):
        lines = tui.render_text(N2L_PROMPT + ['x' * 100] + ['y'] * 40)
        self.assertEqual(len(lines), 30)
        self.assertTrue(all(len(line) == 80 for line in lines))
        self.assertEqual(lines[1].rstrip(), '# ls /')
        self.assertEqual(lines[4], 'x' * 80)
        self.assertEqual(tui.render_text(None), [' ' * 80] * 30)

    def test_terminal_controls_never_reach_the_terminal(self):
        line = tui.render_text(['a\x1b[2Jb\x07c\x9bd\x7fe\tf'], columns=12, rows=1)[0]
        self.assertEqual(line, 'a [2Jb c d e')
        self.assertFalse(any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F for c in line))

    def test_text_message_renders_characters_and_rate(self):
        shown = tui.screen_text(dict(type='screen', kind='text', columns=80, rows=30, lines=N2L_PROMPT, fps=4.0),
                                'https://127.0.0.1:8443').plain
        self.assertIn('Text screen 80x30, 4.0 fps', shown)
        self.assertIn('# ls /', shown)
        self.assertEqual(len(shown.splitlines()), 31)

    def test_pixel_screen_falls_back_to_rate_and_gui(self):
        shown = tui.screen_text(dict(type='screen', kind='pixel', width=320, height=200, fps=3.2),
                                'https://10.0.0.5:8443').plain
        self.assertIn('Pixel screen 320x200, 3.2 fps', shown)
        self.assertIn('GUI at https://10.0.0.5:8443', shown)
        self.assertIn('rate not measured', tui.screen_text(dict(kind='pixel'), 'gui').plain)


class KeyTests(unittest.TestCase):
    def test_terminal_keys_become_keyboard_event_codes(self):
        for key, character, chord in (
                ('a', 'a', ['KeyA']), ('A', 'A', ['ShiftLeft', 'KeyA']), ('shift+a', 'A', ['ShiftLeft', 'KeyA']),
                ('ctrl+c', '\x03', ['ControlLeft', 'KeyC']), ('enter', '\r', ['Enter']),
                ('exclamation_mark', '!', ['ShiftLeft', 'Digit1']), ('slash', '/', ['Slash']),
                ('space', ' ', ['Space']), ('up', None, ['ArrowUp']), ('shift+tab', None, ['ShiftLeft', 'Tab']),
                ('backspace', '\x7f', ['Backspace']), ('f5', None, ['F5'])):
            with self.subTest(key=key):
                self.assertEqual(tui.key_codes(key, character), chord)
        self.assertIsNone(tui.key_codes('eacute', 'é'))
        self.assertIsNone(tui.key_codes('super+a', 'a'))

    def test_every_key_is_make_then_break(self):
        self.assertEqual([(m['code'], m['down']) for m in tui.make_break(['ShiftLeft', 'KeyA'])],
                         [('ShiftLeft', True), ('KeyA', True), ('KeyA', False), ('ShiftLeft', False)])


class LinkTimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_timeout_closes_session_and_reports_reason(self):
        for phase in ('enter', 'body'):
            with self.subTest(phase=phase):
                response = MagicMock()
                response.json = AsyncMock(side_effect=asyncio.TimeoutError())
                context = MagicMock()
                context.__aenter__ = AsyncMock(return_value=response,
                    side_effect=asyncio.TimeoutError() if phase == 'enter' else None)
                session = MagicMock()
                session.post.return_value = context
                session.close = AsyncMock()
                with patch.object(tui, 'ClientSession', return_value=session), \
                     patch.object(tui, 'TCPConnector', return_value=None):
                    with self.assertRaisesRegex(tui.BenchError, 'login.*timed out'):
                        await tui.Link.remote('https://bench', 'private-password', None)
                session.post.assert_called_once()
                session.close.assert_awaited_once()

    async def test_login_and_request_cancellation_propagates_without_retry(self):
        for login in (True, False):
            with self.subTest(login=login):
                context = MagicMock()
                context.__aenter__ = AsyncMock(side_effect=asyncio.CancelledError())
                session = MagicMock()
                session.post.return_value = session.request.return_value = context
                session.close = AsyncMock()
                with patch.object(tui, 'ClientSession', return_value=session), \
                     patch.object(tui, 'TCPConnector', return_value=None):
                    with self.assertRaises(asyncio.CancelledError):
                        if login:
                            await tui.Link.remote('https://bench', 'private-password', None)
                        else:
                            await tui.Link(session, 'http://bench').request('POST', '/action')
                if login:
                    session.post.assert_called_once()
                    session.close.assert_awaited_once()
                else:
                    session.request.assert_called_once()


class SocketPermissionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='bt-', dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, self.root)
        self.directory = self.root / 'b'
        self.directory.mkdir(mode=0o700)
        cwd = os.getcwd()
        os.chdir(self.directory)   # keeps the socket path under the AF_UNIX limit
        self.addCleanup(os.chdir, cwd)
        self.sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.sock.close)
        self.sock.bind('s')
        self.path = self.directory / 's'
        self.path.chmod(0o600)

    def test_private_socket_is_accepted(self):
        self.assertEqual(tui.check_socket(self.path), self.path)

    def test_socket_reachable_by_others_is_refused_before_connecting(self):
        for mode, directory_mode, message in ((0o660, 0o700, 'group or others'), (0o666, 0o700, 'group or others'),
                                              (0o600, 0o755, 'group or others')):
            with self.subTest(mode=oct(mode), directory=oct(directory_mode)):
                self.path.chmod(mode)
                self.directory.chmod(directory_mode)
                with self.assertRaisesRegex(registry.RegistryError, message):
                    tui.Link.local(self.path)
                self.path.chmod(0o600)
                self.directory.chmod(0o700)

    def test_missing_socket_names_the_daemon(self):
        with self.assertRaisesRegex(tui.BenchError, 'start bin/bench'):
            tui.Link.local(self.directory / 'gone')

    def test_symlink_or_plain_file_is_refused(self):
        (self.directory / 'link').symlink_to(self.path)
        with self.assertRaisesRegex(registry.RegistryError, 'symlinks'):
            tui.check_socket(self.directory / 'link')
        (self.directory / 'file').write_text('')
        (self.directory / 'file').chmod(0o600)
        with self.assertRaisesRegex(registry.RegistryError, 'socket required'):
            tui.check_socket(self.directory / 'file')


class Daemon(unittest.IsolatedAsyncioTestCase):
    """One fake daemon: the local app on a private Unix socket and the LAN app for the GUI client."""

    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)   # Textual under asyncio debug mode is many times slower
        self.root = Path(tempfile.mkdtemp(prefix='bench-tui-', dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, self.root)
        self.port = free_port()
        directory = local_config(self.root, port=self.port)
        self.reg = registry.load(directory=directory)
        proc = FakeProc(self.root)
        self.bench = server.Bench(self.reg, auth.hash_password(PASSWORD, **FAST),
                                  presence.Presence(self.reg, runner(), proc.root, lambda path: True),
                                  ActionLog(self.reg.boards, self.reg.projects, self.root / 'actions.jsonl'))
        self.screen_requests = []
        async def screen_request(bench, board, ws, data):
            self.screen_requests.append((board, data))
        self.bench.handlers['screen-subscribe'] = screen_request
        self.bench.handlers['screen-refresh'] = screen_request
        cwd = os.getcwd()
        os.chdir(directory)
        self.addCleanup(os.chdir, cwd)
        local = web.AppRunner(self.make_app(local=True), access_log=None)
        await local.setup()
        self.addAsyncCleanup(local.cleanup)
        await web.UnixSite(local, registry.SOCKET_FILE).start()
        os.chmod(registry.SOCKET_FILE, 0o600)
        self.gui = TestClient(TestServer(self.make_app(), port=self.port),
                              cookie_jar=DummyCookieJar())
        await self.gui.start_server()
        self.addAsyncCleanup(self.gui.close)
        self.origin = f'https://127.0.0.1:{self.port}'

    def make_app(self, local=False):
        return server.make_app(self.bench, local=local)

    async def gui_headers(self):
        response = await self.gui.post('/api/login', json=dict(password=PASSWORD),
                                       headers={'Host': f'127.0.0.1:{self.port}', 'Origin': self.origin})
        self.assertEqual(response.status, 200)
        return {'Host': f'127.0.0.1:{self.port}', 'Origin': self.origin,
                'Cookie': f'{server.COOKIE}={response.cookies[server.COOKIE].value}'}

    async def tui_app(self, link=None):
        link = link or tui.Link.local(Path(registry.SOCKET_FILE))
        self.addAsyncCleanup(link.close)
        return tui.BenchApp(link, await link.state(), self.origin)

    async def push(self, message, board=BOARD):
        for ws in list(self.bench.sockets[board]):
            await self.bench.send(ws, message)


class ViewTests(Daemon):
    async def test_both_boards_get_tabs_with_status_over_the_local_socket(self):
        app = await self.tui_app()
        async with app.run_test(size=(120, 60)) as pilot:
            await until(pilot, lambda: all(app.pane(b).view.get('status') for b in self.reg.boards))
            for board_id in self.reg.boards:
                pane = app.pane(board_id)
                self.assertEqual(pane.view['board']['idcode'], self.reg.boards[board_id].idcode)
                self.assertFalse(pane.query_one('#attach').disabled)
                self.assertTrue(pane.query_one('#detach').disabled)
            self.assertIsInstance(app.pane(BOARD).query_one('#catalog'), tui.CatalogPane)
            await until(pilot, lambda: app.query_one(tui.QueuePane).available)
            self.assertIn('Host-wide', str(app.query_one(tui.QueuePane).query_one('#queue-status').renderable))

    async def test_actions_mirror_between_tui_and_gui(self):
        headers = await self.gui_headers()
        gui_ws = await self.gui.ws_connect(f'/ws/boards/{BOARD}', headers=headers)
        self.addAsyncCleanup(gui_ws.close)
        app = await self.tui_app()
        async with app.run_test(size=(120, 60)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: pane.view.get('status') and not pane.query_one('#attach').disabled)
            pane.query_one('#attach').press()
            await until(pilot, lambda: isinstance(app.screen, tui.ConfirmScreen) and app.screen.query('#confirm'))
            self.assertIn('Attach DE2-115', str(app.screen.query_one('#subject').renderable))
            app.screen.query_one('#confirm').press()
            await until(pilot, lambda: pane.view['attached'])
            self.assertIn(BOARD, self.bench.ownership.attached)
            while True:   # the GUI's tab sees the TUI's attach
                message = (await gui_ws.receive_json(timeout=5))
                if message.get('attached'):
                    break
            response = await self.gui.post(f'/api/boards/{BOARD}/detach', headers=headers)
            self.assertEqual(response.status, 200)
            await until(pilot, lambda: not pane.view['attached'])   # the TUI's tab sees the GUI's detach
            self.assertTrue(pane.query_one('#detach').disabled)
            confirm = await (await self.gui.post(f'/api/boards/{BOARD}/confirm', json=dict(action='attach'),
                                                 headers=headers)).json()
            response = await self.gui.post(f'/api/boards/{BOARD}/attach', json=dict(token=confirm['token']),
                                           headers=headers)
            self.assertEqual(response.status, 200)
            await until(pilot, lambda: pane.view['attached'])        # and the GUI's attach
            pane.query_one('#detach').press()
            await until(pilot, lambda: not self.bench.ownership.attached)
            while (await gui_ws.receive_json(timeout=5)).get('attached'):
                pass                                                 # the GUI's tab sees the TUI's detach

    async def test_cancelled_confirmation_attaches_nothing(self):
        app = await self.tui_app()
        async with app.run_test(size=(120, 60)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: not pane.query_one('#attach').disabled)
            pane.query_one('#attach').press()
            await until(pilot, lambda: isinstance(app.screen, tui.ConfirmScreen) and app.screen.query('#confirm'))
            await pilot.press('escape')
            await until(pilot, lambda: not isinstance(app.screen, tui.ConfirmScreen))
            self.assertEqual(self.bench.ownership.attached, {})

    async def test_text_screen_shows_live_and_pixel_screen_falls_back(self):
        app = await self.tui_app()
        async with app.run_test(size=(120, 60)) as pilot:
            await until(pilot, lambda: self.bench.sockets[BOARD])
            screen = app.pane(BOARD).query_one(tui.ScreenView)
            await self.push(dict(type='screen', kind='text', columns=80, rows=30, lines=N2L_PROMPT, fps=5.0))
            await until(pilot, lambda: '# ls /' in str(screen.renderable))
            await self.push(dict(type='screen', kind='text', columns=80, rows=30, lines=['# uname', 'Linux']))
            await until(pilot, lambda: 'Linux' in str(screen.renderable))
            self.assertNotIn('# ls /', str(screen.renderable))
            await self.push(dict(type='screen', kind='pixel', width=512, height=256, fps=2.5))
            await until(pilot, lambda: 'Pixel screen 512x256, 2.5 fps' in str(screen.renderable))
            self.assertIn(self.origin, str(screen.renderable))

    async def test_keyboard_mode_sends_make_then_break(self):
        received = []

        async def key(bench, board_id, ws, data):
            received.append((board_id, data['code'], data['down']))
        self.bench.handlers['key'] = key
        async def keyboard(bench, board_id, ws, data):
            await bench.send(ws, dict(type='keyboard', active=data['action'] != 'stop', session=data['session']))
        self.bench.handlers['keyboard'] = keyboard
        app = await self.tui_app()
        async with app.run_test(size=(120, 60)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: pane.ws is not None)
            pane.query_one('#keyboard').press()
            await pilot.pause()
            self.assertTrue(pane.keyboard)
            await pilot.press('l', 's', 'A', 'enter', 'tab', 'ctrl+q')
            await until(pilot, lambda: len(received) == 16)
            self.assertEqual(received, [(BOARD, c, d) for c, d in (
                ('KeyL', True), ('KeyL', False), ('KeyS', True), ('KeyS', False),
                ('ShiftLeft', True), ('KeyA', True), ('KeyA', False), ('ShiftLeft', False),
                ('Enter', True), ('Enter', False), ('Tab', True), ('Tab', False),
                ('ControlLeft', True), ('KeyQ', True), ('KeyQ', False), ('ControlLeft', False))])
            await pilot.press('f12')
            self.assertFalse(pane.keyboard)
            await pilot.press('x')
            await pilot.pause(0.1)
            self.assertEqual(len(received), 16)

    async def test_keyboard_mode_turns_off_on_a_delivery_error(self):
        app = await self.tui_app()   # Missing start handler refuses activation without sending any key.
        async with app.run_test(size=(120, 60)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: pane.ws is not None)
            pane.query_one('#keyboard').press()
            await pilot.pause()
            await pilot.press('a')
            await until(pilot, lambda: not pane.keyboard)
            self.assertIn('unknown message type', str(pane.query_one('#message').renderable))


class KeyboardLifecycleTests(Daemon):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.controls, self.keys = [], []
        self.control_messages, self.key_messages = [], []
        self.acknowledge = False
        async def keyboard(bench, board, ws, data):
            self.controls.append((board, data['action']))
            self.control_messages.append(data)
            if self.acknowledge:
                await bench.send(ws, dict(type='keyboard', active=data['action'] != 'stop', session=data['session']))
        async def key(bench, board, ws, data):
            self.keys.append((data['code'], data['down']))
            self.key_messages.append(data)
        self.bench.handlers.update(keyboard=keyboard, key=key)

    async def test_start_waits_for_ack_and_pending_stop_ignores_late_start(self):
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: pane.ws is not None)
            pane.query_one('#keyboard').press()
            await until(pilot, lambda: self.controls == [(BOARD, 'start')])
            self.assertFalse(pane.keyboard)
            await pilot.press('a', 'ctrl+q')
            self.assertEqual(self.keys, [])
            await self.push(dict(type='error', action='screen', category='busy', error='screen busy'))
            await pilot.pause()
            self.assertEqual(pane.keyboard_waiting, 'start')
            await pilot.press('f12')
            await until(pilot, lambda: (BOARD, 'stop') in self.controls)
            await self.push(dict(type='keyboard', active=True, session=pane.keyboard_session))
            await pilot.pause()
            self.assertFalse(pane.keyboard)
            self.assertEqual(pane.keyboard_waiting, 'stop')
            await self.push(dict(type='keyboard', active=False, session=pane.keyboard_session))
            await until(pilot, lambda: pane.keyboard_waiting is None)
            self.assertEqual(self.keys, [])

    async def test_error_and_reconnect_require_explicit_start_and_focus_releases(self):
        self.acknowledge = True
        app = await self.tui_app()
        with patch.object(tui, 'RECONNECT_SECONDS', 0.01):
            async with app.run_test(size=(140, 70)) as pilot:
                pane = app.pane(BOARD)
                await until(pilot, lambda: pane.ws is not None)
                pane.query_one('#keyboard').press()
                await until(pilot, lambda: pane.keyboard)
                await pilot.press('ctrl+c')
                await until(pilot, lambda: len(self.keys) == 4)
                self.assertEqual(self.keys, [('ControlLeft', True), ('KeyC', True),
                                             ('KeyC', False), ('ControlLeft', False)])
                pane.query_one('#refresh').focus()
                await until(pilot, lambda: (BOARD, 'release') in self.controls)
                self.assertTrue(pane.keyboard)
                self.assertTrue(pane.query_one('#refresh').has_focus)
                await self.push(dict(type='keyboard', active=False, error='delivery failed', session=pane.keyboard_session))
                await until(pilot, lambda: not pane.keyboard)
                self.assertIn('delivery failed', str(pane.query_one('#message').renderable))
                await pilot.press('a')
                self.assertEqual(len(self.keys), 4)
                old = pane.ws
                await old.close()
                await until(pilot, lambda: pane.ws is not None and pane.ws is not old)
                self.assertFalse(pane.keyboard)
                self.assertEqual(self.controls.count((BOARD, 'start')), 1)
                pane.query_one('#keyboard').press()
                await until(pilot, lambda: pane.keyboard)
                self.assertEqual(self.controls.count((BOARD, 'start')), 2)
                await pilot.press('f12')
                await until(pilot, lambda: pane.keyboard_waiting is None)
                self.assertFalse(pane.keyboard)
                self.assertEqual(self.controls[-1], (BOARD, 'stop'))


    async def test_session_tokens_ignore_old_replies_and_serialize_restart(self):
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: pane.ws is not None)
            await pane.request_keyboard(True)
            await until(pilot, lambda: len(self.control_messages) == 1)
            old = self.control_messages[-1]['session']
            self.assertRegex(old, r'^[!-~]{1,64}$')
            await pane.request_keyboard(False)
            await pane.toggle_keyboard()  # restart while stopping is ignored
            await until(pilot, lambda: len(self.control_messages) == 2)
            self.assertEqual([m['action'] for m in self.control_messages], ['start', 'stop'])
            self.assertEqual({m['session'] for m in self.control_messages}, {old})
            await self.push(dict(type='keyboard', active=True, session=old))
            await pilot.pause()
            self.assertFalse(pane.keyboard)
            self.assertEqual(pane.keyboard_waiting, 'stop')
            await self.push(dict(type='keyboard', active=False, session=old))
            await until(pilot, lambda: pane.keyboard_waiting is None)
            await pane.request_keyboard(True)
            await until(pilot, lambda: len(self.control_messages) == 3)
            fresh = self.control_messages[-1]['session']
            self.assertNotEqual(old, fresh)
            for response in [dict(active=False, session=old),
                             dict(active=False, error='stale key refused', session=old),
                             dict(active=True), dict(active=False, error='legacy')]:
                await self.push(dict(type='keyboard', **response))
            await pilot.pause()
            self.assertEqual(pane.keyboard_session, fresh)
            self.assertEqual(pane.keyboard_waiting, 'start')
            await self.push(dict(type='keyboard', active=True, session=fresh))
            await until(pilot, lambda: pane.keyboard)
            await pane.send_keys(['KeyA'])
            await until(pilot, lambda: len(self.key_messages) == 2)
            self.assertEqual([m['session'] for m in self.key_messages], [fresh, fresh])
            await self.push(dict(type='keyboard', active=False, session=old))
            await pilot.pause()
            self.assertTrue(pane.keyboard)
            await self.push(dict(type='keyboard', active=False, error='current failure', session=fresh))
            await until(pilot, lambda: not pane.keyboard)
            self.assertIsNone(pane.keyboard_session)
            self.assertIn('current failure', str(pane.query_one('#message').renderable))
            await pane.request_keyboard(True)
            await until(pilot, lambda: len(self.control_messages) == 4)
            latest = pane.keyboard_session
            await self.push(dict(type='keyboard', active=True, error='active failure', session=latest))
            await until(pilot, lambda: len(self.control_messages) == 5)
            self.assertFalse(pane.keyboard)
            self.assertIsNone(pane.keyboard_session)
            self.assertEqual(self.control_messages[-1],
                             dict(type='keyboard', action='stop', session=latest))

    async def test_pending_start_blur_stops_and_ignores_late_ack(self):
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: pane.ws is not None)
            await pane.request_keyboard(True)
            await until(pilot, lambda: pane.query_one(tui.ScreenView).has_focus)
            token = pane.keyboard_session
            pane.query_one('#refresh').focus()
            await until(pilot, lambda: (BOARD, 'stop') in self.controls)
            self.assertEqual(self.control_messages[-1]['session'], token)
            await self.push(dict(type='keyboard', active=True, session=token))
            await pilot.pause()
            self.assertFalse(pane.keyboard)
            self.assertEqual(pane.keyboard_waiting, 'stop')
            await self.push(dict(type='keyboard', active=False, session=token))
            await until(pilot, lambda: pane.keyboard_waiting is None)
            self.assertEqual(self.keys, [])



class CatalogTests(Daemon):
    """HTTP fixture for the agreed #614 contract; no device or loader implementation."""

    async def asyncSetUp(self):
        self.images = [dict(id='image-a', label='Demo', project='n2m', eligible=True, reasons=[]),
                       dict(id='image-bad', label='Unverified', project='n2m', eligible=False,
                            reasons=[dict(category='admission', reason='receipt hash mismatch')])]
        self.programs = [dict(id='program-a', label='Cartridge', project='n2m', eligible=True, reasons=[])]
        self.actions = []
        self.started = asyncio.Event()
        self.finish = asyncio.Event()
        self.finish.set()
        self.disconnect_action = False
        self.catalog_reads = 0
        await super().asyncSetUp()
        self.addCleanup(self.finish.set)
        self.loaders = {b: dict(project=None, image=None, program=None, busy=None, cpu='unknown',
                               progress=None, error=None) for b in self.reg.boards}
        original_view = self.bench.view
        self.bench.view = lambda board: dict(original_view(board), loader=dict(self.loaders[board]))
        for action, kind in (('program', 'image'), ('load', 'program')):
            self.bench.physical[action] = lambda board, data, a=action, k=kind: self.subject(board, a, data[k])

    @staticmethod
    def subject(board, action, item):
        return f'{action} on {board}: immutable {item}'

    def make_app(self, local=False):
        app = super().make_app(local)
        app.router.add_get('/api/boards/{board}/catalog', self.catalog)
        app.router.add_post('/api/boards/{board}/program', self.execute)
        app.router.add_post('/api/boards/{board}/load', self.execute)
        return app

    async def catalog(self, request):
        self.catalog_reads += 1
        return web.json_response(dict(board=request.match_info['board'], images=self.images, programs=self.programs))

    async def execute(self, request):
        action = request.path.rsplit('/', 1)[1]
        kind, collection = ('image', self.images) if action == 'program' else ('program', self.programs)
        data = await request.json()
        self.actions.append((action, data))
        if self.disconnect_action:
            request.transport.close()
            return web.Response()
        board = request.match_info['board']
        entry = next((e for e in collection if e['id'] == data.get(kind) and e['eligible']), None)
        if entry is None:
            return web.json_response(dict(error='immutable selection changed', category='admission'), status=409)
        if not self.bench.confirmations.take(data.get('token'), request[server.SESSION], board, action,
                                             self.subject(board, action, entry['id'])):
            return web.json_response(dict(error='confirmation refused', category='confirmation'), status=403)
        self.loaders[board].update(busy=action, progress=dict(action=action, phase='verify',
                                                            current=1, total=3, segment='data'))
        await self.bench.refresh()
        self.started.set()
        await self.finish.wait()
        self.loaders[board].update(project=entry['project'], **{kind: entry['id']}, busy=None,
                                   cpu='running' if action == 'load' else 'unknown', progress=None)
        await self.bench.refresh()
        return web.json_response(self.bench.view(board))

    async def ready(self, app, pilot):
        catalog = app.pane(BOARD).query_one(tui.CatalogPane)
        await until(pilot, lambda: catalog.available and bool(catalog.entries['image']))
        return catalog

    async def confirm_dialog(self, app, pilot, button):
        button.press()
        await until(pilot, lambda: isinstance(app.screen, tui.ConfirmScreen) and app.screen.query('#confirm'))

    async def test_eligibility_cancellation_and_immutable_selection(self):
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            pane = app.pane(BOARD)
            catalog = await self.ready(app, pilot)
            choice = catalog.query_one('#image-choice')
            self.assertIs(choice.value, tui.Select.BLANK)
            choice.value = 'image-bad'
            await until(pilot, lambda: 'receipt hash mismatch' in str(catalog.query_one('#image-reasons').renderable))
            self.assertTrue(catalog.query_one('#program-image').disabled)
            choice.value = 'image-a'
            await until(pilot, lambda: not catalog.query_one('#program-image').disabled)
            await self.confirm_dialog(app, pilot, catalog.query_one('#program-image'))
            self.assertIn('immutable image-a', str(app.screen.query_one('#subject').renderable))
            await pilot.press('escape')
            await until(pilot, lambda: not catalog.pending)
            self.assertEqual(self.actions, [])
            await until(pilot, lambda: not catalog.query_one('#program-image').disabled)
            await self.confirm_dialog(app, pilot, catalog.query_one('#program-image'))
            # Same label, different content/ID while the user reads the confirmation.
            self.images[0] = dict(self.images[0], id='image-new')
            app.screen.query_one('#confirm').press()
            await until(pilot, lambda: not catalog.pending and 'image-new' in catalog.entries['image'])
            self.assertEqual(len(self.actions), 1)
            self.assertEqual(self.actions[0][1]['image'], 'image-a')
            self.assertIs(choice.value, tui.Select.BLANK)
            self.assertIn('Not retried', str(pane.query_one('#message').renderable))
            self.assertIsNone(self.loaders[BOARD]['image'])

    async def test_program_load_progress_and_other_view_updates(self):
        headers = await self.gui_headers()
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            pane = app.pane(BOARD)
            catalog = await self.ready(app, pilot)
            self.finish.clear()
            catalog.query_one('#image-choice').value = 'image-a'
            await until(pilot, lambda: not catalog.query_one('#program-image').disabled)
            await self.confirm_dialog(app, pilot, catalog.query_one('#program-image'))
            app.screen.query_one('#confirm').press()
            await until(pilot, lambda: self.started.is_set() and pane.view.get('loader', {}).get('busy') == 'program')
            self.assertTrue(catalog.query_one('#program-image').disabled)
            self.assertIn('1 / 3', str(catalog.query_one('#loader-status').renderable))
            self.assertNotIn('%', str(catalog.query_one('#loader-status').renderable))
            self.finish.set()
            await until(pilot, lambda: not catalog.pending and pane.view['loader']['image'] == 'image-a')
            state = await (await self.gui.get('/api/state', headers=headers)).json()
            self.assertEqual(next(v for v in state['boards'] if v['board']['id'] == BOARD)['loader']['image'], 'image-a')
            # The GUI executes load; the same full-board progress/state reaches the TUI.
            confirmation = await (await self.gui.post(f'/api/boards/{BOARD}/confirm',
                json=dict(action='load', program='program-a'), headers=headers)).json()
            response = await self.gui.post(f'/api/boards/{BOARD}/load',
                json=dict(program='program-a', token=confirmation['token']), headers=headers)
            self.assertEqual(response.status, 200)
            await until(pilot, lambda: pane.view['loader']['cpu'] == 'running')
            self.assertEqual(pane.view['loader']['program'], 'program-a')
            catalog.query_one('#program-choice').value = 'program-a'
            await until(pilot, lambda: not catalog.query_one('#load-program').disabled)
            await self.confirm_dialog(app, pilot, catalog.query_one('#load-program'))
            app.screen.query_one('#confirm').press()
            await until(pilot, lambda: len(self.actions) == 3 and not catalog.pending)
            self.assertEqual(self.actions[-1][0], 'load')
            self.images.append(dict(id='image-built', label='New build', project='n2m', eligible=True, reasons=[]))
            primary = app.state['boards'][0]['board']['id']
            await self.push(dict(type='synthesis', gate=None, jobs=[dict(id='finished', project='n2m',
                board=BOARD, commit='f' * 40, state='passed', reason='', stages=[])]), primary)
            await until(pilot, lambda: 'image-built' in catalog.entries['image'])
            self.assertEqual(catalog.query_one('#image-choice').value, 'image-a')

    async def test_uncertain_post_is_never_retried(self):
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            catalog = await self.ready(app, pilot)
            self.disconnect_action = True
            catalog.query_one('#image-choice').value = 'image-a'
            await until(pilot, lambda: not catalog.query_one('#program-image').disabled)
            await self.confirm_dialog(app, pilot, catalog.query_one('#program-image'))
            app.screen.query_one('#confirm').press()
            await until(pilot, lambda: not catalog.pending)
            await pilot.pause(0.1)
            self.assertEqual(len(self.actions), 1)
            self.assertIn('Not retried', str(app.pane(BOARD).query_one('#message').renderable))


    async def test_total_timeout_after_action_is_not_replayed_and_ui_survives(self):
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            catalog = await self.ready(app, pilot)
            catalog.query_one('#image-choice').value = 'image-a'
            await until(pilot, lambda: not catalog.query_one('#program-image').disabled)
            original = app.link.session.request
            attempts = []

            @asynccontextmanager
            async def request(method, url, **kwargs):
                async with original(method, url, **kwargs) as response:
                    if method == 'POST' and url.endswith(f'/boards/{BOARD}/program'):
                        attempts.append(kwargs['json'])
                        # The daemon completed the action; expiry while reading its
                        # reply is uncertain delivery, not permission to replay it.
                        await response.read()
                        raise asyncio.TimeoutError()
                    yield response

            with patch.object(app.link.session, 'request', request):
                await self.confirm_dialog(app, pilot, catalog.query_one('#program-image'))
                app.screen.query_one('#confirm').press()
                await until(pilot, lambda: not catalog.pending)
                await until(pilot, lambda: catalog.available)
                self.assertTrue(app.is_running)
                note = str(app.pane(BOARD).query_one('#message').renderable)
                self.assertIn('timed out', note)
                self.assertIn('Not retried', note)
                self.assertEqual(len(attempts), 1)
                self.assertEqual(len(self.actions), 1)
                self.assertEqual(attempts[0]['image'], 'image-a')
                await catalog.reload().wait()  # read-only recovery still works
                self.assertTrue(catalog.available)
                self.assertEqual(len(self.actions), 1)

    async def test_catalog_read_timeout_is_visible_and_explicit_refresh_recovers(self):
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            catalog = await self.ready(app, pilot)
            original = app.link.session.request
            attempts = []

            @asynccontextmanager
            async def request(method, url, **kwargs):
                if method == 'GET' and url.endswith(f'/boards/{BOARD}/catalog'):
                    attempts.append(url)
                    raise asyncio.TimeoutError()
                async with original(method, url, **kwargs) as response:
                    yield response

            with patch.object(app.link.session, 'request', request):
                await catalog.reload().wait()
                self.assertTrue(app.is_running)
                self.assertFalse(catalog.available)
                self.assertIn('timed out', str(catalog.query_one('#catalog-message').renderable))
                self.assertEqual(len(attempts), 1)
            await catalog.reload().wait()
            self.assertTrue(catalog.available)
            self.assertEqual(self.actions, [])

    async def _complete_catalog_during_child_teardown(self, action):
        app = await self.tui_app()
        started, release, drained = asyncio.Event(), asyncio.Event(), asyncio.Event()
        tasks = []
        async with app.run_test(size=(140, 70)) as pilot:
            pane = app.pane(BOARD)
            catalog = await self.ready(app, pilot)
            select = catalog.query_one('#image-choice')
            select.value = 'image-a'
            await until(pilot, lambda: not catalog.query_one('#program-image').disabled)
            original = app.link.request

            async def request(method, path, *args, **kwargs):
                if method == 'GET' and path == f'/api/boards/{BOARD}/catalog':
                    tasks.append(asyncio.current_task())
                    started.set()
                    await release.wait()
                    return dict(board=BOARD, images=self.images, programs=self.programs)
                return await original(method, path, *args, **kwargs)

            async def execute(*args, **kwargs):
                tasks.append(asyncio.current_task())
                started.set()
                await release.wait()
                return self.bench.view(BOARD)

            target = 'act' if action else 'request'
            with patch.object(app.link, target, execute if action else request):
                worker = catalog.execute('program', 'image') if action else catalog.reload()
                if action:
                    await until(pilot, lambda: isinstance(app.screen, tui.ConfirmScreen)
                                and app.screen.query('#confirm'))
                    app.screen.query_one('#confirm').press()
                await until(pilot, started.is_set)

                async def unmount(widget):
                    if widget is select:
                        # Select's own children have already gone, but its CatalogPane
                        # parent is still attached and has not cancelled its workers.
                        self.assertTrue(catalog.is_attached)
                        release.set()
                        await asyncio.wait_for(worker.wait(), 2)
                        drained.set()

                with patch.object(tui.Select, 'on_unmount', unmount, create=True), \
                     patch.object(catalog, 'reload') as refresh, \
                     patch.object(pane, 'render_board') as render:
                    await asyncio.wait_for(catalog.remove(), 3)
                    self.assertTrue(drained.is_set())
                    refresh.assert_not_called()
                    render.assert_not_called()
                self.assertTrue(tasks and all(task.done() for task in tasks))
                self.assertFalse(catalog.pending)
        self.assertEqual(self.actions, [])

    async def test_successful_read_during_child_teardown_does_not_render(self):
        await self._complete_catalog_during_child_teardown(action=False)

    async def test_successful_action_during_child_teardown_does_not_render_or_refresh(self):
        await self._complete_catalog_during_child_teardown(action=True)

    async def test_shutdown_during_catalog_read_propagates_cancellation(self):
        app = await self.tui_app()
        started, cancelled = asyncio.Event(), asyncio.Event()
        tasks = []
        original = app.link.request

        async def blocked(method, path, *args, **kwargs):
            if method == 'GET' and path == f'/api/boards/{BOARD}/catalog':
                tasks.append(asyncio.current_task())
                started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise
            return await original(method, path, *args, **kwargs)

        with patch.object(app.link, 'request', blocked):
            async with app.run_test(size=(140, 70)) as pilot:
                await until(pilot, started.is_set)
            self.assertTrue(cancelled.is_set())
            self.assertTrue(tasks and all(task.done() for task in tasks))
        self.assertEqual(self.actions, [])

    async def test_shutdown_during_catalog_action_does_not_refresh_or_retry(self):
        app = await self.tui_app()
        started, cancelled = asyncio.Event(), asyncio.Event()
        tasks = []

        async def blocked(*args, **kwargs):
            tasks.append(asyncio.current_task())
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

        with patch.object(app.link, 'act', blocked):
            async with app.run_test(size=(140, 70)) as pilot:
                catalog = await self.ready(app, pilot)
                catalog.query_one('#image-choice').value = 'image-a'
                await until(pilot, lambda: not catalog.query_one('#program-image').disabled)
                await self.confirm_dialog(app, pilot, catalog.query_one('#program-image'))
                app.screen.query_one('#confirm').press()
                await until(pilot, started.is_set)
                # No refresh may be spawned by the cancelled action finalizer.
                reload_patch = patch.object(catalog, 'reload')
                reload = reload_patch.start()
                self.addCleanup(reload_patch.stop)
            reload.assert_not_called()
            self.assertTrue(cancelled.is_set())
            self.assertEqual(len(tasks), 1)
            self.assertTrue(tasks[0].done())
            self.assertFalse(catalog.pending)
        self.assertEqual(self.actions, [])


class ScreenProtocolTests(Daemon):
    async def test_metadata_subscription_refresh_invalidation_and_errors(self):
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: (BOARD, dict(type='screen-subscribe', enabled=True)) in self.screen_requests)
            self.assertTrue(all('frames' not in m for _, m in self.screen_requests))
            await self.push(dict(type='screen', kind='text', columns=80, rows=30, lines=['live']))
            screen = pane.query_one(tui.ScreenView)
            await until(pilot, lambda: 'live' in str(screen.renderable))
            pane.set_keyboard(True)
            await self.push(dict(type='error', action='screen', category='busy', error='UART busy'))
            await until(pilot, lambda: 'UART busy' in str(screen.renderable))
            self.assertTrue(pane.keyboard)
            self.assertNotIn('live', str(screen.renderable))
            pane.set_keyboard(False)
            await self.push(dict(type='screen', kind='text', columns=80, rows=30, lines=['new frame']))
            await until(pilot, lambda: 'new frame' in str(screen.renderable))
            await self.push(dict(type='screen-invalidated', reason='reprogram'))
            await until(pilot, lambda: 'reprogram' in str(screen.renderable))
            self.assertNotIn('new frame', str(screen.renderable))
            pane.query_one('#screen-refresh').press()
            await until(pilot, lambda: (BOARD, dict(type='screen-refresh')) in self.screen_requests)
            pane.query_one('#screen-toggle').press()
            await until(pilot, lambda: (BOARD, dict(type='screen-subscribe', enabled=False)) in self.screen_requests)
            self.assertIn('off', str(screen.renderable))
            pane.query_one('#screen-toggle').press()
            await until(pilot, lambda: pane.screen_enabled)
            await pilot.pause()
            self.screen_requests.clear()
            with patch.object(tui, 'RECONNECT_SECONDS', 0.01):
                for ws in list(self.bench.sockets[BOARD]):
                    await ws.close()
                await until(pilot, lambda: (BOARD, dict(type='screen-subscribe', enabled=True)) in self.screen_requests)
            self.assertTrue(all('frames' not in m for _, m in self.screen_requests))

    async def test_detach_clears_screen_and_reattach_subscribes_again(self):
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: pane.ws is not None)
            await self.bench.ownership.attach(BOARD)
            await self.bench.refresh()
            await until(pilot, lambda: pane.view['attached'])
            await self.push(dict(type='screen', kind='text', lines=['old image']))
            screen = pane.query_one(tui.ScreenView)
            await until(pilot, lambda: 'old image' in str(screen.renderable))
            await self.bench.ownership.detach(BOARD)
            await self.bench.refresh()
            await until(pilot, lambda: 'detach' in str(screen.renderable))
            self.screen_requests.clear()
            await self.bench.ownership.attach(BOARD)
            await self.bench.refresh()
            await until(pilot, lambda: (BOARD, dict(type='screen-subscribe', enabled=True)) in self.screen_requests)


class QueueTests(Daemon):
    JOB = dict(id='job1', project='n2m', board=BOARD, device='EP4CE115', commit='a' * 40,
               state='waiting', reason='memory gate', stages={})

    async def open_queue(self):
        app = await self.tui_app()
        # Only action responses are mocked: broadcast messages use the real daemon sockets.
        app.link.confirm = AsyncMock(return_value=dict(subject='Build n2m on DE2-115 at ' + 'a' * 40,
                                                       token='one-use'))
        app.link.act = AsyncMock(return_value=self.JOB)
        return app

    async def publish_queue(self, app, pilot):
        await until(pilot, lambda: all(app.pane(b).ws is not None for b in self.reg.boards))
        for board in self.reg.boards:
            await self.push(dict(type='synthesis', jobs=[self.JOB],
                                 gate=dict(blocked=['available memory too low'])), board)
        queue = app.query_one(tui.QueuePane)
        await until(pilot, lambda: queue.available)
        app.query_one(tui.TabbedContent).active = 'tab-synthesis'
        await pilot.pause()
        return queue

    async def test_merged_queue_api_confirm_log_and_cancel(self):
        # Exercise the actual merged #620 API; no queue worker or Quartus process starts.
        self.bench.synthesis.workdir = self.root / 'synthesis'
        app = await self.tui_app()
        async with app.run_test(size=(140, 70)) as pilot:
            queue = app.query_one(tui.QueuePane)
            await until(pilot, lambda: queue.available)
            app.query_one(tui.TabbedContent).active = 'tab-synthesis'
            queue.query_one('#synth-board').value = BOARD
            queue.query_one('#synth-project').value = 'n2m'
            queue.query_one('#synth-commit').value = 'HEAD'
            queue.query_one('#synthesize').press()
            await until(pilot, lambda: isinstance(app.screen, tui.ConfirmScreen) and app.screen.query('#confirm'))
            app.screen.query_one('#confirm').press()
            await until(pilot, lambda: bool(queue.jobs))
            job = self.bench.synthesis.jobs[0]
            self.assertEqual(job.state, 'queued')
            queue.query_one('#synth-job').value = job.id
            log = self.bench.synthesis.log_path(job)
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text('queued log\n')
            await pilot.pause()
            queue.query_one('#read-log').press()
            await until(pilot, lambda: queue.logs.get(job.id) == ['queued log'])
            queue.query_one('#cancel-job').press()
            await until(pilot, lambda: queue.jobs[job.id]['state'] == 'cancelled')
            self.assertTrue(queue.query_one('#cancel-job').disabled)

    async def test_queue_confirm_submit_and_cancelled_confirmation(self):
        app = await self.open_queue()
        async with app.run_test(size=(140, 60)) as pilot:
            queue = await self.publish_queue(app, pilot)
            self.assertIn('memory too low', str(queue.query_one('#queue-status').renderable))
            queue.query_one('#synth-board').value = BOARD
            queue.query_one('#synth-project').value = 'n2m'
            queue.query_one('#synth-commit').value = 'main'
            queue.query_one('#synthesize').press()
            await until(pilot, lambda: isinstance(app.screen, tui.ConfirmScreen))
            await pilot.press('escape')
            await until(pilot, lambda: not isinstance(app.screen, tui.ConfirmScreen))
            app.link.act.assert_not_awaited()
            queue.query_one('#synthesize').press()
            await until(pilot, lambda: isinstance(app.screen, tui.ConfirmScreen) and app.screen.query('#confirm'))
            self.assertIn('a' * 40, str(app.screen.query_one('#subject').renderable))
            app.screen.query_one('#confirm').press()
            await until(pilot, lambda: app.link.act.await_count == 1)
            app.link.confirm.assert_awaited_with(BOARD, 'synthesize', dict(project='n2m', commit='main'))
            app.link.act.assert_awaited_once_with(BOARD, 'synthesize',
                                                dict(project='n2m', commit='main', token='one-use'))

    async def test_queue_logs_are_not_duplicated_and_reconnect_replaces_tail(self):
        app = await self.open_queue()
        async with app.run_test(size=(140, 60)) as pilot:
            queue = await self.publish_queue(app, pilot)
            queue.query_one('#synth-job').value = 'job1'
            for board in self.reg.boards:
                await self.push(dict(type='synthesis-log', job='job1', lines=['line one']), board)
            await until(pilot, lambda: queue.logs.get('job1'))
            await pilot.pause()
            self.assertEqual(queue.logs['job1'], ['line one'])
            primary = app.state['boards'][0]['board']['id']
            await self.push(dict(type='synthesis-log', job='job1', lines=['new tail'], replace=True), primary)
            await until(pilot, lambda: queue.logs['job1'] == ['new tail'])
            app.link.request = AsyncMock(return_value='full log\nlast line\n')
            queue.query_one('#read-log').press()
            await until(pilot, lambda: queue.logs['job1'] == ['full log', 'last line'])
            app.link.request.assert_awaited_once_with('GET', '/api/synthesis/job1/log', plain=True)
            app.link.request.reset_mock()
            queue.query_one('#cancel-job').press()
            await until(pilot, lambda: app.link.request.await_count == 1)
            app.link.request.assert_awaited_once_with('POST', '/api/synthesis/job1/cancel')
            queue.handle(dict(type='synthesis', jobs=[dict(self.JOB, state='cancelled')], gate=None))
            self.assertTrue(queue.query_one('#cancel-job').disabled)

    async def test_queue_reports_refusal_and_session_expiry(self):
        app = await self.open_queue()
        async with app.run_test(size=(140, 60)) as pilot:
            queue = await self.publish_queue(app, pilot)
            queue.query_one('#synth-job').value = 'job1'
            await pilot.pause()
            app.link.request = AsyncMock(side_effect=tui.BenchError('job already finished'))
            queue.query_one('#cancel-job').press()
            await until(pilot, lambda: 'already finished' in str(queue.query_one('#queue-message').renderable))
            app.link.request = AsyncMock(side_effect=tui.SessionEnded('login required'))
            queue.query_one('#read-log').press()
            await until(pilot, lambda: not app.is_running)
        self.assertEqual(app.return_value, 'bench: session ended; log in again')


class RemoteTests(Daemon):
    async def remote(self, password=PASSWORD):
        # Plain HTTP in-process; the Origin is the HTTPS origin the daemon allows.
        return await tui.Link.remote(f'http://127.0.0.1:{self.port}', password, None, origin=self.origin,
                                     plain=True)

    async def test_http_errors_are_readable_and_success_requires_json(self):
        link = tui.Link.local(Path(registry.SOCKET_FILE))
        self.addAsyncCleanup(link.close)
        with self.assertRaisesRegex(tui.BenchError, '404'):
            await link.request('GET', '/missing-endpoint')
        with self.assertRaisesRegex(tui.BenchError, 'invalid JSON'):
            await link.request('GET', '/login')

    async def test_only_https_urls_are_accepted(self):
        for url in (f'http://127.0.0.1:{self.port}', '127.0.0.1:8443', 'https://'):
            with self.subTest(url=url), self.assertRaisesRegex(tui.BenchError, 'https://host:port'):
                await tui.Link.remote(url, PASSWORD, None)

    async def test_unreachable_daemon_is_a_bench_error(self):
        with self.assertRaisesRegex(tui.BenchError, 'cannot log in'):
            await tui.Link.remote(f'https://127.0.0.1:{free_port()}', PASSWORD, None)

    async def test_wrong_password_is_refused(self):
        with self.assertRaisesRegex(tui.BenchError, 'wrong password'):
            await self.remote('not the password')

    async def test_https_login_view_mirrors_and_exits_when_the_session_ends(self):
        app = await self.tui_app(await self.remote())
        async with app.run_test(size=(120, 60)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: pane.ws is not None and not pane.query_one('#attach').disabled)
            await self.bench.ownership.attach(BOARD)   # an action from the other view
            await self.bench.refresh()
            await until(pilot, lambda: pane.view['attached'])
            for session in list(self.bench.sessions._sessions.values()):
                await self.bench.sessions.end(session)
            await until(pilot, lambda: not app.is_running)
        self.assertEqual(app.return_value, 'bench: session ended; log in again')


if __name__ == '__main__':
    unittest.main()
