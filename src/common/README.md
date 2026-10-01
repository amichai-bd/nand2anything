# Common components

Project-neutral packages, macros, clock/reset infrastructure, memories, UART,
VGA, reusable RTL, shared Python DV, and DE10-Lite adapters belong here.

A common component must have a documented interface, named real consumers,
focused common tests, and a stable compatibility boundary. Project-specific
timing, address maps, and behavior remain in thin project wrappers. The default
system clock is 25 MHz.

## Categories

- `rtl/`: flat synthesizable modules, `macros.vh`, and `assertion_macros.vh`.
- `dv/<block>/`: common Python tests and simulation-only fixtures.
- `fpga/`: shared FPGA adapters when needed.
- `sw/`: shared software when needed.

## Implemented foundations

- `rtl/` and `dv/clock_reset/`: reset synchronization, stable scalar CDC, and the bounded
  assertion/register macro vocabulary. See the canonical
  [architecture](../../wiki/src/common/clock_reset/HAS.md),
  [microarchitecture](../../wiki/src/common/clock_reset/MAS.md), and
  [verification plan](../../wiki/src/common/clock_reset/DV.md).
- `rtl/` and `dv/memory/`: portable one-clock synchronous inferred RAM. See the canonical
  [architecture](../../wiki/src/common/memory/HAS.md),
  [microarchitecture](../../wiki/src/common/memory/MAS.md), and
  [verification plan](../../wiki/src/common/memory/DV.md).
- `rtl/` and `dv/uart/`: 8-N-1 byte transmitter and synchronized receiver PHY. See the
  canonical [architecture](../../wiki/src/common/uart/HAS.md),
  [microarchitecture](../../wiki/src/common/uart/MAS.md), and
  [verification plan](../../wiki/src/common/uart/DV.md).
- `rtl/` and `dv/vga/`: parameterized raster coordinates, blanking, sync, and line/frame
  boundary events. See the canonical
  [architecture](../../wiki/src/common/vga/HAS.md),
  [microarchitecture](../../wiki/src/common/vga/MAS.md), and
  [verification plan](../../wiki/src/common/vga/DV.md).
