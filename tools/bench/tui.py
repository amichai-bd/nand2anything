"""Bench TUI (`bin/bench tui`): a Textual client of the bench daemon's one action API.

On the host it connects through the owner-only local socket `bench.sock`
(checked private before connecting; the daemon also checks the peer user).
From another machine it connects over HTTPS (`--url`) with the GUI's login.
Like the GUI it opens one WebSocket per board tab and owns no device, so an
action taken in either view shows in both.

The TUI draws what a terminal can: text screens (n2l's 80x30 VGA text) as
characters, and for pixel screens only the measured frame rate and a pointer
to the GUI. Terminals report no key-up, so keyboard mode sends each key as a
make followed by its break.

Extension points for later sub-issues: `BoardPane.renderers` maps a daemon
message type to the pane method that draws it. Catalog, loading, screens
and synthesis all use the daemon API shared with the browser.
"""
import asyncio
import getpass
import secrets
import ssl
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientSession, DummyCookieJar, TCPConnector, UnixConnector, WSMsgType
from rich.table import Table
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Input, Label, Select, Static, TabbedContent, TabPane

import registry
from auth import CLOSE_SESSION_ENDED
from server import COOKIE

RECONNECT_SECONDS = 3
TEXT_COLUMNS, TEXT_ROWS = 80, 30
KEYBOARD_EXIT = 'f12'


class BenchError(Exception):
    """A refused or failed daemon request; the message is the daemon's own reason."""


class SessionEnded(BenchError):
    """The login session ended (logout or expiry); the TUI exits and asks for a new login."""


def check_socket(path):
    """Refuse a local socket that another user could reach: the directory 0700, the socket 0600, both ours."""
    path = Path(path)
    if not path.exists() and not path.is_symlink():
        raise BenchError(f'no bench daemon socket at {path}; start bin/bench on this host, or use --url')
    registry.check_private(path.parent, 'dir')
    registry.check_private(path, 'socket')
    return path


class Link:
    """One HTTP session to the daemon: the local socket, or HTTPS with the login cookie."""

    def __init__(self, session, base, headers=None):
        self.session = session
        self.base = base
        self.headers = dict(headers or {})

    @classmethod
    def local(cls, socket_path):
        path = check_socket(socket_path)
        return cls(ClientSession(connector=UnixConnector(path=str(path)), cookie_jar=DummyCookieJar()),
                   'http://bench')

    @classmethod
    async def remote(cls, url, password, ssl_context, origin=None, plain=False):
        """Log in like the GUI; the cookie is kept only in this process's memory. `plain` (tests only)
        allows an in-process http:// daemon."""
        parts = urlsplit(url)
        if parts.scheme not in (('https', 'http') if plain else ('https',)) or not parts.netloc:
            raise BenchError(f'{url}: an https://host:port URL is required')
        base = f'{parts.scheme}://{parts.netloc}'
        link = cls(ClientSession(connector=TCPConnector(ssl=ssl_context), cookie_jar=DummyCookieJar()), base,
                   {'Origin': origin or f'https://{parts.netloc}'})
        try:
            async with link.session.post(base + '/api/login', json=dict(password=password),
                                         headers=link.headers) as response:
                data = await response.json(content_type=None)
                if response.status != 200 or COOKIE not in response.cookies:
                    raise BenchError(data.get('error') if isinstance(data, dict) else f'login failed '
                                     f'({response.status})')
                link.headers['Cookie'] = f'{COOKIE}={response.cookies[COOKIE].value}'
        except asyncio.TimeoutError:
            await link.close()
            raise BenchError(f'login to {base} timed out') from None
        except (ClientError, ValueError) as exc:
            await link.close()
            raise BenchError(f'cannot log in to {base}: {exc}') from None
        except BaseException:
            await link.close()
            raise
        return link

    async def request(self, method, path, body=None, *, plain=False):
        try:
            async with self.session.request(method, self.base + path, json=body, headers=self.headers) as response:
                if plain:
                    data = await response.text()
                else:
                    try:
                        data = await response.json(content_type=None)
                    except ValueError:
                        if response.status == 200:
                            raise BenchError('bench daemon returned invalid JSON') from None
                        data = {'error': await response.text()}
        except asyncio.TimeoutError:
            detail = '; request outcome unknown' if method.upper() != 'GET' else ''
            raise BenchError(f'bench daemon request timed out{detail}') from None
        except (ClientError, ValueError) as exc:
            raise BenchError(f'bench daemon unreachable: {type(exc).__name__}') from None
        if response.status == 401:
            raise SessionEnded('login required')
        if response.status != 200:
            raise BenchError(data.get('error', f'request failed ({response.status})')
                             if isinstance(data, dict) else f'request failed ({response.status})')
        return data

    async def state(self):
        return await self.request('GET', '/api/state')

    async def confirm(self, board, action, body=None):
        return await self.request('POST', f'/api/boards/{board}/confirm', dict(body or {}, action=action))

    async def act(self, board, action, body=None):
        return await self.request('POST', f'/api/boards/{board}/{action}', body or {})

    def websocket(self, board):
        return self.session.ws_connect(self.base + f'/ws/boards/{board}', headers=self.headers, heartbeat=30)

    async def close(self):
        await self.session.close()


