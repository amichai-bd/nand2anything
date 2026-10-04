"""Unit tests for the generic trace format, cache model and M9K estimate."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cache_model  # noqa: E402
from cache_sim import (CacheConfig, MemoryConfig, Region, SetAssociative,  # noqa: E402
                       System, cache_m9k, m9k_blocks)
from cache_trace import (OP_FETCH, OP_MARKER, OP_READ, OP_WRITE, Record,  # noqa: E402
                         read_trace, write_trace)

MEM = MemoryConfig(read_base=10, write_base=6, dmiss_overhead=2, imiss_overhead=3)


def rd(address, time=0, pc=0):
    return Record(time, address, pc, OP_READ, 4)


def wr(address, time=0, pc=0):
    return Record(time, address, pc, OP_WRITE, 4)


def run(records, dcache=None, memory=MEM, **kwargs):
    system = System(dcache or CacheConfig(64, 2, 16), memory, **kwargs)
    return system.replay(records)


class TraceFormatTests(unittest.TestCase):
    def test_round_trip_plain_and_gzip(self):
        records = [Record(1, 0x100, 0x40, OP_READ, 4), Record(5, 0x20, 0, OP_FETCH, 16),
                   Record(9, 7, 0, OP_MARKER, 0, 2), Record(12, 0xFFFFFFFC, 1, OP_WRITE, 1)]
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("t.bin", "t.bin.gz"):
                path = Path(tmp) / name
                self.assertEqual(write_trace(path, records), 4)
                self.assertEqual(list(read_trace(path)), records)
            with gzip.open(Path(tmp) / "t.bin.gz") as handle:
                self.assertEqual(handle.read(8), b"CMTRACE1")

    def test_bad_header_and_truncation_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.bin"
            bad.write_bytes(b"NOTATRACE" + bytes(16))
            with self.assertRaises(ValueError):
                list(read_trace(bad))
            short = Path(tmp) / "short.bin"
            write_trace(short, [rd(0)])
            short.write_bytes(short.read_bytes()[:-3])
            with self.assertRaises(ValueError):
                list(read_trace(short))
            with self.assertRaises(ValueError):
                write_trace(Path(tmp) / "x.bin", [Record(0, 0, 0, 9, 4)])


class ReplacementTests(unittest.TestCase):
    def test_two_way_lru(self):
        # 64 B, 2-way, 16 B lines: two sets; lines 0, 2, 4 share set 0.
        windows = run([rd(0x00), rd(0x20), rd(0x00), rd(0x40), rd(0x00), rd(0x20)])
        self.assertEqual(windows[0].read_misses, 4)  # 0, 0x20, 0x40, then 0x20 again

    def test_tree_plru_victim(self):
        cache = SetAssociative(CacheConfig(64, 4, 16, replacement="plru"))
        for line in (0, 1, 2, 3):
            cache.install(line, False)
        cache.lookup(0)
        cache.lookup(2)
        victim, _ = cache.install(4, False)
        self.assertIn(victim, (1, 3))
        self.assertTrue(cache.contains(0) and cache.contains(2))

    def test_invalid_ways_fill_first(self):
        cache = SetAssociative(CacheConfig(64, 4, 16, replacement="plru"))
        victims = [cache.install(line, False)[0] for line in range(4)]
        self.assertEqual(victims, [None] * 4)

    def test_geometry_validation(self):
        for bad in (CacheConfig(100, 2, 16), CacheConfig(64, 2, 12),
                    CacheConfig(64, 2, 16, write_allocate=False),
                    CacheConfig(64, 2, 16, prefetch_degree=1),
                    CacheConfig(64, 2, 16, replacement="random")):
            with self.assertRaises(ValueError):
                bad.validate()
        CacheConfig(24 * 1024, 3, 16).validate()  # three 8 KiB ways


class PolicyTests(unittest.TestCase):
    def test_write_back_counts_dirty_evictions_only(self):
        windows = run([wr(0x00), rd(0x20), rd(0x40), rd(0x60), rd(0x80)])
        w = windows[0]
        self.assertEqual((w.write_misses, w.read_misses, w.writebacks), (1, 4, 1))

    def test_miss_costs(self):
        # Clean miss: overhead + read. Dirty miss adds one write.
        w = run([rd(0x00)])[0]
        self.assertEqual(w.d_stall, 12)
        w = run([wr(0x00), rd(0x20), rd(0x40)])[0]
        self.assertEqual(w.d_stall, 12 * 3 + 6)

    def test_gaps_advance_base_time(self):
        w = run([rd(0x00, time=100), rd(0x00, time=150), rd(0x04, time=149)])[0]
        self.assertEqual(w.base_time, 50)  # a backwards step adds no gap
        self.assertEqual(w.time, 62)

    def test_no_allocate_write_buffer(self):
        dcache = CacheConfig(64, 2, 16, write_allocate=False, write_buffer=1)
        # Two stores to one line coalesce; the load then drains it and misses.
        w = run([wr(0x00), wr(0x04), rd(0x00)], dcache)[0]
        self.assertEqual((w.write_misses, w.write_buffer_enqueued,
                          w.write_buffer_coalesced, w.read_misses), (2, 1, 1, 1))
        self.assertEqual(w.d_stall, 6 + 10 + 2)  # forced drain, then refill
        # A full buffer stalls a store to a new line until one write finishes.
        w = run([wr(0x00), wr(0x10)], dcache)[0]
        self.assertEqual(w.write_buffer_stall, 6)

    def test_idle_time_drains_buffer(self):
        dcache = CacheConfig(64, 2, 16, write_allocate=False, write_buffer=2)
        w = run([wr(0x00, time=0), rd(0x40, time=100)], dcache)[0]
        self.assertEqual(w.write_buffer_drained, 1)
        self.assertEqual(w.d_stall, 12)  # the drain finished long before the load

    def test_write_buffer_never_drains_before_enqueue(self):
        # A store enqueued at 100 cannot be written before 100, even though
        # the channel has been idle since time 0; the read at 101 waits for
        # the write (100-106), then refills (106-116), plus overhead.
        dcache = CacheConfig(64, 2, 16, write_allocate=False, write_buffer=2)
        records = [Record(0, 0, 0, OP_MARKER, 0, 1), wr(0x00, time=100), rd(0x40, time=101)]
        w = run(records, dcache)[1]
        self.assertEqual(w.write_buffer_drained, 1)
        self.assertEqual(w.d_stall, 17)

    def test_prefetch_wait_follows_gaps(self):
        # The prefetch of line 1 is issued when the first miss ends (12) and
        # is ready at 22: a gap of 10 hides it, a gap of 8 waits 2 clocks.
        dcache = CacheConfig(256, 2, 16, prefetch_degree=1, prefetch_buffer=1)
        for gap, wait in ((10, 0), (8, 2)):
            w = run([rd(0x00, time=0), rd(0x10, time=gap)], dcache)[0]
            self.assertEqual((w.prefetch_useful, w.prefetch_wait), (1, wait))

    def test_next_line_prefetch(self):
        dcache = CacheConfig(256, 2, 16, prefetch_degree=1, prefetch_buffer=1)
        records = [rd(16 * n, time=100 * n) for n in range(8)]
        w = run(records, dcache)[0]
        self.assertEqual(w.read_misses, 8)
        self.assertEqual(w.prefetch_useful, 7)
        self.assertEqual(w.prefetch_wait, 0)
        self.assertEqual(w.d_stall, 12 + 7 * 1)
        # A same-page restriction stops at the 64-byte boundary.
        paged = CacheConfig(256, 2, 16, prefetch_degree=1, prefetch_buffer=1, prefetch_page=64)
        self.assertEqual(run(records, paged)[0].prefetch_useful, 6)

    def test_late_prefetch_waits(self):
        dcache = CacheConfig(256, 2, 16, prefetch_degree=1, prefetch_buffer=2)
        w = run([rd(0x00, time=0), rd(0x10, time=0)], dcache)[0]
        self.assertEqual(w.prefetch_useful, 1)
        self.assertEqual(w.prefetch_wait, 10)

    def test_uncached_and_fetch(self):
        icache = CacheConfig(64, 1, 16)
        records = [Record(0, 0x1000_0000, 0, OP_WRITE, 4),
                   Record(0, 0x100, 0, OP_FETCH, 16), Record(0, 0x100, 0, OP_FETCH, 16)]
        w = run(records, icache=icache, uncached=[(0x1000_0000, 0x1001_0000)])[0]
        self.assertEqual((w.uncached, w.writes, w.fetches, w.fetch_misses), (1, 0, 2, 1))
        self.assertEqual(w.i_stall, 13)

    def test_line_size_scales_cost(self):
        memory = MemoryConfig(read_base=10, write_base=6, read_per_16b=8, write_per_16b=4)
        w = run([rd(0)], CacheConfig(128, 2, 32), memory)[0]
        self.assertEqual(w.d_stall, 18)


class AttributionAndWindowTests(unittest.TestCase):
    def test_regions_first_match_with_pc(self):
        regions = [Region("flats", 0x1000, 0x2000, ((0x500, 0x600),)),
                   Region("zone", 0x1000, 0x2000)]
        w = run([rd(0x1000, pc=0x550), rd(0x1100, pc=0x700), rd(0x9000)], regions=regions)[0]
        self.assertEqual(w.regions["flats"]["read_misses"], 1)
        self.assertEqual(w.regions["zone"]["read_misses"], 1)
        self.assertEqual(w.regions["other"]["read_misses"], 1)

    def test_markers_split_windows(self):
        records = [rd(0, 0), Record(10, 7, 0, OP_MARKER, 0, 1), rd(0x20, 20), rd(0, 30)]
        windows = run(records)
        self.assertEqual(len(windows), 2)
        self.assertEqual((windows[0].label, windows[0].label_tag), (7, 1))
        self.assertEqual(windows[0].read_misses, 1)
        self.assertEqual((windows[1].read_misses, windows[1].reads), (1, 2))


class M9kTests(unittest.TestCase):
    def test_block_shapes(self):
        self.assertEqual(m9k_blocks(128, 512), 8)
        self.assertEqual(m9k_blocks(15, 512), 1)
        self.assertEqual(m9k_blocks(128, 1024), 15)
        self.assertEqual(m9k_blocks(0, 512), 0)

    def test_documented_n2d_packing(self):
        # 16 KiB 2-way 16 B: 16 data + 2 tag blocks writable; 16 packed read-only.
        self.assertEqual(cache_m9k(CacheConfig(16384, 2, 16))["total"], 18)
        self.assertEqual(cache_m9k(CacheConfig(16384, 2, 16), writable=False,
                                   packed_tags=True)["total"], 16)


class CliTests(unittest.TestCase):
    def test_replay_info_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "t.bin.gz"
            write_trace(trace, [rd(0), wr(0x20), Record(5, 1, 0, OP_MARKER, 0, 3), rd(0x40)])
            config = Path(tmp) / "c.json"
            config.write_text(json.dumps({
                "name": "tiny", "dcache": {"size": 64, "ways": 2, "line": 16},
                "memory": {"read_base": 10, "write_base": 6}}))
            out = Path(tmp) / "o.json"
            self.assertEqual(cache_model.main(["replay", "--trace", str(trace), "--config",
                                               str(config), "--output", str(out)]), 0)
            result = json.loads(out.read_text())
            self.assertEqual(result["name"], "tiny")
            self.assertEqual([w["misses"] for w in result["windows"]], [2, 1])
            self.assertEqual(cache_model.info(trace)["counts"]["marker"], 1)
            config.write_text(json.dumps({"dcache": {"size": 64, "ways": 2, "line": 16},
                                          "memory": {"read_base": 1, "write_base": 1},
                                          "bogus": 1}))
            self.assertEqual(cache_model.main(["replay", "--trace", str(trace),
                                               "--config", str(config)]), 1)


if __name__ == "__main__":
    unittest.main()
