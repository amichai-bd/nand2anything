"""Donut metrics using the actual perf helper and mocked Linux syscall boundary.

Native tests prove CPU0/all-privilege requests, completed-frame averaging,
ratio-of-sums, fail-closed permission/protocol handling and descriptor cleanup.
They do not claim guest PMU availability or physical counter behavior.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from .test_terminal_demos import CC_FLAGS, DEMOS, ROOT, frames_of


class DonutMetricsTests(unittest.TestCase):
    def run_fixture(self, case=0, clock_failure=False, frames=3):
        work = ROOT / 'workdir/donut-metrics'
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as temporary:
            directory = Path(temporary)
            source = (DEMOS / 'donut.c').read_text()
            a = source.index('/* SPDX-License-Identifier: MIT')
            b = source.index('/* END embedded perf.h */')
            header = source[a:b]
            self.assertEqual(header, (ROOT / 'src/nand2linux/sw/pmon/perf.h').read_text())
            fixture = Path(__file__).with_name('donut_perf_fixture.h').read_text()
            header = header.replace('#define N2L_PERF_MAX 6', fixture + '\n#define N2L_PERF_MAX 6')
            for real, mock in (
                ('syscall(SYS_perf_event_open', 'perf_mock_syscall(SYS_perf_event_open'),
                ('ioctl(fd,', 'perf_mock_ioctl(fd,'),
                ('ioctl(p->fd[0],', 'perf_mock_ioctl(p->fd[0],'),
                ('pread(p->health_fd,', 'perf_mock_pread(p->health_fd,'),
                ('open("/sys/', 'perf_mock_open("/sys/'),
                ('read(p->fd[0],', 'perf_mock_read(p->fd[0],'),
                ('close(p->fd[i])', 'perf_mock_close(p->fd[i])'),
                ('close(p->health_fd)', 'perf_mock_close(p->health_fd)'),
            ):
                # Fixture function names are already prefixed; only real API calls match.
                header = header.replace(real, mock)
            source = source[:a] + header + source[b:]
            self.assertNotIn('rdcycle', source)
            self.assertNotIn('rdinstret', source)
            (directory / 'donut_fixture.c').write_text(source)
            harness = directory / 'fixture.c'
            harness.write_text(r'''
#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <time.h>
static unsigned clock_calls;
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
''' + f'    char *args[] = {{"donut", "{frames}", "0", NULL}};\n' + r'''
    assert(donut_main(3, args) == 0);
    assert(perf_opened == perf_closed);
''' + ('    assert(perf_opened == 0 && perf_started == 0);\n' if frames == 0 else
       '    assert(perf_started == 3 && perf_reads == 3);\n' if case == 0 else
       '    assert(perf_started == 0);\n' if case <= 3 else
       '    assert(perf_started == 2 && perf_reads == 1);\n' if case == 11 else
       '    assert(perf_started == 1);\n') + 'return 0;\n}\n')
            binary = directory / 'fixture'
            built = subprocess.run([os.environ.get('CC', 'cc'), *CC_FLAGS,
                                    f'-DTEST_CASE={case}', str(harness), '-o', str(binary)],
                                   capture_output=True, timeout=20)
            self.assertEqual((built.returncode, built.stderr), (0, b''), built.stderr.decode())
            run = subprocess.run([str(binary)], capture_output=True, timeout=5)
            self.assertEqual((run.returncode, run.stderr), (0, b''))
            return frames_of(run.stdout) if frames else run.stdout

    def test_completed_averages_and_ratio_of_counter_sums(self):
        frames = self.run_fixture()
        self.assertEqual(frames[0][1].rstrip(), b'avg ms: wall N/A render N/A output N/A')
        self.assertEqual(frames[1][1].rstrip(), b'avg ms: wall 100.0 render 20.0 output 30.0')
        self.assertEqual(frames[2][1].rstrip(), b'avg ms: wall 150.0 render 35.0 output 35.0')
        self.assertEqual(frames[2][28].rstrip(), b'sleep ms: requested 0 avg 45.0')
        self.assertTrue(frames[1][29].startswith(b'HW-wide render IPC: 0.50 '))
        self.assertTrue(frames[2][29].startswith(b'HW-wide render IPC: 0.33 '))
        self.assertIn(b'CPU0 perf; U+S+M', frames[2][29])

    def test_permission_capability_protocol_and_running_fail_closed(self):
        for case in range(1, 12):
            with self.subTest(case=case):
                frames = self.run_fixture(case)
                for frame in frames:
                    self.assertTrue(frame[29].startswith(b'HW-wide render IPC: N/A '))

    def test_clock_failure_does_not_fabricate_time_or_invalidate_perf(self):
        frames = self.run_fixture(clock_failure=True)
        for frame in frames[1:]:
            self.assertEqual(frame[1].rstrip(), b'avg ms: wall N/A render N/A output N/A')
        self.assertTrue(frames[2][29].startswith(b'HW-wide render IPC: 0.33 '))

    def test_zero_frames_never_opens_perf(self):
        self.assertEqual(self.run_fixture(frames=0), b'\x1b[?25l\x1b[2J\x1b[?25h\n')


if __name__ == '__main__':
    unittest.main()
