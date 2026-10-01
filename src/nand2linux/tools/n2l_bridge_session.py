"""UART VGA bridge with an independent persistent JTAG keyboard worker.
UART owns frames, Files, console text and claim/release; never keyboard injection.
"""
from __future__ import annotations
import secrets
import time

from src.nand2linux.tools import n2l_hostbridge_client as hb
from src.nand2linux.tools import n2l_bridge_stream as stream
from src.nand2linux.tools import n2l_jtag_session as jtag

WINDOW_BASE = 0x3000_1000
CELLS = 80 * 30
WORDS = CELLS // 4                       # 600 words hold the 2400 text cells
BURST_WORDS = hb.MAX_BURST_WORDS
RESPONSE_DEADLINE_S = 1.0
NATIVE_READ_BUDGET_S = 0.5               # native RPC scheduling allowance, distinct from wire deadline
IDLE_PING_S = 0.8                        # keep the 2 s lease alive when no frame is in flight
MAX_TIMEOUTS = 3
MAX_CONSECUTIVE_DROPS = 20               # readout frames lost in a row before the link is declared unusable


def probe(session, *, deadline_s=RESPONSE_DEADLINE_S):
    """One PING without a claim (data 0) under the Session lock: the Response, or None when nothing
    answered within the deadline (no bridge in this bitstream). The only bytes written are the packet;
    a board without the bridge shows them to the shell as 16 bytes of noise, so the caller runs a
    /sync afterwards when it needs the prompt again."""
    def operation():
        exchange = Exchange(session, hb.Splitter(escaped=False), lambda kind, value: None)
        exchange.send(hb.request(hb.CMD['PING'], exchange.next_seq(), data=0))
        response = exchange.wait(exchange.seq, time.monotonic() + deadline_s)
        exchange.pump_text()
        session._bridge_presence = (session._bridge_provenance() if response is not None
                                    and response.ok and response.address == 0 and response.data & 0xFF == hb.VERSION
                                    and not response.data & 0x30000 else None)
        return response
    return session._operation(operation)


def admitted(ready, address):
    """The exact BULK_READY that alone authorizes a WRITE_BURST payload."""
    return (ready is not None and ready.status == 0x0c and ready.address == address and
            not ready.burst and ready.byte_en == 15)


def burst_completed(response, address):
    return (response is not None and response.ok and response.address == address and
            not response.burst and response.byte_en == 15)


