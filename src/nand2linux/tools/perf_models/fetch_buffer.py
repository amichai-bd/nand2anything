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


def evaluate(rows, depth=4, ahead=False, target=False, target_register=1):
    """Return disjoint covered charged cycles, with optimistic hit-only ahead.

    a and d have no independent mechanism: admission is already II1 and a
    cache lookup already delivers all four words of its 128-bit line. b is
    configurable retained capacity and two-line sequential lookahead; c is same-page
    BTB-target lookahead, registered by default. Latency remains two cycles.
    """
    if target_register not in (0,1):raise ValueError('target register must be 0 or 1')
    hits=defaultdict(list)
    for cycle,phase,flags,line,word,pc,btb,insert,birth,charge,tag,last in rows:
        if flags&INSERT and not flags&FILL:hits[insert].append(cycle)
    base=Buffer(4);buf=Buffer(depth)
    births={}
    offers={} # line -> earliest retained (ready cycle, mechanism)
    counts=Counter();saved=Counter();causes=Counter()
    last_pc=None;last_issue=None
    for cycle,phase,flags,line,word,pc,btb,insert,birth,charge,tag,last in rows:
        scored=phase not in (0,15)
        if flags&INVALIDATE:
            base.clear();buf.clear();offers.clear()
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
            offer=offers.get(line)
            if hit and offer and offer[0]<=cycle:mechanisms.add(offer[1])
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
            offers={k:v for k,v in offers.items() if not (k==line and v[1]=='target_ahead')}
        if ahead and flags&(DEMAND|CONSUME) and flags&XLATE:
            offers={k:v for k,v in offers.items() if v[1]!='sequential_ahead' or k in (line+1,line+2)}
            for j in (1,2):
                candidate=line+j
                if candidate>>8 != line>>8:break
                # A registered request, two-cycle lookup; second speculative
                # request waits for the one speculative owner's hit release.
                ready=cycle+3+2*(j-1)
                old=offers.get(candidate)
                if old is None or ready<old[0]:offers[candidate]=(ready,'sequential_ahead')
        if target and flags&(PC_CHANGE|DEMAND|CONSUME) and flags&TAKEN and flags&XLATE:
            target_pc=btb<<2
            if target_pc>>12==pc>>12:
                candidate=(line&~255)|((target_pc>>4)&255)
                offers={k:v for k,v in offers.items() if v[1]!='target_ahead' or k==candidate}
                ready=cycle+target_register+2
                old=offers.get(candidate)
                if old is None or ready<old[0]:offers[candidate]=(ready,'target_ahead')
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace')
    parser.add_argument('--depth', type=int, default=4)
    parser.add_argument('--ahead', action='store_true')
    parser.add_argument('--target', action='store_true')
    parser.add_argument('--target-register', type=int, choices=(0, 1), default=1)
    args = parser.parse_args()
    result = evaluate(read_records(args.trace), args.depth, args.ahead,
                      args.target, args.target_register)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
