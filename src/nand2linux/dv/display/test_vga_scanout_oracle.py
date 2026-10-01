"""Fast G5 oracle sanity checks; not simulated RTL acceptance."""
import unittest

from src.nand2linux.dv.display.vga_scanout_oracle import (
    FRAME, PALETTE, VSYNC_TO_FRAME, boundary_schedule, contents, coordinate, expected)


class OracleTests(unittest.TestCase):
    def test_sync_edges_and_frame_anchor(self):
        text, font = contents()
        self.assertEqual(coordinate(0), (0, 490))
        self.assertEqual(coordinate(VSYNC_TO_FRAME), (0, 0))
        self.assertEqual(coordinate(FRAME), (0, 490))
        for n, hs, vs in ((0, 1, 0), (655, 1, 0), (656, 0, 0),
                          (751, 0, 0), (752, 1, 0), (1599, 1, 0),
                          (1600, 1, 1), (FRAME - 1, 1, 1), (FRAME, 1, 0)):
            self.assertEqual(expected(n, text, font)[:2], (hs, vs), n)

    def test_bit_order_cell_row_and_last_visible_pixel(self):
        text = bytearray(4096)
        font = bytearray(4096)
        text[0], text[1], text[80], text[2399] = 1, 2, 3, 255
        font[16], font[32], font[48], font[4095] = 1, 128, 4, 128
        for x, y, lit in ((0, 0, 1), (1, 0, 0), (7, 0, 0),
                          (8, 0, 0), (15, 0, 1), (2, 16, 1),
                          (638, 479, 0), (639, 479, 1)):
            self.assertEqual(expected(VSYNC_TO_FRAME + y * 800 + x,
                                      text, font, color=0xe1)[2:],
                             PALETTE[14 if lit else 1], (x, y))
        for x, y in ((640, 0), (799, 479), (0, 480)):
            self.assertEqual(expected(VSYNC_TO_FRAME + y * 800 + x,
                                      text, font, color=0xe1)[2:], (0, 0, 0))

    def test_disable_and_existing_palette(self):
        text, font = contents()
        self.assertEqual(len(text), 4096)
        self.assertEqual(len(font), 4096)
        self.assertEqual(len(set(PALETTE)), 16)
        for n in (0, 656, 1600, VSYNC_TO_FRAME, FRAME - 1):
            self.assertEqual(expected(n, text, font, enabled=0)[2:], (0, 0, 0))
        self.assertEqual(PALETTE[7], (10, 10, 10))
        self.assertEqual(PALETTE[8], (5, 5, 5))

    def test_stimulus_detects_relative_pixel_and_cell_shift(self):
        text, font = contents()
        # Neither a one-pixel delay nor a complete-cell delay is invisible to
        # this stimulus. The real monitor must not fit either shift to the DUT.
        for shift in (-8, -2, -1, 1, 2, 8):
            witnesses = sum(expected(VSYNC_TO_FRAME + n, text, font, color=0xe1)[2:]
                            != expected(VSYNC_TO_FRAME + n + shift, text, font,
                                        color=0xe1)[2:] for n in range(640))
            self.assertGreater(witnesses, 0, shift)

    def test_boundary_schedules_do_not_follow_receipt_or_request(self):
        for before in (True, False):
            write_at, active_at, setting = boundary_schedule(before, (1, 0x70), (0, 0x70))
            self.assertEqual(abs(write_at - VSYNC_TO_FRAME), 25)
            self.assertEqual(setting(active_at - 1), (1, 0x70))
            self.assertEqual(setting(active_at), (0, 0x70))
            self.assertEqual(active_at, VSYNC_TO_FRAME + (0 if before else FRAME))


if __name__ == '__main__':
    unittest.main()
