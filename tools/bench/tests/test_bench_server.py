"""Hardware-free tests of the bench HTTP service: login, cookies, Origin, WebSockets, local socket.

Needs aiohttp (tools/bench/requirements.txt). The daemon runs in-process over
plain HTTP for the app logic; TLS is the SSL context `bench.py` supplies.
Devices are faked as in test_bench_core.
"""
import asyncio
import json
import os
import shutil
import socket
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aiohttp import DummyCookieJar, UnixConnector, ClientSession, WSMsgType
from aiohttp.test_utils import TestClient, TestServer

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import auth  # noqa: E402
import presence  # noqa: E402
import registry  # noqa: E402
import server  # noqa: E402
import synthesis  # noqa: E402
from actionlog import ActionLog  # noqa: E402
from test_bench_core import DE2, FAST, RECORDED, FakeProc, local_config, runner  # noqa: E402

PASSWORD = 'correct horse battery staple'
ORIGIN = 'https://127.0.0.1:8443'
HEADERS = {'Host': '127.0.0.1:8443', 'Origin': ORIGIN}


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class ServerBase(unittest.IsolatedAsyncioTestCase):
    """One in-process daemon with faked devices; no synthesis worker runs."""

    async def asyncSetUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='bench-server-', dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, self.root)
        self.now = [1_000_000.0]
        self.reg = registry.load(directory=local_config(self.root))
        self.proc = FakeProc(self.root)
        self.presence = presence.Presence(self.reg, runner(), self.proc.root, lambda path: True)
        self.log_path = self.root / 'actions.jsonl'
        log = ActionLog(self.reg.boards, self.reg.projects, self.log_path)
        # No worker runs here: jobs are only queued, so no flow ever starts (test_bench_synthesis runs fakes).
        self.queue = synthesis.Queue(self.reg, log, workdir=self.root / 'bench-work', clock=lambda: self.now[0])
        self.bench = server.Bench(self.reg, auth.hash_password(PASSWORD, **FAST), self.presence, log,
                                  clock=lambda: self.now[0], synthesis=self.queue)
        self.client = TestClient(TestServer(server.make_app(self.bench)), cookie_jar=DummyCookieJar())
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def login(self, password=PASSWORD, headers=HEADERS):
        return await self.client.post('/api/login', json=dict(password=password), headers=headers)

    async def cookie(self):
        response = await self.login()
        self.assertEqual(response.status, 200)
        self.token = response.cookies[server.COOKIE].value
        return {**HEADERS, 'Cookie': f'{server.COOKIE}={self.token}'}

    async def until(self, ws, kind):
        """The next message of `kind`, skipping status pushes from probes still in flight."""
        while True:
            message = await ws.receive(timeout=5)
            if message.type != WSMsgType.TEXT:
                return message
            data = json.loads(message.data)
            if data['type'] == kind:
                return data

    async def socket(self, headers, board='de2-115'):
        ws = await self.client.ws_connect(f'/ws/boards/{board}', headers=headers)
        first = await ws.receive_json(timeout=5)
        self.assertEqual(first['type'], 'board')
        self.queue_view = await ws.receive_json(timeout=5)   # every tab opens with the host-wide queue
        self.assertEqual(self.queue_view['type'], 'synthesis')
        return ws


