"""Architectural snapshot bundles for the n2l performance regression.

Owner: wiki/src/nand2linux/perf/HAS.md "Snapshots". n2l_perf_snapshot.svh
writes snap_<n>.state (text) and snap_<n>.mem (records) at a clean boundary of
a reset boot. This module parses the state, builds the restore stub that runs
from the DT-reserved 4 KiB boot window at the 0x8000_0000 reset vector, and
checks a restored.state dump against the snapshot.

The stub (M-mode, caches cold) restores the UART, PLIC, CLINT, PMON and CSR
state, loads x1..x31 from a table and executes mret into the snapshot
privilege at the snapshot PC. The snapshot privilege is never machine, so
mepc and mstatus.MPP/MPIE/MPRV are architecturally dead at the boundary: the
next machine trap overwrites them before any read. mret leaves them at the
target PC and U/1/0, and the continuity check ignores exactly those fields.
"""
from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

from src.nand2doom.dv.core.rv32im_model import encode_csr, encode_i, encode_s, load_immediate

SCHEMA = 'n2l-perf-snapshot/1'
RAM_BASE = 0x8000_0000
WINDOW_BYTES = 0x1000            # regions.bootrom: reserved no-map in the DTB
RUN_TAG = 0x5255_4E00
MRET = 0x3020_0073
SPIN = 0x0000_006F               # jal x0, 0
T0, T1, BASE = 5, 6, 31

CLINT = 0x0200_0000
PLIC = 0x0C00_0000
UART = 0x1000_0000
PLIC_SOURCES = 7
PLIC_CONTEXTS = 2

CSR_ADDR = {
    'medeleg': 0x302, 'mideleg': 0x303, 'mie': 0x304, 'mcounteren': 0x306,
    'scounteren': 0x106, 'stvec': 0x105, 'sscratch': 0x140, 'sepc': 0x141, 'scause': 0x142,
    'stval': 0x143, 'satp': 0x180, 'mscratch': 0x340, 'mcause': 0x342, 'mtval': 0x343,
    'mip': 0x344, 'n2l_lfsr': 0x7C0, 'mcountinhibit': 0x320,
}
MSTATUS, MEPC, MTVEC = 0x300, 0x341, 0x305
MCYCLE, MCYCLEH, MINSTRET, MINSTRETH = 0xB00, 0xB80, 0xB02, 0xB82
MSTATUS_MIE, MSTATUS_MPIE, MSTATUS_MPP, MSTATUS_MPRV = 1 << 3, 1 << 7, 3 << 11, 1 << 17

# Restored-state comparison classes (see the module docstring and HAS).
DEAD_FIELDS = ('csr.mepc',)
DEAD_MSTATUS_BITS = MSTATUS_MPIE | MSTATUS_MPP | MSTATUS_MPRV
# Free-running state that keeps counting while the stub runs: compared with
# a tolerance in cycles (the stub executes a few hundred instructions cold).
APPROX_FIELDS = ('csr.mcycle', 'clint.mtime', 'csr.n2l_lfsr') + tuple(f'pmon.count{i}' for i in range(4))
IGNORED_FIELDS = ('cycle', 'retire_count', 'pc_source', 'csr.mcycleh', 'atomic.reservation',
                  'uart.thre_int')
APPROX_TOLERANCE = 20_000


