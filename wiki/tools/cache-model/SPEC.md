# Offline cache model

A fast, deterministic, project-neutral model that replays a recorded access
stream through many I-cache and D-cache configurations, attributes misses to
named address ranges and estimates stall cycles under a given memory latency,
so that only measured winners are implemented in RTL. It uses only the Python
standard library.

## Outcomes

1. Replay one documented trace format (time, address, PC, operation, size,
   window markers such as frame boundaries) recorded from any project.
2. Vary capacity, ways, line size, LRU or tree-PLRU replacement,
   write-allocate or write-no-allocate with a coalescing write buffer, and
   next-line prefetch into a small buffer with an optional same-page limit.
3. Report misses, writebacks, prefetch and write-buffer activity and
   estimated stalls per window, on one shared memory channel with
   configurable per-line read and write cost.
4. Attribute misses to configured address ranges, optionally refined by PC
   range; never to symbols hard-coded in the tool.
5. Estimate the Intel M9K blocks a geometry needs.

Project wrappers own capturing their stream, resolving their address regions,
measuring memory latency and choosing configurations. The only consumer is
the nand2doom cache study
([`n2d_cache_study.py`](../../../src/nand2doom/tools/n2d_cache_study.py)),
with results in the
[nand2doom performance roadmap](../../src/nand2doom/performance-roadmap.md#cache-study).

Exclusions: not cycle-accurate. Caches are blocking, one CPU access and one
memory transaction at a time; no fetch/data miss overlap beyond the shared
channel, no SDRAM bank or refresh state, no coherence. Stall estimates are
projections to be re-measured in RTL. The tool runs no simulator, parses no
ELF and knows no address map.

## Command line

```text
python3 tools/cache_model/cache_model.py info   --trace TRACE
python3 tools/cache_model/cache_model.py replay --trace TRACE --config CONFIG.json [--output OUT.json]
python3 tools/cache_model/cache_model.py m9k    --size BYTES --ways N --line BYTES [--address-bits 26] [--read-only]
```

| Command | Output |
| --- | --- |
| `info` | Record counts by operation and the marker list. |
| `replay` | `{"name", "windows": [...]}`: one window per marker plus the tail after the last marker. |
| `m9k` | Data, tag and total block estimate. |

Invalid input prints `error: ...` and exits 1; nothing is written outside the
requested output.

## Trace format

8-byte magic `CMTRACE1`, then 16-byte little-endian records in
cache-observation order. The file may be gzip-compressed (detected by gzip
magic; written when the name ends in `.gz`). A bad magic or trailing partial
record is an error.

| Offset | Bytes | Field |
| ---: | ---: | --- |
| 0 | 4 | time: cycle on a stall-free timeline; only differences are used, a decreasing step adds no gap |
| 4 | 4 | address: byte address, or the marker value |
| 8 | 4 | pc, 0 when unknown |
| 12 | 1 | op: 0 data read, 1 data write, 2 instruction fetch, 3 marker |
| 13 | 1 | size in bytes |
| 14 | 2 | tag: marker kind, otherwise 0 |

Time should exclude the recorded system's memory stalls so the model can add
its own.

## Configuration

```json
{
  "name": "label",
  "dcache": {"size": 16384, "ways": 2, "line": 16, "replacement": "lru",
             "write_allocate": true, "write_buffer": 0,
             "prefetch_degree": 0, "prefetch_buffer": 0, "prefetch_page": 0},
  "icache": {"size": 16384, "ways": 2, "line": 16},
  "memory": {"read_base": 32, "write_base": 26, "read_per_16b": 24,
             "write_per_16b": 16, "dmiss_overhead": 8, "imiss_overhead": 3,
             "prefetch_hit_overhead": 1},
  "regions": [{"name": "flats", "start": 8388608, "end": 25165824,
               "pc_ranges": [[8192, 8448]]}],
  "uncached": [[268435456, 268500992]]
}
```

| Rule | |
| --- | --- |
| Geometry | Set count and line size are powers of two; capacity need not be (three 8 KiB ways is valid). `plru` is a binary tree and needs a power-of-two way count. |
| `icache` | May be omitted or null; fetch records are then ignored. |
| Dependencies | `write_allocate: false` needs `write_buffer >= 1`; `prefetch_degree` needs `prefetch_buffer >= 1`; `prefetch_page` is 0 or a power of two. |
| Memory cost | `n` bytes cost `base + per_16b * (n/16 - 1)`. |
| Keys | Unknown top-level keys are rejected. |

## Behavior

CPU time advances by each record's time gap plus the model's stall. One
memory channel serves one transaction at a time.

| Event | Model |
| --- | --- |
| Hit | No stall; a write hit dirties the line; replacement updated. Invalid ways fill before any valid line is replaced. |
| Allocating miss (loads; stores when allocating) | Dirty victim written back, then line read, serially on the channel; stall ends `dmiss_overhead` after the read. |
| Non-allocating store miss | Queued in a coalescing FIFO write buffer (a store to a queued line merges). A full buffer waits for its oldest entry. A read miss to a queued line drains through that entry. Buffered writes drain in order when the channel would idle before the next access, never before their enqueue time. |
| Next-line prefetch | After any data miss, lines `+1..+degree` absent from cache, prefetch and write buffers are read into a FIFO prefetch buffer, occupying the channel but not the CPU; `prefetch_page` stops at the aligned page boundary. A miss hitting the buffer installs the line (writing back a dirty victim) and stalls until the prefetch completes plus `prefetch_hit_overhead`. |
| Instruction miss | Line read; stall ends `imiss_overhead` after the read. |
| Uncached range | Counted, otherwise ignored. |
| Attribution | Each miss goes to the first region whose address (and PC, if given) range matches, else `other`; a writeback goes to the evicted line's region. |

Window counters: `reads`, `writes`, `read_misses`, `write_misses`,
`writebacks`, `prefetch_issued`, `prefetch_useful`, `prefetch_wait`,
`write_buffer_enqueued`, `write_buffer_coalesced`, `write_buffer_drained`,
`write_buffer_stall`, `uncached`, `d_stall`, `fetches`, `fetch_misses`,
`i_stall`, `channel_busy`, `base_time` (sum of trace gaps), `time`
(`base_time` plus stalls), `misses`, the closing marker's `label` and
`label_tag`, and per-region `read_misses`, `write_misses`, `writebacks`,
`d_stall`. Replay is deterministic.

### M9K estimate

Each way has a data RAM of `line * 8` bits by `sets` and a tag RAM of
`tag + valid (+ dirty)` bits by `sets`, with `tag = address_bits -
log2(sets) - log2(line)`; a read-only cache may pack its tag beside the data.
Each RAM takes the fewest blocks over the simple-dual-port shapes 8K x 1,
4K x 2, 2K x 4, 1K x 9, 512 x 18 and 256 x 36. Replacement state is reported
in bits, assumed registers. Not a fitter result.

## Files

| Path | Role |
| --- | --- |
| [`tools/cache_model/cache_trace.py`](../../../tools/cache_model/cache_trace.py) | Trace reader and writer. |
| [`tools/cache_model/cache_sim.py`](../../../tools/cache_model/cache_sim.py) | Caches, write and prefetch buffers, channel, attribution, M9K estimate. |
| [`tools/cache_model/cache_model.py`](../../../tools/cache_model/cache_model.py) | CLI. |
| [`tools/cache_model/tests/test_cache_model.py`](../../../tools/cache_model/tests/test_cache_model.py) | Unit tests. |

## Tests

`python3 -m unittest discover -s tools/cache_model/tests` (seconds) covers:
trace round trips (plain, gzip), bad headers, truncation; two-way LRU and
tree-PLRU victims, invalid-way fill order, geometry validation; writeback
counting, miss costs, time gaps; write-buffer coalescing, full-buffer stalls,
idle draining, no drain before enqueue; prefetch usefulness, lateness versus
trace gap, page limit; uncached ranges and fetches; line-size cost scaling;
PC-refined attribution; marker windows; M9K shapes (including the 18-block
and 16-block 16 KiB two-way caches); the CLI.
