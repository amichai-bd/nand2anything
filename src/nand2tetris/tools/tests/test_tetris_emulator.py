"""Tetris on the minimal Jack OS, run in the emulator: build the ROM, boot,
check the deterministic spawn, gravity, keys, rotation, a line clear, game
over with restart, and the per-frame instruction budget; frames go to PNG.
Repeated samples of the same contract (a third seeded piece, extra held-key
frames, the approach to a tall clear) are not replayed."""
from pathlib import Path
import unittest

from src.nand2tetris.tools.hack_emu import (FRAME, FRAME_INSTRUCTIONS, KEY_DOWN, KEY_LEFT, KEY_RIGHT,
                                            KEY_UP, HackEmulator)
from src.nand2tetris.tools.n2t_build import ROOT, build

SW = ROOT / "src/nand2tetris/sw"
OUT = ROOT / "workdir/n2t/tetris"
PNG = OUT / "png"

# Program configuration/debug words (wiki/tools/n2t-sw/SPEC.md, "Tetris").
SEED_WORD, GRAVITY_WORD, BOARD_WORD = 0x3FF0, 0x3FF1, 0x3FF2
ROWS, COLS = 20, 10
BOARD_X, BOARD_Y, CELL_W, CELL_H = 176, 8, 16, 12
BUDGET = FRAME_INSTRUCTIONS

# Reference piece generator and shapes (I O T S Z J L; bit = row * 4 + col).
MASKS = [[15, 4369, 15, 4369], [51] * 4, [39, 562, 114, 305], [54, 561, 54, 561],
         [99, 306, 99, 306], [113, 275, 71, 802], [116, 785, 23, 547]]
SPAWN_X, SPAWN_Y = 3, 0


def next_seed(seed: int) -> int:
    return (seed * 25173 + 13849) & 0xFFFF


def piece_of(seed: int) -> int:
    return (seed & 32767) % 7


