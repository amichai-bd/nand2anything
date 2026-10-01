---
name: wiki-spec-writer
description: Create or update nand2anything roadmaps, requirements, architecture, common-component interfaces, module specifications, DV plans, and decisions as current source-of-truth documents.
---

# Wiki specification writer

Follow the canonical [wiki BKM](../../../wiki/bkm/bkm_wiki.md); this skill adds
the repeatable specification-writing procedure and does not redefine document
ownership.

Keep block architecture owners at `wiki/src/<project>/<block>/` even though
project implementation is category-first (Linux/Doom `rtl/{core,ls,other}/`,
other projects' `rtl/<block>/`, and `dv/<block>/`).
Use the root-layout contract for source, tools, and configuration links;
do not move wiki pages merely to mirror implementation categories.

Use the [project architecture owner](../../../wiki/project/architecture.md)
for destinations. Separate them from implemented checkpoints and exact
simulation/native/physical evidence; preserve authorship and unresolved choices
instead of filling gaps with an invented design or relabelled historical result.

Determine the single owning page. Describe current requirements, interfaces,
timing, failure behavior, consumers, and verification obligations precisely
enough for independent implementation and test. The default system clock is
25 MHz. Common-component specs distinguish their stable shared contract from
project-wrapper policy.

Link to source and tests; do not mirror them or turn the spec into a delivery
diary. Separate requirements from design choices and record unresolved choices
as issues. Update affected cross-links together. Check links, paths,
terminology, and examples locally. Historical rationale belongs in an explicit
decision record rather than the current contract.