def parse_state(path):
    state = {}
    for line in Path(path).read_text().splitlines():
        key, value = line.split()
        state[key] = int(value, 16)
    return state


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as source:
        for chunk in iter(lambda: source.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


class Stub:
    def __init__(self):
        self.words = []

    def li(self, rd, value):
        self.words += load_immediate(rd, value)

    def csrw(self, csr, value):
        self.li(T0, value)
        self.words.append(encode_csr(csr, T0, 1, 0))

    def store(self, address, value, width=4):
        self.li(T1, address)
        self.li(T0, value)
        self.words.append(encode_s(0, T0, T1, 2 if width == 4 else 0))


# Instructions retiring after the minstret write up to and including mret
# (li of the table base, 31 loads, mret). The csrw itself is not counted: the
# written value is the count of the instructions before the next one. The
# continuity check (restored.state minstret == snapshot minstret) enforces it.
INSTRET_AFTER_WRITE = 2 + 31 + 1
MCOUNTINHIBIT_IR = 1 << 2


def build_stub(state):
    """Return (stub words for the whole 4 KiB window, GPR table byte offset)."""
    s = Stub()
    # A trap while restoring spins at the window's last word (diagnosable stall).
    s.csrw(MTVEC, RAM_BASE + WINDOW_BYTES - 4)
    # UART: divisor latch, line control, FIFO control (clears FIFOs), modem, scratch, IER.
    s.store(UART + 3, 0x80, 1)
    s.store(UART + 0, state['uart.dll'], 1)
    s.store(UART + 1, state['uart.dlm'], 1)
    s.store(UART + 3, state['uart.lcr'] & 0x7F, 1)
    s.store(UART + 2, (state['uart.fifo_en'] & 1) | 0x06 | ((state['uart.rx_trigger'] & 3) << 6), 1)
    s.store(UART + 4, state['uart.mcr'], 1)
    s.store(UART + 7, state['uart.scr'], 1)
    s.store(UART + 1, state['uart.ier'], 1)
    if state['uart.lcr'] & 0x80:
        s.store(UART + 3, state['uart.lcr'], 1)
    # PLIC priorities, enables and thresholds.
    for src in range(1, PLIC_SOURCES + 1):
        s.store(PLIC + 4 * src, state[f'plic.priority{src}'])
    for ctx in range(PLIC_CONTEXTS):
        s.store(PLIC + 0x2000 + 0x80 * ctx, state[f'plic.enable{ctx}'] << 1)
        s.store(PLIC + 0x20_0000 + 0x1000 * ctx, state[f'plic.threshold{ctx}'])
    # CLINT: msip, then mtimecmp without a spurious match.
    s.store(CLINT, state['clint.msip'])
    s.store(CLINT + 0x4004, 0xFFFF_FFFF)
    s.store(CLINT + 0x4000, state['clint.mtimecmp'] & 0xFFFF_FFFF)
    s.store(CLINT + 0x4004, state['clint.mtimecmp'] >> 32)
    # PMON selectors and counts.
    for i in range(4):
        s.csrw(0x323 + i, state[f'pmon.event{i}'])
        s.csrw(0xB83 + i, state[f'pmon.count{i}'] >> 32)
        s.csrw(0xB03 + i, state[f'pmon.count{i}'] & 0xFFFF_FFFF)
    for name, csr in CSR_ADDR.items():
        s.csrw(csr, state[f'csr.{name}'])
    s.csrw(MCYCLEH, state['csr.mcycleh'])
    s.csrw(MCYCLE, state['csr.mcycle'])
    s.store(CLINT + 0xBFFC, state['clint.mtime'] >> 32)
    s.store(CLINT + 0xBFF8, state['clint.mtime'] & 0xFFFF_FFFF)
    mstatus = state['csr.mstatus'] & ~(MSTATUS_MIE | MSTATUS_MPIE | MSTATUS_MPP | MSTATUS_MPRV)
    mstatus |= (state['priv'] & 3) << 11
    if state['csr.mstatus'] & MSTATUS_MIE:
        mstatus |= MSTATUS_MPIE
    s.csrw(MEPC, state['pc'])
    s.csrw(MSTATUS, mstatus)
    s.csrw(MTVEC, state['csr.mtvec'])
    # mcountinhibit (restored above) is in force for the rest of the stub: with
    # IR set minstret does not advance, so the snapshot value is written as is.
    inhibited = bool(state['csr.mcountinhibit'] & MCOUNTINHIBIT_IR)
    instret = ((state['csr.minstreth'] << 32) | state['csr.minstret']) - (0 if inhibited else INSTRET_AFTER_WRITE)
    s.csrw(MINSTRETH, (instret >> 32) & 0xFFFF_FFFF)
    s.csrw(MINSTRET, instret & 0xFFFF_FFFF)
    # x1..x30 from the table, the table base register last, then mret.
    base_at = len(s.words)
    s.li(BASE, RAM_BASE)
    for reg in range(1, 31):
        s.words.append(encode_i(4 * (reg - 1), BASE, 2, reg, 0x03))
    s.words.append(encode_i(4 * 30, BASE, 2, BASE, 0x03))
    s.words.append(MRET)
    table_at = 4 * len(s.words)
    patch = load_immediate(BASE, RAM_BASE + table_at)
    assert len(patch) == 2
    s.words[base_at:base_at + 2] = patch
    s.words += [state[f'x{r}'] for r in range(1, 32)]
    if 4 * len(s.words) > WINDOW_BYTES - 4:
        raise ValueError('restore stub exceeds the reserved boot window')
    words = s.words + [0] * ((WINDOW_BYTES - 4) // 4 - len(s.words)) + [SPIN]
    return words, table_at


def write_records(path, words, offset=0):
    with open(path, 'wb') as out:
        out.write(struct.pack('<III', RUN_TAG, offset, len(words)))
        out.write(struct.pack(f'<{len(words)}I', *words))


def compare_restored(snapshot, restored):
    """Exact, dead, approximate and ignored classes; returns (ok, report)."""
    report = {'exact_mismatch': {}, 'approximate': {}, 'dead': {}}
    for key, value in snapshot.items():
        got = restored.get(key)
        if key in IGNORED_FIELDS:
            continue
        if key in DEAD_FIELDS:
            report['dead'][key] = [hex(value), hex(got)]
            continue
        if key == 'csr.mstatus':
            if (value ^ got) & ~DEAD_MSTATUS_BITS:
                report['exact_mismatch'][key] = [hex(value), hex(got)]
            continue
        if key in APPROX_FIELDS:
            report['approximate'][key] = got - value
            continue
        if got != value:
            report['exact_mismatch'][key] = [hex(value), hex(got)]
    ok = not report['exact_mismatch'] and all(
        abs(delta) <= APPROX_TOLERANCE for key, delta in report['approximate'].items()
        if key != 'csr.n2l_lfsr')
    return ok, report


def bundle(directory, index, meta):
    """Collect snap_<index>.{state,mem} into a bundle directory with identity."""
    directory = Path(directory)
    state = parse_state(directory / f'snap_{index}.state')
    meta = dict(meta, schema=SCHEMA, index=index, pc=state['pc'], priv=state['priv'],
                cycle=state['cycle'], instret=(state['csr.minstreth'] << 32) | state['csr.minstret'],
                mem_sha256=sha256(directory / f'snap_{index}.mem'))
    (directory / f'snap_{index}.json').write_text(json.dumps(meta, indent=2, sort_keys=True) + '\n')
    return meta


def check_identity(meta, expected):
    """Reject a snapshot whose image/config identity differs from this run's."""
    if meta.get('schema') != SCHEMA:
        raise ValueError(f'snapshot schema {meta.get("schema")!r} != {SCHEMA}')
    for key, value in expected.items():
        if meta.get('identity', {}).get(key) != value:
            raise ValueError(f'snapshot identity mismatch: {key} {meta.get("identity", {}).get(key)!r} != {value!r}')
