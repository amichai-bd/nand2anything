from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))
from src.nand2doom.tools import n2d_perf  # noqa: E402
from src.nand2doom.tools.n2d_uart_debug_host import (  # noqa: E402
    CMD_RESET_PC, CMD_RESUME, request,
)

REPORT = """start backend=fast frames=1 max_cycles=1000
resumed cycle=100 retired=1
marker cycle=10 value=0xd00d3701 retired=5
frame index=0 start=100 end=200 retired_start=10 retired_end=40 crc=0x0000000a ihit=1 imiss=1 dhit=1 dmiss=1 after_scene=0
scene cycle=210 retired=50 crc=0x9da80229 boot_seen=1 ihit=90 imiss=10 dhit=40 dmiss=10
vga label=scene crc=0x516470a8 cycle=300
frame index=1 start=900 end=1000 retired_start=100 retired_end=250 crc=0x0000000b ihit=2 imiss=0 dhit=2 dmiss=0 after_scene=1
frame index=2 start=1900 end=2000 retired_start=300 retired_end=450 crc=0x0000000c ihit=2 imiss=0 dhit=2 dmiss=0 after_scene=1
done status=pass cycle=2100 run_cycles=2000 retired=500 ihit=300 imiss=100 dhit=150 dmiss=50
"""


class N2dPerfTests(unittest.TestCase):
    def test_uart_tokens_are_reset_pc_then_resume_with_gaps(self) -> None:
        tokens = n2d_perf.uart_tokens()
        first = list(request(CMD_RESET_PC, 1, address=0))
        second = list(request(CMD_RESUME, 2))
        self.assertEqual(tokens, first + [0x100] + second + [0x100])

    def test_report_parsing_and_summary(self) -> None:
        result = n2d_perf.parse_report(REPORT)
        self.assertEqual(result["resumed"], 100)
        self.assertEqual(result["scene"]["crc"], "0x9da80229")
        self.assertEqual(result["vga"]["scene"], "0x516470a8")
        self.assertEqual(len(result["frames"]), 3)
        summary = n2d_perf.summarize(result)
        self.assertEqual(summary["gameplay_frames"], 2)
        self.assertEqual(summary["cycles_per_frame"], 900)  # (1000-200 + 2000-1000) / 2
        self.assertAlmostEqual(summary["gameplay_ipc"], 410 / 1800, places=4)
        self.assertEqual(summary["icache_hit_ratio"], 0.75)
        self.assertEqual(summary["dcache_hit_ratio"], 0.75)
        self.assertEqual(n2d_perf.check(result, "9da80229", "516470a8"), [])

    def test_check_rejects_crc_mismatch_trap_and_failure(self) -> None:
        result = n2d_perf.parse_report(REPORT.replace("crc=0x9da80229", "crc=0x00000001"))
        self.assertTrue(any("scene CRC" in e for e in n2d_perf.check(result, "9da80229", None)))
        failed = n2d_perf.parse_report(REPORT.replace("status=pass", "status=cycle-limit")
                                       + "trap cycle=5 pc=0x00000010 cause=0x00000002 value=0x0\n")
        errors = n2d_perf.check(failed, None, None)
        self.assertTrue(any(e.startswith("trap") for e in errors))
        self.assertTrue(any("did not pass" in e for e in errors))

    def test_sample_stall_buckets_are_exclusive_and_accepted(self) -> None:
        report = (REPORT + (
            "stall run_cycles=1000 retired=160 pipeline=800 memory=150 "
            "divide=50 halted=0 ihit=10 imiss=2 dhit=8 dmiss=1 "
            "line_read=3 line_write=1\n"
        )).replace("status=pass", "status=sample")
        result = n2d_perf.parse_report(report)
        self.assertEqual(result["stall"]["pipeline"], 800)
        self.assertEqual(result["stall"]["memory"] + result["stall"]["divide"], 200)
        summary = n2d_perf.summarize(result)
        self.assertEqual(summary["cycles"], 1000)
        self.assertEqual(summary["retired"], 160)
        self.assertEqual(summary["ipc"], 0.16)
        self.assertEqual(summary["status"], "sample")
        self.assertEqual(n2d_perf.check(result, None, None), [])
        self.assertTrue(any("no scene" in e for e in n2d_perf.check(result, "9da80229", None)))
        broken = n2d_perf.parse_report(report.replace("pipeline=800", "pipeline=1"))
        self.assertTrue(any("stall buckets" in e for e in n2d_perf.check(broken, None, None)))

    def test_preload_lines_verify_segment_sizes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "a.bin").write_bytes(b"1234")
            manifest = {"segments": [{"path": "a.bin", "byte_length": 4, "address": 0x2000000}]}
            self.assertEqual(n2d_perf.preload_lines(root, manifest),
                             [f"2000000 {(root / 'a.bin').resolve()}"])
            manifest["segments"][0]["byte_length"] = 5
            with self.assertRaises(ValueError):
                n2d_perf.preload_lines(root, manifest)

    def test_dry_run_rejects_output_outside_workdir(self) -> None:
        with self.assertRaises(SystemExit):
            n2d_perf.main(["--dry-run", "--output", "../outside"])
        self.assertEqual(n2d_perf.main(["--dry-run", "--backend", "sdram"]), 0)


if __name__ == "__main__":
    unittest.main()
