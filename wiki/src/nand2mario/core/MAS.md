# nand2mario core microarchitecture

## Initial decomposition

The core is staged as explicit, independently testable blocks rather than a
monolithic migrated top:

1. #13 provides the fractional core clock-enable/timebase. Common #7 provides
   reset synchronization; project PLL, lock, delay, and board-reset policy stay
   in the #56 FPGA wrapper.
2. #41 provides project interface records and the project-owned dual-port RAM
   substrate; it reuses #7/#20 where their narrower contracts apply.
3. #23 provides the ALU slice. #42 owns CPU package, registers, bus, control,
   execute, retire, HALT/STOP policy, and composed CPU top.
4. #43 owns address decode, CPU-port service, and internal stores.
5. #44 owns timer and interrupt state. #45 owns joypad and serial registers.
6. #46 adds DMA/OAM access rules without embedding them in CPU decode.

One module owns each sequential field. Combinational decode and next-state
logic use explicit widths, signedness, and defaults. Clock enables guard state
updates; they are not clocks. Project wrappers translate common interfaces
without forking common behavior.

## Observable interfaces

The implementation issues must specify exact widths and cycle timing for:

- CPU request/response and interrupt request/acknowledge;
- core and machine-cycle enables;
- retirement PC, opcode, register/memory effects, and valid indication; and
- DMA ownership and CPU restriction indications.

Package types may group these signals but may not hide direction, clock-domain
ownership, or latency. The [migration manifest](../migration.md) owns the
source dependency evidence; this page is updated as each stage freezes its
microarchitecture.

## Machine-cycle timebase

`n2m_timebase` is a fixed-rate fractional accumulator in the 25 MHz system
domain. The exact fraction is reduced to `16,384/390,625`:

```text
1,048,576 / 25,000,000 = 16,384 / 390,625
```

The 19-bit phase starts at zero. Before each rising edge, the block computes
`sum = phase + 16384`. `machine_cycle_enable_o` is high for that edge when
`sum >= 390625`; the next phase is `sum - 390625` on a pulse and `sum`
otherwise. The largest sum is 407,008, so the 19-bit unsigned arithmetic is
explicitly sufficient. The phase always remains below 390,625.

Reset is active-high and synchronous because this block consumes the released
system-domain reset; board/asynchronous requests use the common reset
synchronizer before this boundary. Reset has priority, loads phase zero, and
combinationally suppresses the output while asserted. The common synchronous
reset register macro owns the single phase register. No generated clock,
clock gate, secondary domain, parameterized alternative rate, pause state, or
hidden history state exists.

This direct machine-cycle cadence is the initial CPU-facing contract. The
pinned timing evidence uses an exact 4,194,304 Hz dot/T-cycle cadence and notes
that four such enables form one 23/24-system-edge normal-speed machine cycle;
reducing that four-dot cadence gives the selected ratio above. Later PPU integration must not reinterpret this enable as a dot clock or add an
extra pipeline edge.

The [DV plan](DV.md) checks the public pulse stream through one complete reduced
ratio period and the first pulse after it.

## Initial ALU slice

`n2m_cpu_alu` is total combinational logic with one explicit case over the
five-bit operation. Nine-bit arithmetic captures the result and carry/borrow;
five-bit low-nibble arithmetic independently captures half-carry/half-borrow.
ADC and SBC consume `flags_i[4]`. INC and DEC preserve that input carry. CP
computes subtraction flags but returns the unmodified left operand.

All output paths receive defaults before decode. Unsupported encodings are
observable through `valid_o=0` and have deterministic pass-through behavior.
No clock, reset, inferred storage, generated clock, or timing-dependent state
exists in this slice. The CPU control and writeback logic owns when the
result is sampled on the repository-default 25 MHz clock.

The operation encodings match the first ten ALU definitions in the
owner-authorized nand2mario source pinned by issue #23, leaving the remaining
five-bit values available for #42. Port names, explicit validity, total invalid
behavior, repository flag naming, and Python DV are nand2anything adaptations.

## Interface package structure

The project package uses fixed-width packed types only. It has no generated
source dependency, address decode, timing state, or simulator-specific code.
The native `n2m_interfaces` target elaborates the package and rejects changes
to every published width and `access_kind_t` encoding.

The migration manifest records the unlicensed pinned interface-package blob as
behavior evidence with action `rewrite #41`. The implementation here is an
independent, deliberately small contract: it does not copy the generated host,
memory-map, packet, asset, or system constants present in that source blob.

## CPU adaptation and cycle sequencing

The composition retains donor CPU package, execute, control, bus, retire and
STOP policy decomposition with one canonical CPU top. The accepted ALU handles
operations 0..9 unchanged; execute owns the additional DAA, rotate/shift and bit
operations. The CPU package is separate from the stable interface package.
Common synchronous register and assertion macros replace donor macros.

The donor four-dot phase owner is replaced by one machine-enable transaction
owner. One initial opcode fetch fills the instruction pipeline; subsequent
instruction completion overlaps the next opcode fetch. Instruction timing is
measured between retirements, excluding initial pipeline fill. Bus wait cycles
extend timing without duplicating memory effects or changing a held request.
An early response buffer decouples system-edge service from machine enables.
HALT does not issue speculative memory requests while no interrupt is pending.
HALT request admission is gated by the machine enable as well as the pending
mask; the bus's outstanding/accepted state owns retention after admission.
STOP wake updates the mode on any qualified system edge, independent of the
machine enable, so a one-edge coincident wake cannot be lost.
IRQ sampling uses the machine boundary, not the donor T3 physical phase; this
CPU contract does not expose sub-machine-cycle PPU/DMA/address corruption timing.

The retirement adapter publishes the architectural capture directly into the
compact record with no donor B-phase peripheral snapshots or host metadata.
The control reset initializes the direct-entry register state synchronously
through `N2A_DFF_RST_VAL` with the `n2m_cpu_pkg::reset_control()` and
`reset_registers()` package functions (no module-local functions);
no loader/MBC profile selector or generated memory/host package is imported.
