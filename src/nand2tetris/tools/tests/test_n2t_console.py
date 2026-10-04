"""Headless n2t console: fake serial, fake keyboard, fake Quartus, frame glyphs, CLI JSON."""
import contextlib
import io
import json
import os
import time
import threading
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from src.nand2tetris.tools import n2t_console
from src.nand2tetris.tools.n2t_console import (
    NOT_AVAILABLE, ROOT, Console, ConsoleError, PortBusy, Unavailable, render_frame, scan_codes,
)

SCREEN_W, SCREEN_H = 512, 256


class FakeKeyboard:
    def __init__(self):
        self.codes = []

    def send(self, codes):
        self.codes.extend(codes)


class FakeQuartus:
    """Records Quartus-flow calls. It does not invoke Quartus."""

    COMPILE_TIMEOUT, UPDATE_TIMEOUT, PROGRAM_TIMEOUT = 3600, 900, 120

    def __init__(self):
        self.calls = []

    def build_rom(self, sources, output):
        self.calls.append(("build_rom", list(sources), Path(output)))
        return Path(output) / "program" / "rom.hex"

    def write_mif(self, project_dir, rom_hex):
        self.calls.append(("write_mif", Path(project_dir), Path(rom_hex)))
        return {"mif": "hack_rom.mif"}

    def stage(self, output, rom_hex):
        self.calls.append(("stage", Path(output), Path(rom_hex)))
        project = Path(output) / "src/nand2tetris/fpga"
        return {"project_dir": str(project)}

    def compile(self, project_dir, timeout=3600):
        self.calls.append(("compile", Path(project_dir), timeout))
        return {"sof": str(Path(project_dir) / "output_files" / "hack_de2_115.sof"), "log": ""}

    def update_mif(self, project_dir, rom_hex, timeout=900):
        self.calls.append(("update_mif", Path(project_dir), Path(rom_hex), timeout))
        return {"sof": str(Path(project_dir) / "output_files" / "hack_de2_115.sof"), "log": ""}

    def detect_cable(self, log, timeout=30):
        self.calls.append(("detect_cable", Path(log), timeout))
        return "USB-Blaster [USB-0]"

    def program(self, sof, cable=None, timeout=120):
        self.calls.append(("program", str(sof), cable, timeout))
        return {"sof": str(sof), "cable": cable, "log": ""}


class ScriptedSerial:
    """Bytes already on the wire, then a bridge response ahead of later prints."""

    def __init__(self):
        self.rx = bytearray()
        self.held = bytearray()
        self.writes = []
        self.timeout = 2.0
        self.drop = False
        self.peek_word = b"\x12\x34"
        self.closed = False

    def preload(self, data: bytes) -> None:
        self.rx += data

    def cpu_print(self, data: bytes) -> None:
        self.held += data

    def write(self, data) -> None:
        data = bytes(data)
        self.writes.append(data)
        if self.drop:
            return
        if data[:1] == b"R" and len(data) == 3:
            response = self.peek_word
        elif data[:1] == b"W" and len(data) == 5:
            response = b"K"
        elif data[:1] == b"B" and len(data) == 5:
            count = int.from_bytes(data[3:5], "big")
            response = bytearray(count * 2)
            response[0:2] = b"\x00\x01"  # bit 0 of the first word, the leftmost pixel
        else:
            response = b""
        # A bridge response has TX priority over prints that are not yet in flight.
        self.rx += response
        self.rx += self.held
        self.held.clear()

    def read(self, n):
        if not self.rx:
            return b""
        out = bytes(self.rx[:n])
        del self.rx[:n]
        return out

    def close(self) -> None:
        self.closed = True


def blank():
    return [[0] * SCREEN_W for _ in range(SCREEN_H)]


