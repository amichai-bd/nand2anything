# FPGA Best Known Methodology

## Scope and target

This page owns repository-wide FPGA integration practice. The tool is Intel
Quartus; the initial board is the Terasic DE10-Lite. The default clock is
25 MHz (40 ns), chosen for clarity, quick builds and easy closure, not
maximum frequency.

| Layer | Owns | Where |
| --- | --- | --- |
| Reusable logic | project-neutral modules; no board choices | `src/common/` |
| Project integration | addresses, features, protocols | project wrappers |
| Board policy | binding logical ports to the board | board tops and constraints |

## Source and generated boundaries

| Content | Location (under the project) |
| --- | --- |
| Linux and Doom board RTL | `rtl/other/`, project prefix (CPU in `rtl/core/`, load/store in `rtl/ls/`) |
| Other projects' board wrappers | `fpga/` |
| Constraints and project settings | `fpga/` |
| Board tests | `dv/fpga/` |
| Launchers | `tools/` |
| Board configuration | `cfg/` |

Root tools and configuration stay shared. Reviewable sources are
SystemVerilog wrappers, pin assignments, timing constraints, project settings
and reproducible generated-IP parameters. Tool databases, reports,
programming images, logs and temporary generated HDL stay under `workdir/`.
Generated IP that must become source has its generator, exact parameters,
license, reproduction command and review boundary in its owning spec.

Quartus owns synthesis, fitting, timing, assembly and programming; it is not
a simulator. Simulation never depends on Quartus simulation libraries or
Questa; wrap a vendor primitive behind a synthesizable model or explicit
boundary. The [host BKM](bkm_host.md#host-routing) owns which host runs
Quartus and board work and the verified SOF handoff.

## Acceptance ladder

FPGA evidence is reported as distinct stages:

1. Verilator behavior tests for reusable and integrated RTL.
2. Structural validation of the board top, ports, source set and constraints.
3. Quartus compile with warning review and 25 MHz timing closure, when
   synthesis is in acceptance.
4. Programming and observed physical behavior, only when explicitly
   authorized.

Never claim physical success from simulation or synthesis. Before
programming, verify the device, target image and its hash, cable, pinout,
voltage assumptions and standing authorization; serialize access to shared
hardware.

SystemVerilog rules: [RTL BKM](bkm_rtl.md). Command and evidence rules:
[DevOps BKM](bkm_devops.md).
