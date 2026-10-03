"""Headless Textual pilot: keyboard mode and a fake frame. No serial port and no Quartus."""
import unittest

from textual.widgets import Checkbox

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
        console = Console(keyboard=keyboard, frame_source=lambda: rows, quartus=None, port=None)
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


if __name__ == "__main__":
    unittest.main()
