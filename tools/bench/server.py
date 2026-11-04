"""Bench service: HTTPS LAN login, board API, one WebSocket per board tab, owner-only local socket.

One `Bench` state serves two aiohttp applications: the LAN app (HTTPS, cookie
session, Host and Origin checks) and the local app on a Unix socket that only
this user can open (peer credentials checked), for the TUI.

Extension points for later sub-issues:
- `Bench.physical` lists the actions that need a second confirmation, with the
  function (plain or async) that builds the text the owner confirms from the
  board and the request body;
- `Bench.handlers` maps a WebSocket message type to an async handler;
- `Ownership.hooks`, `Ownership.cable()` and `Ownership.uart()` hold and
  serialize the board's devices.
"""
import asyncio
import inspect
import json
import os
import signal
import socket
import struct
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

if not hasattr(web, 'RequestKey'):   # added in aiohttp 3.14; bench.py selects a compatible venv first
    raise ImportError('the bench server needs aiohttp >= 3.14 (tools/bench/requirements.txt)')

from actionlog import ActionLog
from auth import CLOSE_SESSION_ENDED, Confirmations, RateLimiter, Session, Sessions, verify_password
from ownership import Ownership, Refused
from loader import Loader
from presence import Presence
from synthesis import Queue, SynthesisError

STATIC = Path(__file__).resolve().parent / 'static'
COOKIE = '__Host-bench'
POLL_SECONDS = 5
SWEEP_SECONDS = 5
MAX_BODY = 16 * 1024
SYNTHESIS_TAIL_JOBS = 5   # a newly opened tab receives the log tails of this many latest jobs
PUBLIC = ('/login', '/api/login', '/static/')
HEADERS = {
    'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
                               "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Cache-Control': 'no-store',
}
LOCAL_SESSION = Session('local', float('inf'))
BENCH = web.AppKey('bench', object)
LOCAL = web.AppKey('local', bool)
SESSION = web.RequestKey('session', Session)


def _error(status, message, category=None):
    body = dict(error=message)
    if category:
        body['category'] = category
    return web.json_response(body, status=status)


def peer_uid(request):
    sock = request.transport.get_extra_info('socket') if request.transport else None
    if sock is None or sock.family != socket.AF_UNIX:
        return None
    _pid, uid, _gid = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                          struct.calcsize('3i')))
    return uid


