"""No HDL launch: inspect the real driver's call into the pinned runner."""
from contextlib import redirect_stderr
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools/build"))
import build
import cocotb_driver as driver


class TimescaleDriverTests(unittest.TestCase):
    def invoke(self, value=None):
        target = build.load_targets(ROOT / "cfg/targets.json", ROOT)["cocotb_fixture"]
        plan = build.make_cocotb_plan(target, "compile", sys.executable,
                                    "/usr/bin/verilator", ROOT / "workdir/timescale-unit",
                                    ROOT, None, False)
        argv = list(plan.command[1:])
        if value is not None:
            argv += ["--timescale", value]
        with mock.patch.object(sys, "argv", argv), \
             mock.patch.object(driver.shutil, "which", return_value="/usr/bin/verilator"), \
             mock.patch.object(driver, "get_runner") as factory, \
             redirect_stderr(io.StringIO()):
            status = driver.main()
        return status, factory

    def test_default_is_not_passed(self):
        status, factory = self.invoke()
        self.assertEqual(status, 0)
        self.assertNotIn("timescale", factory.return_value.build.call_args.kwargs)

    def test_selected_timescale_and_strict_flags(self):
        status, factory = self.invoke("1ns/1ps")
        self.assertEqual(status, 0)
        kwargs = factory.return_value.build.call_args.kwargs
        self.assertEqual(kwargs["timescale"], ("1ns", "1ps"))
        self.assertEqual(kwargs["build_args"], ["--timing", "--assert", "--Wall"])
        factory.return_value.test.assert_not_called()

    def test_invalid_direct_driver_input_never_launches(self):
        for value in ("1ps/1ns", "1ns/2ps", "garbage"):
            with self.subTest(value=value):
                status, factory = self.invoke(value)
                self.assertEqual(status, 2)
                factory.assert_not_called()
