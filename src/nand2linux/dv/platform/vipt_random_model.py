"""Constrained-random Sv32 data-side programs and their reference model.

Pure Python (no cocotb), used by test_vipt_random (platform DV.md "Data-side
VIPT and late faults"). A seeded generator draws a page table (24 virtual
4 KiB pages of S-mode data space onto 6 physical frames, synonyms included,
with random V/R/W/U/A/D bits, invalid and access-faulting entries) and a
straight-line sequence of loads, stores (all widths), amoadd/amoswap,
lr/sc pairs, PTE remaps (each followed by sfence.vma), CSR writes and
multiplies, at random aligned or misaligned addresses. The model executes
the same sequence with the RISC-V Sv32 rules this core implements (S-mode,
SUM = MXR = 0, Svade: A/D are never set by hardware) and predicts every
retired load value, store, trap (pc, cause, mtval) and the lr/sc outcome.
"""
import random

VA_BASE = 0x40000000
PAGES = 24
FRAMES = [0x6000 + 0x1000 * i for i in range(6)]
FAULT_FRAME = 0x20000                  # outside the fixture's 64 KiB: access fault
PAGE_L0 = 0x5000
LOG = 0x3000
V, R, W, X, U, A, D = 1, 2, 4, 8, 16, 64, 128

LOAD_OPS = {'lw': (4, True), 'lh': (2, True), 'lhu': (2, False), 'lb': (1, True), 'lbu': (1, False)}
STORE_OPS = {'sw': 4, 'sh': 2, 'sb': 1}


def leaf(frame, flags):
    return ((frame >> 12) << 10) | flags


def random_flags(rng):
    roll = rng.random()
    if roll < 0.06:
        return 0                                    # invalid
    if roll < 0.09:
        return V | W | A | D                         # reserved W without R
    flags = V | R | A | D
    if rng.random() < 0.85:
        flags |= W
    if rng.random() < 0.06:
        flags &= ~A
    if rng.random() < 0.10:
        flags &= ~D
    if rng.random() < 0.05:
        flags |= U
    return flags


class Program:
    """A generated program: page table, initial words, op list, assembly."""

    def __init__(self, seed, length=160):
        rng = random.Random(seed)
        self.seed = seed
        self.ptes = {}
        for page in range(PAGES):
            frame = FAULT_FRAME if rng.random() < 0.04 else rng.choice(FRAMES)
            self.ptes[page] = leaf(frame, random_flags(rng))
        # pages 0 and 1 always usable (an anchor for reservations and remaps)
        self.ptes[0] = leaf(FRAMES[0], V | R | W | A | D)
        self.ptes[1] = leaf(FRAMES[0], V | R | W | A | D)
        self.ops = []
        self.init_words = {}
        offsets = [rng.randrange(0, 64) * 4 for _ in range(6)]
        for _ in range(length):
            kind = rng.choices(['load', 'store', 'amo', 'lrsc', 'remap', 'csr', 'mul'],
                               [30, 30, 8, 6, 4, 4, 4])[0]
            page = rng.randrange(PAGES)
            offset = rng.choice(offsets) + (rng.choice([1, 2, 3]) if rng.random() < 0.08 else 0)
            va = VA_BASE + page * 0x1000 + offset
            value = rng.getrandbits(32)
            if kind == 'load':
                self.ops.append(('load', rng.choice(list(LOAD_OPS)), va, value))
            elif kind == 'store':
                self.ops.append(('store', rng.choice(list(STORE_OPS)), va, value))
            elif kind == 'amo':
                self.ops.append(('amo', rng.choice(['amoadd.w', 'amoswap.w']), va, value))
            elif kind == 'lrsc':
                self.ops.append(('lrsc', 'lr/sc', va, value))
            elif kind == 'remap':
                frame = FAULT_FRAME if rng.random() < 0.04 else rng.choice(FRAMES)
                self.ops.append(('remap', 'remap', page, leaf(frame, random_flags(rng))))
            elif kind == 'csr':
                self.ops.append(('csr', 'csrr', va, value))
            else:
                self.ops.append(('mul', 'mul', va, value))
        for frame in FRAMES:
            for offset in sorted(set(o & ~3 for o in offsets)) + [(o & ~3) + 4 for o in offsets]:
                self.init_words[frame + offset] = rng.getrandbits(32)

    def assembly(self):
        lines = ['    la t0, mhandler', '    csrw mtvec, t0', f'    li t0, {LOG}', '    sw zero, 0(t0)',
                 '    li t0, 0x4000', '    li t1, 0xcf', '    sw t1, 0(t0)',
                 f'    li t1, {((PAGE_L0 >> 12) << 10) | 1:#x}', '    sw t1, 0x400(t0)',
                 f'    li t0, {PAGE_L0}']
        for page, pte in sorted(self.ptes.items()):
            lines += [f'    li t1, {pte:#x}', f'    sw t1, {4 * page}(t0)']
        for address, word in sorted(self.init_words.items()):
            lines += [f'    li t0, {address:#x}', f'    li t1, {word:#x}', '    sw t1, 0(t0)']
        lines += ['    csrw sscratch, zero',
                  '    li t0, 0x80000004', '    csrw satp, t0', '    sfence.vma', '    li t0, 0x800',
                  '    csrw mstatus, t0', '    la t0, s_code', '    csrw mepc, t0', '    mret', 's_code:']
        for index, (kind, op, a, b) in enumerate(self.ops):
            label = f'op{index}'
            if kind == 'load':
                lines += [f'    li t0, {a:#x}', f'{label}:', f'    {op} t2, 0(t0)']
            elif kind == 'store':
                lines += [f'    li t0, {a:#x}', f'    li t1, {b:#x}', f'{label}:', f'    {op} t1, 0(t0)']
            elif kind == 'amo':
                lines += [f'    li t0, {a:#x}', f'    li t1, {b:#x}', f'{label}:', f'    {op} t2, t1, (t0)']
            elif kind == 'lrsc':
                lines += [f'    li t0, {a:#x}', f'    li t1, {b:#x}', f'{label}:', '    lr.w t2, (t0)',
                          f'{label}s:', '    sc.w t3, t1, (t0)']
            elif kind == 'remap':
                lines += [f'    li t0, {PAGE_L0 + 4 * a:#x}', f'    li t1, {b:#x}', f'{label}:',
                          '    sw t1, 0(t0)', '    sfence.vma']
            elif kind == 'csr':
                lines += [f'    li t0, {a:#x}', f'    li t1, {b:#x}', f'{label}:', '    lw t2, 0(t0)',
                          '    csrw sscratch, t1']
            else:
                lines += [f'    li t0, {a:#x}', f'    li t1, {b:#x}', f'{label}:', '    mul t2, t1, t1']
        lines += ['    j pass_end']
        return '\n'.join(lines) + '\n'

    def labels(self):
        names = []
        for index, (kind, _, _, _) in enumerate(self.ops):
            names.append(f'op{index}')
            if kind == 'lrsc':
                names.append(f'op{index}s')
        return names