class Bench:
    def __init__(self, registry, password_hash, presence=None, log=None, clock=time.time,
                 monotonic=time.monotonic, synthesis=None, loader_diagnostics_dir=None, sof_library=None):
        self.registry = registry
        self.password_hash = password_hash
        self.sessions = Sessions(clock)
        self.limiter = RateLimiter(monotonic)
        self.confirmations = Confirmations(monotonic)
        self.presence = presence or Presence(registry)
        self.ownership = Ownership(registry, self.presence, clock)
        from catalog import Catalog
        from sof_library import Library
        library = Library(sof_library)
        self.loader = Loader(self, catalog=Catalog(registry, library=library), diagnostics_dir=loader_diagnostics_dir)
        self.log = log or ActionLog(registry.boards, registry.projects)
        self.snapshot = {}
        self.sockets = {bid: {} for bid in registry.boards}   # open tab socket -> its session
        self.synthesis = synthesis or Queue(registry, self.log, clock=clock, library=library)
        self.synthesis.on_change.append(self.synthesis_changed)
        self.synthesis.on_lines.append(self.synthesis_lines)
        self.physical = {'attach': lambda board_id, _data: self.ownership.subject(board_id),
                         'synthesize': self.synthesis_subject,
                         'program': lambda board, data: self.loader.prepare(board, 'program', data),
                         'load': lambda board, data: self.loader.prepare(board, 'load', data)}
        self.handlers = {}
        self._verify = asyncio.Semaphore(1)   # one scrypt at a time bounds memory and guessing rate
        self._refresh = asyncio.Lock()
        self.allowed_origins = frozenset(registry.allowed_origins())
        self.allowed_hosts = frozenset(urlsplit(o).netloc for o in self.allowed_origins)

    def view(self, board_id):
        board = self.registry.board(board_id)
        return dict(type='board', board=board.public(), attached=board_id in self.ownership.attached,
                    status=self.snapshot.get(board_id), projects=self.registry.projects_for(board_id),
                    loader=self.loader.view(board_id))

    async def refresh(self):
        """Probe every board once and push the result to every open tab."""
        if self._refresh.locked():
            async with self._refresh:   # a probe is running; its result is fresh enough
                return
        async with self._refresh:
            self.snapshot = await self.presence.probe()
        for board_id, sockets in self.sockets.items():
            for ws, session in list(sockets.items()):
                if self.ended(session):   # expired but not yet swept: close, never push
                    await ws.close(code=CLOSE_SESSION_ENDED, message=b'session ended')
                else:
                    await self.send(ws, self.view(board_id))

    def ended(self, session):
        return session is not LOCAL_SESSION and not self.sessions.alive(session)

    async def synthesis_subject(self, board_id, data):
        """The text the owner confirms to queue a build: project, board, device and the resolved commit."""
        project = data.get('project') if data else None
        self.synthesis.flow(project, board_id)
        sha = await self.synthesis.resolve(data.get('commit'))
        return self.synthesis.subject(project, board_id, sha), sha

    async def broadcast(self, message):
        """The queue is host-wide: every open tab of every board sees it."""
        for sockets in self.sockets.values():
            for ws, session in list(sockets.items()):
                if not self.ended(session):
                    await self.send(ws, message)

    async def synthesis_changed(self, _job):
        await self.broadcast(self.synthesis.view())

    async def synthesis_lines(self, job, lines):
        await self.broadcast(dict(type='synthesis-log', job=job.id, lines=lines))

    async def send(self, ws, message):
        try:
            await ws.send_json(message)
        except (ConnectionError, RuntimeError):
            pass   # closing socket; its handler removes it

    async def poll(self):
        while True:
            if any(self.sockets.values()):
                try:
                    await self.refresh()
                except Exception as exc:   # keep polling; the tabs keep the last observed state
                    print(f'bench: presence probe failed: {type(exc).__name__}', file=sys.stderr, flush=True)
            await asyncio.sleep(POLL_SECONDS)

    async def sweep(self):
        while True:
            before = len(self.sessions)
            await self.sessions.sweep()
            for _ in range(before - len(self.sessions)):
                self.log.record('expire', 'ok')
            await asyncio.sleep(SWEEP_SECONDS)

    def board_id(self, request):
        board_id = request.match_info['board']
        if board_id not in self.registry.boards:
            raise web.HTTPNotFound(text=json.dumps(dict(error='unknown board', category='not-found')),
                                   content_type='application/json')
        return board_id


async def _body(request):
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


@web.middleware
async def guard(request, handler):
    bench = request.app[BENCH]
    if request.app[LOCAL]:
        if peer_uid(request) != os.getuid():
            return _error(403, 'local socket is owner-only')
        request[SESSION] = LOCAL_SESSION
        return await handler(request)
    if request.host not in bench.allowed_hosts:
        return _error(403, 'unexpected Host')
    upgrade = request.headers.get('Upgrade', '').lower() == 'websocket'
    if (request.method not in ('GET', 'HEAD') or upgrade) and request.headers.get('Origin') not in bench.allowed_origins:
        bench.log.record('login' if request.path == '/api/login' else 'request', 'refused-origin')
        return _error(403, 'Origin not allowed')
    if request.path.startswith(PUBLIC):
        return await handler(request)
    session = await bench.sessions.get(request.cookies.get(COOKIE))
    if session is None:
        if request.path.startswith(('/api/', '/ws/')):
            return _error(401, 'login required')
        raise web.HTTPFound('/login')
    request[SESSION] = session
    return await handler(request)


async def on_prepare(_request, response):
    for key, value in HEADERS.items():
        response.headers.setdefault(key, value)


async def page(request, name):
    return web.FileResponse(STATIC / name, headers={'Content-Type': 'text/html; charset=utf-8'})


async def index(request):
    return await page(request, 'index.html')


