#!/usr/bin/env python3
"""Minimal nand2tetris console backend and headless CLI.

One process owns the serial port and the JTAG cable. The port is never
discovered: it is the explicit ``--port`` or ``cfg/console.json``. Print
streaming and the debug bridge share one UART. Bridge responses have TX
priority on the board, so this host pauses print streaming and drains the
line before every bridge command, then resumes. Programs land in the ROM
MIF inside the SOF; nothing is loaded over UART.

Quartus (``n2t_quartus``) and the JTAG keyboard sender are optional imports.
When either is missing the command fails with "not available on this branch".
See wiki/tools/n2t-tui/SPEC.md.
"""
from __future__ import annotations

import argparse
import errno
import io
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[3]
SW = ROOT / "src/nand2tetris/sw"
CONFIG_PATH = ROOT / "src/nand2tetris/cfg/console.json"
NOT_AVAILABLE = "not available on this branch"
SCREEN_WIDTH, SCREEN_HEIGHT = 512, 256
COMMAND_TIMEOUT = 2.0
DRAIN_TIMEOUT = 0.05
DEFAULT_INTERVAL = 2.0
EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_UNAVAILABLE, EXIT_CONFIRM, EXIT_BUSY = 0, 1, 2, 3, 4, 5

# PS/2 scan-code set 2, the same map hack_ps2_keys.sv decodes. Values are the
# make code; a break is F0 then that code. Arrows are extended (E0 prefix).
_BREAK, _EXTEND, _SHIFT = 0xF0, 0xE0, 0x12
_SET2 = {
    "a": 0x1C, "b": 0x32, "c": 0x21, "d": 0x23, "e": 0x24, "f": 0x2B, "g": 0x34,
    "h": 0x33, "i": 0x43, "j": 0x3B, "k": 0x42, "l": 0x4B, "m": 0x3A, "n": 0x31,
    "o": 0x44, "p": 0x4D, "q": 0x15, "r": 0x2D, "s": 0x1B, "t": 0x2C, "u": 0x3C,
    "v": 0x2A, "w": 0x1D, "x": 0x22, "y": 0x35, "z": 0x1A,
    "0": 0x45, "1": 0x16, "2": 0x1E, "3": 0x26, "4": 0x25, "5": 0x2E, "6": 0x36,
    "7": 0x3D, "8": 0x3E, "9": 0x46,
    " ": 0x29, "enter": 0x5A,
}
_ARROWS = {"left": 0x6B, "up": 0x75, "right": 0x74, "down": 0x72}
_LAZY = object()


class ConsoleError(Exception):
    """A console operation failed. ``code`` is the process exit status."""

    def __init__(self, message: str, code: int = EXIT_FAIL) -> None:
        super().__init__(message)
        self.code = code


class PortBusy(ConsoleError):
    def __init__(self, port: str) -> None:
        super().__init__(f"serial port busy: {port}", EXIT_BUSY)


class Unavailable(ConsoleError):
    def __init__(self, message: str = NOT_AVAILABLE) -> None:
        super().__init__(message, EXIT_UNAVAILABLE)


class NeedsConfirm(ConsoleError):
    def __init__(self, message: str) -> None:
        super().__init__(message, EXIT_CONFIRM)


class KeyboardTransport:
    """Sends a list of raw scan-code bytes. The JTAG sender is not on this branch."""

    def send(self, codes: list[int]) -> None:
        raise Unavailable()


def load_config(path: Path | None = None) -> dict:
    """Lab defaults live in cfg/console.json. Callers may override port and cable."""
    file = Path(path) if path else CONFIG_PATH
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ConsoleError(f"config {file}: {error}") from error
    for key in ("uart_port", "baud", "jtag_cable"):
        if key not in data:
            raise ConsoleError(f"config {file} missing {key}")
    if int(data["baud"]) != 115200:
        raise ConsoleError("config baud must be 115200")
    data["jtag_cable"] = str(data["jtag_cable"])
    return data


