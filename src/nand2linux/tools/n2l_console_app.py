"""nand2linux console as a Textual app: dashboard styling, clickable tabs and Files actions.

Presentation layer only. The single-owner Controller, the local Workbench, the file/child
mailbox and every wire contract are the existing modules; this app polls them on a timer
and turns typed Files commands into selections with confirmation. Starts disconnected.
--smoke-test and --plan need neither a terminal nor a device; Textual is imported lazily so
the plan mode works without it.
"""
from __future__ import annotations
import argparse
import importlib.util
import json
import os
import shlex
import stat
import sys
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
if not __package__:
    __package__ = 'src.nand2linux.tools'  # bin/n2l_app also launches this file directly
from src.nand2linux.tools.n2l_console_control import LocalControl, ControlError
from src.nand2linux.tools.n2l_console_actions import install as install_control
from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools import n2l_console_setup as setup
from src.nand2linux.tools import n2l_console_relay as relay
from src.nand2linux.tools import n2l_console_pipeline as pipeline
from src.nand2linux.tools import n2l_console_quartus as quartus
from src.nand2linux.tools import n2l_monitor_build as monitor_build
from src.nand2linux.tools import n2l_build_run as build_run
from src.nand2linux.tools import n2l_console_doctor as doctor
from src.nand2linux.tools import n2l_console_script_doctor as script_doctor
from src.nand2linux.tools import n2l_files_workspace as workspace
from src.nand2linux.tools.n2l_files_store import HostStore, HostPublicationUncertain
from src.nand2linux.tools.n2l_console_tui import Controller, bridge_action, bridge_actions, visible
from src.nand2linux.tools.n2l_workbench_ui import Workbench
from src.nand2linux.tools.n2l_workbench_remote import StatAbsent

SCRIPT_ROOT = Path(__file__).resolve().parents[3]
TICK_SECONDS = 0.05
PASTE_LIMIT = 2048  # LIVE.md: bounded paste; one submission never exceeds the queue's remaining room
# TERM=linux sequences of the live contract (LIVE.md).
LIVE_SEQUENCES = {'up': b'\x1b[A', 'down': b'\x1b[B', 'right': b'\x1b[C', 'left': b'\x1b[D',
                  'home': b'\x1b[1~', 'end': b'\x1b[4~', 'pageup': b'\x1b[5~', 'pagedown': b'\x1b[6~',
                  'insert': b'\x1b[2~', 'delete': b'\x1b[3~', 'backspace': b'\x7f', 'enter': b'\r',
                  'tab': b'\t', 'escape': b'\x1b', 'space': b' ',
                  'f1': b'\x1b[[A', 'f2': b'\x1b[[B', 'f3': b'\x1b[[C', 'f4': b'\x1b[[D', 'f5': b'\x1b[[E',
                  'f6': b'\x1b[17~', 'f7': b'\x1b[18~', 'f8': b'\x1b[19~',
                  'f9': b'\x1b[20~', 'f10': b'\x1b[21~', 'f11': b'\x1b[23~', 'f12': b'\x1b[24~'}
# Keyboard mode (VGA tab): the one key the host keeps is Ctrl-], which leaves the mode.
KEYBOARD_EXIT = 'ctrl+right_square_bracket'
LIVE_RESERVED = (KEYBOARD_EXIT,)
MIRROR_COLS, MIRROR_ROWS = 80, 30           # the VGA text grid; the mirror widget adds one border cell each side
MIRROR_WIDTH, MIRROR_HEIGHT = MIRROR_COLS + 2, MIRROR_ROWS + 2
FPS_WINDOW_S = 3.0                          # measured frame rate: frames over the last few seconds


def live_bytes(key, character=None):
    """Bytes for one host key in keyboard mode, or None when nothing may be transmitted."""
    if key in LIVE_RESERVED:
        return None
    if key in LIVE_SEQUENCES:
        return LIVE_SEQUENCES[key]
    if key.startswith('ctrl+') and len(key) == 6 and 'a' <= key[5] <= 'z':
        return bytes([ord(key[5]) - 96])  # Ctrl-A..Ctrl-Z, including Ctrl-C, go to the guest
    if character and len(character) == 1 and character.isprintable():
        return character.encode('utf-8')
    return None
TAB_IDS = ('terminal', 'linux', 'build', 'vga')
SECTIONS = {'fs': '#files-table', 'host': '#host-table', 'drop': '#files-upload-data', 'elf': '#build-plan'}
OLD_TABS = {'host': 'host', 'files': 'fs'}  # legacy presentation aliases
# One key legend for the whole app; the help overlay renders it and --plan exposes it.
HELP_TEXT = (
    'KEYS AND CONTROLS',
    '',
    'Global   1 Terminal  2 Files  3 VGA  4 Build   F2 Connect  F3 Disconnect  F4 Recover  F5 View   Ctrl-S Sync   F9 Settings',
    '         Top three-line buttons: FPGA, UART, Linux, VGA, Build, pinned Control; < and > reveal Doctor, Settings, Help, Quit',
    '         Monitor = fast SoC-level check through the boot ROM, run it BEFORE loading Linux; Linux = the real flow',
    '         Doctor group: Run AI Doctor (also Ctrl-D, /doctor) writes a diagnosis bundle and starts the Doctor crewmate in a new Herdr tab;',
    '         Run Script Doctor (/doctor script) checks ownership, FPGA, SOF, Programmed, UART, Linux, shell+bridge, VGA in order,',
    '         runs software repairs itself and asks Yes / Skip / Stop before every board action (synthesize, program, load Linux, monitor, relay)',
    '         /  command box (/connect /sync /workbench ELF SHA GUEST /confirm DIGEST /doctor /doctor script /help)',
    '         :  Files command box (:list :upload :download :rm :reserve :run ...)',
    '         Ctrl-Q or Quit ends the app (Ctrl-C never quits)   F1 or ? shows this help',
    'While the command box has focus every key is text: press Esc or Tab to leave it first.',
    '',
    'Terminal Operator console: compact groups, status, tabs, log, one-line command and context footer',
    '         F6 / Screen button / Start (Start screen): hardware bridge when PING answers (no relay), else build+launch the relay = live VGA mirror',
    '         Return or Ctrl-] (outside keyboard mode) = graceful STOP / bridge release; Ctrl-C not live: cancels the host operation',
    'VGA (3)  The 80x30 mirror at 1:1 (82x32 with border; a small terminal scrolls) with path, live/stale, fps, keyboard and token status',
    '         K or a click on the mirror = KEYBOARD -> FPGA: EVERY key (Esc, Ctrl-C, Tab, arrows, F-keys) goes to Linux;',
    '         Ctrl-] is the only way out; switching tabs leaves the mode too (the mirror keeps running). No key reaches Linux outside it.',
    'Files (2) Host drop box left, FPGA Linux right. Check files on one side; checking the other side clears the first.',
    '          Copy to FPGA Inbox -> or <- Copy to Host drop box. Browse FPGA pauses VGA; leaving restores it after handback.',
    '          Open folder / Up / Preview / Refresh. Existing names require a per-file decision before replacement.',
    '          P previews one checked file; Delete requests exact reviewed deletion. S/E never compile or send from Files.',
    'Build (4) Browse demos or custom C files, Source preview, Build, then Copy to FPGA Inbox.',
    '          Run copied program requires checked Linux shell (/sync), exact command review and confirmation;',
    '          one check command, then /key sends its line + Enter. Command sent is not a program-exit result.',
    '          Build+Copy+Run chains the three steps under one confirmation and stops at the first failed phase.',
    'Modals   Esc closes; Preview: T text / H hex, arrows, PgUp/PgDn, Home/End, Q/Enter close.',
    '         Keys under a modal never reach the tabs or Linux.',
    '',
    'Nothing connects automatically; refused or failed commands are never retried or replayed.',
)
# The visible context line shows shortcuts; short labels keep the action row clickable at 100 columns.
ACTION_LABELS = {'connect': 'Connect', 'disconnect': 'Disconnect', 'recover': 'Recover', 'restart': 'View'}
GROUP_STAGES = {'fpga': ('fpga', 'sof', 'programmed', 'monitor'),
                'uart': ('uart', 'bridge'), 'linux': ('linux',), 'vga': ('screen',),
                'build': ('sdk', 'program')}
GROUP_NAV = ('fpga', 'uart', 'linux', 'vga', 'build', 'doctor', 'settings', 'help', 'quit')
GROUP_BUTTON_WIDTH = 12
GROUP_FIXED_WIDTH = 25  # five cells per bordered arrow, fifteen for pinned Control
GROUP_EXTRA = {'uart': (('Connect & sync', 'pipeline.connect'), ('Disconnect', 'pipeline.disconnect'),
                        ('Recover', 'pipeline.recover'), ('View', 'console.restart')),
               'linux': (('Sync', 'pipeline.sync'), ('Return', 'pipeline.return')),
               'vga': (('Start mirror', 'pipeline.screen'), ('Return to shell', 'pipeline.return'),
                       ('Keyboard on', 'input.enter'), ('Keyboard off', 'input.leave')),
               'build': (('Open Build tab', 'view.tab:build'),),
               'control': (('Take TUI control', 'control.take'), ('Toggle Follow', 'view.follow'),
                           ('Activity log', 'view.activity')),
               'doctor': (('Run AI Doctor', 'app.doctor'), ('Run Script Doctor', 'app.script-doctor')),
               'settings': (('Open Settings', 'view.settings'),),
               'help': (('Open Help', 'view.help'),),
               'quit': (('Quit console', 'app.quit'),)}
# Host files section: the drop box (setup.DROPBOX) is the only source; the two row actions are its whole surface.
HOST_TITLE = f'Drop box — {setup.DROPBOX}: pick a file, then Send as is or Compile and send'
COMPILE_LABEL = '[E] Compile and send'
COMPILE_NO_SDK = '[E] Compile and send — no SDK manifest (Settings)'
GUEST_DROP = '/host'    # the host-owned guest mailbox every send lands in (SPEC "Host mailbox")


def dependency_fallback():
    """One exec into the dashboard's local venv; never install anything."""
    if importlib.util.find_spec('textual') is not None:
        return
    if not os.environ.get('N2A_CONSOLE_REEXEC'):
        roots = [SCRIPT_ROOT]
        try:
            common = Path(core.subprocess.check_output(['git', '-C', str(SCRIPT_ROOT), 'rev-parse', '--path-format=absolute',
                                                       '--git-common-dir'], text=True, timeout=5).strip())
            roots.append(common.parent)
        except (OSError, ValueError, core.subprocess.SubprocessError):
            pass
        for root in dict.fromkeys(roots):
            python = root / 'workdir/dashboard/venv/bin/python'
            if python.is_file() and os.access(python, os.X_OK):
                env = dict(os.environ, N2A_CONSOLE_REEXEC='1')
                try:
                    os.execve(str(python), [str(python), str(Path(__file__).resolve()), *sys.argv[1:]], env)
                except OSError:
                    break
    raise ValueError('Console app needs Textual. Install tools/dashboard/requirements.txt in workdir/dashboard/venv, then retry.')


def plan():
    return {'mode': 'PLAN_ONLY_NO_DEVICE', 'ui': 'textual', 'style': 'tools/dashboard palette',
            'connect': 'explicit Connect button or /connect; never automatic',
            'tabs': ['Terminal (operator console)', 'Files (Host and FPGA side by side)',
                     'VGA (80x30 live mirror and keyboard)', 'Build (local C to ELF)'],
            'groups': ['< previous', 'FPGA', 'UART', 'Linux', 'VGA', 'Build', 'Doctor', 'Settings', 'Help', 'Quit', 'Control', '> next'],
            'footer_actions': ['F2 Connect', 'F3 Disconnect', 'F4 Recover', 'F5 View', 'Sync (Ctrl-S; connected, idle, non-live, healthy only)', 'Doctor (Ctrl-D, /doctor; always enabled: bundle + Herdr crewmate, no device I/O)', 'Script Doctor (/doctor script; in-TUI checklist, board actions asked Yes / Skip / Stop)', 'Quit'],
            'context_shortcuts': ['F2 Connect', 'F3 Disconnect', 'F4 Recover', 'F5 View', 'Ctrl-S Sync', 'Ctrl-D Doctor', 'Ctrl-Q Quit'],
            'keys': {'1-4': 'Terminal, Files, VGA, Build tabs', '/': 'focus command box with /', ':': 'focus command box with :',
                     'Enter on a file row': 'toggle its checkbox and clear the other pane selection',
                     'Ctrl-]': 'STOP relay / release bridge (outside keyboard mode); leave keyboard mode (inside it)',
                     'VGA': 'K or click the mirror = keyboard mode (every key to Linux, Ctrl-] leaves); Start = Start screen; Return = STOP',
                     'F7 F8 F11 F12': 'FPGA, SOF, Programmed and Monitor chip dialogs (Enter = the one action)',
                     'Files': 'Host drop box left, readable FPGA Linux right; Copy to FPGA Inbox or Copy to Host drop box',
                     'Build': 'Choose repository/custom C source, Build, explicit Copy to FPGA Inbox, then confirmed /key Run from checked Linux shell'},
            'preview': 'local modal (T text / H hex, arrows, Esc/Q/Enter close); the Workbench owns the bounded read',
            'files_actions': ['Browse FPGA', 'Open folder', 'Up', 'Check', 'Copy to FPGA', 'Copy to Host',
                              'Preview', 'Delete', 'Cancel copy'],
            'confirmations': ['Collision decisions', 'Delete', 'Run', 'Return to shell'],
            'help': 'F1, ? or the Help button opens a local key legend modal (Esc/Enter/Q/F1/?/Close dismiss); F1 and ? are Linux keys in keyboard mode on the VGA tab; no device I/O',
            'setup': 'one prefilled form first on every launch and as Settings (F9): transport, port, python.exe (prefilled by an existence check), HOST dir, SDK, advanced; Connect & sync = explicit /connect then one /sync; nothing runs before that',
            'live_keys': 'VGA tab keyboard mode only (K or click on the mirror; Ctrl-] leaves; a tab switch leaves): every key becomes TERM=linux bytes queued through Controls.put (the bridge session translates them to Set-2 scancodes); bounded paste 2048 B; no key reaches Linux outside the mode',
            'core': core.plan()}