async def login_page(request):
    if await request.app[BENCH].sessions.get(request.cookies.get(COOKIE)):
        raise web.HTTPFound('/')
    return await page(request, 'login.html')


async def login(request):
    bench = request.app[BENCH]
    client = request.remote or 'unknown'
    data = await _body(request)
    password = data.get('password') if data else None
    async with bench._verify:
        if not bench.limiter.allowed(client):
            bench.log.record('login', 'refused-rate')
            return _error(429, 'too many failed logins; wait a few minutes and retry')
        ok = isinstance(password, str) and await asyncio.to_thread(verify_password, password, bench.password_hash)
        if not ok:
            bench.limiter.failed(client)
            bench.log.record('login', 'refused-credentials')
            return _error(401, 'wrong password')
        bench.limiter.succeeded(client)
    token, _session = bench.sessions.create()
    bench.log.record('login', 'ok')
    response = web.json_response(dict(ok=True))
    response.set_cookie(COOKIE, token, max_age=bench.sessions.ttl, path='/', secure=True, httponly=True,
                        samesite='Strict')
    return response


async def logout(request):
    bench = request.app[BENCH]
    session = request[SESSION]
    if session is LOCAL_SESSION:
        return _error(400, 'the local socket has no login session')
    await bench.sessions.end(session)
    bench.log.record('logout', 'ok')
    response = web.json_response(dict(ok=True))
    response.del_cookie(COOKIE, path='/', secure=True, httponly=True, samesite='Strict')
    return response


async def state(request):
    bench = request.app[BENCH]
    if not bench.snapshot:
        await bench.refresh()
    return web.json_response(dict(boards=[bench.view(bid) for bid in bench.registry.boards],
                                  warnings=list(bench.registry.warnings)))


async def _subject(bench, action, board_id, data):
    subject = bench.physical[action](board_id, data)
    if inspect.isawaitable(subject):
        subject = await subject
    return subject[0] if isinstance(subject, tuple) else subject


async def confirm(request):
    """First step of a physical action: return the exact text to confirm and a single-use token."""
    bench = request.app[BENCH]
    board_id = bench.board_id(request)
    data = await _body(request)
    action = data.get('action') if data else None
    if not isinstance(action, str) or action not in bench.physical:
        return _error(400, 'unknown physical action')
    try:
        subject = await _subject(bench, action, board_id, data)
    except Refused as refused:
        return loader_error(refused)
    except SynthesisError as refused:
        bench.log.record('confirm', f'refused-{refused.category}', board=board_id)
        return _error(400 if refused.category == 'input' else 409, refused.reason, refused.category)
    token = bench.confirmations.issue(request[SESSION], board_id, action, subject)
    bench.log.record('confirm', 'ok', board=board_id)
    return web.json_response(dict(action=action, subject=subject, token=token,
                                  expires_in=bench.confirmations.ttl))


def loader_error(refused):
    status = {'input': 400, 'confirmation': 403, 'not-found': 404,
              'programmer': 502, 'endpoint': 502, 'verify': 502}.get(refused.category, 409)
    return _error(status, refused.reason, refused.category)


async def catalog(request):
    bench = request.app[BENCH]
    try:
        return web.json_response(await bench.loader.listing(bench.board_id(request)))
    except Refused as refused:
        return loader_error(refused)


async def catalog_action(request):
    bench = request.app[BENCH]
    board = bench.board_id(request)
    action = request.match_info['action']
    data = await _body(request)
    if data is None:
        return _error(400, 'JSON object required', 'input')
    try:
        subject, item = await bench.loader.prepare(board, action, data)
        if not bench.confirmations.take(data.get('token'), request[SESSION], board, action, subject):
            return _error(403, 'confirmation missing, expired or mismatched', 'confirmation')
        await bench.loader.execute(board, action, item)
    except Refused as refused:
        bench.log.record(action, 'failed', board=board)
        return loader_error(refused)
    bench.log.record(action, 'ok', board=board, project=item.project)
    return web.json_response(bench.view(board))


