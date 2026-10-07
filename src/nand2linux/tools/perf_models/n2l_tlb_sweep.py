#!/usr/bin/env python3
"""Offline I/D-TLB what-if sweep over the n2l perf trace (#316).

Replays the page-reference stream that a `--trace-events` run writes to
events.bin (records tlb_ref, tlb_fill, tlb_flush; wiki/src/nand2linux/perf/
HAS.md "Trace record schema") through model TLBs of other sizes, replacement
policies and flush rules, and turns each configuration's miss count into a
first-order CPI estimate.

Model (one per side, I and D):
- A reference is a counted lookup of a page that differs from that side's
  previous recorded page; repeated lookups of the most recent page cannot
  change an LRU or round-robin TLB, so the stream is exact for both.
- An entry covers a 4 KiB page, or a 4 MiB region when the trace ever showed
  that region mapped by a megapage leaf (a hit or a fill with megapage set).
- `rr` is the RTL policy (n2l_tlb: the lowest invalid entry, else a pointer
  that advances only on a round-robin fill); `lru` evicts the least recently
  referenced entry.
- `full` flushes are the RTL's (every sfence.vma and every satp access drops
  both TLBs). `selective` follows the privileged spec instead: satp accesses
  do not flush; sfence.vma with rs1 != x0 drops only that page's entries;
  with rs2 != x0 only non-global entries (G from the fill records).
- `as_run` keeps the run's own leaf sizes. `kernel_mega` models a kernel
  whose linear map (PAGE_OFFSET 0xC0000000 over the 64 MiB of RAM, which
  holds the kernel image) uses 4 MiB megapage leaves. Linux 6.12 maps it with
  4 KiB pages on rv32 whatever CONFIG_STRICT_KERNEL_RWX says (riscv
  best_map_size() returns PMD_SIZE only for 64-bit), so it would need a
  kernel patch, which the owner rejected (#316: stock Linux only; #322
  closed). The rows remain as the bound of what kernel megapages would give.
The estimate is delta-misses x the measured charged XLATE cycles per fill of
the same run (I: XLATE_ITLB; D: DWALK + REPLAY + HELD). It is first order: it
assumes every avoided walk saves the average walk's charged cycles and that
nothing else changes (no second-order effect on caches or overlap).

Usage: n2l_tlb_sweep.py RUN_DIR [--json OUT]   (RUN_DIR: a Fast run with
--trace-events; its jobs/*/test/events.bin and summary.json)
"""
from __future__ import annotations

import argparse
from collections import OrderedDict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.nand2linux.tools.n2l_perf_trace import decode  # noqa: E402

WARMUP_PHASE = 15
SIDES = ('i', 'd')
FORMS = ('sfence_all', 'sfence_addr', 'sfence_asid', 'sfence_addr_asid', 'satp_write', 'satp_read')
DEFAULT_ENTRIES = (8, 16, 32, 64)
POLICIES = ('rr', 'lru')
FLUSHES = ('full', 'selective')
MAPPINGS = ('as_run', 'kernel_mega')
# Kernel linear map of the pinned image (Sv32 PAGE_OFFSET, 64 MiB of RAM)
KERNEL_LINEAR_VPNS = (0xC0000000 >> 12, (0xC0000000 + (64 << 20)) >> 12)
PAGE_SHIFT = 12
VPN0_BITS = 10


def tlb_records(records):
    """Translation records of one events.bin, in order, as plain tuples:
    ('ref', side, vpn, phase, hit, mega), ('fill', side, vpn, phase, mega, global),
    ('flush', form, rs1, rs2, phase)."""
    out = []
    for r in records:
        kind = r['type']
        if kind == 'tlb_ref':
            out.append(('ref', SIDES[r['id'] & 1], r['address'] >> PAGE_SHIFT, r['phase'],
                        bool(r['id'] & 2), bool(r['id'] & 4)))
        elif kind == 'tlb_fill':
            out.append(('fill', SIDES[r['id'] & 1], r['address'] >> PAGE_SHIFT, r['phase'],
                        bool(r['id'] & 2), bool(r['id'] & 4)))
        elif kind == 'tlb_flush':
            out.append(('flush', FORMS[r['id']], r['address'], r['aux'], r['phase']))
    return out


