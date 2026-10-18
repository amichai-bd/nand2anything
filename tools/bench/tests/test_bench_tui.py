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
from unittest.mock import AsyncMock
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
        cwd = os.getcwd()
        os.chdir(directory)
        self.addCleanup(os.chdir, cwd)
        local = web.AppRunner(server.make_app(self.bench, local=True), access_log=None)
        await local.setup()
        self.addAsyncCleanup(local.cleanup)
        await web.UnixSite(local, registry.SOCKET_FILE).start()
        os.chmod(registry.SOCKET_FILE, 0o600)
        self.gui = TestClient(TestServer(server.make_app(self.bench), port=self.port),
                              cookie_jar=DummyCookieJar())
        await self.gui.start_server()
        self.addAsyncCleanup(self.gui.close)
        self.origin = f'https://127.0.0.1:{self.port}'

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
            self.assertIn('#614', str(app.pane(BOARD).query_one('#catalog').renderable))
            self.assertIn('#620', str(app.query_one(tui.QueuePane).query_one('#queue-status').renderable))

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
        app = await self.tui_app()   # this daemon serves no keyboard yet: it answers 'unknown message type'
        async with app.run_test(size=(120, 60)) as pilot:
            pane = app.pane(BOARD)
            await until(pilot, lambda: pane.ws is not None)
            pane.query_one('#keyboard').press()
            await pilot.pause()
            await pilot.press('a')
            await until(pilot, lambda: not pane.keyboard)
            self.assertIn('unknown message type', str(pane.query_one('#message').renderable))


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
