# nand2mario system high-level architecture

## Purpose

The target nand2mario system composes the verified core with memory, timer/interrupt,
DMA, Game Boy PPU, cartridge loading, input, UART host control, storage, audio,
frame snapshot, and VGA output. The default and FPGA target clock is 25 MHz.
The destination is original Game Boy games on our LR35902-compatible FPGA,
including game switching and SDRAM control. It is not RISC-V and requires no
CPU caches or operating system. Project test-program tools are useful local
engineering tools, not a mandate for a new complete compiler/OS stack.

## Required behavior

- Project address maps, interrupt assignment, packet commands, pixel policy,
  cartridge policy, and board pins remain nand2mario-owned.
- Common reset/CDC/assertions, UART byte PHY, VGA raster timing, and narrow
  synchronous RAM are reused only at their documented boundaries.
- PPU adaptation preserves its GPL-3.0-or-later obligations; SDRAM adaptation
  preserves its MIT notice. Other source evidence has no reuse grant and is
  independently rewritten as listed in the [source lineage](../source-lineage.md).
- Simulation uses only Verilator with deterministic Python drivers, models,
  and scoreboards. Intel IP and commercial ROM/assets are not committed.
- The integrated test uses an owned generated image, reaches an exact memory
  signature, and exposes bounded CPU, input, frame, UART, and audio activity.

## Composition: `n2m_system`

[`n2m_system`](../../../../src/nand2mario/rtl/system/n2m_system.sv) is the
single growing full-system simulation top. There are no per-subsystem proof
wrappers; later subsystems attach inside this module. Today it composes:

- `n2m_timebase`, producing the exact 1,048,576 Hz machine-cycle enable
  from the 25 MHz clock ([core HAS](../core/HAS.md#initial-timebase-interface));
- `n2m_cpu`, the complete LR35902 core ([core HAS](../core/HAS.md#complete-cpu-interface));
- `n2m_memory`, the Game Boy memory map ([memory HAS](../memory/HAS.md#system-memory-map)),
  whose IE register drives the CPU's `interrupt_enable_i`;
- `n2m_timer`, the DIV/TIMA/TMA/TAC registers ([timer HAS](../timer/HAS.md)),
  counting the same machine-cycle enable and reset by the CPU's
  `divider_reset_o` on STOP entry;
- `n2m_interrupts`, the IF register ([interrupts HAS](../interrupts/HAS.md)),
  driving the CPU's `interrupt_flags_i` and cleared by its `interrupt_ack_o`.

Ports and tie-offs:

| Port | Contract |
| --- | --- |
| `clk_i`, `reset_i` | 25 MHz system clock and active-high synchronous reset applied to every block. |
| `rom_load_write_i`, `rom_load_address_i[14:0]`, `rom_load_data_i[7:0]` | The memory [ROM load port](../memory/HAS.md#rom-load-port), accepted during reset. |
| `retirement_o` | The CPU's 143-bit architectural observation record; observation only. |
| `halted_o`, `stopped_o`, `locked_o`, `fault_o` | CPU execution status. |

Inside: the joypad selected-active and wake inputs are zero, so STOP is
terminal in this composition. No boot ROM exists: the CPU starts at `$0100`
and the loaded image's header entry stub reaches the program.

Reset enters the CPU at `$0100` with the memory map's stores unchanged; the
ROM holds whatever the load port wrote. Without a loaded image the CPU
executes undefined store contents, so the system is defined only after a
load.

## I/O fan-out

The memory map forwards every `$FF00-$FF7F` access to its
[peripheral port](../memory/HAS.md#peripheral-port). `n2m_system` fans that
port out to the register-mapped blocks: each block receives the forwarded
request, raises `io_selected_o` for the addresses it claims and answers in
the same cycle; the fan-out returns the response of the selected block, and
for an unclaimed address the default of open-bus `$FF`, no fault, write
ignored. Claims are disjoint (an assertion checks it) and the register map
inside the window is:

| Addresses | Block |
| --- | --- |
| `$FF04-$FF07` | [timer](../timer/HAS.md#registers) |
| `$FF0F` | [interrupt flags](../interrupts/HAS.md#flags) |
| other | unclaimed: reads `$FF`, writes ignored |

A later block (PPU registers, joypad, serial) joins by adding its
selected/response pair to the fan-out and its set-request pulse to the
interrupt-source vector; the interrupt-flag block's `source_set_i` bit order
is VBlank, STAT, timer, serial, joypad, and the unconnected sources are tied
to zero.

## Acceptance tiers

Subsystem acceptance precedes the CPU/program smoke, the composed system
smoke, and the structural/Quartus board work. The CPU/program smoke is
implemented by the [`n2m_system` smoke](DV.md): a locally assembled program
runs out of RTL memory with the real timebase, exercises the timer and
interrupt-flag registers, sleeps in HALT until the timer interrupt and
returns through its handler, every retirement matches the Python CPU oracle
over the Python memory map with the timer and interrupt-flag models, and
WRAM/HRAM end in an exact signature. The composed system smoke with input,
frame, UART and audio observables, and the board work, are later tiers.
Quartus evidence does not replace Verilator behavior, and physical behavior
is not claimed without separate authorization.

Reference file lineage is in the [source lineage](../source-lineage.md).
