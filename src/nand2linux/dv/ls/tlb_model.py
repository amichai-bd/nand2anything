"""Reference model of one n2l_tlb (platform/MAS.md "TLB invalidation").

Cycle-exact: `lookup` answers from the state before the edge (a request
cycle answers a miss), `step` applies the edge. Fill: the lowest overlapping
entry is replaced in place and every other overlapping entry dropped, else
the lowest invalid entry, else the round-robin victim (the pointer advances
only then); a request in the fill cycle wins and the fill is lost. ASIDLEN =
0: a request selects entries by address (the lookup predicate) and by G only.
"""
import re
from dataclasses import dataclass
from pathlib import Path

VPN0_BITS = 10
# The RTL's entry count, read from its single owner
ENTRIES = int(re.search(r'parameter int TLB_ENTRIES = (\d+);',
                        (Path(__file__).resolve().parents[2] / 'rtl/core/n2l_pkg.sv').read_text()).group(1))
G_BIT = 5


@dataclass(frozen=True)
class Entry:
    vpn: int
    ppn: int
    megapage: bool
    flags: int

    @property
    def is_global(self):
        return bool(self.flags >> G_BIT & 1)


@dataclass(frozen=True)
class Inval:
    by_addr: bool
    nonglobal_only: bool
    vpn: int = 0


def covers(entry, vpn):
    """The lookup predicate: VPN[1] equal, VPN[0] equal unless a megapage."""
    if entry.vpn >> VPN0_BITS != vpn >> VPN0_BITS:
        return False
    return entry.megapage or entry.vpn == vpn


def overlaps(entry, fill):
    if entry.vpn >> VPN0_BITS != fill.vpn >> VPN0_BITS:
        return False
    return entry.megapage or fill.megapage or entry.vpn == fill.vpn


def selects(inval, entry, address_match=True, global_filter=True):
    """Whether `inval` drops `entry`. The keyword switches model the two
    mutations the DV must reject (ignore the address / the G filter)."""
    if inval.by_addr and address_match and not covers(entry, inval.vpn):
        return False
    if inval.nonglobal_only and global_filter and entry.is_global:
        return False
    return True


class TlbModel:
    def __init__(self, entries=ENTRIES, **mutation):
        self.n = entries
        self.mutation = mutation
        self.reset()

    def reset(self):
        self.slots = [None] * self.n
        self.rr = 0

    def lookup(self, vpn, inval=None):
        """(match, ppn, megapage, flags) of the cycle, before its edge."""
        hits = [e for e in self.slots if e is not None and covers(e, vpn)]
        assert len(hits) <= 1, hits
        if not hits or inval is not None:
            return (False, None, None, None)
        e = hits[0]
        low = vpn & ((1 << VPN0_BITS) - 1) if e.megapage else e.ppn & ((1 << VPN0_BITS) - 1)
        ppn = (e.ppn >> VPN0_BITS) << VPN0_BITS | low
        return (True, ppn, e.megapage, e.flags)

    def step(self, inval=None, fill=None):
        if inval is not None:
            self.slots = [None if e is not None and selects(inval, e, **self.mutation) else e
                          for e in self.slots]
            return
        if fill is None:
            return
        over = [i for i, e in enumerate(self.slots) if e is not None and overlaps(e, fill)]
        if over:
            victim, rr = over[0], False
        elif None in self.slots:
            victim, rr = self.slots.index(None), False
        else:
            victim, rr = self.rr, True
        for i in over[1:]:
            self.slots[i] = None
        self.slots[victim] = fill
        if rr:
            self.rr = (self.rr + 1) % self.n

    def valid_count(self):
        return sum(e is not None for e in self.slots)
