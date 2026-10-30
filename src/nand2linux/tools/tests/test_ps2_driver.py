"""Compile actual PS2 driver decoder/IRQ/open/close against fake kernel boundaries."""
import os
from pathlib import Path
import re
import resource
import signal
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
DRIVER = ROOT / 'src/nand2linux/sw/linux/buildroot/package/n2l-ps2-kbd/src/n2l_ps2_kbd.c'
HARNESS = Path(__file__).with_name('ps2_driver_host.c')
ASSERTION_EXIT = 3  # ps2_driver_host.c: a failed check exits, never aborts


def bounded(argv, cwd, timeout):
    child = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=True,
                             preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (0, 0)))
    try:
        output, _ = child.communicate(timeout=timeout)
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGKILL)
            child.communicate(timeout=2)
    return child.returncode, output


class DriverTests(unittest.TestCase):
    def test_actual_driver_repeat_and_recovery(self):
        source = DRIVER.read_text()
        boundary = 'static int n2l_ps2_kbd_probe(struct platform_device *pdev)'
        self.assertEqual(source.count(boundary), 1)
        # Only platform probe/remove registration is outside this host harness;
        # every table and decoder/IRQ/lifecycle function compiles verbatim.
        logic = re.sub(r'^#include <linux/[^>]+>\n', '', source.split(boundary)[0], flags=re.M)
        self.assertIn('static irqreturn_t n2l_ps2_kbd_isr', logic)
        self.assertNotIn('__set_bit(EV_REP', source)
        workdir = ROOT / 'workdir'; workdir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='ps2-driver-', dir=workdir) as temp:
            path = Path(temp)
            (path/'driver_under_test.h').write_text(logic)
            rc, output = bounded(['/usr/bin/gcc', '-std=gnu11', '-O2', '-Wall', '-Werror',
                                  '-I'+temp, str(HARNESS), '-o', str(path/'driver-test')], path, 5)
            self.assertEqual((rc, output), (0, b''))
            rc, output = bounded([str(path/'driver-test')], path, 2)
            self.assertEqual((rc, output), (0, b'actual PS2 decoder/IRQ repeat and recovery PASS\n'))
            mutations = {
                'booleanized-repeat': ('input_event(kbd->input, EV_KEY, key, 2);',
                                       'input_report_key(kbd->input, key, 2);'),
                'lost-error-release': ('input_report_key(kbd->input, key, 0);',
                                       'input_report_key(kbd->input, key, 1);'),
                'stale-irq-after-close': ('if (!kbd->enabled)', 'if (false)'),
            }
            for name, (old, new) in mutations.items():
                with self.subTest(mutation=name):
                    self.assertIn(old, logic)
                    (path/'driver_under_test.h').write_text(logic.replace(old, new, 1))
                    rc, output = bounded(['/usr/bin/gcc', '-std=gnu11', '-O2', '-Wall', '-Werror',
                                          '-I'+temp, str(HARNESS), '-o', str(path/'mutant')], path, 5)
                    self.assertEqual((rc, output), (0, b''))
                    rc, output = bounded([str(path/'mutant')], path, 2)
                    self.assertEqual(rc, ASSERTION_EXIT)
                    self.assertIn(b'Assertion', output)


if __name__ == '__main__':
    unittest.main()