# --- text screen ------------------------------------------------------------

def printable(char):
    """Only characters that cannot drive the terminal: no C0/C1 controls, DEL or surrogates."""
    code = ord(char)
    return code >= 0x20 and not 0x7F <= code <= 0x9F and not 0xD800 <= code <= 0xDFFF


def render_text(lines, columns=TEXT_COLUMNS, rows=TEXT_ROWS):
    """Exactly `rows` lines of exactly `columns` characters; anything unprintable becomes a space."""
    lines = list(lines or [])[:rows]
    out = [''.join(c if printable(c) else ' ' for c in str(line)[:columns]).ljust(columns) for line in lines]
    return out + [' ' * columns] * (rows - len(out))


def screen_text(message, gui_url):
    """What the screen panel shows for one `screen` message."""
    rate = message.get('fps')
    rate = f'{rate:.1f} fps' if isinstance(rate, (int, float)) and not isinstance(rate, bool) else 'rate not measured'
    if message.get('kind') == 'text':
        columns = message.get('columns', TEXT_COLUMNS)
        rows = message.get('rows', TEXT_ROWS)
        if not all(isinstance(v, int) and 0 < v <= 256 for v in (columns, rows)):
            return Text('screen: invalid text geometry')
        body = Text('\n'.join(render_text(message.get('lines'), columns, rows)), no_wrap=True)
        return Text.assemble(Text(f'Text screen {columns}x{rows}, {rate}\n', style='dim'), body)
    if message.get('kind') == 'pixel':
        size = f'{message.get("width", "?")}x{message.get("height", "?")}'
        return Text(f'Pixel screen {size}, {rate}.\nA terminal cannot draw it: watch it in the GUI at {gui_url}')
    return Text('screen: unknown format')


# --- keyboard ---------------------------------------------------------------

def _us_layout():
    """Character -> (KeyboardEvent.code, shifted) for a US keyboard."""
    table = {chr(c): (f'Key{chr(c).upper()}', False) for c in range(ord('a'), ord('z') + 1)}
    table.update({chr(c).upper(): (f'Key{chr(c).upper()}', True) for c in range(ord('a'), ord('z') + 1)})
    table.update({str(d): (f'Digit{d}', False) for d in range(10)})
    table.update({s: (f'Digit{d}', True) for d, s in zip('1234567890', '!@#$%^&*()')})
    for code, plain, shifted in (('Minus', '-', '_'), ('Equal', '=', '+'), ('BracketLeft', '[', '{'),
                                 ('BracketRight', ']', '}'), ('Backslash', '\\', '|'), ('Semicolon', ';', ':'),
                                 ('Quote', "'", '"'), ('Comma', ',', '<'), ('Period', '.', '>'),
                                 ('Slash', '/', '?'), ('Backquote', '`', '~')):
        table[plain] = (code, False)
        table[shifted] = (code, True)
    table[' '] = ('Space', False)
    return table


US_LAYOUT = _us_layout()
NAMED_KEYS = {
    'enter': 'Enter', 'tab': 'Tab', 'backspace': 'Backspace', 'escape': 'Escape', 'delete': 'Delete',
    'insert': 'Insert', 'home': 'Home', 'end': 'End', 'pageup': 'PageUp', 'pagedown': 'PageDown',
    'up': 'ArrowUp', 'down': 'ArrowDown', 'left': 'ArrowLeft', 'right': 'ArrowRight', 'space': 'Space',
    **{f'f{n}': f'F{n}' for n in range(1, 12)},
}
MODIFIERS = {'ctrl': 'ControlLeft', 'shift': 'ShiftLeft', 'alt': 'AltLeft'}


def key_codes(key, character=None):
    """The KeyboardEvent.code chord for one terminal key, modifiers first; None when unmapped."""
    *mods, base = key.split('+')
    if any(m not in MODIFIERS for m in mods):
        return None
    chord = [MODIFIERS[m] for m in mods]
    if base in NAMED_KEYS:
        code = NAMED_KEYS[base]
    elif len(base) == 1 and base.lower() in US_LAYOUT and mods:
        code = US_LAYOUT[base.lower()][0]     # ctrl+a: the terminal reports the letter, not the character
    elif character and len(character) == 1 and character in US_LAYOUT:
        code, shifted = US_LAYOUT[character]
        if shifted and 'ShiftLeft' not in chord:
            chord.append('ShiftLeft')
    else:
        return None
    return chord + [code]


