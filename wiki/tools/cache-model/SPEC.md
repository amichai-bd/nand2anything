# Offline Cache Model Specification

## Ownership and files

| Path | Role |
| --- | --- |
| [`tools/cache_model/cache_trace.py`](../../../tools/cache_model/cache_trace.py) | Trace format reader and writer. |
| [`tools/cache_model/cache_sim.py`](../../../tools/cache_model/cache_sim.py) | Cache, write buffer, prefetch buffer, shared memory channel, attribution, M9K estimate. |
| [`tools/cache_model/cache_model.py`](../../../tools/cache_model/cache_model.py) | Command-line entry point. |
| [`tools/cache_model/tests/test_cache_model.py`](../../../tools/cache_model/tests/test_cache_model.py) | Unit tests. |

Consumers: the nand2doom cache study
([`n2d_cache_study.py`](../../../src/nand2doom/tools/n2d_cache_study.py)),
whose results are in the
[nand2doom performance roadmap](../../src/nand2doom/performance-roadmap.md#cache-study).
The tool uses only the Python standard library.

## Command-line contract

```text
python3 tools/cache_model/cache_model.py info   --trace TRACE
python3 tools/cache_model/cache_model.py replay --trace TRACE --config CONFIG.json [--output OUT.json]
python3 tools/cache_model/cache_model.py m9k    --size BYTES --ways N --line BYTES [--address-bits 26] [--read-only]
```

`info` prints record counts by operation and the marker list. `replay`
prints (or writes) `{"name", "windows": [...]}`, one window per marker plus
the tail after the last marker. `m9k` prints the data, tag and total block
estimate. Invalid input prints `error: ...` and exits 1; nothing is written
outside the requested output.

## Trace format

An 8-byte magic `CMTRACE1`, then 16-byte little-endian records; the whole
file may be gzip-compressed (detected by its gzip magic, written when the
name ends in `.gz`).

| Offset | Bytes | Field |
| ---: | ---: | --- |
| 0 | 4 | time: cycle on a stall-free timeline; only differences are used |
| 4 | 4 | address: byte address, or the marker value |
| 8 | 4 | pc: PC of the access, 0 when unknown |
| 12 | 1 | op: 0 data read, 1 data write, 2 instruction fetch, 3 marker |
| 13 | 1 | size in bytes |
| 14 | 2 | tag: marker kind, otherwise 0 |

Records are in cache-observation order. A trailing partial record or a bad
magic is an error. The time field should exclude the memory stalls of the
recorded system, so that the model can add its own; a decreasing time step
adds no gap.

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

- Geometry: the set count and line size must be powers of two; capacity
  need not be (three 8 KiB ways is valid). `plru` is a binary tree and needs
  a power-of-two way count. `icache` may be omitted or null, in which case
  fetch records are ignored.
- `write_allocate: false` requires `write_buffer >= 1`; `prefetch_degree`
  requires `prefetch_buffer >= 1`; `prefetch_page` is 0 or a power of two.
- Memory cost of a transaction of `n` bytes is `base + per_16b * (n/16 - 1)`.
- Unknown top-level keys are rejected.

## Model behavior

Both caches are blocking and serve one CPU access at a time. CPU time
advances by each record's time gap plus the stall the model charges. One
memory channel serves one transaction at a time; `channel_free` is when it
is next idle.

- **Hit:** no stall; a write hit marks the line dirty; replacement state is
  updated. An invalid way is filled before any valid line is replaced.
- **Write-allocate miss** (loads always, stores when allocating): a dirty
  victim is written back, then the line is read, serially on the channel;
  the stall ends `dmiss_overhead` after the read.
- **Write-no-allocate store miss:** the line is queued in a coalescing FIFO
  write buffer (a store to a queued line merges). A store finding the buffer
  full waits for its oldest entry to be written. A read miss to a queued line
  first drains the buffer through that entry. Buffered writes drain in
  order whenever the channel would otherwise be idle before the next access,
  each starting no earlier than the time its entry was enqueued.
- **Next-line prefetch:** after any data miss, lines `+1..+degree` that are
  absent from the cache, the prefetch buffer and the write buffer are read
  into a FIFO prefetch buffer, occupying the channel but not the CPU. With
  `prefetch_page`, prefetch stops at the aligned page boundary. A miss that
  finds its line in the buffer installs it (writing back any dirty victim)
  and stalls until the prefetch completes plus `prefetch_hit_overhead`.
- **Instruction miss:** the line is read; the stall ends `imiss_overhead`
  after the read.
- **Uncached ranges:** records whose address falls in one are counted and
  otherwise ignored.
- **Attribution:** each miss is charged to the first region whose address
  range (and PC range, if given) matches, otherwise `other`; a writeback is
  charged to the region of the evicted line's address.

Window counters: `reads`, `writes`, `read_misses`, `write_misses`,
`writebacks`, `prefetch_issued`, `prefetch_useful`, `prefetch_wait`,
`write_buffer_enqueued`, `write_buffer_coalesced`, `write_buffer_drained`,
`write_buffer_stall`, `uncached`, `d_stall`, `fetches`, `fetch_misses`,
`i_stall`, `channel_busy`, `base_time` (sum of trace gaps), `time`
(`base_time` plus stalls), `misses`, the closing marker's `label` and
`label_tag`, and per-region `read_misses`, `write_misses`, `writebacks` and
`d_stall`. The replay is deterministic.

## M9K estimate

Each way has one data RAM of `line * 8` bits by `sets` and one tag RAM of
`tag + valid (+ dirty)` bits by `sets`, where `tag = address_bits -
log2(sets) - log2(line)`. A read-only cache may pack its tag beside the data.
Each RAM uses the fewest blocks over the M9K simple-dual-port shapes 8K x 1,
4K x 2, 2K x 4, 1K x 9, 512 x 18 and 256 x 36. Replacement state is reported
in bits and assumed to be registers. The estimate is not a fitter result.

## Tests

`python3 -m unittest discover -s tools/cache_model/tests` covers trace round
trips (plain and gzip), bad headers and truncation, two-way LRU and tree-PLRU
victims, invalid-way fill order, geometry validation, write-back counting
and miss costs, time gaps, write-buffer coalescing, full-buffer stalls and
idle draining, no drain before enqueue, prefetch usefulness, lateness as a
function of the trace gap, and the page restriction,
uncached ranges and fetches, line-size cost scaling, PC-refined attribution,
marker windows, M9K shapes (including the 18-block and 16-block 16 KiB
two-way caches) and the CLI.
