"""Address-qualified SDRAM placement witness for the cached halt regression.

Pure Python, no simulator import: the cocotb oracle (halt_checks.run_placement)
samples the SDRAM model's public command record once per clock and feeds the
events here; the unit tests feed adversarial event lists.

An event is (index, cycle, write, offset): the model's command count after the
command, the oracle cycle in which it was sampled, its type and the burst's
RAM-relative byte offset (one BL4 burst is one 16-byte line). Windows are
disjoint and defined on the oracle's samples:

  pending  count0 < index and cycle < acknowledged_at
           (after the request was applied, before the acknowledgement sample;
            the command sampled in the request cycle itself has index == count0
            and was issued from a command registered before the request)
  held     acknowledged_at <= cycle <= released_at
           (released_at None: still held, events so far)

A spec names the line(s) whose exact read (data-cache fill of a dedicated data
line, which no instruction fetch reaches) must fall in `pending`, and/or the
candidate dirty-victim line(s) whose write must fall in pending or held, plus
the fill read of the allocating store's line in the same windows.
"""
from dataclasses import dataclass, field

LINE_BYTES = 16
RAM_BASE = 0x80000000


def line_offset(address):
    """RAM-relative byte offset of the 16-byte line holding `address`."""
    if not RAM_BASE <= address < RAM_BASE + (64 << 20):
        raise ValueError(f'address {address:#x} outside the RAM window')
    return (address - RAM_BASE) & ~(LINE_BYTES - 1)


@dataclass(frozen=True)
class PlacementSpec:
    """Expected exact events. `pending_read_lines`: a read of one of these lines
    must appear in the pending window. `fill_read_lines` / `victim_write_lines`:
    a read of one of the former and a write of one of the latter must appear in
    pending or held. Empty tuples mean not required."""
    pending_read_lines: tuple = ()
    fill_read_lines: tuple = ()
    victim_write_lines: tuple = ()


@dataclass
class PlacementStatus:
    pending: list = field(default_factory=list)
    held: list = field(default_factory=list)
    outside: list = field(default_factory=list)
    matched_pending_read: tuple = None
    matched_fill_read: tuple = None
    matched_victim_write: tuple = None
    satisfied: bool = False
    reason: str = ''

    def as_dict(self):
        return {'pending_events': [list(e) for e in self.pending], 'held_events': [list(e) for e in self.held],
                'outside_events': len(self.outside),
                'matched_pending_read': list(self.matched_pending_read) if self.matched_pending_read else None,
                'matched_fill_read': list(self.matched_fill_read) if self.matched_fill_read else None,
                'matched_victim_write': list(self.matched_victim_write) if self.matched_victim_write else None,
                'satisfied': self.satisfied, 'reason': self.reason}


def classify(events, count0, requested_at, acknowledged_at, released_at, spec):
    """Split `events` into the windows and match `spec`; every event index must
    be unique and increasing (the oracle samples every device edge)."""
    status = PlacementStatus()
    last = None
    for event in events:
        index, cycle, write, offset = event
        if last is not None and index != last + 1:
            raise ValueError(f'event index {index} does not follow {last}: a command was not sampled')
        last = index
        if index <= count0 or cycle < requested_at:
            status.outside.append(event)
        elif acknowledged_at is not None and cycle >= acknowledged_at:
            if released_at is None or cycle <= released_at:
                status.held.append(event)
            else:
                status.outside.append(event)
        else:
            status.pending.append(event)
    if requested_at is None:
        status.reason = 'no request'
        return status
    for event in status.pending:
        _, _, write, offset = event
        if not write and offset in spec.pending_read_lines and status.matched_pending_read is None:
            status.matched_pending_read = event
    for event in status.pending + status.held:
        _, _, write, offset = event
        if not write and offset in spec.fill_read_lines and status.matched_fill_read is None:
            status.matched_fill_read = event
        if write and offset in spec.victim_write_lines and status.matched_victim_write is None:
            status.matched_victim_write = event
    missing = []
    if spec.pending_read_lines and status.matched_pending_read is None:
        missing.append('no read of the labelled data line while the request waited')
    if spec.fill_read_lines and status.matched_fill_read is None:
        missing.append('no fill read of the allocating line between request and release')
    if spec.victim_write_lines and status.matched_victim_write is None:
        missing.append('no dirty-victim write between request and release')
    if acknowledged_at is None:
        missing.append('not acknowledged')
    status.satisfied = not missing
    status.reason = '; '.join(missing)
    return status