def make_break(chord):
    """Every make in order, then every break in reverse: the terminal never reports a key-up."""
    return [dict(type='key', code=c, down=True) for c in chord] + \
           [dict(type='key', code=c, down=False) for c in reversed(chord)]


# --- widgets ----------------------------------------------------------------

class ConfirmScreen(ModalScreen[bool]):
    """Second confirmation of a physical action: shows the daemon's exact subject text."""

    DEFAULT_CSS = """
    ConfirmScreen { align: center middle; }
    ConfirmScreen > Vertical { width: 80%; height: auto; border: thick $warning; padding: 1 2; background: $panel; }
    ConfirmScreen Horizontal { height: auto; margin-top: 1; }
    """
    BINDINGS = [Binding('escape', 'cancel', 'Cancel')]

    def __init__(self, subject):
        super().__init__()
        self.subject = subject

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label('Confirm this physical action:')
            yield Static(Text(self.subject), id='subject')
            with Horizontal():
                yield Button('Confirm', id='confirm', variant='warning')
                yield Button('Cancel', id='cancel')

    @on(Button.Pressed)
    def pressed(self, event):
        self.dismiss(event.button.id == 'confirm')

    def action_cancel(self):
        self.dismiss(False)


class ScreenView(Static, can_focus=True):
    """The board's screen; while keyboard mode is on it takes every key and sends it to the board."""

    def __init__(self, pane, **kwargs):
        super().__init__(Text('No screen readback yet.'), **kwargs)
        self.pane = pane

    async def on_key(self, event):
        if not self.pane.keyboard and self.pane.keyboard_waiting != 'start':
            return
        event.stop()
        event.prevent_default()
        if event.key == KEYBOARD_EXIT:
            await self.pane.request_keyboard(False)
            return
        if not self.pane.keyboard:
            return  # Start is pending: neither board input nor app shortcuts run.
        chord = key_codes(event.key, event.character)
        if chord is None:
            self.pane.say(f'unmapped key {event.key!r}; not sent')
            return
        await self.pane.send_keys(chord)

    async def on_blur(self):
        if not self.pane.is_attached:
            return
        if self.pane.keyboard_waiting == 'start':
            await self.pane.request_keyboard(False)
        elif self.pane.keyboard:
            await self.pane.send(dict(type='keyboard', action='release',
                                      session=self.pane.keyboard_session))


def _state(part):
    if not part:
        return 'unknown', 'not probed yet'
    return part.get('state', 'unknown'), part.get('reason', '')


STATE_STYLE = {'present': 'green', 'match': 'green', 'attached': 'green', 'busy': 'yellow',
               'absent': 'red', 'mismatch': 'red', 'error': 'red'}


