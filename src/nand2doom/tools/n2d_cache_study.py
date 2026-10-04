#!/usr/bin/env python3
"""nand2doom D-side/I-side cache study on the shared offline cache model.

``convert`` turns the native harness's binary memory stream (``n2d_perf.py
--stream``) into a generic ``tools/cache_model`` trace plus a metadata file:
per-frame hardware event counts, measured line latencies and miss stalls,
the Doom address regions resolved from the ELF symbol table, and a
stall-free timeline (raw cycles minus the measured D- and I-miss stall
intervals) for the trace's time field.

``study`` replays the fast-backend trace through the configuration matrix,
costs each configuration with the SDRAM latencies measured on the sdram
backend (the ``current`` profile; the published study's sdram run used the
earlier single-beat, closed-row controller) and with the burst/open-row
controller's MAS latencies, validates the current caches against the
harness PMON counts, and writes JSON plus a ranked Markdown table.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import gzip
import json
from pathlib import Path
import struct
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "tools/cache_model"))
sys.path.insert(0, str(REPO_ROOT))
from cache_sim import CacheConfig, MemoryConfig, Region, System, cache_m9k  # noqa: E402
from cache_trace import OP_FETCH, OP_MARKER, OP_READ, OP_WRITE, Record, read_trace, write_trace  # noqa: E402
from src.nand2doom.tools.n2d_perf import parse_report  # noqa: E402

STREAM_MAGIC = b"N2DMST01"
STREAM_RECORD = struct.Struct("<BBHIIII")
K_LOAD, K_STORE, K_ILINE, K_DMISS, K_IMISS, K_LREQ, K_LRSP, K_FRAME, K_START = range(1, 10)
SDRAM_END = 0x0400_0000
FRAMEBUFFER = 0x1000_0000
OWNER_I, OWNER_D = 0, 1

# Doom buffers reached through pointer variables: symbol -> bytes used.
POINTER_REGIONS = {"I_VideoBuffer": 320 * 200, "DG_ScreenBuffer": 320 * 200,
                   "colormaps": 34 * 256}
COLUMN_DRAWERS = ("R_DrawColumn", "R_DrawColumnLow", "R_DrawFuzzColumn",
                  "R_DrawFuzzColumnLow", "R_DrawTranslatedColumn",
                  "R_DrawTranslatedColumnLow", "R_DrawTLColumn")
SPAN_DRAWERS = ("R_DrawSpan", "R_DrawSpanLow")
PATCH_DRAWERS = ("V_DrawPatch", "V_DrawPatchFlipped", "V_DrawPatchDirect")
SCREEN_REGIONS = ("screen:I_VideoBuffer", "screen:DG_ScreenBuffer")

# Line-service shape of each controller in clocks: the earlier single-beat,
# closed-row controller spent three clocks per read beat and two per write
# beat; the burst controller one per beat. Base values of the ``current``
# profile are measured from the sdram run; burst values are the memory MAS
# closed-bank latency plus the arbiter's response clock (row hit two less,
# row miss two more).
CURRENT_PER_16B = {"read_per_16b": 24.0, "write_per_16b": 16.0}
BURST = {"read_base": 13.0, "write_base": 11.0, "read_per_16b": 8.0, "write_per_16b": 8.0}


# ----------------------------------------------------------------------
# Stream reading and ELF symbols.

def read_stream(path: Path):
    """Yield (kind, aux, cycle, address, pc, data, retired16) from a stream.

    ``retired16`` is the low 16 bits of the retired-instruction count when
    the record was written.
    """
    opener = gzip.open if path.read_bytes()[:2] == b"\x1f\x8b" else open
    with opener(path, "rb") as source:
        if source.read(len(STREAM_MAGIC)) != STREAM_MAGIC:
            raise ValueError(f"{path}: not an {STREAM_MAGIC.decode()} stream")
        tail = b""
        while chunk := source.read(STREAM_RECORD.size * 65536):
            data = tail + chunk
            usable = len(data) - len(data) % STREAM_RECORD.size
            for kind, aux, count, cycle, address, pc, value in STREAM_RECORD.iter_unpack(data[:usable]):
                yield kind, aux, cycle, address, pc, value, count
            tail = data[usable:]
        if tail:
            raise ValueError(f"{path}: truncated stream record")


def elf_symbols(elf: Path) -> dict[str, tuple[int, int]]:
    """Return name -> (address, size) from ``nm -S --defined-only``."""
    output = subprocess.run(["riscv64-unknown-elf-nm", "-S", "--defined-only", str(elf)],
                            check=True, capture_output=True, text=True).stdout
    return parse_nm(output)


def parse_nm(text: str) -> dict[str, tuple[int, int]]:
    symbols: dict[str, tuple[int, int]] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 4:
            symbols[parts[3]] = (int(parts[0], 16), int(parts[1], 16))
        elif len(parts) == 3:
            symbols.setdefault(parts[2], (int(parts[0], 16), 0))
    return symbols


def doom_regions(symbols: dict[str, tuple[int, int]], pointers: dict[str, int]) -> list[dict]:
    """Ordered attribution regions; the first match wins.

    Screen buffers and the colormap table are resolved through their pointer
    variables (the loaded pointer values in ``pointers``). Zone accesses are
    split by the drawing function that makes them: column drawers read
    texture and sprite columns, span drawers read flats, patch drawers read
    HUD patches. The remaining ranges come from the linker-script symbols.
    """
    def sym(name: str) -> int:
        return symbols[name][0]

    def pcs(names) -> list[list[int]]:
        return [[symbols[n][0], symbols[n][0] + max(symbols[n][1], 4)]
                for n in names if n in symbols]

    regions = []
    for name, length in POINTER_REGIONS.items():
        if name in pointers:
            label = "colormaps" if name == "colormaps" else f"screen:{name}"
            regions.append({"name": label, "start": pointers[name],
                            "end": pointers[name] + length})
    # Lumps are read in place from the fixed-memory WAD or from zone copies
    # (composite textures, level data); both are split by drawing function.
    for area, start, end in (("wad", sym("__wad_start"), sym("__wad_end")),
                             ("zone", sym("__zone_start"), sym("__zone_end"))):
        for label, names in (("textures", COLUMN_DRAWERS), ("flats", SPAN_DRAWERS),
                             ("patches", PATCH_DRAWERS)):
            ranges = pcs(names)
            if ranges:
                regions.append({"name": f"{area}:{label}", "start": start, "end": end,
                                "pc_ranges": ranges})
        regions.append({"name": f"{area}:other", "start": start, "end": end})
    regions += [
        {"name": "stack", "start": sym("__stack_bottom"), "end": sym("__stack_top")},
        {"name": "heap", "start": sym("__heap_start"), "end": sym("__heap_end")},
        {"name": "data+bss", "start": sym("__data_start"), "end": sym("__bss_end")},
        {"name": "text+rodata", "start": 0, "end": sym("__data_start")},
    ]
    return regions


# ----------------------------------------------------------------------
# Conversion.

def merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[list[int]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(s, e) for s, e in merged]


class StallClock:
    """Map raw cycles to stall-free time by removing merged stall intervals."""

    def __init__(self, intervals: list[tuple[int, int]]):
        self.intervals = merge_intervals(intervals)
        self.index = 0
        self.removed = 0  # total length of intervals fully before ``index``

    def __call__(self, cycle: int) -> int:
        while self.index < len(self.intervals) and self.intervals[self.index][1] <= cycle:
            start, end = self.intervals[self.index]
            self.removed += end - start
            self.index += 1
        partial = 0
        if self.index < len(self.intervals):
            start, _ = self.intervals[self.index]
            partial = max(0, cycle - start)
        return cycle - self.removed - partial


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def scan_stream(path: Path, pointer_addresses: dict[int, str]) -> dict:
    """Pass 1: stall intervals, latencies, pointer values, frame windows."""
    pending_d = pending_i = None
    d_read_seen = d_write_seen = i_req_seen = False
    accept: dict[tuple[int, int], int] = {}
    latency = {"d_read": [], "d_write": [], "i_read": []}
    d_stall = {"clean": [], "dirty": []}
    i_stall: list[int] = []
    intervals: dict[str, list[tuple[int, int]]] = {"d": [], "i": []}
    pointers: dict[str, int] = {}
    fb_source = None
    previous_load = None
    windows = [new_window()]
    for kind, aux, cycle, address, pc, data, _count in read_stream(path):
        window = windows[-1]
        if kind == K_LOAD or kind == K_STORE:
            if address < SDRAM_END:
                window["d_writes" if kind == K_STORE else "d_reads"] += 1
            elif kind == K_STORE and FRAMEBUFFER <= address < FRAMEBUFFER + 0x10000:
                window["fb_stores"] += 1
                if address == FRAMEBUFFER and previous_load is not None and fb_source is None:
                    fb_source = previous_load
            if kind == K_LOAD:
                previous_load = address
                if aux == 0xF and address in pointer_addresses:
                    pointers.setdefault(pointer_addresses[address], data)
        elif kind == K_ILINE:
            window["i_lines"] += 1
        elif kind == K_DMISS:
            window["d_misses"] += 1
            pending_d, d_read_seen, d_write_seen = cycle, False, False
        elif kind == K_IMISS:
            window["i_misses"] += 1
            pending_i, i_req_seen = cycle, False
        elif kind == K_LREQ:
            owner, write = aux & 0xF, (aux >> 4) & 1
            accept[(owner, write)] = cycle
            if owner == OWNER_D:
                window["d_line_writes" if write else "d_line_reads"] += 1
                if pending_d is not None:
                    d_write_seen |= bool(write)
                    d_read_seen |= not write
            elif owner == OWNER_I:
                window["i_line_reads"] += 1
                i_req_seen = pending_i is not None
        elif kind == K_LRSP:
            owner = aux & 0xF
            for write in (0, 1):
                start = accept.pop((owner, write), None)
                if start is not None:
                    name = ("d_write" if write else "d_read") if owner == OWNER_D else "i_read"
                    latency[name].append(cycle - start)
                    break
            if owner == OWNER_D and pending_d is not None and d_read_seen and start is not None \
                    and write == 0:
                d_stall["dirty" if d_write_seen else "clean"].append(cycle - pending_d)
                intervals["d"].append((pending_d, cycle))
                window["d_interval_cycles"] += cycle - pending_d
                pending_d = None
            if owner == OWNER_I and pending_i is not None and i_req_seen:
                i_stall.append(cycle - pending_i)
                intervals["i"].append((pending_i, cycle))
                window["i_interval_cycles"] += cycle - pending_i
                pending_i = None
        elif kind == K_FRAME:
            window.update(frame=address, gameplay=bool(aux), end_cycle=cycle, end_retired=pc)
            windows.append(new_window())
        elif kind == K_START:
            window.update(start_cycle=cycle, start_retired=pc)
    return {"intervals": intervals, "pointers": pointers, "fb_source": fb_source,
            "windows": windows,
            "latency": {k: _mean(v) for k, v in latency.items()},
            "latency_samples": {k: len(v) for k, v in latency.items()},
            "dmiss_interval": {k: _mean(v) for k, v in d_stall.items()},
            "dmiss_interval_samples": {k: len(v) for k, v in d_stall.items()},
            "imiss_interval": _mean(i_stall)}


def new_window() -> dict:
    return {"frame": None, "gameplay": False, "d_reads": 0, "d_writes": 0, "fb_stores": 0,
            "i_lines": 0, "d_misses": 0, "i_misses": 0, "d_line_reads": 0,
            "d_line_writes": 0, "i_line_reads": 0, "d_interval_cycles": 0,
            "i_interval_cycles": 0}


def convert(stream: Path, symbols: dict[str, tuple[int, int]], output: Path,
            pmon: dict[int, dict] | None = None) -> dict:
    """Write ``output/trace.bin.gz`` and ``output/meta.json`` from a stream.

    With the run's ``pmon`` frames, the clocks each miss costs the pipeline
    outside its measured interval (detection and restart, see
    :func:`stall_residuals`) are removed from the timeline too, by extending
    every recorded miss interval, so the replay schedules prefetches and
    buffered writes on gaps free of all recorded miss stalls.
    """
    pointer_addresses = {symbols[name][0]: name for name in POINTER_REGIONS if name in symbols}
    scan = scan_stream(stream, pointer_addresses)
    if "DG_ScreenBuffer" not in scan["pointers"] and scan["fb_source"] is not None:
        scan["pointers"]["DG_ScreenBuffer"] = scan["fb_source"]
    regions = doom_regions(symbols, scan["pointers"])
    screen = scan["pointers"].get("DG_ScreenBuffer")
    windows = scan["windows"]
    residual = {"d": 0.0, "i": 0.0}
    if pmon:
        gameplay = [i for i, w in enumerate(windows) if w.get("gameplay")
                    and w.get("frame") in pmon]
        residual = stall_residuals({"windows": windows}, pmon, gameplay)
    clock = StallClock([(a, b + residual["d"]) for a, b in scan["intervals"]["d"]]
                       + [(a, b + residual["i"]) for a, b in scan["intervals"]["i"]])
    state = {"index": 0, "copy_start": None, "copy_retired": 0, "retired": None}
    first_time = [None]

    def records():
        for kind, aux, cycle, address, pc, data, count in read_stream(stream):
            time = round(clock(cycle))
            if first_time[0] is None:
                first_time[0] = time
            # Full retired count from the 16-bit field. It is only valid on
            # retirement records (loads and stores); streams without it
            # (start count not matching) leave copy instructions unknown.
            if kind == K_START:
                state["retired"] = pc if (pc & 0xFFFF) == count else None
            elif state["retired"] is not None and kind in (K_LOAD, K_STORE):
                state["retired"] += (count - state["retired"]) & 0xFFFF
            if kind == K_LOAD or kind == K_STORE:
                # The frame copy phase starts with the first store to the
                # screen buffer's first byte (I_FinishUpdate's memcpy).
                if address < SDRAM_END:
                    if (kind == K_STORE and screen is not None and address == screen
                            and state["copy_start"] is None):
                        state["copy_start"] = time
                        state["copy_retired"] = state["retired"]
                    yield Record(time, address, pc, OP_WRITE if kind == K_STORE else OP_READ,
                                 bin(aux).count("1"))
            elif kind == K_ILINE:
                yield Record(time, address, 0, OP_FETCH, 16)
            elif kind == K_FRAME:
                window = windows[state["index"]]
                window["end_time"] = time
                window["copy_time"] = (time - state["copy_start"]
                                       if state["copy_start"] is not None else None)
                # Instructions from the copy's first store to the last
                # framebuffer store (the last memory retirement).
                window["copy_instructions"] = (
                    state["retired"] - state["copy_retired"] if state["copy_start"] is not None
                    and state["copy_retired"] is not None and state["retired"] is not None
                    else None)
                state["copy_start"] = None
                state["index"] += 1
                yield Record(time, address, 0, OP_MARKER, 0, aux & 0xFF)

    output.mkdir(parents=True, exist_ok=True)
    count = write_trace(output / "trace.bin.gz", records())
    previous_retired = windows[0].get("start_retired")
    previous_cycle = windows[0].get("start_cycle")
    previous_time = first_time[0]
    for window in windows:
        if "end_cycle" in window:
            if previous_retired is not None:
                window["instructions"] = window["end_retired"] - previous_retired
                window["cycles"] = window["end_cycle"] - previous_cycle
                window["stall_free_cycles"] = window["end_time"] - previous_time
            previous_retired, previous_cycle = window["end_retired"], window["end_cycle"]
            previous_time = window["end_time"]
    meta = {key: scan[key] for key in ("pointers", "latency", "latency_samples",
                                        "dmiss_interval", "dmiss_interval_samples",
                                        "imiss_interval")}
    meta.update(records=count, regions=regions, windows=windows, stall_residual=residual,
                residual_from_report=bool(pmon),
                stream=str(stream))
    (output / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


# ----------------------------------------------------------------------
# Configuration matrix and costing.

def kib(n: int) -> int:
    return n * 1024


BASE_I = {"size": kib(16), "ways": 2, "line": 16}
BASE_D = {"size": kib(16), "ways": 2, "line": 16}
PF1 = {"prefetch_degree": 1, "prefetch_buffer": 1}
PF2 = {"prefetch_degree": 1, "prefetch_buffer": 2}
NOALLOC4 = {"write_allocate": False, "write_buffer": 4}


def configurations() -> list[dict]:
    """The study matrix: name, I/D geometry, screen-buffer removal, complexity."""
    def c(name, d=None, i=None, screen=True, complexity="none", note=""):
        return {"name": name, "dcache": {**BASE_D, **(d or {})},
                "icache": {**BASE_I, **(i or {})}, "screen": screen,
                "complexity": complexity, "note": note}
    return [
        c("current: I16K/2w, D16K/2w, 16 B lines", complexity="none"),
        c("D next-line prefetch, 1-line buffer", PF1, complexity="medium"),
        c("D next-line prefetch, 2-line buffer", PF2, complexity="medium"),
        c("D next-line prefetch x2, 2-line buffer", {"prefetch_degree": 2, "prefetch_buffer": 2},
          complexity="medium"),
        c("D 32 B lines", {"line": 32}, complexity="low"),
        c("I+D 32 B lines", {"line": 32}, {"line": 32}, complexity="low"),
        c("D write-no-allocate, 2-entry write buffer",
          {"write_allocate": False, "write_buffer": 2}, complexity="medium"),
        c("D write-no-allocate, 4-entry write buffer", NOALLOC4, complexity="medium"),
        c("D write-no-allocate, 8-entry write buffer",
          {"write_allocate": False, "write_buffer": 8}, complexity="medium"),
        c("D 16K/4w", {"ways": 4, "replacement": "plru"}, complexity="low"),
        c("D 32K/2w", {"size": kib(32)}, complexity="low"),
        c("D 32K/4w", {"size": kib(32), "ways": 4, "replacement": "plru"}, complexity="low"),
        c("D 64K/2w", {"size": kib(64)}, complexity="low"),
        c("D 64K/4w", {"size": kib(64), "ways": 4, "replacement": "plru"}, complexity="low"),
        c("split I8K/2w, D24K/3w", {"size": kib(24), "ways": 3}, {"size": kib(8)},
          complexity="low"),
        c("split I8K/2w, D32K/4w", {"size": kib(32), "ways": 4, "replacement": "plru"},
          {"size": kib(8)}, complexity="low"),
        c("I32K/2w, D16K/2w", None, {"size": kib(32)}, complexity="low"),
        c("no screen-buffer traffic", screen=False, complexity="software",
          note="direct framebuffer rendering"),
        c("D 64K/4w, 32 B lines", {"size": kib(64), "ways": 4, "replacement": "plru",
                                   "line": 32}, complexity="low"),
        c("D 32K/4w + prefetch (2-line)", {"size": kib(32), "ways": 4, "replacement": "plru",
                                           **PF2}, complexity="medium"),
        c("D 64K/4w + prefetch (2-line)", {"size": kib(64), "ways": 4, "replacement": "plru",
                                           **PF2}, complexity="medium"),
        c("D 64K/4w + prefetch + no-allocate/4", {"size": kib(64), "ways": 4,
          "replacement": "plru", **PF2, **NOALLOC4}, complexity="high"),
        c("D 32K/4w + no screen buffer", {"size": kib(32), "ways": 4, "replacement": "plru"},
          screen=False, complexity="low+software"),
        c("D 64K/4w + prefetch (2-line) + no screen buffer",
          {"size": kib(64), "ways": 4, "replacement": "plru", **PF2}, screen=False,
          complexity="medium+software"),
        c("D 64K/4w, 32 B + no screen buffer", {"size": kib(64), "ways": 4,
          "replacement": "plru", "line": 32}, screen=False, complexity="low+software"),
        c("D prefetch (2-line) + no screen buffer", PF2, screen=False,
          complexity="medium+software"),
        c("D no-allocate/4 + no screen buffer", NOALLOC4, screen=False,
          complexity="medium+software"),
        c("D 32K/4w + prefetch (2-line) + no screen buffer",
          {"size": kib(32), "ways": 4, "replacement": "plru", **PF2}, screen=False,
          complexity="medium+software"),
        c("D 32K/4w + prefetch + no-allocate/4", {"size": kib(32), "ways": 4,
          "replacement": "plru", **PF2, **NOALLOC4}, complexity="high"),
        c("D 64K/4w + prefetch + no-allocate/4 + no screen buffer", {"size": kib(64),
          "ways": 4, "replacement": "plru", **PF2, **NOALLOC4}, screen=False,
          complexity="high+software"),
    ]


def memory_profiles(sdram_meta: dict, residual: dict | None = None) -> dict[str, dict]:
    """``current`` from the sdram run's measured latencies; burst from the MAS.

    ``current`` keeps the single-beat controller's per-16-byte line shape; it
    describes that controller only when the sdram run used it.

    Overheads are the measured sdram miss interval (miss event to refill
    response) less the measured line services inside it, so the model's
    current-configuration stall reproduces the measured stall per miss.
    """
    lat = sdram_meta["latency"]
    clean = sdram_meta["dmiss_interval"]["clean"]
    residual = residual or {"d": 0.0, "i": 0.0}
    dmiss_overhead = clean - lat["d_read"] + residual["d"]
    imiss_overhead = sdram_meta["imiss_interval"] - lat["i_read"] + residual["i"]
    current = {"read_base": lat["d_read"], "write_base": lat["d_write"], **CURRENT_PER_16B,
               "dmiss_overhead": dmiss_overhead, "imiss_overhead": imiss_overhead}
    burst = {**BURST, "dmiss_overhead": dmiss_overhead, "imiss_overhead": imiss_overhead}
    return {"current": current, "burst": burst}


def m9k_cost(config: dict) -> dict:
    d = cache_m9k(CacheConfig.from_dict(config["dcache"]))
    i = cache_m9k(CacheConfig.from_dict(config["icache"]), writable=False, packed_tags=True)
    return {"d": d["total"], "i": i["total"], "total": d["total"] + i["total"]}


def replay_one(job: tuple) -> dict:
    trace, config, regions, memory = job
    uncached = [] if config["screen"] else [
        (r["start"], r["end"]) for r in regions if r["name"] in SCREEN_REGIONS]
    system = System(CacheConfig.from_dict(config["dcache"]), MemoryConfig.from_dict(memory),
                    CacheConfig.from_dict(config["icache"]),
                    [Region.from_dict(r) for r in regions], uncached)
    windows = system.replay(read_trace(Path(trace)))
    return {"windows": [w.as_dict() for w in windows]}


def gameplay_windows(meta: dict, skip: int) -> list[int]:
    """Indices of complete gameplay-frame windows, skipping warm-up frames."""
    indices = [i for i, w in enumerate(meta["windows"]) if w.get("gameplay")
               and "instructions" in w]
    return indices[skip:]


def pmon_frames(report: Path) -> dict[int, dict]:
    """Frame index -> PMON events plus the harness cycle classes."""
    result = parse_report(report.read_text())
    return {interval["index"]: {**interval["events"],
                                **{f"class:{k}": v for k, v in interval.get("cycles", {}).items()}}
            for interval in result["pmon"]["intervals"] if "events" in interval}


def stall_residuals(meta: dict, pmon: dict[int, dict], indices: list[int]) -> dict:
    """Per-miss stall the harness charges beyond the measured miss interval.

    The interval runs from the miss event to the refill response; the
    pipeline also loses the clocks before the event and after the response
    (detection and restart). For D misses this residual is a property of the
    pipeline and is the same on both backends (2.0 clocks per miss on fast
    and sdram). For I misses it is not: fetch starvation is estimated as
    IFETCH_WAIT less two refill clocks per redirect, and on sdram that
    estimate falls below the measured intervals (about -1.65 clocks per
    miss before the clamp at zero, against +1.02 on fast). The study
    therefore takes both residuals from the fast run. They are removed from
    the stall-free base and added to the modeled overhead.

    A D-miss and an I-miss interval can overlap. The harness charges such a
    clock to one cycle class, but both intervals count it, so the residuals
    are understated by the overlap. That overlap is about 2.4 k clocks per
    gameplay frame (0.08% of cycles) and is left in.
    """
    d_extra = d_misses = i_extra = i_misses = 0
    for i in indices:
        window, events = meta["windows"][i], pmon.get(meta["windows"][i]["frame"])
        if not events:
            continue
        d_extra += events["class:dmiss_wait"] - window["d_interval_cycles"]
        d_misses += window["d_misses"]
        fetch_wait = max(0, events["IFETCH_WAIT"] - 2 * events["BRANCH_REDIRECT"])
        i_extra += fetch_wait - window["i_interval_cycles"]
        i_misses += window["i_misses"]
    return {"d": max(0.0, d_extra / d_misses) if d_misses else 0.0,
            "i": max(0.0, i_extra / i_misses) if i_misses else 0.0}


def summarize_config(config: dict, replays: dict[str, dict], meta: dict,
                     indices: list[int]) -> dict:
    """Per-frame means: misses, stalls and projected cycles/IPC per profile."""
    n = len(indices)
    first = next(iter(replays.values()))["windows"]
    def mean(key, windows=first):
        return sum(windows[i][key] for i in indices) / n
    instructions = sum(meta["windows"][i]["instructions"] for i in indices) / n
    base = mean("base_time")
    copy = [meta["windows"][i].get("copy_time") for i in indices]
    copy_instructions = [meta["windows"][i].get("copy_instructions") for i in indices]
    out = {"name": config["name"], "complexity": config["complexity"],
           "m9k": m9k_cost(config), "instructions": instructions,
           "read_misses": mean("read_misses"), "write_misses": mean("write_misses"),
           "writebacks": mean("writebacks"), "fetch_misses": mean("fetch_misses"),
           "reads": mean("reads"), "writes": mean("writes"),
           "prefetch_issued": mean("prefetch_issued"),
           "prefetch_useful": mean("prefetch_useful"),
           "write_buffer_enqueued": mean("write_buffer_enqueued"),
           "base_cycles": base, "profiles": {}}
    # Direct framebuffer rendering also removes the two copy loops: their
    # stall-free cycles and their retired instructions.
    if not config["screen"] and all(c is not None for c in copy + copy_instructions):
        out["copy_cycles"] = sum(copy) / n
        out["copy_instructions"] = sum(copy_instructions) / n
    regions: dict[str, dict] = {}
    for i in indices:
        for name, entry in first[i]["regions"].items():
            total = regions.setdefault(name, {"read_misses": 0, "write_misses": 0,
                                              "writebacks": 0})
            for key in total:
                total[key] += entry[key] / n
    out["regions"] = regions
    for profile, replay in replays.items():
        windows = replay["windows"]
        d_stall, i_stall = mean("d_stall", windows), mean("i_stall", windows)
        cycles = base + d_stall + i_stall
        entry = {"d_stall": d_stall, "i_stall": i_stall, "cycles": cycles,
                 "ipc": instructions / cycles, "fps": 25e6 / cycles}
        if "copy_cycles" in out:
            reduced = cycles - out["copy_cycles"]
            retired = instructions - out["copy_instructions"]
            entry.update(cycles_no_copy=reduced, ipc_no_copy=retired / reduced,
                         fps_no_copy=25e6 / reduced)
        out["profiles"][profile] = entry
    return out


def validate(meta: dict, replay: dict, pmon: dict[int, dict], indices: list[int],
             frames: list[int] | None = None) -> list[dict]:
    """Compare the model's current-configuration counts with harness PMON.

    ``frames`` names the PMON frame for each index when the PMON comes from
    another run whose frame numbering differs (same gameplay frames).
    """
    rows = []
    for k, i in enumerate(indices):
        frame = frames[k] if frames else meta["windows"][i]["frame"]
        events = pmon.get(frame)
        if events is None:
            continue
        model = replay["windows"][i]
        pairs = {"read_accesses": (model["reads"], events.get("DCACHE_READ_ACCESS")),
                 "write_accesses": (model["writes"], events.get("DCACHE_WRITE_ACCESS")),
                 "read_misses": (model["read_misses"], events.get("DCACHE_READ_MISS")),
                 "write_misses": (model["write_misses"], events.get("DCACHE_WRITE_MISS")),
                 "writebacks": (model["writebacks"], events.get("DCACHE_WRITEBACK")),
                 "icache_misses": (model["fetch_misses"], events.get("ICACHE_DEMAND_MISS"))}
        row = {"frame": frame}
        for key, (ours, theirs) in pairs.items():
            row[key] = {"model": ours, "pmon": theirs,
                        "error_percent": (round(100 * (ours - theirs) / theirs, 3)
                                          if theirs else None)}
        rows.append(row)
    return rows


def report_warning(name: str, meta: dict) -> str | None:
    """Warn when a trace was converted without ``--report``.

    Its timeline then still holds the per-miss detection and restart clocks,
    so the replay schedules prefetches and buffered writes on gaps that are
    too long, and the modeled overhead omits those clocks.
    """
    if meta.get("residual_from_report"):
        return None
    return (f"warning: the {name} trace was converted without --report; its timeline "
            "keeps the per-miss detection/restart clocks and the projections omit them")


def study(fast_dir: Path, sdram_dir: Path, fast_report: Path, sdram_report: Path,
          output: Path, skip: int, workers: int, only: list[str] | None = None) -> dict:
    meta = json.loads((fast_dir / "meta.json").read_text())
    sdram_meta = json.loads((sdram_dir / "meta.json").read_text())
    for name, data in (("fast", meta), ("sdram", sdram_meta)):
        warning = report_warning(name, data)
        if warning:
            print(warning, file=sys.stderr)
    indices = gameplay_windows(meta, skip)
    fast_pmon = pmon_frames(fast_report)
    residual = meta.get("stall_residual") or {"d": 0.0, "i": 0.0}
    profiles = memory_profiles(sdram_meta, residual)
    configs = configurations()
    if only:
        configs = [c for c in configs if any(o in c["name"] for o in only)]
    trace = str(fast_dir / "trace.bin.gz")
    jobs = [(trace, config, meta["regions"], profiles[p]) for config in configs
            for p in profiles]
    # Self-check: cost the current configuration with the fast backend's own
    # measured latencies; it must reproduce the fast run's cycles per frame.
    fast_profile = memory_profiles(meta, residual)["current"]
    fast_profile.update(read_per_16b=0.0, write_per_16b=0.0)
    jobs.append((trace, configurations()[0], meta["regions"], fast_profile))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(replay_one, jobs))
    fast_check = summarize_config(configurations()[0], {"fast": results.pop()}, meta,
                                  indices)["profiles"]["fast"]
    rows = []
    for k, config in enumerate(configs):
        replays = {p: results[k * len(profiles) + j] for j, p in enumerate(profiles)}
        rows.append(summarize_config(config, replays, meta, indices))
        if k == 0:
            validation = validate(meta, replays["current"], fast_pmon, indices)
            current_replay = replays["current"]
    sdram_pmon = pmon_frames(sdram_report)
    sdram_indices = gameplay_windows(sdram_meta, skip)
    measured_sdram = {
        "cycles": sum(sdram_meta["windows"][i]["cycles"] for i in sdram_indices)
        / max(1, len(sdram_indices)),
        "instructions": sum(sdram_meta["windows"][i]["instructions"] for i in sdram_indices)
        / max(1, len(sdram_indices))}
    measured_fast = {
        "cycles": sum(meta["windows"][i]["cycles"] for i in indices) / len(indices),
        "instructions": sum(meta["windows"][i]["instructions"] for i in indices) / len(indices)}
    result = {"profiles": profiles, "stall_residual": residual,
              "sdram_latency": sdram_meta["latency"],
              "sdram_dmiss_interval": sdram_meta["dmiss_interval"],
              "sdram_imiss_interval": sdram_meta["imiss_interval"], "frames": [meta["windows"][i]["frame"] for i in indices],
              "validation_fast": validation,
              "validation_sdram_counts": validate(
                  meta, current_replay, sdram_pmon, indices,
                  [sdram_meta["windows"][i]["frame"] for i in sdram_indices]),
              "measured_fast": measured_fast, "projected_fast_current": fast_check, "measured_sdram": measured_sdram,
              "regions": meta["regions"], "pointers": meta["pointers"], "configs": rows}
    output.mkdir(parents=True, exist_ok=True)
    (output / "study.json").write_text(json.dumps(result, indent=2) + "\n")
    (output / "study.md").write_text(markdown(result))
    return result


def frame_figures(row: dict, profile: str) -> tuple[float, float]:
    """(cycles per frame, IPC) of the program the configuration runs.

    Direct framebuffer rendering ("no screen buffer") runs a program without
    the two copy loops, so its figures use the reduced cycles and the
    reduced retired-instruction count.
    """
    entry = row["profiles"][profile]
    if "cycles_no_copy" in entry:
        return entry["cycles_no_copy"], entry["ipc_no_copy"]
    return entry["cycles"], entry["ipc"]


def markdown(result: dict) -> str:
    """Ranked table (by burst-controller cycles per frame) for the roadmap."""
    rows = sorted(result["configs"], key=lambda r: frame_figures(r, "burst")[0])
    base = result["configs"][0]
    lines = ["| Rank | Configuration | Cycles/frame, burst SDRAM | FPS, burst | IPC, burst | "
             "IPC, single-beat SDRAM | D-miss stall, burst | D misses/frame: read / write / "
             "writeback | I+D M9K | Complexity |",
             "| ---: | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- |"]
    for rank, r in enumerate(rows, 1):
        cycles, ipc = frame_figures(r, "burst")
        _, ipc_cur = frame_figures(r, "current")
        bur = r["profiles"]["burst"]
        name = r["name"] + (" \\*" if "cycles_no_copy" in bur else "")
        lines.append(
            f"| {rank} | {name} | {cycles / 1e6:.2f} M | {25e6 / cycles:.2f} | {ipc:.3f} | "
            f"{ipc_cur:.3f} | {100 * bur['d_stall'] / cycles:.1f}% | "
            f"{r['read_misses'] / 1e3:.1f}k / {r['write_misses'] / 1e3:.1f}k / "
            f"{r['writebacks'] / 1e3:.1f}k | {r['m9k']['total']} | {r['complexity']} |")
    lines.append("")
    copy = next((r for r in result["configs"] if "copy_instructions" in r), None)
    if copy:
        lines.append(f"\\* Direct framebuffer rendering: the program also drops the two copy "
                     f"loops, {copy['copy_instructions'] / 1e3:.0f} k instructions and "
                     f"{copy['copy_cycles'] / 1e6:.2f} M stall-free cycles per frame; its "
                     f"IPC counts only the instructions that remain.")
        lines.append("")
    lines.append(f"Baseline instructions per frame: {base['instructions'] / 1e6:.3f} M; "
                 f"stall-free cycles per frame: {base['base_cycles'] / 1e6:.3f} M.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_convert = sub.add_parser("convert", help="harness stream -> generic trace + metadata")
    p_convert.add_argument("--stream", type=Path, required=True)
    p_convert.add_argument("--elf", type=Path, default=REPO_ROOT / "workdir/software/n2d_doom/n2d_doom.elf")
    p_convert.add_argument("--output", type=Path, required=True)
    p_convert.add_argument("--report", type=Path, default=None,
                           help="the run's report.txt: also remove per-miss detection/restart "
                                "clocks from the timeline")
    p_study = sub.add_parser("study", help="replay the configuration matrix")
    p_study.add_argument("--fast", type=Path, required=True, help="converted fast-backend directory")
    p_study.add_argument("--sdram", type=Path, required=True, help="converted sdram-backend directory")
    p_study.add_argument("--fast-report", type=Path, required=True)
    p_study.add_argument("--sdram-report", type=Path, required=True)
    p_study.add_argument("--output", type=Path, required=True)
    p_study.add_argument("--skip-frames", type=int, default=1,
                         help="leading gameplay frames used only to warm the caches")
    p_study.add_argument("--workers", type=int, default=2)
    p_study.add_argument("--only", nargs="*", default=None,
                         help="replay only configurations whose name contains one of these")
    sub.add_parser("list", help="print the configuration matrix with M9K costs")
    args = parser.parse_args(argv)
    if args.command == "convert":
        meta = convert(args.stream, elf_symbols(args.elf), args.output,
                       pmon_frames(args.report) if args.report else None)
        print(json.dumps({k: meta[k] for k in ("records", "pointers", "latency", "stall_residual",
                                                "dmiss_interval", "imiss_interval")}, indent=2))
    elif args.command == "study":
        result = study(args.fast, args.sdram, args.fast_report, args.sdram_report,
                       args.output, args.skip_frames, args.workers, args.only)
        print(markdown(result))
    else:
        for config in configurations():
            print(f"{m9k_cost(config)['total']:4d} M9K  {config['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
