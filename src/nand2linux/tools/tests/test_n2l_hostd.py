"""Compile and run the native n2l-hostd assembly test (#162): hostd.c's logic with an injected
record source over a fresh temporary directory, never /dev/n2l_hostwin or /host."""
import os
from pathlib import Path
import resource
import signal
import subprocess
import tempfile
import unittest

from src.nand2linux.tools import n2l_hostd_build as hostd

ROOT = Path(__file__).resolve().parents[4]


def bounded(argv, cwd, timeout):
    child = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             start_new_session=True,
                             preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (0, 0)))
    try:
        output, _ = child.communicate(timeout=timeout)
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGKILL)
            child.communicate(timeout=2)
    return child.returncode, output.decode()


class HostdNativeTests(unittest.TestCase):
    def test_assembly_logic_passes_every_case(self):
        workdir = ROOT/'workdir'; workdir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='hostd-native-', dir=workdir) as temp:
            path = Path(temp); (path/'host').mkdir()
            for name, text in hostd.generated_headers().items():
                (path/name).write_text(text)
            argv = ['/usr/bin/cc', '-std=c11', '-D_GNU_SOURCE', '-DN2L_MAILBOX_BLOCK', hostd.TEST_DEFINE, '-O2', '-Wall', '-Wextra',
                    '-Werror', '-I'+str(path), '-I'+str(ROOT/hostd.INCLUDE_DIR),
                    *[str(ROOT/rel) for rel in hostd.SOURCES], str(ROOT/hostd.TEST_SOURCE), '-o', str(path/'hostd_test')]
            rc, output = bounded(argv, path, 30)
            self.assertEqual((rc, output), (0, ''))
            rc, output = bounded([str(path/'hostd_test'), str(path/'host')], path, 20)
            self.assertEqual(rc, 0, output)
            self.assertTrue(output.endswith('ALL HOSTD CASES PASS\n'), output)
            self.assertEqual(output.count('\nPASS '), 6)
            self.assertTrue(output.startswith('PASS '))
            # the daemon itself (with main) compiles with the package's warning contract
            rc, output = bounded(['/usr/bin/cc', '-std=c11', '-D_GNU_SOURCE', '-DN2L_MAILBOX_BLOCK', '-Wall', '-Wextra', '-Werror',
                                  '-fsyntax-only', '-I'+str(ROOT/hostd.INCLUDE_DIR), str(ROOT/hostd.SOURCES[0])], path, 30)
            self.assertEqual((rc, output), (0, ''))

    def test_flags_and_sources_are_the_relay_toolchain_shape(self):
        # Same RV32 static shape as the relay, without the relay's feature defines.
        self.assertEqual(hostd.FLAGS[:3], ('-march=rv32ima_zicsr_zifencei', '-mabi=ilp32', '-std=c11'))
        self.assertIn('-static', hostd.FLAGS); self.assertIn('-Werror', hostd.FLAGS)
        self.assertFalse(any(flag.startswith('-DN2L_LIVE') for flag in hostd.FLAGS))
        self.assertEqual(hostd.SOURCES[0], 'src/nand2linux/sw/hostd/hostd.c')
        self.assertIn('src/nand2linux/sw/workbench/sha256.c', hostd.SOURCES)


if __name__ == '__main__':
    unittest.main()