class Model:
    """Executes a Program's ops: expected traps and per-op effects."""

    def __init__(self, program):
        self.ptes = dict(program.ptes)
        self.memory = {}
        for address, word in program.init_words.items():
            for byte in range(4):
                self.memory[address + byte] = (word >> (8 * byte)) & 0xff
        self.reservation = None
        self.traps = []           # (label, cause, tval)
        self.trap_sscratch = []   # sscratch at each trap's entry
        self.sscratch = 0
        self.loads = []           # (label, rf value)
        self.stores = []          # (label, va, byte_count, value)

    def translate(self, va, write):
        """Physical address, or ('fault', cause) for a page/access fault."""
        pte = self.ptes[(va - VA_BASE) >> 12]
        page_fault = 15 if write else 13
        if not pte & V or (pte & W and not pte & R):
            return None, page_fault
        if not pte & R or pte & U or not pte & A or (write and (not pte & W or not pte & D)):
            return None, page_fault
        frame = (pte >> 10) << 12
        if frame not in FRAMES:
            return None, 7 if write else 5
        return frame | (va & 0xfff), None

    def read(self, pa, size):
        return sum(self.memory.get(pa + i, 0) << (8 * i) for i in range(size))

    def write(self, pa, size, value):
        for i in range(size):
            self.memory[pa + i] = (value >> (8 * i)) & 0xff

    def access(self, label, va, size, write, atomic=False):
        if va % size:
            self.traps.append((label, (6 if write else 4), va))
            self.trap_sscratch.append(self.sscratch)
            self.reservation = None
            return None
        pa, cause = self.translate(va, write)
        if cause is not None:
            self.traps.append((label, cause, va))
            self.trap_sscratch.append(self.sscratch)
            self.reservation = None
            return None
        return pa

    def run(self, program):
        for index, (kind, op, a, b) in enumerate(program.ops):
            label = f'op{index}'
            if kind == 'load':
                size, signed = LOAD_OPS[op]
                pa = self.access(label, a, size, False)
                if pa is not None:
                    value = self.read(pa, size)
                    if signed and value >> (8 * size - 1):
                        value -= 1 << (8 * size)
                    self.loads.append((label, value & 0xffffffff))
            elif kind == 'store':
                size = STORE_OPS[op]
                pa = self.access(label, a, size, True)
                if pa is not None:
                    self.write(pa, size, b)
                    self.stores.append((label, a, size, b & ((1 << (8 * size)) - 1)))
                    self.reservation = None
            elif kind == 'amo':
                pa = self.access(label, a, 4, True, atomic=True)
                if pa is not None:
                    old = self.read(pa, 4)
                    new = (old + b) & 0xffffffff if op == 'amoadd.w' else b
                    self.write(pa, 4, new)
                    self.loads.append((label, old))
                    self.stores.append((label, a, 4, new))
                    self.reservation = None
            elif kind == 'lrsc':
                pa = self.access(label, a, 4, False, atomic=True)
                if pa is not None:
                    self.loads.append((label, self.read(pa, 4)))
                    self.reservation = pa
                pa_sc = self.access(label + 's', a, 4, True, atomic=True)
                if pa_sc is not None:
                    success = self.reservation == pa_sc
                    if success:
                        self.write(pa_sc, 4, b)
                        self.stores.append((label + 's', a, 4, b))
                    self.loads.append((label + 's', 0 if success else 1))
                    self.reservation = None
            elif kind == 'remap':
                self.ptes[a] = b
                self.stores.append((label, PAGE_L0 + 4 * a, 4, b))
                self.reservation = None
            elif kind == 'csr':
                # the guard case: a CSR write right behind a load of any
                # outcome; a faulting load traps before it (the handler logs
                # sscratch, then resumes at the csrw)
                pa = self.access(label, a, 4, False)
                if pa is not None:
                    self.loads.append((label, self.read(pa, 4)))
                self.sscratch = b
        return self
