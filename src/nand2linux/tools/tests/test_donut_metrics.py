"""Donut measurement contracts at the clock/counter boundary, without hardware.

Synthetic clocks prove completed-frame averaging and time attribution; a real
SIGILL delivered by the counter fixture proves recovery and handler/mask
restoration. Fixtures replace only the non-RV32 raw counter adapter, so these
are not evidence of physical CSR availability or rollover behavior.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from .test_terminal_demos import CC_FLAGS, DEMOS, ROOT, frames_of


class DonutMetricsTests(unittest.TestCase):
    def run_fixture(self, counter_body, checks, clock_failure=False):
        work = ROOT / 'workdir/donut-metrics'
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as temporary:
            directory = Path(temporary)
            source = (DEMOS / 'donut.c').read_text()
            native_adapter = '    (void)sample;\n    return -1;'
            self.assertEqual(source.count(native_adapter), 1)
            source = source.replace(native_adapter, counter_body)
            (directory / 'donut_fixture.c').write_text(source)
            harness = directory / 'fixture.c'
            harness.write_text(r'''
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <signal.h>
#include <time.h>
static unsigned samples, clock_calls;
static void previous_handler(int number) { (void)number; }
static int fixture_clock(clockid_t id, struct timespec *out) {
    const long milliseconds[] = {
        0, 10, 30, 40, 70, 100,
        100, 130, 180, 200, 240, 300,
        300, 310, 320, 330, 340, 350
    };
    assert(id == CLOCK_MONOTONIC);
    assert(clock_calls < sizeof milliseconds / sizeof milliseconds[0]);
    long value = milliseconds[clock_calls++];
    out->tv_sec = value / 1000;
    out->tv_nsec = value % 1000 * 1000000;
''' + ('    if (clock_calls == 7) return -1;\n' if clock_failure else '') + r'''
    return 0;
}
#define clock_gettime fixture_clock
#define main donut_main
#include "donut_fixture.c"
#undef main
int main(void) {
    struct sigaction old = {0}, actual;
    sigset_t mask;
    old.sa_handler = previous_handler;
    sigemptyset(&old.sa_mask);
    assert(sigaction(SIGILL, &old, NULL) == 0);
    char *args[] = {"donut", "3", "0", NULL};
    assert(donut_main(3, args) == 0);
    assert(sigaction(SIGILL, NULL, &actual) == 0);
    assert(actual.sa_handler == previous_handler);
    assert(sigprocmask(SIG_BLOCK, NULL, &mask) == 0);
    assert(!sigismember(&mask, SIGILL));
''' + checks + '\nreturn 0;\n}\n')
            binary = directory / 'fixture'
            built = subprocess.run([os.environ.get('CC', 'cc'), *CC_FLAGS, str(harness), '-o', str(binary)],
                                   capture_output=True, timeout=20)
            self.assertEqual((built.returncode, built.stderr), (0, b''))
            run = subprocess.run([str(binary)], capture_output=True, timeout=5)
            self.assertEqual((run.returncode, run.stderr), (0, b''))
            return frames_of(run.stdout)

    def test_completed_averages_and_ratio_of_counter_sums(self):
        # First render: 200 cycles/100 instructions; second: 400/100.
        # Cumulative IPC = 200/600 = .33, NOT mean(.5, .25) = .37.
        frames = self.run_fixture('''    const uint64_t cycles[] = {0, 200, 200, 600, 600, 800};
    sample->cycles = cycles[samples];
    sample->instructions = samples * 100;
    ++samples;
    return 0;''', 'assert(samples == 6);')
        self.assertEqual(frames[0][1].rstrip(), b'avg ms: wall N/A render N/A output N/A')
        self.assertEqual(frames[1][1].rstrip(), b'avg ms: wall 100.0 render 20.0 output 30.0')
        self.assertEqual(frames[2][1].rstrip(), b'avg ms: wall 150.0 render 35.0 output 35.0')
        self.assertEqual(frames[2][28].rstrip(), b'sleep ms: requested 0 avg 45.0')
        self.assertTrue(frames[1][29].startswith(b'HW-wide render IPC: 0.50 '))
        self.assertTrue(frames[2][29].startswith(b'HW-wide render IPC: 0.33 '))

    def test_denied_counter_and_failed_clock_are_unavailable(self):
        frames = self.run_fixture('''    (void)sample;
    ++samples;
    raise(SIGILL);
    return -1;''', 'assert(samples == 1);', clock_failure=True)
        for frame in frames:
            self.assertTrue(frame[29].startswith(b'HW-wide render IPC: N/A '))
        self.assertEqual(frames[1][1].rstrip(), b'avg ms: wall N/A render N/A output N/A')
        self.assertEqual(frames[2][1].rstrip(), b'avg ms: wall N/A render N/A output N/A')


if __name__ == '__main__':
    unittest.main()
