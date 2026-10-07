#!/usr/bin/env python3
"""Frozen-timing opportunity model for #354, not an execution simulator.

The input is the optional read-only VPI probe's 12-u32 records. Original
FE bubble origins are propagated through the unmodified CPI tracker by the
probe; only actually charged FE_ADMIT/FE_L1 cycles are scored. Capacity
replay uses observed insertions and consumes. Fetch-ahead bounds assume a
known baseline L1-hit line can be requested early without displacing useful
work; extra traffic, exposed backend hazards and retiming are not modeled.
"""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
import json
from pathlib import Path
import struct

RECORD = struct.Struct('<12I')
CONSUME, DEMAND, PREFETCH, INSERT, INVALIDATE, REDIRECT = (1 << i for i in range(6))
TAKEN, XLATE, BUFFER_HIT, CACHE_READY, WORD_READY, BIRTH, PC_CHANGE = (
    1 << i for i in range(6, 13))
LAST_CONSUMED, LAST_LOOKUP, FILL = 1 << 13, 1 << 14, 1 << 16
FETCH_INVALID = 1 << 18


class Buffer:
    """Consumption LRU, cold insertion, previous lookup protected."""
    def __init__(self, depth):
        if depth < 1:
            raise ValueError('buffer depth must be positive')
        self.depth = depth
        self.order = []  # MRU first

    def insert(self, line, protected=None):
        if line in self.order:
            return
        if len(self.order) == self.depth:
            victim = next((x for x in reversed(self.order) if x != protected), None)
            if victim is None:
                return
            self.order.remove(victim)
        self.order.append(line)

    def touch(self, line):
        if line in self.order:
            self.order.remove(line)
            self.order.insert(0, line)

    def clear(self):
        self.order = []


def read_records(path):
    data = Path(path).read_bytes()
    if len(data) % RECORD.size:
        raise ValueError('truncated fetch probe record')
    return list(RECORD.iter_unpack(data))


def evaluate(rows, depth=4, ahead=False, target=False, target_register=1, wide=False, prefetch_lines=None, pair_prefetch=False, target_preview=False, opcodes=None):
    """Return disjoint covered charged cycles, with optimistic hit-only ahead.

    Admission is already II1; scalar delivery already uses the full 128-bit
    line. b adds retained capacity and two-line sequential lookahead; c is
    registered same-page BTB-target lookahead. Optional d pairs two independent
    16-byte lookups in parallel, keeping two-cycle latency and line geometry.
    It needs a second lookup/read resource; this model assumes it is available.
    """
    prefetch_lines = prefetch_lines or {}
    if target_register not in (0,1):raise ValueError('target register must be 0 or 1')
    preview = preview_targets(rows, opcodes or {}, target_register) if target_preview else {}
    hits=defaultdict(list)
    for cycle,phase,flags,line,word,pc,btb,insert,birth,charge,tag,last in rows:
        if flags&INSERT and not flags&FILL:hits[insert].append(cycle)
    base=Buffer(4);buf=Buffer(depth)
    births={}
    offers = {name: {} for name in ('sequential_ahead', 'target_ahead', 'wide_delivery', 'preview_target')}
    counts=Counter();saved=Counter();causes=Counter()
    last_pc=None;last_issue=None
    for cycle,phase,flags,line,word,pc,btb,insert,birth,charge,tag,last in rows:
        scored=phase not in (0,15)
        if flags&INVALIDATE:
            base.clear();buf.clear()
            for pending in offers.values():pending.clear()
        for candidate, ready in preview.get(cycle, []):
            offers['preview_target'] = {k:v for k,v in offers['preview_target'].items() if k == candidate}
            old = offers['preview_target'].get(candidate)
            offers['preview_target'][candidate] = min(old, ready) if old is not None else ready
        if scored and flags&(BIRTH|CONSUME):
            counts['buffer_comparisons']+=1
            if (line in base.order)!=bool(flags&BUFFER_HIT):counts['buffer_mismatches']+=1
        if birth:
            # Earlier branches and redirects change the line before its first
            # word is consumed; a sequential next line is classified separately.
            context='sequential' if last_pc is not None and pc==last_pc+4 else 'transfer_or_refetch'
            resident=line in buf.order
            mechanisms=set()
            if resident:mechanisms.add('capacity')
            # Only a near-future *observed cache hit* establishes hit eligibility.
            # A baseline miss is never optimistically turned into a cache hit.
            h=hits.get(line,[]);k=bisect_left(h,cycle)
            hit=k<len(h) and h[k]<=cycle+3
            if hit:
                for name, pending in offers.items():
                    if line in pending and pending[line] <= cycle:mechanisms.add(name)
            births[birth]=(mechanisms,context,word)
        if charge and scored:
            if charge not in births:raise ValueError('charged bubble has no recorded origin')
            cls,sub=tag>>8,tag&255
            if cls not in (3,6):raise ValueError('non-FE bubble marked charged')
            mechanisms,context,offset=births[charge]
            counts[(phase,cls,sub)]+=1
            causes[(phase,cls,context,offset)]+=1
            if mechanisms:saved[(phase,cls)]+=1
        # Requests are offered after scoring this cycle, so even combinational
        # target lookahead cannot manufacture same-cycle source availability.
        if flags&CONSUME:
            offers['target_ahead'].pop(line, None)
            offers['preview_target'].pop(line, None)
            offers['wide_delivery'].pop(line, None)
        if ahead and flags&(DEMAND|CONSUME) and flags&XLATE and not flags&FETCH_INVALID:
            offers['sequential_ahead'] = {k:v for k,v in offers['sequential_ahead'].items() if k in (line+1,line+2)}
            for j in (1,2):
                candidate=line+j
                if candidate>>8 != line>>8:break
                # A registered request, two-cycle lookup; second speculative
                # request waits for the one speculative owner's hit release.
                ready=cycle+3+2*(j-1)
                old=offers['sequential_ahead'].get(candidate)
                if old is None or ready<old:offers['sequential_ahead'][candidate]=ready
        if (target and flags&(PC_CHANGE|DEMAND|CONSUME) and flags&TAKEN
                and flags&XLATE and not flags&FETCH_INVALID):
            target_pc=btb<<2
            if target_pc>>12==pc>>12:
                candidate=(line&~255)|((target_pc>>4)&255)
                offers['target_ahead'] = {k:v for k,v in offers['target_ahead'].items() if k==candidate}
                ready=cycle+target_register+2
                old=offers['target_ahead'].get(candidate)
                if old is None or ready<old:offers['target_ahead'][candidate]=ready
        pair_line = None
        if wide and flags&DEMAND and flags&XLATE and not flags&FETCH_INVALID:
            pair_line = line
        elif wide and pair_prefetch and flags&PREFETCH:
            pair_line = prefetch_lines.get(cycle)
        if pair_line is not None:
            candidate = pair_line + 1
            if candidate >> 8 == pair_line >> 8:
                # Parallel paired lookup, not a shortened first-line lookup.
                ready = cycle + 2
                old = offers['wide_delivery'].get(candidate)
                offers['wide_delivery'] = {candidate: min(old, ready) if old is not None else ready}
        if flags&DEMAND or flags&PREFETCH:
            if scored:
                counts['issues']+=1
                if last_issue is not None and cycle==last_issue+1:counts['adjacent_issues']+=1
            last_issue=cycle
        # Exact observed insertion precedes the delayed previous-fetch touch.
        if flags&INSERT and not flags&INVALIDATE:
            protected=last if flags&LAST_LOOKUP else None
            base.insert(insert,protected);buf.insert(insert,protected)
        if flags&LAST_CONSUMED and not flags&INVALIDATE:
            base.touch(last);buf.touch(last)
        if flags&CONSUME:
            last_pc=pc
    return dict(charged={str(k):v for k,v in counts.items()},
                saved={str(k):v for k,v in saved.items()},
                causes={str(k):v for k,v in causes.items()})