class CatalogPane(Vertical):
    """Immutable catalog selections and confirmed actions; the daemon owns all device work."""

    DEFAULT_CSS = """
    CatalogPane { height: auto; }
    CatalogPane .actions { height: auto; }
    CatalogPane Select { width: 1fr; }
    CatalogPane Static { height: auto; }
    """

    def __init__(self, board):
        super().__init__(id='catalog')
        self.board = board
        self.entries = {'image': {}, 'program': {}}
        self.available = False
        self.pending = False
        self.loader = {}
        self.catalog_state = None
        self._catalog_live = False

    def on_mount(self):
        self._catalog_live = True

    def on_prune(self):
        # Textual dispatches Prune before closing children; Unmount is too late.
        self._catalog_live = False

    @property
    def catalog_live(self):
        # App shutdown stops its message pump before it starts pruning children.
        return self._catalog_live and self.is_attached and self.app.is_running

    def compose(self) -> ComposeResult:
        yield Static('Loading catalog…', id='catalog-message', markup=False)
        with Horizontal(classes='actions'):
            yield Select([], prompt='Select an image', id='image-choice')
            yield Button('Program…', id='program-image', disabled=True)
        yield Static(id='image-reasons', markup=False)
        with Horizontal(classes='actions'):
            yield Select([], prompt='Select a program', id='program-choice')
            yield Button('Load…', id='load-program', disabled=True)
            yield Button('Refresh catalog', id='catalog-refresh')
        yield Static(id='program-reasons', markup=False)
        yield Static(id='loader-status', markup=False)

    def say(self, message):
        self.query_one('#catalog-message', Static).update(Text(message))

    def update_board(self, view):
        if not self.catalog_live:
            return
        self.loader = view.get('loader') or {}
        progress = self.loader.get('progress') or {}
        parts = [f"CPU: {self.loader.get('cpu', 'unknown')}"]
        for key in ('project', 'image', 'program', 'busy'):
            if self.loader.get(key):
                parts.append(f'{key}: {self.loader[key]}')
        if progress:
            parts.append(f"{progress.get('action', '')}: {progress.get('phase', '')}")
            if progress.get('segment') is not None:
                parts.append(f"segment: {progress['segment']}")
            if progress.get('current') is not None:
                current = str(progress['current'])
                if progress.get('total') is not None:
                    current += f" / {progress['total']}"
                parts.append(current)
        error = self.loader.get('error')
        if error:
            parts.append(f"{error.get('category', 'error')}: {error.get('error', '')}")
        self.query_one('#loader-status', Static).update(Text(' · '.join(parts)))
        self.update_choices()
        # Progress pushes do not restart requests. Eligibility can change at transitions.
        state = (bool(view.get('attached')), repr(view.get('status')),
                 *(self.loader.get(k) for k in ('project', 'image', 'program', 'busy')), repr(error))
        if state != self.catalog_state:
            self.catalog_state = state
            self.reload()

    @on(Select.Changed, '#image-choice')
    @on(Select.Changed, '#program-choice')
    def update_choices(self):
        if not self.catalog_live:
            return
        for kind, button in (('image', 'program-image'), ('program', 'load-program')):
            value = self.query_one(f'#{kind}-choice', Select).value
            entry = self.entries[kind].get(value)
            reasons = '; '.join(str(r['reason']) for r in entry.get('reasons', [])) if entry else ''
            if entry and not entry['eligible'] and not reasons:
                reasons = 'Not eligible.'
            self.query_one(f'#{kind}-reasons', Static).update(Text(reasons))
            self.query_one(f'#{button}', Button).disabled = (
                not self.available or not entry or not entry['eligible']
                or self.pending or bool(self.loader.get('busy')))

    @on(Button.Pressed, '#catalog-refresh')
    @work(exclusive=True, group='catalog-read')
    async def reload(self):
        if not self.catalog_live:
            return
        cancelled = False
        try:
            catalog = await self.board.link.request('GET', f'/api/boards/{self.board.board_id}/catalog')
            if not self.catalog_live:
                return
            if catalog['board'] != self.board.board_id:
                raise BenchError('Catalog belongs to another board.')
            for kind, plural in (('image', 'images'), ('program', 'programs')):
                choices = {entry['id']: entry for entry in catalog[plural]}
                select = self.query_one(f'#{kind}-choice', Select)
                previous = select.value
                self.entries[kind] = choices
                select.set_options([(f"{e['project']}: {e['label']}", e['id']) for e in choices.values()])
                # A replacement is never selected implicitly, even when its label matches.
                select.value = previous if previous in choices else Select.BLANK
            self.available = True
            self.say('Select an image or program.' if any(self.entries.values()) else 'Catalog is empty.')
        except asyncio.CancelledError:
            cancelled = True
            raise
        except BenchError as exc:
            if not self.catalog_live:
                return
            self.available = False
            if isinstance(exc, SessionEnded):
                self.board.failed(exc)
            else:
                self.say(f'Catalog unavailable: {exc}')
        finally:
            # Teardown cancels requests after children may already be removed.
            if not cancelled and self.catalog_live:
                self.update_choices()

    @on(Button.Pressed, '#program-image')
    def program(self):
        self.execute('program', 'image')

    @on(Button.Pressed, '#load-program')
    def load(self):
        self.execute('load', 'program')

    @work(group='catalog-action')
    async def execute(self, action, kind):
        if not self.catalog_live or self.pending:
            return
        selected = self.query_one(f'#{kind}-choice', Select).value
        entry = self.entries[kind].get(selected)
        if not self.available or not entry or not entry['eligible'] or self.loader.get('busy'):
            return
        # Capture the ID before confirmation; later UI/catalog changes cannot redirect it.
        body = {kind: selected}
        self.pending = True
        self.update_choices()
        self.say('')
        cancelled = False
        try:
            request = await self.board.link.confirm(self.board.board_id, action, body)
            if not self.catalog_live:
                return
            if not await self.app.push_screen_wait(ConfirmScreen(request['subject'])):
                return
            if not self.catalog_live:
                return
            result = await self.board.link.act(self.board.board_id, action, dict(body, token=request['token']))
            if self.catalog_live:
                self.board.render_board(result)
        except asyncio.CancelledError:
            cancelled = True
            raise
        except BenchError as exc:
            if not self.catalog_live:
                return
            if isinstance(exc, SessionEnded):
                self.board.failed(exc)
            else:
                self.board.say(f'{action}: {exc}. Not retried; refreshing board state.')
                await self.board.send(dict(type='refresh'))
        finally:
            self.pending = False
            if not cancelled and self.catalog_live:
                self.update_choices()
                self.reload()


