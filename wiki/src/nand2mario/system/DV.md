# nand2mario system verification plan

## `n2m_system` smoke

The `n2m_system` cocotb target runs the composed top (timebase, CPU, memory
map, default peripheral responder) with Verilator 5.052 at the 25 MHz clock
contract. It is directed; the registry seed 42 is recorded for reproducible
builder evidence.

Inputs: `N2M_SYSTEM_IMAGE` names the 32 KiB direct-entry image built from
[`memory_smoke.asm`](../../../../src/nand2mario/sw/system/memory_smoke.asm)
with the local [software tools](../../../tools/n2m-sw/SPEC.md); it must lie
below the repository `workdir/`. The program touches every memory-map region
class (ignored ROM write and readback, echo in both directions, absent
cartridge RAM, the unusable window, the default peripheral port, VRAM and OAM
ends, a full HRAM fill, an eight-bit IE readback, a CALL/RET through the
stack) and HALTs.

Sequence and checks:

1. Hold `reset_i` high and write the whole image through the ROM load port,
   one byte per edge; then release reset.
2. On every rising edge, require `fault_o`, `locked_o` and `stopped_o` low
   and read `retirement_o`. Each valid retirement is compared field by field
   (PC before/after, opcode bytes and length, all byte registers, SP, IME,
   halted/stopped) with the independent Python CPU oracle stepping over the
   Python memory-map model loaded with the same image. The run ends at the
   retirement that reports HALT; `halted_o` must then be high.
3. Composed timing: the edges between the first and the halting retirement
   must equal the oracle's summed machine cycles times `390625/16384` within
   one machine cycle, proving the real 23/24-edge cadence drives the CPU and
   the one-edge memory latency causes no stall.
4. Exact signature: the RTL WRAM and HRAM stores (and VRAM and OAM) are read
   back through the simulator hierarchy and compared byte for byte with the
   model's stores; the IE bits the CPU sees equal the model's. The signature
   must be nonempty.
5. Negative control: the same comparison is re-run against the expected WRAM
   with one bit flipped and must raise, proving the check can fail.

Bounds: 150,000 system edges, 1,200 retirements, and the builder's 120-second
wall timeout. The expected run is about 73,000 edges including the 32,768-edge
load and 944 retirements.

Run:

```sh
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/system/memory_smoke.asm \
  --layout src/nand2mario/sw/system/layout.json --entry memory_smoke::start \
  --output workdir/nand2mario/system/software
N2M_SYSTEM_IMAGE=workdir/nand2mario/system/software/program.gb \
  python3 tools/build/build.py test n2m_system
```

The regression entry `registry:n2m_system:test` performs both steps through
`src/nand2mario/tools/system_regression.py` in fresh output directories.

## Limits

This tier proves CPU execution out of RTL memory with the real timebase. It
does not exercise interrupts, timers, PPU, DMA, input, UART, audio, banking,
Quartus synthesis or the board; those are later tiers of the
[system HAS](HAS.md#acceptance-tiers).
