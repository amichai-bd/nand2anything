"""Transaction oracle: raw bytes and Linux error-tag semantics, not Doom events."""
from collections import deque


def decode_frame(bits):
    """Return (byte, parity error, stop error); invalid start is not a byte."""
    if len(bits) != 11 or any(bit not in (0, 1) for bit in bits):
        raise ValueError("expected eleven binary samples")
    if bits[0]:
        return None
    value = sum(bit << i for i, bit in enumerate(bits[1:9]))
    return value, sum(bits[1:10]) % 2 != 1, not bool(bits[10])


def timeout_cycles(clock_hz, microseconds=200):
    cycles = (clock_hz * microseconds + 999999) // 1000000
    if clock_hz <= 0 or microseconds <= 0 or cycles < 2:
        raise ValueError("timeout requires two clocks")
    return cycles


class Queue:
    """One accepted transaction/event per call; bus holding is fixture-owned."""
    def __init__(self):
        self.items = deque()
        self.enabled = False
        self.errors = 0
        self.activity = False

    def step(self, received=None, pop=False, control=None, timeout=False, activity=False):
        """Activity is an enabled serial falling edge, independent of byte completion.

        A completed received byte also implies clock activity for transaction-only
        callers. Timeout alone does not invent a clock edge. CONTROL aborts the
        coincident receive/edge; CLEAR_ERRORS clears previously sticky activity.
        """
        old = self.items.popleft() if pop and self.items else 0
        if control is not None:
            if control & ~7:
                raise ValueError("reserved control bits")
            self.enabled = bool(control & 1)
            if control & 2:
                self.items.clear()
            if control & 4:
                self.errors = 0
                self.activity = False
            return old
        if self.enabled and activity:
            self.activity = True
        if self.enabled and timeout:
            self.errors |= 1 << 10
        if self.enabled and received is not None:
            value, parity, frame = received
            self.activity = True
            self.errors |= (int(parity) << 8) | (int(frame) << 9)
            if parity or frame:
                self.errors |= 1 << 10
            if len(self.items) == 8:
                self.errors |= (1 << 7) | (1 << 10)
            else:
                self.items.append(value | (int(parity) << 8) | (int(frame) << 9))
        return old

    def status(self):
        n = len(self.items)
        return (int(n != 0) | (int(n == 0) << 1) | (int(n == 8) << 2)
                | (n << 3) | self.errors | (int(self.activity) << 11))

    def pending(self):
        return self.enabled and bool(self.items)
