"""Unit tests for the nand2doom cache-study wrapper (synthetic streams)."""

from pathlib import Path
import gzip
import struct
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT))
from src.nand2doom.tools import n2d_cache_study as study  # noqa: E402
from cache_trace import OP_FETCH, OP_MARKER, OP_READ, OP_WRITE, read_trace  # noqa: E402

REC = struct.Struct("<BBHIIII")
SYMBOLS = {
    "__zone_start": (0x0080_0000, 0), "__zone_end": (0x0180_0000, 0),
    "__wad_start": (0x0200_0000, 0), "__wad_end": (0x03B7_60C4, 0),
    "__stack_bottom": (0x01E0_0000, 0), "__stack_top": (0x01FF_0000, 0),
    "__heap_start": (0x0010_0000, 0), "__heap_end": (0x0070_0000, 0),
    "__data_start": (0x0008_0000, 0), "__bss_end": (0x000F_0000, 0),
    "DG_ScreenBuffer": (0x0009_0000, 4), "I_VideoBuffer": (0x0009_0004, 4),
    "R_DrawSpan": (0x0000_2000, 0x100), "R_DrawColumn": (0x0000_3000, 0x80),
}
SCREEN = 0x0020_0000
VIDEO = 0x0090_0000


def stream_bytes(records):
    """Pack (kind, aux, cycle, address, pc, data, retired) records."""
    return b"N2DMST01" + b"".join(REC.pack(k, a, r & 0xFFFF, c, addr, pc, d)
                                  for k, a, c, addr, pc, d, r in records)


def synthetic():
    """Start, pointer loads, one clean D miss, one I miss, two frames."""
    L, S, I, DM, IM, RQ, RS, FR, ST = range(1, 10)
    records = [
        (ST, 0, 0, 0, 1000, 0),
        (L, 0xF, 1, 0x0009_0000, 0x100, SCREEN),     # load DG_ScreenBuffer pointer
        (L, 0xF, 2, 0x0009_0004, 0x104, VIDEO),      # load I_VideoBuffer pointer
        (I, 0, 3, 0x0000_0040, 0, 0),
        (IM, 0, 4, 0, 0, 0), (RQ, 0x00, 5, 0x40, 0, 0), (RS, 0, 15, 0, 0, 0),
        (L, 0x1, 20, 0x0080_0010, 0x2010, 0),       # flat read by R_DrawSpan
        (DM, 0, 21, 0, 0, 0), (RQ, 0x01, 22, 0x0080_0010, 0, 0), (RS, 1, 52, 0, 0, 0),
        (S, 0xF, 60, SCREEN, 0x500, 7),             # memcpy into the screen buffer
        (L, 0xF, 61, SCREEN, 0x600, 7),
        (S, 0xF, 62, 0x1000_0000, 0x604, 7),        # framebuffer store (uncached)
        (FR, 0, 70, 5, 2000, 0),
        (S, 0x3, 80, 0x01E0_0100, 0x700, 9),        # stack store, dirty miss
        (DM, 0, 81, 0, 0, 0), (RQ, 0x11, 82, 0x0, 0, 0), (RS, 1, 108, 0, 0, 0),
        (RQ, 0x01, 109, 0x01E0_0100, 0, 0), (RS, 1, 141, 0, 0, 0),
        (FR, 1, 150, 6, 2600, 0),
    ]
    # Retired count: 1000 at start, 1500 at the screen-buffer copy's first
    # store, 2000 at the last framebuffer store before the frame end.
    # Non-retirement records carry a meaningless count (here 1).
    retired = {0: 1000, 60: 1500, 61: 1501, 62: 2000, 70: 2000, 150: 2600}
    return [record + (retired.get(record[2], 1),) for record in records]


class StreamConversionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.stream = self.dir / "stream.bin.gz"
        with gzip.open(self.stream, "wb") as handle:
            handle.write(stream_bytes(synthetic()))

    def tearDown(self):
        self.tmp.cleanup()

    def test_convert_trace_and_metadata(self):
        meta = study.convert(self.stream, SYMBOLS, self.dir / "out")
        self.assertEqual(meta["pointers"], {"DG_ScreenBuffer": SCREEN, "I_VideoBuffer": VIDEO})
        self.assertEqual(meta["latency"], {"d_read": 31.0, "d_write": 26.0, "i_read": 10.0})
        self.assertEqual(meta["dmiss_interval"], {"clean": 31.0, "dirty": 60.0})
        self.assertEqual(meta["imiss_interval"], 11.0)
        records = list(read_trace(self.dir / "out/trace.bin.gz"))
        ops = [r.op for r in records]
        # The framebuffer store is dropped; markers close the two frames.
        self.assertEqual(ops.count(OP_MARKER), 2)
        self.assertEqual(ops.count(OP_FETCH), 1)
        self.assertEqual(ops.count(OP_WRITE), 2)
        self.assertEqual(ops.count(OP_READ), 4)
        # Stall-free time removes [4,15] and [21,52]: the store at 60 maps to 18.
        store = next(r for r in records if r.op == OP_WRITE)
        self.assertEqual(store.time, 60 - 11 - 31)
        self.assertEqual(store.size, 4)
        frame = meta["windows"][0]
        self.assertEqual((frame["frame"], frame["instructions"], frame["cycles"]), (5, 1000, 70))
        self.assertEqual(frame["stall_free_cycles"], 70 - 42)
        self.assertEqual(frame["copy_time"], 70 - 42 - 18)
        self.assertEqual(frame["copy_instructions"], 2000 - 1500)
        self.assertEqual(meta["stall_residual"], {"d": 0.0, "i": 0.0})
        second = meta["windows"][1]
        self.assertTrue(second["gameplay"])
        self.assertEqual((second["d_misses"], second["d_line_writes"]), (1, 1))
        names = [r["name"] for r in meta["regions"]]
        self.assertLess(names.index("screen:I_VideoBuffer"), names.index("zone:flats"))
        self.assertLess(names.index("zone:flats"), names.index("zone:other"))

    def test_residual_stalls_leave_the_timeline(self):
        # PMON charges 3 more clocks per D miss than the measured interval
        # and 1 more per I miss: the extended intervals are removed before
        # any record time is assigned, so replay gaps are already corrected.
        pmon = {6: {"class:dmiss_wait": 60 + 3, "IFETCH_WAIT": 0, "BRANCH_REDIRECT": 0}}
        meta = study.convert(self.stream, SYMBOLS, self.dir / "out", pmon)
        self.assertEqual(meta["stall_residual"], {"d": 3.0, "i": 0.0})
        store = next(r for r in read_trace(self.dir / "out/trace.bin.gz") if r.op == OP_WRITE)
        self.assertEqual(store.time, 60 - 11 - (31 + 3))

    def test_report_flag_and_warning(self):
        meta = study.convert(self.stream, SYMBOLS, self.dir / "plain")
        self.assertFalse(meta["residual_from_report"])
        self.assertIn("without --report", study.report_warning("fast", meta))
        pmon = {6: {"class:dmiss_wait": 63, "IFETCH_WAIT": 0, "BRANCH_REDIRECT": 0}}
        meta = study.convert(self.stream, SYMBOLS, self.dir / "reported", pmon)
        self.assertTrue(meta["residual_from_report"])
        self.assertIsNone(study.report_warning("fast", meta))

    def test_retired_count_wraps(self):
        L, ST, S, FR = 1, 9, 2, 8
        records = [(ST, 0, 0, 0, 65530, 0, 65530), (L, 0xF, 1, 0x0009_0000, 0, SCREEN, 65531),
                   (S, 0xF, 2, SCREEN, 0, 0, 65540), (5, 0, 3, 0, 0, 0, 1),
                   (S, 0xF, 4, 0x1000_0000, 0, 0, 70000), (FR, 1, 5, 0, 70001, 0, 1)]
        path = self.dir / "wrap.bin"
        path.write_bytes(stream_bytes(records))
        meta = study.convert(path, SYMBOLS, self.dir / "wrap")
        self.assertEqual(meta["windows"][0]["copy_instructions"], 70000 - 65540)

    def test_bad_stream_is_rejected(self):
        bad = self.dir / "bad.bin"
        bad.write_bytes(b"XXXXXXXX" + bytes(20))
        with self.assertRaises(ValueError):
            list(study.read_stream(bad))
        short = self.dir / "short.bin"
        short.write_bytes(stream_bytes(synthetic())[:-5])
        with self.assertRaises(ValueError):
            list(study.read_stream(short))


