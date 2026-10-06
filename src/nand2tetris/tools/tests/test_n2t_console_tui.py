"""Headless Textual pilot: keyboard mode and a fake frame. No serial port and no Quartus."""
import unittest

from textual.widgets import Checkbox, Input
from src.nand2tetris.tools.n2t_console_tui import Confirm

from src.nand2tetris.tools.n2t_console import SCREEN_WIDTH, SCREEN_HEIGHT, Console
from src.nand2tetris.tools.n2t_console_tui import N2tConsoleApp


class FakeKeyboard:
    def __init__(self):
        self.codes = []

    def send(self, codes):
        self.codes.extend(codes)


class TuiTests(unittest.IsolatedAsyncioTestCase):
    async def test_pilot_toggles_keyboard_and_renders_frame(self):
        keyboard = FakeKeyboard()
        rows = [[0] * SCREEN_WIDTH for _ in range(SCREEN_HEIGHT)]
        rows[0][0] = 1
        console = Console(keyboard=keyboard, frame_source=lambda: rows, quartus=None, port=None, quiet_program=True)
        app = N2tConsoleApp(console)
        async with app.run_test(size=(120, 40)) as pilot:
            self.assertFalse(app.frame_auto)
            self.assertFalse(pilot.app.query_one("#auto", Checkbox).value)
            await pilot.click("#refresh")
            for _ in range(30):
                await pilot.pause(0.05)
                if app.frame_text.startswith("▀"):
                    break
            self.assertTrue(app.frame_text.startswith("▀"), repr(app.frame_text[:8]))
            shown = pilot.app.query_one("#frame").render()
            self.assertIn("▀", str(shown))
            await pilot.click("#keyboard")
            self.assertTrue(app.keyboard_mode)
            await pilot.press("a")
            await pilot.press("left")
            await pilot.press("escape")
            self.assertFalse(app.keyboard_mode)
        self.assertEqual(keyboard.codes, [0x1C, 0xF0, 0x1C, 0xE0, 0x6B, 0xE0, 0xF0, 0x6B])

    async def test_uart_and_job_markup_is_literal_through_log_timer(self):
        from src.nand2tetris.tools.tests.test_n2t_console import ScriptedSerial
        serial = ScriptedSerial()
        serial.preload(b"literal [/red] UART [bold]output[/bold]")
        console = Console(transport=serial)
        console.note("job [/green] [red]error[/red]")
        app = N2tConsoleApp(console)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.7)  # exercises the actual 0.5 s periodic callback
            text = str(app.base_widget("#log").render())
            self.assertIn("literal [/red] UART [bold]output[/bold]", text)
            self.assertIn("job [/green] [red]error[/red]", text)
            app.set_status("error: [/yellow] bracket-containing failure")
            await pilot.pause(0.6)
            self.assertIn("error: [/yellow] bracket-containing failure", str(app.base_widget("#log").render()))

    async def test_keyboard_home_maps_and_f1_is_rejected(self):
        keyboard = FakeKeyboard()
        app = N2tConsoleApp(Console(keyboard=keyboard))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.click("#keyboard")
            await pilot.press("home")
            await app.workers.wait_for_complete()
            self.assertEqual(keyboard.codes, [0xE0, 0x6C, 0xE0, 0xF0, 0x6C])
            keyboard.codes.clear()
            await pilot.press("f1")
            await app.workers.wait_for_complete()
            self.assertEqual(keyboard.codes, [])
            self.assertIn("unsupported key 'f1'", str(app.base_widget("#log").render()))

    async def test_delete_and_backspace_events_preserve_key_and_text_semantics(self):
        keyboard = FakeKeyboard()
        app = N2tConsoleApp(Console(keyboard=keyboard))
        async with app.run_test(size=(120, 40)) as pilot:
            # Normal text inputs still handle their own editing outside Keys mode.
            await pilot.click("#address")
            await pilot.press("a", "b", "c", "backspace")
            self.assertEqual(app.base_widget("#address", Input).value, "ab")
            self.assertEqual(keyboard.codes, [])
            await pilot.click("#keyboard")
            for name, expected in (("delete", [0xE0, 0x71, 0xE0, 0xF0, 0x71]),
                                   ("backspace", [0x66, 0xF0, 0x66]),
                                   ("A", [0x12, 0x1C, 0xF0, 0x1C, 0xF0, 0x12]),
                                   ("space", [0x29, 0xF0, 0x29])):
                keyboard.codes.clear()
                await pilot.press(name)
                await app.workers.wait_for_complete()
                self.assertEqual(keyboard.codes, expected, name)
            await pilot.press("escape")
            self.assertFalse(app.keyboard_mode)
            self.assertEqual(app.base_widget("#address", Input).value, "ab")

    async def test_modal_timers_and_entire_frame_access_at_120x40(self):
        rows = [[0] * SCREEN_WIDTH for _ in range(SCREEN_HEIGHT)]
        rows[-1][-1] = 1
        console = Console(frame_source=lambda: rows, quiet_program=True)
        app = N2tConsoleApp(console)
        async with app.run_test(size=(120, 40)) as pilot:
            for selector in ("#build", "#fpga", "#mif", "#program", "#refresh", "#png", "#keyboard", "#mode", "#auto", "#interval", "#address", "#value", "#peek", "#poke"):
                region = app.base_widget(selector).region
                self.assertGreater(region.width, 0, selector)
                self.assertGreaterEqual(region.x, 0, selector)
                self.assertLessEqual(region.right, 120, selector)
                self.assertLessEqual(region.bottom, 39, selector)
            app._show_frame(rows)
            await pilot.pause()
            viewport = app.base_widget("#frame-view")
            self.assertGreater(viewport.max_scroll_x, 0)
            self.assertGreater(viewport.max_scroll_y, 0)
            viewport.scroll_to(x=viewport.max_scroll_x, y=viewport.max_scroll_y, animate=False)
            await pilot.pause()
            self.assertEqual(viewport.scroll_x, viewport.max_scroll_x)
            self.assertEqual(viewport.scroll_y, viewport.max_scroll_y)
            frame = app.base_widget("#frame")
            self.assertTrue(viewport.region.contains(frame.region.right - 1, frame.region.bottom - 1))
            self.assertEqual(app.frame_text.splitlines()[-1][-1], "▄")
            app.base_widget("#auto", Checkbox).value = True
            app.push_screen(Confirm("Test confirmation"))
            await pilot.pause(2.1)
            self.assertIsInstance(app.screen, Confirm)
            app.set_status("timer survived modal")
            self.assertIn("timer survived modal", str(app.base_widget("#log").render()))
            await pilot.click("#no")
            await pilot.pause()
            self.assertNotIsInstance(app.screen, Confirm)
        # Timers may already be queued when Textual removes the base widgets.
        app.refresh_log()
        app.action_refresh()
        app._show_frame(rows)

    async def test_workers_show_errors_and_only_one_frame_is_pending(self):
        import threading
        gate = threading.Event()
        def frame():
            gate.wait(2)
            raise OSError("frame disconnected")
        console = Console(frame_source=frame, quiet_program=True)
        app = N2tConsoleApp(console)
        async with app.run_test(size=(120, 40)) as pilot:
            app.action_refresh()
            app.action_refresh()
            self.assertTrue(app._frame_pending)
            gate.set()
            await app.workers.wait_for_complete()
            self.assertFalse(app._frame_pending)
            self.assertIn("frame disconnected", str(app.base_widget("#log").render()))
            app.base_widget("#address", Input).value = "bad"
            await pilot.click("#peek")
            await app.workers.wait_for_complete()
            self.assertIn("bad address", str(app.base_widget("#log").render()))


if __name__ == "__main__":
    unittest.main()
