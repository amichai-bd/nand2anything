#!/usr/bin/env python3
"""Textual console for the nand2tetris backend in n2t_console.py.

Keyboard mode sends PS/2 set-2 make/break codes through KeyboardTransport.
Escape, or the Keys button, leaves keyboard mode. Auto-refresh is off until
the operator turns it on; a frame readout is about 1.5 s at 115200 baud.
Program, MIF update and poke ask for confirmation. See wiki/tools/n2t-tui/SPEC.md.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from rich.text import Text

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, ScrollableContainer
from textual.screen import Screen
from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, OptionList, Static
from textual.widgets.option_list import Option

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.nand2tetris.tools.n2t_console import (  # noqa: E402
    DEFAULT_INTERVAL, ROOT, Console, ConsoleError, load_config, parse_interval,
)

class Confirm(Screen):
    """Yes/No for a board-changing action."""

    def __init__(self, prompt: str) -> None:
        super().__init__()
        self.prompt = prompt

    def compose(self) -> ComposeResult:
        yield Label(self.prompt)
        yield Button("Yes", id="yes")
        yield Button("No", id="no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class KeyCatcher(Static):
    """Focused only in keyboard mode so keys are not eaten by other widgets."""

    can_focus = True

    def on_key(self, event) -> None:
        app = self.app
        if not isinstance(app, N2tConsoleApp) or not app.keyboard_mode:
            return
        if event.key == "escape":
            app.leave_keyboard()
            event.stop()
            return
        name = event.key if event.key in {"left", "right", "up", "down", "enter"} else (event.character or event.key)
        app.run_worker(lambda: app._job(lambda: app.backend.send_key(name),
                                       lambda result: app.set_status(f"sent {name}")), thread=True)
        event.stop()


class N2tConsoleApp(App):
    """One-screen console: programs, jobs, frame, UART log, keyboard."""

    TITLE = "n2t console"
    CSS = """
    #buttons { height: 3; }
    #programs { height: 5; }
    #frame-view { height: 1fr; overflow: auto auto; }
    #frame { width: 256; height: 64; }
    #buttons Button { width: 1fr; min-width: 8; }
    #peek-row Input { width: 1fr; min-width: 8; }
    #peek-row Button { width: 8; min-width: 8; }
    #auto { width: 43; }
    #mode { height: 3; }
    #log { height: 7; }
    #keys { height: 1; }
    #peek-row { height: 3; }
    """
    BINDINGS = [
        Binding("r", "refresh", "Refresh"),
        Binding("k", "keyboard", "Keyboard"),
    ]

    def __init__(self, backend: Console) -> None:
        super().__init__()
        self.backend = backend
        self.keyboard_mode = False
        self.frame_auto = False
        self.frame_text = ""
        self._auto_timer = None
        self._frame_pending = False

    def base_widget(self, selector, kind=None):
        return self.screen_stack[0].query_one(selector, kind)

    def compose(self) -> ComposeResult:
        yield Header()
        yield Horizontal(
            Button("Build", id="build"),
            Button("FPGA", id="fpga"),
            Button("MIF", id="mif"),
            Button("Program", id="program"),
            Button("Frame", id="refresh"),
            Button("PNG", id="png"),
            Button("Keys", id="keyboard"),
            id="buttons",
        )
        yield OptionList(*(Option(name, id=name) for name in self.backend.programs()), id="programs")
        yield Checkbox("CPU emits no UART prints (quiet program)", value=self.backend.quiet_program, id="mode")
        with ScrollableContainer(id="frame-view"):
            yield Static("frame: (not read)", id="frame", markup=False)
        yield Static("log:", id="log", markup=False)
        yield KeyCatcher("keyboard mode off — Keys or k to enter, Esc to leave", id="keys")
        yield Horizontal(
            Checkbox(f"Auto-refresh ({DEFAULT_INTERVAL:g}s, frame ~1.5s)", value=False, id="auto"),
            Input(value=str(DEFAULT_INTERVAL), id="interval"),
            Input(placeholder="address", id="address"),
            Input(placeholder="value", id="value"),
            Button("Peek", id="peek"),
            Button("Poke", id="poke"),
            id="peek-row",
        )
        yield Footer()

    def on_mount(self) -> None:
        programs = self.base_widget("#programs", OptionList)
        if programs.option_count:
            programs.highlighted = 0
        # Tail of the job log and any program prints. Not Textual's auto_refresh.
        self.set_interval(0.5, self.refresh_log)

    def set_status(self, text: str) -> None:
        self.backend.note(text)
        self.refresh_log()

    def refresh_log(self) -> None:
        if not self.is_running:
            return
        if self.backend.transport is not None and self.backend.streaming and not self.keyboard_mode:
            try:
                self.backend.poll_prints()
            except ConsoleError as error:
                self.backend.note(str(error))
        prints = "".join(self.backend.prints)[-400:]
        lines = "\n".join(self.backend.tail(8))
        widget = self.base_widget("#log", Static)
        widget.update(Text(f"{lines}\n{prints}".rstrip() or "log:"))

    def selected_program(self) -> str:
        widget = self.base_widget("#programs", OptionList)
        if widget.highlighted is None:
            raise ConsoleError("no program selected")
        option = widget.get_option_at_index(widget.highlighted)
        return str(option.id)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "build":
            name = self.selected_program()
            self.run_worker(lambda: self._build(name), thread=True)
        elif bid == "fpga":
            name = self.selected_program()
            self.run_worker(lambda: self._fpga(name), thread=True)
        elif bid == "mif":
            self.push_screen(Confirm("Update the MIF inside the SOF?"), self._mif_answer)
        elif bid == "program":
            self.push_screen(Confirm("Program the SOF onto the board?"), self._program_answer)
        elif bid == "refresh":
            self.action_refresh()
        elif bid == "png":
            self.run_worker(self._png, thread=True)
        elif bid == "keyboard":
            self.action_keyboard()
        elif bid == "peek":
            address = self.base_widget("#address", Input).value
            self.run_worker(lambda: self._peek(address), thread=True)
        elif bid == "poke":
            self.push_screen(Confirm("Poke this word into Hack memory?"), self._poke_answer)

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if event.checkbox.id == "mode":
            self.backend.quiet_program = event.value
            self.set_status("quiet-program acknowledged" if event.value else "print-streaming mode")
            return
        if event.checkbox.id != "auto":
            return
        self.frame_auto = event.value
        if self._auto_timer is not None:
            self._auto_timer.stop()
            self._auto_timer = None
        if not self.frame_auto:
            return
        try:
            seconds = parse_interval(self.base_widget("#interval", Input).value)
        except ConsoleError as error:
            self.frame_auto = False
            event.checkbox.value = False
            self.set_status(str(error))
            return
        self._auto_timer = self.set_interval(seconds, self.action_refresh)

    def action_keyboard(self) -> None:
        if self.keyboard_mode:
            self.leave_keyboard()
        else:
            self.keyboard_mode = True
            self.base_widget("#keys", KeyCatcher).update("keyboard mode — Esc leaves")
            self.base_widget("#keys", KeyCatcher).focus()
            self.set_status("keyboard mode on")

    def leave_keyboard(self) -> None:
        self.keyboard_mode = False
        catcher = self.base_widget("#keys", KeyCatcher)
        catcher.update("keyboard mode off — Keys or k to enter, Esc to leave")
        self.set_status("keyboard mode off")

    def action_refresh(self) -> None:
        if not self.is_running:
            return
        if not self._frame_pending:
            self._frame_pending = True
            self.run_worker(self._frame, thread=True)

    def _show_frame(self, rows) -> None:
        if not self.is_running:
            return
        self.frame_text = self.console_render(rows)
        self.base_widget("#frame", Static).update(self.frame_text)

    @staticmethod
    def console_render(rows) -> str:
        from src.nand2tetris.tools.n2t_console import render_frame
        return render_frame(rows)

    def _job(self, action, show):
        """Run one backend action and show success or its normalized error."""
        try:
            result = action()
        except ConsoleError as error:
            self.call_from_thread(self.set_status, f"error: {error}")
        else:
            self.call_from_thread(show, result)

    def _frame(self):
        try:
            self._job(self.backend.read_frame, self._show_frame)
        finally:
            self._frame_pending = False

    def _build(self, name):
        self._job(lambda: self.backend.build(name),
                  lambda result: self.set_status(f"built {result['rom']}"))

    def _fpga(self, name):
        output = ROOT / "workdir" / "n2t" / "console" / "fpga" / name
        self._job(lambda: self.backend.fpga_build(name, output),
                  lambda result: self.set_status(f"sof {result.get('sof')}"))

    def _mif_answer(self, yes):
        if yes:
            name = self.selected_program()
            self.run_worker(lambda: self._mif(name), thread=True)

    def _mif(self, name):
        def update():
            if not self.backend.last_project:
                raise ConsoleError("no staged project; run FPGA build first")
            rom = ROOT / "workdir" / "n2t" / "console" / name / "rom.hex"
            return self.backend.mif_update(self.backend.last_project, rom)
        self._job(update, lambda result: self.set_status(f"mif updated {result.get('sof')}"))

    def _program_answer(self, yes):
        if yes:
            self.base_widget("#mode", Checkbox).value = False
            self.run_worker(self._program, thread=True)

    def _program(self):
        def program():
            if not self.backend.last_sof:
                raise ConsoleError("no SOF; run FPGA build or MIF update first")
            return self.backend.program(self.backend.last_sof)
        self._job(program, lambda result: self.set_status(f"programmed {result.get('cable')}"))

    def _png(self):
        self._job(lambda: self.backend.save_png(ROOT / "workdir" / "n2t" / "console" / "frame.png"),
                  lambda result: self.set_status(f"wrote {result['png']}"))

    def _peek(self, address):
        self._job(lambda: self.backend.peek_text(address),
                  lambda result: self.set_status(f"peek {result['address']:#x} = {result['value']:#06x}"))

    def _poke_answer(self, yes):
        if yes:
            address = self.base_widget("#address", Input).value
            value = self.base_widget("#value", Input).value
            self.run_worker(lambda: self._poke(address, value), thread=True)

    def _poke(self, address, value):
        self._job(lambda: self.backend.poke_text(address, value),
                  lambda result: self.set_status(f"poke {result['address']:#x} = {result['value']:#06x}"))


def main(argv=None, *, console: Console | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", help="serial port (default: cfg/console.json)")
    parser.add_argument("--cable", help="JTAG cable name or index")
    parser.add_argument("--config", type=Path)
    args = parser.parse_args(argv)
    try:
        if console is None:
            config = load_config(args.config)
            port = args.port or config["uart_port"]
            cable = args.cable if args.cable is not None else config["jtag_cable"]
            console = Console(port=port, cable=cable, jtag_config=config.get("keyboard", {}))
            try:
                console.open_serial()
            except ConsoleError as error:
                if error.code == 5:
                    print(str(error), file=sys.stderr)
                    return error.code
                console.note(str(error))
                console.port = None
        app = N2tConsoleApp(console)
        app.run()
    except ConsoleError as error:
        print(str(error), file=sys.stderr)
        return error.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
