# Repository Root Layout

This page owns the repository path map. Directories are created when a scoped
issue has real content; paths listed here are contracts, not a request to add
empty scaffolding.

| Path | Contents and authority |
| --- | --- |
| `AGENTS.md` | Normative agent operating contract and mandatory delivery policy. |
| `.agents/skills/` | Canonical repeatable agent procedures. |
| `.claude/skills` | Symlink to `.agents/skills`; never a second skill copy. |
| `.gitlab/` | GitLab issue and merge-request templates plus CI when introduced. |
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
| `wiki/showcase/` | README PNG/GIF gallery documentation and the exact curated placeholder, Doom and Linux assets with provenance/notices listed by the [DevOps policy](../bkm/bkm_devops.md#output-and-evidence), including issue #79's gated digital text-memory reconstructions. Other generated-media publication requires its owning issue's policy reconciliation. |
| `wiki/src/<project>/<block>/` | RTL block HAS, MAS, and associated plans. |
| `wiki/tools/<tool>/` | Mandatory PRD and SPEC for a tool. |
| `wiki/decisions/` | Historical rationale for accepted cross-cutting decisions. |
| `worktrees/` | Dedicated issue worktrees; only its guide is tracked. |
| `workdir/` | Ignored, disposable output scoped to the active worktree. |
| `workdir/local-issues/<id>/` | Root checkout only: an owner-authorized offline issue contract (`issue.md`) and its evidence, untracked and retained until mirrored to a GitLab issue. Issue records are never committed; link the GitLab issue instead. |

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

Issue #73 retains exactly `src/nand2linux/rtl/LICENSE-MAFIA` beside the
adapted SDRAM RTL. This required MIT notice is the sole non-HDL exception in
the product RTL layout check. Its bytes and copyright notice must match the
selected donor license hash in [Linux provenance](../../src/nand2linux/cfg/provenance.json).
Missing or altered notices and other non-HDL files still fail the check.

Common synthesizable RTL and canonical `macros.vh`/`assertion_macros.vh`
live directly in `src/common/rtl/`; common DV is grouped in
`src/common/dv/<block>/`. FPGA adapters and software belong in common
`fpga/` and `sw/` when needed. Project-neutral ownership is unchanged. Architecture stays at
`wiki/src/<project>/<block>/`; wiki directories do not mirror RTL/DV categories.
Do not add empty categories or compatibility copies of moved content.

The [ownership map](../ownership.md) identifies which document wins when
several paths touch one change.
