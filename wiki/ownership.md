# Repository Ownership Map

Each fact has one canonical owner. Other pages link to it and may add narrower
requirements without restating or weakening the parent contract.

| Fact | Canonical owner | Narrower authority |
| --- | --- | --- |
| Agent roles, safety, mandatory workflow | [`AGENTS.md`](../AGENTS.md) | Skills provide executable procedures. |
| Issue-to-merge commands and gates | [agent-flow skill](../.agents/skills/agent-flow/SKILL.md) | Issue acceptance and PR evidence. |
| Root paths and directory purpose | [Root layout](project/root-layout.md) | A subtree README indexes real contents. |
| Cross-project destinations, architecture comparison and checkpoint distinction | [Project architectures](project/architecture.md) | Project HAS/MAS and tool PRD/SPEC retain detailed contract ownership; issues/PRs own delivery evidence. |
| README screen gallery, placeholder status and media captions | [Screen showcase](showcase/README.md) | Project capture issues own acquisition, verification, licensing and replacement; DevOps owns generated-output policy. |
| SystemVerilog style and design defaults | [RTL BKM](bkm/bkm_rtl.md) | Block HAS/MAS define behavior and chosen architecture. |
| Verification method | [DV BKM](bkm/bkm_dv.md) | Block DV plan maps requirements to tests. |
| Build/tool shape and generated output | [DevOps BKM](bkm/bkm_devops.md) | Tool PRD/SPEC and `cfg/` own concrete behavior/data. |
| FPGA integration method | [FPGA BKM](bkm/bkm_fpga.md) | Board/project specifications and checked-in constraints. |
| Documentation form and maintenance | [Wiki BKM](bkm/bkm_wiki.md) | Each named HAS, MAS, PRD, SPEC, roadmap, or decision. |
| Product behavior and interfaces | `wiki/src/<project>/<block>/HAS.md` | MAS selects implementation. |
| Product microarchitecture | `wiki/src/<project>/<block>/MAS.md` | SystemVerilog source implements it. |
| Common RTL promotion, provenance, and migration replacement | [Common RTL inventory](src/common/README.md) | Component HAS/MAS pages own approved interfaces when their implementation issue begins. |
| Cross-project RV32IM execution, transactions, architectural observation, and promotion gates | [RISC-V ownership boundary](src/riscv/ownership.md) | nand2doom and nand2linux HAS/MAS pages own only project-specific policy; common RISC-V HAS/MAS pages own a block after approved promotion. |
| nand2linux platform behavior and common boundary | [nand2linux platform HAS](src/nand2linux/platform/HAS.md) | The canonical platform MAS owns composition; history pages preserve retired evidence. |
| nand2fabric processor/router mesh destination and unresolved design choices | [nand2fabric architecture](src/nand2fabric/README.md) | Future scoped mesh HAS/MAS/DV and demonstration issues; common block specs remain infrastructure owners. |
| nand2linux migration provenance, disposition, and issue order | [nand2linux migration manifest](src/nand2linux/history/migration.md) | Implementation issues own one bounded slice and its delivery evidence. |
| nand2mario source lineage and staged migration action | [nand2mario migration manifest](src/nand2mario/migration.md) | Core/system and later subsystem HAS/MAS pages own behavior and microarchitecture. |
| Tool user requirements | `wiki/tools/<tool>/PRD.md` | SPEC defines the interface and design. |
| Tool CLI/API and implementation design | `wiki/tools/<tool>/SPEC.md` | Python source implements it. |
| Project/source lists and regression membership | Project `src/<project>/cfg/`; shared facts and composition in root `cfg/` | Tools validate and consume the data. |
| Executable implementation | `src/` or `tools/` | Tests demonstrate conformance; they do not redefine it. |
| Delivery scope and deferred work | GitHub issue | The PR supplies implementation and evidence. |

When authorities disagree, stop the affected work and reconcile the conflict in
the same issue. Do not preserve competing copies of a fact.
