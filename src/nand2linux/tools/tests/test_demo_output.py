"""Exact native output oracles captured before UX-08 formatter changes.

The baseline is 22789b4's single-source demos, compiled with FLAGS below.
Fixtures call the real renderers without sleeps and cover decimal transitions,
board content, footer padding, CRLF and ANSI bytes. No target/device is used.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
DEMOS = ROOT / 'src/nand2linux/sw/demos'
FLAGS = ['-std=c11', '-Os', '-Wall', '-Wextra', '-Werror']
CHECKS = {
    'snake': r'''
const uint32_t frames[] = {0, 1, 9, 10, 99, 100, 999999, 1000000, UINT32_MAX};
for (unsigned int i = 0; i < sizeof frames / sizeof frames[0]; ++i) {
    random_state = i + 1; game_start();
    assert(game_draw(frames[i]) == 0);
    food = (struct point){body[0].x + 1, body[0].y};
    game_step(); assert(game_draw(frames[i]) == 0);
    game_key('w'); game_step(); assert(game_draw(frames[i]) == 0);
    game_over = 1; assert(game_draw(frames[i]) == 0);
}
length = CELLS; score = CELLS - 3; game_over = 1;
for (int i = 0; i < CELLS; ++i) body[i] = (struct point){i % WIDTH, i / WIDTH};
assert(game_draw(1000000) == 0);
''',
    'tetris': r'''
const uint32_t frames[] = {0, 1, 9, 10, 99, 100, 999999, 1000000, UINT32_MAX};
for (unsigned int i = 0; i < sizeof frames / sizeof frames[0]; ++i) {
    random_state = i + 1; game_start(); lines = (int)(frames[i] & 0x7fffffff);
    assert(game_draw(frames[i]) == 0);
    game_key('a'); game_key('w'); assert(game_draw(frames[i]) == 0);
    game_key(' '); assert(game_draw(frames[i]) == 0);
    game_over = 1; assert(game_draw(frames[i]) == 0);
}
''',
    'ascii_aquarium': r'''
for (unsigned int tick = 0; tick <= 121; ++tick) assert(draw_frame(tick) == 0);
const unsigned int ticks[] = {999, 1000, 999999, 1000000, 4294967295U};
for (unsigned int i = 0; i < sizeof ticks / sizeof ticks[0]; ++i)
    assert(draw_frame(ticks[i]) == 0);
''',
}
# SHA-256 of entire stdout streams, including all spaces and control bytes.
GOLDEN = {
    'snake': '6e882a9473c5eaf7f3680c10c290727b49841bbe2c9e02bec3c17f78374b5c6d',
    'tetris': 'ddd947cc569ca52f181880d3940afee16fc869870ef0dd7651e9dbb8670af230',
    'ascii_aquarium': '9ed7f936c953b86607e3f039ed930c20db212e2231c530c595a783617563bb7d',
}


def compile_source(source, output):
    result = subprocess.run([os.environ.get('CC', 'cc'), *FLAGS, str(source), '-o', str(output)],
                            capture_output=True, timeout=20)
    if result.returncode or result.stderr:
        raise AssertionError(result.stderr.decode())


def render_fixture(name, source, directory):
    harness = directory / f'{name}_frames.c'
    harness.write_text('#define _POSIX_C_SOURCE 200809L\n#include <assert.h>\n'
                       f'#define main demo_main\n#include "{source}"\n#undef main\n'
                       'int main(void) {\n' + CHECKS[name] + '\nreturn 0;\n}\n')
    binary = directory / f'{name}_frames'
    compile_source(harness, binary)
    result = subprocess.run([str(binary)], capture_output=True, timeout=5)
    if result.returncode or result.stderr:
        raise AssertionError(result.stderr.decode())
    return result.stdout


class DemoOutputTests(unittest.TestCase):
    def test_baseline_frame_bytes(self):
        work = ROOT / 'workdir/ux08'
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as temporary:
            for name in CHECKS:
                with self.subTest(name=name):
                    data = render_fixture(name, DEMOS / f'{name}.c', Path(temporary))
                    self.assertEqual(hashlib.sha256(data).hexdigest(), GOLDEN[name])

    def test_usage_bytes_and_output_errors(self):
        work = ROOT / 'workdir/ux08'
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as temporary:
            for name in CHECKS:
                with self.subTest(name=name):
                    binary = Path(temporary) / name
                    compile_source(DEMOS / f'{name}.c', binary)
                    # argv[0] is data, even when it contains formatting characters.
                    argv0 = 'game %s %u'
                    run = subprocess.run([argv0, '0'], executable=str(binary),
                                         capture_output=True, timeout=5)
                    suffix = (' [frames: 1..1000000]\n' if name == 'ascii_aquarium' else
                              ' [frames:1..1000000] [period_ms:1..10000] [seed:0..4294967295]\n')
                    self.assertEqual((run.returncode, run.stdout, run.stderr),
                                     (2, b'', ('Usage: ' + argv0 + suffix).encode()))
                    with open('/dev/full', 'wb') as output:
                        run = subprocess.run([str(binary), '1'], stdin=subprocess.DEVNULL,
                                             stdout=output, stderr=subprocess.PIPE, timeout=5)
                    self.assertEqual(run.returncode, 1)


if __name__ == '__main__':
    unittest.main()
