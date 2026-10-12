# Repository Ownership Map

Each fact has one owner; other pages link to it and may only narrow it.
Conflicts are reconciled per AGENTS.md.

| Fact | Canonical owner | Narrower authority |
| --- | --- | --- |
| Agent roles, safety, mandatory workflow, canonical layout | [`AGENTS.md`](../AGENTS.md) | Skills hold procedures. |
| Issue-to-merge commands and gates | [agent-flow skill](../.agents/skills/agent-flow/SKILL.md) | Issue acceptance, PR evidence. |
| Path rules beyond AGENTS.md | [Root layout](project/root-layout.md) | Subtree READMEs index contents. |
| Destinations, project status and checkpoints | [Project architectures](project/architecture.md) | Block HAS and tool SPECs; issues/PRs own delivery evidence. |
| Screen gallery and media captions | [Screen showcase](showcase/README.md) | Capture issues; [DevOps](bkm/bkm_devops.md#output-and-evidence) owns publishable files. |
| SystemVerilog style | [RTL BKM](bkm/bkm_rtl.md) | Block HAS pages. |
| Per-PR performance numbers (IPC, fit, board) | [Performance history](perf-history/README.md) | n2l [performance HAS](src/nand2linux/perf/HAS.md) owns measurement. |
| Verification method | [DV BKM](bkm/bkm_dv.md) | Block `DV.md` test maps. |
| Build/tool shape, regression evidence, CI, generated output | [DevOps BKM](bkm/bkm_devops.md) | Tool SPECs and `cfg/`. |
| Host toolchains and installs | [Host setup BKM](bkm/bkm_host.md) | [Host readiness SPEC](tools/host/SPEC.md); pins in `cfg/host.json` and project `cfg/`. |
| FPGA integration method | [FPGA BKM](bkm/bkm_fpga.md) | Board specs and constraints. |
| Documentation form, page set, word budgets | [Wiki BKM](bkm/bkm_wiki.md) | Legacy MAS, FILES and PRD pages count as their HAS or SPEC until their [area merge](bkm/bkm_wiki.md#page-set). |
| Product behavior, interfaces, microarchitecture | `wiki/src/<project>/<block>/HAS.md` | Source implements it. |
| Common RTL promotion and provenance | [Common RTL inventory](src/common/README.md) | Component HAS pages. |
| Cross-project RV32IM execution, transactions, observation, promotion gates | [RISC-V ownership boundary](src/riscv/ownership.md) | nand2doom/nand2linux HAS pages own project policy; common RISC-V HAS after promotion. |
| nand2linux platform behavior, composition, common boundary | [nand2linux platform HAS](src/nand2linux/platform/HAS.md) | — |
| nand2fabric mesh destination and open choices | [nand2fabric architecture](src/nand2fabric/README.md) | Future mesh HAS/DV issues; common specs stay infrastructure. |
| nand2mario source lineage, licenses, reuse | [nand2mario source lineage](src/nand2mario/source-lineage.md) | Subsystem HAS pages. |
| Tool outcomes, CLI/API, design | `wiki/tools/<tool>/SPEC.md` | Python source implements it. |
| Source lists and regression membership | Project `cfg/`; shared facts in root `cfg/` | Tools consume them. |
| Executable implementation | `src/`, `tools/` | Tests show conformance, never redefine it. |
| Delivery scope and deferred work | GitHub issue | The PR supplies evidence. |
