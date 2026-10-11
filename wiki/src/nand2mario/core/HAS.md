# nand2mario core high-level architecture

## Purpose

The core executes LR35902-compatible programs inside the repository's 25 MHz
system clock domain. It exposes explicit bus, interrupt, clock-enable, and
retirement interfaces so CPU behavior can be verified before PPU, cartridge,
audio, storage, or FPGA integration.

## Required behavior

- All sequential state uses the 25 MHz system clock. `n2m_timebase` emits a
  one-system-cycle `dot_enable_o` at the exact Game Boy dot rate of
  4,194,304 enables/s and a one-system-cycle `machine_cycle_enable_o` on
  every fourth dot, the exact normal-speed machine-cycle rate of 1,048,576
  enables/s. The enables are data/control signals sampled on `clk_i`;
  project RTL does not generate or gate a fabric clock.
- The CPU covers the intended base and CB-prefixed instruction sets, register
  and flag behavior, fetch/execute/bus sequencing, interrupt entry, HALT, and
  STOP across the complete architectural set.
- Memory transfers use the project interface package below; address decoding
  and region ownership belong to the [system memory map](../memory/HAS.md#system-memory-map)
  owned by the memory subsystem. Common reset,
  assertion, scalar CDC, and narrow synchronous RAM contracts come from
  `src/common/`.
- A retirement observation identifies completed instructions and their
  architectural effects without becoming a functional dependency.
- Reset establishes a documented state and phase. Unsupported configuration,
  an architectural mismatch, or a bounded-test timeout is a failure.

## Verification boundary

An owned generated-program signature smoke, independent Python step/decode
models, and bounded generated programs verify the core. No commercial ROM is
needed to accept the core, and broader compatibility suites are out of scope.

Reference source lineage, file destinations, and reuse actions are owned by the
[source lineage](../source-lineage.md).

## Initial timebase interface

| Port | Direction/type | Contract |
| --- | --- | --- |
| `clk_i` | input logic | Repository-default 25 MHz system clock. |
| `reset_i` | input logic | Active-high synchronous core reset; an asserted reset suppresses both enables and restores phase zero on each rising edge. The system wrapper supplies a safely released domain reset using the common reset contract where needed. |
| `dot_enable_o` | output logic | One-cycle dot enable sampled by consumers on rising `clk_i`; never a clock. The PPU consumes it. |
| `machine_cycle_enable_o` | output logic | One-cycle machine-cycle enable, asserted on every fourth dot enable; never a clock. The CPU consumes it. |

From phase zero, after `N` active system edges the dot count is exactly
`floor(N * 65536 / 390625)` and the machine-cycle count exactly
`floor(N * 16384 / 390625)`. The first dot pulse is sampled on edge 6 and
every later dot gap is 5 or 6 system edges; the first machine pulse is
sampled on edge 24 and every later machine gap is 23 or 24 system edges. The
two enables are phase-locked: a machine pulse always coincides with a dot
pulse and exactly four dot pulses separate consecutive machine pulses. A
normal-speed machine cycle is four 4,194,304 Hz Game Boy dot/T-cycle
intervals, so its exact rate is 1,048,576 Hz. The [source lineage](../source-lineage.md)
records the pinned timebase behavior evidence as an independent rewrite; no
source RTL is copied.

Double-speed mode, host pause/run control, and board reset qualification are
outside this interface.

The focused [verification plan](DV.md) owns reset, pulse-pattern, exact-period,
phase-lock and no-drift checks.

## Project interface package

`n2m_interfaces_pkg` owns the CPU-facing types shared by the staged core and
memory implementation. Every functional request/response field belongs to the
25 MHz system domain; later clock-domain adapters must terminate this contract
on one side rather than pass these records across a domain boundary.

| Type | Stable contract |
| --- | --- |
| `address_t` | 16-bit byte address. Address decoding and region ownership belong to the [system memory map](../memory/HAS.md#system-memory-map). |
| `data_t` | 8-bit CPU data. |
| `access_kind_t` | Two-bit encoding: fetch=0, data=1, stack=2, idle=3. The kind is descriptive policy input; it does not replace `valid`. |
| `bus_request_t` | Packed 28-bit record: `valid`, `write`, `kind`, `address`, and `write_data`. The requester holds all fields stable from assertion of `valid` until the matching response is sampled. |
| `bus_response_t` | Packed 10-bit record: `valid`, `fault`, and `read_data`. Exactly one response completes a request. Write response data is ignored. |
| `retirement_t` | Packed 143-bit observation containing valid/interrupt classification, before/after PC, up to three little-endian opcode bytes plus length, architectural registers, IME, and halt/stop state. It is observation only and must not feed functional control. |

This package deliberately does not define the memory map, peripheral
registers, host protocol, or clock-domain transport. Those facts belong to
their later subsystem issues and must not turn this package into a parallel
source of truth.

## Initial ALU interface

`n2m_cpu_alu` is a combinational CPU-facing arithmetic and logic slice. It has
no clock or retained state; the CPU samples it in the 25 MHz system
domain. Inputs `lhs_i`, `rhs_i`, and `flags_i` are eight bits. `operation_i` is
five bits. Outputs are the eight-bit `value_o`, eight-bit `flags_o`, and
`valid_o`. Flags use the LR35902 F-register positions Z=`flags[7]`, N=`flags[6]`,
H=`flags[5]`, C=`flags[4]`; output bits `[3:0]` are always zero.

The initial operation set and exact behavior are:

| Encoding | Operation | Value and Z/N/H/C behavior |
| --- | --- | --- |
| 0 | ADD | `lhs + rhs`; Z from the truncated result, N=0, H/C from bit 3/7 carry. |
| 1 | ADC | `lhs + rhs + C_in`; flags as ADD including carry-in. |
| 2 | SUB | `lhs - rhs`; Z from the truncated result, N=1, H/C indicate bit 4/full borrow. |
| 3 | SBC | `lhs - rhs - C_in`; flags as SUB including borrow-in. |
| 4 | AND | `lhs & rhs`; Z from result, N=0, H=1, C=0. |
| 5 | XOR | `lhs ^ rhs`; Z from result, N=H=C=0. |
| 6 | OR | `lhs \| rhs`; Z from result, N=H=C=0. |
| 7 | CP | Flags from `lhs - rhs`, while `value_o` remains `lhs`. |
| 8 | INC | `lhs + 1`; Z from result, N=0, H from bit 3 carry, C preserved. |
| 9 | DEC | `lhs - 1`; Z from result, N=1, H from bit 4 borrow, C preserved. |

For encodings 10 through 31, `valid_o` is zero, `value_o` is `lhs_i`, and the
upper input flag nibble is preserved while the lower nibble is forced to zero.
The complete CPU execute block owns decimal adjustment, rotates, shifts and bit
operations around this unchanged ALU interface; the CPU package, control and
execute blocks own decode and sequential writeback.

## Complete CPU interface

`n2m_cpu` consumes `clk_i` (25 MHz), synchronous active-high `reset_i`, and
`machine_cycle_enable_i` from the accepted timebase. Reset enters PC=$0100
with the DMG ABC post-boot registers (Pan Docs): AF=$01B0, BC=$0013,
DE=$00D8, HL=$014D, SP=$FFFE, IME zero. No boot ROM is required; these are
the values the DMG boot ROM hands over (Mooneye `boot_regs-dmgABC`). On hardware F's H and C
flags depend on the header checksum byte ($014D): the boot ROM leaves F=$80 when
it is $00 and F=$B0 otherwise. The fixed $B0 is right for every cartridge with a
nonzero header checksum, which covers the pinned games and the Mooneye ROMs. The CPU
supports all 245 legal base opcodes and all 256 CB opcodes. The eleven illegal
base opcodes enter a persistent `locked_o` state without retirement until reset.

`request_o` and `response_i` use the project interface records. A valid request is
held until a response is sampled on a system edge. Both reads and writes require
one response; the responder applies a write exactly once on that edge. The CPU
latches early responses and withdraws valid after acceptance. Instruction
retirement and executing bus-phase advance require a machine enable with a
completed response. The already admitted IME-disabled HALT wake fetch fills
the opcode pipeline on its response system edge, without retiring; interrupt
vector selection is the other explicitly defined system-edge exception below. Missing
responses stall indefinitely in hardware and fail finite DV bounds. A response
fault sets sticky `fault_o`, suppresses requests and retirement until reset.
Once an IME-disabled HALT wake launches a request, it completes even if the interrupt mask
clears during the response wait; the request is never withdrawn prematurely.
Opcode and operand fetches map to ACCESS_FETCH, memory accesses to ACCESS_DATA,
stack accesses to ACCESS_STACK. Idle cycles have no request. No effects are
qualified by a generated clock or a donor T4 commit signal.

`interrupt_enable_i` and `interrupt_flags_i` are five-bit masks. Entry is
recognized at a machine-cycle boundary. Priority is bit 0 first, vectors
$40/$48/$50/$58/$60.
`interrupt_ack_o` pulses on the low-byte interrupt stack completion. Interrupt
entry takes five machine cycles; RETI enables IME immediately. EI enables IME
after the following instruction; DI disables IME immediately and cancels a
pending enable. An interrupt recognized before DI begins prevents DI from
executing; a request at DI completion cannot override its immediate disable.
HALT sleeps until
an enabled interrupt, with IME=0 wake and the pending-interrupt HALT bug preserved.
Vector selection samples the enabled pending mask after the high-byte stack
write has completed and before the low-byte write can change IE. A high-byte
push to IE ($FFFF) can cancel dispatch or change its priority; a low-byte push
to IE is too late to do either. The chosen acknowledgement is retained through
low-byte response waits and pulses on low-byte stack completion. If every
request clears before selection,
entry still pushes the return PC and completes five cycles, selecting $0000
without an acknowledgement and with IME disabled. A late IME-enabled HALT wake returns to the opcode
after HALT; an interrupt already pending while HALT executes with IME enabled
(including EI maturation) returns to the HALT address.

STOP uses `joyp_selected_active_i`: with a selected button active it continues
if an enabled interrupt is pending, otherwise enters HALT. With no selected
button it enters STOP and pulses `divider_reset_o`. Padding is consumed only
when no enabled interrupt is pending. `wake_i` is a qualified digital wake
request; it releases STOP on the edge where it is sampled. Analog oscillator
restart and peripheral implementation are outside this CPU boundary. A
one-system-edge qualified wake is accepted even when it coincides with a
machine enable; the resumed fetch begins after that edge. Initial HALT wake
admission requires an enabled IRQ at a machine-enable edge. An IRQ pulse wholly
between those edges does not wake HALT or launch a request. With IME=1 that
edge enters dispatch directly, with the same timing as waiting in NOPs and no
discarded opcode read. With IME=0 the wake fetch is retained until response
even if the IRQ is withdrawn. It fetches fresh opcode bytes, not the discarded
pre-HALT byte. Response acceptance fills the decode pipeline on that system
edge, allowing execution on the next machine boundary without an extra decode
cycle. A response coincident with a boundary cannot also execute the fetched
instruction on that edge. Faults and reset suppress wake-fetch completion.

`retirement_o` is the compact 143-bit record, valid for one system
cycle after a completed instruction or interrupt entry. Byte order, PC before/
after, F low nibble zero, complete register values and sleep/IME state are
precise. Interrupt records have zero opcode/length. Bus writes are observed
separately through acknowledged requests, since this record has no memory list.
Donor epoch, dot, sequence, buttons, IE/IF and HALT-bug trace fields are omitted;
no functional control depends on retirement. `halted_o`, `stopped_o`, `locked_o`
and `fault_o` expose execution status.
