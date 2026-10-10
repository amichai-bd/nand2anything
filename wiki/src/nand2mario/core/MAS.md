# nand2mario core microarchitecture

## Decomposition

The core is built from explicit, independently testable blocks rather than a
monolithic top:

1. `n2m_timebase` provides the fractional dot and machine-cycle clock-enables. Common
   `n2a_reset_sync` provides reset synchronization; project PLL, lock, delay,
   and board-reset policy belong to the FPGA wrapper.
2. `n2m_interfaces_pkg` provides project interface records and
   `n2m_dual_port_ram` the project-owned dual-port RAM substrate; common
   contracts are reused where their narrower contracts apply.
3. The CPU package, ALU, bus, control, execute, retire, HALT/STOP policy, and
   composed `n2m_cpu` top form the CPU.
4. Address decode, CPU-port service, and internal stores; timer and interrupt
   state; joypad and serial registers; and DMA/OAM access rules are separate
   system blocks (not yet implemented) and never embed in CPU decode.

One module owns each sequential field. Combinational decode and next-state
logic use explicit widths, signedness, and defaults. Clock enables guard state
updates; they are not clocks. Project wrappers translate common interfaces
without forking common behavior.

## Observable interfaces

Each block's specification states exact widths and cycle timing for:

- CPU request/response and interrupt request/acknowledge;
- core and machine-cycle enables;
- retirement PC, opcode, register/memory effects, and valid indication; and
- DMA ownership and CPU restriction indications.

Package types may group these signals but may not hide direction, clock-domain
ownership, or latency. The [source lineage](../source-lineage.md) owns the
reference dependency evidence.

## Dot and machine-cycle timebase

`n2m_timebase` is one fixed-rate fractional accumulator in the 25 MHz system
domain. The dot fraction is reduced to `65,536/390,625`:

```text
4,194,304 / 25,000,000 = 65,536 / 390,625
```

The 19-bit phase starts at zero. Before each rising edge, the block computes
`sum = phase + 65536`. `dot_enable_o` is high for that edge when
`sum >= 390625`; the next phase is `sum - 390625` on a pulse and `sum`
otherwise. The largest sum is 456,160, so the 19-bit unsigned arithmetic is
explicitly sufficient. The phase always remains below 390,625.

A two-bit dot counter advances on every dot pulse; `machine_cycle_enable_o`
is the dot pulse while the counter reads 3, so the machine enable is every
fourth dot by construction. Because `floor(4x)` increments whenever
`floor(x)` does, the machine pulse stream is exactly the
`16,384/390,625` stream the CPU contract specifies (first pulse on edge 24,
gaps of 23 or 24 edges), and an assertion requires every machine pulse to
coincide with a dot pulse.

Reset is active-high and synchronous because this block consumes the released
system-domain reset; board/asynchronous requests use the common reset
synchronizer before this boundary. Reset has priority, loads phase zero and
dot count zero, and combinationally suppresses both outputs while asserted.
The common synchronous reset register macro owns the phase and dot-count
registers. No generated clock, clock gate, secondary domain, parameterized
alternative rate, pause state, or hidden history state exists.

The pinned timing evidence uses an exact 4,194,304 Hz dot/T-cycle cadence and
notes that four such enables form one 23/24-system-edge normal-speed machine
cycle; the implementation here derives the machine enable from that dot
cadence. The PPU consumes the dot enable as a data signal and never
reinterprets either enable as a clock.

The [DV plan](DV.md) checks both public pulse streams through one complete
reduced ratio period and the first pulse after it.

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
owner-authorized pinned nand2mario source; the CPU execute block implements the
remaining operations. Port names, explicit validity, total invalid
behavior, repository flag naming, and Python DV are nand2anything adaptations.

## Interface package structure

The project package uses fixed-width packed types only. It has no generated
source dependency, address decode, timing state, or simulator-specific code.
The native `n2m_interfaces` target elaborates the package and rejects changes
to every published width and `access_kind_t` encoding.

The [source lineage](../source-lineage.md) records the unlicensed pinned
interface-package blob as behavior evidence with action `rewrite`. The implementation here is an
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
With IME=0, HALT request admission is gated by the machine enable as well as the
pending mask; the bus's outstanding/accepted state owns retention after
admission. An outstanding HALT opcode transaction may complete on its response
system edge, consuming the fresh byte into the decode pipeline; this does not
retire an instruction. The next executing phase still waits for a machine
enable. Early, boundary-coincident and late responses therefore resume at the
first machine boundary strictly after the opcode response, subject to the
next phase's own bus readiness. No pre-HALT byte is reused. With IME=1, HALT supplies an idle bus plan and enters interrupt
dispatch on the qualified boundary without waiting for an unused opcode read.
STOP wake updates the mode on any qualified system edge, independent of the
machine enable, so a one-edge coincident wake cannot be lost.
IRQ sampling uses the machine boundary, not the donor T3 physical phase; this
CPU contract does not expose sub-machine-cycle PPU/DMA/address corruption timing.

Interrupt dispatch retains its five machine-cycle sequence. Completion of the
upper-byte push arms one selection edge: on the next system edge, the control
owner samples IE/IF and retains the selection in the vector PC. A second
one-hot register is unnecessary: exact vector decoding produces the ACK mask.
This edge sees even an IE write acknowledged exactly at the preceding machine
boundary, but precedes any synchronous effect of the lower-byte push. The
selection is not recomputed during lower-byte waits. Its acknowledgement is
issued only when that lower-byte transaction completes; a zero vector
preserves IF. Selection and lower completion can share the same system edge
with adjacent machine enables, so ACK decodes the next PC rather than the
previous PC. The vector remains held until the following opcode-fetch phase.
Reset clears the selection-pending state.

The retirement adapter publishes the architectural capture directly into the
compact record with no donor B-phase peripheral snapshots or host metadata.
The control reset initializes the direct-entry register state synchronously
through `N2A_DFF_RST_VAL` with the `n2m_cpu_pkg::reset_control()` and
`reset_registers()` package functions (no module-local functions);
no loader/MBC profile selector or generated memory/host package is imported.