def mapping_facts(stream):
    """Megapage regions (VPN[1]) and global pages/regions seen anywhere in the stream."""
    mega, glob = set(), set()
    for rec in stream:
        if rec[0] == 'ref' and rec[4] and rec[5]:
            mega.add(rec[2] >> VPN0_BITS)
        elif rec[0] == 'fill':
            if rec[4]:
                mega.add(rec[2] >> VPN0_BITS)
            if rec[5]:
                glob.add(('M', rec[2] >> VPN0_BITS) if rec[4] else ('P', rec[2]))
    return mega, glob


class ModelTlb:
    """One side's model TLB."""

    def __init__(self, entries, policy):
        self.size = entries
        self.policy = policy
        self.lru = OrderedDict()            # key -> None, least recent first
        self.slots = [None] * entries       # round robin
        self.where = {}
        self.pointer = 0

    def lookup(self, key):
        """True on a hit; a miss fills (the walk is assumed to succeed)."""
        if self.policy == 'lru':
            if key in self.lru:
                self.lru.move_to_end(key)
                return True
            if len(self.lru) >= self.size:
                self.lru.popitem(last=False)
            self.lru[key] = None
            return False
        if key in self.where:
            return True
        try:
            slot = self.slots.index(None)
        except ValueError:
            slot = self.pointer
            self.pointer = (self.pointer + 1) % self.size
            del self.where[self.slots[slot]]
        self.slots[slot] = key
        self.where[key] = slot
        return False

    def keys(self):
        return list(self.lru) if self.policy == 'lru' else list(self.where)

    def drop(self, key):
        if self.policy == 'lru':
            self.lru.pop(key, None)
        elif key in self.where:
            self.slots[self.where.pop(key)] = None

    def clear(self):
        for key in self.keys():
            self.drop(key)


def page_key(vpn, mega, kernel_mega=False):
    if kernel_mega and KERNEL_LINEAR_VPNS[0] <= vpn < KERNEL_LINEAR_VPNS[1]:
        return ('M', vpn >> VPN0_BITS)
    return ('M', vpn >> VPN0_BITS) if (vpn >> VPN0_BITS) in mega else ('P', vpn)


def flush(tlbs, form, rs1, rs2, rule, glob):
    if rule == 'full':
        for tlb in tlbs.values():
            tlb.clear()
        return
    if form.startswith('satp'):
        return
    addr_page = rs1 >> PAGE_SHIFT
    for tlb in tlbs.values():
        for key in tlb.keys():
            if form in ('sfence_addr', 'sfence_addr_asid'):
                covers = key == ('P', addr_page) or key == ('M', addr_page >> VPN0_BITS)
                if not covers:
                    continue
            if form in ('sfence_asid', 'sfence_addr_asid') and key in glob:
                continue
            tlb.drop(key)


def replay(streams, entries, policy, rule, mapping='as_run'):
    """Misses per side and phase of one configuration over several job streams
    (each job restarts from an empty TLB, like a restored snapshot window)."""
    misses = {side: {} for side in SIDES}
    for stream in streams:
        mega, glob = mapping_facts(stream)
        tlbs = {side: ModelTlb(entries, policy) for side in SIDES}
        for rec in stream:
            if rec[0] == 'ref':
                _, side, vpn, phase = rec[:4]
                if not tlbs[side].lookup(page_key(vpn, mega, mapping == 'kernel_mega')):
                    misses[side][phase] = misses[side].get(phase, 0) + 1
            elif rec[0] == 'flush':
                flush(tlbs, rec[1], rec[2], rec[3], rule, glob)
    return misses


