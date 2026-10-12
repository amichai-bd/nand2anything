# nand2mario core architecture

The core runs LR35902 programs in the 25 MHz domain: timebase, interface
package, ALU and the CPU (package, bus, control, execute, retire and STOP
policy under one top). Address decode is the
[memory map's](../memory/HAS.md#system-memory-map); peripherals are separate
blocks; PLL and board reset are the [board's](../fpga/HAS.md).

## Requirements

| ID | Requirement |
| --- | --- |
| CORE-R1 | All state uses the 25 MHz clock; dot and machine-cycle enables are sampled data, never clocks or gates. |
| CORE-R2 | The CPU supports all 245 legal base and 256 CB opcodes with registers, flags, bus sequencing, interrupt entry, HALT and STOP; the eleven illegal base opcodes lock (`locked_o`) without retirement until reset. |
| CORE-R3 | Retirement is observation only and never feeds functional control. |
| CORE-R4 | Acceptance uses original generated programs and independent Python models; no commercial ROM or donor test pass is evidence. |

## Initial timebase interface

| Port | Direction | Contract |
| --- | --- | --- |
| `clk_i` | in | 25 MHz system clock. |
| `reset_i` | in | Active-high synchronous; suppresses both enables and restores phase zero. The system supplies a released domain reset. |
| `dot_enable_o` | out | One-cycle dot enable, 4,194,304/s; consumed by the PPU. |
| `machine_cycle_enable_o` | out | One-cycle enable on every fourth dot, 1,048,576/s; consumed by the CPU. |

From phase zero, after `N` active edges the dot count is
`floor(N * 65536 / 390625)` and the machine count
`floor(N * 16384 / 390625)`. The first dot is on edge 6, later dot gaps 5 or
6 edges; the first machine pulse is on edge 24, later gaps 23 or 24. Every
machine pulse coincides with a dot pulse, four dots apart. Double speed,
host pause and board reset qualification are outside this interface.

**Implementation.** A 19-bit accumulator: `sum = phase + 65536`; a dot
pulses when `sum >= 390625` (phase `sum - 390625`, else `sum`; largest sum
456,160). A two-bit dot counter makes the machine enable the dot pulse at
count 3, exactly the `16,384/390,625` stream (asserted coincident). Reset
zeroes both.

## Project interface package

`n2m_interfaces_pkg`: fixed-width packed 25 MHz types, never carried across
a clock domain; no memory map, register or protocol facts.

| Type | Contract |
| --- | --- |
| `address_t` | 16-bit byte address. |
| `data_t` | 8-bit data. |
| `access_kind_t` | 2 bits: fetch = 0, data = 1, stack = 2, idle = 3. Descriptive; does not replace `valid`. |
| `bus_request_t` | Packed 28 bits: `valid`, `write`, `kind`, `address`, `write_data`. Held stable from `valid` until the response is sampled. |
| `bus_response_t` | Packed 10 bits: `valid`, `fault`, `read_data`. Exactly one per request; write read data ignored. |
| `retirement_t` | Packed 143 bits: valid/interrupt class, PC before/after, up to three little-endian opcode bytes and length, registers, IME, halt/stop state. |

## Initial ALU interface

`n2m_cpu_alu` is combinational: 8-bit `lhs_i`, `rhs_i`, `flags_i`, 5-bit
`operation_i`; 8-bit `value_o`, `flags_o`, and `valid_o`. Flags Z `[7]`, N
`[6]`, H `[5]`, C `[4]`, `[3:0]` zero.

| Enc | Op | Value and Z/N/H/C |
| --- | --- | --- |
| 0 | ADD | `lhs + rhs`; Z from result, N = 0, H/C carry from bit 3/7. |
| 1 | ADC | `lhs + rhs + C_in`; as ADD. |
| 2 | SUB | `lhs - rhs`; Z, N = 1, H/C borrow from bit 4/full. |
| 3 | SBC | `lhs - rhs - C_in`; as SUB. |
| 4 | AND | Z, N = 0, H = 1, C = 0. |
| 5 | XOR | Z, N = H = C = 0. |
| 6 | OR | Z, N = H = C = 0. |
| 7 | CP | SUB flags; `value_o = lhs`. |
| 8 | INC | `lhs + 1`; Z, N = 0, H from bit 3, C kept. |
| 9 | DEC | `lhs - 1`; Z, N = 1, H from bit 4, C kept. |

Encodings 10-31: `valid_o = 0`, `value_o = lhs_i`, upper flag nibble kept,
lower zero. Execute owns DAA, rotates, shifts and bit operations around this
unchanged interface.

## Complete CPU interface

`n2m_cpu` takes `clk_i`, `reset_i` and `machine_cycle_enable_i`.

**Reset** enters PC `$0100` with the DMG ABC post-boot registers (Pan Docs;
Mooneye `boot_regs-dmgABC`): AF `$01B0`, BC `$0013`, DE `$00D8`, HL `$014D`,
SP `$FFFE`, IME 0. Hardware F is `$80` when header checksum `$014D` is zero,
else `$B0`; the fixed `$B0` covers the pinned games and Mooneye ROMs. Control
initializes via `N2A_DFF_RST_VAL` with `n2m_cpu_pkg::reset_control()` and
`reset_registers()`.

**Bus.** A request is held until its one response is sampled (the
responder applies a write once on that edge); early responses are latched
and `valid` is withdrawn after acceptance. Retirement and executing bus phases need a machine enable with a
completed response; exceptions are the HALT wake fetch fill and vector
selection below. Missing responses stall forever (and fail finite DV
bounds). A fault sets sticky `fault_o` and suppresses requests and
retirement until reset. Opcode/operand fetches are `ACCESS_FETCH`, memory
`ACCESS_DATA`, stack `ACCESS_STACK`; idle cycles issue nothing. Bus waits
extend timing without duplicating effects. One initial fetch fills the
pipeline; instruction completion overlaps the next opcode fetch, and timing
is measured between retirements.

**Interrupts.** `interrupt_enable_i`, `interrupt_flags_i` are five-bit.
Entry is recognized at a machine boundary, bit 0 first, vectors
`$40/$48/$50/$58/$60`, and takes five machine cycles. RETI enables IME at
once; EI after the next instruction; DI disables at once and cancels a
pending EI. An interrupt recognized before DI prevents DI executing; a
request at DI completion cannot override it. Completion of the high-byte
push arms one selection edge: on the next system edge control samples
IE & IF and holds the choice in the vector PC, so a high-byte push to IE
(`$FFFF`) can cancel or re-prioritize dispatch and a low-byte push cannot.
The choice is kept through low-byte waits; `interrupt_ack_o` (decoded from
the new vector PC) pulses when the low-byte push completes. If every request
cleared before selection, entry still pushes and takes five cycles, vectors
to `$0000` with no acknowledge and IME off. Reset clears selection state.

**HALT** sleeps until an enabled interrupt and issues no speculative request
meanwhile. Wake admission needs an enabled IRQ at a machine-enable edge; a
pulse wholly between enables neither wakes nor requests. With IME = 1 that
edge enters dispatch directly (same timing as NOP waiting, no discarded
read). With IME = 0 the wake fetch, once launched, completes even if the IRQ
is withdrawn, fetches fresh bytes (never the pre-HALT byte) and fills the
pipeline on its response edge without retiring; execution starts on the
first machine boundary strictly after the response. The HALT bug is kept. A
late IME-enabled wake returns after HALT; an interrupt pending as HALT
executes with IME enabled (including EI maturing) returns to the HALT
address. Faults and reset suppress wake completion.

**STOP** uses `joyp_selected_active_i`: with a selected button active it
continues if an enabled interrupt is pending, else enters HALT; with none it
enters STOP and pulses `divider_reset_o`. Padding is consumed only when no
enabled interrupt is pending. `wake_i` releases STOP on any sampled system
edge (even one coinciding with a machine enable); fetch resumes after it.

**Observation.** `retirement_o` is valid one cycle after each instruction or
entry (interrupt records have zero opcode and length; F low nibble zero);
writes are observed on acknowledged requests; `halted_o`, `stopped_o`,
`locked_o`, `fault_o` give status. No sub-machine-cycle corruption timing.

## Files

| Path | Role |
| --- | --- |
| [`rtl/core/n2m_timebase.sv`](../../../../src/nand2mario/rtl/core/n2m_timebase.sv) | Dot and machine enables |
| [`rtl/core/n2m_interfaces_pkg.sv`](../../../../src/nand2mario/rtl/core/n2m_interfaces_pkg.sv) | Interface types |
| [`rtl/core/n2m_cpu_alu.sv`](../../../../src/nand2mario/rtl/core/n2m_cpu_alu.sv) | ALU |
| [`rtl/core/n2m_cpu.sv`](../../../../src/nand2mario/rtl/core/n2m_cpu.sv) and `n2m_cpu_{pkg,bus,control,execute,retire,stop_policy}.sv` | CPU |
| [`dv/core/`](../../../../src/nand2mario/dv/core/) | Models and tests ([DV](DV.md)) |
| [`cfg/cpu-import.json`](../../../../src/nand2mario/cfg/cpu-import.json) | CPU and software import record ([lineage](../source-lineage.md#cpu-and-minimal-software-adaptation)) |