async def attach(request):
    bench = request.app[BENCH]
    board_id = bench.board_id(request)
    data = await _body(request)
    token = data.get('token') if data else None
    if not bench.confirmations.take(token, request[SESSION], board_id, 'attach',
                                    await _subject(bench, 'attach', board_id, data)):
        bench.log.record('attach', 'refused-confirmation', board=board_id)
        return _error(403, 'confirmation missing, expired or for another action', 'confirmation')
    try:
        await bench.ownership.attach(board_id)
    except Refused as refused:
        bench.log.record('attach', f'refused-{refused.category}', board=board_id)
        await bench.refresh()
        return _error(409, refused.reason, refused.category)
    bench.log.record('attach', 'ok', board=board_id)
    await bench.refresh()
    return web.json_response(bench.view(board_id))


async def detach(request):
    bench = request.app[BENCH]
    board_id = bench.board_id(request)
    try:
        await bench.ownership.detach(board_id)
    except Refused as refused:
        bench.log.record('detach', f'refused-{refused.category}', board=board_id)
        return _error(409, refused.reason, refused.category)
    bench.log.record('detach', 'ok', board=board_id)
    await bench.refresh()
    return web.json_response(bench.view(board_id))


async def synthesize(request):
    """Queue a confirmed build. The subject is rebuilt from the request, so the token binds the exact
    project and the commit SHA the ref named at confirmation time."""
    bench = request.app[BENCH]
    board_id = bench.board_id(request)
    data = await _body(request) or {}
    try:
        subject, sha = await bench.synthesis_subject(board_id, data)
    except SynthesisError as refused:
        bench.log.record('synthesize', f'refused-{refused.category}', board=board_id)
        return _error(400 if refused.category == 'input' else 409, refused.reason, refused.category)
    if not bench.confirmations.take(data.get('token'), request[SESSION], board_id, 'synthesize', subject):
        bench.log.record('synthesize', 'refused-confirmation', board=board_id)
        return _error(403, 'confirmation missing, expired or for another action', 'confirmation')
    job = bench.synthesis.submit(data['project'], board_id, sha)
    bench.log.record('synthesize', 'ok', board=board_id, project=job.project)
    await bench.synthesis_changed(job)
    return web.json_response(job.view())


def _job(bench, request):
    try:
        return bench.synthesis.job(request.match_info['job'])
    except SynthesisError:
        raise web.HTTPNotFound(text='unknown job') from None


async def synthesis_state(request):
    return web.json_response(request.app[BENCH].synthesis.view())


async def synthesis_cancel(request):
    bench = request.app[BENCH]
    job = _job(bench, request)
    try:
        await bench.synthesis.cancel(job.id)
    except SynthesisError as refused:
        bench.log.record('cancel', f'refused-{refused.category}', board=job.board, project=job.project)
        return _error(409, refused.reason, refused.category)
    bench.log.record('cancel', 'ok', board=job.board, project=job.project)
    await bench.synthesis_changed(job)
    return web.json_response(job.view())


async def synthesis_log(request):
    """The job's whole log as plain text (the WebSocket carries only its live lines and recent tail)."""
    bench = request.app[BENCH]
    path = bench.synthesis.log_path(_job(bench, request))
    if not path.is_file():
        return web.Response(text='', content_type='text/plain')
    return web.FileResponse(path, headers={'Content-Type': 'text/plain; charset=utf-8'})


