# FPGA Best Known Methodology

## Scope and target

This page owns repository-wide FPGA integration practice. The initial tool and
board are Intel Quartus and the Terasic DE10-Lite. The default system clock is
25 MHz (40 ns), chosen for architectural clarity, quick builds, and easy timing
closure rather than maximum frequency.

An FPGA issue distinguishes reusable logic, project integration, and physical
board policy. Reusable modules remain in `src/common/`; project wrappers select
addresses, features, and protocols; board tops and constraints bind logical
ports to the DE10-Lite. Board-specific choices must not leak into common RTL.

## Source and generated boundaries

Linux and Doom board RTL lives in `src/<project>/rtl/other/` with the
project prefix; CPU execution and load/store logic use `rtl/core/` and
`rtl/ls/` respectively. Other projects retain board
wrappers in `fpga/`. Constraints and project settings live in `fpga/`, board
tests in `dv/fpga/`, project launchers in `tools/`, and board configuration in
`cfg/`, all under that project. Root tools/configuration remain shared.

Reviewable sources include SystemVerilog wrappers, pin assignments, timing
constraints, project settings, and reproducible generated-IP parameters. Tool
databases, reports, programming images, logs, and temporary generated HDL stay
under `workdir/`. If generated IP must become source, its owning specification
records the generator, exact parameters, license, reproduction command, and
review boundary.

Quartus owns synthesis, fitting, timing analysis, assembly, and programming
artifacts. It is not an RTL simulator. Verilator remains the only simulator,
and simulation must not depend on Quartus-generated simulation libraries or
Questa. Use a synthesizable model or explicit wrapper boundary for a vendor
primitive.

Prefer heavy Quartus synthesis, fitting and timing analysis on the faster
WSL2 desktop, with Omarchy primarily handling programming/loading, UART and
webcam interaction. The [host BKM](bkm_host.md#scope) owns this preference,
allowed board-host compute and the verified SOF/evidence handoff. Verify the
transferred SOF hash and target before separately authorized board use.

## Acceptance ladder

FPGA evidence is reported as distinct stages:

1. Verilator behavior tests for reusable and integrated RTL.
2. Structural validation of the board top, ports, source set, and constraints.
3. Quartus compile with warning review and 25 MHz timing closure when synthesis
   is in issue acceptance.
4. Programming and observed physical behavior only when explicitly authorized.

Never claim physical success from simulation or synthesis. Before programming,
verify the exact device, target image, cable, pinout, voltage assumptions, and
standing authorization; serialize access to shared hardware.

SystemVerilog rules are in the [RTL BKM](bkm_rtl.md), and command/evidence
rules are in the [DevOps BKM](bkm_devops.md).
