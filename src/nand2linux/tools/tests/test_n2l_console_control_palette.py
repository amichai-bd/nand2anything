"""Control handoffs change the rendered TUI palette without device I/O."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_console_app as ui
from src.nand2linux.tools import n2l_console_pipeline as pipeline
from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools.n2l_console_tui import Controller
from src.nand2linux.tools.n2l_workbench_ui import Workbench


def has_chroma(svg):
    # Rich's exported SVG has fixed traffic-light/window colors that are not
    # screen cells. The filter is applied to the Textual content beneath it.
    chrome = {'#28c840', '#febc2e', '#ff5f57', '#c5c8c6'}
    colors = [color.lower() for color in re.findall(r'#[0-9a-fA-F]{6}\b', svg)
              if color.lower() not in chrome]
    return any(color[1:3].lower() != color[3:5].lower() or
               color[3:5].lower() != color[5:7].lower() for color in colors)


@unittest.skipUnless(importlib.util.find_spec('textual'), 'Textual not installed')
class ControlPaletteTests(unittest.IsolatedAsyncioTestCase):
    async def test_cli_gray_and_tui_color_across_repeated_handoffs(self):
        host.WORKDIR.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=host.WORKDIR, prefix='control-palette-') as directory:
            root = Path(directory)
            with (patch.object(pipeline, 'history_path', return_value=root / 'history.json'),
                  patch.dict(os.environ)):
                os.environ.pop('NO_COLOR', None)
                workbench = Workbench(root)
                try:
                    app = ui.build_app(Controller(port='FAKE-PALETTE', output=str(root / 'out')), workbench)
                    async with app.run_test(size=(110, 36)) as pilot:
                        self.assertFalse(app.no_color)
                        self.assertTrue(has_chroma(app.export_screenshot()))
                        base_filters = tuple(app._filters)
                        for _ in range(2):
                            app.control.take('cli-palette-test')
                            await pilot.pause(0.15)
                            self.assertEqual(app.control.source(app.control.owner), 'cli')
                            self.assertIs(app._filters[-1], app._cli_monochrome)
                            self.assertEqual(app._filters.count(app._cli_monochrome), 1)
                            self.assertFalse(has_chroma(app.export_screenshot()))
                            app.control.take('tui', requester='cli-palette-test')
                            await pilot.pause(0.15)
                            self.assertEqual(tuple(app._filters), base_filters)
                            self.assertTrue(has_chroma(app.export_screenshot()))
                finally:
                    workbench.close()


if __name__ == '__main__':
    unittest.main()