def run_cli(argv, console=None):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = n2t_console.main(argv, console=console)
    text = stdout.getvalue()
    body = json.loads(text) if text.strip() else None
    return code, body, stderr.getvalue()


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / "workdir/n2t/unit-tests"
        parent.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temporary.cleanup)
        self.tree = Path(self.temporary.name)

    def test_programs_exclude_os(self):
        names = n2t_console.list_programs()
        self.assertIn("tetris", names)
        self.assertNotIn("os", names)

    def test_scan_codes_make_break_and_extended_arrows(self):
        self.assertEqual(scan_codes("a"), [0x1C, 0xF0, 0x1C])
        self.assertEqual(scan_codes("A"), [0x12, 0x1C, 0xF0, 0x1C, 0xF0, 0x12])
        self.assertEqual(scan_codes("1"), [0x16, 0xF0, 0x16])
        self.assertEqual(scan_codes(" "), [0x29, 0xF0, 0x29])
        self.assertEqual(scan_codes("enter"), [0x5A, 0xF0, 0x5A])
        self.assertEqual(scan_codes("left"), [0xE0, 0x6B, 0xE0, 0xF0, 0x6B])
        self.assertEqual(scan_codes("up"), [0xE0, 0x75, 0xE0, 0xF0, 0x75])
        self.assertEqual(scan_codes("right"), [0xE0, 0x74, 0xE0, 0xF0, 0x74])
        self.assertEqual(scan_codes("down"), [0xE0, 0x72, 0xE0, 0xF0, 0x72])
        keyboard = FakeKeyboard()
        console = Console(keyboard=keyboard)
        console.type_text("a1 \n")
        self.assertEqual(keyboard.codes, [0x1C, 0xF0, 0x1C, 0x16, 0xF0, 0x16, 0x29, 0xF0, 0x29, 0x5A, 0xF0, 0x5A])

    def test_named_keys_map_and_unsupported_keys_never_send(self):
        keyboard = FakeKeyboard()
        console = Console(keyboard=keyboard)
        for name, expected in (("home", [0xE0, 0x6C, 0xE0, 0xF0, 0x6C]),
                               ("end", [0xE0, 0x69, 0xE0, 0xF0, 0x69]),
                               ("delete", [0xE0, 0x71, 0xE0, 0xF0, 0x71]),
                               ("backspace", [0x66, 0xF0, 0x66]),
                               ("tab", [0x0D, 0xF0, 0x0D])):
            keyboard.codes.clear()
            self.assertEqual(console.send_key(name), expected)
            self.assertEqual(keyboard.codes, expected)
        keyboard.codes.clear()
        for name in ("f1", "ctrl+home", "unknown", "ab", ""):
            with self.assertRaisesRegex(ConsoleError, "unsupported key"):
                console.send_key(name)
            self.assertEqual(keyboard.codes, [])
        # Text remains text even when it spells a supported key name.
        self.assertEqual(console.type_text("home"), [0x33, 0xF0, 0x33, 0x44, 0xF0, 0x44,
                                                    0x3A, 0xF0, 0x3A, 0x24, 0xF0, 0x24])
        # Rejection also occurs before the real adapter opens any JTAG session.
        with mock.patch.object(n2t_console.jtag, "open_transport") as opened:
            with self.assertRaisesRegex(ConsoleError, "unsupported key"):
                Console().send_key("f1")
            opened.assert_not_called()

    def test_keyboard_requires_exact_configuration(self):
        with mock.patch.object(n2t_console.jtag, "open_transport", side_effect=RuntimeError("configure exact cable/device")):
            with self.assertRaisesRegex(ConsoleError, "exact cable/device"):
                Console().send_key("a")

    def test_frame_half_blocks_and_png(self):
        rows = blank()
        rows[0][0] = 1
        rendered = render_frame(rows)
        self.assertEqual(rendered.splitlines()[0][0], "▀")
        self.assertEqual(len(rendered.splitlines()), 64)
        self.assertEqual(len(rendered.splitlines()[0]), 256)
        self.assertNotIn("█", rendered)
        rows[2][0] = 1
        self.assertEqual(render_frame(rows).splitlines()[0][0], "█")
        console = Console(frame_source=lambda: rows, quiet_program=True)
        saved = console.save_png(self.tree / "frame.png")
        self.assertTrue((self.tree / "frame.png").read_bytes().startswith(b"\x89PNG"))
        self.assertEqual(saved["white"], 2)

    def test_quiet_mode_drains_stale_bytes_before_peek(self):
        serial = ScriptedSerial()
        serial.preload(b"HI")
        serial.cpu_print(b"LATER")
        console = Console(transport=serial, quiet_program=True)
        self.assertEqual(console.peek(0x6000), 0x1234)
        self.assertEqual("".join(console.prints), "HI")
        self.assertEqual(bytes(serial.rx), b"LATER")
        self.assertEqual(serial.writes[0][:1], b"R")

    def test_peek_timeout_and_poke_ack(self):
        serial = ScriptedSerial()
        serial.drop = True
        console = Console(transport=serial, quiet_program=True)
        with self.assertRaises(ConsoleError) as caught:
            console.peek(1)
        self.assertIn("expected", str(caught.exception))
        serial.drop = False
        console.poke(7, 0x1234)
        self.assertEqual(serial.writes[-1][:1], b"W")

    def test_read_frame_block_and_missing_api(self):
        serial = ScriptedSerial()
        console = Console(transport=serial, quiet_program=True)
        rows = console.read_frame()
        self.assertEqual(len(rows), SCREEN_H)
        self.assertEqual(rows[0][0], 1)
        self.assertEqual(rows[0][1], 0)
        self.assertEqual(serial.writes[0][:1], b"B")

    def test_uart_log_reads_prints(self):
        serial = ScriptedSerial()
        serial.preload(b"abc")
        console = Console(transport=serial, quiet_program=True)
        console.quiet_program = False
        self.assertIn("abc", console.uart_log(0.05))

    def test_quartus_adapter_calls_flow_and_never_runs_quartus(self):
        fake = FakeQuartus()
        console = Console(quartus=fake)
        out = self.tree / "fpga"
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("quartus invoked")):
            result = console.fpga_build("tetris", out, timeout=12)
            updated = console.mif_update(result and (out / "src/nand2tetris/fpga"), self.tree / "rom.hex", timeout=8)
            detected = console.program(updated["sof"], detect=True, timeout=4)
            direct = console.program(updated["sof"], cable="1", timeout=3)
        names = [call[0] for call in fake.calls]
        self.assertEqual(names, ["build_rom", "stage", "compile", "update_mif", "program", "program"])
        self.assertEqual(fake.calls[2][2], 12)
        self.assertEqual(fake.calls[3][3], 8)
        self.assertEqual(detected["cable"], None)
        self.assertEqual(direct["cable"], "1")
        self.assertIn("sw/os", str(fake.calls[0][1][1]))

    def test_landed_quartus_helper_loads_lazily_with_mocked_actions(self):
        from src.nand2tetris.tools import n2t_quartus
        out = self.tree / "landed"
        project = out / "src/nand2tetris/fpga"
        rom = out / "rom.hex"
        result = {"sof": str(project / "output_files/hack_de2_115.sof")}
        with mock.patch.object(n2t_console, "load_quartus", wraps=n2t_console.load_quartus) as load, \
                mock.patch.object(n2t_quartus, "build_rom", return_value=rom), \
                mock.patch.object(n2t_quartus, "stage", return_value={"project_dir": str(project)}), \
                mock.patch.object(n2t_quartus, "compile", return_value=result), \
                mock.patch.object(n2t_quartus, "update_mif", return_value=result) as update, \
                mock.patch.object(n2t_quartus, "program", return_value=result) as program, \
                mock.patch.object(n2t_quartus, "write_mif") as write, \
                mock.patch.object(n2t_quartus, "detect_cable") as detect, \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("vendor tool invoked")):
            console = Console()
            load.assert_not_called()
            console.fpga_build("tetris", out)
            self.assertIs(console._module(), n2t_quartus)
            console.mif_update(project, rom)
            console.program(result["sof"], detect=True)
            load.assert_called_once_with()
            update.assert_called_once_with(project, rom, timeout=n2t_quartus.UPDATE_TIMEOUT)
            program.assert_called_once_with(result["sof"], cable=None, timeout=n2t_quartus.PROGRAM_TIMEOUT)
            write.assert_not_called()
            detect.assert_not_called()
            update.side_effect = n2t_quartus.QuartusError("landed helper failure")
            with self.assertRaisesRegex(ConsoleError, "landed helper failure"):
                console.mif_update(project, rom)

    def test_quartus_missing_is_mocked(self):
        with self.assertRaises(Unavailable) as caught:
            Console(quartus=None).fpga_build("tetris", self.tree / "fpga")
        self.assertEqual(str(caught.exception), NOT_AVAILABLE)
        with mock.patch.object(n2t_console.importlib.util, "find_spec", return_value=None), self.assertRaises(Unavailable) as caught:
            Console()._module()
        self.assertEqual(str(caught.exception), NOT_AVAILABLE)

    def test_refuses_busy_port_and_does_not_search(self):
        opened = []

        def opener(port, timeout):
            opened.append(port)
            raise PortBusy(port)

        console = Console(port="/dev/serial/by-id/explicit", opener=opener)
        with self.assertRaises(PortBusy) as caught:
            console.open_serial()
        self.assertEqual(str(caught.exception), "serial port busy: /dev/serial/by-id/explicit")
        self.assertEqual(opened, ["/dev/serial/by-id/explicit"])
        missing = Console(port="/dev/serial/n2t-not-a-real-port")
        with self.assertRaises(ConsoleError) as caught:
            missing.open_serial()
        self.assertIn("not found", str(caught.exception))

    def test_cli_json_and_exit_codes(self):
        code, body, _ = run_cli(["programs"])
        self.assertEqual(code, 0)
        self.assertTrue(body["ok"])
        self.assertIn("tetris", body["programs"])
        self.assertNotIn("os", body["programs"])

        code, body, err = run_cli(["nope"])
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)

        serial = ScriptedSerial()
        keyboard = FakeKeyboard()
        fake = FakeQuartus()
        console = Console(transport=serial, keyboard=keyboard, quartus=fake, cable="1", quiet_program=True)
        code, body, _ = run_cli(["peek", "KBD"], console)
        self.assertEqual((code, body["value"]), (0, 0x1234))
        code, body, _ = run_cli(["poke", "1", "2"], console)
        self.assertEqual(code, 4)
        self.assertFalse(body["ok"])
        self.assertFalse(any(item[:1] == b"W" for item in serial.writes))
        code, body, _ = run_cli(["poke", "1", "2", "--yes"], console)
        self.assertEqual(code, 0)
        self.assertEqual(body["value"], 2)

        code, body, _ = run_cli(["type", "a"], console)
        self.assertEqual((code, keyboard.codes[-3:]), (0, [0x1C, 0xF0, 0x1C]))
        with mock.patch.object(n2t_console.jtag, "open_transport", side_effect=RuntimeError("JTAG unavailable: configure exact cable/device names")):
            code, body, _ = run_cli(["type", "z"])
        self.assertEqual(code, 1)
        self.assertEqual(body["error"], "JTAG unavailable: configure exact cable/device names")

        code, body, _ = run_cli(["fpga-build", "tetris", "-o", str(self.tree / "run"), "--timeout", "9"], console)
        self.assertEqual(code, 0)
        self.assertEqual(body["result"]["sof"].endswith("hack_de2_115.sof"), True)
        code, body, _ = run_cli(["mif-update", "-o", str(self.tree / "run"), "--rom", str(self.tree / "rom.hex")], console)
        self.assertEqual(code, 4)
        code, body, _ = run_cli(["program", "--sof", body and "x.sof" or "x.sof"], console)
        self.assertEqual(code, 4)
        code, body, _ = run_cli(["fpga-build", "tetris", "-o", str(self.tree / "missing")], Console(quartus=None))
        self.assertEqual(code, 3)
        self.assertEqual(body["error"], NOT_AVAILABLE)

        rows = blank()
        rows[0][0] = 1
        framed = Console(frame_source=lambda: rows, quiet_program=True)
        png = self.tree / "cli.png"
        code, body, _ = run_cli(["frame", "--png", str(png)], framed)
        self.assertEqual(code, 0)
        self.assertTrue(png.read_bytes().startswith(b"\x89PNG"))

        busy = Console(port="/dev/serial/by-id/explicit", opener=lambda port, timeout: (_ for _ in ()).throw(PortBusy(port)))
        code, body, err = run_cli(["uart-log", "--seconds", "0.1"], busy)
        self.assertEqual(code, 5)
        self.assertIn("serial port busy", err)

        console.quiet_program = False
        serial.preload(b"log")
        code, body, _ = run_cli(["uart-log", "--seconds", "0.05"], console)
        self.assertEqual(code, 0)
        self.assertIn("log", body["text"])

    def test_in_flight_print_requires_cpu_quiet_acknowledgement(self):
        class Printing(ScriptedSerial):
            def write(self, data):
                self.rx += b"X"  # byte begins transmitting after host drain
                super().write(data)
        serial = Printing()
        console = Console(transport=serial)
        # Host-only pausing (keyboard mode or a stopped log view) is insufficient.
        for action in (lambda: console.peek(0), lambda: console.poke(0, 1), console.read_frame):
            with self.assertRaisesRegex(ConsoleError, "quiet"):
                action()
        self.assertEqual(serial.writes, [])
        # Demonstrate the unframed protocol cannot detect a dishonest assertion.
        console.quiet_program = True
        self.assertEqual(console.peek(0), 0x5812)
        self.assertEqual(bytes(serial.rx), b"\x34")
        clean = Console(transport=ScriptedSerial())
        code, body, _ = run_cli(["peek", "0"], clean)
        self.assertEqual(code, 4)
        code, body, _ = run_cli(["peek", "0", "--quiet-program"], clean)
        self.assertEqual((code, body["value"]), (0, 0x1234))

    def test_expected_errors_are_json_and_backend_errors(self):
        console = Console(transport=ScriptedSerial(), quiet_program=True)
        for argv in (["peek", "bad"], ["poke", "1", "bad", "--yes"], [], ["peek"], ["uart-log", "--seconds", "nan"]):
            code, body, _ = run_cli(argv, console)
            self.assertNotEqual(code, 0)
            self.assertFalse(body["ok"])
            self.assertTrue(body["error"])
        fake = FakeQuartus()
        fake.compile = mock.Mock(side_effect=RuntimeError("Quartus failed"))
        with self.assertRaisesRegex(ConsoleError, "Quartus failed"):
            Console(quartus=fake).fpga_build("tetris", self.tree / "fpga")
        console.transport.read = mock.Mock(side_effect=OSError("serial disconnected"))
        console.quiet_program = False
        with self.assertRaisesRegex(ConsoleError, "serial disconnected"):
            console.poll_prints()
        self.assertEqual(console.transport.timeout, 2.0)
        with mock.patch.object(Path, "write_bytes", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(ConsoleError, "disk full"):
                Console(frame_source=blank, quiet_program=True).save_png(self.tree / "broken.png")
        with mock.patch.object(n2t_console.importlib.util, "find_spec", return_value=object()), mock.patch.object(n2t_console.importlib, "import_module", side_effect=ImportError("installed helper broken")):
            with self.assertRaisesRegex(ConsoleError, "installed helper broken") as caught:
                Console().fpga_build("tetris", self.tree / "fpga")
            self.assertEqual(caught.exception.code, 1)

    def test_direct_entrypoint_without_pythonpath(self):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env.pop("PYTHONPATH", None)
        for args, code in ((["build", "not-a-program"], 1), (["peek", "bad"], 1), (["peek"], 2)):
            result = subprocess.run(["python3", str(ROOT / "src/nand2tetris/tools/n2t_console.py"), *args],
                                    cwd=self.tree, env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertFalse(json.loads(result.stdout)["ok"])
            self.assertNotIn("Traceback", result.stderr)
        result = subprocess.run(["python3", str(ROOT / "src/nand2tetris/tools/n2t_console.py"), "build", "tetris", "-o", str(self.tree / "direct")],
                                cwd=self.tree, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(Path(json.loads(result.stdout)["rom"]).is_file())

    def test_continuous_log_is_bounded_and_locked(self):
        class Continuous(ScriptedSerial):
            def read(self, n):
                time.sleep(min(self.timeout, 0.001))
                return b"x" * n
        serial = Continuous()
        serial.timeout = None  # an originally blocking transport must also be bounded
        console = Console(transport=serial)
        start = time.monotonic()
        text = console.uart_log(0.02)
        self.assertLess(time.monotonic() - start, 0.1)
        self.assertLessEqual(len(text), 65536)
        self.assertIsNone(serial.timeout)
        # Polling cannot enter the transport while another serial owner holds it.
        with console._lock:
            thread = threading.Thread(target=console.poll_prints)
            thread.start()
            thread.join(0.2)
            self.assertFalse(thread.is_alive())
        for _ in range(1000):
            console.note("line")
            console.poll_prints()
        self.assertEqual(len(console.lines), 512)
        self.assertEqual(len(console.prints), 256)

    def test_real_keyboard_api_uses_held_keys_and_releases_transport(self):
        transport = mock.Mock()
        transport.close.return_value = "closed"
        session = mock.Mock()
        patch = mock.patch.object(n2t_console.fcntl, "flock")
        patch.start()
        self.addCleanup(patch.stop)
        with mock.patch.object(n2t_console.jtag, "open_transport", return_value=transport) as opened, mock.patch.object(n2t_console.jtag, "Session", return_value=session), mock.patch.object(n2t_console.jtag, "type_text") as typed:
            console = Console(jtag_config={"jtag_cable": "USB-Blaster [USB-0]", "jtag_device": "exact"})
            self.assertEqual(console.send_key("left"), [0xE0, 0x6B, 0xE0, 0xF0, 0x6B])
            codes = console.type_text("left")
            self.assertEqual(codes, list(n2t_console.jtag.keys_to_scancodes(b"left")[0]))
            self.assertEqual(typed.call_args_list, [mock.call(session, b"\x1b[D"), mock.call(session, "left")])
            self.assertEqual(opened.call_count, 2)
            self.assertEqual(transport.close.call_count, 2)
        with mock.patch.object(n2t_console.jtag, "open_transport", return_value=transport), mock.patch.object(n2t_console.jtag, "Session", return_value=session), mock.patch.object(n2t_console.jtag, "send_all") as sent:
            n2t_console.KeyboardTransport({"jtag_cable": "USB-Blaster [USB-0]", "jtag_device": "exact"}).send([1, 2])
            self.assertEqual(sent.call_args.args, (session, [1, 2]))
            self.assertGreater(sent.call_args.kwargs["deadline"], time.monotonic())

    def test_build_tetris_rom(self):
        code, body, err = run_cli(["build", "tetris", "-o", str(self.tree / "tetris")])
        self.assertEqual(code, 0, err)
        rom = Path(body["rom"])
        self.assertTrue(rom.is_file())
        self.assertGreater(body["words"], 0)
        text = (self.tree / "tetris" / "program.asm").read_text(encoding="utf-8")
        self.assertIn("Sys.init", text)


if __name__ == "__main__":
    unittest.main()
