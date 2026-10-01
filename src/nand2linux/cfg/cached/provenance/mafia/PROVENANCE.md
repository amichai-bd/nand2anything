# Adopted RTL Provenance

Source: https://github.com/FPGA-MAFIA/fpga_mafia.git
Pinned revision: `0939fe7586f472942f64003c26048e1bf37e5c85`.
Original MIT notice is retained in [LICENSE](LICENSE).
Exact selected source hashes are recorded in [import-manifest.json](import-manifest.json).

This directory is project-owned experimental RTL on local branch `abd-dont-merge`.
No upstream DV, software, build scripts, FPGA project, VGA or PS2 implementation
is imported. RTL-only package and control headers are flattened into consumers.

Initial adaptation replaces ordinary legacy sequential macros with project macros,
expands priority/encoder helpers into explicit combinational logic, translates
legacy illegal-condition checks into common assertion vocabulary, renames
modules/packages into an isolated namespace, and normalizes signal/stage names.
These mechanical changes are not functional qualification.

## Functional Adaptation

- Explicit package qualification and project instance naming are in place.
- MC now captures and holds requests, routes responses by owner, and tolerates
  backing-memory stalls. The cache adapter permits one outstanding CPU request.
- Tag RAM uses a reset sweep; data RAM is not reset. Standalone synthesis
  infers 131,072 data bits and 11,264 tag bits without latches. This is not
  fitted-board timing or physical memory qualification.
- Big Core fetch validity, held memory requests and retirement observation were
  repaired; its CSR adapter reuses unchanged project `rv_csr`.
- The SDRAM controller was substantially rewritten around captured lines,
  25 MHz timing, CL2/BL8, correct bank/row/column mapping and periodic refresh.
- Native project tests exercise component behavior and project-built C execution,
  including a pin-level SDRAM model. No upstream DV or software was imported.
- CPU and host requests arbitrate through the same cache, including dirty-line
  readback and partial writes. Typed host-port tests cover concurrent progress.
- project-native platform RTL provides independent fetch/host instruction RAM and
  explicit UART boot. The CPU stays in reset until the first RESUME; host data
  traffic can populate SDRAM beforehand. Runtime HALT/reset-PC are not yet bound.
- Unused upstream CSR storage/address definitions, keyboard/VGA/UART records,
  tile-fabric records and duplicate platform memory-map constants were removed.
  The active project CSR and memory-map contracts remain authoritative.
- Load/store funct3 encodings now use canonical project constants. The imported
  unsigned-load enum rejected LHU and admitted reserved funct3 011; a native
  boot/retirement regression reproduced the failure and verified the fix.
- Integer registers now reset to zero to match project. The expanded C test exposed
  unknown callee-saved register values in its first stack-save retirement with
  the original unreset register file; no reference-model relaxation was added.

## Open Work

- Compact formatting and remaining unused private-type cleanup.
- Per-module state/reset and RAM inference audit.
- Multi-outstanding cache replay and instruction-cache qualification.
- Full project ISA/trap/CSR conformance and broader negative/randomized coverage.
- Serial-UART board verification and remaining project peripheral integration.

The existing FROG target is not replaced. See
the donor owning MAS at `wiki/src/rtl/MAS/MAS_mafia.md` (historical path in
the pinned donor tree).
