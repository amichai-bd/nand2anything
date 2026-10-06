"""Fixed RV32 kernels for issue175; measured only on the cached SoC.

No compiler dependency. Each image starts from reset, initializes registers,
optionally warms source/control data, and executes one bounded loop. ROI PCs
exclude setup and subsequent coherent host readback. Include a drain cost separately in
simulation: retirement of posted stores does not prove their fills completed.
"""
import hashlib
from pathlib import Path

from src.nand2linux.dv.reset.rv32_words import addi, bne, jal, li32, lw, sw

BASE = 0x80000000
DEST = BASE + 0x4000
SOURCE = BASE + 0x8000
KINDS = ('cold_zero', 'mixed_store', 'forward_load', 'cold_copy', 'hot_control')


def build(kind, lines=16):
    assert kind in KINDS, kind
    assert 4 <= lines <= 32, lines
    initial = {DEST+4*i: 0xBAD00000+i for i in range(lines*4)}
    initial.update({SOURCE+4*i: 0x13570000+i for i in range(lines*4)})
    words = []
    words += li32('s0', DEST)
    words += li32('s1', SOURCE)
    words += li32('t0', 0x24681357)
    words += [addi('s2', 'zero', 0)]
    # These reads populate only the intended warm side. Copy destination stays
    # cold; the control uses exactly the same ROI as forward_load.
    if kind in ('cold_copy', 'hot_control'):
        pointer = 's1' if kind == 'cold_copy' else 's0'
        words += [lw('t2', pointer, 16*i) for i in range(lines)]
    count = lines*4 if kind in ('cold_zero', 'cold_copy') else lines
    words += [addi('t1', 'zero', count)]
    roi_start = BASE+4*len(words)
    if kind == 'cold_zero':
        words += [sw('zero', 's0', 0)]
    elif kind == 'cold_copy':
        words += [lw('t0', 's1', 0), sw('t0', 's0', 0), addi('s1', 's1', 4)]
    else:
        words += [sw('t0', 's0', 0)]
        if kind in ('forward_load', 'hot_control'):
            words += [lw('t2', 's0', 0)]
        else:
            words += [addi('s2', 's2', 1)]*6
    stride = 4 if kind in ('cold_zero', 'cold_copy') else 16
    words += [addi('s0', 's0', stride), addi('t1', 't1', -1)]
    branch_pc = BASE+4*len(words)
    words += [bne('t1', 'zero', roi_start-branch_pc)]
    roi_end = BASE+4*len(words)  # exclusive; first verification instruction
    # No younger data operation may contaminate the measured drain tail.
    # The runner halts at loop exit and reads data through the coherent host.
    stop = roi_end
    words += [jal('zero', 0)]
    expected = dict(initial)
    for i in range(count):
        expected[DEST+stride*i] = (0 if kind == 'cold_zero' else
            initial[SOURCE+4*i] if kind == 'cold_copy' else 0x24681357)
    return dict(kind=kind, lines=lines, words=words, initial=initial,
                expected=expected, roi_start=roi_start, roi_end=roi_end,
                roi_instructions=count*((roi_end-roi_start)//4),
                stop=stop,
                binary_sha256=hashlib.sha256(b''.join(w.to_bytes(4,'little') for w in words)).hexdigest())


def image(program):
    # Initialize complete instruction lines plus bounded prefetch padding.
    data = {BASE+4*i: word for i,word in enumerate(program['words'])}
    end = ((len(program['words'])*4+15)//16)*16+128
    for address in range(BASE+4*len(program['words']), BASE+end, 4):
        data[address] = 0x00000013
    data.update(program['initial'])
    return ''.join(f'@{(address-BASE)//4:x}\n{word:08x}\n' for address,word in sorted(data.items()))



PROFILE_SOURCES = (
    'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv',
    'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv',
    'src/nand2linux/dv/memory/n2l_sdram_model.sv',
)


def profile_hashes():
    """Bind actual timing/controller/model sources, not a descriptive label."""
    root = Path(__file__).resolve().parents[4]
    return {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in PROFILE_SOURCES}
