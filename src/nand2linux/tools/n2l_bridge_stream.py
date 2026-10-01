"""Bounded FRAME receiver; one auxiliary command, no response or key replay."""
from __future__ import annotations

import time

from . import n2l_hostbridge_client as hb

# A readout that lost framing and has shown no frame progress for RESYNC_QUIET_S is probed with
# FRAME_CANCEL of the same identity: OK then CANCELLED (active) or MALFORMED (idle, owned) proves the
# terminal. At most RESYNC_PROBES probes, each answered within RESYNC_PROBE_S.
RESYNC_QUIET_S = 0.1
RESYNC_PROBE_S = 0.1
RESYNC_PROBES = 3
CHUNK_BYTES = 4 * hb.BULK_WORDS
READ_CHUNK = 4096        # one native read drains a host-stall backlog of more than a frame


def _cancel_echo(response, identity):
    return (response.address == hb.FRAME_BASE and response.data == identity and
            not response.byte_en and not response.burst)


def receive(exchange, controls, identity, *, deadline_s=1.0):
    """Return (complete bytes or None, timing). The caller alone publishes frames.

    Every read is bounded to READ_CHUNK bytes, parser payload to256 bytes, frame to2400.
    Responses are consumed in wire order; auxiliary ACKs never delete frame chunks.
    Readout framing loss (timing['dropped']) returns None once the terminal is proven.
    """
    s, splitter = exchange.s, exchange.splitter
    sequence = exchange.next_seq()
    started_at = time.monotonic()
    deadline = started_at + deadline_s
    packets_before = exchange.packets_sent
    discarded_before = splitter.discarded
    stale, exchange.stale_probes = exchange.stale_probes, {}
    exchange.frame_terminal_proven = False
    exchange.send(hb.frame_request(sequence, identity), deadline=deadline)
    grid = bytearray()
    next_offset = 0
    corrupt = None
    progress_at = started_at
    probes, answered = [], set()
    first_received_at = received_at = None
    terminal = False
    terminal_error = None
    auxiliary = None
    cancel_sent = False
    cancel_rejected = False
    completed = False
    splitter.readout = lambda header: header.seq == sequence and header.data == identity
    try:
        while not terminal or auxiliary is not None:
            now = time.monotonic()
            # An expired auxiliary is named first: the Stop cancel's deadline can equal the frame's.
            if auxiliary is not None and now >= auxiliary[2]:
                if auxiliary[0] != 'probe':
                    s.fault('frame auxiliary response missing; state uncertain; no replay')
                auxiliary = None
                if terminal:            # proven without this reply; a late one is ignored next frame
                    break
            if now >= deadline:
                s.fault('frame deadline expired; no frame published')
            if auxiliary is None and not terminal:
                if controls.exit.is_set() and not cancel_sent:
                    aux_seq = exchange.next_seq()
                    if aux_seq == sequence:
                        aux_seq = exchange.next_seq()
                    packet = hb.frame_request(aux_seq, identity, cancel=True)
                    auxiliary = ('cancel', packet, min(deadline, now + deadline_s))
                    cancel_sent = True
                elif now - progress_at >= RESYNC_QUIET_S:
                    if len(probes) >= RESYNC_PROBES:
                        s.fault('bridge readout resync failed: terminal unproven; state uncertain')
                    try:
                        splitter.abandon()
                    except ValueError as exc:
                        s.fault(f'frame decode failed: {exc}; no frame published')
                    aux_seq = exchange.next_seq()
                    if aux_seq == sequence:
                        aux_seq = exchange.next_seq()
                    packet = hb.frame_request(aux_seq, identity, cancel=True)
                    auxiliary = ('probe', packet, min(deadline, now + RESYNC_PROBE_S))
                    probes.append(aux_seq)
                    s.event('bridge-frame-resync-probe', frame_identity=identity, sequence=aux_seq,
                            probe=len(probes), reason=corrupt or 'no frame progress')
                if auxiliary is not None:
                    exchange.send(auxiliary[1], deadline=auxiliary[2])
            data = s.t.read_binary(READ_CHUNK, deadline=max(deadline, time.monotonic() + 0.5))
            read_at = time.monotonic()
            if not data:
                s.sleep(0.002)
                continue
            s._retain(data)
            if first_received_at is None:
                first_received_at = read_at
            try:
                splitter.feed(data)
            except ValueError as exc:
                s.fault(f'frame decode failed: {exc}; no frame published')
            exchange.pump_text()
            responses = splitter.responses[:]
            splitter.responses.clear()
            if read_at >= deadline:
                s.fault('frame reply arrived after deadline; no frame published')
            for response in responses:
                if isinstance(response, hb.Resync):
                    corrupt = corrupt or response.reason
                    progress_at = read_at
                    header = response.header
                    if header is not None:
                        offset = header.address - hb.FRAME_BASE
                        if next_offset <= offset < hb.FRAME_BYTES and not offset % CHUNK_BYTES:
                            next_offset = offset + 4 * header.burst
                    continue
                if response.seq in stale and response.status in (0, 1) and _cancel_echo(response, stale[response.seq]):
                    del stale[response.seq]
                    continue
                if response.seq != sequence:
                    if response.seq in probes and response.seq not in answered:
                        if response.status not in (0, 1) or not _cancel_echo(response, identity):
                            s.fault('frame cancellation unproven')
                        answered.add(response.seq)
                        if auxiliary is not None and auxiliary[0] == 'probe':
                            auxiliary = None
                        progress_at = read_at
                        if response.status == 1 and not terminal:
                            # MALFORMED while owned: no active frame, so the lost terminal preceded it.
                            terminal = True
                            corrupt = corrupt or 'frame terminal lost'
                            grid.clear()
                        continue
                    if auxiliary is None:
                        s.fault('unexpected frame response sequence; no frame published')
                    kind, item, aux_deadline = auxiliary
                    packet = item
                    if response.seq != packet[3] or read_at >= aux_deadline:
                        s.fault('frame auxiliary sequence/deadline mismatch; no replay')
                    if response.status not in (0, 1) or not _cancel_echo(response, identity):
                        s.fault('frame cancellation unproven')
                    else:
                        cancel_rejected = response.status == 1
                    auxiliary = None
                    continue
                offset = response.address - hb.FRAME_BASE
                if (terminal or response.data != identity or response.byte_en != 15 or
                        not next_offset <= offset <= hb.FRAME_BYTES or
                        offset % CHUNK_BYTES and offset != hb.FRAME_BYTES):
                    s.fault('frame identity/address/order mismatch; no frame published')
                progress_at = read_at
                if offset > next_offset:
                    corrupt = corrupt or 'frame chunk lost'
                if response.ok:
                    words = min(hb.BULK_WORDS, (hb.FRAME_BYTES - offset) // 4)
                    if not words or response.burst != words or len(response.payload) != words:
                        s.fault('frame chunk count mismatch; no frame published')
                    for value in response.payload:
                        grid += value.to_bytes(4, 'little')
                    next_offset = offset + 4 * words
                elif response.status == hb.FRAME_DONE:
                    if offset != hb.FRAME_BYTES or response.burst:
                        s.fault('premature frame completion; no frame published')
                    terminal = True
                    completed = True
                    received_at = read_at
                elif response.status == hb.FRAME_CANCELLED and (cancel_sent or probes) and not response.burst:
                    terminal = True
                    if probes and not cancel_sent:
                        corrupt = corrupt or 'frame stalled; cancelled'
                    grid.clear()
                elif response.status in (9, 0x0b) and not response.burst:
                    # A valid error terminal still ends the frame. Drain any auxiliary
                    # reply before permitting release, while retaining the frame failure.
                    terminal = True
                    terminal_error = response.status_name
                    grid.clear()
                else:
                    s.fault(f'frame terminated: {response.status_name}; no frame published')
            if cancel_rejected and corrupt and not terminal:
                terminal = True         # rejected while owned: idle; its DONE was lost with the framing
                grid.clear()
    finally:
        splitter.readout = None
        splitter.hunting = False
    if cancel_rejected and not completed and not corrupt:
        s.fault('rejected cancellation without complete matching DONE; state uncertain')
    # This is handoff proof, not merely observation of a terminal: every outstanding
    # auxiliary has now been validated and drained, including a late cancel reply.
    exchange.frame_terminal_proven = True
    exchange.stale_probes = {seq: identity for seq in probes if seq not in answered}
    if terminal_error is not None:
        s.fault(f'frame terminated: {terminal_error}; no frame published')
    timing = dict(request_started_at=started_at, first_received_at=first_received_at,
                  received_at=received_at, requests=exchange.packets_sent - packets_before,
                  frame_identity=identity, stream=True)
    if corrupt:
        timing.update(dropped=corrupt, resync_bytes=splitter.discarded - discarded_before,
                      probes=len(probes))
        return None, timing
    return (bytes(grid) if len(grid) == hb.FRAME_BYTES and not controls.exit.is_set() else None, timing)