def real_fills(streams):
    fills = {side: {} for side in SIDES}
    for stream in streams:
        for rec in stream:
            if rec[0] == 'fill':
                fills[rec[1]][rec[3]] = fills[rec[1]].get(rec[3], 0) + 1
    return fills


def measured(table):
    return sum(v for phase, v in table.items() if phase != WARMUP_PHASE)


def sweep(streams, costs, instret, cpi, entries=DEFAULT_ENTRIES, policies=POLICIES, flushes=FLUSHES,
          mappings=MAPPINGS):
    """costs: {'i': cycles per fill, 'd': ...}; instret, cpi: the measured
    (non-warmup) totals of the same run. Rows are relative to the RTL
    configuration (8 entries, rr, full) as modeled, so the model's own error
    on the RTL configuration cancels."""
    rows = []
    reference = None
    for mapping in mappings:
        for flush_rule in flushes:
            for policy in policies:
                for size in entries:
                    row = replay_row(streams, size, policy, flush_rule, mapping)
                    if (size, policy, flush_rule, mapping) == (8, 'rr', 'full', 'as_run'):
                        reference = row
                    rows.append(row)
    if reference is None:
        reference = replay_row(streams, 8, 'rr', 'full')
    for row in rows:
        delta = sum((row['misses'][s] - reference['misses'][s]) * costs[s] for s in SIDES)
        row['mpki'] = {s: 1000 * row['misses'][s] / instret for s in SIDES}
        row['delta_cpi'] = delta / instret
        row['ipc_gain'] = cpi / (cpi + row['delta_cpi']) - 1
    return {'reference': reference, 'rows': rows}


def replay_row(streams, size, policy, rule, mapping='as_run'):
    misses = replay(streams, size, policy, rule, mapping)
    return {'entries': size, 'policy': policy, 'flush': rule, 'mapping': mapping,
            'misses': {side: measured(misses[side]) for side in SIDES}}


def load_run(run_dir):
    run_dir = Path(run_dir)
    summary = json.loads((run_dir / 'summary.json').read_text())
    streams = []
    for events in sorted(run_dir.glob('jobs/*/test/events.bin')):
        streams.append(tlb_records(decode(events.read_bytes())))
    if not streams:
        raise SystemExit(f'no events.bin under {run_dir}/jobs/*/test (run with --trace-events)')
    total = summary['total']
    costs = total['translation_causes']['cycles_per_fill']
    return streams, costs, total['instret'], total['cpi'], total


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('run', help='Fast run directory with --trace-events')
    parser.add_argument('--json', help='write the sweep table here')
    args = parser.parse_args(argv)
    streams, costs, instret, cpi, total = load_run(args.run)
    result = sweep(streams, costs, instret, cpi)
    fills = real_fills(streams)
    result['validation'] = {
        'real_fills': {s: measured(fills[s]) for s in SIDES},
        'model_rtl_misses': result['reference']['misses'],
        'counter_fills': {s: total['translation_causes']['misses'][s]['total'] for s in SIDES},
    }
    result['costs'] = costs
    result['instret'] = instret
    result['cpi'] = cpi
    print(f"validation (8 rr full): model misses {result['reference']['misses']} vs trace fills "
          f"{result['validation']['real_fills']} vs counters {result['validation']['counter_fills']}")
    print(f"cycles per fill I {costs['i']:.2f} D {costs['d']:.2f}; instret {instret}; CPI {cpi:.4f}")
    print(f"{'mapping':11} {'flush':9} {'policy':6} {'N':>3} {'I mpki':>8} {'D mpki':>8} {'dCPI':>8} {'IPC':>7}")
    for row in result['rows']:
        print(f"{row['mapping']:11} {row['flush']:9} {row['policy']:6} {row['entries']:>3} {row['mpki']['i']:8.3f} "
              f"{row['mpki']['d']:8.3f} {row['delta_cpi']:8.4f} {100 * row['ipc_gain']:6.2f}%")
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2) + '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
