"""Bounded native-only actual-source loader contract; never builds target ROM."""
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[4]


class LoaderHost(unittest.TestCase):
    def test_actual_source_observed_overrun(self):
        deadline = time.monotonic() + 10
        with tempfile.TemporaryDirectory(prefix="n2l-loader-host-") as directory:
            binary = str(Path(directory) / "loader-host")
            commands = [
                ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                 "-fno-pie", "-no-pie", "-Isrc/nand2linux/dv/loader_host",
                 "-Isrc/nand2linux/sw/include",
                 "src/nand2linux/dv/loader_host/loader_host.c", "-o", binary],
                [binary],
            ]
            for argv in commands:
                proc = subprocess.Popen(argv, cwd=ROOT, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, start_new_session=True)
                try:
                    out, err = proc.communicate(timeout=max(.001, deadline-time.monotonic()))
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.communicate()
                    self.fail(f"aggregate host deadline: {argv}")
                self.assertEqual(proc.returncode, 0, (argv, out, err))
                self.assertEqual(err, b"", (argv, err))
                if len(argv) == 1:
                    self.assertIn(b"observed-OE poll injections; sticky terminal/no queued G", out)

    def test_all_lsr_observation_is_centralized(self):
        source = (ROOT / "src/nand2linux/sw/firmware/boot_loader.c").read_text()
        self.assertEqual(source.count("= N2L_UART16550_LSR;"), 1)
        self.assertNotIn("n2l_uart16550_puts(", source)
        self.assertNotIn("LOADER_ERR_OVERRUN", source)


if __name__ == "__main__":
    unittest.main()
