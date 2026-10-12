# Wiki Best Known Methodology

## Purpose and authority

The wiki describes the current product and engineering contract. It owns
requirements, architecture, interfaces, microarchitecture decisions, DV plans,
tool requirements and behavior, roadmaps, and explicit decision records. It
links to source, configuration, and tests rather than copying them.

Choose one owning page for each fact. Current requirements use normative,
present-tense language. Historical rationale belongs in a decision record;
delivery history belongs in issues and pull requests. Deferred work belongs
in an assigned issue, not an ownerless TODO.

## Page set

Each block or tool folder holds two pages:

| Folder | Design page | Verification page |
| --- | --- | --- |
| `wiki/src/<project>/<block>/` | `HAS.md`: requirements, interface, architecture and microarchitecture, file map | `DV.md`: strategy and requirement-to-test map |
| `wiki/tools/<tool>/` | `SPEC.md`: outcomes, CLI/API, behavior, failures, files | `DV.md`, only when tests need more than a table in `SPEC.md` |

`HAS.md` and `SPEC.md` keep their names because they are the most-cited
pages in code, tests and wiki links. Legacy `MAS.md`, `FILES.md`, `PRD.md`
and other extra block or tool pages stay valid until their area PR merges
them into the design page; new content goes into the two-page set. Project folders
(`wiki/src/<project>/README.md`), BKMs, records and indexes keep their own
pages. Common blocks use `<project> = common` and list every consumer and
compatibility obligation. Create folders only for real blocks and tools.

## Concision

- Lead with the contract. No "this page describes" preamble.
- Use tables for interfaces, registers, commands and test maps; prose only for
  rationale.
- One fact, one place: link to the owner instead of restating it, including
  AGENTS.md, BKM and skill rules.
- No delivery or history narrative: that belongs in issues and PRs. Rationale
  worth keeping goes in a decision record.

## Word budgets

Budgets are soft. A page over budget carries
`<!-- wiki-budget: <one-line reason> -->` before its first `##` heading, or an
issue agrees a split. [`wiki_budget`](../tools/wiki-budget/SPEC.md) reads this
table; the first matching row wins and paths are relative to `wiki/`.

| Page type | Paths | Words |
| --- | --- | --- |
| DV | `**/DV.md`, `**/*-dv.md` | 2,000 |
| Project overview | `src/*/README.md` | 1,500 |
| Showcase | `showcase/**` | 1,000 |
| Index | `**/README.md` | 400 |
| Record | `perf-history/**`, `src/*/perf/studies/**`, `src/*/perf/decisions.md`, `src/*/perf-history.md`, `src/*/performance-*.md` | 2,500 |
| Block design | `src/*/*/**` | 2,500 |
| Tool | `tools/**` | 3,000 |
| Reference | `**` | 2,500 |

## Condensing or merging a page

1. Inventory normative statements, numbers, test anchors and inbound links:
   `grep -rn '<old path>' AGENTS.md README.md .agents .github cfg src tools wiki`.
2. Rewrite to the [skill templates](../../.agents/skills/wiki-spec-writer/SKILL.md#templates),
   keeping every requirement, interface, number and test mapping.
3. Delete merged pages; do not leave redirect stubs. Update every inbound link
   and `cfg/wiki_nav.json` in the same PR. Keep a heading's text when code or
   tests cite its anchor, or update those citations. External URLs to deleted
   pages may 404: list every deleted path and its replacement in the PR body.
4. Prove it: `python3 -B tools/wiki_budget/wiki_budget.py --check <area>` and
   the strict site build below are clean.

## Writing and maintenance

- State interfaces, units, widths, signedness, timing, reset, failure behavior,
  and defaults precisely enough for independent implementation and test.
- Separate requirements from design choices and label genuine unresolved
  choices. Link the issue that owns each deferred decision.
- Use repository-relative Markdown links and stable headings.
- Update an owning specification and its affected cross-links in the same PR as
  a behavior change. Name affected consumers and compatibility status.
- Validate local links, path examples, terminology, and front matter before
  review.

## Site navigation

The wiki is published as a static site by the
[wiki site tool](../tools/wiki-site/SPEC.md), whose tabs and sidebars come from
[`cfg/wiki_nav.json`](../../cfg/wiki_nav.json). A PR that adds, moves or
deletes a wiki page (`wiki/**/*.md` or a standalone `wiki/**/*.html`) updates
that file in the same PR: list the page once, in the tab and folder category
it belongs to. The `pages` workflow's strict build fails the PR on an
unlisted page, a dangling nav entry, or any broken link, anchor or asset;
run it locally first:

```text
python3 -B tools/wiki_site/wiki_site.py build --strict
```

The [ownership map](../ownership.md) resolves where facts belong, and the
[root-layout page](../project/root-layout.md) defines repository paths.
