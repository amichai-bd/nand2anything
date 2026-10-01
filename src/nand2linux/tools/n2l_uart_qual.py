"""One TUI-owned Linux console-path byte qualification transaction.

The guest helper owns raw foreground PTY mode only between READY and DONE.
A receive ACK credits one more host burst: eight bytes for RX-only, 32 for duplex.
Duplex interleaves four TX and RX bytes inside one owned native request.
Any mismatch leaves the Session faulted and its durable guest quarantine
intact; nothing is replayed.
"""
from __future__ import annotations

import re


BURST = 32
RX_BURST = 8
ACK = b'\x06'
MODES = ('rx', 'tx', 'duplex')


def command_budget_seconds(count: int) -> float:
    """Bound the shell transaction beyond the guest's count-scaled deadline."""
    return 45.0 + count * 0.040


def pattern(seed: int, count: int) -> bytes:
    state = seed
    result = bytearray()
    for _ in range(count):
        state ^= state << 13 & 0xffffffff
        state ^= state >> 17
        state ^= state << 5 & 0xffffffff
        state &= 0xffffffff
        result.append(state & 0xff)
    return bytes(result)


def terminal_safe_pattern(seed: int, count: int) -> bytes:
    """Seeded printable guest output that cannot query the mirrored Linux VT."""
    return bytes(32 + value % 95 for value in pattern(seed, count))


def validate(helper: str, sha256: str, mode: str, count: int, seed: int):
    parts = helper.split('/')
    if (not re.fullmatch(r'/tmp/[A-Za-z0-9._/-]+/uart_qual', helper)
            or any(part in ('', '.', '..') for part in parts[2:])):
        raise ValueError('uart_qual must be a plain /tmp/.../uart_qual path')
    if not re.fullmatch(r'[0-9a-f]{64}', sha256):
        raise ValueError('uart_qual requires its exact lowercase SHA256')
    if mode not in MODES or type(count) is not int or not 1 <= count <= 65536:
        raise ValueError('mode rx|tx|duplex and count 1..65536 required')
    if type(seed) is not int or not 1 <= seed <= 0xffffffff:
        raise ValueError('seed must be 1..4294967295')


def _read_exact(session, count: int, deadline: float) -> bytes:
    data = bytearray()
    while len(data) < count:
        session._check_stop()
        if session.clock() >= deadline:
            session.fault(f'UART qualification deadline after {len(data)}/{count} bytes')
        if not session._pending:
            # Native duplex must receive its own guest bytes. Never prefetch
            # beyond the exact command echo or READY boundary into _pending.
            chunk = session._read_chunk(deadline, size=min(256, count-len(data)))
            if not chunk:
                session.sleep(0.001)
                continue
            session._pending = chunk
        n = min(count - len(data), len(session._pending))
        data += session._pending[:n]
        session._pending = session._pending[n:]
    return bytes(data)


def _send_burst(session, data: bytes, deadline: float):
    session._check_stop()
    if not hasattr(session.t, 'write_dma'):
        session.fault('direct UART qualification requires bounded native bulk write')
    stop = min(deadline, session.clock() + 0.5)
    count = session.t.write_dma(data, deadline=stop)
    if type(count) is int and 0 < count <= len(data):
        session.tx.write(data[:count]); session.tx.flush()
    if count != len(data) or session.clock() >= stop:
        session.fault('direct UART qualification short or late write; no replay')


def _duplex_burst(session, outbound: bytes, expected: bytes, deadline: float,
                  *, offset: int = 0) -> int:
    session._check_stop()
    if not hasattr(session.t, 'duplex_uart'):
        session.fault('direct UART duplex requires bounded native interleaved transfer')
    stop = min(deadline, session.clock() + 1.6)
    try:
        received, overlap = session.t.duplex_uart(outbound, deadline=stop)
    except Exception:
        # Native Q may have accepted a prefix and observed guest bytes before
        # failing. Record that exact one-way receipt; never ask Q to retry it.
        receipt = getattr(session.t, 'last_duplex_receipt', None)
        if isinstance(receipt, dict):
            sent, actual = receipt.get('sent'), receipt.get('received')
            if type(sent) is int and 0 <= sent <= len(outbound):
                session.tx.write(outbound[:sent]); session.tx.flush()
            if type(actual) is bytes:
                session._retain(actual)
                oracle = expected
                matched = 0
                while matched < min(len(actual), len(oracle)) and actual[matched] == oracle[matched]:
                    matched += 1
                session.event('uart-duplex-failed-receipt', sent=sent,
                              native_fault=receipt.get('native_fault'),
                              received=len(actual), matched_prefix=matched,
                              expected_byte=(oracle[matched] if matched < len(oracle) else None),
                              actual_byte=(actual[matched] if matched < len(actual) else None))
        raise
    session.tx.write(outbound); session.tx.flush()
    session._check_stop()
    if session.clock() >= stop or type(received) is not bytes or type(overlap) is not int:
        session.fault('direct UART duplex short or late; no replay')
    session._retain(received)
    if received != expected:
        matched = 0
        while matched < min(len(received), len(expected)) and received[matched] == expected[matched]:
            matched += 1
        session.event('uart-duplex-byte-mismatch', offset=offset + matched,
                      matched_prefix=matched, received=len(received),
                      expected_byte=expected[matched] if matched < len(expected) else None,
                      actual_byte=received[matched] if matched < len(received) else None)
        session.fault('direct UART duplex byte mismatch')
    if not 0 <= overlap <= max(0, len(outbound) - min(4, len(outbound))):
        session.fault('invalid direct UART duplex overlap witness')
    if _read_exact(session, 1, deadline) != ACK:
        session.fault('direct UART duplex acknowledgement mismatch')
    return overlap


