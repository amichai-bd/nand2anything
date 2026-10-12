# Repository Root Layout

This page owns the repository path map. Directories are created when a scoped
issue has real content; paths listed here are contracts, not a request to add
empty scaffolding.

| Path | Contents and authority |
| --- | --- |
| `AGENTS.md` | Normative agent operating contract and mandatory delivery policy. |
| `.agents/skills/` | Canonical repeatable agent procedures. |
| `.claude/skills` | Symlink to `.agents/skills`; never a second skill copy. |
| `.github/` | GitHub issue and pull-request templates plus workflows when introduced. |
| `cfg/` | Shared target/regression facts and explicit project registry composition. |
| `src/common/` | Project-neutral packages, macros, memories, clock/reset, UART, VGA, reusable RTL, DV, and FPGA adapters with real consumers. |
| `src/nand2tetris/` | nand2tetris-owned RTL, DV, software, and integration. |
| `src/nand2mario/` | nand2mario-owned RTL, DV, software, and integration. |
| `src/nand2doom/` | nand2doom-owned RISC-V platform, DV, software, and integration. |
| `src/nand2linux/` | nand2linux-owned RISC-V platform, DV, software, and integration. |
| `src/nand2playground/` | Isolated hardware throughput experiments and their simulation targets; no product destination. |
| `tools/<tool>/` | General/shared Python developer/build tool implementation. |
| `wiki/bkm/` | Repository-wide engineering methods. |
| `wiki/project/` | Repository and cross-project architecture. |
| `wiki/showcase/` | README PNG/GIF gallery documentation and the exact curated placeholder, Doom, Linux and Tetris assets with provenance/notices listed by the [DevOps policy](../bkm/bkm_devops.md#output-and-evidence), including the gated Linux digital text-memory reconstructions, the DE2-115 Linux boot and donut readout GIFs with their webcam stills and manifest, and Tetris emulator-simulation stills/GIF, and each product project's generated architecture, level0-replay and stats panels with their level0 summary. Other generated-media publication requires a DevOps policy change first. |
| `wiki/src/<project>/<block>/` | RTL block `HAS.md` and `DV.md` ([page set](../bkm/bkm_wiki.md#page-set)). |
| `wiki/tools/<tool>/` | Mandatory `SPEC.md` and optional `DV.md` for a tool. |
| `wiki/decisions/` | Rationale for accepted cross-cutting decisions. |
| `worktrees/` | Dedicated issue worktrees; only its guide is tracked. |
| `workdir/` | Ignored, disposable output scoped to the active worktree. |
| `workdir/evidence/<issue>/` | Root checkout only: untracked evidence an issue must retain after its worktree is removed. Never committed; the issue or PR names what is retained and why. |

Each nand2x project, including nand2Fabric when introduced, uses this hierarchy:

| Project-relative path | Contents |
| --- | --- |
| `rtl/` | Linux/Doom use `core/` for CPU execution, `ls/` for caches/TLB/MMU/load-store logic, and `other/` for peripherals/board integration; filenames use `n2l_`/`n2d_`. Other projects retain `rtl/<block>/`. |
| `dv/<block>/` | Python models/tests, fixtures, and simulation-only HDL tops. |
| `sw/` | Software, startup code, and linker scripts. |
| `fpga/` | Pin/timing constraints and synthesis integration; Linux/Doom board RTL lives in `rtl/other/`. |
| `tools/` | Project-specific helpers and their unit tests. |
| `cfg/` | Project targets, source lists, and other declarative project facts. |

Board verification lives in `dv/fpga/`. Root `tools/` and `cfg/` own only
general/shared functionality and configuration. The shared builder remains
`python3 tools/build/build.py`; root `cfg/targets.json` explicitly lists the
project registries, whose paths and sources resolve relative to the repository.
Target names are independent of file placement.

Product RTL under `nand2linux` and `nand2doom` is HDL-only beneath `rtl/{core,ls,other}/`
with the project prefix. Non-HDL files under those trees fail the layout check.
[Linux provenance](../../src/nand2linux/cfg/provenance.json) records owner-authorized
baseline adaptations without an external copy-license notice beside the RTL.
Every other project's `rtl/` tree is likewise HDL-only (`.sv`, `.svh`, `.v`), with one
exception: an adapted third-party block keeps its licence notice beside it as
`LICENSE-<name>.txt` (for example nand2mario's
`rtl/storage/LICENSE-sdram-controller.txt`); the layout check accepts only that
pattern.

Common synthesizable RTL and canonical `macros.vh`/`assertion_macros.vh`
live directly in `src/common/rtl/`; common DV is grouped in
`src/common/dv/<block>/`. FPGA adapters and software belong in common
`fpga/` and `sw/` when needed. Project-neutral ownership is unchanged. Architecture stays at
`wiki/src/<project>/<block>/`; wiki directories do not mirror RTL/DV categories.
Do not add empty categories or compatibility copies of moved content.

The [ownership map](../ownership.md) identifies which document wins when
several paths touch one change.