class HelperTests(unittest.TestCase):
    def test_stall_clock_and_merge(self):
        self.assertEqual(study.merge_intervals([(5, 9), (1, 3), (8, 12)]), [(1, 3), (5, 12)])
        clock = study.StallClock([(10, 20), (15, 25), (40, 50)])
        self.assertEqual([clock(c) for c in (5, 12, 30, 45, 60)], [5, 10, 15, 25, 35])

    def test_parse_nm(self):
        text = "00001000 00000040 T R_DrawSpan\n00800000 A __zone_start\n"
        self.assertEqual(study.parse_nm(text), {"R_DrawSpan": (0x1000, 0x40),
                                                "__zone_start": (0x800000, 0)})

    def test_profiles_and_matrix(self):
        meta = {"latency": {"d_read": 32.0, "d_write": 26.0, "i_read": 32.0},
                "dmiss_interval": {"clean": 40.0, "dirty": 66.0}, "imiss_interval": 35.0}
        profiles = study.memory_profiles(meta)
        self.assertEqual(profiles["current"]["dmiss_overhead"], 8.0)
        self.assertEqual(profiles["current"]["imiss_overhead"], 3.0)
        self.assertEqual(profiles["burst"]["read_base"], 13.0)
        configs = study.configurations()
        self.assertEqual(study.m9k_cost(configs[0]), {"d": 18, "i": 16, "total": 34})
        self.assertEqual(len({c["name"] for c in configs}), len(configs))
        for config in configs:  # every geometry is valid and fits the DE2-115
            self.assertLess(study.m9k_cost(config)["total"], 432 - 166 + 34)


    def test_stall_residuals(self):
        meta = {"windows": [{"frame": 3, "d_interval_cycles": 700, "d_misses": 100,
                             "i_interval_cycles": 50, "i_misses": 10}]}
        pmon = {3: {"class:dmiss_wait": 900, "IFETCH_WAIT": 300, "BRANCH_REDIRECT": 120}}
        self.assertEqual(study.stall_residuals(meta, pmon, [0]), {"d": 2.0, "i": 1.0})
        profiles = study.memory_profiles(
            {"latency": {"d_read": 32.0, "d_write": 26.0, "i_read": 32.0},
             "dmiss_interval": {"clean": 40.0}, "imiss_interval": 35.0}, {"d": 2.0, "i": 1.0})
        self.assertEqual((profiles["burst"]["dmiss_overhead"],
                          profiles["burst"]["imiss_overhead"]), (10.0, 4.0))

    def test_no_copy_ipc_removes_copy_instructions(self):
        config = [c for c in study.configurations() if not c["screen"]][0]
        meta = {"windows": [{"instructions": 1000, "copy_time": 100,
                             "copy_instructions": 200}]}
        window = {k: 0 for k in ("read_misses", "write_misses", "writebacks",
                                 "fetch_misses", "reads", "writes", "prefetch_issued",
                                 "prefetch_useful", "write_buffer_enqueued")}
        window.update(base_time=1500, d_stall=400, i_stall=100, regions={})
        row = study.summarize_config(config, {"burst": {"windows": [window]}}, meta, [0])
        burst = row["profiles"]["burst"]
        self.assertEqual(burst["cycles"], 2000)
        self.assertEqual(burst["cycles_no_copy"], 1900)
        self.assertAlmostEqual(burst["ipc_no_copy"], 800 / 1900)

if __name__ == "__main__":
    unittest.main()
