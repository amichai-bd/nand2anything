"""Bounded host transaction for the boot-only hardware SDRAM loader.

The caller supplies one exclusive, already opened UART transport. This module
never opens a port or assumes that a requested baud is physical proof. The
transport must provide clock, write, read, set_baud, sleep and drain_tx.
"""

from collections import deque
import hashlib
import zlib

from . import n2l_dma_codec as wire

IDENTIFY_REPLY = b'N2DMA\x01\x02\n'
# The boot PHY has one rate from reset: every control and image byte is 2 Mbaud.
CONTROL_BAUD = 2_000_000
IMAGE_BAUD = 2_000_000
ACK_SECONDS = 5.0
VERIFY_SECONDS = 30.0
# HAS host minimum after the hello (before B) and after b (before M), from
# receipt. It exceeds the 16 ms FTDI latency timer of the qualified loads, so
# no backend shortens these gaps; the FPGA itself needs only 20 us.
HANDOFF_GUARD_SECONDS = 0.020
# Deadline margin past the quiet window for one late poll or sleep return.
HANDOFF_GUARD_SLACK_SECONDS = 0.1


class TransferError(RuntimeError):
    """The host no longer has proof of a safe next write or boot handoff."""


class Transfer:
    def __init__(self, port, *, whole_seconds=240.0, max_inflight=2):
        if max_inflight not in (1, 2) or whole_seconds <= 0:
            raise ValueError('bounded transfer requires one or two credits and positive deadline')
        for name in ('clock', 'write', 'read', 'set_baud', 'sleep', 'drain_tx'):
            if not callable(getattr(port, name, None)):
                raise ValueError(f'boot DMA transport lacks {name}')
        self.port = port
        self.max_inflight = max_inflight
        self.started = port.clock()
        self.deadline = self.started + whole_seconds
        self.tx_bytes = 0
        self.rx_bytes = 0
        self.status_queries = 0
        self.retries = 0

    def _end(self, seconds):
        now = self.port.clock()
        if now >= self.deadline:
            raise TransferError('whole DMA transfer deadline expired; reset/reidentify')
        return min(self.deadline, now + seconds)

    def _write(self, data, seconds=ACK_SECONDS):
        deadline = self._end(seconds)
        max_write = getattr(self.port, 'max_write_bytes', 4096)
        if type(max_write) is not int or not 1 <= max_write <= 65536:
            raise TransferError('invalid native write bound')
        for offset in range(0, len(data), max_write):
            piece = data[offset:offset + max_write]
            count = self.port.write(piece, deadline=deadline)
            if type(count) is not int or count != len(piece):
                raise TransferError('partial UART write is uncertain; reset/reidentify')
            self.tx_bytes += count

    def _read(self, count, seconds=ACK_SECONDS):
        deadline = self._end(seconds)
        result = bytearray()
        while len(result) < count:
            part = self.port.read(count - len(result), deadline=deadline)
            if not isinstance(part, bytes) or len(part) > count - len(result):
                raise TransferError('invalid UART read result; reset/reidentify')
            if part:
                result.extend(part)
                self.rx_bytes += len(part)
            elif self.port.clock() >= deadline:
                raise TimeoutError('UART reply deadline expired')
            else:
                self.port.sleep(0.001, deadline=deadline)
        return bytes(result)

    def _reply(self, seconds=ACK_SECONDS):
        opcode = self._read(1, seconds)
        lengths = {b'm': 11, b'a': 13, b'q': 19, b'v': 70, b'g': 10}
        if opcode not in lengths:
            raise TransferError(f'unexpected DMA reply opcode {opcode!r}; reset/reidentify')
        return opcode, opcode + self._read(lengths[opcode] - 1, seconds)

    def _handoff_guard(self, before):
        """Hold TX quiet for the guard; any loader byte in it is terminal."""
        quiet_end = self.port.clock() + HANDOFF_GUARD_SECONDS
        limit = quiet_end + HANDOFF_GUARD_SLACK_SECONDS
        if limit > self.deadline:
            raise TransferError(f'insufficient deadline for handoff guard before {before}; '
                                'reset/reidentify')
        while self.port.clock() < quiet_end:
            stray = self.port.read(64, deadline=limit)
            if not isinstance(stray, bytes) or len(stray) > 64:
                raise TransferError('invalid UART read result; reset/reidentify')
            if stray:
                self.rx_bytes += len(stray)
                raise TransferError(f'{len(stray)} unexpected loader byte(s) before {before}; '
                                    'reset/reidentify')
            remaining = quiet_end - self.port.clock()
            if remaining > 0:
                self.port.sleep(min(0.001, remaining), deadline=limit)

    def identify_and_switch(self):
        self.port.set_baud(CONTROL_BAUD, deadline=self._end(2))
        self._write(b'I')
        if self._read(len(IDENTIFY_REPLY)) != IDENTIFY_REPLY:
            raise TransferError('boot DMA identity mismatch; reset/reidentify')
        self._handoff_guard('B')
        self._write(b'B')
        if self._read(1) != b'b':
            raise TransferError('boot DMA handoff acknowledgment mismatch; reset/reidentify')
        # B changes ownership, not rate; the FPGA's own quiet guard is 20 us.
        self._handoff_guard('M')

    @staticmethod
    def _chunks(images):
        if set(images) != set(wire.ROLE_IDS):
            raise ValueError('three matched image roles required')
        chunks = []
        for role in wire.ROLE_IDS:
            payload = images[role]
            if not isinstance(payload, bytes) or not payload:
                raise ValueError(f'{role} payload must be nonempty immutable bytes')
            for offset in range(0, len(payload), wire.CHUNK_BYTES):
                chunks.append((role, offset, payload[offset:offset + wire.CHUNK_BYTES], len(payload)))
        if len(chunks) > 65536:
            raise ValueError('manifest exceeds first-generation sequence space')
        return chunks

    def _resolve_cursor(self, generation, lengths, sent, done, pending):
        """After an uncertain/negative ACK, ask hardware what reached idle SDRAM.

        Earlier a frames can be ahead of q on the wire; consume and validate
        them without inferring a commit from a missing ACK. Only q authorizes
        the next sequence. A partial frame or missing q is terminal.
        """
        self.status_queries += 1
        self._write(wire.encode_status_query(generation))
        for _ in range(len(pending) + 1):
            opcode, frame = self._reply()
            if opcode == b'a':
                sequence, _ = wire.decode_write_reply(frame, generation)
                if not done <= sequence < sent:
                    raise TransferError('status drain named an impossible write; reset/reidentify')
            elif opcode == b'q':
                cursor = wire.decode_status_reply(frame, generation, lengths)
                if not done <= cursor.next_sequence <= sent:
                    raise TransferError('status cursor outside sent range; reset/reidentify')
                return cursor.next_sequence
            else:
                raise TransferError('unexpected reply during status recovery; reset/reidentify')
        raise TransferError('status reply absent after drained writes; reset/reidentify')

    def _readback(self, chunks, generation):
        total = 0
        for role, offset, payload, role_length in chunks:
            self._write(wire.encode_readback_query(
                generation, role, offset, len(payload), role_length))
            header = self._read(12)
            if header[:1] != b'r':
                raise TransferError('diagnostic read reply missing; reset/reidentify')
            length = int.from_bytes(header[10:12], 'little')
            if length != len(payload):
                raise TransferError('diagnostic read reply length mismatch; reset/reidentify')
            frame = header + self._read(length + 4)
            if wire.decode_readback_reply(
                    frame, generation, role, offset, len(payload)) != payload:
                raise TransferError('backing-SDRAM diagnostic bytes differ; no CPU release')
            total += len(payload)
        return total

    def load(self, images, *, diagnostic_readback=False, probe=None):
        if probe not in (None, 'bad_crc_retry', 'wrong_digest'):
            raise ValueError('unsupported bounded DMA probe')
        if probe == 'wrong_digest' and diagnostic_readback:
            raise ValueError('wrong-digest probe has no diagnostic readback')
        chunks = self._chunks(images)
        manifest = wire.encode_manifest(images)
        manifest_digests = None
        if probe == 'wrong_digest':
            manifest_digests = tuple(
                wire.crc128_n2p(images[role]) ^ (1 if role == 'firmware' else 0)
                for role in wire.ROLE_IDS)
            changed = bytearray(manifest)
            changed[10] ^= 1
            changed[-4:] = zlib.crc32(changed[:-4]).to_bytes(4, 'little')
            manifest = bytes(changed)
        lengths = {role: len(images[role]) for role in wire.ROLE_IDS}
        source_hashes = {role: hashlib.sha256(images[role]).hexdigest()
                         for role in wire.ROLE_IDS}
        self.identify_and_switch()
        self._write(manifest)
        opcode, reply = self._reply()
        if opcode != b'm':
            raise TransferError('manifest reply missing; reset/reidentify')
        generation, credits = wire.decode_manifest_reply(reply)
        if generation == 0 or credits != 2:
            raise TransferError('manifest rejected; reset/reidentify')
        write_started = self.port.clock()
        pending = deque()
        sent = done = 0
        retry_count = {}
        rejected_probe_frames = 0
        if probe == 'bad_crc_retry':
            role, offset, payload, length = chunks[0]
            bad = bytearray(wire.encode_write(role, 0, generation, offset,
                                               payload, length))
            bad[-1] ^= 1
            self._write(bytes(bad))
            opcode, frame = self._reply()
            if opcode != b'a' or wire.decode_write_reply(frame, generation) != (0, False):
                raise TransferError('probe prewrite rejection absent; reset/reidentify')
            if self._resolve_cursor(generation, lengths, 0, 0, deque()) != 0:
                raise TransferError('probe chunk was not uncommitted; reset/reidentify')
            rejected_probe_frames = 1
            self.retries += 1
        # Credit accounting reads the same transport clock at the two edges of
        # every zero-credit interval, so each wait is also zero-credit time and
        # all sums stay within payload_write_seconds.
        credit_wait_count = 0
        credit_wait_seconds = credit_wait_max_seconds = zero_credit_seconds = 0.0
        while done < len(chunks):
            while sent < len(chunks) and len(pending) < self.max_inflight:
                role, offset, payload, length = chunks[sent]
                self._write(wire.encode_write(role, sent, generation, offset, payload, length))
                pending.append(sent)
                sent += 1
            zero_credits = len(pending) == self.max_inflight
            credit_blocked = zero_credits and sent < len(chunks)
            if zero_credits:
                zero_started = self.port.clock()
            try:
                opcode, reply = self._reply()
                if opcode != b'a':
                    raise TransferError('write reply missing; reset/reidentify')
                sequence, committed = wire.decode_write_reply(reply, generation)
                if not pending or sequence != pending[0] or not committed:
                    raise TimeoutError('write result needs committed-status resolution')
                pending.popleft()
                done = sequence + 1
            except TimeoutError:
                previous_sent = sent
                next_sequence = self._resolve_cursor(generation, lengths, sent, done, pending)
                pending.clear()
                sent = done = next_sequence
                if done < previous_sent:
                    retry_count[done] = retry_count.get(done, 0) + 1
                    self.retries += 1
                    if retry_count[done] > 2:
                        raise TransferError('same uncommitted chunk rejected repeatedly; reset/reidentify')
            if zero_credits:
                interval = self.port.clock() - zero_started
                zero_credit_seconds += interval
                if credit_blocked:
                    credit_wait_count += 1
                    credit_wait_seconds += interval
                    credit_wait_max_seconds = max(credit_wait_max_seconds, interval)

        write_seconds = self.port.clock() - write_started
        if write_seconds <= 0:
            raise TransferError('transport clock did not advance during image transfer')
        verify_started = self.port.clock()
        self._write(wire.encode_verify_query(generation))
        opcode, reply = self._reply(VERIFY_SECONDS)
        verify_seconds = self.port.clock() - verify_started
        if opcode != b'v':
            raise TransferError('stored-SDRAM image verification reply missing')
        verified = wire.decode_verify_reply(reply, generation, images,
                                            manifest_digests=manifest_digests)
        if probe == 'wrong_digest':
            source_digests = tuple(wire.crc128_n2p(images[role])
                                   for role in wire.ROLE_IDS)
            if verified.verified or verified.actual != source_digests:
                raise TransferError('wrong-digest probe did not prove stored bytes and rejection')
        elif not verified.verified:
            raise TransferError('stored-SDRAM image verification failed; no CPU release')
        payload_bytes = sum(lengths.values())
        metrics = {'generation': generation, 'source_sha256': source_hashes,
                   'payload_bytes': payload_bytes, 'chunks': len(chunks),
                   'uart_tx_bytes': self.tx_bytes, 'uart_rx_bytes': self.rx_bytes,
                   'status_queries': self.status_queries, 'retries': self.retries,
                   'probe': probe, 'probe_rejected_frames': rejected_probe_frames,
                   'payload_write_seconds': write_seconds,
                   'payload_bytes_per_second': payload_bytes / write_seconds,
                   'credit_wait_count': credit_wait_count,
                   'credit_wait_seconds': credit_wait_seconds,
                   'credit_wait_max_seconds': credit_wait_max_seconds,
                   'credit_wait_fraction': credit_wait_seconds / write_seconds,
                   'zero_credit_seconds': zero_credit_seconds,
                   'verification_seconds': verify_seconds,
                   'hardware_scan_seconds': verified.scan_cycles / 12_500_000,
                   'write_controller_wait_cycles': verified.write_wait_cycles,
                   'scan_controller_wait_cycles': verified.scan_wait_cycles,
                   'linux_boot_proven': False}
        if probe == 'wrong_digest':
            # A rejected boot request is proven only after the full quiet window.
            # Keep a small guard for the write and transport deadline checks.
            if self.deadline - self.port.clock() < 0.52:
                raise TransferError('insufficient deadline for wrong-digest boot rejection probe')
            self._write(wire.encode_boot_request(generation))
            if self.deadline - self.port.clock() < 0.51:
                raise TransferError('insufficient deadline after boot request; reset/reidentify')
            quiet_deadline = self.port.clock() + 0.5
            guard_deadline = quiet_deadline + 0.01
            while self.port.clock() < quiet_deadline:
                if self.port.read(1, deadline=guard_deadline):
                    raise TransferError('failed digest produced a boot reply; reset/reidentify')
                remaining = quiet_deadline - self.port.clock()
                if remaining > 0:
                    self.port.sleep(min(0.001, remaining), deadline=guard_deadline)
            return dict(metrics, diagnostic_readback_bytes=0,
                        uart_tx_bytes=self.tx_bytes, uart_rx_bytes=self.rx_bytes,
                        elapsed_seconds=self.port.clock() - self.started,
                        expected_rejection=True, commit_transmitted=False)
        diagnostic_bytes = self._readback(chunks, generation) if diagnostic_readback else 0
        self._write(wire.encode_boot_request(generation))
        opcode, reply = self._reply()
        if opcode != b'g':
            raise TransferError('boot release reply missing; no commit token')
        wire.decode_boot_reply(reply, generation)
        self._write(wire.encode_boot_commit(generation))
        self.port.drain_tx(deadline=self._end(2))
        elapsed = self.port.clock() - self.started
        return dict(metrics, diagnostic_readback_bytes=diagnostic_bytes,
                    uart_tx_bytes=self.tx_bytes, uart_rx_bytes=self.rx_bytes,
                    elapsed_seconds=elapsed, expected_rejection=False,
                    commit_transmitted=True)
