# Repository Ownership Map

Each fact has one owner; other pages link to it and may narrow, never restate
or weaken, it. When authorities disagree, stop the affected work and
reconcile them in the same issue; never keep competing copies.

| Fact | Canonical owner | Narrower authority |
| --- | --- | --- |
| Agent roles, safety, mandatory workflow | [`AGENTS.md`](../AGENTS.md) | Skills provide executable procedures. |
| Issue-to-merge commands and gates | [agent-flow skill](../.agents/skills/agent-flow/SKILL.md) | Issue acceptance and PR evidence. |
| Root paths and directory purpose | [Root layout](project/root-layout.md) | A subtree README indexes real contents. |
| Destinations, architecture comparison, project status and checkpoints | [Project architectures](project/architecture.md) | Block HAS and tool SPEC pages own detailed contracts; issues/PRs own delivery evidence. |
| Screen gallery, placeholders and media captions | [Screen showcase](showcase/README.md) | Capture issues own acquisition, verification, licensing and replacement; [DevOps](bkm/bkm_devops.md#output-and-evidence) owns publishable files. |
| SystemVerilog style and design defaults | [RTL BKM](bkm/bkm_rtl.md) | Block HAS pages define behavior and chosen architecture. |
| Per-PR performance numbers (IPC, fit, board) | [Performance history](perf-history/README.md) | The n2l [performance HAS](src/nand2linux/perf/HAS.md) owns measurement. |
| Verification method | [DV BKM](bkm/bkm_dv.md) | Block `DV.md` maps requirements to tests. |
| Build/tool shape and generated output | [DevOps BKM](bkm/bkm_devops.md) | Tool SPEC and `cfg/` own concrete behavior/data. |
| Host toolchains, versions and install procedures | [Host setup BKM](bkm/bkm_host.md) | [Host readiness SPEC](tools/host/SPEC.md) owns the checks; `cfg/host.json` and project `cfg/` own pins. |
| FPGA integration method | [FPGA BKM](bkm/bkm_fpga.md) | Board/project specifications and checked-in constraints. |
| Documentation form, page set, word budgets | [Wiki BKM](bkm/bkm_wiki.md) | Legacy MAS, FILES and PRD pages count as part of their HAS or SPEC until their [area merge](bkm/bkm_wiki.md#page-set). |
| Product behavior, interfaces and microarchitecture | `wiki/src/<project>/<block>/HAS.md` | SystemVerilog source implements it. |
| Common RTL promotion, provenance, and replacement of project-local copies | [Common RTL inventory](src/common/README.md) | Component HAS pages own approved interfaces. |
| Cross-project RV32IM execution, transactions, architectural observation, and promotion gates | [RISC-V ownership boundary](src/riscv/ownership.md) | nand2doom and nand2linux HAS pages own only project-specific policy; common RISC-V HAS pages own a block after approved promotion. |
| nand2linux platform behavior, composition and common boundary | [nand2linux platform HAS](src/nand2linux/platform/HAS.md) | — |
| nand2fabric processor/router mesh destination and unresolved design choices | [nand2fabric architecture](src/nand2fabric/README.md) | Future scoped mesh HAS/DV and demonstration issues; common block specs remain infrastructure owners. |
| nand2mario source lineage, license findings and reuse action | [nand2mario source lineage](src/nand2mario/source-lineage.md) | Core/system and later subsystem HAS pages own behavior and microarchitecture. |
| Tool outcomes, CLI/API and design | `wiki/tools/<tool>/SPEC.md` | Python source implements it. |
| Project/source lists and regression membership | Project `src/<project>/cfg/`; shared facts and composition in root `cfg/` | Tools validate and consume the data. |
| Executable implementation | `src/` or `tools/` | Tests demonstrate conformance; they do not redefine it. |
| Delivery scope and deferred work | GitHub issue | The PR supplies implementation and evidence. |
