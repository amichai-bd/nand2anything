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

## Required specification shapes

RTL blocks use:

```text
wiki/src/<project>/<block>/HAS.md   high-level architecture specification
wiki/src/<project>/<block>/MAS.md   microarchitecture specification
```

The HAS owns purpose, externally observable behavior, interfaces, clock/reset
contracts, consumers, requirements, exclusions, and acceptance-level
verification. The MAS owns the selected module decomposition, state and data
flow, cycle timing, parameters, implementation invariants, and lower-level
verification obligations. Neither embeds the RTL or repeats repository-wide
style from the [RTL BKM](bkm_rtl.md).

Tools use:

```text
wiki/tools/<tool>/PRD.md   product requirements and user-visible outcomes
wiki/tools/<tool>/SPEC.md  CLI/API contract, design, failures, and tests
```

Common blocks use `<project> = common` and explicitly list all consumers and
compatibility obligations. Create these directories only for real blocks and
tools; do not scaffold empty specifications.

## Writing and maintenance

- State interfaces, units, widths, signedness, timing, reset, failure behavior,
  and defaults precisely enough for independent implementation and test.
- Separate requirements from design choices and label genuine unresolved
  choices. Link the issue that owns each deferred decision.
- Use repository-relative Markdown links and stable headings. Prefer tables for
  exact mappings and prose for rationale.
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
