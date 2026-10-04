#!/usr/bin/env python3
"""Minimal nand2tetris console backend and headless CLI.

One process owns the serial port and the JTAG cable. The port is never
discovered: it is the explicit ``--port`` or ``cfg/console.json``. Print
streaming and the debug bridge share one UART. Bridge responses have TX
priority on the board, but an in-flight CPU print can corrupt a response.
Bridge operations require explicit quiet-program acknowledgement. Programs
land in the ROM MIF inside the SOF; nothing is loaded over UART.

Quartus (``n2t_quartus``) is available and imported lazily on first use. The common JTAG sender
requires exact cable/device settings; it performs no discovery.
See wiki/tools/n2t-tui/SPEC.md.
"""
from __future__ import annotations

import argparse
import errno
import fcntl
import importlib
import math
from collections import deque
from functools import wraps
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.nand2tetris.tools.hack_uart import BridgeError
from tools.jtag import n2a_jtag_keyboard as jtag
SW = ROOT / "src/nand2tetris/sw"
CONFIG_PATH = ROOT / "src/nand2tetris/cfg/console.json"
NOT_AVAILABLE = "not available on this branch"
SCREEN_WIDTH, SCREEN_HEIGHT = 512, 256
COMMAND_TIMEOUT = 2.0
DRAIN_TIMEOUT = 0.05
DEFAULT_INTERVAL = 2.0
EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_UNAVAILABLE, EXIT_CONFIRM, EXIT_BUSY = 0, 1, 2, 3, 4, 5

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


def console_errors(fn):
    """Normalize expected input, helper and I/O failures at the backend boundary."""
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ConsoleError:
            raise
        except (BridgeError, OSError, ValueError, RuntimeError, ImportError) as error:
            raise ConsoleError(str(error)) from error
    return call


class KeyboardTransport:
    """Open a bounded JTAG session per action, releasing it before programming."""

    def __init__(self, config=None):
        self.config = config or {}
        self.lock = threading.Lock()

    def _run(self, action):
        settings = jtag.settings(self.config)
        if not settings["jtag_cable"]:
            raise ConsoleError("JTAG unavailable: configure exact cable/device names")
        with self.lock, open("/tmp/n2l-quartus.lock", "a") as handle:
            deadline = time.monotonic() + 30
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise ConsoleError("JTAG Quartus lock unavailable after 30 seconds")
                    time.sleep(0.02)
            transport = jtag.open_transport(settings)
            try:
                return action(jtag.Session(transport))
            finally:
                if transport.close() != "closed":
                    raise ConsoleError("JTAG cleanup unconfirmed; explicit recovery required")

    def send(self, codes):
        return self._run(lambda session: jtag.send_all(
            session, codes, deadline=time.monotonic() + 20))

    def type_text(self, text):
        return self._run(lambda session: jtag.type_text(session, text))


