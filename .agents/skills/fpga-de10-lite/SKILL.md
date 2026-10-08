---
name: fpga-de10-lite
description: Add Quartus-compatible 25 MHz DE10-Lite integration, constraints, synthesis checks, and authorized physical tests while preserving reusable common blocks and Verilator boundaries.
---

# DE10-Lite FPGA flow

Follow the canonical [FPGA BKM](../../../wiki/bkm/bkm_fpga.md); this skill adds
the repeatable board-delivery procedure and does not redefine FPGA policy.

Read the board-top specification, pin/clock/reset contract, and device target.
Keep board wrappers separate from reusable RTL. Default system timing is 25 MHz.
Pin assignments, clock constraints, and generated-IP parameters are reviewable
source; build databases and programming images stay in `workdir/`.

Keep Linux/Doom board RTL in `rtl/other/`; CPU execution belongs in `rtl/core/`
and load/store logic in `rtl/ls/`. Other projects retain board wrappers in `fpga/`. Use
`fpga/` for constraints and project settings, `dv/fpga/` for board tests,
`tools/` for project launchers, and `cfg/` for board facts, all below
`src/<project>/`.

Use Quartus for compile, timing, and programming artifacts. Do not use Questa.
Verify reusable logic with Verilator and use structural checks to catch board
wrapper mistakes early.

Prefer heavy synthesis, fitting and timing analysis on the faster WSL2
desktop. Follow the [host BKM](../../../wiki/bkm/bkm_host.md#scope) for the
SOF, source/input/tool and timing/warning handoff; verify the received SOF
hash on Omarchy before authorized programming. Omarchy may still run smaller
simulations and useful Quartus builds. Preserve an already progressing fit.

Before programming, confirm the exact DE10-Lite device, image, cable, pinout,
voltage assumptions, and standing authorization. Serialize board use. Report
synthesis, timing, programming, and observed behavior as distinct evidence.
For a nand2linux PR, put the fit and board numbers in its performance-history
record ([fit and board numbers](../../../wiki/perf-history/README.md#fit-and-board-numbers)),
not in local files.
Observe the board's LEDs, 7-segment displays, and VGA monitor through the
[board webcam](../board-webcam/SKILL.md).