async def board_socket(request):
    bench = request.app[BENCH]
    board_id = bench.board_id(request)
    session = request[SESSION]
    ws = web.WebSocketResponse(heartbeat=30, max_msg_size=MAX_BODY)
    await ws.prepare(request)
    # Logout or expiry may have ended the session while the upgrade was suspended. Check, then
    # register with no await in between, so Sessions.end() either sees this socket or ran first.
    if bench.ended(session):
        await ws.close(code=CLOSE_SESSION_ENDED, message=b'session ended')
        return ws
    session.sockets.add(ws)
    bench.sockets[board_id][ws] = session
    try:
        await bench.send(ws, bench.view(board_id))
        await bench.send(ws, bench.synthesis.view())
        for job in bench.synthesis.jobs[-SYNTHESIS_TAIL_JOBS:]:
            if job.tail:
                await bench.send(ws, dict(type='synthesis-log', job=job.id, lines=list(job.tail), replace=True))
        if not bench.snapshot:
            asyncio.ensure_future(bench.refresh())
        async for message in ws:
            if bench.ended(session):
                await ws.close(code=CLOSE_SESSION_ENDED, message=b'session ended')
                break
            if message.type != WSMsgType.TEXT:
                continue
            try:
                data = json.loads(message.data)
                kind = data.get('type')
            except (ValueError, AttributeError):
                await bench.send(ws, dict(type='error', error='malformed message'))
                continue
            if kind == 'refresh':
                await bench.refresh()
            elif kind in bench.handlers:
                await bench.handlers[kind](bench, board_id, ws, data)
            else:
                await bench.send(ws, dict(type='error', error='unknown message type'))
    finally:
        bench.sockets[board_id].pop(ws, None)
        session.sockets.discard(ws)
    return ws


def make_app(bench, local=False):
    app = web.Application(middlewares=[guard], client_max_size=MAX_BODY)
    app[BENCH] = bench
    app[LOCAL] = local
    app.on_response_prepare.append(on_prepare)
    app.add_routes([
        web.get('/', index),
        web.get('/login', login_page),
        web.post('/api/login', login),
        web.post('/api/logout', logout),
        web.get('/api/state', state),
        web.post('/api/boards/{board}/confirm', confirm),
        web.get('/api/boards/{board}/catalog', catalog),
        web.post('/api/boards/{board}/{action:program|load}', catalog_action),
        web.post('/api/boards/{board}/attach', attach),
        web.post('/api/boards/{board}/detach', detach),
        web.post('/api/boards/{board}/synthesize', synthesize),
        web.get('/api/synthesis', synthesis_state),
        web.post('/api/synthesis/{job}/cancel', synthesis_cancel),
        web.get('/api/synthesis/{job}/log', synthesis_log),
        web.get('/ws/boards/{board}', board_socket),
        web.static('/static', STATIC, follow_symlinks=False),
    ])
    return app


def _claim_socket(path):
    """Remove a stale socket left by a stopped daemon; refuse when one is still serving."""
    if len(os.fsencode(path)) > 107:
        raise SystemExit(f'{path} is too long for a Unix socket; use a shorter --config-dir')
    if not path.exists() and not path.is_symlink():
        return
    if path.is_symlink() or not path.is_socket():
        raise SystemExit(f'{path} exists and is not a socket; remove it')
    probe = socket.socket(socket.AF_UNIX)
    try:
        probe.connect(str(path))
    except (ConnectionRefusedError, FileNotFoundError):
        path.unlink()
        return
    finally:
        probe.close()
    raise SystemExit(f'another bench daemon serves {path}')


async def serve(bench, ssl_context, socket_path):
    lan = web.AppRunner(make_app(bench), access_log=None)
    local = web.AppRunner(make_app(bench, local=True), access_log=None)
    await lan.setup()
    await local.setup()
    _claim_socket(socket_path)
    await web.TCPSite(lan, bench.registry.bind, bench.registry.port, ssl_context=ssl_context).start()
    await web.UnixSite(local, str(socket_path)).start()
    os.chmod(socket_path, 0o600)   # the directory is already 0700; the socket is owner-only too
    bench.log.record('start', 'ok')
    tasks = [asyncio.create_task(bench.poll()), asyncio.create_task(bench.sweep()),
             asyncio.create_task(bench.synthesis.run())]
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for number in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(number, stop.set)
    print(f'bench serving https://{bench.registry.bind}:{bench.registry.port} and {socket_path}', flush=True)
    try:
        await stop.wait()
    finally:
        for number in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(number)
        for task in tasks:
            task.cancel()
        # The worker's cancellation stops its running job's tagged processes before the daemon exits.
        await asyncio.gather(*tasks, return_exceptions=True)
        for board_id in list(bench.ownership.attached):
            await bench.ownership.detach(board_id)
        await lan.cleanup()
        await local.cleanup()
        socket_path.unlink(missing_ok=True)
