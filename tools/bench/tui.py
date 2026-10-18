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
message type to the pane method that draws it; the catalog (#614) and the
synthesis queue (#620) panes are stubs until the daemon serves them.
"""
import asyncio
import getpass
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
from textual.widgets import Button, Footer, Label, Static, TabbedContent, TabPane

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
        except (ClientError, ValueError) as exc:
            await link.close()
            raise BenchError(f'cannot log in to {base}: {exc}') from None
        except BaseException:
            await link.close()
            raise
        return link

    async def request(self, method, path, body=None):
        try:
            async with self.session.request(method, self.base + path, json=body, headers=self.headers) as response:
                data = await response.json(content_type=None)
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

    async def confirm(self, board, action):
        return await self.request('POST', f'/api/boards/{board}/confirm', dict(action=action))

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
        if not self.pane.keyboard:
            return
        event.stop()
        event.prevent_default()
        if event.key == KEYBOARD_EXIT:
            self.pane.set_keyboard(False, 'keyboard mode off')
            return
        chord = key_codes(event.key, event.character)
        if chord is None:
            self.pane.say(f'unmapped key {event.key!r}; not sent')
            return
        await self.pane.send_keys(chord)


def _state(part):
    if not part:
        return 'unknown', 'not probed yet'
    return part.get('state', 'unknown'), part.get('reason', '')


STATE_STYLE = {'present': 'green', 'match': 'green', 'attached': 'green', 'busy': 'yellow',
               'absent': 'red', 'mismatch': 'red', 'error': 'red'}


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
        self.ws = None
        self.renderers = {'board': self.render_board, 'screen': self.render_screen, 'error': self.render_error}

    def compose(self) -> ComposeResult:
        yield Static(id='title')
        yield Static(id='status')
        with Horizontal(classes='actions'):
            yield Button('Attach…', id='attach')
            yield Button('Detach', id='detach')
            yield Button('Refresh', id='refresh')
            yield Button('Keyboard', id='keyboard')
        yield Static(id='message')
        yield Static('Image catalog and programming: not served by this daemon yet (#614).', classes='stub',
                     id='catalog')
        yield Static(id='projects')
        yield ScreenView(self, id='screen')

    def on_mount(self):
        self.render_board(self.view)
        self.listen()

    def say(self, text):
        self.query_one('#message', Static).update(Text(text))

    # Messages from the daemon -------------------------------------------------

    def handle(self, message):
        renderer = self.renderers.get(message.get('type')) if isinstance(message, dict) else None
        if renderer:
            renderer(message)

    def render_board(self, view):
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

    def render_screen(self, message):
        self.query_one('#screen', ScreenView).update(screen_text(message, self.gui_url))

    def render_error(self, message):
        error = str(message.get('error', 'error'))
        if self.keyboard:
            self.set_keyboard(False, f'keyboard mode off: {error}')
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

    @on(Button.Pressed, '#keyboard')
    def toggle_keyboard(self):
        self.set_keyboard(not self.keyboard)

    def set_keyboard(self, on, note=None):
        self.keyboard = on
        self.query_one('#keyboard', Button).variant = 'success' if on else 'default'
        if on:
            self.query_one('#screen', ScreenView).focus()
        self.say(note if note is not None else
                 f'keyboard mode on: keys go to {self.view["board"]["name"]} as make then break; '
                 f'{KEYBOARD_EXIT.upper()} leaves' if on else '')

    async def send_keys(self, chord):
        for message in make_break(chord):
            if not await self.send(message):
                self.set_keyboard(False, 'keyboard mode off: the board socket is not connected')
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
            if self.keyboard:
                self.set_keyboard(False, 'keyboard mode off: the board socket closed')
            await asyncio.sleep(RECONNECT_SECONDS)


class QueuePane(Vertical):
    """The host-wide synthesis queue and its logs; a stub until the daemon serves it."""

    def compose(self) -> ComposeResult:
        yield Static('Synthesis queue and logs: not served by this daemon yet (#620).', classes='stub')


class BenchApp(App):
    TITLE = 'bench'
    BINDINGS = [Binding('ctrl+q', 'quit', 'Quit', priority=True)]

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
                yield QueuePane()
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