def execute(session, helper: str, sha256: str, mode: str, count: int, seed: int):
    """Scoreboard both wire directions and return counts only after shell proof."""
    validate(helper, sha256, mode, count, seed)
    session._guard()
    if session.status.mode != 'linux':
        raise ValueError('direct UART qualification requires verified Linux shell')
    if session.t.baudrate != 2000000 or session.status.baud != 2000000:
        raise ValueError('direct UART qualification requires the verified 2 Mbaud session')

    def operation():
        if session._pending:
            session.fault('unconsumed bytes before UART qualification')
        verified = session._command(f'sha256sum {helper}', 'uart-hash', 10)
        # _command consumes the marker's leading newline. A real tty's CRLF
        # hash line leaves exactly one normalized LF in the returned body.
        if verified != f'{sha256}  {helper}\n'.encode():
            session.fault('UART qualification helper SHA256 mismatch')
        session._guest_begin('uart-qual', helper=helper, sha256=sha256, mode=mode, count=count, seed=seed)
        expected_rx = pattern(seed, count)
        tx_seed = seed ^ 0xa5c39e71
        expected_tx = (terminal_safe_pattern(tx_seed, count) if mode == 'duplex'
                       else pattern(tx_seed, count))
        stats = {'mode': mode, 'count': count, 'seed': seed, 'helper_sha256': sha256, 'host_to_guest': 0,
                 'guest_to_host': 0, 'wire_baud': session.t.baudrate,
                 'host_unsent_guest_bytes': 0}

        def transfer(echo: bytes, deadline: float):
            if _read_exact(session, len(echo), deadline) != echo:
                session.fault('UART qualification command echo mismatch')
            ready = f'N2Q_READY {mode} {count} {seed}\n'.encode()
            if _read_exact(session, len(ready), deadline) != ready:
                session.fault('UART qualification READY mismatch')
            started = session.clock()
            # RX-only credits never expose more than half of the 16-byte
            # hardware FIFO before the guest confirms that it consumed them.
            burst = RX_BURST if mode == 'rx' else BURST
            for offset in range(0, count, burst):
                width = min(burst, count - offset)
                if mode == 'duplex':
                    stats['host_unsent_guest_bytes'] += _duplex_burst(
                        session, expected_rx[offset:offset + width],
                        expected_tx[offset:offset + width], deadline, offset=offset)
                    stats['host_to_guest'] += width
                    stats['guest_to_host'] += width
                elif mode != 'tx':
                    _send_burst(session, expected_rx[offset:offset + width], deadline)
                    stats['host_to_guest'] += width
                if mode == 'tx':
                    actual = _read_exact(session, width, deadline)
                    if actual != expected_tx[offset:offset + width]:
                        session.fault(f'UART qualification guest TX mismatch at offset {offset}')
                    stats['guest_to_host'] += width
                if mode == 'rx' and _read_exact(session, 1, deadline) != ACK:
                    session.fault(f'UART qualification guest RX acknowledgement failed at offset {offset}')
            # The guest restores its tty settings before DONE. ONLCR may add a
            # carriage return; any other character or count fails the proof.
            done = session._read_until(b'\n', deadline, cap=80)
            match = re.fullmatch(rb'N2Q_DONE (\d+) (\d+) (\d+)\r?\n', done)
            if (match is None or int(match[1]) != stats['host_to_guest'] or
                    int(match[2]) != stats['guest_to_host'] or
                    int(match[3]) != 0):
                session.fault('UART qualification DONE/count/status mismatch')
            stats['seconds'] = round(session.clock() - started, 6)
            stats['useful_bytes_per_second'] = round((stats['host_to_guest'] + stats['guest_to_host']) /
                                                     max(stats['seconds'], 0.000001), 1)
            # The command's exact nonce status and prompt remain to be parsed
            # by _command. Its echo has already been consumed above.
            return b'', deadline

        body = session._command(f'{helper} {mode} {count} {seed}', 'uart-qual',
                                command_budget_seconds(count),
                                continuation=transfer)
        if body:
            session.fault('unexpected UART qualification command body')
        # _command stops at the exact prompt and retains any bytes from the
        # same native read. An unexplained suffix must never clear the guest
        # quarantine. Also require a short quiet interval for a delayed tail.
        if session._pending:
            session.fault('unexplained bytes after UART qualification prompt')
        quiet_end = session.clock() + 0.1
        while session.clock() < quiet_end:
            # The native read is nonblocking at the UART but has its own
            # bounded WSL receipt latency; do not call it with a deadline
            # that expires merely because the quiet interval just ended.
            if session._read_chunk(session.clock() + 2.1):
                session.fault('unexplained late bytes after UART qualification prompt')
            session.sleep(0.001)
        session._guest_complete('exact READY, bytes, ACKs, DONE, shell status and prompt')
        session.event('uart-qual-pass', **stats)
        return stats

    return session._operation(operation)