class BoardPane(VerticalScroll):
    """One board tab: status, attach and detach, catalog, keyboard mode and the screen."""

    DEFAULT_CSS = """
    BoardPane .actions { height: auto; }
    BoardPane .actions Button { margin-right: 1; }
    BoardPane #message { color: $error; height: auto; }
    BoardPane ScreenView { border: round $accent; width: auto; height: auto; min-width: 40; }
    BoardPane ScreenView:focus { border: round $success; }
    BoardPane .stub { color: $text-muted; }
    """

    def __init__(self, link, view, gui_url, **kwargs):
        super().__init__(**kwargs)
        self.link = link
        self.view = view
        self.board_id = view['board']['id']
        self.gui_url = gui_url
        self.keyboard = False
        self.keyboard_requested = False
        self.keyboard_waiting = None
        self.keyboard_session = None
        self.screen_enabled = True
        self.ws = None
        self.renderers = {'board': self.render_board, 'screen': self.render_screen, 'error': self.render_error,
                          'screen-invalidated': self.invalidate_screen, 'keyboard': self.render_keyboard}

    def compose(self) -> ComposeResult:
        yield Static(id='title')
        yield Static(id='status')
        with Horizontal(classes='actions'):
            yield Button('Attach…', id='attach')
            yield Button('Detach', id='detach')
            yield Button('Refresh', id='refresh')
            yield Button('Keyboard', id='keyboard')
        yield Static(id='message')
        yield CatalogPane(self)
        yield Static(id='projects')
        with Horizontal(classes='actions'):
            yield Button('Screen readback', id='screen-toggle', variant='success')
            yield Button('Refresh screen', id='screen-refresh')
        yield ScreenView(self, id='screen')

    def on_mount(self):
        self.render_board(self.view)
        self.listen()

    def say(self, text):
        self.query_one('#message', Static).update(Text(text))

    # Messages from the daemon -------------------------------------------------

    def handle(self, message):
        if not isinstance(message, dict):
            return
        renderer = self.renderers.get(message.get('type'))
        if renderer:
            renderer(message)
        elif self.board_id == self.app.state['boards'][0]['board']['id']:
            # The queue is broadcast on every board socket. Consume it only once.
            self.app.query_one(QueuePane).handle(message)

    def render_board(self, view):
        was_attached = self.view.get('attached')
        self.view = view
        board, status, attached = view['board'], view.get('status') or {}, view.get('attached')
        self.query_one('#title', Static).update(
            Text(f'{board["name"]} — {board["device"]}, IDCODE {board["idcode"]}', style='bold'))
        table = Table(show_header=False, box=None, padding=(0, 1))
        rows = [('Bench', ('attached', 'this bench owns the board') if attached
                 else ('detached', 'attach to take the cable, UART and camera'))]
        rows += [(label, _state(status.get(key))) for label, key in
                 (('Cable', 'cable'), ('IDCODE', 'idcode'), ('UART', 'uart'), ('Camera', 'camera'))]
        for label, (state, reason) in rows:
            table.add_row(Text(label, style='bold'), Text(state, style=STATE_STYLE.get(state, 'dim')), Text(reason))
        self.query_one('#status', Static).update(table)
        projects = Table(title='Projects', show_header=False, box=None, padding=(0, 1), title_justify='left')
        for project in view.get('projects', []):
            projects.add_row(Text(project['id'], style='bold'),
                             Text('adopted' if project['adopted'] else 'not adopted',
                                  style='green' if project['adopted'] else 'dim'),
                             Text(project['name']))
        self.query_one('#projects', Static).update(projects)
        self.query_one('#attach', Button).disabled = bool(attached) or not status.get('ready')
        self.query_one('#detach', Button).disabled = not attached
        self.query_one(CatalogPane).update_board(view)
        if was_attached and not attached:
            self.invalidate_screen(dict(reason='detach'))
        elif attached and not was_attached and self.screen_enabled:
            self.subscribe_screen()

    def render_screen(self, message):
        self.query_one('#screen', ScreenView).update(screen_text(message, self.gui_url))

    def invalidate_screen(self, message):
        reason = str(message.get('reason', 'unavailable'))
        self.query_one('#screen', ScreenView).update(Text(f'Screen unavailable: {reason}.'))

    def render_error(self, message):
        error = str(message.get('error', 'error'))
        if message.get('action') == 'screen':
            self.query_one('#screen', ScreenView).update(Text(f'Screen {message.get("category", "error")}: {error}'))
        elif self.keyboard or self.keyboard_waiting:
            self.clear_keyboard(f'keyboard mode off: {error}')
        else:
            self.say(error)

    # Actions -------------------------------------------------------------------

    @on(Button.Pressed, '#attach')
    def attach(self):
        self.confirmed('attach')

    @work(exclusive=True, group='action')
    async def confirmed(self, action):
        self.say('')
        try:
            request = await self.link.confirm(self.board_id, action)
            if not await self.app.push_screen_wait(ConfirmScreen(request['subject'])):
                return
            self.render_board(await self.link.act(self.board_id, action, dict(token=request['token'])))
        except BenchError as exc:
            self.failed(exc)

    @on(Button.Pressed, '#detach')
    @work(exclusive=True, group='action')
    async def detach(self):
        self.say('')
        try:
            self.render_board(await self.link.act(self.board_id, 'detach'))
        except BenchError as exc:
            self.failed(exc)

    @on(Button.Pressed, '#refresh')
    async def refresh_status(self):
        await self.send(dict(type='refresh'))

    @on(Button.Pressed, '#screen-toggle')
    async def toggle_screen(self):
        self.screen_enabled = not self.screen_enabled
        self.query_one('#screen-toggle', Button).variant = 'success' if self.screen_enabled else 'default'
        await self.send(dict(type='screen-subscribe', enabled=self.screen_enabled))
        if not self.screen_enabled:
            self.query_one('#screen', ScreenView).update(Text('Screen readback off.'))

    @work(exclusive=True, group='screen-subscription')
    async def subscribe_screen(self):
        await self.send(dict(type='screen-subscribe', enabled=self.screen_enabled))

    @on(Button.Pressed, '#screen-refresh')
    async def refresh_screen(self):
        if not await self.send(dict(type='screen-refresh')):
            self.invalidate_screen(dict(reason='connection closed'))

    @on(Button.Pressed, '#keyboard')
    async def toggle_keyboard(self):
        if self.keyboard_waiting != 'stop':
            await self.request_keyboard(not (self.keyboard or self.keyboard_requested))

    async def request_keyboard(self, on):
        if self.keyboard_waiting == 'stop' or (not on and self.keyboard_session is None):
            return
        if on:
            self.keyboard_session = secrets.token_hex(16)
        self.keyboard_requested = on
        self.keyboard_waiting = 'start' if on else 'stop'
        self.set_keyboard(False, 'Starting keyboard…' if on else 'Stopping keyboard…')
        if on:
            self.query_one('#screen', ScreenView).focus()
        if not await self.send(dict(type='keyboard', action=self.keyboard_waiting,
                                    session=self.keyboard_session)):
            self.clear_keyboard('keyboard mode off: the board socket is not connected')

    def render_keyboard(self, message):
        if self.keyboard_session is None or message.get('session') != self.keyboard_session:
            return  # Old-session errors/ACKs cannot cancel a fresh explicit start.
        error = message.get('error')
        if error:
            if message.get('active') is True:
                self.stop_failed_keyboard(self.keyboard_session)
            self.clear_keyboard(f'keyboard mode off: {error}')
        elif message.get('active') is True:
            # An in-flight start acknowledgement must not undo a local stop.
            if self.keyboard_requested and self.keyboard_waiting == 'start':
                self.keyboard_waiting = None
                self.set_keyboard(True)
        elif message.get('active') is False:
            self.clear_keyboard('keyboard mode off')

    @work(group='keyboard-cleanup')
    async def stop_failed_keyboard(self, session):
        # Retain the rejected session even if a fresh explicit start happens first.
        await self.send(dict(type='keyboard', action='stop', session=session))

    def clear_keyboard(self, note):
        self.keyboard_session = None
        self.keyboard_requested = False
        self.keyboard_waiting = None
        self.set_keyboard(False, note)

    def set_keyboard(self, on, note=None):
        self.keyboard = on
        self.query_one('#keyboard', Button).variant = 'success' if on else 'default'
        if on:
            self.query_one('#screen', ScreenView).focus()
        self.say(note if note is not None else
                 f'keyboard mode on: keys go to {self.view["board"]["name"]} as make then break; '
                 f'{KEYBOARD_EXIT.upper()} leaves' if on else '')

    async def send_keys(self, chord):
        session = self.keyboard_session
        for message in make_break(chord):
            if not self.keyboard or session is None or session != self.keyboard_session:
                return
            if not await self.send(dict(message, session=session)):
                self.clear_keyboard('keyboard mode off: the board socket is not connected')
                return

    async def send(self, message):
        if self.ws is None or self.ws.closed:
            return False
        try:
            await self.ws.send_json(message)
        except (ConnectionError, RuntimeError, ClientError):
            return False
        return True

    def failed(self, exc):
        if isinstance(exc, SessionEnded):
            self.app.exit('bench: session ended; log in again')
        else:
            self.say(str(exc))

    @work(group='socket')
    async def listen(self):
        """One WebSocket for this tab: status pushes and later message types; reconnect unless the session ended."""
        while True:
            try:
                async with self.link.websocket(self.board_id) as ws:
                    self.ws = ws
                    await self.send(dict(type='screen-subscribe', enabled=self.screen_enabled))
                    async for message in ws:
                        if message.type == WSMsgType.TEXT:
                            try:
                                self.handle(message.json())
                            except ValueError:
                                pass
                    if ws.close_code == CLOSE_SESSION_ENDED:
                        self.app.exit('bench: session ended; log in again')
                        return
            except (ClientError, OSError) as exc:
                if getattr(exc, 'status', None) == 401:
                    self.app.exit('bench: login required')
                    return
            finally:
                self.ws = None
            self.invalidate_screen(dict(reason='connection closed'))
            if self.keyboard or self.keyboard_waiting:
                self.clear_keyboard('keyboard mode off: the board socket closed')
            await asyncio.sleep(RECONNECT_SECONDS)


