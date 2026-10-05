from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))
from src.nand2doom.tools import n2d_perf  # noqa: E402
from src.nand2doom.tools.n2d_uart_debug_host import (  # noqa: E402
    CMD_RESET_PC, CMD_RESUME, input_request, request,
)

REPORT = """start backend=fast frames=1 max_cycles=1000
resumed cycle=100 retired=1
marker cycle=10 value=0xd00d3701 retired=5
frame index=0 start=100 end=200 retired_start=10 retired_end=40 crc=0x0000000a ihit=1 imiss=1 dhit=1 dmiss=1 after_scene=0
scene cycle=210 retired=50 crc=0x9da80229 boot_seen=1 ihit=90 imiss=10 dhit=40 dmiss=10
vga label=scene crc=0x516470a8 cycle=300
frame index=1 start=900 end=1000 retired_start=100 retired_end=250 crc=0x0000000b ihit=2 imiss=0 dhit=2 dmiss=0 after_scene=1 wait=60 spin=10
frame index=2 start=1900 end=2000 retired_start=300 retired_end=450 crc=0x0000000c ihit=2 imiss=0 dhit=2 dmiss=0 after_scene=1 wait=40 spin=0
swap geometry=full count=3 wait=150 spin=10 guard_violations=0
done status=pass cycle=2100 run_cycles=2000 retired=500 ihit=300 imiss=100 dhit=150 dmiss=50
"""


class N2dPerfTests(unittest.TestCase):
    def test_uart_tokens_are_reset_pc_then_resume_with_gaps(self) -> None:
        tokens = n2d_perf.uart_tokens()
        first = list(request(CMD_RESET_PC, 1, address=0))
        second = list(request(CMD_RESUME, 2))
        self.assertEqual(tokens, first + [0x100] + second + [0x100])

    def test_input_events_are_queued_between_reset_pc_and_resume(self) -> None:
        tokens = n2d_perf.uart_tokens((0x016, 0x375))
        expected = (list(request(CMD_RESET_PC, 1, address=0)) + [0x100]
                    + list(input_request(2, 0x016)) + [0x100]
                    + list(input_request(3, 0x375)) + [0x100]
                    + list(request(CMD_RESUME, 4)) + [0x100])
        self.assertEqual(tokens, expected)
        for bad in ((0x400,), (-1,), (0x16,) * 9):
            with self.assertRaises(ValueError):
                n2d_perf.uart_tokens(bad)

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
        self.assertEqual(summary["swap_wait_cycles_per_frame"], 50)
        self.assertEqual(summary["swap_spin_cycles_per_frame"], 5)
        self.assertEqual(summary["swap"]["count"], 3)

    def test_check_rejects_writes_while_swap_pending(self) -> None:
        result = n2d_perf.parse_report(REPORT.replace("guard_violations=0", "guard_violations=1"))
        self.assertTrue(any("swap was pending" in e for e in n2d_perf.check(result, None, None)))

    def test_oracle_and_pins(self) -> None:
        result = n2d_perf.parse_report(REPORT + "vga label=frame-001 crc=0x00000011 cycle=1100\n"
                                       "vga label=frame-002 crc=0x00000012 cycle=2050\n")
        observed = n2d_perf.oracle(result)
        self.assertEqual(observed, {
            "scene": "0x9da80229", "scene_vga": "0x516470a8",
            "gameplay": ["0x0000000b", "0x0000000c"],
            "gameplay_vga": ["0x00000011", "0x00000012"]})
        pins = {"scene": "9da80229", "scene_vga": "516470a8",
                "gameplay": ["0b", "0c"], "gameplay_vga": ["11", "12"]}
        self.assertEqual(n2d_perf.check_pins(observed, pins), [])
        wrong = dict(pins, gameplay=["0b", "0d"])
        self.assertEqual(n2d_perf.check_pins(observed, wrong),
                         ["gameplay[1] CRC 0x0000000c != pinned 0d"])
        one_frame = dict(observed, gameplay=observed["gameplay"][:1],
                         gameplay_vga=observed["gameplay_vga"][:1])
        self.assertEqual(n2d_perf.check_pins(one_frame, pins), [])
        for key in ("scene", "scene_vga"):
            self.assertNotIn("PENDING", n2d_perf.DETERMINISTIC_PINS[key])

    def test_production_variant_rejects_pin_check(self) -> None:
        with self.assertRaises(SystemExit):
            n2d_perf.main(["--variant", "production", "--check-pins", "--dry-run"])

    def test_pmon_and_cycle_lines(self) -> None:
        events = ("e2=100 e3=20 e4=60 e12=200 e13=2 e15=40 e16=4 e17=1 e19=1 e29=2 e30=5 "
                  "e34=70 e64=10 e65=3 e66=1 e67=6 e99=7")
        classes = ("retire=100 divide=10 uncached_wait=6 dmiss_wait=54 load_use=100 "
                   "mul_use=100 data_admission=0 serialize=5 ifetch_wait=20 halted=0 other=5")
        frame_classes = classes.replace("retire=100", "retire=50")
        report = (REPORT
                  + f"pmon scope=gameplay index=1 {events}\ncycles scope=gameplay index=1 {frame_classes}\n"
                  + f"pmon scope=frame index=0 {events}\ncycles scope=frame index=0 {classes}\n"
                  + f"pmon scope=total index=0 {events}\ncycles scope=total index=0 {classes}\n")
        result = n2d_perf.parse_report(report)
        total = result["pmon"]["total"]
        self.assertEqual(total["events"]["INSTRET"], 100)
        self.assertEqual(total["events"]["EVENT_99"], 7)
        self.assertEqual(total["cycles"]["other"], 5)
        self.assertEqual([(i["index"], i["gameplay"]) for i in result["pmon"]["intervals"]],
                         [(1, True), (0, False)])
        summary = n2d_perf.summarize(result)
        self.assertEqual(list(summary)[:4],
                         ["overall_ipc", "scene_ipc", "gameplay_ipc", "gameplay_frame_ipc"])
        stack = summary["pmon_total"]
        self.assertEqual(list(stack)[0], "ipc")
        self.assertEqual(stack["ipc"], 0.25)                      # 100 / 400
        self.assertEqual(summary["overall_ipc"], 0.25)
        self.assertEqual(stack["cycles"], 400)
        self.assertEqual(stack["coverage_percent"], 98.75)
        self.assertEqual(stack["cycle_percent"]["dmiss_wait"], 13.5)
        self.assertEqual(sum(stack["cycle_percent"].values()), 100.0)
        self.assertEqual(stack["icache_hit_ratio"], 0.99)
        self.assertEqual(stack["dcache_hit_ratio"], 0.9)          # (40+10-5)/50
        self.assertEqual(stack["dmiss_penalty_cycles"], 10.8)     # 54 / 5
        self.assertEqual(stack["imiss_penalty_cycles"], 10.0)     # 20 / 2
        self.assertEqual(stack["line_read_latency_cycles"], 10.0)  # 70 / 7
        self.assertEqual(stack["uncached_wait_per_access"], 1.5)
        gameplay = summary["pmon_gameplay"]
        self.assertEqual(gameplay["frames"], 1)
        self.assertEqual(gameplay["cycles"], 350)
        self.assertEqual(summary["gameplay_frame_ipc"], [round(100 / 350, 4)])

    def test_report_without_pmon_lines_has_no_stack(self) -> None:
        summary = n2d_perf.summarize(n2d_perf.parse_report(REPORT))
        self.assertNotIn("pmon_total", summary)
        self.assertNotIn("pmon_gameplay", summary)

    def test_check_rejects_crc_mismatch_trap_and_failure(self) -> None:
        result = n2d_perf.parse_report(REPORT.replace("crc=0x9da80229", "crc=0x00000001"))
        self.assertTrue(any("scene CRC" in e for e in n2d_perf.check(result, "9da80229", None)))
        failed = n2d_perf.parse_report(REPORT.replace("status=pass", "status=cycle-limit")
                                       + "trap cycle=5 pc=0x00000010 cause=0x00000002 value=0x0\n")
        errors = n2d_perf.check(failed, None, None)
        self.assertTrue(any(e.startswith("trap") for e in errors))
        self.assertTrue(any("did not pass" in e for e in errors))

    def test_fst_window_end_is_a_successful_run(self) -> None:
        result = n2d_perf.parse_report(
            "fst on cycle=200000\nfst off cycle=200500\n"
            "done status=fst-window cycle=200500 run_cycles=70013 retired=1 ihit=1 imiss=0 dhit=0 dmiss=0\n")
        self.assertEqual(n2d_perf.check(result, None, None), [])
        self.assertTrue(n2d_perf.check(result, "9da80229", None))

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
        self.assertEqual(n2d_perf.main(["--dry-run", "--geometry", "half"]), 0)
        with self.assertRaises(SystemExit):
            n2d_perf.main(["--dry-run", "--geometry", "half", "--fst", "1:2"])

    def test_compress_stream_replaces_raw_file(self) -> None:
        import gzip
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "stream.bin"
            raw.write_bytes(b"N2DMST01" + bytes(range(40)))
            target = n2d_perf.compress_stream(raw)
            self.assertFalse(raw.exists())
            self.assertEqual(target.name, "stream.bin.gz")
            with gzip.open(target) as handle:
                self.assertEqual(handle.read(), b"N2DMST01" + bytes(range(40)))




