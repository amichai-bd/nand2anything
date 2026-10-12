# Repository Root Layout

This page owns the repository path map. Paths are contracts, created only when
a scoped issue has real content; never add empty scaffolding.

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
| `wiki/showcase/` | Screen gallery pages and only the curated media, provenance and notices the [DevOps policy](../bkm/bkm_devops.md#output-and-evidence) lists; other media needs a policy change first. |
| `wiki/src/<project>/<block>/` | RTL block `HAS.md` and `DV.md` ([page set](../bkm/bkm_wiki.md#page-set)). |
| `wiki/tools/<tool>/` | Mandatory `SPEC.md` and optional `DV.md` for a tool. |
| `wiki/decisions/` | Rationale for accepted cross-cutting decisions. |
| `worktrees/` | Dedicated issue worktrees; only its guide is tracked. |
| `workdir/` | Ignored, disposable output scoped to the active worktree. |
| `workdir/evidence/<issue>/` | Root checkout only: untracked evidence an issue must retain after its worktree is removed. Never committed; the issue or PR names what is retained and why. |

Each nand2x project, including nand2Fabric when introduced, uses:

| Project-relative path | Contents |
| --- | --- |
| `rtl/` | Linux/Doom use `core/` for CPU execution, `ls/` for caches/TLB/MMU/load-store logic, and `other/` for peripherals/board integration; filenames use `n2l_`/`n2d_`. Other projects retain `rtl/<block>/`. |
| `dv/<block>/` | Python models/tests, fixtures, and simulation-only HDL tops. |
| `sw/` | Software, startup code, and linker scripts. |
| `fpga/` | Pin/timing constraints and synthesis integration; Linux/Doom board RTL lives in `rtl/other/`. |
| `tools/` | Project-specific helpers and their unit tests. |
| `cfg/` | Project targets, source lists, and other declarative project facts. |

Board verification lives in `dv/fpga/`. Root `tools/` and `cfg/` hold only
shared functionality and configuration. The shared builder is
`python3 tools/build/build.py`; root `cfg/targets.json` lists the project
registries, whose paths resolve from the repository root. Target names are
independent of file placement.

Every project's `rtl/` tree is HDL-only (`.sv`, `.svh`, `.v`); other files
fail the layout check. nand2linux and nand2doom use `rtl/{core,ls,other}/`
with the project prefix, and
[Linux provenance](../../src/nand2linux/cfg/provenance.json) records
owner-authorized baseline adaptations without a licence file beside the RTL.
Elsewhere, an adapted third-party block may keep its licence beside it as
`LICENSE-<name>.txt` (for example nand2mario's
`rtl/storage/LICENSE-sdram-controller.txt`), the only accepted exception.

Common RTL and the canonical `macros.vh`/`assertion_macros.vh` live flat in
`src/common/rtl/`; common DV in `src/common/dv/<block>/`; common FPGA adapters
and software in `fpga/` and `sw/` when needed. Architecture stays at
`wiki/src/<project>/<block>/`, not mirroring RTL/DV categories. No empty
categories or compatibility copies of moved content. The
[ownership map](../ownership.md) decides which document wins when several
paths touch one change.