class Exchange:
    """Packets out, bytes in: the splitter separates responses from console text."""

    def __init__(self, session, splitter, publish):
        self.s, self.splitter, self.publish = session, splitter, publish
        self.seq = 0
        self.text = bytearray()
        self.packets_sent = 0
        self.timeouts = 0
        self.received_at = None
        self.frame_terminal_proven = True
        self.stale_probes = {}               # abandoned resync probe sequence -> frame identity

    def next_seq(self):
        self.seq = (self.seq + 1) & 0xFF
        return self.seq

    def send(self, packet, *, deadline=None):
        if deadline is None:
            deadline = time.monotonic() + RESPONSE_DEADLINE_S
        self.s.event('bridge-write-attempt', sequence=packet[3], opcode=packet[2], packet_hex=packet.hex())
        count = self.s.t.write_bridge(packet, deadline=deadline)
        if count != len(packet):
            self.s.fault('bridge packet write short; state uncertain')
        self.s.tx.write(packet); self.s.tx.flush()
        self.packets_sent += 1

    def write_burst(self, address, data):
        """Two-phase admission: no payload until an exact BULK_READY; never retry."""
        # Validate the entire payload before reserving hardware RX for it.
        payload = hb.burst_payload(data)
        packet = hb.write_burst_header(self.next_seq(), address, len(data)//4)
        ready = self.transact(packet, retries=0)
        if not admitted(ready, address):
            self.s.fault('bulk header not admitted; no payload sent')
        self.s._check_stop()
        self.s._guest_write_guard()
        deadline = time.monotonic() + RESPONSE_DEADLINE_S
        if self.s.t.write_bridge(payload, deadline=deadline) != len(payload):
            self.s.fault('bulk payload short; no replay')
        self.s.tx.write(payload); self.s.tx.flush()
        response = self.wait(self.seq, deadline)
        if not burst_completed(response, address):
            self.s.fault('bulk completion unproven; no replay')
        return response

    def sequence(self, items):
        """Ordered packets in one native exchange; returns (replies, code).

        ``items`` are ``(opcode, address, data, words, burst_data, mask, expect)``.
        ``replies`` has one entry per attempted item: a Response, or for
        WRITE_BURST a ``(ready, completion)`` pair; a missing reply is None. The
        caller checks each reply. Unsent items give back their sequence numbers,
        so the packets match those the unbatched path would send.
        """
        from . import n2l_console as core
        first, packets, request = self.seq, [], bytearray()
        for opcode, address, data, words, burst_data, mask, expect in items:
            if opcode == hb.CMD['WRITE_BURST']:
                payload = hb.burst_payload(burst_data)
                header = hb.write_burst_header(self.next_seq(), address, len(burst_data)//4)
            else:
                payload = b''
                header = hb.request(opcode, self.next_seq(), address=address, data=data, byte_en=15, burst=words,
                                    version=hb.BULK_VERSION if opcode == hb.CMD['READ_BURST'] else hb.VERSION)
            packets.append((header, payload))
            request += header + mask.to_bytes(4, 'big') + expect.to_bytes(4, 'big') + payload
        self.s.event('bridge-sequence-attempt', first_sequence=packets[0][0][3], items=len(packets),
                     bytes=len(request), headers_hex=[header.hex() for header, _ in packets])
        started = time.monotonic()
        done, code, rx = self.s.t.bridge_sequence(bytes(request), len(packets),
                                                  deadline=started + core.BRIDGE_SEQUENCE_BUDGET_MS/1000)
        attempted = done + (code != core.SEQUENCE_OK)
        self.seq = (first + attempted) & 0xFF
        self.s._retain(rx)
        self.splitter.feed(rx)
        self.pump_text()
        replies = []
        for header, payload in packets[:attempted]:
            reply = self._take(header[3])
            if code == core.SEQUENCE_WRITE and len(replies) == done and reply is None:
                break  # header itself was short or late: never logged as sent TX
            self.s.tx.write(header); self.packets_sent += 1
            if payload:
                ready, reply = reply, None
                if admitted(ready, int.from_bytes(header[4:8], 'little')):
                    reply = self._take(header[3])
                    if not (code == core.SEQUENCE_WRITE and len(replies) == done):
                        self.s.tx.write(payload); self.packets_sent += 1
                reply = (ready, reply)
            replies.append(reply)
        self.s.tx.flush()
        self.splitter.responses.clear()
        self.s.event('bridge-sequence', first_sequence=packets[0][0][3], items=len(packets), done=done, code=code,
                     rx_bytes=len(rx), elapsed_ms=round((time.monotonic()-started)*1000, 3))
        if code == core.SEQUENCE_WRITE:
            self.s.fault('bridge bulk write short or late; close only, state uncertain')
        if code == core.SEQUENCE_RX:
            self.s.fault('bridge sequence receive bound exceeded; state uncertain')
        return replies, code

    def _take(self, seq):
        for i, response in enumerate(self.splitter.responses):
            if response.seq == seq:
                del self.splitter.responses[:i + 1]
                return response
        return None

    def pump_text(self):
        """Console bytes the splitter set aside go to the transcript line by line."""
        if self.splitter.text:
            self.text += bytes(self.splitter.text); self.splitter.text.clear()
            while b'\n' in self.text:
                line, _, self.text = self.text.partition(b'\n')
                self.publish('text', line.rstrip(b'\r').decode('utf-8', 'replace'))

    def wait(self, seq, deadline):
        """Read until the response with `seq` arrives or the deadline passes (None)."""
        while time.monotonic() < deadline:
            # A nearly expired wire deadline must not truncate an in-flight native
            # RPC and orphan its owner. Finish that bounded read, retain bytes, but
            # do not accept a reply that arrives after the protocol deadline.
            data = self.s.t.read_binary(stream.READ_CHUNK, deadline=max(deadline, time.monotonic() + NATIVE_READ_BUDGET_S))
            received_at = time.monotonic()
            if data:
                self.s._retain(data)
                self.splitter.feed(data)
                self.pump_text()
                if time.monotonic() >= deadline:
                    return None
                for i, response in enumerate(self.splitter.responses):
                    if response.seq == seq:
                        del self.splitter.responses[:i + 1]
                        self.received_at = received_at
                        return response
                # Unrelated replies cannot accumulate across bounded transactions.
                self.splitter.responses.clear()
            else:
                self.s.sleep(0.002)
        return None

    def transact(self, packet, *, retries=1):
        """One request, its response; a missing response is retried `retries` times (idempotent reads
        and PINGs: once), then a fault. Injection uses retries=0: replaying it could type keys twice."""
        for attempt in range(retries + 1):
            deadline = time.monotonic() + RESPONSE_DEADLINE_S
            self.send(packet, deadline=deadline)
            response = self.wait(self.seq, deadline)
            if response is not None:
                return response
            self.timeouts += 1
            self.s.event('bridge-response-timeout', sequence=self.seq, attempt=attempt + 1)
            if self.timeouts > MAX_TIMEOUTS:
                self.s.fault('bridge stopped answering; token state uncertain')
            self.publish('stale', f'bridge response timeout (attempt {attempt + 1})')
            packet = bytes([packet[0], packet[1], packet[2], self.next_seq()]) + packet[4:14]
            packet += hb.crc16(packet).to_bytes(2, 'big')
        self.s.fault('bridge response missing' + (' after retry' if retries else '') + '; state uncertain')


def run(session, controls, publish):
    """Bridge mode: claim, mirror the screen and forward keys until `controls.exit`, then release."""
    from . import n2l_console as core
    token = secrets.randbits(32) or 1

    def admission():
        if not session.can_bridge():
            raise core.WrongMode('bridge requires checked Linux or a current confirmed Run with verified bridge at the explicit supported owner baud')

    def operation():
        session.bridge_shell_safe = session.status.mode == 'linux'
        exchange = Exchange(session, hb.Splitter(escaped=True), publish)
        session.event('bridge-entry', token=f'{token:08x}')
        claim = exchange.transact(hb.ping(exchange.next_seq(), token))
        if not claim.ok or not claim.data & 0x10000:
            session.fault(f'bridge claim refused: {claim.status_name}')
        burst_words = hb.BULK_WORDS if claim.data & hb.BULK_CAPABILITY else BURST_WORDS
        read_version = hb.BULK_VERSION if claim.data & hb.BULK_CAPABILITY else hb.VERSION
        publish('ready', {'token': f'{token:08x}', 'version': claim.data & 0xFF, 'mode': (claim.data >> 8) & 0xFF})
        session.status.mode = 'bridge'
        keyboard = jtag.Keyboard(session, controls, publish)
        keyboard.start()
        streaming = bool(claim.data & hb.FRAME_CAPABILITY)
        exchange.splitter.strict = streaming
        frames, keys_sent, last_packet = 0, 0, time.monotonic()
        dropped = consecutive_drops = 0
        primary_error = None
        frame_identity = secrets.randbits(32)
        try:
            while not controls.exit.is_set():
                if streaming:
                    frame_identity = (frame_identity + 1) & 0xffffffff or 1
                    grid, timing = stream.receive(exchange, controls, frame_identity)
                    keys_sent = keyboard.keys_sent
                    last_packet = time.monotonic()
                    if 'dropped' in timing:
                        # Owner decision: a lost readout is not an integrity failure; keep the last frame.
                        dropped += 1
                        consecutive_drops += 1
                        session.event('bridge-frame-dropped', frame_identity=frame_identity,
                                      reason=timing['dropped'], resync_bytes=timing['resync_bytes'],
                                      probes=timing['probes'], dropped=dropped, consecutive=consecutive_drops)
                        publish('frame-dropped', dropped)
                        if consecutive_drops >= MAX_CONSECUTIVE_DROPS:
                            session.fault(f'bridge VGA readout lost {consecutive_drops} consecutive frames; link unusable')
                        continue
                    if grid is not None:
                        consecutive_drops = 0
                        frames += 1
                        timing.update(frame=frames, bytes=len(grid))
                        publish('frame-timing', timing.copy())
                        publish('grid', grid)
                        published_at = time.monotonic()
                        timing.update(frame=frames, bytes=len(grid), published_at=published_at,
                                      receipt_ms=(timing['received_at'] - timing['request_started_at']) * 1000,
                                      publication_ms=(published_at - timing['request_started_at']) * 1000)
                        session.event('bridge-frame', **timing)
                    continue
                # Negotiate larger reads; legacy hardware keeps its original framing.
                grid = bytearray()
                started_at = time.monotonic()
                packets_before = exchange.packets_sent
                for word in range(0, WORDS, burst_words):
                    if controls.exit.is_set():
                        break
                    count = min(burst_words, WORDS - word)
                    address = WINDOW_BASE + 4 * word
                    response = exchange.transact(hb.read_burst(exchange.next_seq(), address, count,
                                                               version=read_version))
                    if (not response.ok or response.address != address or response.byte_en != 15 or
                            response.burst != count or len(response.payload) != count):
                        publish('stale', f'frame response invalid: {response.status_name}')
                        grid = None
                        break
                    for value in response.payload:
                        grid += value.to_bytes(4, 'little')
                    last_packet = time.monotonic()
                if grid is not None and len(grid) == CELLS and not controls.exit.is_set():
                    frames += 1
                    publish('grid', bytes(grid))
                    published_at = time.monotonic()
                    session.event('bridge-frame', frame=frames, bytes=len(grid), burst_words=burst_words,
                                  requests=exchange.packets_sent - packets_before,
                                  request_started_at=started_at, received_at=exchange.received_at,
                                  published_at=published_at,
                                  receipt_ms=(exchange.received_at - started_at) * 1000,
                                  publication_ms=(published_at - started_at) * 1000)
                if time.monotonic() - last_packet > IDLE_PING_S:
                    exchange.transact(hb.ping(exchange.next_seq(), token))
                    last_packet = time.monotonic()
                    publish('ping', last_packet)         # the console's status line shows the time since the last PING
        except BaseException as exc:
            primary_error = exc
            session.event('bridge-primary-failure', error=str(exc), error_type=type(exc).__name__)
            raise
        finally:
            keyboard.close()
            keys_sent = keyboard.keys_sent
            release = None
            release_error = None
            try:
                if getattr(session.t, 'closed', False) or getattr(session.t, 'wire_fault', False):
                    raise core.ConsoleError('release not attempted: native adapter closed or wire-faulted')
                # After proven termination, release can share a read with unowned
                # console text (including a literal Z). Restore legacy resync then;
                # strict stream CRC handling remains active while termination is uncertain.
                if exchange.frame_terminal_proven:
                    exchange.splitter.strict = False
                release = exchange.transact(hb.release(exchange.next_seq(), token), retries=0)
            except Exception as exc:
                release_error = str(exc)
                session.event('bridge-release-failure', error=release_error, error_type=type(exc).__name__)
            exchange.pump_text()
            released = bool(release and release.ok and release.address == token and not release.data & 0x30000
                            and exchange.frame_terminal_proven)
            session.status.mode = 'linux' if released and session.bridge_shell_safe else 'unknown'
            session.event('bridge-exit', frames=frames, frames_dropped=dropped, keys=keys_sent, packets=exchange.packets_sent,
                          released=released, timeouts=exchange.timeouts, token=f'{token:08x}',
                          frame_terminal_proven=exchange.frame_terminal_proven,
                          primary_error=str(primary_error) if primary_error else None, release_error=release_error,
                          release_response=({'status': release.status, 'sequence': release.seq,
                                             'address': release.address, 'data': release.data} if release else None))
            if not released:
                publish('quarantine', 'bridge release unproven; no Files transition or automatic reclaim')
                if primary_error is None:
                    session.fault('bridge release unproven; token state uncertain' +
                                  (': ' + release_error if release_error else ''))
            if released and primary_error is None:
                publish('exited', f'bridge released; {frames} frames, {keys_sent} scancodes; shell {session.status.mode}')
        return {'frames': frames, 'frames_dropped': dropped, 'scancodes': keys_sent, 'packets': exchange.packets_sent, 'released': released, 'token': f'{token:08x}'}
    return session._operation(operation, admission=admission, preserve_foreground=True)
