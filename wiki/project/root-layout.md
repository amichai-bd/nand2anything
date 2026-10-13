# Repository Root Layout

The canonical path map and per-project hierarchy (`rtl/`, `dv/<block>/`,
`sw/`, `fpga/`, `tools/`, `cfg/`) are the "Canonical layout and reuse" table
in [`AGENTS.md`](../../AGENTS.md). This page adds the path rules found nowhere
else. Paths are created only when a scoped issue has real content.

| Path | Rule |
| --- | --- |
| `.claude/skills` | Symlink to `.agents/skills`; never a second copy. |
| `.github/` | Issue and PR templates and workflows. |
| `wiki/showcase/` | Gallery pages plus only the media the [DevOps policy](../bkm/bkm_devops.md#output-and-evidence) lists. |
| `wiki/src/<project>/<block>/` | `HAS.md` and `DV.md` ([page set](../bkm/bkm_wiki.md#page-set)); does not mirror RTL/DV categories. |
| `wiki/tools/<tool>/` | `SPEC.md`, optional `DV.md`. |
| `wiki/decisions/` | Accepted cross-cutting decision rationale. |
| `workdir/evidence/<issue>/` | Root checkout only: untracked evidence kept after a worktree is removed; the issue or PR names what and why. |
| `cfg/targets.json` | Lists the project registries, whose paths resolve from the repository root; target names are independent of file placement. The builder is `python3 tools/build/build.py`. |
| `<project>/dv/fpga/` | Board verification. |
| `src/<project>/asic/` | Rule in [`AGENTS.md`](../../AGENTS.md#canonical-layout-and-reuse); the [ASIC tool](../tools/asic/SPEC.md#design-inputs) consumes it. |
| `src/common/rtl/` | Flat common RTL plus canonical `macros.vh` and `assertion_macros.vh`; common DV in `src/common/dv/<block>/`. |

Every project's `rtl/` tree is HDL-only (`.sv`, `.svh`, `.v`); the layout check
fails anything else. The one exception is an adapted third-party block's
licence beside it as `LICENSE-<name>.txt` (for example nand2mario's
`rtl/storage/LICENSE-sdram-controller.txt`). nand2linux records its
owner-authorized baseline adaptations in
[provenance](../../src/nand2linux/cfg/provenance.json) instead. No empty
categories or compatibility copies of moved content. The
[ownership map](../ownership.md) decides which document wins.