class ServerTests(ServerBase):
    async def test_unauthenticated_requests_are_refused(self):
        for method, path in (('GET', '/api/state'), ('POST', '/api/boards/de2-115/confirm'),
                             ('POST', '/api/boards/de2-115/attach'), ('POST', '/api/logout')):
            with self.subTest(path=path):
                response = await self.client.request(method, path, json={}, headers=HEADERS)
                self.assertEqual(response.status, 401)
        response = await self.client.get('/', headers=HEADERS, allow_redirects=False)
        self.assertEqual((response.status, response.headers['Location']), (302, '/login'))
        with self.assertRaises(Exception) as refused:
            await self.client.ws_connect('/ws/boards/de2-115', headers=HEADERS)
        self.assertEqual(getattr(refused.exception, 'status', None), 401)
        forged = {**HEADERS, 'Cookie': f'{server.COOKIE}=forged'}
        self.assertEqual((await self.client.get('/api/state', headers=forged)).status, 401)
        login = await self.client.get('/login', headers=HEADERS)
        self.assertEqual(login.status, 200)
        self.assertIn("frame-ancestors 'none'", login.headers['Content-Security-Policy'])
        self.assertEqual((await self.client.get('/static/bench.js', headers=HEADERS)).status, 200)

    async def test_login_cookie_flags_and_both_boards_with_idcodes(self):
        self.assertEqual((await self.login('wrong password here')).status, 401)
        response = await self.login()
        raw = response.headers['Set-Cookie']
        for flag in ('HttpOnly', 'Secure', 'SameSite=Strict', 'Max-Age=43200', 'Path=/'):
            self.assertIn(flag, raw)
        self.assertTrue(raw.startswith('__Host-bench='))
        self.assertNotIn('Domain', raw)
        token = response.cookies[server.COOKIE].value
        state = await (await self.client.get('/api/state', headers={**HEADERS, 'Cookie': f'{server.COOKIE}={token}'})).json()
        views = {view['board']['id']: view for view in state['boards']}
        self.assertEqual(list(views), ['de2-115', 'de10-lite'])
        self.assertEqual(views['de2-115']['status']['idcode']['observed'], ['020F70DD'])
        self.assertEqual(views['de10-lite']['status']['idcode']['observed'], ['031050DD'])
        self.assertTrue(all(view['status']['ready'] for view in views.values()))
        self.assertEqual(views['de10-lite']['status']['camera']['state'], 'none')
        self.assertEqual({p['id']: p['adopted'] for p in views['de2-115']['projects']},
                         dict(n2t=False, n2m=False, n2d=False, n2l=False))

    async def test_origin_and_host_checks(self):
        headers = await self.cookie()
        for bad in ({'Origin': 'https://evil.example'}, {'Origin': 'http://127.0.0.1:8443'}):
            with self.subTest(origin=bad):
                response = await self.client.post('/api/boards/de2-115/confirm', json=dict(action='attach'),
                                                  headers={**headers, **bad})
                self.assertEqual(response.status, 403)
                with self.assertRaises(Exception) as refused:
                    await self.client.ws_connect('/ws/boards/de2-115', headers={**headers, **bad})
                self.assertEqual(getattr(refused.exception, 'status', None), 403)
        no_origin = {k: v for k, v in headers.items() if k != 'Origin'}
        self.assertEqual((await self.client.post('/api/logout', headers=no_origin)).status, 403)
        self.assertEqual((await self.login(headers={'Host': HEADERS['Host']})).status, 403)
        rebound = {**headers, 'Host': 'attacker.example:8443'}   # DNS rebinding
        self.assertEqual((await self.client.get('/api/state', headers=rebound)).status, 403)

    async def test_failed_logins_are_rate_limited(self):
        for _ in range(5):
            self.assertEqual((await self.login('wrong password here')).status, 401)
        self.assertEqual((await self.login()).status, 429)   # even the right password, until the window passes

    async def test_logout_ends_session_and_closes_its_websockets(self):
        headers = await self.cookie()
        sockets = [await self.socket(headers, 'de2-115'), await self.socket(headers, 'de10-lite')]
        self.assertEqual((await self.client.post('/api/logout', headers=headers)).status, 200)
        for ws in sockets:
            message = await self.until(ws, 'close')
            self.assertEqual((message.type, message.data), (WSMsgType.CLOSE, auth.CLOSE_SESSION_ENDED))
        self.assertEqual((await self.client.get('/api/state', headers=headers)).status, 401)

    async def test_expiry_closes_websockets(self):
        headers = await self.cookie()
        ws = await self.socket(headers)
        self.now[0] += auth.SESSION_SECONDS
        await self.bench.sessions.sweep()
        message = await self.until(ws, 'close')
        self.assertEqual((message.type, message.data), (WSMsgType.CLOSE, auth.CLOSE_SESSION_ENDED))
        self.assertEqual((await self.client.get('/api/state', headers=headers)).status, 401)

    async def test_session_ended_during_upgrade_closes_without_leaking_status(self):
        """Logout or expiry while prepare() is suspended: the socket closes with 4401 and sends nothing."""
        await self.bench.refresh()   # a snapshot exists, so no background probe pushes status
        original = server.web.WebSocketResponse.prepare
        for end in ('logout', 'expiry'):
            with self.subTest(end=end):
                headers = await self.cookie()
                entered, release = asyncio.Event(), asyncio.Event()

                async def suspended(ws, request):
                    result = await original(ws, request)   # handshake sent: the client is connected
                    entered.set()
                    await release.wait()
                    return result
                with mock.patch.object(server.web.WebSocketResponse, 'prepare', suspended):
                    connect = asyncio.create_task(self.client.ws_connect('/ws/boards/de2-115', headers=headers))
                    await asyncio.wait_for(entered.wait(), 5)
                    ws = await connect
                    if end == 'logout':
                        self.assertEqual((await self.client.post('/api/logout', headers=headers)).status, 200)
                    else:
                        self.now[0] += auth.SESSION_SECONDS
                        await self.bench.sessions.sweep()
                    release.set()
                    message = await ws.receive(timeout=5)   # the very first frame
                self.assertEqual((message.type, message.data), (WSMsgType.CLOSE, auth.CLOSE_SESSION_ENDED))
                self.assertEqual(self.bench.sockets['de2-115'], {})
                await self.bench.refresh()   # later broadcasts find no socket for the ended session
                self.assertEqual((await self.client.get('/api/state', headers=headers)).status, 401)

    async def test_expired_unswept_session_gets_close_not_status(self):
        await self.bench.refresh()
        headers = await self.cookie()
        ws = await self.socket(headers)
        self.now[0] += auth.SESSION_SECONDS   # expired; no sweep has run yet
        await self.bench.refresh()
        message = await ws.receive(timeout=5)
        self.assertEqual((message.type, message.data), (WSMsgType.CLOSE, auth.CLOSE_SESSION_ENDED))

    async def test_attach_needs_a_bound_single_use_confirmation(self):
        headers = await self.cookie()
        attach = '/api/boards/de2-115/attach'
        self.assertEqual((await self.client.post(attach, json={}, headers=headers)).status, 403)
        confirm = await (await self.client.post('/api/boards/de2-115/confirm', json=dict(action='attach'),
                                                headers=headers)).json()
        for part in ('DE2-115', '020F70DD', DE2['cable'], DE2['uart'], DE2['camera']):
            self.assertIn(part, confirm['subject'])
        wrong_board = await self.client.post('/api/boards/de10-lite/attach', json=dict(token=confirm['token']),
                                             headers=headers)
        self.assertEqual(wrong_board.status, 403)   # the token was consumed by the refusal too
        confirm = await (await self.client.post('/api/boards/de2-115/confirm', json=dict(action='attach'),
                                                headers=headers)).json()
        response = await self.client.post(attach, json=dict(token=confirm['token']), headers=headers)
        self.assertEqual(response.status, 200)
        self.assertTrue((await response.json())['attached'])
        replay = await self.client.post(attach, json=dict(token=confirm['token']), headers=headers)
        self.assertEqual(replay.status, 403)
        self.assertEqual((await self.client.post('/api/boards/de2-115/detach', headers=headers)).status, 200)
        self.assertEqual((await self.client.post('/api/boards/nope/confirm', json=dict(action='attach'),
                                                 headers=headers)).status, 404)
        self.assertEqual((await self.client.post('/api/boards/de2-115/confirm', json=dict(action='program'),
                                                 headers=headers)).status, 400)

    async def test_busy_board_is_refused_with_the_observed_reason(self):
        headers = await self.cookie()
        self.proc.add(4102, 'quartus_stp', ['quartus_stp', '-c', 'USB-Blaster [1-3.2]'])
        confirm = await (await self.client.post('/api/boards/de2-115/confirm', json=dict(action='attach'),
                                                headers=headers)).json()
        response = await self.client.post('/api/boards/de2-115/attach', json=dict(token=confirm['token']),
                                          headers=headers)
        body = await response.json()
        self.assertEqual((response.status, body['category']), (409, 'busy'))
        self.assertIn('quartus_stp (pid 4102', body['error'])
        self.assertEqual(self.bench.ownership.attached, {})

    async def test_websocket_pushes_status_and_routes_extension_messages(self):
        headers = await self.cookie()
        ws = await self.socket(headers)
        seen = []

        async def handler(bench, board_id, socket, data):
            seen.append((board_id, data['type']))
            await bench.send(socket, dict(type='done'))
        self.bench.handlers['example'] = handler
        await ws.send_json(dict(type='example'))
        self.assertEqual(await self.until(ws, 'done'), dict(type='done'))
        self.assertEqual(seen, [('de2-115', 'example')])
        await ws.send_json(dict(type='unknown'))
        self.assertEqual((await self.until(ws, 'error'))['error'], 'unknown message type')
        await ws.send_json(dict(type='refresh'))
        self.assertEqual((await self.until(ws, 'board'))['type'], 'board')
        await ws.close()

    async def test_action_log_holds_no_secret(self):
        headers = await self.cookie()
        await self.login('wrong password here')
        confirm = await (await self.client.post('/api/boards/de2-115/confirm', json=dict(action='attach'),
                                                headers=headers)).json()
        await self.client.post('/api/boards/de2-115/attach', json=dict(token=confirm['token']), headers=headers)
        ws = await self.socket(headers)
        await ws.send_json(dict(type='key', code='KeyA', text='typed secret'))
        await self.until(ws, 'error')
        await self.client.post('/api/logout', headers=headers)
        text = self.log_path.read_text()
        for secret in (PASSWORD, 'wrong password here', self.token, auth.digest(self.token), confirm['token'],
                       self.bench.password_hash, 'KeyA', 'typed secret'):
            self.assertNotIn(secret, text)
        records = [json.loads(line) for line in text.splitlines()]
        self.assertEqual([r['action'] for r in records], ['login', 'login', 'confirm', 'attach', 'logout'])
        self.assertTrue(all(set(r) <= {'time', 'action', 'board', 'project', 'image_sha256', 'result'}
                            for r in records))


