"""Bounded raw shared-window write/readback/restore probe (wiki/tools/n2l-console/WORKBENCH.md).

One Session operation claims the bridge, proves the mailbox idle, saves a window
range, writes a seeded pattern with WRITE_BURST, reads it back with READ_BURST,
restores and re-reads the saved bytes, then releases. Nothing is retried or
replayed; any failure after the first window write leaves the durable guard
(holding the saved bytes) and quarantines the session.
"""
from dataclasses import dataclass
import hashlib
import re

from . import n2l_hostbridge_client as hb
from .n2l_live import ProtocolError
from .n2l_mailbox_transport import BridgeMemory, MAILBOX, WINDOW

WINDOW_BYTES = 65536
MAX_BYTES = 4096
BURST_BYTES = 4 * hb.BULK_WORDS
DEADLINE_SECONDS = 20
MAILBOX_CAPABILITY = 0x4d420100
USAGE = '/window-probe OFFSET BYTES SEED'
_NUMBER = re.compile(r'0x[0-9a-fA-F]{1,8}|[0-9]{1,10}')


class Refused(ValueError):
    """Refused before any window write; the bridge release was verified."""


@dataclass(frozen=True)
class Plan:
    offset: int
    length: int
    seed: int

    @property
    def address(self):
        return WINDOW + self.offset


def _number(text, name):
    if not _NUMBER.fullmatch(text):
        raise ValueError(f'{USAGE}: {name} must be decimal or 0x hex')
    return int(text, 0)


def read_plan(arguments):
    """Range and seed checks happen before any wire traffic."""
    if len(arguments) != 3:
        raise ValueError(USAGE)
    offset, length, seed = (_number(text, name) for text, name in zip(arguments, ('OFFSET', 'BYTES', 'SEED')))
    if offset % 4 or length % 4:
        raise ValueError(f'{USAGE}: OFFSET and BYTES must be word aligned')
    if not 4 <= length <= MAX_BYTES:
        raise ValueError(f'{USAGE}: BYTES must be 4..{MAX_BYTES}')
    if offset + length > WINDOW_BYTES:
        raise ValueError(f'{USAGE}: range must lie inside the {WINDOW_BYTES}-byte shared window')
    if seed >= 2**32:
        raise ValueError(f'{USAGE}: SEED must fit 32 bits')
    return Plan(offset, length, seed)


def pattern(seed, original):
    """SHA-256 counter stream; a word equal to the saved word is inverted so every word changes."""
    stream = b''.join(hashlib.sha256(b'n2l-window-probe' + seed.to_bytes(4, 'little') + i.to_bytes(4, 'little')).digest()
                      for i in range((len(original) + 31) // 32))
    out = bytearray()
    for i in range(0, len(original), 4):
        word = stream[i:i+4]
        out += bytes(b ^ 0xff for b in word) if word == original[i:i+4] else word
    return bytes(out)


def run(session, plan, publish):
    from .n2l_console import WrongMode

    def admission():
        if (session.status.mode != 'linux' or session.status.baud not in (115200, 500000, 2000000) or
                session.status.baud != session.t.baudrate):
            raise WrongMode('window probe requires checked idle Linux at the explicit supported owner baud')

    def operation():
        started = session.clock()
        deadline = started + DEADLINE_SECONDS
        memory = BridgeMemory(session, publish)
        written = False

        def in_time():
            if session.clock() >= deadline:
                raise ProtocolError('window probe deadline passed' + ('; window state unresolved' if written else ''))

        def transfer(data=None):
            """Write `data` or read plan.length bytes, one 256-byte burst at a time; seconds taken."""
            begin, out = session.clock(), bytearray()
            for offset in range(0, plan.length, BURST_BYTES):
                in_time()
                if data is None:
                    out += memory.read(plan.address + offset, min(BURST_BYTES, plan.length - offset))
                else:
                    memory.write(plan.address + offset, data[offset:offset+BURST_BYTES])
            return bytes(out), session.clock() - begin

        def mismatch(expected, actual):
            return next((i for i, (a, b) in enumerate(zip(expected, actual)) if a != b), min(len(expected), len(actual)))

        session._guest_begin('window-probe', window_offset=plan.offset, window_bytes=plan.length,
                             seed=plan.seed, phase='claiming')
        try:
            memory.claim()
            capability, before_status, before_seq = (memory.read32(MAILBOX + x) for x in (0, 4, 8))
            if capability != MAILBOX_CAPABILITY or before_status & 1:
                reason = ('mailbox capability unavailable' if capability != MAILBOX_CAPABILITY else
                          'mailbox pending: window owned by a Files/drop transaction')
                memory.release()
                session._guest_complete('window probe refused before any window write; bridge release verified')
                return {'refused': reason, 'mailbox_capability': capability, 'mailbox_status': before_status}
            original, save_seconds = transfer()
            if len(original) != plan.length:
                raise ProtocolError('window save short read')
            probe = pattern(plan.seed, original)
            # Durable before the first write: recovery needs the exact saved bytes.
            session.guest_guard.update(phase='window-written-or-unknown', original_hex=original.hex(),
                                       original_sha256=hashlib.sha256(original).hexdigest(),
                                       pattern_sha256=hashlib.sha256(probe).hexdigest())
            written = True
            _, write_seconds = transfer(probe)
            readback, read_seconds = transfer()
            if readback != probe:
                raise ProtocolError(f'pattern readback mismatch at byte {mismatch(probe, readback)}; no restore or replay')
            _, restore_write_seconds = transfer(original)
            restored, restore_read_seconds = transfer()
            if restored != original:
                raise ProtocolError(f'restore readback mismatch at byte {mismatch(original, restored)}; window unresolved')
            after_status, after_seq = memory.read32(MAILBOX + 4), memory.read32(MAILBOX + 8)
            if after_status & 1 or after_seq != before_seq:
                raise ProtocolError('mailbox SEQ/STATUS changed during the probe; window ownership unproven')
            memory.release()
            session._guest_complete('pattern readback, restore readback and bridge release verified')
            session._bridge_presence = session._bridge_provenance()
            result = dict(address=f'0x{plan.address:08x}', offset=plan.offset, bytes=plan.length, seed=plan.seed,
                          bursts=(plan.length + BURST_BYTES - 1) // BURST_BYTES,
                          original_sha256=hashlib.sha256(original).hexdigest(),
                          pattern_sha256=hashlib.sha256(probe).hexdigest(),
                          save_seconds=save_seconds, write_seconds=write_seconds, read_seconds=read_seconds,
                          restore_seconds=restore_write_seconds + restore_read_seconds,
                          restore_write_seconds=restore_write_seconds, restore_read_seconds=restore_read_seconds,
                          mailbox_seq=before_seq, mailbox_status_before=before_status,
                          mailbox_status_after=after_status, request_packets=memory.exchange.packets_sent,
                          elapsed_seconds=session.clock() - started, released=True, bridge_version=hb.VERSION)
            session.event('window-probe-verified', **result)
            return result
        except BaseException as exc:
            session.status.mode = 'unknown'
            session._bridge_presence = None
            session.event('window-probe-unresolved', error=str(exc), window_written=written,
                          record=str(session.guest_guard.path))
            publish('quarantine', ('Window probe outcome unresolved after a window write; guard retained with the saved bytes'
                                   if written else 'Window probe outcome unresolved; guard retained') + '; no replay')
            raise

    result = session._operation(operation, admission=admission)
    if 'refused' in result:
        # Outside the operation: a checked refusal leaves Linux and the session healthy.
        raise Refused('window probe refused: ' + result['refused'] + '; no window write, bridge released')
    return result