@console_errors
def load_config(path: Path | None = None) -> dict:
    """Lab defaults live in cfg/console.json. Callers may override port and cable."""
    file = Path(path) if path else CONFIG_PATH
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ConsoleError(f"config {file}: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("keyboard", {}), dict):
        raise ConsoleError("config must be an object with a keyboard object")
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


def key_bytes(name: str) -> bytes:
    """Translate one key; only type_text accepts arbitrary multi-character text."""
    named = {"left": b"\x1b[D", "right": b"\x1b[C", "up": b"\x1b[A",
             "down": b"\x1b[B", "home": b"\x1b[H", "end": b"\x1b[F",
             "pageup": b"\x1b[5~", "pagedown": b"\x1b[6~", "insert": b"\x1b[2~",
             "delete": b"\x1b[3~", "backspace": b"\x7f", "tab": b"\t",
             "enter": b"\n", "return": b"\n", "space": b" "}
    if name in named:
        return named[name]
    if len(name) == 1:
        return name.encode()
    raise ConsoleError(f"unsupported key {name!r}")


def scan_codes(name: str) -> list[int]:
    """Make then break codes for one terminal key. Arrows are E0-prefixed."""
    return text_codes(key_bytes(name))


def text_codes(data: bytes) -> list[int]:
    codes, unsupported = jtag.keys_to_scancodes(data)
    if unsupported:
        raise ConsoleError(f"unmapped key bytes {unsupported!r}")
    return list(codes)


def parse_interval(text: str) -> float:
    try:
        value = float(text)
    except ValueError as error:
        raise ConsoleError(f"bad interval {text!r}") from error
    if not math.isfinite(value) or value <= 0:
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
    from src.nand2tetris.tools import hack_uart
    if not hasattr(hack_uart, "read_frame") or not hasattr(hack_uart, "Bridge"):
        raise Unavailable()
    return hack_uart


def load_quartus():
    """Load the landed helper on demand; older checkouts may omit the flow."""
    name = "src.nand2tetris.tools.n2t_quartus"
    if importlib.util.find_spec(name) is None:
        raise Unavailable()
    return importlib.import_module(name)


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
    with file.open("rb") as stream:
        stream.seek(0, os.SEEK_END)
        stream.seek(max(0, stream.tell() - 65536))
        return stream.read(65536).decode("utf-8", errors="replace").splitlines()[-n:]


class Console:
    """Shared backend for the CLI and the Textual app."""

    def __init__(self, *, port: str | None = None, cable: str | None = None,
                 transport=None, keyboard: KeyboardTransport | None = None,
                 quartus=_LAZY, sw: Path | None = None, frame_source=None,
                 opener=None, command_timeout: float = COMMAND_TIMEOUT,
                 quiet_program: bool = False, jtag_config=None) -> None:
        self.port = port
        self.cable = cable
        self.transport = transport
        self.keyboard = keyboard if keyboard is not None else KeyboardTransport(jtag_config)
        self._quartus = quartus
        self.sw = sw
        self.frame_source = frame_source
        self.opener = opener
        self.command_timeout = command_timeout
        self.prints = deque(maxlen=256)
        self.lines = deque(maxlen=512)
        self.quiet_program = quiet_program
        self.last_sof: str | None = None
        self.last_project: str | None = None
        self._uart_bridge = None
        self._lock = threading.RLock()

    def note(self, line: str) -> None:
        self.lines.append(line[-4096:])

    def tail(self, n: int = 20) -> list[str]:
        return list(self.lines)[-n:]

    @console_errors
    def programs(self) -> list[str]:
        return list_programs(self.sw)

    @console_errors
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

    @console_errors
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

    @console_errors
    def mif_update(self, project_dir: Path | str, rom_hex: Path | str, timeout: float | None = None) -> dict:
        """Delegate the complete locked MIF transaction. Callers confirm first."""
        module = self._module()
        project = Path(project_dir)
        rom = Path(rom_hex)
        self.last_project = str(project)
        limit = timeout if timeout is not None else getattr(module, "UPDATE_TIMEOUT", 900)
        self.note("update_mif")
        result = module.update_mif(project, rom, timeout=limit)
        self._absorb(result)
        return result

    @console_errors
    def program(self, sof: Path | str, cable: str | None = None, timeout: float | None = None,
                detect: bool = False) -> dict:
        """Delegate programming and optional cable detection to the locked helper."""
        module = self._module()
        chosen = None if detect else (cable if cable is not None else self.cable)
        limit = timeout if timeout is not None else getattr(module, "PROGRAM_TIMEOUT", 120)
        self.note(f"program {sof} cable {chosen}")
        with self._lock:
            self.quiet_program = False  # a new image needs a fresh acknowledgement
            try:
                result = module.program(sof, cable=chosen or None, timeout=limit)
            finally:
                self.quiet_program = False
        self._absorb(result)
        return result

    def _absorb(self, result: dict) -> None:
        if isinstance(result, dict):
            if result.get("sof"):
                self.last_sof = str(result["sof"])
            for line in _tail_file(result.get("log")):
                self.note(line)

    @console_errors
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
        if hasattr(transport, "timeout"):
            transport.timeout = timeout
        return old

    def _restore_timeout(self, old) -> None:
        if self.transport is not None and hasattr(self.transport, "timeout"):
            self.transport.timeout = old

    @property
    def streaming(self):
        return not self.quiet_program

    def _read_prints(self, seconds):
        old = self._with_timeout(seconds)
        try:
            data = self.transport.read(4096) or b""
        finally:
            self._restore_timeout(old)
        text = bytes(data).decode("latin-1")
        if text:
            self.prints.append(text)
        return text

    def _bridge_call(self, fn):
        """Quiet mode is an operator assertion about the CPU, not host pausing."""
        with self._lock:
            if not self.quiet_program:
                raise NeedsConfirm("bridge requires a CPU-quiet program; acknowledge quiet-program mode")
            self.open_serial()
            deadline = time.monotonic() + DRAIN_TIMEOUT
            while (remaining := deadline - time.monotonic()) > 0:
                if not self._read_prints(min(0.02, remaining)):
                    break
            return fn()

    def bridge(self):
        if self._uart_bridge is None or getattr(self._uart_bridge, "transport", None) is not self.transport:
            self._uart_bridge = self._uart().Bridge(self.transport)
        return self._uart_bridge

    @console_errors
    def peek(self, address: int) -> int:
        return self._bridge_call(lambda: self.bridge().peek(address))

    @console_errors
    def poke(self, address: int, value: int) -> None:
        self._bridge_call(lambda: self.bridge().poke(address, value))

    @console_errors
    def peek_text(self, address: str) -> dict:
        uart = self._uart()
        parsed = uart.parse_address(address)
        value = self.peek(parsed)
        return {"address": parsed, "value": value}

    @console_errors
    def poke_text(self, address: str, value: str) -> dict:
        uart = self._uart()
        parsed = uart.parse_address(address)
        word = uart.parse_word(value)
        self.poke(parsed, word)
        return {"address": parsed, "value": word}

    @console_errors
    def read_frame(self) -> list[list[int]]:
        if self.frame_source is not None:
            if not self.quiet_program:
                raise NeedsConfirm("frame requires quiet-program mode")
            return self.frame_source()
        uart = self._uart()

        def read():
            return uart.read_frame(self.transport)

        return self._bridge_call(read)

    @console_errors
    def save_png(self, path: Path | str, rows: list[list[int]] | None = None) -> dict:
        dest = output_file(path)
        pixels = rows if rows is not None else self.read_frame()
        dest.write_bytes(frame_png_bytes(pixels))
        white = sum(sum(row) for row in pixels)
        self.note(f"png {dest} white {white}")
        return {"png": str(dest), "width": SCREEN_WIDTH, "height": SCREEN_HEIGHT, "white": white}

    @console_errors
    def poll_prints(self) -> str:
        """One bounded read under the serial lock in print-streaming mode."""
        if not self.streaming or self.transport is None or not self._lock.acquire(blocking=False):
            return ""
        try:
            return self._read_prints(0.02)
        finally:
            self._lock.release()

    @console_errors
    def uart_log(self, seconds: float) -> str:
        """Read until the deadline, retaining at most the last 64 KiB."""
        if not math.isfinite(seconds) or seconds <= 0:
            raise ConsoleError("--seconds must be finite and positive")
        with self._lock:
            if not self.streaming:
                raise ConsoleError("uart-log requires print-streaming mode")
            self.open_serial()
            text = ""
            deadline = time.monotonic() + seconds
            while (remaining := deadline - time.monotonic()) > 0:
                text = (text + self._read_prints(min(0.02, remaining)))[-65536:]
            return text

    @console_errors
    def send_key(self, name: str) -> list[int]:
        codes = scan_codes(name)
        if isinstance(self.keyboard, KeyboardTransport):
            self.keyboard.type_text(key_bytes(name))
        else:
            self.keyboard.send(codes)
        return codes

    @console_errors
    def type_text(self, text: str) -> list[int]:
        if isinstance(self.keyboard, KeyboardTransport):
            codes = text_codes(text.encode())
            self.keyboard.type_text(text)
            return codes
        sent: list[int] = []
        for char in text:
            sent.extend(self.send_key("enter" if char == "\n" else char))
        return sent


def _emit(payload: dict, code: int = EXIT_OK) -> int:
    print(json.dumps(payload, indent=1, sort_keys=True, default=str))
    return code


class JsonParser(argparse.ArgumentParser):
    def error(self, message):
        raise ConsoleError(message, EXIT_USAGE)


def build_parser() -> argparse.ArgumentParser:
    parser = JsonParser(description=__doc__.splitlines()[0])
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

    for bridge_parser in (frame, peek, poke):
        bridge_parser.add_argument("--quiet-program", action="store_true",
                                   help="acknowledge the running CPU emits no UART prints")

    typed = commands.add_parser("type", help="send PS/2 make/break codes for TEXT")
    typed.add_argument("text")

    log = commands.add_parser("uart-log", help="stream program prints for N seconds")
    log.add_argument("--seconds", type=float, required=True)
    return parser


def main(argv=None, *, console: Console | None = None) -> int:
    parser = build_parser()
    args = None
    try:
        args = parser.parse_args(argv)
        if console is None:
            config = load_config(args.config)
            console = Console(port=args.port or config["uart_port"],
                              cable=args.cable if args.cable is not None else config["jtag_cable"],
                              jtag_config=config.get("keyboard", {}))
        elif args.port:
            console.port = args.port
        if args.cable is not None:
            console.cable = args.cable
        if getattr(args, "quiet_program", False):
            console.quiet_program = True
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
    except (OSError, ValueError, ImportError, RuntimeError) as error:
        return _emit({"command": getattr(args, "command", None), "error": str(error), "ok": False}, EXIT_FAIL)
    except ConsoleError as error:
        print(str(error), file=sys.stderr)
        return _emit({"command": getattr(args, "command", None), "error": str(error), "ok": False}, error.code)


if __name__ == "__main__":
    sys.exit(main())
