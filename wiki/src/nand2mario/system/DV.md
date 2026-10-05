# nand2mario system verification plan

## `n2m_system` smoke

The `n2m_system` cocotb target runs the composed top (timebase, CPU, memory
map, timer, interrupt flags and the I/O fan-out) with Verilator 5.052 at the
25 MHz clock contract. It is directed; the registry seed 42 is recorded for
reproducible builder evidence.

Inputs: `N2M_SYSTEM_IMAGE` names the 32 KiB direct-entry image built from
[`system_smoke.asm`](../../../../src/nand2mario/sw/system/system_smoke.asm)
with the local [software tools](../../../tools/n2m-sw/SPEC.md); it must lie
below the repository `workdir/`. The program touches every memory-map region
class (ignored ROM write and readback, echo in both directions, absent
cartridge RAM, the unusable window, an unclaimed peripheral address, VRAM and
OAM ends, a full HRAM fill, a CALL/RET through the stack), writes and reads
IF with IE zero, reads TAC/TIMA/TMA while the timer is disabled, resets DIV
and reads it twice about 90 machine cycles apart, then arms TIMA=`$FC` at
16,384 Hz with IE=timer, enables interrupts and HALTs. The timer overflow
reloads TMA=`$A5`, the interrupt wakes the CPU into the handler at `$0050`
(placed by the layout's `TIMER` vector slot), which counts the entry and
records TIMA and IF, returns with RETI, after which the main program reads
TIMA and IF, disables the timer, checks an eight-bit IE readback and HALTs
with IME clear.

Oracle: the independent Python [CPU model](../../../../src/nand2mario/dv/core/cpu_model.py)
steps over the Python [memory map](../../../../src/nand2mario/dv/memory/memory_model.py)
whose peripheral hooks are the [timer](../../../../src/nand2mario/dv/timer/timer_model.py)
and [interrupt-flag](../../../../src/nand2mario/dv/interrupts/interrupts_model.py)
models behind [`peripheral_model.py`](../../../../src/nand2mario/dv/system/peripheral_model.py).
The test derives the tick count at every retirement edge from the edge count
since reset release (`floor(edges * 16384 / 390625)`, the timebase contract)
and advances the timer model to the machine cycle in which the retiring
instruction touched the bus: two ticks before the completing edge for loads
and stores (their last machine cycle fetches the next opcode) and for an
interrupt entry's vector selection, one tick before it for HALT's pending
sample. The program only accesses timer and IF registers with instructions
whose single data access is in that cycle (`LDH`, `LD A,[nn]`, `LD [nn],A`).

Sequence and checks:

0. Power-up: every ROM, VRAM, WRAM, OAM and HRAM word is filled with seeded
   nonzero garbage through the simulator hierarchy before the first edge,
   because the stores have no power-up value. Only bytes the program defines
   may then match the oracle.
1. Hold `reset_i` high and write the whole image through the ROM load port,
   one byte per edge; then release reset.
2. On every rising edge, require `fault_o`, `locked_o` and `stopped_o` low
   and read `retirement_o`. Each valid retirement is compared field by field
   (PC before/after, opcode bytes and length, all byte registers, SP, IME,
   halted/stopped, interrupt classification) with the oracle. An interrupt
   retirement is accepted only when the oracle has IME set and an enabled
   flag pending; the oracle then pushes the return PC, enters the vector of
   the lowest pending bit, clears IME and acknowledges that flag. The run
   ends at a HALT retirement that no enabled interrupt can wake; `halted_o`
   must then be high.
3. Composed timing: within each run of instructions (between a HALT sleep or
   an interrupt entry and the next) the edges between retirements equal the
   oracle's summed machine cycles times `390625/16384` within one machine
   cycle, proving the real 23/24-edge cadence drives the CPU and the one-edge
   memory and peripheral latency causes no stall.
4. Interrupt timing: exactly one interrupt retirement occurs, for bit 2
   (vector `$50`), after the HALT, and its tick equals the oracle's TIMA
   reload tick plus seven: the flag becomes visible at the next machine
   boundary, the HALT wake fetch completes at the one after, then the
   five-cycle entry ([core HAS](../core/HAS.md#complete-cpu-interface)).
5. Exact signature: for WRAM, HRAM, VRAM and OAM, every byte the program
   defined (the model's defined set) is read back from the RTL store through
   the simulator hierarchy and compared with the model byte for byte; bytes
   the program never wrote carry no expectation. The IE bits the CPU sees and
   the IF flags equal the models'. The program must define at least 16 WRAM
   bytes and all 127 HRAM bytes. The oracle runs in strict mode and fails if
   the program ever reads a store byte before defining it.
6. Pinned evidence independent of the oracle: `$C00E`=`$FB` (TAC readback),
   `$C011`=`$00` and `$C012`=`$01` (DIV after its reset and 90 cycles later),
   `$C013`=`$A5` and `$C014`=`$E0` (reloaded TIMA and acknowledged IF after
   the interrupt), `$C0F0`=1, `$C0F1`=`$A5`, `$C0F2`=`$E0` (handler count and
   its TIMA/IF reads).
7. Negative control: the WRAM comparison is re-run against the expected
   signature with one bit flipped and must raise, proving the check can fail.

Bounds: 150,000 system edges, 1,200 retirements, and the builder's 120-second
wall timeout. The expected run is about 83,400 edges including the 32,768-edge
load and 1,043 retirements.

Run:

```sh
python3 src/nand2mario/tools/cpu_sw.py \
  --source src/nand2mario/sw/system/system_smoke.asm \
  --layout src/nand2mario/sw/system/layout.json --entry system_smoke::start \
  --output workdir/nand2mario/system/software
N2M_SYSTEM_IMAGE=workdir/nand2mario/system/software/program.gb \
  python3 tools/build/build.py test n2m_system
```

The regression entry `registry:n2m_system:test` performs both steps through
`src/nand2mario/tools/system_regression.py` in fresh output directories.

## Limits

This tier proves CPU execution out of RTL memory with the real timebase, the
timer and the interrupt-flag path through one timer interrupt. It does not
exercise the PPU, DMA, input, UART, audio, banking, STOP wake, Quartus
synthesis or the board; those are later tiers of the
[system HAS](HAS.md#acceptance-tiers).