def output_dir(path: Path | str) -> Path:
    resolved = Path(path).resolve()
    workdir = (ROOT / "workdir").resolve()
    if not resolved.is_relative_to(workdir) or resolved == workdir:
        raise ConsoleError(f"output {path} must be below {workdir}")
    return resolved


def output_file(path: Path | str) -> Path:
    resolved = Path(path).resolve()
    parent = output_dir(resolved.parent)
    parent.mkdir(parents=True, exist_ok=True)
    return parent / resolved.name


def list_programs(sw: Path | None = None) -> list[str]:
    """Directory names under sw/ that contain Jack, VM or asm sources.

    ``os`` is the operating system added to every build, not a program.
    """
    root = sw or SW
    names = []
    if not root.is_dir():
        raise ConsoleError(f"software directory not found: {root}")
    for path in sorted(root.iterdir()):
        if not path.is_dir() or path.name == "os" or path.name.startswith("."):
            continue
        if any(child.is_file() and child.suffix in {".jack", ".vm", ".asm"} for child in path.iterdir()):
            names.append(path.name)
    return names


def program_sources(name: str, sw: Path | None = None) -> list[Path]:
    root = sw or SW
    if name == "os" or name not in list_programs(root):
        raise ConsoleError(f"unknown program {name!r}")
    return [root / name, root / "os"]


def build_program(name: str, output: Path | str, sw: Path | None = None) -> dict:
    """Build ``name`` plus sw/os into a ROM hex below workdir/."""
    from src.nand2tetris.tools import n2t_build

    try:
        summary = n2t_build.build(program_sources(name, sw), output)
    except n2t_build.BuildError as error:
        raise ConsoleError(str(error)) from None
    return {"output": str(summary["output"]), "rom": str(summary["rom"]), "words": summary["words"]}


def scan_codes(name: str) -> list[int]:
    """Make then break codes for one terminal key. Arrows are E0-prefixed."""
    if name in _ARROWS:
        scan = _ARROWS[name]
        return [_EXTEND, scan, _EXTEND, _BREAK, scan]
    shifted = len(name) == 1 and name.isupper() and name.lower() in _SET2
    key = name.lower() if shifted else {"space": " ", "return": "enter"}.get(name, name)
    if key not in _SET2:
        raise ConsoleError(f"unmapped key {name!r}")
    scan = _SET2[key]
    codes = [scan, _BREAK, scan]
    if shifted:
        codes = [_SHIFT, *codes, _BREAK, _SHIFT]
    return codes


def parse_interval(text: str) -> float:
    try:
        value = float(text)
    except ValueError as error:
        raise ConsoleError(f"bad interval {text!r}") from error
    if value <= 0:
        raise ConsoleError("interval must be positive")
    return value


def downscale_2x(rows: list[list[int]]) -> list[list[int]]:
    """OR-reduce each 2x2 block. 512x256 becomes 256x128."""
    if len(rows) != SCREEN_HEIGHT or any(len(row) != SCREEN_WIDTH for row in rows):
        raise ConsoleError(f"expected a {SCREEN_WIDTH}x{SCREEN_HEIGHT} frame, got {len(rows)} rows")
    small = []
    for y in range(0, SCREEN_HEIGHT, 2):
        small.append([
            1 if rows[y][x] or rows[y][x + 1] or rows[y + 1][x] or rows[y + 1][x + 1] else 0
            for x in range(0, SCREEN_WIDTH, 2)
        ])
    return small


def render_frame(rows: list[list[int]]) -> str:
    """2x-downscaled frame as Unicode half-blocks, 256 columns by 64 rows.

    Each character covers two downscaled pixels: space, ▀, ▄ or █.
    """
    small = downscale_2x(rows)
    glyphs = " ▀▄█"
    lines = []
    for y in range(0, len(small), 2):
        lines.append("".join(glyphs[small[y][x] + 2 * small[y + 1][x]] for x in range(len(small[0]))))
    return "\n".join(lines)