class QueuePane(VerticalScroll):
    """A client of the host-wide synthesis API; never starts a local tool."""

    DEFAULT_CSS = """
    QueuePane .actions { height: auto; }
    QueuePane Select, QueuePane Input { width: 1fr; }
    QueuePane #queue-message { height: auto; color: $error; }
    QueuePane #queue-log { height: auto; }
    """
    ACTIVE = {'queued', 'waiting', 'exporting', 'running', 'checking'}
    LOG_LINES = 1000

    def __init__(self, link, boards):
        super().__init__()
        self.link = link
        self.boards = boards
        self.jobs = {}
        self.logs = {}
        self.available = False

    def compose(self) -> ComposeResult:
        yield Static('Synthesis service unavailable until the daemon serves #620.', id='queue-status')
        with Horizontal(classes='actions'):
            yield Select([(v['board']['name'], v['board']['id']) for v in self.boards],
                         allow_blank=False, id='synth-board')
            projects = {p['id']: p['name'] for v in self.boards for p in v.get('projects', [])}
            yield Select([(name, pid) for pid, name in projects.items()], prompt='Project', id='synth-project')
            yield Input(placeholder='Commit SHA or ref', id='synth-commit')
            yield Button('Queue build…', id='synthesize', disabled=True)
        yield Static(id='queue-message')
        yield Static(id='queue-jobs')
        with Horizontal(classes='actions'):
            yield Select([], prompt='Select a job', id='synth-job')
            yield Button('Cancel job', id='cancel-job', disabled=True)
            yield Button('Read full log', id='read-log', disabled=True)
        yield Static('Select a job to read its log.', id='queue-log', markup=False)

    def say(self, message):
        self.query_one('#queue-message', Static).update(Text(message))

    def failed(self, exc):
        if isinstance(exc, SessionEnded):
            self.app.exit('bench: session ended; log in again')
        else:
            self.say(str(exc))

    def handle(self, message):
        if message.get('type') == 'synthesis':
            self.available = True
            previous_jobs = self.jobs
            self.jobs = {j['id']: j for j in message['jobs']}
            for job in self.jobs.values():
                if job['state'] == 'passed' and previous_jobs.get(job['id'], {}).get('state') != 'passed':
                    self.app.pane(job['board']).query_one(CatalogPane).reload()
            gate = message.get('gate') or {}
            blocked = gate.get('blocked') or []
            self.query_one('#queue-status', Static).update(Text(
                'Waiting: ' + '; '.join(blocked) if blocked else 'Host-wide synthesis queue'))
            self.query_one('#synthesize', Button).disabled = False
            table = Table('Job', 'Project / board', 'Commit', 'State', 'Reason / stages')
            for job in self.jobs.values():
                table.add_row(Text(job['id']), Text(f"{job['project']} / {job['board']}"),
                              Text(job['commit'][:12]), Text(job['state']),
                              Text(f"{job.get('reason') or ''} {job.get('stages') or ''}"))
            self.query_one('#queue-jobs', Static).update(table)
            select = self.query_one('#synth-job', Select)
            old = select.value
            select.set_options([(f"{j['id']} — {j['state']}", j['id']) for j in self.jobs.values()])
            if old in self.jobs:
                select.value = old
            self.show_log()
        elif message.get('type') == 'synthesis-log':
            job = message['job']
            lines = [] if message.get('replace') else self.logs.get(job, [])
            self.logs[job] = (lines + message['lines'])[-self.LOG_LINES:]
            self.show_log()

    @on(Select.Changed, '#synth-job')
    def show_log(self):
        job_id = self.query_one('#synth-job', Select).value
        job = self.jobs.get(job_id)
        self.query_one('#cancel-job', Button).disabled = not job or job['state'] not in self.ACTIVE
        self.query_one('#read-log', Button).disabled = not job
        lines = self.logs.get(job_id, [])
        self.query_one('#queue-log', Static).update(Text(
            '\n'.join(lines) if lines else 'No log lines yet.' if job else 'Select a job to read its log.'))

    @on(Button.Pressed, '#synthesize')
    @work(exclusive=True, group='queue-action')
    async def synthesize(self):
        project = self.query_one('#synth-project', Select).value
        commit = self.query_one('#synth-commit', Input).value.strip()
        if project is Select.BLANK or not commit:
            self.say('Select a project and enter a commit SHA or ref.')
            return
        board = self.query_one('#synth-board', Select).value
        body = dict(project=project, commit=commit)
        self.say('')
        try:
            confirmation = await self.link.confirm(board, 'synthesize', body)
            if not await self.app.push_screen_wait(ConfirmScreen(confirmation['subject'])):
                return
            # Keep the ref confirmed above. If it moved, the daemon refuses the token.
            await self.link.act(board, 'synthesize', dict(body, token=confirmation['token']))
        except BenchError as exc:
            self.failed(exc)

    @on(Button.Pressed, '#cancel-job')
    @work(exclusive=True, group='queue-action')
    async def cancel_job(self):
        job = self.query_one('#synth-job', Select).value
        if job not in self.jobs:
            return
        try:
            await self.link.request('POST', f'/api/synthesis/{job}/cancel')
            self.say('')
        except BenchError as exc:
            self.failed(exc)

    @on(Button.Pressed, '#read-log')
    @work(exclusive=True, group='queue-log')
    async def read_log(self):
        job = self.query_one('#synth-job', Select).value
        if job not in self.jobs:
            return
        try:
            text = await self.link.request('GET', f'/api/synthesis/{job}/log', plain=True)
            # Full logs are fetched on demand; keep only a bounded tail in the UI.
            self.logs[job] = text.splitlines()[-self.LOG_LINES:]
            self.show_log()
            self.say(f'Loaded log; showing at most {self.LOG_LINES} latest lines.')
        except BenchError as exc:
            self.failed(exc)