class SynthesisApiTests(ServerBase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.headers = await self.cookie()
        self.head = (await asyncio.create_subprocess_exec(
            'git', '-C', str(registry.ROOT), 'rev-parse', 'HEAD', stdout=asyncio.subprocess.PIPE)).stdout
        self.head = (await self.head.read()).decode().strip()

    async def confirm(self, board='de2-115', **body):
        response = await self.client.post(f'/api/boards/{board}/confirm', json=dict(action='synthesize', **body),
                                          headers=self.headers)
        return response.status, await response.json()

    async def submit(self, board='de2-115', **body):
        response = await self.client.post(f'/api/boards/{board}/synthesize', json=body, headers=self.headers)
        return response.status, await response.json()

    async def test_queueing_needs_a_confirmation_bound_to_project_board_and_commit(self):
        status, confirm = await self.confirm(project='n2t', commit='HEAD')
        self.assertEqual(status, 200)
        self.assertEqual(confirm['subject'],
                         f'Synthesize n2t (nand2tetris) for DE2-115 (EP4CE115F29C7) at commit {self.head}')
        self.assertEqual((await self.submit(project='n2t', commit='HEAD'))[0], 403)   # no token
        for board, body in (('de10-lite', dict(project='n2d', commit='HEAD')),
                            ('de2-115', dict(project='n2d', commit='HEAD'))):
            _, confirm = await self.confirm(project='n2t', commit='HEAD')
            status, _ = await self.submit(board, token=confirm['token'], **body)
            self.assertEqual(status, 403, (board, body))
        _, confirm = await self.confirm(project='n2t', commit='HEAD')
        status, job = await self.submit(project='n2t', commit=self.head, token=confirm['token'])
        self.assertEqual(status, 200)   # the same commit by its SHA binds the same text
        self.assertEqual({k: job[k] for k in ('project', 'board', 'device', 'commit', 'state')},
                         dict(project='n2t', board='de2-115', device='EP4CE115F29C7', commit=self.head,
                              state='queued'))
        self.assertEqual((await self.submit(project='n2t', commit='HEAD', token=confirm['token']))[0], 403)

    async def test_refusals_name_the_reason(self):
        status, body = await self.confirm(project='n2l', commit='HEAD')
        self.assertEqual((status, body['category']), (409, 'state'))
        self.assertIn('no bench synthesis flow', body['error'])
        for body in (dict(project='n2t', commit='--help'), dict(project='n2t', commit='no-such-ref-x'),
                     dict(project='n2t'), dict(project='n2x', commit='HEAD'), dict(commit='HEAD')):
            status, reply = await self.confirm(**body)
            self.assertEqual((status, reply['category']), (400, 'input'), body)
        view = (await (await self.client.get('/api/state', headers=self.headers)).json())['boards'][0]
        self.assertEqual({p['id']: p['synthesis'] for p in view['projects']},
                         dict(n2t=True, n2m=True, n2d=True, n2l=False))

    async def test_queue_is_pushed_to_every_tab_and_a_queued_job_cancels(self):
        ws = await self.socket(self.headers, 'de10-lite')
        self.assertEqual(self.queue_view['jobs'], [])
        _, confirm = await self.confirm(project='n2t', commit='HEAD')
        _, job = await self.submit(project='n2t', commit='HEAD', token=confirm['token'])
        pushed = await self.until(ws, 'synthesis')
        self.assertEqual([j['id'] for j in pushed['jobs']], [job['id']])
        listed = await (await self.client.get('/api/synthesis', headers=self.headers)).json()
        self.assertEqual(listed['jobs'][0]['state'], 'queued')
        log = await self.client.get(f'/api/synthesis/{job["id"]}/log', headers=self.headers)
        self.assertEqual((log.status, await log.text()), (200, ''))
        cancel = await self.client.post(f'/api/synthesis/{job["id"]}/cancel', headers=self.headers)
        self.assertEqual((cancel.status, (await cancel.json())['state']), (200, 'cancelled'))
        self.assertEqual((await self.until(ws, 'synthesis'))['jobs'][0]['state'], 'cancelled')
        again = await self.client.post(f'/api/synthesis/{job["id"]}/cancel', headers=self.headers)
        self.assertEqual(again.status, 409)
        self.assertEqual((await self.client.post('/api/synthesis/nope/cancel', headers=self.headers)).status, 404)
        self.assertEqual((await self.client.get('/api/synthesis/nope/log', headers=self.headers)).status, 404)
        await ws.close()
        text = self.log_path.read_text()
        self.assertNotIn(confirm['token'], text)
        records = [(r['action'], r['result']) for r in map(json.loads, text.splitlines())
                   if r['action'] in ('synthesize', 'synthesis', 'cancel')]
        self.assertEqual(records, [('synthesize', 'ok'), ('synthesis', 'cancelled'), ('cancel', 'ok'),
                                   ('cancel', 'refused-state')])

    async def test_unauthenticated_synthesis_requests_are_refused(self):
        for method, path in (('POST', '/api/boards/de2-115/synthesize'), ('GET', '/api/synthesis'),
                             ('POST', '/api/synthesis/x/cancel'), ('GET', '/api/synthesis/x/log')):
            response = await self.client.request(method, path, json={}, headers=HEADERS)
            self.assertEqual(response.status, 401, path)


class LocalSocketTests(unittest.IsolatedAsyncioTestCase):
    async def test_owner_only_local_socket_serves_without_login(self):
        root = Path(tempfile.mkdtemp(prefix='bench-local-', dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, root)
        directory = local_config(root, port=free_port())
        reg = registry.load(directory=directory)
        (root / 'proc').mkdir()
        bench = server.Bench(reg, auth.hash_password(PASSWORD, **FAST),
                             presence.Presence(reg, runner(), root / 'proc', lambda path: True),
                             ActionLog(reg.boards, reg.projects, root / 'actions.jsonl'))
        # A relative path keeps the socket inside the (long) temporary tree under the AF_UNIX limit.
        cwd = os.getcwd()
        os.chdir(directory)
        self.addCleanup(os.chdir, cwd)
        path = Path(registry.SOCKET_FILE)
        quiet = mock.patch('builtins.print')
        quiet.start()
        self.addCleanup(quiet.stop)
        task = asyncio.create_task(server.serve(bench, None, path))
        for _ in range(200):
            if path.exists():
                break
            await asyncio.sleep(0.01)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        async with ClientSession(connector=UnixConnector(path=str(path))) as session:
            async with session.get('http://bench/api/state') as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(len((await response.json())['boards']), 2)
            with mock.patch.object(server.os, 'getuid', return_value=os.getuid() + 1):
                async with session.get('http://bench/api/state') as response:
                    self.assertEqual(response.status, 403)
        with self.assertRaises(SystemExit):   # a second daemon refuses the live socket
            server._claim_socket(path)
        await asyncio.sleep(0.05)   # let the server accept that probe connection before stopping
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(path.exists())


if __name__ == '__main__':
    unittest.main()


class VideoEndpoints(ServerBase):
    async def test_screen_actions_keep_presence_and_invalidation_separate(self):
        headers = await self.cookie()
        ws = await self.socket(headers)
        await ws.send_json(dict(type='screen-refresh'))
        message = await self.until(ws, 'error')
        self.assertEqual(message['action'], 'screen')
        self.assertEqual(message['category'], 'unavailable')
        await self.bench.video.invalidate('de2-115', 'reprogram')
        self.assertEqual(await self.until(ws,'screen-invalidated'),
                         dict(type='screen-invalidated',reason='reprogram'))
        await ws.send_json(dict(type='refresh'))
        self.assertEqual((await self.until(ws,'board'))['board']['id'],'de2-115')
        await ws.close()

    async def test_camera_snapshot_requires_login_and_active_frame(self):
        path='/api/boards/de2-115/camera/snapshot'
        response=await self.client.get(path,headers=HEADERS)
        self.assertEqual(response.status,401)
        headers=await self.cookie()
        response=await self.client.get(path,headers=headers)
        self.assertEqual(response.status,409)
        self.bench.camera.latest=b'\xff\xd8fake\xff\xd9'
        response=await self.client.get(path,headers=headers)
        self.assertEqual(response.content_type,'image/jpeg')
        self.assertEqual(await response.read(),self.bench.camera.latest)
        response=await self.client.get('/api/boards/de10-lite/camera/snapshot',headers=headers)
        self.assertEqual(response.status,409)