def build_app(controller, workbench, show_setup=False):
    """Textual classes are defined here so plan/smoke never import Textual eagerly."""
    from textual.app import App, ComposeResult, ScreenStackError
    from textual.binding import Binding
    from textual.containers import Horizontal, Vertical, VerticalScroll
    from textual.css.query import NoMatches
    from textual.events import Paste
    from textual.filter import Monochrome
    from textual.screen import ModalScreen
    from textual.widgets import Button, Collapsible, DataTable, Input, ProgressBar, RadioButton, RadioSet, RichLog, Static, TabbedContent, TabPane

    class ConfirmScreen(ModalScreen):
        BINDINGS = [('escape', 'cancel', 'Cancel'), ('q', 'cancel', 'Cancel')]

        def action_cancel(self):
            try:
                self.app.control.invoke('app.reject-confirmation', {'token': self.control_token})
            except ControlError as exc:
                self.app.note_error(str(exc))

        def __init__(self, title, detail, on_confirm, confirm_label='Confirm', cancel_label='Cancel'):
            super().__init__()
            self.title_text, self.detail, self.on_confirm = title, detail, on_confirm
            self.confirm_label, self.cancel_label = confirm_label, cancel_label

        def compose(self) -> ComposeResult:
            with Vertical(id='confirm'):
                yield Static(self.title_text, markup=False)
                with VerticalScroll(id='confirm-scroll'):
                    yield Static(self.detail, classes='muted', markup=False)
                yield Static('Q or Esc to cancel', classes='modal-exit-hint', markup=False)
                with Horizontal():
                    yield Button(self.confirm_label, id='confirm-yes', variant='primary')
                    yield Button(self.cancel_label, id='confirm-no')

        def on_button_pressed(self, event):
            event.stop()
            if event.button.id == 'confirm-yes':
                self.on_confirm()
            else:
                self.action_cancel()

    class ConflictScreen(ModalScreen):
        """One bounded batch review with a decision for each existing target."""

        BINDINGS = [('escape', 'cancel', 'Cancel')]

        def __init__(self, collisions, on_confirm):
            self.collisions = tuple(collisions)
            self.decisions = None
            self.title_text = 'Review existing destination names'
            self.detail = '\n'.join(f"{c['source']} → {c['target']} (existing {c['kind']})" for c in collisions)
            self.on_confirm = on_confirm
            self.confirm_label = 'Copy with these choices'
            self.cancel_label = 'Cancel copy'
            super().__init__()

        def action_cancel(self):
            try:
                self.app.control.invoke('app.reject-confirmation', {'token': self.control_token})
                self.app.cancel_copy()
            except ControlError as exc:
                self.app.note_error(str(exc))

        def compose(self) -> ComposeResult:
            with Vertical(id='confirm'):
                yield Static(self.title_text, markup=False)
                with VerticalScroll(id='conflicts-scroll'):
                    for index, entry in enumerate(self.collisions):
                        yield Static(f"{entry['source']} → {entry['target']} · {entry['kind']} exists", markup=False)
                        choices = ['Choose', 'Skip', 'Rename'] + (['Replace'] if entry['kind'] == 'file' else [])
                        yield RadioSet(*(RadioButton(label, id=f'collision-{index}-{label.lower()}')
                                         for label in choices), id=f'collision-{index}')
                        yield Input(placeholder='New destination basename if Rename', id=f'collision-name-{index}')
                yield Static('', id='conflict-error', classes='error', markup=False)
                yield Static('Esc to cancel', classes='modal-exit-hint', markup=False)
                with Horizontal():
                    yield Button(self.confirm_label, id='confirm-yes', variant='primary')
                    yield Button(self.cancel_label, id='confirm-no')

        def on_button_pressed(self, event):
            event.stop()
            if event.button.id != 'confirm-yes':
                self.action_cancel(); return
            decisions = {}
            try:
                for index, entry in enumerate(self.collisions):
                    pressed = self.query_one(f'#collision-{index}', RadioSet).pressed_button
                    if pressed is None:
                        raise workspace.WorkspaceError('Choose an action for every existing name')
                    choice = pressed.id.rsplit('-', 1)[-1]
                    if choice == 'choose':
                        raise workspace.WorkspaceError('Choose an action for every existing name')
                    name = self.query_one(f'#collision-name-{index}', Input).value.strip() if choice == 'rename' else None
                    if choice == 'rename': workspace.component(name)
                    decisions[entry['source']] = (choice, name)
                self.decisions = decisions
            except (OSError, ValueError) as exc:
                self.query_one('#conflict-error', Static).update(str(exc)); return
            self.on_confirm()

    class ManifestConfirmScreen(ModalScreen):
        """Scrollable exact path review for a bounded recursive deletion."""

        BINDINGS = [('escape', 'cancel', 'Cancel'), ('q', 'cancel', 'Cancel')]

        def __init__(self, title, paths, on_confirm):
            self.title_text = title
            self.paths = tuple(paths)
            self.detail = f"{len(paths)} exact path(s):\n" + '\n'.join(paths)
            self.on_confirm = on_confirm
            super().__init__()

        def action_cancel(self):
            try:
                self.app.control.invoke('app.reject-confirmation', {'token': self.control_token})
                self.app.cancel_delete()
            except ControlError as exc:
                self.app.note_error(str(exc))

        def compose(self) -> ComposeResult:
            with Vertical(id='confirm'):
                yield Static(self.title_text, markup=False)
                with VerticalScroll(id='conflicts-scroll'):
                    yield Static(self.detail, markup=False)
                yield Static('Q or Esc to cancel', classes='modal-exit-hint', markup=False)
                with Horizontal():
                    yield Button('Delete these paths', id='confirm-yes', variant='error')
                    yield Button('Cancel', id='confirm-no')

        def on_button_pressed(self, event):
            event.stop()
            if event.button.id == 'confirm-yes':
                self.on_confirm()
            else:
                self.action_cancel()

    class HelpScreen(ModalScreen):
        """Local key legend. Purely presentational: no controller or workbench call, and while it
        is open no key reaches the tabs, the command box or the Linux child (App bindings are
        suppressed under a modal; only this screen's bindings apply)."""
        BINDINGS = [('escape', 'dismiss', 'Close'), ('enter', 'dismiss', 'Close'), ('q', 'dismiss', 'Close'),
                    ('f1', 'dismiss', 'Close'), ('question_mark', 'dismiss', 'Close')]

        def compose(self) -> ComposeResult:
            with Vertical(id='help'):
                with VerticalScroll(id='help-scroll'):
                    yield Static('\n'.join(HELP_TEXT), id='help-body', markup=False)
                yield Static('Q or Esc to close', classes='modal-exit-hint', markup=False)
                yield Button('Close (Q)', id='help-close', variant='primary')

        def on_button_pressed(self, event):
            event.stop()
            self.app.control.invoke('view.close', {})

    class ScriptDoctorScreen(ModalScreen):
        """The Script Doctor checklist. Close only hides it (the run continues); Stop ends the run."""
        BINDINGS = [('escape', 'dismiss', 'Close'), ('q', 'dismiss', 'Close')]

        def compose(self) -> ComposeResult:
            with Vertical(id='confirm'):
                yield Static('SCRIPT DOCTOR', id='script-title', markup=False)
                with VerticalScroll(id='confirm-scroll'):
                    yield Static('', id='script-checklist', markup=False)
                yield Static('Q or Esc to close (the run continues)', classes='modal-exit-hint', markup=False)
                with Horizontal():
                    yield Button('Stop run', id='script-stop', variant='error')
                    yield Button('Close', id='script-close')

        def on_mount(self):
            self._timer = self.set_interval(0.2, self.repaint)
            self.repaint()

        def on_unmount(self):
            self._timer.stop()

        def repaint(self):
            state = self.app._script
            if state is None:
                return
            run = state['run']
            self.query_one('#script-title', Static).update('SCRIPT DOCTOR · ' + script_doctor.outcome_text(run.outcome))
            self.query_one('#script-checklist', Static).update(
                '\n'.join(script_doctor.checklist(run) + ([f"\nBundle {state['paths']['dir']}"] if state.get('paths') else [])))
            self.query_one('#script-stop', Button).disabled = run.done

        def on_button_pressed(self, event):
            event.stop()
            if event.button.id == 'script-stop':
                self.app.stop_script_doctor()
            else:
                self.app.control.invoke('view.close', {})

    class DoctorQuestionScreen(ModalScreen):
        """One Script Doctor board question: Yes runs the action, Skip records the stage skipped, Stop ends the run.
        Esc is Stop, so nothing reaches the board without the explicit Yes."""
        BINDINGS = [('escape', 'answer("stop")', 'Stop')]

        def __init__(self, question, on_answer):
            super().__init__()
            self.question, self.on_answer, self.answered = question, on_answer, False

        def compose(self) -> ComposeResult:
            q = self.question
            with Vertical(id='confirm'):
                yield Static(f"Script Doctor · {q['stage']}: board action", markup=False)
                with VerticalScroll(id='confirm-scroll'):
                    yield Static(f"Observed: {q['observed']}\n\nRun: {q['label']}?\n\n"
                                 'Yes runs it now (its own confirmation is this answer). Skip records the stage as '
                                 'skipped. Stop ends the run; nothing further runs.', classes='muted', markup=False)
                yield Static('Esc = Stop', classes='modal-exit-hint', markup=False)
                with Horizontal():
                    yield Button('Yes', id='doctor-yes', variant='primary')
                    yield Button('Skip', id='doctor-skip')
                    yield Button('Stop', id='doctor-stop', variant='error')

        def action_answer(self, choice):
            if self.answered:
                return
            self.answered = True
            self.dismiss()
            self.on_answer(choice)

        def on_button_pressed(self, event):
            event.stop()
            self.action_answer(event.button.id.removeprefix('doctor-'))

    class GroupScreen(ModalScreen):
        """The compact header is a view; only a selected existing action executes."""
        BINDINGS = [('escape', 'dismiss', 'Close'), ('q', 'dismiss', 'Close')]

        def __init__(self, group):
            super().__init__()
            self.group = group

        def compose(self) -> ComposeResult:
            with Vertical(id='group-menu'):
                yield Static(self.group.upper(), id='group-title', markup=False)
                if self.group == 'control':
                    yield Static('', id='group-control-info', markup=False)
                with VerticalScroll(id='group-scroll'):
                    for key in GROUP_STAGES.get(self.group, ()):
                        with Horizontal(classes='group-stage-row'):
                            yield Button(pipeline.LABELS[key], id=f'menu-stage-{key}')
                            yield Button('Action', id=f'menu-action-{key}')
                    for index, (label, _) in enumerate(GROUP_EXTRA.get(self.group, ())):
                        yield Button(label, id=f'menu-extra-{index}', classes='group-extra')
                    if self.group == 'vga':
                        yield Static('', id='group-vga-detail', markup=False)
                    yield Static('', id='group-error', markup=False)
                yield Button('Close (Q)', id='group-close')

        def on_mount(self):
            self._timer = self.set_interval(0.2, self.repaint)
            self.repaint()

        def on_unmount(self):
            self._timer.stop()

        def repaint(self):
            app = self.app
            from src.nand2linux.tools.n2l_console_actions import availability
            if self.group == 'control':
                self.query_one('#group-title', Static).update(
                    'CONTROL · ' + app.control.source(app.control.owner).upper())
                self.query_one('#group-control-info', Static).update(
                    f"{app.control.label(app.control.owner)} · last activity {app.control.last_activity or 'none'}")
            if self.group == 'vga':
                self.query_one('#group-vga-detail', Static).update(
                    str(app.q('#vga-status', Static).renderable))
            chips = {chip['key']: chip for chip in app.chips}
            for key in GROUP_STAGES.get(self.group, ()):
                chip = chips.get(key)
                if chip is None:
                    continue
                status = self.query_one(f'#menu-stage-{key}', Button)
                status.label = f"{chip['glyph']} {chip['label']} · {chip['state']}"
                status.tooltip = chip['detail']
                action = self.query_one(f'#menu-action-{key}', Button)
                name = ('console.command.bridge-probe' if chip.get('action') == 'bridge-probe' else
                        'pipeline.' + chip['action'] if chip.get('action') else None)
                allowed, reason = app.control.available(name, 'tui') if name else (False, 'unavailable')
                action.disabled = not allowed
                why = (chip['detail'] if not name else 'Take control first' if reason == 'not_owner'
                       else availability(app.control, name)[1] or chip['detail'])
                action.label = ((chip.get('action_label') or 'Unavailable') +
                                ((' · ' + why[:32]) if action.disabled else ''))
                action.tooltip = why if action.disabled else None
            for index, (label, name) in enumerate(GROUP_EXTRA.get(self.group, ())):
                button = self.query_one(f'#menu-extra-{index}', Button)
                if name == 'control.take':
                    allowed, reason = True, ''
                elif name == 'view.follow':
                    allowed, reason = app.control.available(name, 'tui')
                    label = 'Follow: ' + app.control.follow
                elif name == 'input.enter' and app.keyboard or name == 'input.leave' and not app.keyboard:
                    allowed, reason = False, 'keyboard mode is ' + ('on' if app.keyboard else 'off')
                elif name == 'input.enter' and not app.live_routing():
                    allowed, reason = False, 'Start the mirror and a Linux program before typing'
                else:
                    actual = 'view.tab' if name == 'view.tab:build' else name
                    allowed, reason = app.control.available(actual, 'tui')
                button.label = label
                button.disabled = not allowed
                why = 'Take control first' if reason == 'not_owner' else reason
                if not allowed:
                    button.label = label + ' · ' + why[:32]
                button.tooltip = None if allowed else why
            fault = app.controller.model.status.fault
            error = '\n'.join(part for part in (
                'FAULT ' + str(fault) if fault else '',
                'ERROR ' + app.last_error if app.last_error else '') if part)[:2048]
            self.query_one('#group-error', Static).update(error)
            self.query_one('#group-error', Static).display = bool(error)

        def on_button_pressed(self, event):
            event.stop()
            bid = event.button.id or ''
            app = self.app
            audit_action = ('view.stage' if bid.startswith('menu-stage-') else
                            'unknown' if bid == 'group-close' else None)
            if bid.startswith('menu-action-'):
                chip = next((item for item in app.chips if item['key'] == bid[len('menu-action-'):]), None)
                action = chip and chip.get('action')
                audit_action = ('console.command.bridge-probe' if action == 'bridge-probe' else
                                'pipeline.' + action if action else 'unknown')
            elif bid.startswith('menu-extra-'):
                action = GROUP_EXTRA[self.group][int(bid[len('menu-extra-'):])][1]
                audit_action = 'view.tab' if action == 'view.tab:build' else action if action != 'control.take' else 'unknown'
            app.control.emit('interaction', actor='tui', source='tui',
                             action=audit_action or 'unknown', interaction=bid)
            if bid == 'group-close':
                self.dismiss(); return
            if bid.startswith('menu-stage-'):
                key = bid[len('menu-stage-'):]
                self.dismiss()
                app.open_stage(key)
                return
            if bid.startswith('menu-action-'):
                chip = next((item for item in app.chips if item['key'] == bid[len('menu-action-'):]), None)
                name = chip and chip.get('action')
                name = 'console.command.bridge-probe' if name == 'bridge-probe' else 'pipeline.' + name if name else None
            elif bid.startswith('menu-extra-'):
                name = GROUP_EXTRA[self.group][int(bid[len('menu-extra-'):])][1]
            else:
                return
            self.dismiss()
            def invoke_selected():
                try:
                    if name == 'control.take':
                        app.control.take('tui')
                    elif name == 'view.follow':
                        app.control.invoke(name, {'mode': 'on' if app.control.follow != 'on' else 'off'})
                    elif name == 'view.tab:build':
                        app.control.invoke('view.tab', {'pane': 'build'})
                    elif name:
                        app.control.invoke(name, {})
                except ControlError as exc:
                    app.note_error(str(exc))
            app.call_after_refresh(invoke_selected)

    class SetupScreen(ModalScreen):
        """The one setup form: shown first on every launch (prefilled from the saved settings) and
        again as Settings (F9). Short label + one hint per field; Textual widgets, mouse or Tab.
        Nothing is opened, run or connected here: Connect & sync records the settings, then issues
        the ordinary explicit /connect followed by exactly one /sync."""
        BINDINGS = [('escape', 'cancel', 'Cancel')]

        def __init__(self, data, on_done, first=False, command='/connect'):
            super().__init__()
            self.data, self.on_done, self.first, self.command = dict(data), on_done, first, command

        def compose(self) -> ComposeResult:
            d = self.data
            with Vertical(id='setup'):
                yield Static('CONNECT TO THE BOARD' if self.first else 'SETTINGS', classes='setup-title', markup=False)
                with VerticalScroll(id='setup-scroll'):
                    yield Static('Nothing is opened, run or connected until you press Connect & sync.' if self.first
                                 else 'Saved for every launch; port changes apply to the next Connect.', classes='muted', markup=False)
                    yield Static('Transport', classes='label', markup=False)
                    with RadioSet(id='setup-transport'):
                        for label in setup.TRANSPORTS:
                            yield RadioButton(label, value=label == d['transport'])
                    yield Static(setup.TRANSPORTS[d['transport']], id='setup-transport-hint', classes='hint', markup=False)
                    for key, label in (('port', 'Port'), ('windows_python', 'Windows python.exe'), ('sdk_manifest', 'SDK manifest (optional)'),
                                       *((key, key.replace('_', ' ').upper()) for key in setup.JTAG_KEYS)):
                        yield Static(label, classes='label', markup=False)
                        yield Input(value=d.get(key, ''), id=f'setup-{key}')
                        yield Static(setup.HINTS[key], classes='hint', markup=False)
                    yield Collapsible(
                        # The drop box is fixed by the repository (setup.DROPBOX); shown for the record, not editable here.
                        Static('Drop box (host_directory, read-only)', classes='label', markup=False),
                        Input(value=d.get('host_directory', ''), id='setup-host_directory', disabled=True),
                        Static(setup.HINTS['host_directory'], classes='hint', markup=False),
                        Static('Linux prompt', classes='label', markup=False), Input(value=d.get('prompt', '# '), id='setup-prompt'),
                        Static(setup.HINTS['prompt'], classes='hint', markup=False),
                        Static('Guest helper (optional)', classes='label', markup=False), Input(value=d.get('helper', ''), id='setup-helper'),
                        Static(setup.HINTS['helper'], classes='hint', markup=False),
                        Static('Files backend', classes='label', markup=False),
                        RadioSet(*[RadioButton(b, value=b == d.get('files_backend', 'mailbox')) for b in setup.FILES_BACKENDS], id='setup-files_backend'),
                        Static(setup.HINTS['files_backend'], classes='hint', markup=False),
                        Static('Relay keyboard contract', classes='label', markup=False),
                        RadioSet(*[RadioButton(c, value=c == d.get('console_input', 'legacy')) for c in setup.CONSOLE_INPUTS], id='setup-console_input'),
                        Static(setup.HINTS['console_input'], classes='hint', markup=False),
                        Static('Quartus bin directory', classes='label', markup=False), Input(value=d.get('quartus_bin', ''), id='setup-quartus_bin'),
                        Static(setup.HINTS['quartus_bin'], classes='hint', markup=False),
                        Static('WSL distribution', classes='label', markup=False), Input(value=d.get('wsl_distro', ''), id='setup-wsl_distro'),
                        Static(setup.HINTS['wsl_distro'], classes='hint', markup=False),
                        Static('Boot ROM directory (Synthesize)', classes='label', markup=False), Input(value=d.get('boot_dir', ''), id='setup-boot_dir'),
                        Static(setup.HINTS['boot_dir'], classes='hint', markup=False),
                        Static('FPGA board (Synthesize / Program)', classes='label', markup=False),
                        RadioSet(*[RadioButton(b, value=b == (d.get('board') or 'auto')) for b in setup.BOARDS], id='setup-board'),
                        Static(setup.HINTS['board'], classes='hint', markup=False),
                        Static('Linux loader profile (Monitor)', classes='label', markup=False), Input(value=d.get('loader_profile', ''), id='setup-loader_profile'),
                        Static(setup.HINTS['loader_profile'], classes='hint', markup=False),
                        Static('Loader profile SHA256', classes='label', markup=False), Input(value=d.get('loader_profile_sha256', ''), id='setup-loader_profile_sha256'),
                        Static(setup.HINTS['loader_profile_sha256'], classes='hint', markup=False),
                        Static('Loader binding root', classes='label', markup=False), Input(value=d.get('loader_binding', ''), id='setup-loader_binding'),
                        Static(setup.HINTS['loader_binding'], classes='hint', markup=False),
                        Static('Doctor crewmate harness', classes='label', markup=False),
                        RadioSet(*[RadioButton(h, value=h == d.get('doctor_harness', 'codex')) for h in setup.DOCTOR_HARNESSES], id='setup-doctor_harness'),
                        Static(setup.HINTS['doctor_harness'], classes='hint', markup=False),
                        title='Advanced (drop box, prompt, guest helper, Quartus, loader profile, Doctor)', collapsed=not (d.get('prompt', '# ') != '# ' or d.get('helper')))
                yield Static('', id='setup-error', classes='error', markup=False)
                yield Static('Esc to quit' if self.first else 'Esc to cancel', classes='modal-exit-hint', markup=False)
                with Horizontal():
                    yield Button('Connect read-only' if self.command == '/connect-passive' else 'Connect & sync',
                                 id='setup-connect', variant='primary')
                    yield Button('Open disconnected' if self.first else 'Save', id='setup-save')
                    yield Button('Quit' if self.first else 'Cancel', id='setup-cancel')

        def on_mount(self):
            self.query_one('#setup-connect', Button).focus()

        def on_radio_set_changed(self, event):
            label = str(event.pressed.label)
            self.query_one('#setup-transport-hint', Static).update(setup.TRANSPORTS.get(label, ''))

        def collect(self):
            pressed = self.query_one('#setup-transport', RadioSet).pressed_button
            data = {'transport': str(pressed.label) if pressed else ''}
            for key in ('port', 'windows_python', 'host_directory', 'sdk_manifest', 'prompt', 'helper', 'quartus_bin', 'wsl_distro', 'boot_dir',
                        *setup.LOADER_KEYS, *setup.JTAG_KEYS):
                data[key] = self.query_one(f'#setup-{key}', Input).value
            backend = self.query_one('#setup-files_backend', RadioSet).pressed_button
            data['files_backend'] = str(backend.label) if backend else 'mailbox'
            contract = self.query_one('#setup-console_input', RadioSet).pressed_button
            data['console_input'] = str(contract.label) if contract else 'legacy'
            harness = self.query_one('#setup-doctor_harness', RadioSet).pressed_button
            data['doctor_harness'] = str(harness.label) if harness else 'codex'
            board = self.query_one('#setup-board', RadioSet).pressed_button
            data['board'] = str(board.label) if board else 'auto'
            return data

        def action_cancel(self):
            self.dismiss()
            self.on_done(None, False, self.first, self.command)

        def on_input_submitted(self, event):
            """Enter inside a field keeps its text and moves to the primary button (a second Enter
            connects); the App's command-box handler must never see it."""
            event.stop()
            self.query_one('#setup-connect', Button).focus()

        def on_button_pressed(self, event):
            event.stop()
            if event.button.id == 'setup-cancel':
                self.action_cancel(); return
            try:
                data = setup.validate(self.collect())
            except ValueError as exc:
                self.query_one('#setup-error', Static).update('✗ ' + str(exc)); return
            self.dismiss()
            self.on_done(data, event.button.id == 'setup-connect', self.first, self.command)

    class StageScreen(ModalScreen):
        """One pipeline chip in detail: state, where the truth comes from and its age, the time estimate,
        a progress bar and log tail while a step runs, and exactly one action."""
        BINDINGS = [('escape', 'dismiss', 'Close'), ('q', 'dismiss', 'Close')]

        def __init__(self, key):
            super().__init__()
            self.key = key

        def compose(self) -> ComposeResult:
            with Vertical(id='stage'):
                yield Static('', id='stage-title', classes='setup-title', markup=False)
                with VerticalScroll(id='stage-scroll'):
                    yield Static('', id='stage-detail', markup=False)
                    yield Static('', id='stage-source', classes='hint', markup=False)
                    yield Static('', id='stage-estimate', classes='hint', markup=False)
                    yield ProgressBar(id='stage-progress', show_eta=False, show_percentage=False, total=None)
                    yield Static('', id='stage-log', classes='hint', markup=False)
                with Horizontal():
                    yield Button('', id='stage-action', variant='primary')
                    yield Button('Close (Q)', id='stage-close')

        def on_mount(self):
            self._timer = self.set_interval(TICK_SECONDS * 4, self.repaint)
            self.repaint()

        def on_unmount(self):
            self._timer.stop()

        def repaint(self):
            app = self.app
            c = next((x for x in app.chips if x['key'] == self.key), None)
            if c is None:
                return
            self.query_one('#stage-title', Static).update(f"{c['glyph']} {c['label']} — {c['state'].upper()}")
            self.query_one('#stage-detail', Static).update(c['detail'])
            self.query_one('#stage-source', Static).update(
                {'live': 'verified live now', 'last known': 'last known result' + (f", {c['age']}" if c['age'] else ''), '?': 'not verifiable yet'}[c['source']])
            step = app.step
            running = step is not None and not step.done and (step.name == self.key or (step.name == 'relay-build' and self.key == 'screen'))
            est = c.get('estimate')
            self.query_one('#stage-estimate', Static).update(
                (f"running {int(step.elapsed)} s" + (f" of ~{int(step.estimate)} s ({app.history.source(step.name)} estimate)" if step.estimate else '')) if running
                else (f"estimate ~{int(est)} s ({app.history.source(c['action'])} )" if est and c.get('action') else ''))
            bar = self.query_one('#stage-progress', ProgressBar)
            bar.display = running
            if running:
                fraction = step.progress()
                bar.update(total=100 if fraction is not None else None, progress=(fraction or 0) * 100)
                bar.show_percentage = fraction is not None
            self.query_one('#stage-log', Static).update('\n'.join(step.tail()) if running or (step is not None and step.done and step.name == self.key) else '')
            action = self.query_one('#stage-action', Button)
            name = ('console.command.bridge-probe' if c.get('action') == 'bridge-probe' else
                    'pipeline.' + c['action'] if c.get('action') else None)
            allowed, reason = app.control.available(name, 'tui') if name else (False, 'unavailable')
            if running:
                allowed, reason = False, 'operation running'
            from src.nand2linux.tools.n2l_console_actions import availability
            if reason == 'not_owner':
                why = 'Take control first'
            elif running:
                why = 'operation running'
            elif name:
                why = availability(app.control, name)[1] or c['detail']
            else:
                why = c['detail']
            action.label = (c.get('action_label') or 'No action') + ((' · ' + why[:32]) if not allowed else '')
            action.tooltip = why if not allowed else None
            action.disabled = not allowed

        def on_button_pressed(self, event):
            event.stop()
            if event.button.id == 'stage-action':
                c = next((x for x in self.app.chips if x['key'] == self.key), None)
                self.dismiss()
                if c and c.get('action'):
                    self.app.pipeline_action(c['action'])
            else:
                self.dismiss()

    class PreviewScreen(ModalScreen):
        """Local Preview of a HOST file or the last verified download; the Workbench owns the
        bounded read, this screen only renders `Preview.lines` and its scroll/mode state."""
        BINDINGS = [('escape', 'close', 'Close'), ('q', 'close', 'Close'), ('enter', 'close', 'Close'),
                    ('t', 'mode("text")', 'Text'), ('h', 'mode("hex")', 'Hex'),
                    ('up', 'scroll(-1)', 'Up'), ('down', 'scroll(1)', 'Down'),
                    ('pageup', 'scroll(-1000)', 'PgUp'), ('pagedown', 'scroll(1000)', 'PgDn'),
                    ('home', 'edge("top")', 'Top'), ('end', 'edge("bottom")', 'Bottom')]

        def __init__(self, workbench):
            super().__init__()
            self.workbench = workbench

        def compose(self) -> ComposeResult:
            with Vertical(id='preview'):
                yield Static('', id='preview-body', markup=False)
                yield Static('Q or Esc to close', classes='modal-exit-hint', markup=False)
                yield Button('Close (Q)', id='preview-close')

        def on_mount(self):
            self._timer = self.set_interval(TICK_SECONDS * 2, self.repaint)
            self.repaint()

        def on_unmount(self):
            self._timer.stop()

        def repaint(self):
            view = self.workbench.preview
            if view is None:
                return
            body = self.query_one('#preview-body', Static)
            height = max(6, body.content_size.height)
            width = max(24, body.content_size.width)
            self.query_one('#preview-body', Static).update('\n'.join(view.lines(height, width)))

        def on_button_pressed(self, event):
            event.stop()
            self.action_close()

        def action_close(self):
            self.app.close_preview()

        def action_mode(self, mode):
            view = self.workbench.preview
            if view is not None:
                self.app.control.invoke('view.preview', {'mode': mode, 'delta': -view.top})

        def action_scroll(self, delta):
            view = self.workbench.preview
            if view is not None:
                step = view.page if abs(delta) >= 1000 else 1
                self.app.control.invoke('view.preview', {'mode': view.mode, 'delta': step if delta > 0 else -step})

        def action_edge(self, where):
            self.app.control.invoke('view.preview-edge', {'where': where})

    class Mirror(Static):
        """The 80x30 VGA text mirror at 1:1 cell size and the only key path into Linux. Outside
        keyboard mode it is an ordinary widget (a click enters the mode; every key keeps its host
        meaning). In keyboard mode every key event stops here — App bindings, tab digits, F-keys and
        the Screen's focus keys never fire — and becomes TERM=linux bytes queued through
        `Controls.put`; the one exception, Ctrl-], leaves the mode. Losing focus (a click elsewhere,
        a tab switch) leaves the mode as well while the mirror keeps running."""
        can_focus = True

        def on_click(self, event):
            event.stop()
            self.app.enter_keyboard()

        def on_blur(self, event):
            # The documented way out besides Ctrl-]: a tab click, the Terminal button, any click
            # elsewhere or a modal takes focus, and with it the mode; the mirror keeps running.
            if self.app.keyboard:
                self.app._keyboard_blur_pending = True
            self.app.exit_keyboard()

        def on_key(self, event):
            app = self.app
            if not app.keyboard:
                return  # not in keyboard mode: keys stay ordinary shortcuts
            event.stop(); event.prevent_default()
            if event.key == KEYBOARD_EXIT:
                app.exit_keyboard()
                return
            data = live_bytes(event.key, event.character)
            if data is None:
                app.note_error(f'unsupported host key {event.key}; nothing transmitted')
                return
            app.live_put(data)

        def on_paste(self, event: Paste):
            event.stop()
            if not self.app.keyboard:
                return
            data = event.text.encode('utf-8')
            if not data:
                return
            if len(data) > PASTE_LIMIT:
                self.app.note_error(f'paste of {len(data)} bytes exceeds the {PASTE_LIMIT}-byte bound; nothing transmitted')
                return
            self.app.live_put(data)

    from .n2l_guided_build import GuidedBuild

    class ConsoleApp(GuidedBuild, App):
        TITLE = 'nand2anything • Linux console'
        CSS_PATH = 'n2l_console_app.tcss'
        BINDINGS = [Binding('f2', 'bridge("connect")', 'Connect'), Binding('f3', 'bridge("disconnect")', 'Disconnect'),
                    Binding('f4', 'bridge("recover")', 'Recover'), Binding('f5', 'bridge("restart")', 'View'),
                    Binding('ctrl+right_square_bracket', 'live_exit', 'Ctrl-] STOP relay', show=False),
                    # Textual's own priority ctrl+c would quit the app; here it is the guest's interrupt
                    # in keyboard mode and otherwise cancels the host operation, as in curses. Priority
                    # bindings run before the focused widget sees the key, so keyboard mode is checked
                    # inside the action rather than in Mirror.on_key.
                    Binding('ctrl+c', 'interrupt', 'Ctrl-C', show=False, priority=True),
                    Binding('1', 'tab("terminal")', 'Terminal'), Binding('2', 'tab("linux")', 'Files'),
                    Binding('3', 'tab("vga")', 'VGA'), Binding('4', 'tab("build")', 'Build'),
                    Binding('ctrl+s', 'sync', 'Sync'),
                    Binding('f1', 'help', 'Help'), Binding('question_mark', 'help', 'Help', show=False),
                    Binding('f9', 'settings', 'Settings'), Binding('f6', 'start_screen', 'Screen'),
                    Binding('f7', 'stage("fpga")', 'FPGA', show=False), Binding('f8', 'stage("sof")', 'SOF', show=False),
                    Binding('f11', 'stage("programmed")', 'Programmed', show=False),
                    Binding('f12', 'stage("monitor")', 'Monitor', show=False),
                    Binding('ctrl+d', 'doctor', 'Doctor'),   # every F-key is taken (F12 = Monitor); Ctrl-D is free outside keyboard mode
                    Binding('slash', 'focus_command("/")', 'Command', show=False),
                    Binding('colon', 'focus_command(":")', 'Files command', show=False),
                    Binding('ctrl+q', 'quit_app', 'Quit')]

        def __init__(self):
            super().__init__()
            # Textual 0.89.1 applies this list to every rendered line. Keep our
            # own filter so control handoffs never disturb terminal filters.
            self._cli_monochrome = Monochrome()
            self._cli_palette_active = False
            self.controller, self.workbench = controller, workbench
            controller.workbench = workbench
            self.last_error = ''
            self._host_rows = []
            self._files_rows = []
            self._files_rendered = []
            self.workspace = workspace.WorkspaceState(workbench.browser.root)
            self._copy = None
            self._build_copy_receipt = None  # SHA-matched Inbox copy, not a build, enables Run
            self._guided = None
            self._flow = None                # Build+Copy+Run composite; each phase is the ordinary step
            self._flow_phases = None         # last composite's per-phase status, kept for display
            self._keyboard_run = None        # completes only after checked input reports all bytes
            self._host_uncertain = False
            self._guest_uncertain = None
            self._delete = None
            self._preview_guest = None
            self._leave_files_pending = False
            self._mounted_ok = False
            self.keyboard = False         # KEYBOARD -> FPGA mode on the VGA tab (see Mirror)
            self._keyboard_blur_pending = False
            self.keys_sent = 0            # bytes queued to Linux this mirror session (bridge: scancode source bytes)
            self._frames = []             # (monotonic, frame_updates) samples for the measured fps
            self._mirror_seen = False     # a mirror was running on the previous tick (resets the counters)
            self._sync_pending = False    # Connect & sync: one /sync once the explicit connect has landed
            self._files_mode = None       # explicit bridge -> Files -> checked bridge handback
            self._screen = None           # Start screen state machine (see start_screen/advance_screen)
            self._monitor = None          # Monitor action state machine (see start_monitor/advance_monitor)
            self._script = None           # Script Doctor run (see run_script_doctor/advance_script_doctor)
            self._send = None             # drop-box send state machine (see host_send/host_compile/advance_send)
            self._highlight = None        # guest name to select in the FPGA table once its listing arrives
            self._focus_pending = None    # (selector, ticks) — a just-expanded section's primary widget
            self._sof, self._sof_checked, self._cable, self._idcode = None, 0.0, '', ''   # SOF scan cache (5 s), detected JTAG cable and IDCODE
            self._boot = None             # configured boot ROM directory vs the checkout (rescanned with the SOF)
            self.history = pipeline.History()
            self.step = None              # the one background StepRun (verify-sdk or a Quartus step)
            self.chips = []
            self._group_offset = 0
            self._timing = {}             # step name -> monotonic start, for remembered durations
            self._scroll_ticks = 0
            self.control = LocalControl(self, SCRIPT_ROOT)
            self._control_original = install_control(self.control)

        def show_activity(self):
            class ActivityScreen(ModalScreen):
                BINDINGS = [('escape', 'dismiss', 'Close'), ('q', 'dismiss', 'Close')]
                def compose(inner):
                    with Vertical(id='activity-window'):
                        yield Static('Activity log', id='activity-title', markup=False)
                        with VerticalScroll(id='activity-scroll'):
                            from .n2l_console_control import activity_text
                            yield Static(activity_text(self.control.events), id='activity-body', markup=False)
                        yield Static('Q or Esc to close · Scroll to browse', id='activity-hint', markup=False)
                        yield Button('Close (Q)', id='activity-close', variant='primary')

                def on_button_pressed(inner, event):
                    event.stop()
                    inner.app.control.invoke('view.close', {})
            self.push_screen(ActivityScreen())

        def push_screen(self, screen, *args, **kwargs):
            if isinstance(screen, SetupScreen):
                generation, callback = self.control.generation, screen.on_done
                def settings_result(*values):
                    if values[0] is not None and generation != self.control.generation:
                        self.note_error('Settings form expired after control changed')
                        return
                    callback(*values)
                screen.on_done = settings_result
            if isinstance(screen, (ConfirmScreen, ConflictScreen, ManifestConfirmScreen)):
                callback = screen.on_confirm
                actor = self.control.actor if self.control.actor == self.control.owner else self.control.owner
                token = self.control.add_confirmation(
                    actor, self.control.current_action or 'workflow',
                    {'title': screen.title_text, 'detail': screen.detail}, callback,
                    screen.title_text + ': ' + screen.detail, screen=screen,
                    program=self.controller.pending_program if any(st and st.get('stage') == 'plan' for st in (self._screen, self._monitor)) else None)
                screen.control_token = token
                def confirm():
                    try:
                        self.control.confirm(token, 'tui')
                    except ControlError as exc:
                        self.note_error(str(exc))
                screen.on_confirm = confirm
                if actor != 'tui':
                    self.control.activity = 'CLI awaiting confirmation: ' + screen.title_text
                    return None
            return super().push_screen(screen, *args, **kwargs)

        # ----- layout -----
        def compose(self) -> ComposeResult:
            with Horizontal(id='groups'):
                yield Button('<', id='group-left')
                with Horizontal(id='group-window'):
                    for group in GROUP_NAV:
                        yield Button(group.upper(), id=f'group-{group}')
                yield Button('Control: TUI', id='group-control')
                yield Button('>', id='group-right')
            yield Static('', id='status-line', markup=False)
            with Horizontal(id='action-progress-row'):
                yield ProgressBar(total=None, show_eta=False, show_percentage=False, id='action-progress-bar')
                yield Static('', id='action-progress-label', markup=False)
            # Existing widget IDs remain queryable by presentation tests and
            # controller projections, but reserve no human-visible rows.
            with Vertical(id='compat-header'):
                yield Static('', id='masthead', markup=False)
                with Horizontal(id='control-row'):
                    yield Button('TUI control', id='control-take')
                    yield Button('Follow: auto', id='control-follow')
                    yield Button('Activity', id='control-activity')
                    yield Static('', id='control-status', markup=False)
                with Vertical(id='status'):
                    with Horizontal(id='status-facts'):
                        yield Static('', id='st-rx', classes='pill', markup=False)
                        yield Static('', id='st-tx', classes='pill', markup=False)
                        yield Static('', id='st-sample', classes='pill', markup=False)
                    with Horizontal(id='status-alerts'):
                        yield Static('', id='st-fault', classes='pill error wide', markup=False)
                        yield Static('', id='st-error', classes='pill error wide', markup=False)
                with Horizontal(id='strip'):
                    for key in pipeline.ORDER:
                        yield Button(f"? {pipeline.LABELS[key]}", id=f'chip-{key}', classes='chip unknown')
            with TabbedContent(initial='terminal', id='tabs'):
                with TabPane('Terminal', id='terminal'):
                    # Operator console: the log takes every row the mirror used to occupy; one status
                    # pill summarizes the VGA mirror (the always-visible tab bar / key 3 reach it; no jump button).
                    with Horizontal(id='vga-row'):
                        yield Static('', id='vga-pill', classes='pill off', markup=False)
                    yield RichLog(id='transcript', markup=False, highlight=False, wrap=True)
                with TabPane('Files', id='linux'):
                    yield Static('Browse the source, check files, then copy toward the fixed destination.', classes='muted', markup=False)
                    with Horizontal(id='files-panes'):
                        with Vertical(id='host-pane'):
                            yield Static('HOST · Drop box', classes='files-heading', markup=False)
                            yield Static('', id='host-message', classes='card', markup=False)
                            with Horizontal(classes='buttons'):
                                yield Button('Open folder', id='host-open')
                                yield Button('Up', id='host-up')
                                yield Button('Preview', id='host-preview')
                                yield Button('Refresh', id='host-refresh')
                            yield DataTable(id='host-table', cursor_type='row', zebra_stripes=True)
                        with Vertical(id='fpga-pane'):
                            yield Static('FPGA · Linux files', classes='files-heading', markup=False)
                            yield Static('', id='file-status', classes='card ok', markup=False)
                            with Horizontal(classes='buttons'):
                                yield Button('Browse FPGA · pause VGA', id='files-start', variant='success', tooltip='Return Linux to its shell prompt before browsing.')
                                yield Button('Leave browse · resume VGA', id='files-finish', variant='warning')
                            with Horizontal(classes='buttons'):
                                yield Input(value='/', placeholder='FPGA directory', id='fs-path')
                                yield Button('List', id='files-refresh')
                                yield Button('Open', id='files-open')
                                yield Button('Up', id='files-up')
                            yield DataTable(id='files-table', cursor_type='row', zebra_stripes=True)
                    with Horizontal(id='files-copy-actions', classes='buttons'):
                        yield Button('← Copy to Host · drop box', id='files-copy-to-host', variant='primary')
                        yield Button('Copy to FPGA Inbox →', id='files-copy-to-fpga', variant='primary')
                        yield Button('Preview checked', id='files-preview-source')
                        yield Button('Delete checked', id='files-delete-selected', variant='error')
                        yield Button('Cancel copy', id='files-cancel', variant='warning')
                    yield Static('', id='copy-results', classes='card', markup=False)
                    yield ProgressBar(id='progress', show_eta=False)
                    # Retained command controls keep the finite CLI vocabulary;
                    # the human Files workspace never exposes the mailbox or child-run plumbing.
                    with Vertical(id='legacy-files'):
                        with Collapsible(title='legacy filesystem', id='sect-fs'):
                            yield Button('Download', id='files-download')
                            yield Button('Preview', id='files-preview')
                        with Collapsible(title='legacy host', id='sect-host'):
                            yield Button('Send', id='host-send')
                            yield Button('Compile and send', id='host-compile')
                        with Collapsible(title='legacy mailbox', id='sect-drop'):
                            yield Static('', id='child-status', markup=False)
                            yield Input(value='hello', id='files-name')
                            yield Input(value='/tmp', id='files-copydir')
                            yield Button('Put data', id='files-upload-data')
                            yield Button('Put ELF', id='files-upload')
                            yield Button('Delete mailbox', id='files-delete')
                            yield Button('Copy out', id='files-copy')
                            yield Button('Run copy', id='files-run-copy')
                            yield Button('Run reserved', id='files-run')
                        with Collapsible(title='legacy build', id='sect-elf'):
                            yield Static('Build is a separate tab', markup=False)
                with TabPane('Build', id='build'):
                    with Horizontal(classes='build-buttons'):
                        yield Button('Sources', id='build-sources')
                        yield Button('Ready to copy', id='build-ready')
                    yield Static('', id='build-directory', markup=False)
                    with Horizontal(classes='build-buttons'):
                        yield Button('Up', id='build-up')
                        yield Button('Browse…', id='build-browse')
                        yield Button('Previous', id='build-prev')
                        yield Button('Next', id='build-next')
                    yield Input(placeholder='Absolute directory path · Enter to open', id='build-path')
                    yield DataTable(id='build-browser', cursor_type='row')
                    yield Static('', id='build-browser-status', classes='muted', markup=False)
                    yield Static('', id='build-card', markup=False)
                    with Horizontal(classes='build-buttons'):
                        yield Button('Source', id='build-preview')
                        yield Button('Details', id='build-details')
                    with Horizontal(classes='build-buttons'):
                        yield Button('Build', id='build-build', variant='success')
                        yield Button('Cancel', id='build-cancel', variant='warning')
                        yield Button('Copy to FPGA Inbox', id='build-copy-to-fpga', variant='primary')
                    with Horizontal(id='build-run-controls', classes='build-buttons'):
                        yield Input(placeholder='Program arguments (optional)', id='build-arguments')
                        yield Button('Run copied program', id='build-run', variant='success')
                        yield Button('Build+Copy+Run', id='build-build-copy-run', variant='success')
                    yield ProgressBar(total=None, show_eta=False, id='build-action-progress')
                    yield Static('', id='build-progress', markup=False)
                    yield Static('', id='build-diagnostics', classes='muted', markup=False)
                    with Vertical(id='build-legacy'):
                        yield Button('Use checked .c source', id='build-select-source')
                        yield Button('Plan', id='build-plan')
                with TabPane('VGA', id='vga'):
                    with Horizontal(id='vga-head'):
                        yield Static('', id='vga-summary', markup=False)
                        yield Button('Start', id='vga-start', variant='success')     # = the Screen chip action (F6)
                        yield Button('Return', id='vga-return', variant='warning')   # stops the mirror (STOP / release)
                        yield Button('Keyboard off', id='vga-keyboard')
                        yield Button('Details', id='vga-detail')
                    with Vertical(id='vga-compat'):
                        yield Static('', id='vga-status', markup=False)
                        yield Static('KEYBOARD → FPGA · Ctrl-] leaves', id='vga-banner', markup=False)
                    with VerticalScroll(id='vga-scroll'):
                        yield Mirror('', id='mirror', markup=False)
            with Horizontal(id='actions'):
                for action, label in ACTION_LABELS.items():
                    yield Button(label, id=f'action-{action}')
                yield Button('Sync', id='action-sync', variant='primary')
                yield Button('Screen', id='action-screen', variant='success')  # Start screen: relay = live VGA mirror + typing
                yield Button('Return', id='action-return', variant='warning')  # Return to the original shell (STOP)
                yield Button('Help', id='action-help')
                yield Button('Settings', id='action-settings')
                yield Button('Doctor', id='action-doctor')      # always enabled: bundle + Herdr crewmate (Ctrl-D, /doctor)
                yield Button('Quit', id='action-quit', variant='error')
            yield Input(placeholder='/ command · : Files command', id='command')
            yield Static('', id='context-footer', markup=False)

        async def on_mount(self):
            await self.control.start()
            self.q('#host-table', DataTable).add_columns('✓', 'name', 'size', 'type')
            self.q('#files-table', DataTable).add_columns('✓', 'entry')
            self.q('#build-browser', DataTable).add_columns('Name', 'Kind', 'Bytes')
            self._validated_saved_boundary = False
            try:
                self.workbench.source_browser.page(0)
            except (OSError, ValueError) as exc:
                self.workbench.build_message = 'ERROR ' + str(exc)
            self.refresh_source_browser()
            self._timer = self.set_interval(TICK_SECONDS, self.tick)
            self._mounted_ok = True
            self.tick()
            if show_setup:
                self.push_screen(SetupScreen(self.current_settings(), self.settings_done, first=True))

        async def on_unmount(self):
            self._mounted_ok = False
            # A mount that failed before the timer existed must still unmount
            # cleanly, so its original error is the one reported.
            timer = getattr(self, '_timer', None)
            if timer is not None:
                timer.stop()
            await self.control.close()

        def on_resize(self, event):
            if self._mounted_ok and self.is_running:
                self.call_after_refresh(self.paint)

        def on_descendant_focus(self, event):
            widget = event.widget
            parent = widget.parent
            if isinstance(widget, Button) and parent is not None and (
                    parent.has_class('buttons') or parent.id == 'files-copy-actions'):
                parent.scroll_to_widget(widget, animate=False, immediate=True, force=True)

        @property
        def base(self):
            """The main screen: modal confirmations sit above it and must not break polling."""
            return self.screen_stack[0] if self.screen_stack else self.screen

        def q(self, selector, expect_type=None):
            return self.base.query_one(selector) if expect_type is None else self.base.query_one(selector, expect_type)

        def pop_screen(self):
            result = super().pop_screen()
            # CLI navigation can change App classes while a modal covers the
            # base screen. Textual does not restyle that inactive screen when
            # it resumes, and selecting the same tab cannot change the class.
            if self.screen is self.base:
                self.refresh_css(animate=False)
            return result

        # ----- polling -----
        def sync_control_palette(self):
            cli_owns = self.control.source(self.control.owner) == 'cli'
            if cli_owns == self._cli_palette_active:
                return
            if cli_owns:
                self._filters.append(self._cli_monochrome)
            else:
                self._filters.remove(self._cli_monochrome)
            self._cli_palette_active = cli_owns
            self.refresh(repaint=True)

        def tick(self):
            # Textual marks the App stopped before pruning Screen children. A queued timer
            # callback must not project controls into that partially dismantled DOM.
            if not self.is_running or not self.screen_stack:
                return
            self.sync_control_palette()
            # Continuations remain application jobs across ownership changes.
            actor = 'system'
            with self.control.context(actor, 'workflow'):
                self._tick()
            self.control.tick()
            self.advance_script_doctor()      # outside the workflow context: its repairs are ordinary TUI actions
            if self.base.query("#control-take"):
                self.paint_control_availability()
            if not self.base.query('#control-take'):
                return
            self.q('#control-take', Button).label = self.control.source(self.control.owner).upper() + ' control · Take'
            self.q('#control-follow', Button).label = 'Follow: ' + self.control.follow
            self.q('#control-status', Static).update(self.control.activity)
            active = [j for j in self.control.jobs.values() if j['state'] not in
                      ('succeeded', 'failed', 'cancelled', 'unresolved')]
            self.q('#action-progress-row').display = bool(active)
            if active:
                job = active[-1]
                progress = job['progress'] or dict(total=None, current=None, message=job['state'])
                bar = self.q('#action-progress-bar', ProgressBar)
                bar.update(total=progress['total'], progress=progress['current'] or 0)
                bar.show_percentage = progress['total'] is not None and 'payload' not in progress
                self.q('#action-progress-label', Static).update(job['action'] + ': ' + progress['message'])

        def _tick(self):
            try:
                self.controller.poll()
                self.workbench.poll()
            except (core.ConsoleError, ValueError) as exc:
                self.note_error(str(exc))
            self.chain_sync()
            self.advance_flow()
            self.advance_guided()
            self.advance_files_mode()
            self.advance_copy()
            self.advance_keyboard_run()
            self.advance_delete()
            self.advance_guest_preview()
            self.advance_screen()
            self.advance_monitor()
            self.advance_send()
            self.settle_focus()
            try:
                self.paint()
            except (NoMatches, ScreenStackError):
                return  # widget tree or screen stack already torn down (quit in progress); nothing to paint
            if self.screen is self.base:
                if self.workbench.preview is not None:
                    self.push_screen(PreviewScreen(self.workbench))
                elif self.focused is None:
                    # A button that disabled itself while its job ran dropped focus; land on the
                    # open section's primary widget so Tab/Enter/letters keep working.
                    self.focus_primary(self.q('#tabs', TabbedContent).active)
            elif isinstance(self.screen, PreviewScreen) and self.workbench.preview is None:
                self.pop_screen()

        @staticmethod
        def screen_state(model, is_live):
            """Plain words for the VGA mirror state instead of sampler internals."""
            state = model.sample_state
            if is_live and 'stale' not in state:
                return 'screen mirrored live'
            if 'helper not configured' in state or state == 'not sampled':
                return 'screen not mirrored — press Start screen'
            return state

        def refresh_sof(self, force=False, boot_dir=''):
            """Filesystem facts only (newest SOF, recorded source hashes vs the tree, the configured boot ROM
            directory's recorded input hashes vs the checkout), rescanned every 5 s."""
            now = time.monotonic()
            if force or now - self._sof_checked > 5.0:
                self._sof_checked = now
                try:
                    board = self.selected_board()
                except ValueError as exc:      # auto with no detection yet: the chip names the fix
                    board, self._sof = None, {'path': None, 'stale': None, 'detail': str(exc)}
                if board:
                    try:
                        self._sof = quartus.sof_status(board=board)
                    except (OSError, ValueError) as exc:
                        self._sof = {'path': None, 'stale': None, 'detail': 'SOF scan failed: ' + str(exc)}
                try:
                    self._boot = quartus.boot_dir_status(boot_dir)
                except OSError as exc:
                    self._boot = {'path': boot_dir, 'stale': None, 'detail': 'boot ROM directory scan failed: ' + str(exc)}

        def refresh_strip(self):
            data = self.current_settings_cached()
            self.refresh_sof(boot_dir=data.get('boot_dir') or '')
            self.chips = pipeline.evaluate(self.controller, self.workbench, self.history,
                                           sdk_manifest=data.get('sdk_manifest', ''), screen_running=self._screen is not None,
                                           step=self.step, sof=self._sof, monitor_running=self._monitor is not None, boot=self._boot)
            for c in self.chips:
                button = self.q(f"#chip-{c['key']}", Button)
                text = f"{c['glyph']} {c['label']}"
                if str(button.label) != text:
                    button.label = text
                for state in ('ok', 'bad', 'unknown', 'running'):
                    button.set_class(c['state'] == state, state)
                button.tooltip = c['detail'] + ('' if c['source'] == 'live' else f" ({c['source']}{', ' + c['age'] if c['age'] else ''})")
            self.record_transitions()
            if self.step is not None and self.step.done:
                self.finish_step()

        def current_settings_cached(self):
            now = time.monotonic()
            if not hasattr(self, '_settings_cache') or now - self._settings_cache[0] > 2.0:
                try:
                    self._settings_cache = (now, self.current_settings())
                except (ValueError, OSError):
                    self._settings_cache = (now, {})
            return self._settings_cache[1]

        def record_transitions(self):
            """Remember how long Connect and Start screen took, for the next estimate."""
            s = self.controller.model.status
            if 'connect' in self._timing and s.connection == 'connected' and s.mode == 'linux' and not self.controller.busy:
                self.history.record('connect', time.monotonic() - self._timing.pop('connect'), True, f'{s.port} linux prompt')
            elif 'connect' in self._timing and (s.health == 'faulted' or s.connection in ('closed', 'close-unknown')):
                self.history.record('connect', None, False, s.fault or s.connection); self._timing.pop('connect', None)
            if 'screen' in self._timing and self.live_session():
                self.history.record('screen', time.monotonic() - self._timing.pop('screen'), True, 'relay live')
            elif 'screen' in self._timing and self._screen is None and not self.live_session():
                self.history.record('screen', None, False, self.last_error or 'cancelled'); self._timing.pop('screen', None)

        def finish_step(self):
            step, self.step = self.step, None
            self.history.record(step.name, None if step.error else step.elapsed, not step.error, step.error or (step.result if isinstance(step.result, str) else 'ok'),
                                **(getattr(step, 'extra', None) or {}))
            if step.error:
                self.note_error(f'{step.name} failed: {step.error}' + (f' (log: {step.log_path})' if step.log_path and 'see ' not in step.error else ''))
            else:
                self.controller.model.log.append(f'{step.name}: done in {step.elapsed:.1f} s')
            if step.name in ('sof', 'programmed'):
                self.refresh_sof(force=True, boot_dir=self.current_settings_cached().get('boot_dir') or '')

        def start_step(self, name, fn):
            """One background step at a time; its log tail lives in the chip modal and in workdir/console/<name>.log."""
            if self.step is not None and not self.step.done:
                self.note_error('another step is running'); return False
            self.step = pipeline.StepRun(name, fn, self.history.estimate(name), log_path=(self.control.log_path.parent if self.control.log_path else pipeline.history_path().parent) / f'{name}.log')
            return True

        def quartus_settings(self):
            data = self.current_settings_cached()
            return (data.get('quartus_bin') or quartus.QUARTUS_BIN, data.get('wsl_distro') or 'Ubuntu',
                    data.get('boot_dir') or '')          # blank: Synthesize builds a fresh boot ROM directory

        def selected_board(self):
            """The effective board (N2L_BOARD, else the Settings choice, else the detected device);
            ValueError names what to do when it is unknown."""
            return quartus.resolve_board(self.current_settings_cached().get('board') or 'auto', self.detected_idcode())

        def detected_idcode(self):
            """The device's IDCODE from the last successful detection: this run's, or the stored one.
            A detection started in this run invalidates both (None) until it succeeds."""
            if self._idcode is None:
                return ''
            if self._idcode:
                return self._idcode
            last = self.history.last('fpga')
            return last.get('idcode', '') if last and last['ok'] else ''

        def detected_cable(self):
            """The cable of the last successful detection: this run's, or the one stored with the last result."""
            if self._cable is None:
                return ''
            if self._cable:
                return self._cable
            last = self.history.last('fpga')
            return last.get('cable', '') if last and last['ok'] else ''

        def quartus_action(self, action):
            """FPGA / SOF / Programmed actions: jtagconfig detection, the staged Quartus compile and
            one confirmed quartus_pgm SRAM load. Programming resets the CPU, so it is refused while the
            UART is connected and always confirmed first."""
            qbin, distro, boot = self.quartus_settings()
            if action == 'detect':
                def detect(step):
                    # Fail closed: a failed or ambiguous detection must not leave an older
                    # identity usable for board resolution or programming.
                    self._cable = self._idcode = None
                    self._sof_checked = 0.0
                    found = quartus.detect_fpga(qbin, note=step.note)
                    self._cable, self._idcode = found['cable'], found['idcode']
                    step.extra = {'cable': found['cable'], 'idcode': found['idcode']}
                    self._sof_checked = 0.0          # the board may follow the device: rescan its SOF
                    return f"{found['cable']}: {found['device']} ({found['idcode']})"
                self.start_step('fpga', detect)
            elif action == 'synth':
                try:
                    board = self.selected_board()
                except ValueError as exc:
                    self.note_error(str(exc)); return
                def report(result):
                    return f"{Path(result['sof']).name} built in {result['seconds']} s ({result['warnings']} warnings) — {result['sof']}"
                status = quartus.boot_dir_status(boot) if boot else None
                if status and status['stale']:
                    # The configured directory was built before its declared inputs changed: staging would fail
                    # closed on it, so the one way forward is offered here — rebuild a stamped sibling with the
                    # same builder, move the setting to it, then synthesize from the new directory.
                    settings = dict(self.current_settings_cached())
                    estimate = self.history.estimate('sof')
                    def start():
                        def rebuild_then_synth(step):
                            updated = quartus.rebuild_boot_dir(step, settings)
                            self._settings_cache = (0.0, updated)          # the next settings read reloads the saved file
                            return report(quartus.synthesize(step, board=board, boot_dir=updated['boot_dir'], quartus_bin=qbin))
                        self.start_step('sof', rebuild_then_synth)
                    self.push_screen(ConfirmScreen(
                        'Boot ROM directory is stale — rebuild it and synthesize?',
                        f"{status['detail']}. Rebuild boot dir builds a fresh {Path(boot).parent.name}/boot{time.strftime('%Y%m%d')}-NN "
                        f"from the current sources (n2l_boot_build.py, ~1 s), keeps {Path(boot).name} untouched, points the boot ROM "
                        f"directory setting at the new one and then synthesizes (~{int(estimate or 152)} s).",
                        start, confirm_label='Rebuild boot dir and synthesize', cancel_label='Close'))
                    return
                def synth(step):   # blank boot directory: the run builds the boot ROM from the current sources first
                    return report(quartus.synthesize(step, board=board, boot_dir=boot, quartus_bin=qbin))
                self.start_step('sof', synth)
            elif action == 'program':
                if self.controller.model.status.connection == 'connected':
                    self.note_error('disconnect the UART first: programming resets the CPU and ends the Linux session'); return
                sof, cable = (self._sof or {}).get('path'), self.detected_cable()
                if not sof:
                    self.note_error('no SOF to program — Synthesize first'); return
                if not cable:
                    self.note_error('detect the JTAG cable first (FPGA chip)'); return
                idcode = self.detected_idcode()
                try:
                    board = self.selected_board()
                    quartus.check_device(board, idcode)       # a mismatch refuses before the confirmation
                    quartus.check_sof(board, sof)             # so does another board's bitstream
                except ValueError as exc:
                    self.note_error(str(exc)); return
                estimate = self.history.estimate('programmed')
                def start():
                    def prog(step):
                        result = quartus.program(step, sof=sof, cable=cable, board=board, idcode=idcode, quartus_bin=qbin, distro=distro)
                        return f"{Path(sof).name} programmed over {cable} ({result['seconds']} s, sha {result['sof_sha256'][:12]}…)"
                    self.start_step('programmed', prog)
                self.push_screen(ConfirmScreen(
                    'Program the FPGA?',
                    f"quartus_pgm loads {Path(sof).name} ({(self._sof or {}).get('sha256', '')[:12]}…) over {cable}, about {int(estimate or 40)} s. "
                    'This resets the CPU: Linux and everything in RAM are lost; reload Linux afterwards (Connect & sync then /load, /go).',
                    start))

        def pipeline_action(self, action):
            """The one action of a chip, routed to the existing explicit paths (nothing new reaches the guest)."""
            if action in ('connect', 'disconnect', 'recover'):
                if action == 'connect':
                    self._timing['connect'] = time.monotonic(); self._sync_pending = True
                    self.action_bridge('connect')
                    if not self.controller.busy:          # refused (guard, dialog, busy): no timer, no sync
                        self._timing.pop('connect', None); self._sync_pending = False
                else:
                    self.action_bridge(action)
            elif action == 'sync':
                self.action_sync()
            elif action == 'screen':
                self._timing['screen'] = time.monotonic(); self.start_screen()
            elif action == 'monitor':
                self.start_monitor()
            elif action == 'return':
                self.action_return_shell()
            elif action == 'settings':
                self.action_settings()
            elif action in ('files', 'build'):
                self.action_section({'files': 'drop', 'build': 'elf'}[action])
            elif action in ('detect', 'synth', 'program'):
                self.quartus_action(action)
            elif action == 'verify-sdk':
                if self.step is not None and not self.step.done:
                    self.note_error('another step is running'); return
                manifest = self.current_settings_cached().get('sdk_manifest', '')
                def verify(step):
                    step.note('verify_sdk: hashing every pinned file …')
                    sdk = host.verify_sdk(manifest)
                    step.note(f'root {sdk.root}')
                    return f'verified {Path(manifest).name}'
                self.step = pipeline.StepRun('verify-sdk', verify, self.history.estimate('verify-sdk'),
                                             log_path=(self.control.log_path.parent if self.control.log_path else pipeline.history_path().parent) / 'verify-sdk.log')

        def open_stage(self, key):
            if self.screen is self.base:
                self.push_screen(StageScreen(key))

        def action_stage(self, key):
            """F7 / F8 / F11 / F12 open the FPGA, SOF, Programmed and Monitor chip dialogs without a mouse
            (their one action is the dialog's primary button)."""
            self.open_stage(key)

        # ----- Monitor: build (cached) -> derived profile -> /monitor plan -> one confirm -> load, G, report -----
        def can_run_monitor(self):
            c, s = self.controller, self.controller.model.status
            return (s.connection == 'connected' and s.mode in ('unknown', 'loader') and s.health == 'ok' and not c.busy
                    and self._monitor is None and not getattr(c, 'live_blocked', False)
                    and not getattr(c.session, 'passive_only', False))

        def start_monitor(self):
            """The Monitor chip's action: the bring-up monitor is built from the checked-in sources (cached by
            source digest), its loader profile is derived from the configured Linux profile of the programmed
            bitstream (same hardware binding, the one `monitor` payload), the ordinary `/monitor` plan is made
            and shown, and one confirmation issues the exact `/confirm` — the same admission the CLI needs.
            Offered only where the boot ROM still listens: connected, mode unknown or loader, before Linux."""
            if not self.can_run_monitor():
                s = self.controller.model.status
                why = ('a Monitor run is already in progress' if self._monitor is not None else
                       'connect first (the monitor loads through the boot ROM, before Linux)' if s.connection != 'connected' else
                       'Linux is loaded: the monitor runs before Linux — reset or reprogram first' if s.mode not in ('unknown', 'loader') else
                       'the console is busy, faulted or read-only')
                self.note_error('Monitor: ' + why); return
            data = self.current_settings()
            if any(not data.get(key) for key in setup.LOADER_KEYS):
                self.note_error('Monitor: set the Linux loader profile, its SHA256 and the binding root in Settings -> Advanced '
                                '(or type /monitor PROFILE SHA BINDING MONITOR_BIN BAUD LOADER_READY)'); return
            st = self._monitor = {'stage': 'build', 'started': time.monotonic(), 'log': [],
                                  'settings': {key: data[key] for key in setup.LOADER_KEYS}}
            self.controller.model.log.append('Monitor: building the bring-up monitor from the checked-in sources (cached by source digest) …')

            def work():
                try:
                    result = monitor_build.cached_build(pipeline.history_path().parent / 'monitor', note=st['log'].append)
                    derived = monitor_build.profile_for(st['settings']['loader_profile'], result['artifacts']['bin'],
                                                        approved_sha256=st['settings']['loader_profile_sha256'])
                    # Named by its own digest: two Linux profiles with one id but different bytes never collide.
                    digest = monitor_build.sha256(monitor_build.profile_bytes(derived))
                    path = Path(result['artifacts']['bin']).parent / f'profile-{digest[:16]}.json'
                    sha = monitor_build.write_profile(derived, path)
                    st['result'] = result
                    st['args'] = (str(path), sha, st['settings']['loader_binding'], result['artifacts']['bin'])
                except Exception as exc:  # reported on the next tick, never raised into the worker
                    st['error'] = str(exc)
            threading.Thread(target=work, name='n2l-monitor-build', daemon=True).start()

        def advance_monitor(self):
            st = self._monitor
            if not st:
                return
            c, model = self.controller, self.controller.model
            if st['stage'] == 'build':
                if 'error' in st:
                    self._monitor = None; self.note_error('Monitor: ' + st['error']); return
                if 'args' not in st:
                    return
                r, baud = st['result'], str(c.model.status.baud)
                model.log.append(f"Monitor: image {r['bytes']} B, build digest {r['build_digest'][:8]}, sha256 {r['sha256'][:16]}…; "
                                 f"profile {st['args'][0]} sha256 {st['args'][1][:16]}…")
                st['stage'] = 'plan'
                try:
                    c.command('/monitor ' + ' '.join(shlex.quote(a) for a in (*st['args'], baud, 'LOADER_READY')))
                except (core.ConsoleError, ValueError) as exc:
                    self._monitor = None; self.note_error('Monitor: plan refused: ' + str(exc)); return
                digest = c.pending_program[1]['confirmation']
                st['digest'] = digest
                estimate = self.history.estimate('monitor')
                self.push_screen(ConfirmScreen(
                    'Run the bring-up monitor?',
                    f"Loads monitor.bin ({r['bytes']} B, build digest {r['build_digest'][:8]}) through the boot ROM at {baud} baud, "
                    f"verifies every byte, sends G and reads the UART report (about {int(estimate or 30)} s); plan digest "
                    f"{digest[:16]}… — the same /confirm the CLI would need. Afterwards the boot ROM is gone: loading Linux "
                    'needs a reset or reprogram.', self.confirm_monitor))
                return
            if st['stage'] == 'plan':
                if self.screen is self.base and not st.get('confirmed') and not self.control.pending:
                    self._monitor = None
                    c.pending_program = None   # the /monitor plan is dropped too: nothing is left half-armed
                    model.log.append('Monitor cancelled; nothing was loaded.')
                return
            if st['stage'] == 'running':
                if c.busy:
                    return
                done = c.results.get('monitor')
                if not done or done['at'] < st['confirmed_at']:
                    self._monitor = None
                    self.note_error('Monitor: the loader transaction did not run — see the transcript'); return
                self._monitor = None
                result = done['result']
                if done['error'] or not isinstance(result, dict):
                    self.history.record('monitor', None, False, done['error'] or 'no result')
                    self.note_error('Monitor failed: ' + str(done['error'])); return
                report = result['report']
                self.history.record('monitor', result.get('seconds'), report['ok'], result['summary'],
                                    digest=report['digest8'], echo='ok' if report['echo'] else 'missing',
                                    failed=','.join(report['failed']))
                model.log.append(f"Monitor: {result['summary']} in {result.get('seconds', 0):.1f} s"
                                 + ('' if report['echo'] else ' (uart echo byte not observed)')
                                 + ' — the monitor idles; Linux needs the boot ROM again (reset or reprogram).')

        def confirm_monitor(self):
            st = self._monitor
            if not st or st['stage'] != 'plan':
                return
            st['confirmed'], st['confirmed_at'] = True, time.monotonic()
            try:
                self.controller.command('/confirm ' + st['digest'])
                st['stage'] = 'running'
            except (core.ConsoleError, ValueError) as exc:
                self._monitor = None; self.note_error('Monitor: ' + str(exc))

        def paint(self):
            self.refresh_strip()
            model, s = self.controller.model, self.controller.model.status
            is_live = s.mode in ('live', 'bridge')
            # LIVE/OK is a display label for a busy live session on an open connection (the curses
            # contract); the Session's own health is never rewritten.
            health = ('LIVE/OK' if s.connection == 'connected' and is_live and s.health == 'busy' else s.health.upper())
            if s.connection == 'connected' and s.health == 'quarantined':
                health += '/PASSIVE'
            self.q('#masthead', Static).update(
                f'{self.TITLE}   [{s.connection.upper()}] {s.port or "no port: press Connect"} @ {s.baud}   [{health}] {s.mode.upper()}')
            status = self.q('#status', Vertical)
            self.q('#st-rx', Static).update(f'RX  {model.rx_bytes} B  ·  {self.rate(model.rx_rate)}')
            self.q('#st-tx', Static).update(f'TX  {model.tx_bytes} B  ·  {self.rate(model.tx_rate)}')
            self.q('#st-sample', Static).update(f'SCREEN  {self.screen_state(model, is_live)}  ·  last sample {model.sample_time}')
            for pill_id, text in (('#st-fault', f'FAULT  {s.fault}' if s.fault else ''), ('#st-error', f'ERROR  {self.last_error}' if self.last_error else '')):
                pill = self.q(pill_id, Static)
                pill.update(text); pill.display = bool(text)          # a box only while there is something to read
            self.q('#status-alerts', Horizontal).display = bool(s.fault or self.last_error)
            status.set_class(s.health == 'faulted', 'faulted')
            status.set_class('stale' in model.sample_state and s.health != 'faulted', 'stale')
            status.set_class(is_live, 'live')
            self.refresh_mirror(model, is_live)
            self.refresh_transcript(model)
            self.refresh_host()
            self.refresh_build()
            self.refresh_files()
            actions = bridge_actions(self.controller)
            for action, label in ACTION_LABELS.items():
                enabled, reason = actions[action]
                button = self.q(f'#action-{action}', Button)
                button.disabled = not enabled
                # Short fixed labels keep the whole row on screen (clickable at 100 columns); the
                # bridge's reason for a disabled action is the tooltip and the log line on use.
                button.label = label
                button.tooltip = None if enabled else reason
            self.q('#action-return', Button).disabled = not self.live_session()
            self.q('#action-screen', Button).disabled = not self.can_start_screen()
            # Sync is the checked Linux prompt probe: only on an open, idle, non-live, healthy session that
            # is not owned by the bring-up monitor (no Linux behind it; the ROM is gone).
            self.q('#action-sync', Button).disabled = not (
                s.connection == 'connected' and s.health == 'ok' and not is_live and s.mode != 'monitor'
                and not self.controller.busy and not self.controller.live_blocked
                and not getattr(self.controller.session, 'passive_only', False))
            self.paint_compact(health)

        def paint_compact(self, health):
            """Project existing facts into the fixed-height button row; no admission here."""
            width = self.size.width
            slots = max(1, min(len(GROUP_NAV), (width - GROUP_FIXED_WIDTH) // GROUP_BUTTON_WIDTH))
            max_offset = len(GROUP_NAV) - slots
            self._group_offset = min(self._group_offset, max_offset)
            visible = GROUP_NAV[self._group_offset:self._group_offset + slots]
            chips = {item['key']: item for item in self.chips}
            severity = ('bad', 'running', 'unknown', 'ok')
            fault = self.controller.model.status.fault
            error = str(fault or self.last_error or '')
            related = next((group for group, words in {
                'fpga': ('fpga', 'sof', 'quartus', 'programmed', 'monitor'),
                'uart': ('uart', 'serial', 'connect', 'bridge', 'port'),
                'linux': ('linux', 'shell', 'sync', 'guest'),
                'vga': ('vga', 'screen', 'mirror', 'keyboard'),
                'build': ('build', 'sdk', 'compile', 'artifact')}.items()
                if any(word in error.lower() for word in words)), None)
            for group, keys in GROUP_STAGES.items():
                button = self.q('#group-' + group, Button)
                button.display = group in visible
                states = {chips[key]['state'] for key in keys if key in chips}
                state = next((item for item in severity if item in states), 'unknown')
                if related == group and error:
                    state = 'bad'
                for style in severity:
                    button.set_class(style == state, style)
                glyph = {'bad': '✘', 'running': '…', 'unknown': '?', 'ok': '✔'}[state]
                button.label = f'{glyph} {group.upper()}'
                button.tooltip = '; '.join(f"{chips[key]['label']}: {chips[key]['detail']}" for key in keys if key in chips)
            owner = self.control.source(self.control.owner).upper()
            self.q('#group-control', Button).label = f'CONTROL:{owner}'
            for group, action in (('doctor', 'app.doctor'), ('settings', 'view.settings'),
                                  ('help', 'view.help'), ('quit', 'app.quit')):
                button = self.q('#group-' + group, Button)
                button.display = group in visible
                allowed, reason = self.control.available(action, 'tui')
                for style in severity:
                    button.set_class(style == ('ok' if allowed else 'bad'), style)
                button.label = group.upper()
                button.tooltip = None if allowed else ('Take control first' if reason == 'not_owner' else reason)
            left, right = self.q('#group-left', Button), self.q('#group-right', Button)
            left.disabled = self._group_offset == 0
            right.disabled = self._group_offset == max_offset
            left.tooltip = 'No controls to the left' if left.disabled else 'Previous controls'
            right.tooltip = 'No controls to the right' if right.disabled else 'Next controls'
            focused = self.focused
            if focused is not None and focused.id and focused.id.startswith('group-'):
                key = focused.id[6:]
                if key in GROUP_NAV and key not in visible:
                    (left if GROUP_NAV.index(key) < self._group_offset else right).focus()
            s, model = self.controller.model.status, self.controller.model
            summary = (f'RX {model.rx_bytes}B {self.rate(model.rx_rate)} · '
                       f'TX {model.tx_bytes}B {self.rate(model.tx_rate)} · '
                       f'{s.connection.upper()} {health} {s.mode.upper()} · '
                       f'{self.screen_state(model, s.mode in ("live", "bridge"))}')
            if error:
                # The fault must remain visible even at 80 columns; the popup retains its full text.
                summary = (f'✗ {error[:max(12, min(32, width - 48))]} · '
                           f'RX {model.rx_bytes}B TX {model.tx_bytes}B · '
                           f'{s.connection.upper()} {health} · '
                           f'{self.screen_state(model, s.mode in ("live", "bridge"))}')
            status = self.q('#status-line', Static)
            status.update(summary)
            status.set_class(bool(error), 'error')
            # An offscreen fault is indicated on the arrow toward its group.
            if error and related in GROUP_NAV and related not in visible:
                target = GROUP_NAV.index(related)
                arrow = left if target < self._group_offset else right
                arrow.set_class(True, 'bad')
                (right if arrow is left else left).set_class(False, 'bad')
            else:
                left.set_class(False, 'bad'); right.set_class(False, 'bad')
            pane = self.q('#tabs', TabbedContent).active
            legend = {'terminal': '1 Terminal  2 Files  3 VGA  4 Build  / command  : Files  F2-5 UART  F6 Screen  F7/8/11/12 FPGA  Ctrl-S Sync  Ctrl-D Doctor  F1 Help',
                      'linux': 'Files: arrows/Enter check  O open  Backspace up  R refresh  P preview  Delete review  : command  1/3/4 tabs  F1 Help',
                      'build': 'Build: select C file  P source  B build  C copy  R run  1/2/3 tabs  F1 Help',
                      'vga': 'VGA: K/click mirror keyboard  F6 Start  Ctrl-] Return  1/2/4 tabs  F1 Help'}
            self.q('#context-footer', Static).update(
                'KEYBOARD → FPGA: all keys go to Linux · Ctrl-] leaves' if self.keyboard else legend.get(pane, legend['terminal']))

        def open_group(self, group):
            if group not in (*GROUP_STAGES, 'control', 'doctor', 'settings', 'help', 'quit'):
                raise ValueError('unknown group')
            if self.screen is self.base:
                self._keyboard_blur_pending = False
                self.push_screen(GroupScreen(group))

        def move_group_window(self, direction):
            slots = max(1, min(len(GROUP_NAV), (self.size.width - GROUP_FIXED_WIDTH) // GROUP_BUTTON_WIDTH))
            maximum = len(GROUP_NAV) - slots
            self._group_offset = max(0, min(maximum, self._group_offset + direction))
            self.paint()

        def paint_control_availability(self):
            from src.nand2linux.tools.n2l_console_actions import BUTTONS, availability_snapshot
            facts = availability_snapshot(self.control)
            for bid, name in BUTTONS.items():
                allowed, reason = self.control.available(name, 'tui', facts)
                self.q('#' + bid, Button).disabled = not allowed
                if reason:
                    from src.nand2linux.tools.n2l_console_actions import availability
                    self.q('#' + bid, Button).tooltip = 'Take control first' if reason == 'not_owner' else availability(self.control, name, facts)[1]

        def live_session(self):
            """A live relay owner exists on a writable (not passive) session."""
            controller = self.controller
            if controller.live_controls is None or getattr(controller.session, 'passive_only', False):
                return False
            return controller.model.status.mode in ('live', 'bridge', 'files') or bool(controller.live_controls.active)

        def live_routing(self):
            """Keys may reach Linux only while the relay's child (the program or shell started with
            Run) is running: the mailbox is `active` exactly then. Live without a child is IDLE."""
            return self._guided is None and (self._files_mode is None or self._files_mode['stage'] == 'active') and self.live_session() and bool(self.controller.live_controls.active)

        def live_put(self, data):
            try:
                self.controller.live_controls.put(data)
                self.keys_sent += len(data)
                self.controller.refresh_left = 0  # terminal activity pauses periodic sampling, as in curses
                self.last_error = ''
            except ValueError as exc:
                self.note_error(str(exc))

        # ----- VGA mirror, its status and keyboard mode -----
        def mirror_path(self):
            """Which path the mirror uses (or would use): bridge, relay, or unknown until the probe."""
            mode = self.controller.model.status.mode
            if mode in ('bridge', 'files'):
                return 'bridge'
            if mode == 'live' or self.live_session():
                return 'relay'
            present = self.controller.bridge_present
            return 'bridge' if present else 'relay' if present is False else 'unknown'

        def measured_fps(self, model, now):
            """Frames over the last FPS_WINDOW_S seconds, from the model's frame counter."""
            self._frames.append((now, model.frame_updates))
            while len(self._frames) > 2 and now - self._frames[0][0] > FPS_WINDOW_S:
                self._frames.pop(0)
            (t0, f0), (t1, f1) = self._frames[0], self._frames[-1]
            return (f1 - f0) / (t1 - t0) if t1 - t0 >= 0.5 else 0.0

        @staticmethod
        def age(now, when):
            return '—' if when is None else f'{now - when:.1f} s ago'

        def refresh_mirror(self, model, is_live):
            now = time.monotonic()
            session, routing = self.live_session(), self.live_routing()
            if session and not self._mirror_seen:          # a new mirror session: fresh counters
                self.keys_sent, self._frames = 0, []
            self._mirror_seen = session
            if self.keyboard and not routing:
                self.exit_keyboard()                       # the program or the mirror ended under the keyboard
            fresh = is_live and self._files_mode is None and 'stale' not in model.sample_state
            path = self.mirror_path()
            mirror = self.q('#mirror', Mirror)
            mirror.update('\n'.join(visible(row).ljust(MIRROR_COLS)[:MIRROR_COLS] for row in model.rows[:MIRROR_ROWS]))
            timing = model.frame_timing
            if timing is not None and getattr(self, '_bridge_rendered', None) != (timing['operation'], timing['frame']):
                self._bridge_rendered = (timing['operation'], timing['frame'])
                owner = self.controller.session
                updated_at = time.monotonic()
                owner.event('bridge-frame-widget-updated', frame=timing['frame'],
                            frame_identity=timing['frame_identity'], updated_at=updated_at,
                            request_to_widget_ms=(updated_at - timing['request_started_at']) * 1000)
                def refreshed():
                    refreshed_at = time.monotonic()
                    owner.event('bridge-frame-ui-refresh', frame=timing['frame'],
                                frame_identity=timing['frame_identity'], refreshed_at=refreshed_at,
                                request_to_refresh_ms=(refreshed_at - timing['request_started_at']) * 1000)
                self.call_after_refresh(refreshed)
            mirror.border_title = ('KEYBOARD → FPGA  ·  Ctrl-] leaves' if self.keyboard else
                                   'ACTUAL VGA TEXT' if fresh else 'LAST VGA / STALE')
            mirror.set_class(not fresh, 'stale')
            mirror.set_class(self.keyboard, 'keyboard')
            self.q('#vga-banner', Static).display = self.keyboard
            fps = self.measured_fps(model, now) if session else 0.0
            if session:
                state = f'LIVE, last frame {self.age(now, model.frame_time)}' if fresh else f'STALE ({model.sample_state}), last frame {self.age(now, model.frame_time)}'
                line1 = f'path {path}  ·  {state}  ·  {fps:.1f} fps, {model.frame_updates} frames this session'
                if model.frames_dropped:
                    line1 += f', {model.frames_dropped} dropped'
                unit = 'scancode source bytes' if path == 'bridge' else 'bytes'
                if not routing:
                    kb = (getattr(self.controller.live_controls, 'input_reason', '') or 'JTAG input is not active'
                          if path == 'bridge' else 'keyboard: no Linux program running (/host mailbox [5] -> :reserve, then Run)')
                elif self.keyboard:
                    kb = f'keyboard ON → FPGA, {self.keys_sent} {unit} sent  ·  Ctrl-] leaves'
                else:
                    kb = f'keyboard off ({self.keys_sent} {unit} sent)  ·  K or click the mirror to type'
                line2 = kb
                if path == 'bridge':
                    line2 += f"  ·  token {self.controller.bridge_info.get('token', '?')}  ·  PING {self.age(now, model.ping_time)}"
            else:
                need = self.start_prerequisite()
                line1 = f'no mirror running  ·  path {path}' + {'bridge': ' (PING answered: no relay)', 'relay': ' (no bridge: relay build + launch)',
                                                                'unknown': ' (Start probes PING first)'}[path]
                line2 = ('ready: press Start (F6) — entering this tab touches nothing' if need is None else 'needs: ' + need)
            # A pending fault or UI error — Start refusals, keyboard refusals, unsupported keys, paste/queue
            # errors — takes the third line here next to the mirror until it clears (a successful key or
            # command clears last_error); the status row above shows the fault as well.
            s = self.controller.model.status
            error = (f'FAULT {s.fault}' if s.fault else '') or self.last_error
            line3 = f'✗ {error}' if error else self.size_hint()
            status = self.q('#vga-status', Static)
            status.update('\n'.join([line1, line2, line3]))
            for name, on in (('live', session and fresh and not error), ('stale', session and not fresh and not error),
                             ('off', not session and not error), ('error', bool(error))):
                status.set_class(bool(on), name)
            pill = self.q('#vga-pill', Static)
            if session:
                kb = 'keyboard ON' if self.keyboard else 'keyboard off'
                pill.update(f"VGA ●  {path}  ·  {'LIVE' if fresh else 'STALE'} {self.age(now, model.frame_time)}  ·  {fps:.1f} fps  ·  {kb}")
            else:
                pill.update(f'VGA ○  not mirrored  ·  path {path}  ·  press Start (F6) on a synced Linux prompt, then 3 for the mirror')
            for name, on in (('live', session and fresh), ('stale', session and not fresh), ('off', not session)):
                pill.set_class(bool(on), name)
            if self._files_mode is not None:
                status.update('Bridge VGA / keyboard PAUSED for Files · ' + self._files_mode['stage'])
                pill.update('VGA / keyboard bridge PAUSED for Files; Finish Files resumes after checked handback')
            summary = ('PAUSED Files' if self._files_mode is not None else
                       f"{'LIVE' if fresh else 'STALE'} {fps:.1f} fps" if session else 'STALE · no mirror')
            self.q('#vga-summary', Static).update(
                f"{summary} · keyboard {'ON' if self.keyboard else 'off'}")
            keyboard_button = self.q('#vga-keyboard', Button)
            keyboard_button.label = ('K ON' if self.keyboard else 'K off') if self.size.width < 70 else (
                'Keyboard ON' if self.keyboard else 'Keyboard off')
            keyboard_button.disabled = not self.keyboard and not routing
            keyboard_button.tooltip = (None if not keyboard_button.disabled else
                                       'Start the mirror and a Linux program before typing')
            self.q('#vga-detail', Button).display = self.size.width >= 70
            self.q('#vga-return', Button).label = 'Stop mirror' if self.size.width >= 95 else 'Stop'
            self.q('#vga-start', Button).disabled = not self.can_start_screen()
            self.q('#vga-return', Button).disabled = not session

        def start_prerequisite(self):
            """Plain words for what Start screen still needs, or None when it is ready."""
            c, s = self.controller, self.controller.model.status
            if self.live_session():
                return None
            if s.connection != 'connected':
                return 'a connected board (Connect & sync, F2)'
            if s.mode != 'linux':
                return 'a synced Linux prompt (Sync, Ctrl-S)'
            if s.health != 'ok' or c.busy or getattr(c, 'live_blocked', False):
                return 'an idle, healthy console (busy, faulted or quarantined now)'
            if self._screen is not None:
                return 'Start screen to finish (in progress)'
            return None

        def size_hint(self):
            """The mirror needs 82x32 cells; a smaller pane scrolls and says so."""
            pane = self.q('#vga-scroll', VerticalScroll).size
            stop = 'Return stops the mirror; Ctrl-] leaves keyboard mode, Ctrl-] again stops the mirror'
            if pane.width >= MIRROR_WIDTH and pane.height >= MIRROR_HEIGHT:
                return f'full {MIRROR_WIDTH}×{MIRROR_HEIGHT} mirror shown  ·  {stop}'
            if not self._mounted_ok or self.q('#tabs', TabbedContent).active != 'vga':
                return ''
            w, h = self.size
            return f'terminal {w}×{h}: enlarge to {MIRROR_WIDTH}×{MIRROR_HEIGHT} for the full screen (pane {pane.width}×{pane.height}; it scrolls)  ·  {stop}'

        def enter_keyboard(self):
            """Click on the mirror or K on the VGA tab: every key goes to Linux until Ctrl-]."""
            if self.screen is not self.base or self.q('#tabs', TabbedContent).active != 'vga':
                return
            if not self.live_routing():
                reason = ('keyboard mode needs a running mirror with a Linux program' if self.live_session()
                          else 'keyboard mode needs a running mirror: press Start first')
                if self.controller.model.status.mode == 'bridge':
                    reason = getattr(self.controller.live_controls, 'input_reason', '') or 'JTAG input is not active'
                self.note_error(reason)
                return
            self.keyboard = True
            self._keyboard_blur_pending = False
            mirror = self.q('#mirror', Mirror)
            if self.focused is not mirror:
                mirror.focus()
            self.last_error = ''
            self.paint()

        def exit_keyboard(self):
            c = self.controller
            if c.live_controls is not None and c.model.status.mode == 'bridge':
                c.live_controls.cancel_input()
            if not self.keyboard:
                return
            self.keyboard = False
            self.controller.model.log.append(f'Keyboard mode left; {self.keys_sent} bytes queued to Linux this session (the mirror keeps running)')
            try:
                self.paint()
            except NoMatches:
                pass

        def action_interrupt(self):
            """Ctrl-C: in keyboard mode it is the guest's interrupt (a priority binding runs before the
            Mirror sees the key); otherwise it never reaches Linux and never cancels a live owner
            (that would quarantine the guest) — it cancels the host operation when nothing is live."""
            if self.screen is not self.base:
                return
            if self.keyboard and self.live_routing():
                self.live_put(b'\x03')
            elif self.live_session():
                self.note_error('Ctrl-C reaches Linux only in keyboard mode (VGA tab, K); Return ends the mirror')
            else:
                self.controller.cancel()

        def action_return_shell(self):
            if self._files_mode is not None:
                self.finish_files_mode()
            elif self.live_session():
                bridge = self.controller.model.status.mode == 'bridge'
                self.push_screen(ConfirmScreen('Stop VGA mirror?' if bridge else 'Return to the original shell?',
                    'Release the bridge only. The foreground program may keep running; when shell state is unknown, no shell command or sync is sent. Observe the prompt before explicit Sync.'
                    if bridge else 'This ends the relay child shell and its editor/apps with a graceful STOP; nothing is force-closed.',
                    self.action_live_exit))

        @staticmethod
        def rate(value):
            return '--B/s' if value is None else f'{value:.0f}B/s'

        def refresh_transcript(self, model):
            """Follow the controller's bounded log by content, not length: it is trimmed to 100 lines
            on every poll, so at the cap the length is constant while lines rotate."""
            log = self.q('#transcript', RichLog)
            shown = getattr(self, '_shown_log', [])
            current = list(model.log)
            if current == shown:
                return
            if len(current) >= len(shown) and current[:len(shown)] == shown:
                new = current[len(shown):]
            else:
                log.clear()
                new = current
            for line in new:
                log.write(visible(line))
            self._shown_log = current

        def host_entry(self):
            """The drop-box row under the table cursor (the model cursor before the table has one)."""
            wb = self.workbench
            entry = wb.entries[wb.cursor] if wb.entries and wb.cursor < len(wb.entries) else None
            table = self.q('#host-table', DataTable)
            if table.cursor_row is not None and wb.entries and table.cursor_row < len(wb.entries):
                entry = wb.entries[table.cursor_row]
            return entry

        def refresh_host(self):
            wb = self.workbench
            text = [f'{wb.browser.directory}  ·  destination: FPGA Inbox', wb.message]
            st = self._send
            if st is not None:
                text.append({'plan': f"Compile and send {st['source']}: planning the build …",
                             'build': f"Compile and send {st['source']}: compiling with the SDK …",
                             'confirm': f"{st['label']}: waiting for your confirmation",
                             'uploading': f"{st['label']}: uploading to {st['guest']} …"}[st['stage']])
            self.q('#host-message', Static).update('\n'.join(text))
            entry = self.host_entry()
            is_file = entry is not None and entry.kind == 'file'
            compile_button = self.q('#host-compile', Button)
            compile_button.label = COMPILE_LABEL if wb.manifest else COMPILE_NO_SDK   # the button says why it is off
            # File-type gating is the button's; the connection and session refusals are spoken on press (host_send).
            for name, disabled in (('host-send', wb.busy or st is not None or not is_file),
                                   ('host-compile', wb.busy or st is not None or not is_file or not entry.name.endswith('.c') or not wb.manifest),
                                   ('host-preview', wb.busy or not is_file),
                                   ('host-refresh', wb.busy)):
                self.q(f'#{name}', Button).disabled = bool(disabled)
            rows = [('☑' if e.name in self.workspace.checked['host'] else '☐', e.display,
                     str(e.size) if e.kind == 'file' else '', e.kind) for e in wb.entries]
            if rows != self._host_rows:
                table = self.q('#host-table', DataTable)
                table.clear()
                for row in rows:
                    table.add_row(*row)
                self._host_rows = rows
                if rows:
                    table.move_cursor(row=min(wb.cursor, len(rows)-1))

        def select_build_source(self, path, program=None):
            if Path(path).suffix != '.c':
                return self.select_build_executable(path)
            return self.select_c_source(path, program)

        def select_build_executable(self, path):
            from .n2l_console_programs import SourceBrowser
            wb = self.workbench
            path = Path(path).absolute()
            revision, generation = wb.source_revision, self.control.generation
            browser = SourceBrowser(path.parent)
            def task(cancel):
                browser.navigate(path.parent, selected=path.name)
                return wb.saved_store.executable(path)
            def complete(result):
                if wb.source_revision != revision or self.control.generation != generation:
                    raise ValueError('selection expired during validation')
                wb.selected_executable = path
                wb.saved_id = None
                wb.result = result
                wb.plan = wb.job_output = None
                wb._last_build_plan_json = None
                wb.source_revision += 1
                wb.program = dict(name=path.name, path=str(path), description='Compatible static FPGA executable',
                                  controls='', arguments='')
                wb.source_browser = browser
                self._build_copy_receipt = None
                self.q('#build-arguments', Input).value = ''
                wb.build_message = 'Executable validated. Copy to FPGA Inbox next.'
                self.refresh_source_browser()
            self.saved_job('executable-selection', task, complete,
                           lambda error: self.q('#build-browser-status', Static).update('ERROR selection unchanged: ' + error))

        def select_c_source(self, path, program=None):
            from .n2l_console_programs import catalog
            if self.workbench.saved_pending:
                raise ValueError('finish saved validation first')
            path = Path(path).absolute()
            # Only the actual catalog path carries demo metadata, never a matching basename.
            program = program or next((p for p in catalog() if Path(p['path']) == path), None)
            browser = self.workbench.source_browser
            previous = browser.directory, browser.entries, browser.total, browser.offset
            try:
                # Preflight the bounded listing before replacing build state. Source
                # validation in select_source also precedes its state changes.
                browser.navigate(path.parent, selected=path.name)
                self.workbench.select_source(path, program)
            except (OSError, ValueError) as exc:
                browser.directory, browser.entries, browser.total, browser.offset = previous
                self.workbench.build_message = 'ERROR selection unchanged: ' + str(exc)
                self.refresh_build()
                raise
            self._build_copy_receipt = None
            self.q('#build-arguments', Input).value = self.workbench.program['arguments']
            self.refresh_source_browser()
            table = self.q('#build-browser', DataTable)
            for row, entry in enumerate(browser.entries):
                if entry.name == path.name:
                    table.move_cursor(row=row)
                    break
            self.refresh_build()

        def refresh_source_browser(self):
            """Project the single SourceBrowser model after UI or CLI navigation."""
            browser = self.workbench.source_browser
            table = self.q('#build-browser', DataTable)
            table.clear()
            for entry in browser.entries:
                table.add_row(entry.display, entry.kind, str(entry.size), key=entry.name)
            self.q('#build-directory', Static).update(str(browser.directory))
            self.q('#build-path', Input).value = str(browser.directory)
            self.q('#build-path').display = False
            self.q('#build-browser-status', Static).update(
                f'{browser.offset + 1 if browser.entries else 0}–{browser.offset + len(browser.entries)} '
                f'of {browser.total} · Enter: open folder / select C or ELF')
            selected = self.workbench.selected_file
            for row, entry in enumerate(browser.entries):
                if selected == browser.child(entry.name):
                    table.move_cursor(row=row)
                    break
            self.q('#build-up', Button).disabled = browser.directory == browser.directory.parent
            self.q('#build-prev', Button).disabled = browser.offset == 0
            self.q('#build-next', Button).disabled = browser.offset + len(browser.entries) >= browser.total

        def browse_build_source(self):
            self.action_tab('build')
            field = self.q('#build-path', Input)
            field.value = str(self.workbench.source_browser.directory)
            field.display = True
            field.focus()

        def source_browser_action(self, name, args=None):
            try:
                self.control.invoke(name, args or {})
            except (ControlError, ValueError, OSError) as exc:
                self.q('#build-browser-status', Static).update('ERROR ' + str(exc))
                self.note_error(str(exc))

        def preview_build(self, details=False):
            from .n2l_workbench_preview import Preview, LIMIT
            wb = self.workbench
            if details:
                value = self.build_info()
                data = json.dumps(value, indent=2, default=str).encode()
                wb.preview = Preview('Build details', 'Local build information', data[:LIMIT], len(data))
            else:
                data = host.source_bytes(wb.selected_source)
                wb.preview = Preview(str(wb.selected_source), 'Read-only C source', data[:LIMIT], len(data))
            if not isinstance(self.screen, PreviewScreen):
                self.push_screen(PreviewScreen(wb))

        def build_info(self):
            wb = self.workbench
            return {'selected': str(wb.selected_file) if wb.selected_file else None,
                    'program': wb.program, 'revision': wb.source_revision,
                    'view': wb.build_view, 'saved_id': wb.saved_id,
                    'validation_pending': wb.saved_pending,
                    'handoff': ({'action': self._guided['kind'], 'phase': self._guided['stage'],
                                 'restore_vga': self._guided['restore']} if self._guided else None),
                    'flow': dict(self._flow_phases) if self._flow_phases else None,
                    'copy_estimate': wb.copy_estimates.estimate(self.copy_calibration_key(), (wb.result or {}).get('bytes', 0)),
                    'plan': wb.plan.summary() if wb.plan is not None else wb.last_build_plan,
                    'artifact': wb.result, 'output': str(wb.job_output) if wb.job_output else None,
                    'copied': ({k: v for k, v in self._build_copy_receipt.items() if k != 'session'}
                               if self._build_copy_receipt else None),
                    'progress': self.build_progress(), 'busy': wb.busy, 'message': wb.build_message, 'diagnostics': wb.diagnostics[-16000:]}

        def start_selected_build(self, compile=True):
            self._build_copy_receipt = None
            self.workbench.prepare_selected(compile)

        def copy_calibration_key(self):
            c = self.controller
            backend = (self._files_mode or {}).get('backend') or self.current_settings().get('files_backend', 'mailbox')
            return (bool(getattr(c, 'windows_python', None)), c.model.status.port, c.model.status.baud, backend)

        def saved_job(self, operation, task, complete, failed=None):
            wb = self.workbench
            if wb.busy or wb.saved_pending:
                raise ValueError('finish the current host validation job first')
            wb.saved_pending = True
            wb.build_message = 'Validation pending…'
            def work(cancelled):
                try:
                    value = task(cancelled)
                    if cancelled.is_set():
                        raise ValueError('saved build validation cancelled')
                    return value, [], None
                except (OSError, ValueError) as exc:
                    return None, [], str(exc)
            def done(value, error):
                wb.saved_pending = False
                if wb.build_message == 'Validation pending…':
                    wb.build_message = 'Validation complete.'
                if error:
                    if failed is not None:
                        failed(error)
                    wb.build_message = 'Rebuild needed: ' + error
                    self.refresh_build()
                    return
                try:
                    complete(value)
                except (OSError, ValueError) as exc:
                    if failed is not None:
                        failed(str(exc))
                    wb.build_message = 'Validation stopped: ' + str(exc)
                    self.refresh_build()
                    raise
                self.refresh_build()
            self._saved_job = self.control.tracker.start_background(operation, work, done)

        def saved_build_list(self, offset, limit):
            if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
                raise ValueError('saved page needs offset >= 0 and limit 1..100')
            wb = self.workbench
            return {'entries': [dict(row, estimate=wb.copy_estimates.estimate(self.copy_calibration_key(), row['bytes'] or 0))
                                for row in wb.saved_rows[offset:offset+limit]],
                    'total': len(wb.saved_rows), 'pending': wb.saved_pending}

        def saved_page(self, offset):
            if type(offset) is not int or offset < 0 or offset >= max(1, len(self.workbench.saved_rows)):
                raise ValueError('saved page outside discovered rows')
            self.workbench.saved_offset = offset
            self.refresh_build()
            return self.saved_build_list(offset, 100)

        def refresh_saved_builds(self):
            wb = self.workbench
            manifest = wb.manifest
            def complete(rows):
                if wb.manifest != manifest:
                    raise ValueError('SDK selection changed during discovery')
                wb.saved_rows = rows
                wb.saved_offset = 0
                wb.build_message = 'Saved builds checked; select a Ready to copy row.'
            self.saved_job('saved-discovery', lambda cancel: wb.saved_store.discover(manifest, cancel), complete)

        def show_build_view(self, view):
            from .n2l_console_programs import PROJECT, SourceBrowser
            if view not in ('sources', 'ready'):
                raise ValueError('Build view must be sources or ready')
            wb = self.workbench
            self.action_tab('build')
            if view == 'ready':
                browser = SourceBrowser(wb.saved_store.ready)
                def task(cancel):
                    wb.saved_store.populate_ready(cancel)
                    browser.navigate(wb.saved_store.ready)
                def complete(value):
                    wb.source_browser = browser
                    wb.build_view = view
                    wb.build_message = 'Select a C source or compatible executable.'
                    self.refresh_source_browser()
                self.saved_job('ready-discovery', task, complete)
            else:
                wb.source_browser.navigate(PROJECT / 'sw/demos')
                wb.build_view = view
                self.refresh_source_browser()
            self.refresh_build()

        def select_saved_build(self, identifier):
            from .n2l_console_programs import catalog
            wb = self.workbench
            manifest, revision = wb.manifest, wb.source_revision
            generation = self.control.generation
            def task(cancel):
                result = wb.saved_store.validate(identifier, manifest)
                program = next((p for p in catalog() if p['path'] == result['source']), None)
                return result, program
            def complete(value):
                if wb.manifest != manifest or wb.source_revision != revision or self.control.generation != generation:
                    raise ValueError('Build selection changed during validation')
                result, program = value
                wb.program = dict(program or {'name': Path(result['source']).name, 'description': 'Custom C source',
                                   'arguments': '', 'controls': ''}, path=result['source'], sha256=result['source_sha256'])
                wb.plan = None
                wb._last_build_plan_json = None
                wb.selected_executable = None
                wb.result, wb.saved_id = result, identifier
                wb.job_output = wb.saved_store.root / identifier
                wb.source_revision += 1
                wb.build_message = 'Saved executable validated; source and SDK current. Copy to FPGA Inbox next.'
                self._build_copy_receipt = None
                self.q('#build-arguments', Input).value = wb.program['arguments']
            self.saved_job('saved-selection', task, complete)

        def saved_boundary(self, continuation, *, running_copy=False, approved_guided=None):
            """Validate off-thread, then resume the original action under its job.

            The continuation is one-shot and bound to selection, SDK, session and
            control generation. Existing Copy collision and Run gates still run.
            """
            wb = self.workbench
            if (not wb.saved_id and wb.selected_executable is None) or self._validated_saved_boundary:
                return False
            identifier, result = wb.saved_id, dict(wb.result or {})
            executable = wb.selected_executable
            manifest, revision = wb.manifest, wb.source_revision
            session, generation = self.controller.session, self.control.generation
            copy_state, remote = self._copy, wb.remote
            def task(cancel):
                checked = (wb.saved_store.executable(executable) if executable is not None
                           else wb.saved_store.validate(identifier, manifest))
                if any(result.get(k) != v for k, v in checked.items()):
                    raise ValueError('Rebuild needed: saved result changed')
                return checked
            def complete(value):
                if (wb.selected_executable != executable or wb.saved_id != identifier or wb.result != result or wb.manifest != manifest or
                        wb.source_revision != revision or self.controller.session is not session or
                        (not running_copy and not (approved_guided is not None and self._guided is approved_guided) and
                         self.control.generation != generation) or
                        self._copy is not copy_state or wb.remote is not remote):
                    raise ValueError('saved validation expired; retry the action')
                self._validated_saved_boundary = True
                try:
                    continuation()
                finally:
                    self._validated_saved_boundary = False
            def failed(error):
                wb.result = None
                wb.source_revision += 1
                self._build_copy_receipt = None
                if copy_state is not None and self._copy is copy_state:
                    self._copy_fail('Rebuild needed: ' + error)
            self.saved_job('saved-validation', task, complete, failed)
            return True

        def refresh_build(self):
            wb = self.workbench
            self.q('#build-ready', Button).disabled = wb.saved_pending or wb.busy or self._copy is not None
            self.q('#build-prev', Button).disabled = wb.source_browser.offset == 0
            self.q('#build-next', Button).disabled = wb.source_browser.offset + 100 >= wb.source_browser.total
            if getattr(self, '_browser_revision', -1) != wb.browser_revision:
                self._browser_revision = wb.browser_revision
                self.refresh_source_browser()
            program = wb.program or {}
            text = [program.get('name', 'Select a C source or executable above'), program.get('description', ''),
                    'Selected: ' + str(wb.selected_file or '(none)'), program.get('controls', '')]
            self.q('#build-card', Static).update('\n'.join(text))
            copying = self._copy is not None and self._copy.get('origin') == 'build'
            copy_status = self.copy_progress() if copying else None
            if copy_status:
                progress = [('Validation pending… · ' if wb.saved_pending else '') + copy_status['message']]
            else:
                progress = [wb.build_message]
            active_copy = copying or (self._guided is not None and self._guided.get('kind') == 'copy')
            if wb.result and not active_copy:
                progress.append(f"ELF: {wb.result.get('bytes', '?')} bytes · " +
                                wb.copy_estimates.estimate(self.copy_calibration_key(), wb.result.get('bytes', 0)))
            if self._build_copy_receipt:
                progress.append('Run ready (confirmation required).' if self.build_run_ready() else 'Run unavailable: inspect the current connection or Files operation.')
            elif wb.result:
                program_name = program.get('name', 'program')
                destination = '/tmp/n2l-inbox/' + Path(wb.result.get('artifact', 'hello')).name
                progress.append(f"{program_name} → {destination}; existing name needs review.")
                if not self.control.available('build.copy-to-fpga', self.control.owner)[0]:
                    progress.append('Copy and Run confirm the VGA handoff. Copy first to enable Run.')
            elif not wb.manifest:
                progress.append('Build: choose SDK in Settings. Copy after Build; Run after Copy.')
            else:
                progress.append('Build first, then Copy. Copy and Run confirm the VGA handoff.')
            if self._flow is not None or self._flow_phases is not None:
                progress.insert(0, self.flow_summary())
            action_progress = dict(copy_status, state='running') if copy_status else self.build_progress()
            bar = self.q('#build-action-progress', ProgressBar)
            bar.display = bool(action_progress and action_progress.get('state', 'running') not in
                               ('succeeded', 'failed', 'cancelled', 'unresolved'))
            if action_progress:
                bar.update(total=action_progress['total'], progress=action_progress['current'] or 0)
                bar.show_percentage = action_progress['total'] is not None and 'payload' not in action_progress
                if action_progress['message'] not in progress:
                    progress.insert(0, action_progress['message'])
            self.q('#build-progress', Static).update('\n'.join(progress))
            self.q('#build-diagnostics', Static).update(wb.diagnostics[-16000:])
            for name in ('plan', 'build', 'cancel', 'copy-to-fpga', 'run', 'build-copy-run', 'select-source', 'browse', 'preview', 'details'):
                allowed, reason = self.control.available('build.' + name, self.control.owner)
                button = self.q('#build-' + name, Button)
                button.disabled = not allowed
                button.tooltip = None if allowed else reason
            self.q('#build-browser', DataTable).disabled = wb.saved_pending or wb.busy or self._copy is not None
            self.q('#build').set_class(self.size.width < 64, 'build-narrow')

        def copy_progress(self):
            if self._copy is None:
                return None
            from .n2l_copy_progress import copy_progress
            remote = self.workbench.remote
            return copy_progress(self._copy, remote.transfer if remote else None,
                                 now=remote.clock() if remote else None)

        def build_progress(self):
            jobs = [j for j in self.control.jobs.values() if j['action'].startswith('build.')]
            if jobs:
                job = next((j for j in reversed(jobs) if j['state'] not in
                            ('succeeded', 'failed', 'cancelled', 'unresolved')), jobs[-1])
                return job['progress']
            return None

        def require_current_build(self):
            """Check source only at Copy/Run boundaries, never in frame polling."""
            wb = self.workbench
            result = wb.result or {}
            if wb.saved_id or wb.selected_executable is not None:
                if not self._validated_saved_boundary:
                    raise ValueError('saved Build validation required before Copy or Run')
                return
            expected = result.get('source_sha256')
            if expected is None:
                return  # legacy injected receipts without source provenance
            source = result.get('source') or wb.selected_source
            try:
                current = host.digest(host.source_bytes(source))
                if current == expected and str(source) == str(wb.selected_source):
                    return
            except (OSError, ValueError):
                pass
            wb.plan = wb.result = None
            self._build_copy_receipt = None
            wb.source_revision += 1
            wb.build_message = 'Source changed since Build; Rebuild before Copy or Run.'
            raise ValueError(wb.build_message)

        def build_run_shell_ready(self):
            """Only the checked, idle UART Linux shell may receive /key bytes."""
            receipt, c = self._build_copy_receipt, self.controller
            sync = c.results.get('sync')
            return bool(receipt is not None and receipt['session'] is c.session and c.session is not None and
                        receipt.get('source_revision', self.workbench.source_revision) == self.workbench.source_revision and
                        self._keyboard_run is None and self._copy is None and self._delete is None and
                        self._files_mode is None and not c.live_blocked and not c.busy and not c.closing and
                        not getattr(c.session, 'passive_only', False) and not self.live_session() and
                        c.model.status.connection == 'connected' and c.model.status.mode == 'linux' and
                        c.model.status.health == 'ok' and c.session.status.mode == 'linux' and
                        sync is not None and sync.get('error') is None and
                        isinstance(sync.get('result'), dict) and sync['result'].get('mode') == 'linux')

        def offer_build_run(self, arguments, approved=None):
            if self.saved_boundary(lambda: self.offer_build_run(arguments, approved)):
                return
            self.require_current_build()
            if not self.build_run_ready():
                raise ValueError('Run needs the verified copy on this connection and an available Linux shell, VGA mirror or idle Files interval')
            receipt = self._build_copy_receipt
            line, payload = build_run.command(receipt['path'], receipt['sha256'], arguments)
            c = self.controller
            state = {'session': c.session, 'generation': self.control.generation, 'receipt': receipt, 'command': line,
                     'payload': payload, 'actor': self.control.actor, 'revision': self.workbench.source_revision,
                     'preparation': build_run.preparation(receipt['path'], receipt['sha256'])}
            plan = self.guided_plan('run', state)
            if approved is not None:
                return approved(plan)
            self.push_screen(ConfirmScreen('Run copied FPGA program?',
                f"Copied {receipt.get('bytes', 'unknown')} bytes · SHA-256 {receipt['sha256']} at {receipt['path']}. "
                'One check command requires the Inbox directory and a regular, non-symlink file with the exact hash, '
                'then sets mode 0700; the first failed condition stops Run. '
                f"Final command (Up recalls this):\n{line}\n"
                + self.guided_effects(plan) + ' Command sent does not prove program completion.',
                lambda: self.confirm_guided(plan), confirm_label='Check shell and Run'))

        def offer_build_flow(self, arguments):
            """One confirmation for Build, then Copy, then Run of the new executable."""
            from .n2l_saved_builds import ready_name
            wb, c = self.workbench, self.controller
            if self._flow is not None:
                raise ValueError('a Build+Copy+Run job is already running')
            if not self.control.available('build.build', self.control.owner)[0] or not self.guided_available('copy'):
                raise ValueError('Build+Copy+Run needs a selected C source, the SDK and an available Linux shell, '
                                 'VGA mirror or idle mailbox Files interval')
            source = wb.selected_source
            destination = f'{workspace.FPGA_INBOX}/{ready_name(source, "")}<SHA-256 prefix>.elf'
            line, _ = build_run.command(workspace.FPGA_INBOX + '/' + ready_name(source, 'x'), '0' * 64, arguments)
            invocation = '<copied path>' + line[line.index(' '):] if ' ' in line else '<copied path>'
            copy_plan = self.guided_plan('copy', None)
            copy_plan = dict(copy_plan, restore=False, deferred=copy_plan['restore'])
            run_plan = self.guided_plan('run', None)
            run_plan = dict(run_plan, files=None, restore=run_plan['restore'] or copy_plan['deferred'])
            state = {'arguments': arguments, 'source': str(source), 'session': c.session,
                     'generation': self.control.generation, 'revision': wb.source_revision}
            self.push_screen(ConfirmScreen('Build, Copy and Run?',
                f'1. Build {source} with the configured SDK.\n'
                f'2. Copy the new ELF to {destination}: {self.guided_effects(copy_plan)}\n'
                '3. Run: one check command requires the Inbox directory and a regular, non-symlink file with the '
                'copied hash (or, directly after this Copy, the inode, mode and size Copy recorded), then sets mode '
                f'0700; then sends {invocation}: {self.guided_effects(run_plan)}\n'
                'Stops at the first failed phase; each phase leaves the state its own button would, except that '
                'VGA is restored only after Run. '
                'Command sent does not prove program completion.',
                lambda: self.confirm_build_flow(state), confirm_label='Build, Copy and Run'))

        def confirm_build_run(self, state):
            if self.saved_boundary(lambda: self.confirm_build_run(state),
                                   approved_guided=self._guided if self._guided and self._guided['payload'] is state else None):
                return
            self.require_current_build()
            c = self.controller
            if (not self.build_run_shell_ready() or self._build_copy_receipt is not state['receipt'] or
                    c.session is not state['session'] or
                    (self.control.generation != state['generation'] and
                     not (self._guided is not None and self._guided['payload'] is state))):
                raise ValueError('Run approval expired; no keyboard bytes queued')
            fast = self.run_receipt_current(state['receipt'])
            self._keyboard_run = dict(state, stage='preparing', step=0, controls=c.live_controls, guided=self._guided,
                                      check='receipt' if fast else 'full')
            if fast:
                self._keyboard_run['preparation'] = build_run.receipt_preparation(state['receipt']['path'])
            self.submit_build_run_step()

        def submit_build_run_step(self):
            state, c = self._keyboard_run, self.controller
            if state['step'] < len(state['preparation']):
                c.results.pop('exec', None)
                c.submit('exec', state['preparation'][state['step']][0])
                self.controller.model.log.append(f"Run preparation {state['step'] + 1}/{len(state['preparation'])}: awaiting checked shell result")
            else:
                c.results.pop('input', None)
                # Once delivered, this immutable guest invocation survives host
                # source edits and control handoff; observation needs no new approval.
                c.submit('input', core.ApprovedRunInput(state['payload'], state['receipt']['path'], state['receipt']['sha256']))
                state['stage'] = 'await-input'
                if self._guided is not None:
                    self._guided['stage'] = 'starting program'
                self.controller.model.log.append(f"Run prepared: sending {len(state['payload'])} exact bytes through checked UART input; awaiting worker receipt")
            state.update(operation=c.operation_id, deadline=time.monotonic() + 60)

        def fail_build_run(self, message):
            state = self._keyboard_run
            job = self.control.jobs.get(state.get('_control_job'))
            if job:
                job['error'] = {'code': 'unresolved', 'message': message}
            self._keyboard_run = None
            self.note_error(message)

        def advance_keyboard_run(self):
            state = self._keyboard_run
            if state is None:
                return
            c = self.controller
            key = state.get('_control_job')
            job = self.control.jobs.get(key) if key else None
            if (c.session is not state['session'] or c.operation_id != state['operation'] or
                    c.live_blocked or time.monotonic() >= state['deadline']):
                if job:
                    job['error'] = {'code': 'unresolved', 'message': 'keyboard command delivery unproven; never replay automatically'}
                self._keyboard_run = None
                self.note_error('Run keyboard delivery unproven; inspect the FPGA shell before another action')
                return
            if c.busy:
                return
            if state['stage'] == 'preparing':
                receipt = c.results.get('exec')
                guided = self._guided
                if not receipt or receipt.get('error') is not None:
                    self.fail_build_run('Run preparation failed or returned unexpected output; no launch or retry')
                    return
                if state['check'] == 'receipt':
                    fallback = False
                    if not build_run.receipt_identity_matches(receipt.get('result'), state['receipt']['path'],
                                                              state['receipt']['identity']):
                        self.fail_build_run('Run check failed: copied file is not the regular, non-symlink file with the '
                                            'inode, mode and size of the Copy receipt; no launch or retry')
                        return
                else:
                    fallback = (not state.get('inline') and
                                build_run.helper_absent(receipt.get('result'), build_run.HELPER))
                if (state['check'] == 'full' and not fallback and
                        receipt.get('result') != state['preparation'][state['step']][1]):
                    reason = build_run.check_failure(receipt.get('result'), state['receipt']['sha256'])
                    self.fail_build_run(f'Run check failed: {reason}; no launch or retry')
                    return
                if (self._build_copy_receipt is not state['receipt'] or
                        self.workbench.source_revision != state['revision'] or
                        c.live_controls is not state['controls'] or guided is not state['guided'] or
                        (self.control.generation != state['generation'] and
                         not (guided is not None and guided is state['guided'])) or
                        c.closing or c.model.status.mode != 'linux' or c.model.status.health != 'ok' or
                        c.session.status.mode != 'linux' or self._files_mode is not None or
                        (job and (job['error'] or job['state'] == 'cancelling'))):
                    self.fail_build_run('Run preparation binding changed or cancelled; no launch or retry')
                    return
                try:
                    # Saved/external executables were validated off-thread at
                    # confirmation. Their one-shot validation flag has expired;
                    # selection revision and the guest digest bind this handoff.
                    if not (self.workbench.saved_id or self.workbench.selected_executable is not None):
                        self.require_current_build()
                    if fallback:
                        # Older image: the same check, typed inline, exactly once.
                        state.update(inline=True, preparation=build_run.preparation(
                            state['receipt']['path'], state['receipt']['sha256'], inline=True))
                        self.controller.model.log.append(f'Run check helper {build_run.HELPER} absent; typing the inline check')
                    else:
                        state['step'] += 1
                    self.submit_build_run_step()
                except (OSError, ValueError, RuntimeError) as exc:
                    self.fail_build_run(f'Run preparation stopped: {exc}; no launch or retry')
                return
            receipt = c.results.get('input')
            if receipt is not None and receipt.get('error') is None and receipt.get('result') == len(state['payload']):
                if job:
                    job['result'] = {'status': 'command sent', 'command': state['command'], 'check': state['check'],
                                     'bytes': len(state['payload']), 'sha256': state['receipt']['sha256'],
                                     'path': state['receipt']['path'], 'program_exit': 'not observed'}
                self._keyboard_run = None
                self.controller.model.log.append('Run: exact command and Enter sent by checked UART input; program exit not observed')
            else:
                if job:
                    job['error'] = {'code': 'unresolved', 'message': 'UART input did not return exact byte receipt; never replay automatically'}
                self._keyboard_run = None
                self.note_error('Run input result uncertain; inspect the FPGA shell before another action')

        def refresh_files(self):
            remote = self.workbench.remote
            status = self.q('#file-status', Static)
            child = self.q('#child-status', Static)
            bar = self.q('#progress', ProgressBar)
            if remote is None:
                if self._screen is not None and self._screen.get('stage') == 'uploading':
                    message = 'Preparing Files: uploading helper. Keep this operation running.'
                elif self._files_mode is not None:
                    message = 'Files: ' + self._files_mode['stage']
                else:
                    message = 'Offline · Browse FPGA from a ready Linux shell.'
                status.update(message)
                child.update('Child: none')
                bar.update(total=1, progress=0)
                busy_file = busy_child = True
                if self._files_rows:  # a detached remote leaves no listing behind
                    self.q('#files-table', DataTable).clear()
                    self._files_rows = []
                    self._files_rendered = []
            else:
                status.update(remote.file_status)
                child.update('Child: ' + remote.child_status)
                copy = self.copy_progress()
                t = remote.transfer
                if copy:
                    status.update(copy['message'])
                    bar.update(total=copy['total'], progress=copy['current'] or 0)
                    bar.show_percentage = False  # the shared label floors measured payload percent
                elif t and t['total']:
                    bar.show_percentage = True
                    bar.update(total=t['total'], progress=t['acknowledged'])
                else:
                    bar.update(total=1, progress=1 if remote.uploaded or remote.download else 0)
                busy_file = remote.file_open or remote.file_steps is not None or remote.file_pending is not None or remote.file_fault
                busy_child = remote.child_steps is not None or remote.child_pending is not None or remote.child_fault
                requested = self.q('#fs-path', Input).value.strip() or '/'
                rows = ([os.fsdecode(name) for name in remote.entries]
                        if remote.listed_path == requested else [])
                rendered = [('☑' if name in self.workspace.checked['fpga'] else '☐', name) for name in rows]
                if rendered != self._files_rendered:
                    table = self.q('#files-table', DataTable)
                    cursor = table.cursor_row
                    table.clear()
                    for row in rendered:
                        table.add_row(*row)
                    self._files_rows = rows
                    self._files_rendered = rendered
                    if cursor is not None and rows:
                        table.move_cursor(row=min(cursor, len(rows)-1))
                    if self._highlight in rows:     # the file a send just published: land the cursor on it
                        table.move_cursor(row=rows.index(self._highlight))
                        self._highlight = None
            self.q('#files-start', Button).disabled = not self.can_start_files()
            self.q('#files-finish', Button).disabled = (self._files_mode is None or self._files_mode['stage'] != 'active'
                                                        or self._copy is not None or self._delete is not None)
            if remote is not None:
                busy_file = busy_file or not remote.controls.file_ready
            selected = self.selected_file()
            for name, disabled in (('files-refresh', busy_file), ('files-open', busy_file or remote is None), ('files-up', busy_file or remote is None),
                                   ('files-upload', busy_file or self.workbench.result is None),
                                   ('files-upload-data', busy_file or self.workbench.browser.selected_data is None),
                                   ('files-download', busy_file or not selected), ('files-delete', busy_file or not selected),
                                   ('files-copy', busy_child or not selected), ('files-run-copy', busy_child or not selected),
                                   ('files-run', busy_child or remote is None or remote.child_state is None),
                                   ('files-cancel', remote is None or not (remote.file_open or remote.file_pending is not None)),
                                   ('files-preview', remote is None or remote.download is None or self.workbench.busy)):
                self.q(f'#{name}', Button).disabled = bool(disabled)
            self.q('#copy-results', Static).update(self.workspace.progress)
            self.q('#host-open', Button).disabled = self.host_entry() is None or self.host_entry().kind != 'directory' or self.workbench.busy
            self.q('#host-up', Button).disabled = self.workbench.browser.directory == self.workbench.browser.root or self.workbench.busy
            self.q('#files-copy-to-fpga', Button).disabled = not (self.workspace.active == 'host' and self.workspace.selected()) or self._copy is not None or self._delete is not None
            self.q('#files-copy-to-host', Button).disabled = not (self.workspace.active == 'fpga' and self.workspace.selected() and remote is not None) or self._copy is not None or self._delete is not None
            self.q('#files-preview-source', Button).disabled = len(self.workspace.selected()) != 1
            self.q('#files-delete-selected', Button).disabled = not bool(self.workspace.selected()) or self._copy is not None or self._delete is not None

        def selected_file(self):
            table = self.q('#files-table', DataTable)
            if not self._files_rows or table.cursor_row is None or table.cursor_row >= len(self._files_rows):
                return None
            name = self._files_rows[table.cursor_row]
            return None if name in ('.', '..') else name

        # ----- actions -----
        def note_error(self, text):
            self.last_error = text
            self.controller.model.log.append('ERROR ' + text)

        def files(self, text):
            try:
                self.guest_command(text)
                self.last_error = ''
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self.note_error(str(exc))

        def guest_command(self, text):
            if text.partition(' ')[0] in ('delete-guest', 'rm'):
                # A queued guest delete can remove the copied executable. Keep
                # Run unavailable even if the later completion is uncertain.
                self._build_copy_receipt = None
            self.workbench.remote_command(text)

        def confirmed_files(self, text, remote, session):
            if (session is not self.controller.session or remote is not self.workbench.remote
                    or remote is None or not remote.controls.file_ready):
                self.note_error('Files confirmation expired: Session changed'); return
            self.files(text)

        def needs_connect_dialog(self):
            return not (self.controller.port and self.controller.output)

        def open_connect_dialog(self, command='/connect'):
            """Connect without a configured port: the same form; the primary action is the connect
            that was asked for (`/connect-passive` stays read-only and never syncs)."""
            if self.screen is self.base:
                self.push_screen(SetupScreen(self.current_settings(), self.settings_done, command=command))

        def current_settings(self):
            data = setup.load()
            c = self.controller
            if c.port:
                data['port'] = c.port
            if getattr(c, 'windows_python', None):
                data['windows_python'], data['transport'] = c.windows_python, 'Native Windows Python (COM port)'
            elif c.port:
                data['transport'] = 'Direct serial (/dev/tty...)'
            if c.prompt:
                data['prompt'] = c.prompt
            if c.helper:
                data['helper'] = c.helper
            data.update(c.jtag_settings)
            return data

        def action_settings(self):
            if self.screen is self.base:
                self.push_screen(SetupScreen(self.current_settings(), self.settings_done))

        def action_doctor(self):
            if self.screen is self.base:
                self.run_doctor()

        def run_doctor(self):
            """Snapshot on the UI loop; bounded git/Herdr work in an owned job."""
            from types import SimpleNamespace
            settings = self.current_settings_cached()
            root = SCRIPT_ROOT
            try:
                # repo_facts is filled by the worker. This call snapshots the
                # app's live objects while no other UI action can mutate them.
                data = doctor.bundle(self.controller, self.workbench, settings, root,
                                     chips=self.chips, history=self.history, sof=self._sof,
                                     run=lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout=''))
            except (OSError, ValueError, core.ConsoleError) as exc:
                self.note_error('Doctor: bundle not written: ' + str(exc)); return
            def work(cancelled):
                messages, plan = [], None
                if cancelled.is_set():
                    return None, messages, 'Doctor cancelled before bundle creation'
                data['repo'] = doctor.repo_facts(root)
                paths = doctor.write_bundle(data, root)
                messages.append(f"Doctor: bundle {paths['bundle']} (summary {paths['summary']})")
                if cancelled.is_set():
                    return paths, messages, 'Doctor cancelled before crewmate launch'
                harness = settings.get('doctor_harness') or 'codex'
                text = doctor.prompt(paths['bundle'], root / doctor.SKILL_PATH, doctor.AUTHORITY_RULE)
                try:
                    plan = doctor.launch_plan(doctor.workspace_id(), root, paths['stamp'], harness, text)
                    result = doctor.launch(plan)
                except (OSError, ValueError) as exc:
                    pane = getattr(exc, 'pane_id', None)
                    manual = doctor.manual_command(plan, pane) if plan else doctor.manual_command(
                        doctor.launch_plan('<workspace>', root, paths['stamp'], harness, text))
                    return paths, messages, f'Doctor: crewmate not launched ({exc}); run manually: {manual}'
                messages.append(f"Doctor: tab {result['tab_id']} pane {result['pane_id']} agent {result['agent']} ({harness}) — "
                                'it diagnoses and asks board questions in its own pane')
                return paths, messages, None
            self.control.tracker.start_background('doctor', work)

        def run_script_doctor(self):
            """Start the deterministic in-TUI doctor (Doctor group, /doctor script), or show the running one."""
            if self._script is not None and not self._script['run'].done:
                self.show_script_doctor(); return
            io = script_doctor.AppIO(self, self.ask_script_doctor)
            self._script = {'run': script_doctor.Run(), 'io': io, 'reported': set(), 'paths': None, 'writing': False}
            self.controller.model.log.append('Script Doctor: started — software repairs run now; every board action is asked first')
            self.show_script_doctor()

        def show_script_doctor(self):
            if not any(isinstance(s, ScriptDoctorScreen) for s in self.screen_stack):
                self.push_screen(ScriptDoctorScreen())

        def ask_script_doctor(self, question):
            self.controller.model.log.append(f"Script Doctor: {question['stage']}: asking — {question['label']}")
            state = self._script
            def answered(choice):
                if self._script is not state or state['run'].phase != 'asking':
                    return
                self.controller.model.log.append(f"Script Doctor: {question['stage']}: owner answered {choice}")
                state['run'].answer(choice, state['io'])
            self.push_screen(DoctorQuestionScreen(question, answered))

        def stop_script_doctor(self):
            state = self._script
            if state is not None and not state['run'].done:
                self.controller.model.log.append('Script Doctor: stop requested')
                for screen in [s for s in self.screen_stack if isinstance(s, DoctorQuestionScreen)]:
                    screen.answered = True
                    screen.dismiss()
                state['run'].stop(state['io'])

        def advance_script_doctor(self):
            state = self._script
            if state is None or state['paths'] is not None or state['writing']:
                return
            run = state['run']
            try:
                run.step(state['io'])
            except Exception as exc:           # the run fails closed; nothing is retried
                run.stage['observed'] += f' — Script Doctor error: {exc}'
                run._finish('failed')
            for n, stage in enumerate(run.stages):
                key = (n, stage['result'])
                if stage['result'] not in ('pending', 'running') and key not in state['reported']:
                    state['reported'].add(key)
                    self.controller.model.log.append(f"Script Doctor: {script_doctor.checklist(run)[n]}")
            if run.done:
                self.finish_script_doctor()

        def finish_script_doctor(self):
            """script.json + SUMMARY.md beside the AI Doctor's bundles, written by an owned background job."""
            state, root = self._script, SCRIPT_ROOT
            state['writing'] = True
            s = self.controller.model.status.as_dict()
            status = {k: s.get(k) for k in ('connection', 'mode', 'health', 'fault', 'port', 'baud')}
            chips, settings = list(self.chips), dict(self.current_settings_cached())
            run = state['run']
            def work(cancelled):
                data = script_doctor.report(run, repo=doctor.repo_facts(root), status=status, chips=chips, settings=settings)
                paths = script_doctor.write(data, root)
                state['paths'] = paths
                return paths, [f"Script Doctor: {script_doctor.outcome_text(run.outcome)} — {paths['script']} "
                               f"(summary {paths['summary']})"], None
            self.control.tracker.start_background('script-doctor', work)

        def settings_done(self, data, connect, first=False, command='/connect'):
            """Form result: None = cancelled (Quit only on the first screen; Settings/Connect forms just
            close); otherwise persist, apply exactly what the CLI flags would set, and connect if asked:
            `/connect` through the bridge gating with one sync chained, `/connect-passive` read-only."""
            if data is None:
                if first and self.controller.session is None and not self.controller.busy:
                    self.exit()
                return
            try:
                setup.save(data)
            except (ValueError, OSError) as exc:
                self.note_error('settings not saved: ' + str(exc))
            self.apply_settings(data)
            if not connect:
                return
            if command == '/connect-passive':
                self.submit_command('/connect-passive')
                return
            self._sync_pending = True
            self.action_bridge('connect')
            if not self.controller.busy:  # refused by the bridge gating or by the Controller: no sync
                self._sync_pending = False

        def apply_settings(self, data):
            c = self.controller
            native = data['transport'].startswith('Native')
            if data['transport'] != 'Start disconnected':
                c.port, c.model.status.port = data['port'], data['port']
            c.windows_python = data['windows_python'] if native else ''
            baud = getattr(c, 'initial_baud', 2000000)
            c.opener = ((lambda p, py=data['windows_python']: core.WindowsSerial(py, p, baud=baud))
                        if native else (lambda p: core.open_port(p, baud=baud)))
            if not c.output:
                c.output = setup.fresh_output()
            c.prompt, c.helper = data['prompt'], data['helper'] or None
            c.jtag_settings = {k: data[k] for k in (*setup.JTAG_KEYS, 'quartus_bin', 'windows_python', 'wsl_distro')}
            c.console_input = data.get('console_input', 'legacy')
            wb = self.workbench
            # The listing directory is fixed at start (CLI override or the drop box, make()); settings only carry the manifest.
            if str(wb.manifest or '') != data['sdk_manifest']:
                wb.manifest = Path(data['sdk_manifest']) if data['sdk_manifest'] else None
                wb.plan = wb.result = None

        def configure_and_connect(self, port, python, output, command='/connect'):
            """Kept for callers that already hold the three CLI values (tests, CLI live)."""
            data = dict(setup.DEFAULTS, transport='Native Windows Python (COM port)' if python else 'Direct serial (/dev/tty...)',
                        port=port, windows_python=python)
            self.controller.output = output
            self.apply_settings(data)
            if command == '/connect':
                self.action_bridge('connect')
            else:
                self.submit_command(command)

        # Files selects one explicit backend under the same serial owner. Each boundary
        # consumes a fresh worker result; UI status alone never proves handback.
        def can_start_files(self):
            c, st = self.controller, self.controller.model.status
            return (self._files_mode is None and self._screen is None and not c.closing
                    and not c.live_blocked and st.connection == 'connected'
                    and ((st.mode == 'bridge' and self.live_session() and st.health in ('ok', 'busy')
                          and getattr(c.session, 'bridge_shell_safe', False)
                          and c.live_controls is not None and not c.live_controls.pending())
                         or (st.mode == 'linux' and st.health == 'ok' and not c.busy)))

        def start_files_mode(self, *, checked_sync=False):
            if not self.can_start_files():
                self.note_error('Files needs a healthy Linux prompt or active bridge'); return
            settings = self.current_settings()
            manifest = settings.get('sdk_manifest', '')
            backend = settings.get('files_backend', 'mailbox')
            if checked_sync and backend != 'mailbox':
                raise ValueError('Files backend changed; guided Copy requires mailbox Files')
            if backend == 'relay' and not manifest:
                self.note_error('Files needs the SDK manifest to verify the relay'); return
            c = self.controller
            c.pending_program = None
            self._send = None
            self.exit_keyboard()
            c.console_input = settings.get('console_input', 'legacy')
            bridge = c.model.status.mode == 'bridge'
            self._files_mode = {'stage': 'pausing' if bridge else 'syncing',
                                'resume': bridge, 'manifest': manifest, 'backend': backend, 'session': c.session,
                                'bridge_controls': c.live_controls, 'token': c.bridge_info.get('token'),
                                'started': c.results['sync']['at'] if checked_sync else time.monotonic()}
            if not checked_sync:
                c.results.pop('sync', None)
            c.results.pop('workbench', None)
            c.results.pop('mailbox-files', None)
            self.workbench.remote = None
            if bridge:
                c.results.pop('bridge', None)
                c.live_controls.exit.set()
                c.model.log.append('Files: pausing bridge VGA / keyboard; waiting for acknowledged release')
            elif not checked_sync:
                self.submit_command('/sync')

        def finish_files_mode(self):
            if self._files_mode is None or self._files_mode['stage'] != 'active':
                self.note_error('Files transition has not completed'); return
            if self._copy is not None or self._delete is not None:
                self.note_error('Finish the current copy or delete review before leaving Files'); return
            remote = self.workbench.remote
            if remote and (remote.file_open or remote.file_steps is not None or remote.file_pending is not None or
                           remote.child_steps is not None or remote.child_pending is not None or
                           remote.child_state is not None):
                self.note_error('Finish or cancel the file/child operation before leaving Files'); return
            self.push_screen(ConfirmScreen('Finish Files?',
                'Checked Files closure and bridge release must complete before VGA can resume. No input is replayed.',
                lambda state=self._files_mode: self.confirm_finish_files(state)))

        def confirm_finish_files(self, state):
            if state is not self._files_mode:
                self.note_error('Finish confirmation expired'); return
            if self.controller.session is not state['session']:
                self.invalidate_files_session(); return
            self.action_live_exit()

        def invalidate_files_session(self):
            self.exit_keyboard()
            self.controller.pending_program = None
            self._send = None
            self._screen = None
            remote = self.workbench.remote
            if remote is not None:
                remote.controls.close_files()
            self.workbench.remote = None
            self._files_mode = None
            self.controller.model.log.append('Files workflow invalidated: Session changed; start explicitly on the checked new session')

        def advance_files_mode(self):
            state = self._files_mode
            if state is None:
                return
            c, st = self.controller, self.controller.model.status
            if c.session is not state['session']:
                self.invalidate_files_session()
                return
            if c.live_blocked or st.health in ('faulted', 'quarantined'):
                c.pending_program = None
                self._send = None
                if self.workbench.remote is not None:
                    self.workbench.remote.controls.close_files()
                    self.workbench.remote = None
                self._screen = None
                state['stage'] = ('blocked; shell sync unproven' if state['stage'] == 'syncing' and not c.live_blocked
                                  else 'blocked; handback unproven')
                return
            stage = state['stage']
            guided_job = self.control.jobs.get((self._guided or {}).get('_control_job'))
            if guided_job and guided_job['state'] == 'cancelling' and stage == 'syncing':
                return
            if stage == 'pausing' and not c.busy:
                result = c.results.get('bridge')
                if (not result or result['error'] or not result['result'].get('released')
                        or not state['token'] or result['result'].get('token') != state['token']
                        or c.live_controls is not state['bridge_controls']
                        or result.get('at', 0) < state['started']):
                    state['stage'] = 'blocked; bridge release unproven'; return
                state['bridge_released'] = True
                if st.mode != 'linux':
                    state['stage'] = 'blocked; foreground may still be running'; return
                state['stage'] = 'syncing'
                self.submit_command('/sync')
            elif stage == 'syncing' and not c.busy:
                result = c.results.get('sync')
                if not result:
                    return
                if result['error'] or result.get('at', 0) < state['started'] or st.mode != 'linux' or st.health != 'ok':
                    state['stage'] = 'blocked; shell sync unproven'; return
                state['stage'] = 'launching'
                if state.get('backend') == 'mailbox':
                    from . import n2l_mailbox_session, n2l_workbench_wire, n2l_workbench_child_wire
                    controls = n2l_mailbox_session.MailboxControls()
                    c.live_controls = controls
                    self.workbench.attach_remote(controls, n2l_workbench_wire, n2l_workbench_child_wire)
                    c.submit('mailbox-files')
                else:
                    self.start_relay_build(state['manifest'])
            elif stage == 'launching' and self._screen is None:
                remote = self.workbench.remote
                if st.mode in ('live', 'files') and remote is not None and remote.controls.file_ready:
                    state['stage'] = 'active'
                    state['relay_controls'] = c.live_controls
                    c.model.log.append('Files ready; bridge VGA / keyboard paused. Finish Files returns after checked handback.')
                elif not c.busy:
                    # Cancelled activation leaves a checked shell; resuming still
                    # requires an explicit action, never implicit retry/reclaim.
                    state['stage'] = 'activation cancelled; Linux shell retained'
                    self._files_mode = None
            elif stage in ('active', 'returning') and not c.busy:
                result = c.results.get('mailbox-files' if state.get('backend') == 'mailbox' else 'workbench')
                if (not result or result['error'] or st.mode != 'linux' or st.health != 'ok'
                        or result.get('at', 0) < state['started']
                        or c.live_controls is not state.get('relay_controls')):
                    state['stage'] = 'blocked; Files handback unproven'; return
                self.workbench.remote = None
                self._files_mode = None
                if state['resume']:
                    c.model.log.append('Files handback verified; resuming bridge VGA / keyboard')
                    self.submit_command('/bridge')

        # ----- Start screen: relay build -> guest check -> (upload offer | plan + one confirm) -----
        def can_start_screen(self):
            c, s = self.controller, self.controller.model.status
            return (s.connection == 'connected' and s.health == 'ok' and not c.busy
                    and (s.mode == 'linux' or (s.mode == 'unknown' and c.session is not None and c.session.can_bridge()))
                    and not self.live_session() and self._screen is None and self._files_mode is None and not getattr(c, 'live_blocked', False))

        def action_start_screen(self):
            if self.screen is self.base:
                self.start_screen()

        def start_screen(self):
            """One click from a synced Linux prompt to the live screen. Nothing reaches the guest
            until the checked presence command; the relay launch still needs one explicit confirm."""
            if not self.can_start_screen():
                s = self.controller.model.status
                why = ('a relay is already live' if self.live_session() else
                       'connect and sync first (Connect & sync)' if s.connection != 'connected' or s.mode != 'linux' else
                       'the console is busy or faulted')
                self.note_error('Start screen: ' + why); return
            data = self.current_settings()
            if not data.get('sdk_manifest') and self.controller.bridge_present is not True:
                # The bridge path needs no SDK; the relay path does. Unprobed: probe first, then decide.
                if self.controller.bridge_present is False:
                    self.note_error('Start screen needs the SDK (Settings -> SDK manifest) to build the relay'); return
            self.controller.console_input = data.get('console_input', 'legacy')
            self._timing.setdefault('screen', time.monotonic())
            if self.controller.bridge_present is None:
                # Path rule: bridge for raw memory and keys when PING answers, relay otherwise
                self._screen = {'session': self.controller.session, 'stage': 'probe', 'manifest': data.get('sdk_manifest', ''), 'log': [], 'until': time.monotonic() + 8.0}
                self.controller.model.log.append('Start screen: asking the hardware bridge (PING) …')
                self.submit_command('/bridge-probe')
                return
            self.screen_after_probe(data.get('sdk_manifest', ''))

        def screen_after_probe(self, manifest):
            if self.controller.bridge_present:
                self._screen = None
                self.controller.model.log.append('Start screen: bridge present — mirroring VGA text through the bridge, no relay')
                self.submit_command('/bridge')
                return
            if not manifest:
                self._screen = None
                self.note_error('Start screen: no bridge answered and the relay needs the SDK (Settings -> SDK manifest)'); return
            if getattr(self.controller, 'prompt_noise', False):
                # The unanswered PING reached the shell as 16 bytes of noise (n2l_bridge_session.probe): abort that
                # line (Ctrl-C), drain its echo, then prove the prompt with the exact-echo /sync before any command.
                self._screen = {'session': self.controller.session, 'stage': 'resync', 'manifest': manifest, 'log': [], 'steps': ['/key 03', '/listen 0.5', '/sync']}
                self.controller.model.log.append('Start screen: no bridge answered — clearing the PING noise from the Linux prompt and re-syncing …')
                return
            self.start_relay_build(manifest)

        def start_relay_build(self, manifest):
            self._screen = {'session': self.controller.session, 'stage': 'build', 'manifest': manifest, 'log': []}
            self.controller.model.log.append('Preparing checked relay from source with the SDK …')
            import threading
            state = self._screen
            def work():
                try:
                    state['result'] = relay.build(state['manifest'], log=state['log'].append)
                except Exception as exc:  # old completions stay with their old workflow
                    state['error'] = str(exc)
            threading.Thread(target=work, name='n2l-relay-build', daemon=True).start()

        def advance_screen(self):
            st = self._screen
            if not st:
                return
            c, model = self.controller, self.controller.model
            if st.get('session') is not c.session:
                self.invalidate_files_session(); return
            if st['stage'] == 'probe':
                if c.busy:
                    return
                if c.bridge_present is None:          # queued, not yet run — or refused / faulted
                    if time.monotonic() < st['until']:
                        return
                    self._screen = None; self.note_error('Start screen: bridge probe did not complete'); return
                self.screen_after_probe(st['manifest']); return
            if st['stage'] == 'resync':
                if c.busy:
                    return
                if model.status.health == 'faulted':
                    self._screen = None; self.note_error('Start screen: the Linux prompt could not be re-synced after the bridge probe — see the transcript'); return
                if st['steps']:
                    self.submit_command(st['steps'].pop(0)); return
                if getattr(c, 'prompt_noise', False) or model.status.mode != 'linux' or model.status.health != 'ok':
                    self._screen = None; self.note_error('Start screen: the Linux prompt is not synced after the bridge probe'); return
                self.start_relay_build(st['manifest']); return
            if st['stage'] == 'build':
                if 'error' in st:
                    self._screen = None; self.note_error('relay build failed: ' + st['error']); return
                if 'result' not in st:
                    return
                r = st['result']
                model.log.append(f"relay ready: {r['bytes']} B, sha256 {r['sha256'][:16]}… ({'cache' if r.get('seconds') is None else str(r['seconds']) + ' s'})")
                st['stage'] = 'check'; st['tag'] = 'N2LCHK' + uuid.uuid4().hex[:8]
                try:  # tagged so the answer is found from the end even when the transcript is at its 2000-line cap
                    c.command(f"echo {st['tag']}; test -f {r['guest']} && sha256sum {r['guest']} || echo N2L_RELAY_MISSING; echo {st['tag']}END")
                except (core.ConsoleError, ValueError) as exc:
                    self._screen = None; self.note_error('Start screen: guest check refused: ' + str(exc))
                return
            if st['stage'] == 'check':
                if c.busy:
                    return
                lines = model.output
                ends = [i for i, line in enumerate(lines) if line.strip() == st['tag'] + 'END']
                starts = [i for i, line in enumerate(lines) if line.strip() == st['tag']]
                text = '\n'.join(lines[starts[-1] + 1:ends[-1]]) if ends and starts and starts[-1] < ends[-1] else ''
                r = st['result']
                if r['sha256'] in text:
                    st['stage'] = 'plan'
                    try:
                        c.command(f"/workbench {r['artifact']} {r['sha256']} {r['guest']}")
                    except (core.ConsoleError, ValueError) as exc:
                        self._screen = None; self.note_error('Start screen: relay plan refused: ' + str(exc)); return
                    digest = c.pending_program[1]['confirmation']
                    st['digest'] = digest
                    self.push_screen(ConfirmScreen(
                        'Start Files with bridge VGA / keyboard paused?' if self._files_mode else 'Start the Linux screen?',
                        f"Launches the relay on the guest ({r['guest']}, sha {r['sha256'][:16]}…, keyboard contract "
                        f"{c.console_input}); plan digest {digest[:16]}… — the same /confirm the CLI would need. " +
                        ('Files starts with no child running. Finish Files checks handback before resuming the bridge.' if self._files_mode else
                         'Typing then goes to Linux; Return to shell ends it.'), lambda state=st: self.confirm_screen(state)))
                elif 'N2L_RELAY_MISSING' in text or text.strip():  # a relay with another sha is also "missing"; the upload replaces it
                    st['stage'] = 'upload-offer'
                    minutes = relay.UPLOAD_ESTIMATE_MINUTES
                    self.push_screen(ConfirmScreen(
                        'The guest has no relay — upload it now?',
                        f"No matching relay at {r['guest']} ({r['bytes']} B; a different build there is replaced). Uploading it through the shell takes "
                        f"about {minutes} minutes at 115200 baud (current-rate timing unmeasured) and must not be interrupted; afterwards press Start screen again. "
                        'Cancel keeps everything as it is.', lambda state=st: self.upload_relay(state)))
                else:
                    self._screen = None; self.note_error('Start screen: no answer from the guest presence check')
                return
            if st['stage'] in ('plan', 'upload-offer'):
                if self.screen is self.base and not st.get('confirmed') and not self.control.pending:
                    self._screen = None  # the modal was cancelled
                    c.pending_program = None  # the /workbench plan is dropped too: nothing is left half-armed
                    model.log.append('Start screen cancelled; nothing was launched.')
                return
            if st['stage'] == 'launching':
                if self.live_session():
                    model.log.append('Screen live: the VGA mirror is on tab 3 (K or a click on it = keyboard mode, Ctrl-] leaves; Return ends the mirror).')
                    self._screen = None
                elif model.status.health == 'faulted' or (not c.busy and not c.pending_program and not self.live_session()):
                    self._screen = None
                    self.note_error('Start screen: the relay did not come up — see the transcript')
                return
            if st['stage'] == 'uploading':
                if not c.busy:
                    self._screen = None
                    model.log.append('Relay upload finished: press Start screen again to launch it.')

        def confirm_screen(self, expected=None):
            st = self._screen
            if expected is not None and st is not expected:
                self.note_error('Relay confirmation expired'); return
            if not st or st['stage'] != 'plan':
                return
            if st.get('session') is not self.controller.session:
                self.invalidate_files_session(); return
            st['confirmed'] = True
            try:
                self.controller.command('/confirm ' + st['digest'])
                st['stage'] = 'launching'
            except (core.ConsoleError, ValueError) as exc:
                self._screen = None; self.note_error('Start screen: ' + str(exc))

        def upload_relay(self, expected=None):
            st = self._screen
            if expected is not None and st is not expected:
                self.note_error('Relay upload confirmation expired'); return
            if not st or st['stage'] != 'upload-offer':
                return
            if st.get('session') is not self.controller.session:
                self.invalidate_files_session(); return
            r = st['result']
            st['confirmed'] = True
            try:
                self.controller.command(f"/upload-workbench {r['artifact']} {r['sha256']} {r['guest']}")
                self.controller.command('/confirm ' + self.controller.pending_program[1]['confirmation'])
                st['stage'] = 'uploading'
                self.controller.model.log.append('Relay upload started (bounded shell transfer); progress in the transcript.')
            except (core.ConsoleError, ValueError) as exc:
                self._screen = None; self.note_error('Start screen: upload refused: ' + str(exc))

        # ----- drop box: Send as is | Compile and send -> (plan -> build ->) one confirm -> the Files upload path -----
        def send_refusal(self):
            """Why a send cannot start now, or None. Same wording style as the Start screen refusals; the
            file-type gating is the button's, so this covers the connection, the session and the channel."""
            s, wb = self.controller.model.status, self.workbench
            if s.connection != 'connected' or s.mode not in ('linux', 'live', 'files'):
                return ('start Files to pause the bridge and enable transfers' if s.mode == 'bridge' else 'connect and sync first (Connect & sync)')
            if wb.remote is None:
                return 'no Files service yet (Connect & sync, then Start Files)'
            r = wb.remote
            if not r.controls.file_ready:
                return 'Files capabilities are not ready'
            if r.file_fault or r.file_open or r.file_steps is not None or r.file_pending is not None:
                return 'a file job is pending or faulted; wait for it or press Cancel (K)'
            if self._send is not None:
                return 'a send is already in progress'
            return None

        def host_send(self, entry):
            """Send as is: the drop-box file unchanged to /host/NAME (0600, read-only for Linux) through the
            existing `upload-data` path, after one confirmation that names the bytes and the sha256."""
            if entry is None or entry.kind != 'file':
                self.note_error('Send as is: pick a regular file in the drop box'); return
            why = self.send_refusal()
            if why:
                self.note_error('Send as is: ' + why); return
            wb = self.workbench
            try:
                wb.browser.select_data(entry.name)   # the same bounded NOFOLLOW snapshot Files :upload-data uses
            except host.WorkbenchError as exc:
                self.note_error('Send as is: ' + str(exc)); return
            guest = f'{GUEST_DROP}/{entry.name}'
            self._send = {'stage': 'confirm', 'kind': 'data', 'label': f'Send as is {entry.display}', 'source': entry.display,
                          'name': entry.name, 'guest': guest, 'bytes': wb.browser.selected_data_bytes,
                          'sha256': wb.browser.selected_data_sha256, 'remote': wb.remote, 'session': self.controller.session}
            self.push_screen(ConfirmScreen(
                f'Send {entry.display} as is to the board?',
                f"{wb.browser.selected_data_bytes} B, sha256 {wb.browser.selected_data_sha256[:16]}… -> {guest} "
                '(mode 0600: Linux reads it, never runs it; an existing name is refused, not replaced). Cancel sends nothing.',
                lambda state=self._send: self.confirm_send(state)))

        def host_compile(self, entry):
            """Compile and send: the C → ELF plan and build (same argv, same validate_elf) on the drop-box `.c`,
            then the same confirm + `upload` path as Put built ELF, landing at /host/STEM (0700)."""
            if entry is None or entry.kind != 'file' or not entry.name.endswith('.c'):
                self.note_error('Compile and send: pick a .c source in the drop box'); return
            wb = self.workbench
            if not wb.manifest:
                self.note_error('Compile and send needs the SDK (Settings -> SDK manifest)'); return
            if wb.busy:
                self.note_error('Compile and send: the local worker is busy (Cancel job J first)'); return
            why = self.send_refusal()
            if why:
                self.note_error('Compile and send: ' + why); return
            try:
                wb.browser.select(entry.name)
            except host.WorkbenchError as exc:
                self.note_error('Compile and send: ' + str(exc)); return
            wb.tab = 'Build'
            wb.action('plan')                        # the Build section's own Plan: fresh workdir/host-builds/<uuid>
            if not wb.busy:
                self.note_error('Compile and send: ' + wb.message); return
            stem = entry.name[:-2]
            self._send = {'stage': 'plan', 'kind': 'elf', 'label': f'Compile and send {entry.display}', 'source': entry.display,
                          'name': stem, 'guest': f'{GUEST_DROP}/{stem}', 'remote': wb.remote, 'session': self.controller.session}

        def advance_send(self):
            st = self._send
            if not st:
                return
            wb, model = self.workbench, self.controller.model
            if st.get('session') is not self.controller.session or st.get('remote') is not wb.remote or wb.remote is None or not wb.remote.controls.file_ready:
                self._send = None
                self.note_error('Send confirmation invalidated: Files session changed'); return
            if st['stage'] in ('plan', 'build'):
                if wb.busy:
                    return
                if st['stage'] == 'plan':
                    if wb.plan is None:
                        self._send = None; self.note_error(f"{st['label']}: plan failed: {wb.message}"); return
                    wb.tab = 'Build'
                    wb.action('build')               # consumes the plan once, exactly as the B button does
                    if not wb.busy:
                        self._send = None; self.note_error(f"{st['label']}: build refused: {wb.message}"); return
                    st['stage'] = 'build'; return
                r = wb.result
                if r is None:
                    self._send = None; self.note_error(f"{st['label']}: build failed: {wb.message}"); return
                st.update(stage='confirm', bytes=r['bytes'], sha256=r['sha256'])
                model.log.append(f"{st['label']}: ELF validated, {r['bytes']} B, sha256 {r['sha256'][:16]}…")
                self.push_screen(ConfirmScreen(
                    f"Send the executable built from {st['source']} to the board?",
                    f"{r['bytes']} B, sha256 {r['sha256'][:16]}… -> {st['guest']} (mode 0700, read-only for Linux: "
                    'Copy out, then Run copy). Cancel keeps the build and sends nothing.', lambda state=self._send: self.confirm_send(state)))
                return
            if st['stage'] == 'confirm':
                if self.screen is self.base and not st.get('confirmed') and not self.control.pending:
                    self._send = None
                    model.log.append(f"{st['label']} cancelled; nothing was sent.")
                return
            if st['stage'] == 'uploading':
                r = wb.remote
                if r is None:
                    self._send = None; return        # the session went away; the transcript already says so
                if r.uploaded is not None and r.uploaded.get('path') == st['guest']:
                    self._send = None
                    model.log.append(f"Sent {st['source']} -> {st['guest']} ({r.uploaded['bytes']} B, sha256 {r.uploaded['sha256'][:16]}…)")
                    self._highlight = st['name']
                    self.q('#fs-path', Input).value = GUEST_DROP
                    self.files('list ' + GUEST_DROP)  # the Files section shows the new guest file
                elif r.file_fault or (r.file_steps is None and r.file_pending is None):
                    self._send = None; self.note_error(f"{st['label']}: {r.file_status}")

        def confirm_send(self, expected=None):
            st = self._send
            if expected is not None and st is not expected:
                self.note_error('Send confirmation expired'); return
            if not st or st['stage'] != 'confirm':
                return
            if st.get('session') is not self.controller.session or st.get('remote') is not self.workbench.remote or self.workbench.remote is None or not self.workbench.remote.controls.file_ready:
                self._send = None
                self.note_error('Send confirmation invalidated: Files session changed'); return
            st['confirmed'] = True
            self.workbench.tab = 'Files'
            command = (f"upload-data {shlex.quote(st['guest'])} 0600" if st['kind'] == 'data'
                       else f"upload {shlex.quote(st['guest'])} 0700")
            self.files(command)                      # the very command Put data file / Put built ELF issue
            if self.last_error:
                self._send = None; return
            st['stage'] = 'uploading'
            self.controller.model.log.append(f"{st['label']}: {command}")

        def settle_focus(self):
            """A section expanded this tick has no layout yet; focus its primary widget as soon as it has one."""
            if not self._focus_pending:
                return
            selector, ticks = self._focus_pending
            try:
                widget = self.q(selector)
            except NoMatches:
                self._focus_pending = None; return
            if widget.region.height > 0 and widget.display:
                widget.focus(); self._focus_pending = None
            elif ticks > 40:
                self._focus_pending = None
            else:
                self._focus_pending = (selector, ticks + 1)

        def chain_sync(self):
            """Connect & sync: the request is armed only while the connect worker runs; when it has
            landed (idle) it yields exactly one /sync if the session is connected and healthy, and is
            dropped otherwise (fault, refusal, connect error) — never retried."""
            if not self._sync_pending or self.controller.busy:
                return
            self._sync_pending = False
            s = self.controller.model.status
            if s.connection == 'connected' and s.health in ('ok', 'busy'):
                self.submit_command('/sync')

        def action_bridge(self, action):
            if action == 'connect' and self.needs_connect_dialog():
                self.open_connect_dialog(); return
            if action == 'connect':
                self._timing.setdefault('connect', time.monotonic())
            try:
                bridge_action(self.controller, action)
                self.last_error = ''
            except (core.ConsoleError, ValueError) as exc:
                self.note_error(str(exc))

        FILE_KEYS = {'p': 'files-preview-source', 'delete': 'files-delete-selected'}
        BUILD_KEYS = {'p': 'build-preview', 'b': 'build-build', 'j': 'build-cancel', 'c': 'build-copy-to-fpga', 'r': 'build-run'}

        def on_key(self, event):
            self.control.last_human = time.monotonic()
            """Single-key shortcuts mirror the buttons of the active tab: only outside a text box, only
            on the base screen, and only when the matching button is enabled, so a key can never do
            what a click could not."""
            if isinstance(self.focused, Input) or self.screen is not self.base:
                return
            active = self.q('#tabs', TabbedContent).active
            if active == 'vga' and event.key == 'k' and not self.keyboard:
                event.stop(); self.enter_keyboard(); return
            if active not in ('linux', 'build'):
                return
            if active == 'build':
                target = self.BUILD_KEYS.get(event.key)
            else:
                target = self.FILE_KEYS.get(event.key)
                if target is None and event.key in ('r', 'o', 'backspace'):
                    host_focused = getattr(self.focused, 'id', None) == 'host-table'
                    action = {'r': 'refresh', 'o': 'open', 'backspace': 'up'}[event.key]
                    target = ('host-' if host_focused else 'files-') + action
            if target is None:
                return
            if not self.q(f'#{target}', Button).disabled:
                event.stop()
                self.dispatch(target)

        # Terminal deliberately keeps the current focus: focusing the command box there would turn
        # the 1-4 / F-key shortcuts into typed text on start-up.
        # The VGA tab focuses the mirror itself (focus alone never enters keyboard mode; a click or K does),
        # so an Enter there cannot activate a strip chip or a button that still held focus from another tab.
        PRIMARY = {'linux': '#host-table', 'build': '#build-browser', 'vga': '#mirror'}

        def action_section(self, name):
            """Legacy section aliases reach the corresponding visible pane/tab."""
            if name not in SECTIONS:
                raise ValueError('unknown section')
            self.action_tab('build' if name == 'elf' else 'linux')
            if name == 'host' and not self.workbench.loaded and not self.workbench.busy:
                self.workbench.refresh()
            self._focus_pending = (SECTIONS[name], 0)

        def action_tab(self, pane):
            if pane in OLD_TABS:          # HOST / Build / Files are sections of the Linux tab
                self.action_section(OLD_TABS[pane]); return
            if pane not in TAB_IDS:
                raise ValueError('unknown tab')
            tabs = self.q('#tabs', TabbedContent)
            # A tab switch leaves keyboard mode through Mirror.on_blur: the click on a tab or button
            # moves focus off the mirror before this runs, and the tab digits cannot reach here while
            # the mode holds every key. Nothing to do for the mode here; the mirror keeps running.
            if tabs.active != pane and self._mounted_ok and self.focused is not None and tabs in self.focused.ancestors:
                # Focus must leave the pane being hidden first: Textual re-homes it onto the pane's next
                # focusable widget (e.g. the VGA Return button) and then follows it back to that tab.
                tabs.query_one('Tabs').focus()
            leaving_files = tabs.active == 'linux' and pane != 'linux'
            tabs.active = pane
            # The VGA tab hides the action row and command box (compact masthead); strip and status row stay
            # visible for status and tab navigation (owner decision 2026-09-23). Original note: (strip, status row, action row, command box; compact
            # masthead) so the 82x32 mirror, its status and controls fit a 120x40 terminal.
            self.set_class(pane == 'vga', 'vga-shown')
            self.set_class(pane == 'linux', 'files-shown')
            if pane != 'linux':
                self.remove_class('files-command')
            self.workbench.tab = {'terminal': 'Terminal', 'linux': 'Files', 'build': 'Build', 'vga': 'Terminal'}[pane]
            if pane == 'linux' and not self.workbench.loaded and not self.workbench.busy:
                self.workbench.refresh()
            if leaving_files and self._files_mode is not None and self._files_mode.get('stage') == 'active':
                self._leave_files_pending = True
            self.focus_primary(pane)

        def focus_primary(self, pane):
            """Keyboard parity: a freshly shown tab puts focus on its list or first action, so arrows,
            Enter and Tab work immediately without a mouse."""
            selector = self.PRIMARY.get(pane)
            if selector is None or not self._mounted_ok:
                return
            try:
                self.paint()  # gating first, so a button enabled by this very action can take focus
                if pane == 'build':
                    selector = '#build-browser'
                    target = self.q(selector)
                    if not target.display or target.disabled:
                        selector = '#build-sources'
                self.q(selector).focus()
            except NoMatches:
                pass

        def on_data_table_row_selected(self, event):
            """Enter/click toggles the visible checkbox; the other pane clears."""
            if event.data_table.id == 'build-browser':
                browser = self.workbench.source_browser
                if not 0 <= event.cursor_row < len(browser.entries):
                    return
                entry = browser.entries[event.cursor_row]
                self.control.emit('interaction', actor='tui', source='tui',
                                  action='build.browse-enter' if entry.kind == 'directory' else 'build.select-file',
                                  interaction=event.data_table.id)
                if entry.kind == 'directory':
                    self.source_browser_action('build.browse-enter', {'name': entry.name})
                else:
                    self.source_browser_action('build.select-file', {'path': str(browser.child(entry.name))})
            elif event.data_table.id == 'host-table':
                self.select_item('host', event.cursor_row)
            elif event.data_table.id == 'files-table':
                self.select_item('fpga', event.cursor_row)

        def select_item(self, side, index):
            if side == 'fpga' and not self._fpga_listing_current():
                raise ValueError('Browse the current FPGA folder before selecting')
            rows = self.workbench.entries if side == 'host' else self._files_rows
            if type(index) is not int or index < 0 or index >= len(rows):
                raise ValueError('selection outside visible file list')
            name = rows[index].name if side == 'host' else rows[index]
            self.workspace.toggle(side, name)
            self.workspace.progress = f"{len(self.workspace.selected())} selected on {'Host' if side == 'host' else 'FPGA'}"
            self.paint()

        def _fpga_listing_current(self):
            remote = self.workbench.remote
            return (remote is not None and remote.listed_path ==
                    (self.q('#fs-path', Input).value.strip() or '/'))

        def on_click(self, event):
            self.control.last_human = time.monotonic()

        def on_tabbed_content_tab_activated(self, event):
            if not self.screen_stack:
                return
            pane = event.pane.id if hasattr(event, 'pane') else str(event.tab.id).split('-')[-1]
            # Rapid CLI/view changes may leave an older activation queued.
            # Replaying it would switch back and generate another activation.
            if pane in TAB_IDS and pane == self.q('#tabs', TabbedContent).active:
                with self.control.context('system', 'view.tab'):
                    self.action_tab(pane)

        def action_live_exit(self):
            controls = self.controller.live_controls
            if self._files_mode is not None and self._files_mode['stage'] == 'active':
                self._files_mode['stage'] = 'returning'
            if controls is not None and self.controller.model.status.mode in ('live', 'bridge', 'files'):
                self.control.tracker.await_handback()
                controls.exit.set()
                self.controller.model.log.append(
                    'Bridge release requested; foreground exit is not inferred' if self.controller.model.status.mode == 'bridge'
                    else 'Live exit requested; stopping input before shell restoration')

        def action_quit_app(self):
            if self.live_session():
                self.note_error('Quit refused while the Linux screen is live: press Return (or Ctrl-]) and wait for the shell first')
                return
            self.exit()

        def action_help(self):
            if self.screen is self.base:  # one modal at a time; a modal's own keys stay its own
                self.push_screen(HelpScreen())

        def action_focus_command(self, prefix):
            """Typing / or : anywhere starts a command; inside the box the keys are ordinary text."""
            box = self.q('#command', Input)
            if self.q('#tabs', TabbedContent).active == 'linux':
                # Leaving Files would request STOP; expose its command input in
                # place so a ':' command can still address the active service.
                self.add_class('files-command')
            elif not box.display:
                self.action_tab('terminal')
            box.focus()
            box.value = prefix
            box.cursor_position = len(prefix)

        def action_sync(self):
            self.submit_command('/sync')

        def submit_command(self, text):
            if text.startswith(':'):
                self.files(text[1:])
                return
            if text.split()[0] in ('/connect', '/connect-passive') and self.needs_connect_dialog():
                self.open_connect_dialog(text.split()[0]); return
            if text.strip() == '/doctor':
                self.run_doctor(); return
            if text.split() == ['/doctor', 'script']:
                self.run_script_doctor(); return
            try:
                if not self.controller.command(text):
                    self.exit()
                self.last_error = ''
            except (core.ConsoleError, ValueError) as exc:
                self.note_error(str(exc))

        def on_input_submitted(self, event):
            if event.input.id == 'build-path':
                event.stop()
                self.control.emit('interaction', actor='tui', source='tui',
                                  action='build.browse-path', interaction=event.input.id)
                self.source_browser_action('build.browse-path', {'path': event.value})
                if not event.input.display:
                    self.q('#build-browser').focus()
                return
            text = event.value.strip()
            event.input.value = ''
            if event.input.id != 'command' or not text:
                return
            self.submit_command(text)

        def on_input_changed(self, event):
            if event.input.id == 'fs-path' and self._mounted_ok:
                remote = self.workbench.remote
                if remote is not None and remote.listed_path == (event.value.strip() or '/'):
                    return
                self.workspace.checked['fpga'].clear()
                if self.workspace.active == 'fpga':
                    self.workspace.active = None
                self._files_rows = []
                self._files_rendered = []
                self.q('#files-table', DataTable).clear()

        def close_preview(self):
            if self.workbench.preview is not None:
                if self.workbench.busy and self.workbench.active_operation == 'Preview':
                    self.workbench.cancelled.set()  # discard only this preview's pending read
                self.workbench.preview = None
            if isinstance(self.screen, PreviewScreen):
                self.pop_screen()

        def on_button_pressed(self, event):
            if event.button.id in ('build-up', 'build-prev', 'build-next'):
                event.stop()
                self.control.emit('interaction', actor='tui', source='tui',
                                  action='build.browse-up' if event.button.id == 'build-up' else 'build.browse-page',
                                  interaction=event.button.id)
                if event.button.id == 'build-up':
                    self.source_browser_action('build.browse-up')
                else:
                    offset = self.workbench.source_browser.offset
                    self.source_browser_action('build.browse-page',
                        {'offset': max(0, offset + (100 if event.button.id == 'build-next' else -100))})
                return

            bid = event.button.id or ''
            if bid != 'vga-keyboard':
                self._keyboard_blur_pending = False
            if bid in ('group-left', 'group-right'):
                self.control.emit('interaction', actor='tui', source='tui', action='unknown', interaction=bid)
                self.move_group_window(-1 if bid == 'group-left' else 1)
                return
            if bid.startswith('group-'):
                self.control.emit('interaction', actor='tui', source='tui', action='unknown', interaction=bid)
                self.open_group(bid[6:]); return
            if bid == 'vga-detail':
                self.control.emit('interaction', actor='tui', source='tui', action='unknown', interaction=bid)
                self.open_group('vga'); return
            if bid == 'vga-keyboard':
                # A mouse click blurs Mirror before Button.Pressed. Blur has already left keyboard
                # mode, so consume that click instead of treating it as a request to re-enter.
                if self._keyboard_blur_pending:
                    self._keyboard_blur_pending = False
                    self.control.emit('interaction', actor='tui', source='tui', action='input.leave', interaction=bid)
                    return
                self.control.emit('interaction', actor='tui', source='tui',
                                  action='input.leave' if self.keyboard else 'input.enter', interaction=bid)
                try:
                    self.control.invoke('input.leave' if self.keyboard else 'input.enter', {})
                except ControlError as exc:
                    self.note_error(str(exc))
                return
            direct = {'control-take': None, 'control-follow': 'view.follow', 'control-activity': 'view.activity'}
            if bid in direct:
                self.control.emit('interaction', actor='tui', source='tui', action=direct[bid], interaction=bid)
            try:
                if bid == 'control-take':
                    self.control.take('tui')
                elif bid == 'control-follow':
                    self.control.invoke('view.follow', {'mode': 'on' if self.control.follow != 'on' else 'off'})
                elif bid == 'control-activity':
                    self.control.invoke('view.activity', {})
                else:
                    self.dispatch(bid)
            except ControlError as exc:
                self.note_error(str(exc))

        def dispatch(self, bid):
            if bid.startswith('chip-'):
                self.open_stage(bid[5:]); return
            if bid == 'vga-start':
                self.pipeline_action('screen'); return     # the Screen chip action: Start screen
            if bid == 'vga-return':
                self.action_return_shell(); return
            if bid.startswith('action-'):
                action = bid[7:]
                if action == 'quit':
                    self.action_quit_app()
                elif action == 'help':
                    self.action_help()
                elif action == 'settings':
                    self.action_settings()
                elif action == 'doctor':
                    self.run_doctor()
                elif action == 'screen':
                    self.start_screen()
                elif action == 'sync':
                    self.submit_command('/sync')
                elif action == 'return':
                    self.action_return_shell()
                else:
                    self.action_bridge(action)
                return
            if bid.startswith('host-'):
                self.workbench.tab = 'HOST'          # the model dispatches on its tab; the button names the section
                table = self.q('#host-table', DataTable)
                if table.cursor_row is not None:
                    self.workbench.cursor = table.cursor_row
                if bid == 'host-send':
                    self.host_send(self.host_entry())
                elif bid == 'host-compile':
                    self.host_compile(self.host_entry())
                elif bid == 'host-preview':
                    self.workbench.action('preview')
                elif bid == 'host-refresh':
                    self.workbench.action('refresh')
                elif bid == 'host-open':
                    self.workbench.action('enter')
                    self.workspace.navigate('host', self.workbench.browser.directory)
                elif bid == 'host-up':
                    self.workbench.action('parent')
                    self.workspace.navigate('host', self.workbench.browser.directory)
                return
            if bid.startswith('build-'):
                self.workbench.tab = 'Build'
                if bid in ('build-sources', 'build-ready'):
                    self.show_build_view('sources' if bid == 'build-sources' else 'ready')
                elif bid == 'build-select-source':
                    name = self.workspace.selected()[0] if len(self.workspace.selected()) == 1 else None
                    if not name:
                        self.note_error('Check one .c file in Host Files first'); return
                    try:
                        path = self.workbench.browser.select(name)
                        self.select_build_source(path)
                    except (OSError, ValueError) as exc:
                        self.note_error(str(exc))
                elif bid == 'build-browse':
                    self.browse_build_source()
                elif bid in ('build-preview', 'build-details'):
                    self.preview_build(bid == 'build-details')
                elif bid in ('build-build', 'build-plan'):
                    self.start_selected_build(bid == 'build-build')
                elif bid == 'build-cancel' and self.workbench.saved_pending:
                    flag = self.control.tracker.background.get(self._saved_job)
                    if flag is not None:
                        flag.set()
                elif bid == 'build-copy-to-fpga':
                    self.start_build_copy()
                elif bid == 'build-run':
                    self.offer_build_run(self.q('#build-arguments', Input).value)
                elif bid == 'build-build-copy-run':
                    self.offer_build_flow(self.q('#build-arguments', Input).value)
                else:
                    self.workbench.action({'build-plan': 'plan', 'build-build': 'build', 'build-cancel': 'cancel'}[bid])
                return
            if bid.startswith('files-'):
                self.workbench.tab = 'Files'
                self.files_button(bid[6:])

        def files_button(self, name):
            if name == 'start':
                self.start_files_mode(); return
            if name == 'finish':
                self.finish_files_mode(); return
            if name == 'copy-to-fpga':
                self.start_copy('host'); return
            if name == 'copy-to-host':
                self.start_copy('fpga'); return
            if name == 'preview-source':
                self.preview_checked(); return
            if name == 'delete-selected':
                self.delete_checked(); return
            selected = self.selected_file()
            target = self.q('#files-name', Input).value.strip() or 'hello'
            copydir = self.q('#files-copydir', Input).value.strip() or '/tmp'
            session = self.controller.session_output or Path(self.controller.output or '.')
            path = self.q('#fs-path', Input).value.strip() or '/'
            if name == 'refresh':
                self.workspace.navigate('fpga', path)
                self.files('list ' + shlex.quote(path)); return
            if name == 'open':
                child = (path.rstrip('/') + '/' + selected) if selected else path
                self.q('#fs-path', Input).value = child if child.startswith('/') else '/' + child
                self.workspace.navigate('fpga', self.q('#fs-path', Input).value)
                self.files('list ' + shlex.quote(self.q('#fs-path', Input).value)); return
            if name == 'up':
                parent = str(Path(path).parent) if path not in ('', '/') else '/'
                self.q('#fs-path', Input).value = parent
                self.workspace.navigate('fpga', parent)
                self.files('list ' + shlex.quote(parent)); return
            elif name == 'upload':
                self.files(f'upload /host/{shlex.quote(target)} 0700')
            elif name == 'upload-data':
                self.files(f'upload-data /host/{shlex.quote(target)} 0600')
            elif name == 'download' and selected:
                guest = path.rstrip('/') + '/' + selected
                self.files(f'download {shlex.quote(guest)} {shlex.quote(str(Path(session) / (selected + ".download")))}')
            elif name == 'delete' and selected:
                self.push_screen(ConfirmScreen(f'Delete /host/{selected} on the guest?',
                                               'Host-only delete through the hidden rw view; copies Linux made elsewhere are untouched. No replay.',
                                               lambda remote=self.workbench.remote, session=self.controller.session: self.confirmed_files(f'rm /host/{shlex.quote(selected)}', remote, session)))
            elif name == 'copy' and selected:
                self.files('reserve ' + json.dumps({'argv': ['/bin/cp', f'/host/{selected}', f'{copydir}/{selected}'], 'cwd': copydir}))
                self.controller.model.log.append(f'Reserved /bin/cp /host/{selected} -> {copydir}/{selected}; press Run reserved')
            elif name == 'run-copy' and selected:
                self.files('reserve ' + json.dumps({'argv': [f'{copydir}/{selected}'], 'cwd': copydir}))
                self.controller.model.log.append(f'Reserved {copydir}/{selected}; press Run reserved')
            elif name == 'run':
                self.push_screen(ConfirmScreen('Run the reserved program on the guest?',
                                               'Launches the reserved argv in a real PTY on Linux. Output arrives on the VGA mirror.',
                                               lambda remote=self.workbench.remote, session=self.controller.session: self.confirmed_files('run', remote, session)))
            elif name == 'cancel':
                if self._copy is not None:
                    self.cancel_copy()
                elif self._delete is not None:
                    self.cancel_delete()
                else:
                    self.files('cancel-file')
            elif name == 'preview':
                self.workbench.action('preview')  # last verified download; Workbench checks the receipt

        def start_copy(self, side):
            """Freeze a checked source and begin one bounded copy through the owned relay."""
            if self._copy is not None or self._delete is not None:
                self.note_error('A file job is already running'); return
            if self._host_uncertain or self._guest_uncertain:
                self.note_error('Copy outcome uncertain; inspect the drop box or FPGA Inbox and restart the console'); return
            if self.workspace.active != side or not self.workspace.selected():
                self.note_error('Check source files on one side first'); return
            if side == 'host':
                self._build_copy_receipt = None  # another Inbox write can replace the last runnable identity
            try:
                selected = self.workspace.selected()
                if side == 'host':
                    # Frozen before the Files session negotiates; its limit is applied before upload.
                    manifest, directories = workspace.host_tree(self.workbench.browser.directory, selected,
                                                                workspace.MAX_NEGOTIATED_FILE_BYTES)
                    source = str(self.workbench.browser.directory)
                    state = {'side': side, 'session': self.controller.session, 'stage': 'await-files',
                             'files': [{'relative': item.relative, 'target': item.relative,
                                        'sha256': item.sha256, 'size': item.size, 'expected': None}
                                       for item in manifest], 'source': source, 'selected': selected,
                             'directories': list(directories), 'index': 0, 'receipts': [],
                             'remote': None, 'snapshot_paths': []}
                    if not self.workbench.remote:
                        if not self.can_start_files():
                            raise workspace.WorkspaceError('Return Linux to the shell, then Browse FPGA')
                        self._copy = state
                        self.start_files_mode()
                        if self._files_mode is None:
                            raise workspace.WorkspaceError('Files could not start; return Linux to its shell')
                    else:
                        self._copy = state
                else:
                    remote = self.workbench.remote
                    if remote is None or self._files_mode is None or self._files_mode.get('stage') != 'active':
                        raise workspace.WorkspaceError('Press Browse FPGA first')
                    if not self._fpga_listing_current():
                        raise workspace.WorkspaceError('Browse the current FPGA folder before Copy')
                    source = workspace.guest_path(self.q('#fs-path', Input).value.strip() or '/')
                    state = {'side': side, 'session': self.controller.session, 'stage': 'inspect-start',
                             'source': source, 'selected': selected,
                             'queue': [(name, source.rstrip('/') + '/' + name) for name in selected],
                             'files': [], 'directories': [], 'bytes': 0, 'nodes': 0,
                             'index': 0, 'receipts': [], 'remote': remote, 'snapshot_paths': []}
                    self._copy = state
                self.workspace.progress = f"Planning {len(selected)} selected item(s) from {side} …"
            except (OSError, ValueError) as exc:
                self._copy = None
                self.note_error(str(exc))

        def start_build_copy(self, approved=None):
            """Run the ordinary fixed-Inbox Copy state machine on the validated ELF.

            `approved` is the Build+Copy+Run continuation: its single confirmation
            already covers this plan, so it receives the plan instead of a modal."""
            if self.saved_boundary(lambda: self.start_build_copy(approved)):
                return
            self.require_current_build()
            result = self.workbench.result
            if self.workbench.busy or self._copy is not None or self._delete is not None or result is None:
                raise ValueError('finish Build or the active Files operation before Copy')
            if result.get('status') != 'validated':
                raise ValueError('a validated Build result is required')
            if self._host_uncertain or self._guest_uncertain:
                raise ValueError('Files outcome is uncertain; inspect the Inbox and restart')
            if not isinstance(result.get('artifact'), str):
                raise ValueError('validated Build artifact path is missing')
            artifact = Path(result['artifact']).absolute()
            if self._validated_saved_boundary:
                from types import SimpleNamespace
                manifest, directories = [SimpleNamespace(sha256=result['sha256'], size=result['bytes'])], []
            else:
                manifest, directories = workspace.host_tree(artifact.parent, (artifact.name,),
                                                            workspace.MAX_NEGOTIATED_FILE_BYTES)
            if len(manifest) != 1 or directories:
                raise ValueError('validated Build artifact is not one regular file')
            item = manifest[0]
            if (item.sha256 != result.get('sha256') or
                    item.size != result.get('bytes')):
                raise ValueError('Build artifact changed since validation')
            if (self.workbench.remote is not None and
                    (self._files_mode is None or self._files_mode.get('stage') != 'active')):
                raise ValueError('Files service is not in its checked active interval')
            state = {'side': 'host', 'origin': 'build', 'session': self.controller.session,
                     'stage': 'await-files', 'source': str(artifact.parent),
                     'selected': (artifact.name,), 'files': [{'relative': artifact.name,
                     'target': artifact.name, 'sha256': item.sha256, 'size': item.size,
                     'expected': None}], 'directories': [], 'index': 0,
                     'receipts': [], 'remote': self.workbench.remote, 'snapshot_paths': [],
                     'build_sha256': item.sha256, 'build_artifact': str(artifact)}
            if not self.guided_available():
                raise ValueError('Copy needs an available Linux shell, VGA mirror or idle mailbox Files interval')
            plan = self.guided_plan('copy', state)
            if approved is not None:
                return approved(plan)
            self.push_screen(ConfirmScreen('Copy to FPGA Inbox?',
                f"{artifact} → {workspace.FPGA_INBOX}/{artifact.name}\n"
                f"{item.size} bytes · SHA-256 {item.sha256}\n" + self.guided_effects(plan),
                lambda: self.confirm_guided(plan), confirm_label='Check shell and Copy'))

        def _copy_fail(self, reason, *, uncertain_guest=None):
            # Once the replace child may have run, a missing/faulted completion
            # or readback cannot prove which bytes the destination now holds.
            if uncertain_guest is None:
                uncertain_guest = (self._copy is not None and self._copy.get('stage') in
                                   ('replace-run-wait', 'replace-verify-stat-wait',
                                    'replace-verify-read-wait', 'cancel-child', 'cancel-replace-read'))
            if isinstance(reason, HostPublicationUncertain):
                self._host_uncertain = True
            state, self._copy = self._copy, None
            if uncertain_guest:
                self._guest_uncertain = {'path': state.get('pending_path') if state else None,
                                         'staged': state.get('pending_stage') if state else None}
            self._copy_cleanup_snapshots(state)
            count = len(state['receipts']) if state else 0
            completed = list(state['receipts']) if state else []
            if completed:
                self.workspace.receipts.extend(completed)
                self.workspace.receipts = self.workspace.receipts[-64:]
            key = state.get('_control_job') if state else None
            if key and key in self.control.jobs:
                code = ('unresolved' if uncertain_guest or isinstance(reason, HostPublicationUncertain)
                        else 'cancelled' if 'cancelled' in str(reason) else 'operation_failed')
                self.control.invalidate_job_confirmations(key, code)
                self.control.jobs[key]['error'] = {'code': code,
                                                   'message': str(reason)[:1024]}
                self.control.jobs[key]['result'] = {'files_copied': count,
                                                    'bytes': sum(r['bytes'] for r in completed),
                                                    'direction': state['side'],
                                                    'inspection': self._guest_uncertain if uncertain_guest else None}
            self.workspace.progress = f'Copy stopped after {count} file(s): {reason}'
            self.note_error(self.workspace.progress)

        @staticmethod
        def _copy_cleanup_snapshots(state):
            if state is None:
                return
            paths = {item.get('snapshot_path') for item in state.get('files', ())}
            paths.update(state.get('snapshot_paths', ()))
            paths.add(state.get('pending_temp'))
            paths.add(state.get('verify_temp'))
            for path in paths - {None}:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass

        def cancel_copy(self):
            state = self._copy
            if state is None:
                return
            self._reject_file_review(state)
            remote = self.workbench.remote
            if state.get('stage') in ('replace-reserve-wait', 'replace-run-wait') and remote is not None:
                state['stage'] = 'cancel-child'
                state['child_cancel_sent'] = False
                self.workspace.progress = 'Stopping replace child; destination outcome remains unverified'
                return
            if state.get('stage', '').startswith('replace-verify'):
                if remote is not None and remote.file_open:
                    remote.cancel_file()
                    state['stage'] = 'cancel-replace-read'
                    self.workspace.progress = 'Stopping readback; replace outcome must be inspected'
                else:
                    self._copy_fail('replace outcome uncertain after stop request; inspect Inbox', uncertain_guest=True)
                return
            if remote is not None and remote.file_open:
                if state.get('stage') != 'cancelling':
                    remote.cancel_file()
                    state['stage'] = 'cancelling'
                    self.workspace.progress = 'Cancelling copy; waiting for guest acknowledgement'
            else:
                self._copy_fail('cancelled before the next file')

        def cancel_delete(self):
            state = self._delete
            if state is None:
                return
            self._reject_file_review(state)
            remote = self.workbench.remote
            if remote is not None and remote.file_open:
                if state.get('stage') != 'cancelling':
                    remote.cancel_file()
                    state['stage'] = 'cancelling'
                    self.workspace.progress = 'Cancelling Delete; waiting for guest acknowledgement'
            else:
                self._delete_stop('cancelled before the next path')

        def _reject_file_review(self, state):
            key = state.get('_control_job')
            if key is None:
                return
            for token, pending in tuple(self.control.pending.items()):
                if pending.get('_job') == key:
                    try:
                        self.control.reject(token, self.control.owner)
                    except ControlError:
                        pass

        def _copy_finish(self):
            state, self._copy = self._copy, None
            self._copy_cleanup_snapshots(state)
            for sample in state.get('copy_samples', ()):
                self.workbench.copy_estimates.completed(*sample)
            if state.get('origin') == 'build':
                matches = [r for r in state['receipts'] if r.get('direction') == 'to-fpga' and
                           r.get('sha256') == state['build_sha256'] and
                           r.get('bytes') == state['files'][0]['size'] and
                           r.get('path', '').startswith(workspace.FPGA_INBOX + '/')]
                if len(state['receipts']) == 1 and len(matches) == 1:
                    self._build_copy_receipt = dict(matches[0], session=state['session'],
                                                    operations=getattr(state['session'], 'guest_operations', None),
                                                    source_revision=self.workbench.source_revision,
                                                    artifact=state['build_artifact'])
            key = state.get('_control_job')
            if key and key in self.control.jobs:
                self.control.jobs[key]['result'] = {'files_copied': len(state['receipts']),
                                                    'bytes': sum(r['bytes'] for r in state['receipts']),
                                                    'direction': state['side'],
                                                    'copied': ({k: v for k, v in self._build_copy_receipt.items()
                                                                if k in ('path', 'sha256', 'bytes', 'replaced')}
                                                               if state.get('origin') == 'build' and
                                                               self._build_copy_receipt is not None else None)}
            self.workspace.receipts.extend(state['receipts'])
            self.workspace.receipts = self.workspace.receipts[-64:]
            self.workspace.progress = (f"Copied {len(state['receipts'])} file(s), "
                                       f"{sum(r['bytes'] for r in state['receipts'])} verified bytes "
                                       f"to {'FPGA Inbox' if state['side'] == 'host' else 'Host drop box'}")
            self.controller.model.log.append(self.workspace.progress)

        def _copy_prepare_host(self, state):
            directories = set(state.get('directories', ()))
            directories.update(str(Path(item['target']).parent) for item in state['files']
                               if '/' in item['target'])
            state['directories'] = sorted(directories, key=lambda x: (x.count('/'), os.fsencode(x)))
            state['directory_index'] = 0
            state['stage'] = 'mkdir-start' if state['directories'] else 'upload-start'

        def _host_source_kind(self, state, relative):
            if relative in state.get('directories', ()):
                return 'folder'
            if any(item['relative'] == relative for item in state['files']):
                return 'file'
            raise workspace.WorkspaceError('source tree changed during destination review')

        def _host_source_children(self, state, parent):
            names = {item['relative'] for item in state['files']} | set(state.get('directories', ()))
            prefix = parent + '/' if parent else ''
            return sorted((name for name in names if name.startswith(prefix) and
                           '/' not in name[len(prefix):]), key=os.fsencode)

        def _copy_review(self, state):
            state['stage'] = 'await-review'
            state['decisions'] = None
            screen = ConflictScreen(state['conflicts'], lambda: self.confirm_copy_review(state, screen))
            self.workspace.progress = f"Review {len(state['conflicts'])} existing destination name(s)"
            self.push_screen(screen)

        def copy_options(self, decisions):
            """CLI supplies per-file choices before confirming the same pending plan."""
            state = self._copy
            if state is None or state.get('stage') != 'await-review' or not isinstance(decisions, dict):
                raise workspace.WorkspaceError('no copy conflict review is pending')
            expected = {item['source'] for item in state['conflicts']}
            if set(decisions) != expected:
                raise workspace.WorkspaceError('one choice required for each existing name')
            normalized = {}
            kinds = {item['source']: item['kind'] for item in state['conflicts']}
            for name, value in decisions.items():
                if not isinstance(value, dict) or set(value) != {'choice', 'name'}:
                    raise workspace.WorkspaceError('choice and name fields required')
                choice, target = value['choice'], value['name']
                if choice not in ('skip', 'rename', 'replace'):
                    raise workspace.WorkspaceError('choose skip, rename or replace')
                if choice == 'replace' and kinds[name] != 'file':
                    raise workspace.WorkspaceError('replace applies only to a file; rename or skip the folder')
                if choice == 'rename':
                    workspace.component(target)
                elif target is not None:
                    raise workspace.WorkspaceError('name is only used for rename')
                normalized[name] = (choice, target)
            state['decisions'] = normalized
            return {'choices': len(normalized)}

        def confirm_copy_review(self, state, screen):
            if state.get('origin') == 'build' and self.saved_boundary(lambda: self.confirm_copy_review(state, screen)):
                return
            if state.get('origin') == 'build':
                try:
                    self.require_current_build()
                except ValueError as exc:
                    self._copy_fail(str(exc)); return
            if (self._copy is not state or state.get('stage') != 'await-review' or
                    state['session'] is not self.controller.session):
                self.note_error('Copy review expired with the Files session'); return
            if (state.get('origin') == 'build' and
                    (self.workbench.result is None or self.workbench.result.get('sha256') != state['build_sha256'] or
                     str(self.workbench.result.get('artifact')) != state['build_artifact'])):
                self._copy_fail('validated Build result changed after review'); return
            if (state.get('origin') != 'build' and
                    (self.workspace.active != state['side'] or self.workspace.selected() != state['selected'] or
                     (state['side'] == 'host' and str(self.workbench.browser.directory) != state['source']) or
                     (state['side'] == 'fpga' and (self.q('#fs-path', Input).value.strip() or '/') != state['source']))):
                self._copy_fail('selection or source directory changed after review'); return
            decisions = screen.decisions or state.get('decisions')
            if decisions is None:
                self.note_error('Choose Replace, Rename or Skip for every existing name'); return
            collision = {entry['source']: entry for entry in state['conflicts']}
            if set(decisions) != set(collision):
                self.note_error('Copy review choices do not match the current plan'); return
            try:
                if state.get('single_exact') and state['remote'] is not self.workbench.remote:
                    raise workspace.WorkspaceError('Files service changed during Copy review')
                occupied = state.get('existing', {}) if state['side'] == 'host' else {}
                used = set()
                result = []
                for item in state['files']:
                    original = item['relative']
                    ancestors = [original]
                    parent = original
                    while '/' in parent:
                        parent = parent.rsplit('/', 1)[0]
                        ancestors.append(parent)
                    entry = next((collision[name] for name in ancestors if name in collision), None)
                    if entry is None:
                        result.append(item); continue
                    choice, new_name = decisions[entry['source']]
                    if choice == 'skip':
                        continue
                    if choice == 'replace':
                        if entry['kind'] != 'file' or entry['source'] != original:
                            raise workspace.WorkspaceError('a folder cannot be replaced as one file')
                        if state['side'] == 'host':
                            result.append(dict(item, target=original, expected=entry['identity']))
                        else:
                            result.append(dict(item, target=original, expected=entry['identity']))
                    elif choice == 'rename':
                        workspace.component(new_name)
                        source_name = entry['source']
                        renamed = str(Path(source_name).with_name(new_name))
                        target = renamed + original[len(source_name):]
                        renamed_parent = str(Path(renamed).parent)
                        if (new_name in occupied.get('' if renamed_parent == '.' else renamed_parent, set()) or
                                target in used):
                            raise workspace.WorkspaceError('renamed target already exists or repeats')
                        used.add(target)
                        if state['side'] == 'host':
                            result.append(dict(item, target=target, expected=None))
                        else:
                            with HostStore(self.workbench.browser.root) as store:
                                if store.kind(target)[0] is not None:
                                    raise workspace.WorkspaceError('renamed Host target already exists')
                            result.append(dict(item, target=target, expected=None))
                    else:
                        raise workspace.WorkspaceError('invalid copy choice')
                revised_dirs = []
                revised_identity = {}
                for directory in state.get('directories', ()):
                    ancestors = [directory]
                    parent = directory
                    while '/' in parent:
                        parent = parent.rsplit('/', 1)[0]
                        ancestors.append(parent)
                    entry = next((collision[name] for name in ancestors if name in collision and collision[name]['kind'] == 'folder'), None)
                    if entry is not None:
                        choice, new_name = decisions[entry['source']]
                        if choice == 'skip':
                            continue
                        if choice == 'rename':
                            source_name = entry['source']
                            directory = str(Path(source_name).with_name(new_name)) + directory[len(source_name):]
                    if state['side'] == 'fpga':
                        reviewed = state.get('host_dir_identity', {}).get(directory)
                        if entry is not None and decisions[entry['source']][0] == 'rename':
                            reviewed = None
                        revised_identity[directory] = reviewed
                    revised_dirs.append(directory)
                state['directories'] = revised_dirs
                if state['side'] == 'fpga':
                    state['host_dir_identity'] = revised_identity
                if not result and not state.get('directories'):
                    state['files'] = []
                    self._copy_finish(); return
                if state['side'] == 'host':
                    state['files'] = result
                    if state.get('single_exact') and result[0]['target'] != result[0]['relative']:
                        name = result[0]['target']
                        state['remote'].inspect(workspace.FPGA_INBOX + '/' + name, missing_ok=True)
                        state.update(stage='host-rename-inspect-wait', inspecting=name)
                    else:
                        self._copy_prepare_host(state)
                else:
                    state['files'] = result
                    state['stage'] = 'host-dir-create'
                self.workspace.progress = f"Copy approved: {len(state['files'])} file(s)"
            except (OSError, ValueError) as exc:
                self._copy_fail(exc)

        def _copy_upload_next(self, state, remote):
            if state['index'] >= len(state['files']):
                self._copy_finish(); return
            if self.workbench.saved_pending:
                return
            if state['index'] == 0:
                workspace.check_limit((item['size'] for item in state['files']), workspace.file_limit(remote.controls))
            if (state['index'] < len(state['files']) and state.get('origin') == 'build' and
                    self.saved_boundary(lambda: self._copy_upload_next(state, remote), running_copy=True)):
                return
            if state.get('origin') == 'build':
                self.require_current_build()
            if state['index'] >= len(state['files']):
                self._copy_finish(); return
            item = state['files'][state['index']]
            target = workspace.FPGA_INBOX + '/' + item['target']
            snapshot = {'path': str(Path(state['source']) / item['relative']),
                        'sha256': item['sha256'], 'bytes': item['size']}
            if item.get('expected') is not None:
                staged = workspace.FPGA_INBOX + '/.n2l-stage-' + uuid.uuid4().hex
                remote.upload_stage(snapshot, staged)
                state['pending_stage'] = staged
            else:
                remote.upload_data(snapshot, target)
                state['pending_stage'] = None
            state.update(stage='upload-wait', pending_job=remote.job, pending_path=target,
                         calibration_key=self.copy_calibration_key())
            self.workspace.progress = f"Copying {state['index'] + 1}/{len(state['files'])}: {item['relative']} → FPGA Inbox"

        def _copy_download_next(self, state, remote):
            if state['index'] >= len(state['files']):
                self._copy_finish(); return
            item = state['files'][state['index']]
            temporary = item['snapshot_path']
            limit = workspace.file_limit(remote.controls)
            data = host.regular_bytes(temporary, limit)
            if len(data) != item['size'] or host.digest(data) != item['sha256']:
                raise workspace.WorkspaceError('frozen FPGA snapshot changed before installation')
            with HostStore(self.workbench.browser.root) as store:
                target = item.get('target', item['relative'])
                dirs = {directory: reviewed for directory, reviewed in state['host_dir_identity'].items()
                        if target.startswith(directory + '/')}
                installed = store.install(item.get('target', item['relative']), data,
                                          item['sha256'], expected=item.get('expected'), expected_dirs=dirs,
                                          limit=limit)
                state['host_dir_identity'].update(dirs)
            state['receipts'].append(dict(installed, direction='to-host', **item.get('receipt_check', {})))
            state['index'] += 1
            temporary.unlink()
            self.workspace.progress = f"Copied {state['index']}/{len(state['files'])}: {item['relative']} → Host drop box"

        def advance_copy(self):
            state = self._copy
            if state is None:
                if self._leave_files_pending and self._delete is None and self._files_mode and self._files_mode.get('stage') == 'active':
                    remote = self.workbench.remote
                    if remote and (remote.file_open or remote.file_pending is not None or remote.file_fault or
                                   remote.child_steps is not None or remote.child_pending is not None or
                                   remote.child_state is not None or remote.child_fault):
                        return
                    self._leave_files_pending = False
                    self.confirm_finish_files(self._files_mode)
                return
            if state['session'] is not self.controller.session:
                self._copy_fail('Linux session changed'); return
            if state.get('origin') == 'build' and (
                    self.workbench.result is None or
                    self.workbench.result.get('sha256') != state['build_sha256'] or
                    str(Path(self.workbench.result.get('artifact', '')).absolute()) != state['build_artifact']):
                self._copy_fail('validated Build result changed during Copy'); return
            remote = self.workbench.remote
            if remote is None:
                if state['stage'] == 'await-files':
                    return
                self._copy_fail('Files service ended'); return
            if ((state.get('origin') == 'build' or state.get('single_exact')) and
                    (state.get('remote') is not None or state['stage'] != 'await-files') and state.get('remote') is not remote):
                self._copy_fail('Files service changed during Copy; start a new reviewed Copy'); return
            if remote.file_fault or remote.child_fault:
                self._copy_fail('Files service is uncertain; recover before another copy'); return
            self.workspace.progress = self.copy_progress()['message']
            try:
                stage = state['stage']
                if stage == 'cancelling':
                    if not remote.file_open:
                        self._copy_fail('cancelled after guest acknowledgement')
                    return
                if stage == 'cancel-replace-read':
                    if not remote.file_open:
                        self._copy_fail('replace outcome uncertain after stopped readback; inspect Inbox', uncertain_guest=True)
                    return
                if stage == 'cancel-child':
                    if remote.child_steps is not None or remote.child_pending is not None:
                        return
                    if not state['child_cancel_sent']:
                        if remote.child_state == remote.c.State.RUNNING:
                            remote.child_action('cleanup')
                        elif remote.child_state == remote.c.State.RESERVED:
                            remote.child_action('cancel')
                        else:
                            self._copy_fail('replace outcome uncertain after stop request; inspect Inbox', uncertain_guest=True)
                            return
                        state['child_cancel_sent'] = True
                        return
                    if remote.child_state is not None:
                        return
                    if remote.child_status == 'CANCELLED':
                        self._copy_fail('cancelled before replace ran', uncertain_guest=False)
                    else:
                        self._copy_fail('replace outcome uncertain after child cleanup; inspect Inbox', uncertain_guest=True)
                    return
                if stage == 'await-files':
                    if self._files_mode is None or self._files_mode.get('stage') != 'active':
                        return
                    state['remote'] = remote
                    # The session's limit, for the whole selection, before any Inbox read or mkdir.
                    workspace.check_limit((item['size'] for item in state['files']), workspace.file_limit(remote.controls))
                    if (len(state['selected']) == len(state['files']) == 1 and
                            not state['directories'] and
                            state['files'][0]['relative'] == state['selected'][0] and
                            '/' not in state['selected'][0]):
                        name = state['selected'][0]
                        remote.inspect(workspace.FPGA_INBOX + '/' + name, missing_ok=True)
                        state.update(stage='host-exact-inspect-wait', inspecting=name,
                                     single_exact=True, existing={'': set()}, dir_identity={},
                                     conflict_queue=[], conflicts=[])
                    else:
                        remote.browse(workspace.FPGA_INBOX)
                        state['stage'] = 'host-preflight-wait'
                elif stage in ('host-exact-inspect-wait', 'host-rename-inspect-wait'):
                    if remote.file_open: return
                    name = state['inspecting']
                    path = workspace.FPGA_INBOX + '/' + name
                    info = remote.stat_result
                    if isinstance(info, StatAbsent) and info.path == path:
                        self._copy_prepare_host(state)
                    elif stage == 'host-rename-inspect-wait':
                        raise workspace.WorkspaceError('renamed target already exists or inspection failed')
                    elif not isinstance(info, dict) or info.get('path') != path:
                        raise workspace.WorkspaceError('Inbox entry changed during review')
                    elif not stat.S_ISREG(info['mode']):
                        raise workspace.WorkspaceError('single-file Inbox destination is not a regular file')
                    else:
                        state['existing'][''].add(name)
                        state['stage'] = 'host-conflict-inspect-wait'
                elif stage == 'host-preflight-wait':
                    if remote.file_open: return
                    if remote.listed_path != workspace.FPGA_INBOX or remote.listed_truncated:
                        raise workspace.WorkspaceError('Inbox listing unavailable or incomplete')
                    top = {os.fsdecode(x) for x in remote.entries}
                    state['existing'] = {'': top}
                    state['dir_identity'] = {}
                    state['conflict_queue'] = [name for name in state['selected'] if name in top]
                    state['conflicts'] = []
                    state['stage'] = 'host-conflict-inspect-start'
                elif stage == 'host-conflict-inspect-start':
                    if not state['conflict_queue']:
                        if state['conflicts']:
                            self._copy_review(state)
                        else:
                            self._copy_prepare_host(state)
                        return
                    name = state['conflict_queue'].pop(0)
                    remote.inspect(workspace.FPGA_INBOX + '/' + name)
                    state.update(stage='host-conflict-inspect-wait', inspecting=name)
                elif stage == 'host-conflict-inspect-wait':
                    if remote.file_open: return
                    name = state['inspecting']
                    info = remote.stat_result
                    if info is None or info['path'] != workspace.FPGA_INBOX + '/' + name:
                        raise workspace.WorkspaceError('Inbox entry changed during review')
                    source_kind = self._host_source_kind(state, name)
                    if source_kind == 'folder' and stat.S_ISDIR(info['mode']):
                        state['dir_identity'][name] = (info['device'], info['inode'], info['mode'])
                        remote.browse(info['path'])
                        state['stage'] = 'host-conflict-dir-wait'
                    else:
                        kind = 'file' if source_kind == 'file' and stat.S_ISREG(info['mode']) else 'folder'
                        identity = (info['device'], info['inode'], info['size'], info['mode'])
                        if kind == 'file' and info['size'] > workspace.file_limit(remote.controls):
                            state['conflicts'].append({'source': name, 'target': name,
                                                       'kind': 'large file', 'identity': identity})
                            state['stage'] = 'host-conflict-inspect-start'
                        elif kind == 'file':
                            output = Path(self.controller.session_output or self.controller.output or '.') / 'files-copy'
                            output.mkdir(parents=True, exist_ok=True)
                            temporary = output / ('review-' + uuid.uuid4().hex)
                            remote.read(info['path'], temporary, length=max(1, info['size']))
                            state.update(stage='host-conflict-hash-wait', review_temp=temporary,
                                         review_identity=identity)
                            state['snapshot_paths'].append(temporary)
                        else:
                            state['conflicts'].append({'source': name, 'target': name, 'kind': kind,
                                                       'identity': identity})
                            state['stage'] = 'host-conflict-inspect-start'
                elif stage == 'host-conflict-hash-wait':
                    if remote.file_open: return
                    name = state['inspecting']
                    receipt = remote.download
                    if (receipt is None or receipt['guest_path'] != workspace.FPGA_INBOX + '/' + name or
                            receipt['path'] != str(state['review_temp']) or
                            receipt['bytes'] != state['review_identity'][2]):
                        raise workspace.WorkspaceError('Inbox target changed during conflict review')
                    state['conflicts'].append({'source': name, 'target': name, 'kind': 'file',
                                               'identity': state['review_identity'] + (receipt['sha256'],)})
                    state['stage'] = 'host-conflict-inspect-start'
                elif stage == 'host-conflict-dir-wait':
                    if remote.file_open: return
                    name = state['inspecting']
                    path = workspace.FPGA_INBOX + '/' + name
                    if remote.listed_path != path or remote.listed_truncated:
                        raise workspace.WorkspaceError('Inbox folder listing unavailable or incomplete')
                    entries = {os.fsdecode(raw) for raw in remote.entries}
                    state['existing'][name] = entries
                    for child in self._host_source_children(state, name):
                        if child.rsplit('/', 1)[-1] in entries:
                            state['conflict_queue'].append(child)
                    state['stage'] = 'host-conflict-inspect-start'
                elif stage == 'mkdir-start':
                    if state['directory_index'] >= len(state['directories']):
                        state['stage'] = 'upload-start'; return
                    folder = workspace.FPGA_INBOX + '/' + state['directories'][state['directory_index']]
                    if state['directories'][state['directory_index']] in state.get('dir_identity', {}):
                        remote.inspect(folder)
                        state.update(stage='mkdir-recheck-wait', pending_path=folder)
                        return
                    remote.guest_directory(folder)
                    state.update(stage='mkdir-wait', pending_job=remote.job, pending_path=folder)
                elif stage == 'mkdir-recheck-wait':
                    if remote.file_open: return
                    relative = state['directories'][state['directory_index']]
                    info = remote.stat_result
                    if (info is None or info['path'] != state['pending_path'] or
                            (info['device'], info['inode'], info['mode']) != state['dir_identity'][relative]):
                        raise workspace.WorkspaceError('Inbox folder changed after planning')
                    remote.guest_directory(state['pending_path'])
                    state.update(stage='mkdir-wait', pending_job=remote.job)
                elif stage == 'mkdir-wait':
                    if remote.file_open: return
                    if remote.directory_result != {'path': state['pending_path'], 'removed': False,
                                                    'job': state['pending_job']}:
                        raise workspace.WorkspaceError('FPGA folder creation receipt missing')
                    state['directory_index'] += 1
                    state['stage'] = 'mkdir-start'
                elif stage == 'upload-start':
                    self._copy_upload_next(state, remote)
                elif stage == 'upload-wait':
                    if remote.file_open: return
                    item = state['files'][state['index']]
                    receipt = remote.uploaded
                    if (remote.job != state['pending_job'] or receipt is None or
                            receipt['path'] != (state['pending_stage'] or state['pending_path']) or
                            receipt['sha256'] != item['sha256'] or receipt['bytes'] != item['size']):
                        raise workspace.WorkspaceError('FPGA publication receipt missing or changed')
                    t = remote.transfer or {}
                    if (t.get('verb') == 'Uploading' and t.get('total') == item['size'] and
                            t.get('last_ack_bytes') == item['size'] and 'first_ack_at' in t):
                        state.setdefault('copy_samples', []).append((state['calibration_key'],
                            item['size'] - t['first_ack_bytes'], t['last_ack_at'] - t['first_ack_at']))
                    if state['pending_stage']:
                        remote.inspect(state['pending_path'])
                        state['stage'] = 'replace-inspect-wait'
                    else:
                        state['receipts'].append({'path': receipt['path'], 'bytes': receipt['bytes'],
                                                  'sha256': receipt['sha256'], 'direction': 'to-fpga',
                                                  **{k: receipt[k] for k in ('check', 'verified_by') if k in receipt}})
                        state['index'] += 1
                        if state.get('origin') == 'build':
                            # One hostd stat binds the receipt to the published inode for Run.
                            remote.inspect(receipt['path'])
                            state['stage'] = 'publish-identity-wait'
                        else:
                            state['stage'] = 'upload-start'
                elif stage == 'publish-identity-wait':
                    if remote.file_open: return
                    published = state['receipts'][-1]
                    info = remote.stat_result
                    if (info is None or info['path'] != published['path'] or
                            not stat.S_ISREG(info['mode']) or info['size'] != published['bytes']):
                        raise workspace.WorkspaceError('published Inbox file is not the matching regular file')
                    published['identity'] = (info['inode'], stat.filemode(info['mode']), info['size'])
                    state['stage'] = 'upload-start'
                elif stage == 'replace-inspect-wait':
                    if remote.file_open: return
                    item = state['files'][state['index']]
                    info = remote.stat_result
                    expected = item['expected']
                    if (info is None or info['path'] != state['pending_path'] or
                            (info['device'], info['inode'], info['size'], info['mode']) != expected[:4] or
                            not stat.S_ISREG(info['mode'])):
                        raise workspace.WorkspaceError('Inbox target changed after approval; staged file retained')
                    output = Path(self.controller.session_output or self.controller.output or '.') / 'files-copy'
                    output.mkdir(parents=True, exist_ok=True)
                    temporary = output / ('recheck-' + uuid.uuid4().hex)
                    remote.read(state['pending_path'], temporary, length=max(1, info['size']))
                    state['replace_recheck_temp'] = temporary
                    state['snapshot_paths'].append(temporary)
                    state['stage'] = 'replace-hash-wait'
                elif stage == 'replace-hash-wait':
                    if remote.file_open: return
                    item = state['files'][state['index']]
                    receipt = remote.download
                    if (receipt is None or receipt['guest_path'] != state['pending_path'] or
                            receipt['path'] != str(state['replace_recheck_temp']) or
                            receipt['bytes'] != item['expected'][2] or
                            receipt['sha256'] != item['expected'][4]):
                        raise workspace.WorkspaceError('Inbox target content changed after approval; staged file retained')
                    remote.reserve(['/bin/mv', '-f', state['pending_stage'], state['pending_path']], '/')
                    state['stage'] = 'replace-reserve-wait'
                elif stage == 'replace-reserve-wait':
                    if remote.child_steps is None and remote.child_pending is None:
                        if remote.child_state != remote.c.State.RESERVED:
                            raise workspace.WorkspaceError('Inbox replace reservation failed; staged file retained')
                        remote.child_action('run')
                        state['stage'] = 'replace-run-wait'
                elif stage == 'replace-run-wait':
                    if remote.child_steps is None and remote.child_pending is None and remote.child_state is None:
                        if remote.child_status != 'EXIT status 0':
                            raise workspace.WorkspaceError('Inbox replace failed; staged file retained: ' + remote.child_status)
                        remote.inspect(state['pending_path'])
                        state['stage'] = 'replace-verify-stat-wait'
                elif stage == 'replace-verify-stat-wait':
                    if remote.file_open: return
                    item = state['files'][state['index']]
                    info = remote.stat_result
                    if (info is None or info['path'] != state['pending_path'] or
                            not stat.S_ISREG(info['mode']) or info['size'] != item['size']):
                        raise workspace.WorkspaceError('Inbox replace result not a matching regular file')
                    state['replace_identity'] = (info['inode'], stat.filemode(info['mode']), info['size'])
                    output = Path(self.controller.session_output or self.controller.output or '.') / 'files-copy'
                    output.mkdir(parents=True, exist_ok=True)
                    temporary = output / ('replace-check-' + uuid.uuid4().hex)
                    remote.read(state['pending_path'], temporary, length=max(1, item['size']))
                    state['verify_temp'] = temporary
                    state['stage'] = 'replace-verify-read-wait'
                elif stage == 'replace-verify-read-wait':
                    if remote.file_open: return
                    item = state['files'][state['index']]
                    receipt = remote.download
                    if (receipt is None or receipt['guest_path'] != state['pending_path'] or
                            receipt['path'] != str(state['verify_temp']) or
                            receipt['bytes'] != item['size'] or receipt['sha256'] != item['sha256']):
                        raise workspace.WorkspaceError('Inbox replace readback digest mismatch')
                    state['verify_temp'].unlink()
                    state['receipts'].append({'path': state['pending_path'], 'bytes': item['size'],
                                              'sha256': item['sha256'], 'direction': 'to-fpga', 'replaced': True,
                                              'identity': state.pop('replace_identity'),
                                              **{k: receipt[k] for k in ('check', 'verified_by') if k in receipt}})
                    state['index'] += 1
                    state['stage'] = 'upload-start'
                elif stage == 'inspect-start':
                    if not state['queue']:
                        state['stage'] = 'guest-snapshot-start'; return
                    state['nodes'] += 1
                    if state['nodes'] > workspace.MAX_NODES:
                        raise workspace.WorkspaceError('FPGA selection exceeds 256 visited entries')
                    relative, path = state['queue'].pop(0)
                    workspace.relative(relative)
                    remote.inspect(path)
                    state.update(stage='inspect-wait', inspecting=(relative, path))
                elif stage == 'inspect-wait':
                    if remote.file_open: return
                    relative, path = state['inspecting']
                    info = remote.stat_result
                    if info is None or info['path'] != path:
                        raise workspace.WorkspaceError('FPGA source inspection failed')
                    if stat.S_ISDIR(info['mode']):
                        state['directories'].append(relative)
                        remote.browse(path)
                        state['stage'] = 'guest-list-wait'
                    elif stat.S_ISREG(info['mode']):
                        state['bytes'] += info['size']
                        limit = workspace.file_limit(remote.controls)
                        if info['size'] > limit or state['bytes'] > workspace.MAX_BATCH_BYTES or len(state['files']) >= workspace.MAX_FILES:
                            raise workspace.WorkspaceError(f'FPGA selection exceeds 64 files, {workspace.limit_text(limit)}/file or 1 MiB')
                        state['files'].append({'relative': relative, 'path': path, 'size': info['size']})
                        state['stage'] = 'inspect-start'
                    else:
                        raise workspace.WorkspaceError('FPGA links and special files cannot be copied')
                elif stage == 'guest-list-wait':
                    if remote.file_open: return
                    relative, path = state['inspecting']
                    if remote.listed_path != path or remote.listed_truncated:
                        raise workspace.WorkspaceError('FPGA folder listing incomplete')
                    for raw in sorted(remote.entries):
                        name = os.fsdecode(raw)
                        if name in ('.', '..'): continue
                        workspace.component(name)
                        child = relative + '/' + name
                        workspace.relative(child)
                        state['queue'].append((child, path.rstrip('/') + '/' + name))
                    state['stage'] = 'inspect-start'
                elif stage == 'guest-snapshot-start':
                    if state['index'] >= len(state['files']):
                        state['index'] = 0
                        state['stage'] = 'guest-preflight'
                        return
                    item = state['files'][state['index']]
                    output = Path(self.controller.session_output or self.controller.output or '.') / 'files-copy'
                    output.mkdir(parents=True, exist_ok=True)
                    temporary = output / ('snapshot-' + uuid.uuid4().hex)
                    remote.read(item['path'], temporary, length=max(1, item['size']))
                    state.update(stage='guest-snapshot-wait', pending_job=remote.job,
                                 pending_temp=temporary)
                    self.workspace.progress = f"Reading {state['index'] + 1}/{len(state['files'])} FPGA source file(s)"
                elif stage == 'guest-snapshot-wait':
                    if remote.file_open: return
                    item = state['files'][state['index']]
                    receipt = remote.download
                    if (receipt is None or receipt['guest_path'] != item['path'] or
                            receipt['bytes'] != item['size'] or receipt['path'] != str(state['pending_temp'])):
                        raise workspace.WorkspaceError('FPGA source snapshot receipt missing or changed')
                    data = host.regular_bytes(state['pending_temp'], workspace.file_limit(remote.controls))
                    if len(data) != item['size'] or host.digest(data) != receipt['sha256']:
                        raise workspace.WorkspaceError('FPGA source snapshot digest mismatch')
                    item['snapshot_path'] = state['pending_temp']
                    item['sha256'] = receipt['sha256']
                    item['receipt_check'] = {k: receipt[k] for k in ('check', 'verified_by') if k in receipt}
                    state['snapshot_paths'].append(state['pending_temp'])
                    state['index'] += 1
                    state['stage'] = 'guest-snapshot-start'
                elif stage == 'guest-preflight':
                    with HostStore(self.workbench.browser.root) as store:
                        dir_identity = {}
                        collisions = []
                        blocked = set()
                        for directory in sorted(state['directories'], key=lambda x: (x.count('/'), os.fsencode(x))):
                            if any(directory == parent or directory.startswith(parent + '/') for parent in blocked):
                                continue
                            kind, found = store.kind(directory)
                            if kind in ('file', 'large-file'):
                                collisions.append({'source': directory, 'target': directory,
                                                   'kind': 'folder', 'identity': found})
                                blocked.add(directory)
                            else:
                                dir_identity[directory] = found
                        for item in state['files']:
                            name = item['relative']
                            if any(name.startswith(parent + '/') for parent in blocked):
                                continue
                            kind, found = store.kind(name, workspace.file_limit(remote.controls))
                            if kind is not None:
                                collisions.append({'source': name, 'target': name,
                                                   'kind': 'file' if kind == 'file' else
                                                           'large file' if kind == 'large-file' else 'folder',
                                                   'identity': found})
                    state['host_dir_identity'] = dir_identity
                    if collisions:
                        state['conflicts'] = collisions
                        self._copy_review(state)
                    else:
                        state['stage'] = 'host-dir-create'
                elif stage == 'host-dir-create':
                    with HostStore(self.workbench.browser.root) as store:
                        for directory in sorted(state['directories'], key=lambda x: (x.count('/'), os.fsencode(x))):
                            reviewed = state['host_dir_identity'].get(directory)
                            state['host_dir_identity'][directory] = store.ensure_dir(
                                directory, expected=reviewed, expected_dirs=state['host_dir_identity'])
                    state['stage'] = 'download-start'
                elif stage == 'download-start':
                    self._copy_download_next(state, remote)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self._copy_fail(exc)

        def preview_checked(self):
            if len(self.workspace.selected()) != 1 or self._copy is not None:
                self.note_error('Check one file to preview'); return
            name = self.workspace.selected()[0]
            if self.workspace.active == 'host':
                entry = next((x for x in self.workbench.entries if x.name == name), None)
                if entry is None or entry.kind != 'file':
                    self.note_error('Preview needs a regular host file'); return
                self.workbench.cursor = self.workbench.entries.index(entry)
                self.workbench.tab = 'HOST'
                self.workbench.action('preview')
                self.workbench.tab = 'Files'
                return
            if not self._fpga_listing_current():
                self.note_error('Browse the current FPGA folder before Preview'); return
            remote = self.workbench.remote
            if remote is None or remote.file_open or self._preview_guest is not None:
                self.note_error('Browse FPGA and finish the current file operation first'); return
            try:
                source = workspace.guest_path(self.q('#fs-path', Input).value.strip() or '/')
                path = source.rstrip('/') + '/' + name
                output = Path(self.controller.session_output or self.controller.output or '.') / 'files-preview'
                output.mkdir(parents=True, exist_ok=True)
                temporary = output / ('preview-' + uuid.uuid4().hex)
                remote.inspect(path)
                self._preview_guest = {'session': self.controller.session, 'remote': remote,
                                       'path': path, 'temporary': temporary, 'stage': 'inspect'}
            except (OSError, ValueError) as exc:
                self.note_error(str(exc))

        def advance_guest_preview(self):
            state = self._preview_guest
            if state is None:
                return
            remote = self.workbench.remote
            if state['session'] is not self.controller.session or remote is not state['remote'] or remote.file_fault:
                self._preview_guest = None
                self.note_error('FPGA preview invalidated by session change or file fault'); return
            if remote.file_open:
                return
            if state['stage'] == 'inspect':
                info = remote.stat_result
                if info is None or info['path'] != state['path'] or not stat.S_ISREG(info['mode']):
                    self._preview_guest = None
                    self.note_error('Preview requires a regular FPGA file'); return
                try:
                    remote.read(state['path'], state['temporary'], length=65536)
                    state['stage'] = 'read'
                except (OSError, ValueError) as exc:
                    self._preview_guest = None
                    self.note_error(str(exc))
                return
            receipt = remote.download
            self._preview_guest = None
            if receipt is None or receipt.get('guest_path') != state['path'] or receipt.get('path') != str(state['temporary']):
                self.note_error('FPGA preview read did not verify'); return
            self.workbench.tab = 'Files'
            self.workbench.action('preview')

        def delete_checked(self):
            if self._host_uncertain or self._guest_uncertain:
                self.note_error('Copy outcome uncertain; inspect the drop box or FPGA Inbox and restart the console'); return
            selected = self.workspace.selected()
            if not selected or self._copy is not None or self._delete is not None:
                self.note_error('Check files and finish any copy before Delete'); return
            if self.workspace.active == 'fpga':
                self.start_guest_delete(selected)
                return
            try:
                directory = self.workbench.browser.directory
                prefix = directory.relative_to(self.workbench.browser.root)
                paths = tuple(str(prefix / name) for name in selected)
                with HostStore(self.workbench.browser.root) as store:
                    files, directories = store.delete_manifest(paths)
                affected = [path for path, _ in files] + [path + '/' for path, _ in directories]
                if sum(len(os.fsencode(path)) for path in affected) > 12000:
                    raise workspace.WorkspaceError('delete manifest paths exceed 12 KiB review bound')
            except (OSError, ValueError) as exc:
                self.note_error(str(exc)); return
            def execute():
                try:
                    with HostStore(self.workbench.browser.root) as store:
                        for path, identity in files:
                            store.delete(path, identity)
                        for path, identity in directories:
                            store.delete_dir(path, identity)
                    self.workspace.checked['host'].clear()
                    self.workspace.active = None
                    self.workbench.refresh()
                    self.workspace.progress = f'Deleted {len(affected)} checked Host path(s)'
                except (OSError, ValueError) as exc:
                    if isinstance(exc, HostPublicationUncertain):
                        self._host_uncertain = True
                    self.note_error('Delete stopped: ' + str(exc))
            self.push_screen(ManifestConfirmScreen('Delete checked Host paths?', affected, execute))

        def start_guest_delete(self, selected):
            remote = self.workbench.remote
            if remote is None or self._files_mode is None or self._files_mode.get('stage') != 'active':
                self.note_error('Press Browse FPGA before deleting its files'); return
            if not getattr(remote.controls, 'file_delete', False):
                self.note_error('This relay cannot delete FPGA files'); return
            try:
                if not self._fpga_listing_current():
                    raise workspace.WorkspaceError('Browse the current FPGA folder before Delete')
                source = workspace.guest_path(self.q('#fs-path', Input).value.strip() or '/')
                queue = [(name, source.rstrip('/') + '/' + name) for name in selected]
                self._delete = {'session': self.controller.session, 'remote': remote,
                                'side': 'fpga', 'stage': 'inspect-start', 'queue': queue,
                                'files': [], 'directories': [], 'nodes': 0, 'index': 0, 'done': []}
                self.workspace.progress = f'Inspecting {len(selected)} checked FPGA item(s) before Delete'
            except (OSError, ValueError) as exc:
                self.note_error(str(exc))

        def confirm_guest_delete(self, state):
            if self._delete is not state or state['session'] is not self.controller.session or state['stage'] != 'review':
                self.note_error('FPGA delete review expired'); return
            state['stage'] = 'recheck-start'
            self.workspace.progress = 'Deleting approved FPGA paths …'

        def _delete_stop(self, reason):
            state, self._delete = self._delete, None
            count = len(state['done']) if state else 0
            key = state.get('_control_job') if state else None
            if key and key in self.control.jobs:
                self.control.jobs[key]['error'] = {'code': 'cancelled' if 'cancelled' in str(reason) else 'operation_failed',
                                                   'message': str(reason)[:1024]}
                self.control.jobs[key]['result'] = {'deleted': count}
            self.workspace.progress = f'Delete stopped after {count} path(s): {reason}'
            self.note_error(self.workspace.progress)

        def advance_delete(self):
            state = self._delete
            if state is None:
                return
            remote = self.workbench.remote
            if (state['session'] is not self.controller.session or remote is not state['remote'] or
                    remote is None or remote.file_fault or remote.child_fault):
                self._delete_stop('Files session changed or uncertain'); return
            try:
                stage = state['stage']
                if stage == 'cancelling':
                    if not remote.file_open:
                        self._delete_stop('cancelled after guest acknowledgement')
                    return
                if stage == 'inspect-start':
                    if not state['queue']:
                        affected = [x['path'] for x in state['files']] + [x['path'] + '/' for x in state['directories']]
                        if not affected or sum(len(os.fsencode(p)) for p in affected) > 12000:
                            raise workspace.WorkspaceError('empty or oversized FPGA delete review')
                        state['directories'].sort(key=lambda x: x['path'].count('/'), reverse=True)
                        state['stage'] = 'review'
                        self.push_screen(ManifestConfirmScreen('Delete checked FPGA paths?', affected,
                                                               lambda state=state: self.confirm_guest_delete(state)))
                        return
                    state['nodes'] += 1
                    if state['nodes'] > workspace.MAX_NODES:
                        raise workspace.WorkspaceError('FPGA Delete exceeds 256 visited entries')
                    relative, path = state['queue'].pop(0)
                    workspace.relative(relative)
                    remote.inspect(path)
                    state.update(stage='inspect-wait', inspecting=(relative, path))
                elif stage == 'inspect-wait':
                    if remote.file_open: return
                    relative, path = state['inspecting']
                    info = remote.stat_result
                    if info is None or info['path'] != path:
                        raise workspace.WorkspaceError('FPGA Delete inspection failed')
                    expected = (info['device'], info['inode'], info['size'], info['mode'])
                    if stat.S_ISDIR(info['mode']):
                        state['directories'].append({'path': path, 'expected': expected})
                        remote.browse(path)
                        state['stage'] = 'list-wait'
                    elif stat.S_ISREG(info['mode']):
                        state['files'].append({'path': path, 'expected': expected})
                        if len(state['files']) > workspace.MAX_FILES:
                            raise workspace.WorkspaceError('FPGA Delete exceeds 64 files')
                        state['stage'] = 'inspect-start'
                    else:
                        raise workspace.WorkspaceError('FPGA links and special files cannot be deleted')
                elif stage == 'list-wait':
                    if remote.file_open: return
                    relative, path = state['inspecting']
                    if remote.listed_path != path or remote.listed_truncated:
                        raise workspace.WorkspaceError('FPGA Delete folder listing incomplete')
                    for raw in sorted(remote.entries):
                        name = os.fsdecode(raw)
                        if name in ('.', '..'): continue
                        workspace.component(name)
                        child = relative + '/' + name
                        workspace.relative(child)
                        state['queue'].append((child, path.rstrip('/') + '/' + name))
                    state['stage'] = 'inspect-start'
                elif stage == 'review':
                    return
                elif stage == 'recheck-start':
                    if state['index'] >= len(state['files']):
                        state['index'] = 0
                        state['stage'] = 'rmdir-start'; return
                    item = state['files'][state['index']]
                    remote.inspect(item['path'])
                    state['stage'] = 'recheck-wait'
                elif stage == 'recheck-wait':
                    if remote.file_open: return
                    item = state['files'][state['index']]
                    info = remote.stat_result
                    if (info is None or info['path'] != item['path'] or
                            (info['device'], info['inode'], info['size'], info['mode']) != item['expected']):
                        raise workspace.WorkspaceError('FPGA delete target changed after approval')
                    self._build_copy_receipt = None
                    remote.delete_guest(item['path'])
                    state['pending_job'] = remote.job
                    state['stage'] = 'delete-wait'
                elif stage == 'delete-wait':
                    if remote.file_open: return
                    item = state['files'][state['index']]
                    if remote.deleted != {'path': item['path'], 'job': state['pending_job']}:
                        raise workspace.WorkspaceError('FPGA delete receipt missing')
                    state['done'].append(item['path'])
                    state['index'] += 1
                    state['stage'] = 'recheck-start'
                elif stage == 'rmdir-start':
                    if state['index'] >= len(state['directories']):
                        count = len(state['done'])
                        key = state.get('_control_job')
                        if key and key in self.control.jobs:
                            self.control.jobs[key]['result'] = {'deleted': count}
                        self._delete = None
                        self.workspace.checked['fpga'].clear()
                        self.workspace.active = None
                        self.workspace.progress = f'Deleted {count} checked FPGA path(s)'
                        self.controller.model.log.append(self.workspace.progress)
                        return
                    item = state['directories'][state['index']]
                    remote.inspect(item['path'])
                    state['stage'] = 'rmdir-recheck-wait'
                elif stage == 'rmdir-recheck-wait':
                    if remote.file_open: return
                    item = state['directories'][state['index']]
                    info = remote.stat_result
                    if (info is None or info['path'] != item['path'] or
                            (info['device'], info['inode'], info['mode']) !=
                            (item['expected'][0], item['expected'][1], item['expected'][3])):
                        raise workspace.WorkspaceError('FPGA directory changed after approval')
                    remote.guest_directory(item['path'], remove=True)
                    state.update(stage='rmdir-wait', pending_job=remote.job)
                elif stage == 'rmdir-wait':
                    if remote.file_open: return
                    item = state['directories'][state['index']]
                    if remote.directory_result != {'path': item['path'], 'removed': True,
                                                    'job': state['pending_job']}:
                        raise workspace.WorkspaceError('FPGA directory deletion receipt missing')
                    state['done'].append(item['path'] + '/')
                    state['index'] += 1
                    state['stage'] = 'rmdir-start'
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self._delete_stop(str(exc))

    return ConsoleApp()


def make(a):
    """CLI flags win; the saved settings fill what the flags leave unset (SDK manifest). The listing directory is
    the CLI override or the drop box: a saved host_directory is never consulted (the TUI shows the drop box)."""
    saved, note = {}, None
    if a.interactive and not a.port:
        try:
            note = setup.retire_serial_backend()
        except (ValueError, OSError):
            note = None
        try:
            saved = setup.load()
        except (ValueError, OSError):
            saved = {}
    baud = getattr(a, 'baud', 2000000)
    opener = ((lambda port: core.WindowsSerial(a.windows_python, port, baud=baud))
              if a.windows_python else (lambda port: core.open_port(port, baud=baud)))
    controller = Controller(port=a.port, output=a.output, prompt=a.prompt, nonce=a.nonce,
                            helper=a.helper, opener=opener, text_output=a.text_output)
    controller.initial_baud = baud
    controller.model.status.baud = baud
    if note:
        controller.model.log.append(note)
    controller.windows_python = a.windows_python  # the setup form prefills it honestly
    controller.jtag_settings = {k: str(getattr(a, k, None) or saved.get(k, setup.DEFAULTS.get(k, '')))
                                for k in (*setup.JTAG_KEYS, 'quartus_bin', 'windows_python', 'wsl_distro')}
    controller.jtag_settings = setup.jtag_settings(controller.jtag_settings)
    host_directory = a.host_directory or str(setup.dropbox())
    if not Path(host_directory).is_dir():
        host_directory = str(setup.dropbox())  # a missing override is never used blindly; the drop box is the default
    manifest = a.sdk_manifest or saved.get('sdk_manifest') or None
    if manifest and not Path(manifest).is_file():
        manifest = None
    return controller, Workbench(host_directory, manifest)


async def smoke(size=(100, 40)):
    controller, workbench = Controller(), Workbench(setup.dropbox())
    app = build_app(controller, workbench)
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        masthead = str(app.query_one('#masthead').renderable)
        for pane in ('linux', 'vga', 'terminal'):
            await pilot.click(f'#tabs Tab#--content-tab-{pane}')
            await pilot.pause()
        active = app.query_one('#tabs').active
    return {'mode': 'SMOKE_TEST_NO_DEVICE', 'ui': 'textual', 'size': list(size), 'masthead': masthead, 'final_tab': active}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--smoke-test', action='store_true')
    ap.add_argument('--plan', action='store_true')
    ap.add_argument('--interactive', action='store_true', help='start disconnected even without a port')
    ap.add_argument('--port')
    ap.add_argument('--baud', type=int, choices=(2000000, 500000, 115200), default=2000000, help='explicit initial UART baud; no detection (500000/115200 only for legacy N2L1/PMON images)')
    ap.add_argument('--output', help='workdir directory; each explicit connect creates a fresh session-N directory')
    ap.add_argument('--prompt', default='# ')
    ap.add_argument('--nonce', default='a5c0de00')
    ap.add_argument('--helper', help='explicitly deployed /tmp/NAME/vga_text_read')
    ap.add_argument('--text-output', choices=core.TEXT_OUTPUTS, default='stdout')
    ap.add_argument('--windows-python', help='WSL path to native python.exe; no auto-discovery')
    ap.add_argument('--host-directory', help=f'Host Files browsing root instead of the drop box {setup.DROPBOX} (scripts, tests); no automatic scan')
    for key in (*setup.JTAG_KEYS, 'quartus_bin', 'wsl_distro'):
        ap.add_argument('--' + key.replace('_', '-'), help=setup.HINTS[key])
    ap.add_argument('--sdk-manifest', help='explicit local SDK manifest for HOST builds')
    a = ap.parse_args(argv)
    if a.plan or not (a.smoke_test or a.interactive or a.port):
        print(json.dumps(plan(), indent=2)); return 0
    try:
        dependency_fallback()
    except ValueError as exc:
        print(str(exc), file=sys.stderr); return 2
    if a.smoke_test:
        import asyncio
        print(json.dumps(asyncio.run(smoke()))); return 0
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print('interactive console requires a terminal', file=sys.stderr); return 2
    # Agent shells can export NO_COLOR for their own plain CLI transcripts.
    # Textual reads it while constructing its console, so clear it only in
    # this interactive child. One-shot CLI/plan output keeps the inherited env.
    inherited_no_color = os.environ.pop('NO_COLOR', None)
    try:
        controller, workbench = make(a)
        app = build_app(controller, workbench, show_setup=a.interactive and not a.port)
        try:
            app.run()
        finally:
            error = shutdown(controller, workbench)
    finally:
        if inherited_no_color is not None:
            os.environ['NO_COLOR'] = inherited_no_color
        else:
            os.environ.pop('NO_COLOR', None)
    if error:
        print(error, file=sys.stderr); return 1
    return 0


def shutdown(controller, workbench):
    """Local worker first (it owns no transport), then the single UART owner; never skipped.
    Returns the refusal text, if any, so the caller can report it after the terminal is restored;
    a HOST worker that has not stopped never prevents the UART owner's disconnect from running."""
    problems = []
    try:
        workbench.close()
    except host.WorkbenchError as exc:
        problems.append(str(exc))
    finally:
        try:
            controller.disconnect()
        except core.ConsoleError as exc:
            problems.append(str(exc))
    return '; '.join(problems) or None


if __name__ == '__main__':
    raise SystemExit(main())