def cells_of(mask: int, x: int, y: int) -> set:
    return {(y + i // 4, x + i % 4) for i in range(16) if mask >> i & 1}


class Game:
    """Emulator driver: frames, keys, cell view, boot and busy measurement.

    Compiled blocks depend only on the ROM words, so every game of this
    module shares one cache. Recompiling the same ROM for each boot was
    the same JIT work five times."""

    _blocks: list | None = None

    def __init__(self, rom: list[int], seed: int = 0, gravity: int = 0) -> None:
        self.emu = HackEmulator(rom)
        if Game._blocks is None:
            Game._blocks = self.emu._blocks
        else:
            self.emu._blocks = Game._blocks
        self.emu.ram[SEED_WORD] = seed
        self.emu.ram[GRAVITY_WORD] = gravity
        self.wait_range = None

    def boot(self) -> int:
        """Run until the game first reaches its frame-wait loop (title sent,
        first piece on screen), then to the next frame start, so the game's
        first step is pending. Returns the boot instruction count."""
        lo, hi = self.wait_range
        while not (lo <= self.emu.pc < hi and b"TETRIS\n" in self.emu.uart):
            remain = FRAME_INSTRUCTIONS - (self.emu.instructions % FRAME_INSTRUCTIONS)
            if self.emu.run(min(8192, remain)) == 0 or self.emu.instructions > 20 * FRAME_INSTRUCTIONS:
                raise AssertionError(f"not in the game loop after {self.emu.instructions} instructions")
        boot = self.emu.instructions
        self.frames(1)
        return boot

    def _snap_frame(self) -> None:
        """Advance to the next FRAME boundary without executing the wait-loop
        spin. The PC is already in Tetris.waitFrame, which only polls FRAME.
        How often FRAME advances is owned by the emulator unit tests."""
        done = self.emu.instructions % FRAME_INSTRUCTIONS
        if done == 0:
            return
        self.emu.instructions += FRAME_INSTRUCTIONS - done
        self.emu.frame += 1
        self.emu.ram[FRAME] = self.emu.frame & 0xFFFF

    def frames(self, count: int) -> None:
        """Run count game frames. Each step executes in large chunks. Once a
        probe still finds the PC in Tetris.waitFrame, the rest of that frame
        is the spin and is skipped. A step that is still running is not."""
        lo, hi = self.wait_range
        for _ in range(count):
            crossed = self.emu.frame
            while self.emu.frame == crossed and not self.emu.halted:
                remain = FRAME_INSTRUCTIONS - (self.emu.instructions % FRAME_INSTRUCTIONS)
                if lo <= self.emu.pc < hi and remain > 128:
                    self.emu.run(min(128, remain))
                    if lo <= self.emu.pc < hi and self.emu.frame == crossed:
                        self._snap_frame()
                        break
                    continue
                self.emu.run(min(8192, remain))
            assert self.emu.frame == crossed + 1, (self.emu.frame, crossed, self.emu.pc)
        assert not self.emu.halted, self.emu.pc

    def hold(self, key: int, count: int) -> None:
        """Hold key for count frames, then release it for one frame."""
        self.emu.set_key(key)
        self.frames(count)
        self.emu.set_key(0)
        self.frames(1)

    def press(self, key: int) -> None:
        self.hold(key, 1)

    def cells(self) -> set:
        """Board cells whose centre pixel is lit."""
        return {(r, c) for r in range(ROWS) for c in range(COLS)
                if self.emu.pixel(BOARD_X + c * CELL_W + CELL_W // 2, BOARD_Y + r * CELL_H + CELL_H // 2)}

    def board(self) -> list[int]:
        base = self.emu.ram[BOARD_WORD]
        return self.emu.ram[base:base + ROWS * COLS]

    def poke_board(self, cells: set) -> None:
        """Place locked blocks directly in the board (200 cells followed by
        20 per-row fill counts); the screen is left as it is."""
        base = self.emu.ram[BOARD_WORD]
        for r, c in cells:
            if not self.emu.ram[base + r * COLS + c]:
                self.emu.ram[base + r * COLS + c] = 1
                self.emu.ram[base + ROWS * COLS + r] += 1

    def uart(self) -> str:
        return bytes(self.emu.uart).decode("ascii")

    def png(self, name: str) -> Path:
        PNG.mkdir(parents=True, exist_ok=True)
        path = PNG / f"{name}.png"
        self.emu.screen_png(path)
        return path

    def busy_frames(self, count: int, chunk: int = 256) -> list[int]:
        """Instructions each of the next count frames spends outside the
        frame-wait loop, measured in chunks (resolution chunk).

        After the step has returned to the wait loop the sample is closed
        and the rest of the frame (the spin) is skipped. The count is the
        instructions up to the chunk that first observed the wait loop, the
        same resolution as executing that spin."""
        lo, hi = self.wait_range
        busy = []
        for _ in range(count):
            target = (self.emu.instructions // FRAME_INSTRUCTIONS + 1) * FRAME_INSTRUCTIONS
            start, working, done = self.emu.instructions, False, None
            while self.emu.instructions < target:
                self.emu.run(min(chunk, target - self.emu.instructions))
                waiting = lo <= self.emu.pc < hi
                if not waiting:
                    working = True
                elif working and done is None:
                    done = self.emu.instructions - start
                    self._snap_frame()
                    break
            busy.append(done if done is not None else target - start)
        return busy


def function_range(asm: Path, name: str) -> tuple[int, int]:
    """ROM address range [start, end) of a VM function in the program listing."""
    address, labels = 0, {}
    for raw in asm.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("("):
            labels[line[1:-1]] = address
        else:
            address += 1
    functions = sorted(a for n, a in labels.items() if "." in n and "$" not in n)
    start = labels[name]
    following = [a for a in functions if a > start]
    return start, following[0] if following else address


class TetrisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        summary = build([SW / "tetris", SW / "os"], OUT)
        cls.words = summary["words"]
        cls.rom = [int(line, 16) for line in summary["rom"].read_text().splitlines()]
        cls.wait_range = function_range(summary["asm"], "Tetris.waitFrame")

    def game(self, seed: int = 0, gravity: int = 0) -> Game:
        game = Game(self.rom, seed, gravity)
        game.wait_range = self.wait_range
        return game

    def test_boot_spawn_and_gravity(self):
        """The title goes out over UART, the border and the first piece of the
        default seed appear, and the piece falls one row per gravity period."""
        game = self.game(gravity=2)
        boot = game.boot()
        self.assertLess(boot, 6 * FRAME_INSTRUCTIONS, "boot takes under six frames")
        self.assertEqual("TETRIS\n", game.uart())
        self.assertTrue(game.emu.pixel(175, 100) and game.emu.pixel(336, 100), "side borders")
        self.assertTrue(game.emu.pixel(200, 7) and game.emu.pixel(200, 248), "top and bottom borders")
        self.assertEqual(0, game.emu.pixel(200, 6), "nothing above the border")
        expected = cells_of(MASKS[piece_of(next_seed(12345))][0], SPAWN_X, SPAWN_Y)
        self.assertEqual(expected, game.cells(), "default seed 12345 spawns the predicted piece")
        game.png("spawn")
        game.frames(2)
        self.assertEqual({(r + 1, c) for r, c in expected}, game.cells(), "one row after the period")
        game.frames(2)
        self.assertEqual({(r + 2, c) for r, c in expected}, game.cells())
        game.png("fell")
        game.frames(1)
        self.assertEqual({(r + 2, c) for r, c in expected}, game.cells(), "no drop between periods")
        print(f"\nboot: {boot} instructions, ROM {self.words} words")

    def test_seed_override_and_sequence(self):
        """The seed word selects the sequence; the reference generator predicts
        the first three shapes (I, J, L for seed 15). The first two are
        soft-dropped and locked; the third is checked at spawn."""
        game = self.game(seed=15, gravity=100)
        game.boot()
        game.poke_board({(r, c) for r in range(10, ROWS) for c in range(COLS - 1)})  # a stack keeps drops short
        seed = 15
        for index in range(3):
            seed = next_seed(seed)
            expected = cells_of(MASKS[piece_of(seed)][0], SPAWN_X, SPAWN_Y)
            self.assertEqual(expected, game.cells() - self.locked(game), f"piece {index}")
            if index < 2:
                self.drop_until_lock(game)
        self.assertEqual(8 + 10 * 9, sum(game.board()), "two pieces locked, no row completed")

    @staticmethod
    def drop_until_lock(game: Game) -> None:
        """Hold down (one row per frame) until the board gains cells, then release."""
        before = sum(game.board())
        game.emu.set_key(KEY_DOWN)
        for _ in range(ROWS + 1):
            game.frames(1)
            if sum(game.board()) != before:
                break
        else:
            raise AssertionError("the piece never locked")
        game.emu.set_key(0)
        game.frames(1)

    @staticmethod
    def locked(game: Game) -> set:
        board = game.board()
        return {(r, c) for r in range(ROWS) for c in range(COLS) if board[r * COLS + c]}

    def test_keys_move_rotate_and_soft_drop(self):
        """Left/right move one cell per key press (holding does not repeat),
        up rotates, down soft-drops one row per frame."""
        game = self.game(seed=15, gravity=100)     # first piece: I, horizontal at columns 3..6
        game.boot()
        start = game.cells()
        self.assertEqual({(0, 3), (0, 4), (0, 5), (0, 6)}, start)
        game.press(KEY_LEFT)
        self.assertEqual({(0, 2), (0, 3), (0, 4), (0, 5)}, game.cells())
        game.png("left")
        game.hold(KEY_LEFT, 2)
        self.assertEqual({(0, 1), (0, 2), (0, 3), (0, 4)}, game.cells(), "a held key moves once")
        game.press(KEY_RIGHT)
        game.press(KEY_RIGHT)
        self.assertEqual(start, game.cells())
        game.png("right")
        game.press(KEY_UP)
        self.assertEqual({(0, 3), (1, 3), (2, 3), (3, 3)}, game.cells(), "vertical I")
        game.png("rotated")
        game.hold(KEY_DOWN, 2)
        self.assertEqual({(2, 3), (3, 3), (4, 3), (5, 3)}, game.cells(), "two rows per two frames")
        for _ in range(7):
            game.press(KEY_RIGHT)
        self.assertEqual({(2, 9), (3, 9), (4, 9), (5, 9)}, game.cells(), "stops at the right wall")
        game.press(KEY_UP)
        self.assertEqual({(2, 6), (2, 7), (2, 8), (2, 9)}, game.cells(), "rotation kicked off the wall")

    def test_line_clear_game_over_and_budget(self):
        """A vertical I dropped into a prepared gap clears the bottom row and the
        rows above shift down; a blocked spawn ends the game over UART and any
        key restarts it; no frame exceeds half the instruction budget."""
        game = self.game(seed=15, gravity=1)
        game.boot()
        game.poke_board({(ROWS - 1, c) for c in range(COLS - 1)})      # bottom row, column 9 open
        game.press(KEY_UP)
        for _ in range(6):
            game.press(KEY_RIGHT)
        self.assertEqual({(14 + r, 9) for r in range(4)}, game.cells(), "14 frames, one row each")
        busy = game.busy_frames(4)     # two more rows, the lock with the clear, one drop of the next piece
        self.assertIn("lines=1 score=100\n", game.uart())
        self.assertEqual({(17, 9), (18, 9), (19, 9)}, game.cells() - self.spawned(game),
                         "the I's three upper cells shifted down into the cleared row")
        self.assertEqual(3, sum(game.board()))
        game.png("cleared")
        game.poke_board({(r, c) for r in range(4) for c in range(3, 7)})  # block the spawn area
        game.emu.set_key(KEY_DOWN)
        for _ in range(ROWS + 1):
            busy += game.busy_frames(1)
            if "GAME OVER" in game.uart():
                break
        game.emu.set_key(0)
        game.frames(1)
        self.assertIn("GAME OVER lines=1 score=100\n", game.uart())
        game.png("game_over")
        game.press(KEY_LEFT)
        spawn = game.cells()
        self.assertTrue(spawn and all(r <= 2 for r, _ in spawn), f"restart spawned a piece: {spawn}")
        self.assertEqual(0, sum(game.board()), "restart cleared the board")
        game.png("restarted")
        worst = max(busy)
        self.assertLess(worst, BUDGET // 2, "ordinary frames keep at least half the budget free")

        # Worst case: a 19-row stack with one open column, cleared four rows at
        # once by a vertical I, which shifts and redraws fifteen rows.
        game = self.game(seed=15, gravity=100)
        game.boot()
        game.poke_board({(r, c) for r in range(1, ROWS) for c in range(COLS - 1)})
        for _ in range(6):
            game.press(KEY_RIGHT)
        game.press(KEY_UP)
        self.assertEqual({(r, 9) for r in range(4)}, game.cells(), "vertical I kicked into the open column")
        game.emu.set_key(KEY_DOWN)
        # The rows of soft-drop before the well are the same one-row-per-frame
        # budget already sampled above. Only the landing and the four-row
        # clear are the worst-case redraw.
        for _ in range(ROWS):
            if {(r, 9) for r in range(15, 19)} <= game.cells():
                break
            game.frames(1)
        else:
            self.fail("vertical I did not reach the bottom of the well")
        tall = []
        for _ in range(4):
            tall += game.busy_frames(1)
            if "lines=4" in game.uart():
                break
        else:
            self.fail("four-row clear did not happen on the landed I")
        game.emu.set_key(0)
        self.assertIn("lines=4 score=800\n", game.uart())
        self.assertEqual({(r, c) for r in range(5, ROWS) for c in range(COLS - 1)},
                         game.cells() - self.spawned(game), "the stack shifted down four rows and was redrawn")
        game.png("tetris")
        print(f"\nper-frame busy instructions: ordinary max {worst}, min {min(busy)}; "
              f"tall-stack tetris frame {max(tall)}; budget {BUDGET}; "
              f"headroom {BUDGET / worst:.1f}x ordinary, {BUDGET / max(tall):.1f}x worst")
        self.assertLessEqual(max(tall), 105000, "tall-stack clear keeps half a frame free")
        self.assertLess(max(tall), BUDGET)

    @staticmethod
    def spawned(game: Game) -> set:
        return {(r, c) for r, c in game.cells() if r < 4}


if __name__ == "__main__":
    unittest.main()
