---
name: wiki-spec-writer
description: Create, update or condense nand2anything roadmaps, requirements, architecture, common-component interfaces, block and tool specifications, DV plans, and decisions as concise current source-of-truth documents.
---

# Wiki specification writer

The [wiki BKM](../../../wiki/bkm/bkm_wiki.md) owns the page set, concision
rules, word budgets and merge procedure. This skill adds the writing steps and
templates.

## Procedure

1. Find the single owning page. A block has `HAS.md` (design) and `DV.md`;
   a tool has `SPEC.md` and an optional `DV.md`. Keep block owners at
   `wiki/src/<project>/<block>/`, not mirrored to `rtl/{core,ls,other}/`.
2. Write the contract: requirements, interface, timing, reset, failure
   behavior, consumers and verification, exact enough for independent
   implementation and test. Default clock is 25 MHz. Common specs separate
   the shared contract from project-wrapper policy.
3. Use the [project architecture owner](../../../wiki/project/architecture.md)
   for destinations; keep targets apart from simulation, synthesis and
   physical evidence, and record open choices as issues.
4. Cut: one fact in one place, tables over prose, no preamble, no history.
5. Check: links, paths and examples; `wiki_budget` and the strict site build
   ([BKM](../../../wiki/bkm/bkm_wiki.md#condensing-or-merging-a-page)).

## Templates

Omit empty sections. Requirement IDs (`<BLK>-R<n>`) tie `HAS.md` to `DV.md`.

`HAS.md`:

```markdown
# <Block> architecture

<2-4 sentences: what it is, consumers, clock/reset domain.>

## Requirements      | ID | Requirement |
## Interface         ports/registers/parameters tables, timing
## Architecture      decomposition, state, data flow, cycle timing, invariants
## Files             | Path | Role |
## Open choices      issue links
```

`DV.md`:

```markdown
# <Block> verification

## Strategy          model, stimulus, checkers, seeds (method: DV BKM)
## Test map          | Requirement | Test | Command |
## Gaps              issue links
```

Tool `SPEC.md`:

```markdown
# <Tool>

<2-4 sentences: who uses it, for what.>

## Outcomes          numbered user-visible outcomes
## Command line      synopsis, options table, exit codes
## Behavior          inputs, outputs, failures
## Files             | Path | Role |
## Tests             | Behavior | Test |
```
