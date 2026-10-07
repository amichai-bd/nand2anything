"""Exact CPU-only warning admission, distinct from the full-platform targets."""

import hashlib
import json
from pathlib import Path
import unittest
from tools.build import build

ROOT = Path(__file__).resolve().parents[4]
NAMES = {"n2l_muldiv_fast", "n2l_donut_cpu", "n2l_cpu_profile"}
SOURCES = [
    "src/nand2linux/dv/performance/n2l_cpu_perf_lint.v",
    "src/nand2linux/dv/platform/n2l_halt_lint.v",
    "src/nand2linux/rtl/core/n2l_pkg.sv",
    "src/nand2linux/rtl/core/n2l_regfile.sv",
    "src/nand2linux/rtl/core/n2l_ctrl.sv",
    "src/nand2linux/rtl/core/n2l_if.sv",
    "src/nand2linux/rtl/core/n2l_dec.sv",
    "src/nand2linux/rtl/core/n2l_exe.sv",
    "src/nand2linux/rtl/core/n2l_muldiv.sv",
    "src/nand2linux/rtl/ls/n2l_atomic.sv",
    "src/nand2linux/rtl/ls/n2l_tlb.sv",
    "src/nand2linux/rtl/ls/n2l_mmu.sv",
    "src/nand2linux/rtl/core/n2l_csr.sv",
    "src/nand2linux/rtl/ls/n2l_ma.sv",
    "src/nand2linux/rtl/core/n2l_wb.sv",
    "src/nand2linux/rtl/core/n2l_cpu.sv",
    "src/nand2linux/dv/performance/n2l_cpu_perf_fixture.sv",
]
CLOSURE_SHA = "d472417d87aaa96cd01838c8328f95dc594622dc200c425cbad2d5bbfa2f3356"


def check_performance(targets, read):
    control = SOURCES[0]
    assert {n for n, t in targets.items() if control in t.sources} == NAMES
    for name in NAMES:
        target = targets[name]
        assert list(target.sources) == SOURCES
        assert (target.top, target.clock_hz, target.public_depth) == (
            "n2l_cpu_perf_fixture",
            25000000,
            1,
        )
        assert not target.defines
    paths = SOURCES + ["src/common/rtl/macros.vh", "src/common/rtl/assertion_macros.vh"]
    pins = [[p, hashlib.sha256(read(p)).hexdigest()] for p in paths]
    assert (
        hashlib.sha256(json.dumps(pins, separators=(",", ":")).encode()).hexdigest()
        == CLOSURE_SHA
    )


class PerformanceAdmission(unittest.TestCase):
    def test_exact_closure_and_drift_rejection(self):
        targets = build.load_targets(ROOT / "src/nand2linux/cfg/targets.json", ROOT)
        read = lambda p: (ROOT / p).read_bytes()
        check_performance(targets, read)
        for changed in SOURCES:
            with self.subTest(path=changed), self.assertRaises(AssertionError):
                check_performance(
                    targets, lambda p: read(p) + (b"\n" if p == changed else b"")
                )
