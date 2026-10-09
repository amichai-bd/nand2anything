# nand2mario storage high-level architecture

## Purpose

The storage block puts the cartridge backing into the DE10-Lite's 64 MiB x16
SDRAM: a project-owned SDRAM controller adapted from the MIT-licensed
reference controller serves one 16-bit access at a time at the 25 MHz system
clock, and the SDRAM cartridge backing implements the cartridge
[backing port](../cartridge/HAS.md#backing-port) and the cartridge
[load port](../cartridge/HAS.md#load-port) over it. The composition selects
this backing or the on-chip one ([system HAS](../system/HAS.md#cartridge-backing)).
This page owns the device assumptions, the controller contract and the
backing's behavior; the [MAS](MAS.md) owns the implementation and the
adaptation record, the [DV plan](DV.md) the verification.

## Reuse decision

The nand2doom controller
([`n2d_sdram_controller`](../../../../src/nand2doom/rtl/ls/n2d_sdram_controller.sv),
25 MHz, DE10-Lite qualified) was evaluated: it is cache-line oriented
(128-bit eight-beat bursts, an open-row table and byte-enable masks tuned
for cache refills) and under active nand2doom performance work (#73), so
nand2mario does not consume or move it. Instead the reference controller
and package are adapted under their MIT notice (lineage action `adapt-MIT`,
[source lineage](../source-lineage.md)) and reduced to the byte-oriented
single-beat access the cartridge needs. Promoting one controller to
`src/common/` is a possible later issue once both consumers can share one
request contract; today the two stay project-owned, as the
[common inventory](../../common/README.md) records.

## Device and board assumptions

The device is the ISSI IS42S16320D on the DE10-Lite: 4 banks x 8192 rows x
1024 columns x 16 bits. The controller's pins are the board's SDRAM pins
with the data bus split into `dram_dq_o`, `dram_dq_oe_o` and `dram_dq_i`;
the [board top](../fpga/HAS.md) resolves them onto the bidirectional
`DRAM_DQ` pin and owns pin locations, I/O standards, the SDC constraints
and the Quartus flow.

The clock relationship is the controller's contract and the simulation
model implements exactly it: `dram_clk_o` is the inverted system clock
driven to the pin, so the device samples commands, addresses and write data
at its rising edge 20 ns after the controller edge that launched them, and
the read word the device launches at its following rising edge is captured
at the next controller edge (CAS latency two, one beat). A board top may
instead source the pin clock from a PLL phase, but it must preserve this
relation or re-qualify the capture edge; the device model does not hide a
phase error, it returns a poison word to a controller that captures at any
other edge. The reference's board history (a read captured one word late
at an earlier revision) is why the capture edge is stated here and asserted
in the model.

Timing minimums the controller keeps, in 40 ns clocks: tRCD 3, tRP 3,
tRC (refresh to next command) 4, tWR 3 after the write beat, tMRD 3,
power-up 5000 clocks (200 us) of NOP before the first command, and an AUTO
REFRESH every 160 idle clocks against the 64 ms / 8192 rows deadline of
195 clocks. The device model checks the datasheet minimums (tRCD and tRP
one clock, tRC, tRAS, tRFC and tMRD two clocks, tWR two clocks, 100 us
power-up, eight refreshes before the mode register set, 195-clock refresh
gap), so a tighter future controller still passes it.

## Controller interface

[`n2m_sdram_ctrl`](../../../../src/nand2mario/rtl/storage/n2m_sdram_ctrl.sv),
constants in
[`n2m_sdram_pkg`](../../../../src/nand2mario/rtl/storage/n2m_sdram_pkg.sv).
One requester, one outstanding access, every register in `clk_i`,
synchronous active-high `reset_i`.

| Signal | Direction | Contract |
| --- | --- | --- |
| `request_valid_i` | in | Held until the edge where `request_ready_o` is high (acceptance). |
| `request_write_i` | in | 1 writes the word, 0 reads it. |
| `request_address_i[25:0]` | in | Device byte address, bit 0 zero (word aligned); bank `[25:24]`, row `[23:11]`, column `[10:1]`. |
| `request_write_data_i[15:0]`, `request_byte_enable_i[1:0]` | in | Write word and the lanes it writes (bit 0 the low byte); ignored on reads. |
| `request_ready_o` | out | High only when initialized, idle and no refresh is due (a function of state). |
| `response_valid_o`, `response_data_o[15:0]` | out | Exactly one one-clock pulse per accepted request, for writes too; the read word is valid with it and holds until the next read. |
| `idle_o`, `initialized_o` | out | State machine idle; power-up initialization complete (never falls without `reset_i`). |
| `dram_*` | out/in | The DE10-Lite SDRAM pins above; `dram_cke_o` is high and `dram_cs_n_o` low outside reset; `dram_dqml_o`/`dram_dqmh_o` are high until initialized, then low except for the masked lanes of a write beat. |

Initialization from reset release, counting the first clock after release
as clock 0: 5000 NOP clocks, PRECHARGE ALL at clock 5000, eight AUTO
REFRESH commands at 5003 + 4k, LOAD MODE (`13'h020`: burst length one,
sequential, CAS latency two) at 5035, `initialized_o` from clock 5036 and
`idle_o`/`request_ready_o` from clock 5038. Nothing is accepted before.

Access sequence, counting the clock the accepting edge ends as clock 0:
ACTIVATE at 1, READ or WRITE at 4; a read captures the word at the edge
ending clock 5 and precharges at 6, `response_valid_o` is high in clock 9
and the controller is idle again at 10; a write drives the word and its byte
mask in clock 4, precharges at 7, pulses `response_valid_o` in clock 10 and
is idle at 11. Every access precharges its bank; no row stays open.

Refresh: a counter ages from the clock after an AUTO REFRESH; at age 160 in
idle `request_ready_o` falls, AUTO REFRESH issues in the next clock (age
161, so idle refreshes are 162 clocks apart) and idle returns four clocks
later: a refresh stalls a requester by five clocks and never interrupts an
accepted access, which may push the next refresh to age 172 at most, inside
the 195-clock deadline the controller asserts. The constants are the
package's; a fixture lowers the deadline only to prove the device model's
check.

## SDRAM cartridge backing

[`n2m_sdram_backing`](../../../../src/nand2mario/rtl/storage/n2m_sdram_backing.sv)
implements two ports over one controller:

- the cartridge [backing port](../cartridge/HAS.md#backing-port) for the
  mapper (`request_i`, `ready_o`, `response_o`): ROM reads and cartridge
  RAM reads and writes;
- the cartridge [load port](../cartridge/HAS.md#load-port)
  (`load_request_i`, `load_ready_o`, `load_response_o`): ROM and RAM reads
  and writes by the loader and by the simulation preload path, same records
  and one outstanding request.

Placement: ROM byte `a` lives at device byte address `a` (0 to 2 MiB - 1),
cartridge RAM byte `a` at 2 MiB + `a` (bits above the 32 KiB RAM reach are
ignored); the byte lane is the device address bit 0 and a write masks the
other lane. Both ports are stalled until the controller is initialized
(`initialized_o` mirrors it) and while an access is in flight.

Arbitration: the mapper's `ready_o` is a function of state only (idle and
controller ready); `load_ready_o` is that and no mapper request on the same
edge, so the mapper wins a shared edge and the load port follows when the
mapper's access completes. Each port receives exactly one response for its
own request, the controller's completion routed by the recorded owner.
Latencies from acceptance: a read responds nine clocks later, a write ten;
acceptance itself waits up to five clocks for a due refresh and up to
eleven for the other port's access. With the mapper the only active
requester (the loader runs while the core is held), the worst CPU-side
latency is 5 + 9 clocks, inside the 23/24-clock machine cycle, so the
console runs at full speed from SDRAM; the system test's cadence check
proves it.

Reset: the backing's registers and the controller reset with the system
`reset_i` only. A core reset (loader hold) leaves the SDRAM contents, the
initialization and an in-flight access untouched; a response to a mapper
request accepted just before a core reset may arrive during that reset and
is ignored by the reset mapper. SDRAM contents are undefined at power-up
and are lost across `reset_i` only in the sense that nothing refreshes them
during the power-up wait; the loader re-loads them.

## Consumers and verification

[`n2m_system`](../system/HAS.md#cartridge-backing) selects this backing
with `CART_SDRAM`; the mapper and the [UART loader](../uart/HAS.md) are the
two requesters. The microarchitecture and the adaptation record are in
[MAS.md](MAS.md), the verification obligations in [DV.md](DV.md). Source
lineage, the MIT notice and its hash are in the
[source lineage](../source-lineage.md).

## Out of scope here

Board pins, pin clock phase and Quartus ([board top](../fpga/HAS.md)), save persistence,
physical runs, a second SDRAM requester (frame store, audio) and common
promotion of the controller.

## DE2-115 consumer

The [DE2-115 adapter](../fpga/DE2-115.md#sdram-adaptation) uses the lower x16
part of its two-part array with the same geometry, controller and byte
address contract. The adapter masks the upper lanes; usable capacity is
64 MiB and the cartridge footprint remains 2 MiB plus 32 KiB.