def frame_png_bytes(rows: list[list[int]]) -> bytes:
    from src.nand2tetris.tools.hack_emu import png_1bit_bytes

    if len(rows) != SCREEN_HEIGHT or any(len(row) != SCREEN_WIDTH for row in rows):
        raise ConsoleError(f"expected a {SCREEN_WIDTH}x{SCREEN_HEIGHT} frame")
    packed = []
    for row in rows:
        buf = bytearray(SCREEN_WIDTH // 8)
        for x, bit in enumerate(row):
            if bit:
                buf[x // 8] |= 0x80 >> (x % 8)
        packed.append(bytes(buf))
    return png_1bit_bytes(SCREEN_WIDTH, SCREEN_HEIGHT, packed)


def load_uart():
    """Import hack_uart. Missing read_frame is the same as a missing module."""
    try:
        from src.nand2tetris.tools import hack_uart
    except ImportError as error:
        raise Unavailable() from error
    if not hasattr(hack_uart, "read_frame") or not hasattr(hack_uart, "Bridge"):
        raise Unavailable()
    return hack_uart


def load_quartus():
    """Import n2t_quartus. Absent on a branch that does not have the Quartus flow."""
    try:
        from src.nand2tetris.tools import n2t_quartus
    except ImportError as error:
        raise Unavailable() from error
    return n2t_quartus


def open_exclusive(port: str, timeout: float):
    """Open one serial port. Never searches /dev. A busy port is fatal."""
    if not port:
        raise ConsoleError("no serial port configured")
    if not os.path.exists(port):
        raise ConsoleError(f"serial port not found: {port}")
    try:
        import serial
    except ImportError as error:
        raise ConsoleError("pyserial is not installed") from error
    try:
        return serial.Serial(port, baudrate=115200, bytesize=8, parity="N", stopbits=1,
                             timeout=timeout, write_timeout=timeout, exclusive=True)
    except serial.SerialException as error:
        text = str(error).lower()
        if getattr(error, "errno", None) == errno.EBUSY or "busy" in text or "exclusively" in text:
            raise PortBusy(port) from error
        raise ConsoleError(f"serial open failed: {error}") from error


def _tail_file(path: str | None, n: int = 20) -> list[str]:
    if not path:
        return []
    file = Path(path)
    if not file.is_file():
        return []
    return file.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]


class Console:
    """Shared backend for the CLI and the Textual app."""

    def __init__(self, *, port: str | None = None, cable: str | None = None,
                 transport=None, keyboard: KeyboardTransport | None = None,
                 quartus=_LAZY, sw: Path | None = None, frame_source=None,
                 opener=None, command_timeout: float = COMMAND_TIMEOUT) -> None:
        self.port = port
        self.cable = cable
        self.transport = transport
        self.keyboard = keyboard if keyboard is not None else KeyboardTransport()
        self._quartus = quartus
        self.sw = sw
        self.frame_source = frame_source
        self.opener = opener
        self.command_timeout = command_timeout
        self.prints: list[str] = []
        self.lines: list[str] = []
        self.streaming = True
        self.last_sof: str | None = None
        self.last_project: str | None = None
        self._uart_bridge = None
        self._lock = threading.RLock()

    def note(self, line: str) -> None:
        self.lines.append(line)

    def tail(self, n: int = 20) -> list[str]:
        return self.lines[-n:]

    def programs(self) -> list[str]:
        return list_programs(self.sw)

    def build(self, name: str, output: Path | str | None = None) -> dict:
        dest = output if output is not None else ROOT / "workdir" / "n2t" / "console" / name
        self.note(f"build {name}")
        summary = build_program(name, dest, self.sw)
        self.note(f"rom {summary['rom']} ({summary['words']} words)")
        return summary

    def _module(self):
        if self._quartus is _LAZY:
            self._quartus = load_quartus()
        if self._quartus is None:
            raise Unavailable()
        return self._quartus

    def fpga_build(self, name: str, output: Path | str, timeout: float | None = None) -> dict:
        """build_rom, stage (which writes the MIF) and compile. Does not program."""
        module = self._module()
        out = output_dir(output)
        sources = program_sources(name, self.sw)
        self.note("build_rom")
        rom = module.build_rom(sources, out)
        self.note("stage")
        record = module.stage(out, rom)
        project = record["project_dir"]
        self.last_project = str(project)
        limit = timeout if timeout is not None else getattr(module, "COMPILE_TIMEOUT", 3600)
        self.note("compile")
        result = module.compile(project, timeout=limit)
        self._absorb(result)
        return result

    def mif_update(self, project_dir: Path | str, rom_hex: Path | str, timeout: float | None = None) -> dict:
        """write_mif then update_mif. Board-changing: callers confirm first."""
        module = self._module()
        project = Path(project_dir)
        rom = Path(rom_hex)
        self.last_project = str(project)
        self.note("write_mif")
        module.write_mif(project, rom)
        limit = timeout if timeout is not None else getattr(module, "UPDATE_TIMEOUT", 900)
        self.note("update_mif")
        result = module.update_mif(project, rom, timeout=limit)
        self._absorb(result)
        return result

    def detect_cable(self) -> str:
        module = self._module()
        log = output_file(ROOT / "workdir" / "n2t" / "console" / "jtag.log")
        self.note("detect_cable")
        cable = module.detect_cable(log, timeout=30)
        self.note(f"cable {cable}")
        return cable

    def program(self, sof: Path | str, cable: str | None = None, timeout: float | None = None,
                detect: bool = False) -> dict:
        """program the SOF. Uses detect_cable when asked or when no cable is set."""
        module = self._module()
        chosen = None if detect else (cable if cable is not None else self.cable)
        if not chosen:
            chosen = self.detect_cable()
        limit = timeout if timeout is not None else getattr(module, "PROGRAM_TIMEOUT", 120)
        self.note(f"program {sof} cable {chosen}")
        result = module.program(sof, cable=chosen, timeout=limit)
        self._absorb(result)
        return result

    def _absorb(self, result: dict) -> None:
        if isinstance(result, dict):
            if result.get("sof"):
                self.last_sof = str(result["sof"])
            for line in _tail_file(result.get("log")):
                self.note(line)

    def open_serial(self):
        if self.transport is not None:
            return self.transport
        with self._lock:
            if self.transport is None:
                opener = self.opener or open_exclusive
                self.transport = opener(self.port, self.command_timeout)
                self._uart_bridge = None
        return self.transport

    def _uart(self):
        return load_uart()

    def _with_timeout(self, timeout: float):
        transport = self.transport
        old = getattr(transport, "timeout", None)
        if old is not None:
            transport.timeout = timeout
        return old

    def _restore_timeout(self, old) -> None:
        if old is not None and self.transport is not None:
            self.transport.timeout = old

    def drain(self, seconds: float = DRAIN_TIMEOUT) -> str:
        """Read until the line is idle or ``seconds`` elapses. Bytes are prints."""
        transport = self.open_serial()
        parts = []
        old = self._with_timeout(min(0.02, seconds))
        deadline = time.monotonic() + seconds
        try:
            while time.monotonic() < deadline:
                data = transport.read(4096) or b""
                if not data:
                    break
                parts.append(bytes(data))
        finally:
            self._restore_timeout(old)
        text = b"".join(parts).decode("latin-1")
        if text:
            self.prints.append(text)
        return text

    def pause_and_drain(self) -> str:
        """Stop print streaming and drain before a bridge command."""
        self.streaming = False
        return self.drain()

    def resume(self) -> None:
        self.streaming = True

    def _bridge_call(self, fn):
        """Pause, drain, run one bridge operation, resume. Holds the serial lock."""
        with self._lock:
            self.open_serial()
            self.pause_and_drain()
            try:
                return fn()
            except self._uart().BridgeError as error:
                raise ConsoleError(str(error)) from None
            finally:
                self.resume()

    def bridge(self):
        if self._uart_bridge is None or getattr(self._uart_bridge, "transport", None) is not self.transport:
            self._uart_bridge = self._uart().Bridge(self.transport)
        return self._uart_bridge

    def peek(self, address: int) -> int:
        return self._bridge_call(lambda: self.bridge().peek(address))

    def poke(self, address: int, value: int) -> None:
        self._bridge_call(lambda: self.bridge().poke(address, value))

    def peek_text(self, address: str) -> dict:
        uart = self._uart()
        parsed = uart.parse_address(address)
        value = self.peek(parsed)
        return {"address": parsed, "value": value}

    def poke_text(self, address: str, value: str) -> dict:
        uart = self._uart()
        parsed = uart.parse_address(address)
        word = uart.parse_word(value)
        self.poke(parsed, word)
        return {"address": parsed, "value": word}

    def read_frame(self) -> list[list[int]]:
        if self.frame_source is not None:
            return self.frame_source()
        uart = self._uart()

        def read():
            return uart.read_frame(self.transport)

        return self._bridge_call(read)

    def save_png(self, path: Path | str, rows: list[list[int]] | None = None) -> dict:
        dest = output_file(path)
        pixels = rows if rows is not None else self.read_frame()
        dest.write_bytes(frame_png_bytes(pixels))
        white = sum(sum(row) for row in pixels)
        self.note(f"png {dest} white {white}")
        return {"png": str(dest), "width": SCREEN_WIDTH, "height": SCREEN_HEIGHT, "white": white}

    def poll_prints(self) -> str:
        """One short read of program prints. Skipped while a bridge command holds the line."""
        if not self.streaming or self.transport is None:
            return ""
        if not self._lock.acquire(blocking=False):
            return ""
        try:
            old = self._with_timeout(0.02)
            try:
                data = self.transport.read(4096) or b""
            finally:
                self._restore_timeout(old)
        finally:
            self._lock.release()
        if not data:
            return ""
        text = bytes(data).decode("latin-1")
        self.prints.append(text)
        return text

    def uart_log(self, seconds: float) -> str:
        """Bridge.stream until ``seconds`` elapse. No bridge command is sent."""
        if seconds <= 0:
            raise ConsoleError("--seconds must be positive")
        self.open_serial()
        uart = self._uart()
        buf = io.StringIO()
        bridge = uart.Bridge(self.transport)
        deadline = time.monotonic() + seconds
        old = self._with_timeout(min(0.05, seconds))
        try:
            while time.monotonic() < deadline:
                bridge.stream(buf)
        finally:
            self._restore_timeout(old)
        text = buf.getvalue()
        if text:
            self.prints.append(text)
        return text

    def send_key(self, name: str) -> list[int]:
        codes = scan_codes(name)
        self.keyboard.send(codes)
        return codes

    def type_text(self, text: str) -> list[int]:
        sent: list[int] = []
        for char in text:
            sent.extend(self.send_key("enter" if char == "\n" else char))
        return sent


def _emit(payload: dict, code: int = EXIT_OK) -> int:
    print(json.dumps(payload, indent=1, sort_keys=True, default=str))
    return code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", help="serial port (default: cfg/console.json uart_port)")
    parser.add_argument("--cable", help="JTAG cable name or index (default: cfg jtag_cable)")
    parser.add_argument("--config", type=Path, help="console config JSON")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("programs", help="list buildable programs")
    build = commands.add_parser("build", help="build a program plus sw/os to a ROM hex")
    build.add_argument("name")
    build.add_argument("-o", "--output", type=Path)

    fpga = commands.add_parser("fpga-build", help="ROM, stage, full Quartus compile")
    fpga.add_argument("name")
    fpga.add_argument("-o", "--output", type=Path, required=True)
    fpga.add_argument("--timeout", type=float, help="compile timeout in seconds")

    update = commands.add_parser("mif-update", help="rewrite the MIF and reassemble the SOF")
    update.add_argument("-o", "--output", type=Path, required=True, help="staged project directory")
    update.add_argument("--rom", type=Path, required=True)
    update.add_argument("--yes", action="store_true", help="required: this changes the SOF")
    update.add_argument("--timeout", type=float, help="update timeout in seconds")

    program = commands.add_parser("program", help="configure the board with a SOF")
    program.add_argument("--sof", type=Path, required=True)
    program.add_argument("--detect-cable", action="store_true")
    program.add_argument("--yes", action="store_true", help="required: this programs the board")
    program.add_argument("--timeout", type=float, help="program timeout in seconds")

    frame = commands.add_parser("frame", help="read the 512x256 screen and write a PNG")
    frame.add_argument("--png", type=Path, required=True)

    peek = commands.add_parser("peek", help="bridge peek")
    peek.add_argument("address")
    poke = commands.add_parser("poke", help="bridge poke")
    poke.add_argument("address")
    poke.add_argument("value")
    poke.add_argument("--yes", action="store_true", help="required: this writes Hack memory")

    typed = commands.add_parser("type", help="send PS/2 make/break codes for TEXT")
    typed.add_argument("text")

    log = commands.add_parser("uart-log", help="stream program prints for N seconds")
    log.add_argument("--seconds", type=float, required=True)
    return parser


def main(argv=None, *, console: Console | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as error:
        if error.code not in (None, 2):
            raise
        return EXIT_USAGE
    try:
        if console is None:
            config = load_config(args.config)
            console = Console(port=args.port or config["uart_port"],
                              cable=args.cable if args.cable is not None else config["jtag_cable"])
        elif args.port:
            console.port = args.port
        if args.cable is not None:
            console.cable = args.cable
        command = args.command
        if command == "programs":
            return _emit({"command": command, "ok": True, "programs": console.programs()})
        if command == "build":
            summary = console.build(args.name, args.output)
            return _emit({"command": command, "ok": True, **summary, "log": console.tail()})
        if command == "fpga-build":
            result = console.fpga_build(args.name, args.output, timeout=args.timeout)
            return _emit({"command": command, "log": console.tail(), "ok": True, "result": result})
        if command == "mif-update":
            if not args.yes:
                raise NeedsConfirm("mif-update changes the SOF; pass --yes")
            project = args.output
            if not str(project).endswith("src/nand2tetris/fpga"):
                project = project / "src/nand2tetris/fpga"
            result = console.mif_update(project, args.rom, timeout=args.timeout)
            return _emit({"command": command, "log": console.tail(), "ok": True, "result": result})
        if command == "program":
            if not args.yes:
                raise NeedsConfirm("program configures the board; pass --yes")
            result = console.program(args.sof, cable=console.cable, timeout=args.timeout,
                                     detect=args.detect_cable)
            return _emit({"command": command, "log": console.tail(), "ok": True, "result": result})
        if command == "frame":
            saved = console.save_png(args.png)
            return _emit({"command": command, "ok": True, **saved})
        if command == "peek":
            body = console.peek_text(args.address)
            return _emit({"command": command, "ok": True, **body})
        if command == "poke":
            if not args.yes:
                raise NeedsConfirm("poke writes a memory word; pass --yes")
            body = console.poke_text(args.address, args.value)
            return _emit({"command": command, "ok": True, **body})
        if command == "type":
            codes = console.type_text(args.text)
            return _emit({"codes": codes, "command": command, "ok": True})
        if command == "uart-log":
            text = console.uart_log(args.seconds)
            return _emit({"command": command, "ok": True, "text": text})
        raise ConsoleError(f"unknown command {command}", EXIT_USAGE)
    except ConsoleError as error:
        print(str(error), file=sys.stderr)
        return _emit({"command": getattr(args, "command", None), "error": str(error), "ok": False}, error.code)


if __name__ == "__main__":
    sys.exit(main())
