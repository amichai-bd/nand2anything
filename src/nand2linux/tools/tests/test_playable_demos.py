"""Host-only gameplay evidence; target builds and physical checks are separate.

Run: timeout 45s python3 -B -m unittest src.nand2linux.tools.tests.test_playable_demos
Generated C harnesses/binaries/transcripts stay under workdir/ux05.
"""
import errno
import os
from pathlib import Path
import pty
import select
import signal
import subprocess
import tempfile
import termios
import time
import unittest

ROOT = Path(__file__).resolve().parents[4]
DEMOS = ROOT / 'src/nand2linux/sw/demos'
FLAGS = ['-std=c11', '-Os', '-Wall', '-Wextra', '-Werror']


class Terminal:
    """A real controlling terminal, with its slave retained to check restoration."""

    def __init__(self, argv):
        self.master, self.slave = pty.openpty()
        self.before = termios.tcgetattr(self.slave)
        self.output = b''

        def session():
            import fcntl
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        self.process = subprocess.Popen(argv, stdin=self.slave, stdout=self.slave,
                                        stderr=self.slave, preexec_fn=session)

    def read_until(self, predicate, timeout=3):
        end = time.monotonic() + timeout
        while not predicate(self.output):
            left = end - time.monotonic()
            if left <= 0:
                raise AssertionError(f'Timed out; tail={self.output[-300:]!r}')
            ready, _, _ = select.select([self.master], [], [], left)
            if ready:
                try:
                    data = os.read(self.master, 65536)
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    data = b''
                if not data:
                    raise AssertionError('PTY closed before expected output')
                self.output += data
        return self.output

    def send(self, keys):
        os.write(self.master, keys)

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=3)
        os.close(self.master)
        os.close(self.slave)


def screens(data):
    chunks = data.replace(b'\r', b'').split(b'\x1b[H')[1:]
    return [chunk.split(b'\x1b[?25h')[0].split(b'\n') for chunk in chunks]


SCREEN_LINES = 21  # status, help, border, 16 board rows, border, footer


def complete_screens(data):
    """Screens whose 16 board rows and closing border have fully arrived."""
    return [screen for screen in screens(data) if len(screen) >= SCREEN_LINES]


def frame_of(screen):
    return int(screen[0].split(b'frame=')[1].split()[0])


def piece(screen):
    return {(x, y) for y, row in enumerate(screen[3:19]) for x, c in enumerate(row) if c == 64}


def key_redraws(data, after):
    """Indexes (>= after) of complete screens redrawn for a key.

    Each game redraws on every automatic tick (frame + 1) and after every key
    (same frame), so frame numbers, not screen counts, separate the two."""
    shown = complete_screens(data)
    return [i for i in range(max(after, 1), len(shown))
            if frame_of(shown[i]) == frame_of(shown[i - 1])]


def head(screen):
    for y, row in enumerate(screen[3:19]):
        if b'@' in row:
            return row.index(b'@') - 1, y
    raise AssertionError('no snake head')


class PlayableDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = ROOT / 'workdir/ux05'
        work.mkdir(parents=True, exist_ok=True)
        cls.tmp = tempfile.TemporaryDirectory(prefix='host-tests-', dir=work)
        cls.directory = Path(cls.tmp.name)
        cls.binaries = {}
        for name in ('snake', 'tetris', 'ascii_aquarium'):
            output = cls.directory / name
            snapshot = cls.directory / f'{name}.c'
            snapshot.write_bytes((DEMOS / f'{name}.c').read_bytes())
            cls.compile(snapshot, output)
            cls.binaries[name] = str(output)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def compile(cls, source, output):
        result = subprocess.run([os.environ.get('CC', 'cc'), *FLAGS, str(source),
                                 '-o', str(output)], capture_output=True, timeout=20)
        if result.returncode or result.stderr:
            raise AssertionError(result.stderr.decode())

    def run_demo(self, name, *args):
        return subprocess.run([self.binaries[name], *map(str, args)],
                              capture_output=True, timeout=5)

    def terminal(self, name, *args):
        terminal = Terminal([self.binaries[name], *map(str, args)])
        self.addCleanup(terminal.close)
        terminal.read_until(lambda data: b'\x1b[H' in data and len(screens(data)[-1]) == 21)
        during = termios.tcgetattr(terminal.slave)
        self.assertFalse(during[3] & (termios.ICANON | termios.ECHO))
        self.assertTrue(during[3] & termios.ISIG)
        return terminal

    def frame(self, terminal, number):
        """First complete screen of a frame; never a partially read one."""
        def found(data):
            return [screen for screen in complete_screens(data) if frame_of(screen) == number]
        terminal.read_until(found)
        return found(terminal.output)[0]

    def restored(self, terminal):
        terminal.read_until(lambda data: b'\x1b[?25h' in data)
        self.assertEqual(terminal.process.wait(timeout=3), 0)
        self.assertEqual(termios.tcgetattr(terminal.slave), terminal.before)

    def test_catalog_aquarium_is_exact_distribution_copy(self):
        owner = ROOT / 'src/nand2linux/sw/dropbox/ascii_aquarium.c'
        self.assertFalse((DEMOS / 'ascii_aquarium.c').is_symlink())
        self.assertEqual(owner.read_bytes(), (DEMOS / 'ascii_aquarium.c').read_bytes())
        run = self.run_demo('ascii_aquarium', 1)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'FRAME 0', run.stdout)
        self.assertIn(b'Aquarium stopped.', run.stdout)

    def test_bounded_determinism_and_ascii_dimensions(self):
        for name in ('snake', 'tetris'):
            for seed in (0, 1, 7, 4294967295):
                with self.subTest(name=name, seed=seed):
                    first = self.run_demo(name, 3, 1, seed)
                    second = self.run_demo(name, 3, 1, seed)
                    self.assertEqual(first.returncode, 0, first.stderr)
                    self.assertEqual(first.stdout, second.stdout)
                    frames = screens(first.stdout)
                    self.assertEqual(len(frames), 3)
                    self.assertNotEqual(frames[0][3:19], frames[1][3:19])
                    for frame in frames:
                        self.assertLessEqual(len(frame), 24)
                        for row in frame:
                            self.assertLessEqual(len(row), 76)
                            self.assertTrue(all(32 <= byte <= 126 for byte in row))
            self.assertNotEqual(self.run_demo(name, 1, 1, 1).stdout,
                                self.run_demo(name, 1, 1, 7).stdout)

    def test_usage(self):
        for name in ('snake', 'tetris'):
            for args in (('0',), ('-1',), ('+1',), ('',), (' 1',), ('1 ',),
                         ('1000001',), ('1', '0'), ('1', '10001'),
                         ('1', '1', '4294967296'), ('99999999999999',),
                         ('1', '1', '1', '1')):
                with self.subTest(name=name, args=args):
                    run = self.run_demo(name, *args)
                    self.assertEqual(run.returncode, 2)
                    self.assertIn(b'Usage:', run.stderr)
                    self.assertEqual(run.stdout, b'')

    def test_snake_pty_turn_and_automatic_progression(self):
        terminal = self.terminal('snake', 20, 200, 1)
        first = head(screens(terminal.output)[0])
        terminal.send(b'w')
        self.assertEqual(head(self.frame(terminal, 2)), (first[0], first[1] - 1))
        terminal.send(b'd')
        self.assertEqual(head(self.frame(terminal, 3)), (first[0] + 1, first[1] - 1))
        terminal.send(b'q')
        self.restored(terminal)

    def test_tetris_pty_move_rotate_drop_and_gravity(self):
        # Gravity ticks every 300 ms and may land before, between or after the
        # key redraws, so each check compares a redraw with the screen drawn
        # immediately before it, identified by frame number (see key_redraws).
        terminal = self.terminal('tetris', 30, 300, 7)
        terminal.send(b'a')
        terminal.read_until(lambda data: key_redraws(data, 1))
        moved_index = key_redraws(terminal.output, 1)[0]
        shown = complete_screens(terminal.output)
        moved = shown[moved_index]
        self.assertEqual(piece(moved), {(x - 1, y) for x, y in piece(shown[moved_index - 1])})
        terminal.send(b'w')
        terminal.read_until(lambda data: key_redraws(data, moved_index + 1))
        rotated_index = key_redraws(terminal.output, moved_index + 1)[0]
        shown = complete_screens(terminal.output)
        rotated = shown[rotated_index]
        self.assertNotEqual(rotated[3:19], shown[rotated_index - 1][3:19])
        # The first gravity tick after the rotation, against that rotated screen.
        terminal.read_until(lambda data: len(complete_screens(data)) > rotated_index + 1)
        fallen = complete_screens(terminal.output)[rotated_index + 1]
        self.assertEqual(frame_of(fallen), frame_of(rotated) + 1)
        self.assertEqual(piece(fallen), {(x, y + 1) for x, y in piece(rotated)})
        dropped_index = len(complete_screens(terminal.output))
        terminal.send(b' ')
        terminal.read_until(lambda data: any(
            b'#' in b''.join(screen[3:19]) for screen in complete_screens(data)[dropped_index:]))
        locked = next(screen for screen in complete_screens(terminal.output)[dropped_index:]
                      if b'#' in b''.join(screen[3:19]))
        self.assertEqual(sum(row.count(b'#') for row in locked[3:19]), 4)
        terminal.send(b'q')
        self.restored(terminal)

    def test_default_one_second_progression(self):
        for name in ('snake', 'tetris'):
            terminal = self.terminal(name)
            start = time.monotonic()
            terminal.read_until(lambda data: b'frame=2' in data)
            self.assertGreater(time.monotonic() - start, 0.7)
            terminal.send(b'q')
            self.restored(terminal)

    def test_pty_restore_on_frame_limit_and_signals(self):
        for name in ('snake', 'tetris'):
            for stop in ('limit', 'ctrl_c', signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGPIPE):
                with self.subTest(name=name, stop=stop):
                    terminal = self.terminal(name, 2 if stop == 'limit' else 30, 80)
                    if stop == 'ctrl_c':
                        terminal.send(b'\x03')
                    elif stop != 'limit':
                        terminal.process.send_signal(stop)
                    self.restored(terminal)

    def test_pty_game_over_restores_terminal(self):
        snake = self.terminal('snake', 50, 5)
        snake.read_until(lambda data: b'GAME OVER' in data)
        self.restored(snake)
        tetris = self.terminal('tetris', 50, 1000)
        tetris.send(b' ' * 30)
        tetris.read_until(lambda data: b'GAME OVER' in data)
        self.restored(tetris)

    def harness(self, name, checks):
        # Include the actual implementation to set directed board fixtures. PTY
        # tests above independently observe the rendered/input-facing behavior.
        source = self.directory / f'{name}_rules.c'
        source.write_text('#define _POSIX_C_SOURCE 200809L\n#include <assert.h>\n#define main demo_main\n'
                          f'#include "{DEMOS / (name + ".c")}"\n#undef main\n'
                          'int main(void) {\n' + checks + '\nreturn 0;\n}\n')
        output = self.directory / f'{name}_rules'
        self.compile(source, output)
        result = subprocess.run([str(output)], capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_snake_directed_rules(self):
        self.harness('snake', r'''
random_state = 1; game_start();
food = (struct point){body[0].x + 1, body[0].y};
game_step();
assert(length == 4 && score == 1 && !game_over);
for (int i = 0; i < length; ++i)
    assert(food.x != body[i].x || food.y != body[i].y);
game_key('a'); game_step(); /* reversing into neck is ignored */
assert(!game_over && dx == 1);
/* Multiple keys before a tick cannot reverse the actual last direction. */
game_key('w'); game_key('a');
assert(pending_dx == 0 && pending_dy == -1);
body[0] = (struct point){WIDTH - 1, 4};
pending_dx = 1; pending_dy = 0; game_step(); assert(game_over);
game_start(); length = 5;
body[0] = (struct point){2, 2}; body[1] = (struct point){2, 3};
body[2] = (struct point){3, 3}; body[3] = (struct point){3, 2};
body[4] = (struct point){4, 2}; food = (struct point){0, 0};
game_step(); assert(game_over); /* self collision */
game_start(); length = 4;
body[0] = (struct point){2, 2}; body[1] = (struct point){2, 3};
body[2] = (struct point){3, 3}; body[3] = (struct point){3, 2};
food = (struct point){0, 0}; game_step(); assert(!game_over); /* vacated tail */
''')

    def test_tetris_directed_rules(self):
        self.harness('tetris', r'''
random_state = 1; game_start();
for (kind = 0; kind < 7; ++kind) {
    for (int r = 0; r < 4; ++r) {
        int count = 0;
        for (int y = 0; y < 4; ++y)
            for (int x = 0; x < 4; ++x) count += cell(x, y, r);
        assert(count == 4);
    }
}
kind = 0; rotation = 0; piece_x = -1; piece_y = 0;
assert(!fits(piece_x, piece_y, rotation)); /* wall collision */
piece_x = 3; piece_y = HEIGHT - 2;
assert(fits(piece_x, piece_y, rotation));
assert(!fits(piece_x, piece_y + 1, rotation)); /* floor collision */
/* A horizontal I fills the four-cell gap in the bottom row. */
memset(board[HEIGHT - 1], 1, WIDTH);
memset(board[HEIGHT - 1] + 3, 0, 4);
board[HEIGHT - 2][0] = 1;
game_step(); assert(lines == 1 && board[HEIGHT - 1][0]);
for (int x = 1; x < WIDTH; ++x) assert(!board[HEIGHT - 1][x]);
memset(board, 0, sizeof board); lines = 0;
memset(board[HEIGHT - 1], 1, WIDTH);
memset(board[HEIGHT - 2], 1, WIDTH);
board[HEIGHT - 3][4] = 1;
clear_lines(); assert(lines == 2 && board[HEIGHT - 1][4]);
for (int y = 0; y < HEIGHT - 1; ++y)
    for (int x = 0; x < WIDTH; ++x) assert(!board[y][x]);
memset(board, 1, sizeof board); spawn_piece(); assert(game_over);
''')


if __name__ == '__main__':
    unittest.main()
