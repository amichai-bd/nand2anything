"""Specification oracle of the canonical PS/2 window (input/HAS.md "Outer adapter").

Pure Python, derived from the HAS and the map, not from n2l_pkg: the window,
the three register offsets, the legality predicate the platform evaluates on
the Q102H effective address and request shape, and the PLIC source. The
Verilator contracts compare the RTL against these functions; the unit tests in
test_ps2_bus.py enumerate them offline.
"""

BASE = 0x2000_0000
SIZE = 0x100
DATA, STATUS, CONTROL = 0x4c, 0x50, 0x54
CONTROL_WRITE_MASK = 0x7
PLIC_SOURCE = 2
# n2l_pkg register selectors (0 DATA, 1 STATUS, 2 CONTROL, 3 invalid)
SELECT = {DATA: 0, STATUS: 1, CONTROL: 2}


def in_window(address):
    return BASE <= address < BASE + SIZE


def register_select(address):
    return SELECT.get(address - BASE, 3)


def access_legal(address, *, write=False, word=True, wr_data=0, atomic=False, pte=False):
    """True when the platform must admit the access; False when it must trap it (cause 5/7)
    before any request is issued. Callers ask only for addresses inside the window."""
    if not in_window(address):
        raise ValueError("legality is defined only inside the PS/2 window")
    if not word or address & 3 or atomic or pte:
        return False
    if register_select(address) == 3:
        return False
    if write:
        return register_select(address) == 2 and (wr_data & ~CONTROL_WRITE_MASK) == 0
    return True


def expected_cause(address, *, write=False, misaligned_width=None):
    """The RISC-V mcause of an illegal data access at `address`: misalignment (4/6) is
    reported before the access fault (5/7); a store or AMO selects the odd cause."""
    if misaligned_width is not None and address % misaligned_width:
        return 6 if write else 4
    return 7 if write else 5
