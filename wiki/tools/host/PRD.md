# Host Readiness Product Requirements

## Purpose

A new or rebuilt host has to run the repository's Verilator simulation
(native and cocotb) and Quartus synthesis/fit before any issue work can be
validated. Its prerequisites are spread over several tools: a pinned
Verilator release, the pinned cocotb package, Git LFS for worktree checkout,
and the per-project Quartus resolution (`QUARTUS_SH`, `PATH`, `QUARTUS_BIN`,
`QUARTUS_ROOTDIR`). A gap usually surfaces late, as an opaque compile error.
The supported hosts are Ubuntu 24.04 under WSL2 and native Arch Linux
(Omarchy). Both use a native Linux Quartus at `~/intelFPGA_lite/25.1/quartus`;
a Windows-only Quartus on WSL2 is a fallback.

## User outcomes

The user can:

1. run one read-only command that names the host kind and reports every
   prerequisite as PASS, FAIL or WARN, exiting nonzero only on FAIL;
2. copy an exact remediation command for every failed or warned item, in the
   host's own package manager (apt or pacman);
3. on WSL2 with only a Windows Quartus install, generate forwarders so the
   existing project flows run the Windows binaries without modification;
4. get the same report as JSON for agents and scripts.

## Exclusions

The tool installs nothing, builds nothing, edits no shell profile and never
touches FPGA cables or boards. It does not change any project Quartus flow.
Project-specific Quartus staging gaps are owned by those projects (for
example #178).