class GameStateTests(unittest.TestCase):
    def test_state_report_keeps_each_frame_and_scene(self):
        states = ("state label=frame index=41 cycle=10 retired=20 gametic=1 maketic=2 "
                  "ticdup=1 leveltime=1 prndindex=12 rndindex=13 fuzzpos=0\n"
                  "state label=scene index=42 cycle=11 retired=21 gametic=1 maketic=2 "
                  "ticdup=1 leveltime=1 prndindex=12 rndindex=13 fuzzpos=0\n")
        result = n2d_perf.parse_report(states)
        self.assertEqual(["frame", "scene"], [s["label"] for s in result["states"]])
        self.assertEqual([41, 42], [s["index"] for s in result["states"]])
        self.assertEqual(12, result["states"][0]["prndindex"])

    def test_all_state_symbols_require_unique_aligned_bss_objects(self):
        from src.nand2doom.dv.software.doom_gameplay import parse_symbols
        text = "".join(f"{0x100+4*i:08x} 00000004 {('b' if name == 'maketic' else 'B')} {name}\n"
                       for i, name in enumerate(n2d_perf.GAME_STATE_SYMBOLS))
        symbols = parse_symbols(text, n2d_perf.GAME_STATE_SYMBOLS)
        self.assertEqual(set(n2d_perf.GAME_STATE_SYMBOLS), set(symbols))
        for invalid in (text + text, text.replace("00000104", "00000100"),
                        text.replace("00000004", "00000001"),
                        text.replace(" B fuzzpos", " D fuzzpos")):
            with self.assertRaises(AssertionError):
                parse_symbols(invalid, n2d_perf.GAME_STATE_SYMBOLS)


if __name__ == "__main__":
    unittest.main()