def preview_targets(rows, opcodes, register):
    """Oracle timing bound for four BTB word-bank reads at line entry.

    Uses the first *later observed* taken prediction in a line visit as if
    its BTB state were present at entry. Direct branches/JAL only: no future
    RAS or indirect-target state is assumed. This is intentionally not an
    early-prediction-state calibration and must not be called a net forecast.
    """
    events = defaultdict(list)
    entry = None
    last_pc = last_line = None
    selected = False
    for cycle, phase, flags, line, word, pc, btb, insert, birth, charge, tag, last in rows:
        if flags & (REDIRECT | INVALIDATE):
            entry = None
            last_pc = last_line = None
            continue
        if not (flags & XLATE) or flags & FETCH_INVALID:
            continue
        if not flags & (PC_CHANGE | DEMAND | CONSUME):
            continue
        if entry is None or line != last_line or (pc != last_pc and pc != last_pc + 4):
            entry = cycle
            selected = False
        last_pc, last_line = pc, line
        if flags & TAKEN and not selected:
            selected = True
            if opcodes.get(pc, 0) & 0x7f not in (0x63, 0x6f):
                continue
            target_pc = btb << 2
            if target_pc >> 12 == pc >> 12:
                events[entry].append(((line & ~255) | ((target_pc >> 4) & 255), entry + register + 2))
    return events


def retired_opcodes(path):
    data = Path(path).read_bytes()
    if len(data) % 20:
        raise ValueError('truncated native retire record')
    return {pc: instruction for cycle, pc, instruction, flags, address
            in struct.iter_unpack('<5I', data)}


def prefetch_lookup_lines(path):
    data = Path(path).read_bytes()
    if len(data) % 16:
        raise ValueError('truncated native event record')
    return {cycle: address >> 4
            for cycle, header, address, aux in struct.iter_unpack('<4I', data)
            if header >> 24 == 5}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace')
    parser.add_argument('--depth', type=int, default=4)
    parser.add_argument('--ahead', action='store_true')
    parser.add_argument('--target', action='store_true')
    parser.add_argument('--wide', action='store_true', help='paired 32-byte delivery from two parallel 16-byte lookups')
    parser.add_argument('--events', help='native baseline events.bin, needed for the optional prefetch-pair sensitivity')
    parser.add_argument('--target-preview', action='store_true', help='oracle four-word BTB timing bound, requiring --retire; not an early-state or net forecast')
    parser.add_argument('--retire', help='native baseline retire.bin for direct-branch preview classification')
    parser.add_argument('--pair-prefetch', action='store_true', help='also pair original speculative prefetch lookups; reserves the one partner slot at issue')
    parser.add_argument('--target-register', type=int, choices=(0, 1), default=1)
    args = parser.parse_args()
    if args.target_preview and not args.retire:
        parser.error('--target-preview requires --retire')
    result = evaluate(read_records(args.trace), args.depth, args.ahead,
                      args.target, args.target_register, args.wide,
                      prefetch_lookup_lines(args.events) if args.events else None,
                      args.pair_prefetch, args.target_preview,
                      retired_opcodes(args.retire) if args.retire else None)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