class BenchApp(App):
    TITLE = 'bench'
    # Override Textual's inherited priority Ctrl+C so keyboard mode can forward it.
    BINDINGS = [Binding('ctrl+q', 'quit', 'Quit'), Binding('ctrl+c', 'quit', 'Quit', show=False)]

    def __init__(self, link, state, gui_url):
        super().__init__()
        self.link = link
        self.state = state
        self.gui_url = gui_url

    def compose(self) -> ComposeResult:
        warnings = self.state.get('warnings') or []
        if warnings:
            yield Static(Text(' · '.join(warnings)), id='warnings')
        with TabbedContent():
            for view in self.state['boards']:
                with TabPane(view['board']['name'], id=f'tab-{view["board"]["id"]}'):
                    yield BoardPane(self.link, view, self.gui_url, id=f'board-{view["board"]["id"]}')
            with TabPane('Synthesis', id='tab-synthesis'):
                yield QueuePane(self.link, self.state['boards'])
        yield Footer()

    def pane(self, board_id):
        return self.query_one(f'#board-{board_id}', BoardPane)


# --- entry point --------------------------------------------------------------

def remote_ssl(cafile):
    context = ssl.create_default_context(cafile=str(cafile) if cafile else None)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


async def connect(reg, url=None, cafile=None, password=None):
    if url is None:
        return Link.local(reg.local_dir / registry.SOCKET_FILE), reg.allowed_origins()[0]
    if cafile is None and (reg.local_dir / registry.CERT_FILE).is_file():
        cafile = reg.local_dir / registry.CERT_FILE
    password = password if password is not None else getpass.getpass('Bench password: ')
    return await Link.remote(url, password, remote_ssl(cafile)), url


def main(reg, url=None, cafile=None):
    async def run():
        link, gui_url = await connect(reg, url, cafile)
        try:
            state = await link.state()
            app = BenchApp(link, state, gui_url)
            await app.run_async()
            return app.return_value
        finally:
            await link.close()
    try:
        message = asyncio.run(run())
    except (BenchError, registry.RegistryError, FileNotFoundError, ssl.SSLError) as exc:
        print(f'bench tui: {exc}')
        return 2
    except KeyboardInterrupt:
        return 0
    if message:
        print(message)
        return 1
    return 0
