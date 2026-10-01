# DE10-Lite memory and boot profile

> **Retained board page (#73 cacheless implementation): historical, verification-only (#102).** The canonical DE10-Lite board composition of the single `n2l_` implementation is owned by [`platform/HAS.md`](../platform/HAS.md), [`platform/MAS.md`](../platform/MAS.md) and [`platform/DV.md`](../platform/DV.md); the contracts below are kept for the retained oracles under `src/nand2linux/dv/retained/` and their obligation rows in `src/nand2linux/cfg/consolidation_map.json`. No native or physical acceptance of the canonical board is implied here.

This page retains the #73 N2A1/cacheless compatibility profile. The current
#85 physical implementation is the separate [cached profile](../platform/HAS.md).
Its source list, N2L1 protocol and fresh acceptance gates must not be mixed
with the contracts or historical evidence below.

**Issue #102, step R0:** the retained profile's Quartus flow is retired. Its
source list, headers, pins, QSF/SDC, ROM staging, fit contract and warning
contract were removed from `cfg/de10_lite.json` and `fpga/` (history keeps
them); `n2l_quartus.py`/`n2l_fit_accept.py` refuse the `retained` selector.
What remains active from this page is the simulation/boot side only: the clock,
UART, boot-memory and loader facts in `cfg/de10_lite.json`, the retained
cocotb targets in `cfg/targets.json`, and the relocated retained RTL under
`src/nand2linux/dv/retained/` until each obligation in the
[consolidation map](../../../../src/nand2linux/cfg/consolidation_map.json)
is ported. The board contracts below are historical.

## Scope and ownership

Issue #73 supplies source integration. Issue #85 owns destination-produced
Linux/SOF and physical UART/VGA evidence; #74 retains PS/2. This profile keeps
one Linux CPU and no instruction/data cache. The fixed-memory simulation
profile and its halt/drain behavior remain supported.

## Memory and clocks

The owner-approved Linux DE10-Lite exception runs the SoC, CLINT timebase and
SDRAM controller at 12.5 MHz. This board-only choice preserves the repository
default and #60 flat-memory profile at 25 MHz. Later VGA uses a separate
25 MHz pixel clock from PLL output2. SoC output0 and pixel output2 have zero
phase shift: each steady-state SoC rising edge coincides with a pixel rising
edge. The portable divider model reproduces that relationship; reset holds
SoC/pixel outputs low, and a release startup edge is permitted while PLL lock
is low and both synchronized domain resets remain asserted. It does not model
analog PLL acquisition. Both domain resets share external reset/PLL-loss
assertion and release synchronously in their own clock domains; any loss
invalidates the entire capture session. The SDRAM device clock is 180 degrees (40 ns) from the
80 ns controller clock. Capacity is 64 MiB: four banks,
8192 rows, 1024 halfwords per row; byte address bits [25:24] select bank,
[23:11] row and [10:1] column. Byte zero is the low byte of beat zero.
Transfers contain eight 16-bit beats, aligned to 16 bytes, with sixteen
independent byte enables. The controller captures a request only on
valid/ready, returns exactly one completion for reads AND writes, and permits
one outstanding transaction. Reset cancels pending responses and restarts
initialization; it does not promise to undo bytes already written.

Power-up waits 2500 clocks (200 us), precharges all banks, issues eight
refreshes, and programs sequential BL8/CL2 mode. Timing minima are tRP=2,
tRCD=2, tRFC=3, tWR=2 and tMRD=2 clocks. These retain conservative counts:
160 ns for two cycles and 240 ns for three, rather than reducing the former
25 MHz timing margins. Refresh starts at age 62 and must never exceed 97
clocks (8192 rows per 64 ms). Idle does not stop refresh.

The board read-capture offset is CL-1, reflecting the half-cycle device
clock and the valid first beat after device edge n+CL-1. The historical donor
model delays the first beat one extra device cycle and needs CL instead.
DV must distinguish these models; only the phase-aware board case is the
physical timing oracle. Neither constitutes actual silicon evidence.

## Boot and loader

A synchronous boot ROM and writable boot workspace are available before
SDRAM initialization. The loader may wait for SDRAM readiness but reset fetch
and its stack must not depend on initialized SDRAM. RAM is mapped at
0x80000000 through 0x83ffffff. Firmware/kernel/DTB addresses retain the
[platform configuration](../../../../src/nand2linux/cfg/platform.json).
Loader transfers exclude the boot workspace and validate overflow, alignment
and length before memory access. W writes, Z zeroes, R independently reads
bytes back, and G hands off only verified firmware and DTB ranges. Plain
uncompressed operation is required; N2L2/LZ4 and high-baud extensions are
excluded. Control starts at 115200, payload transfer uses 500000 baud.
At 12.5 MHz these are 108 and 25 clocks per bit respectively. Linux DT timer
frequency and UART clock/divisor must describe the implemented hardware.

A malformed, truncated, overrun or CRC-invalid transfer poisons handoff:
partially written memory is not executable proof. Recovery requires a fresh
verified transfer/session, never automatic G after an uncertain write. RX,
TX, memory waits and handoff drain have explicit finite bounds. Host dry-run
opens no serial port, writes no plan, and all generated files stay beneath
this worktree's workdir. Exact framing/range bounds are specified in MAS
before loader implementation.

## Acceptance

Public-port verification covers phase, all beat/lane masks, geometry,
refresh under contention, reset cancellation and exactly-once completion.
CPU integration must prove variable-latency AMO, page walks, load-use and
halt/drain. Synthesis and physical evidence are separate scheduled gates;
12.5 MHz closure is not inferred from simulation or absence of caches. The
earlier destination 25 MHz fit failed timing; its SOF remains ineligible.
