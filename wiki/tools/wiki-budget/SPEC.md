# Wiki budget

Measures the wiki against the [wiki BKM](../../bkm/bkm_wiki.md) page set and
word budgets, so area condensation PRs can show before/after totals and gate
their own area.

## Outcomes

1. One command reports total files and words, per-area files, words,
   over-budget pages and legacy pages, and the largest over-budget pages.
2. `--check` fails on an over-budget page without a justification marker and
   on a `wiki/<page>.md[#anchor]` citation outside the wiki that no longer
   resolves, optionally limited to the named area.
3. Deterministic, offline, about one second; not wired into `ci-gate` until
   an area PR enables it for its area.

## Command line

```text
python3 -B tools/wiki_budget/wiki_budget.py [--check] [--top N] [--json] [PATH ...]
```

| Option | Effect |
| --- | --- |
| `PATH ...` | Limit pages, and citations by their cited page, to these `wiki/` folders or pages (`platform` does not match `platform2/`); default the whole wiki. |
| `--check` | Exit 1 on an unjustified over-budget page or a dangling citation. |
| `--top N` | Over-budget pages listed, largest excess first (default 25). |
| `--json` | Summary, per-area totals, dangling citations and every page as JSON. |

Exit status: 0 report or clean check, 1 check failures, 2 unreadable or
missing budget table, or `--check` with in-scope anchor citations that cannot
be checked because the [wiki site](../wiki-site/SPEC.md) dependencies
(markdown-it-py, pygments) are missing; the report only warns.

## Behavior

| Item | Rule |
| --- | --- |
| Pages | Every `wiki/**/*.md`. |
| Words | ASCII-whitespace tokens of the whole file, code and tables included. |
| Budget | First matching row of the BKM [Word budgets](../../bkm/bkm_wiki.md#word-budgets) table; `**` crosses folders, `*` does not. The table needs a final `**` row. |
| Justified | `<!-- wiki-budget: <reason> -->` before the first `##` heading. |
| Legacy | A Markdown page in a block folder (`src/<project>/<block>/`) other than `HAS.md`, `DV.md`, `README.md`, or in a tool folder other than `SPEC.md`, `DV.md`. Reported, never failed. |
| Area | `src/<project>`, else the first folder under `wiki/`, else `(root)`. |
| Dangling citation | A repository-relative `wiki/<page>.md[#anchor]` in tracked `AGENTS.md`, `README.md`, `.agents/`, `.github/`, `cfg/`, `src/` or `tools/` text whose page is missing or lacks the anchor (anchors as the [wiki site](../wiki-site/SPEC.md) computes them). URLs into other repositories and `test_*` modules (fixtures) are skipped. |

## Files

| Path | Role |
| --- | --- |
| [`tools/wiki_budget/wiki_budget.py`](../../../tools/wiki_budget/wiki_budget.py) | The report and check. |
| [`tools/wiki_budget/tests/test_wiki_budget.py`](../../../tools/wiki_budget/tests/test_wiki_budget.py) | Unit tests on synthetic trees, plus coverage of every repository page by the budget table. |

## Tests

| Behavior | Test |
| --- | --- |
| Table parsing, first-match rules, glob folders | `test_rules_parse_only_the_budget_table`, `test_first_matching_rule_wins`, `test_glob_stars_respect_folders` |
| Words, marker, legacy, area | `test_words_justification_legacy_and_area` |
| Missing pages and anchors, URL and fixture skips; the tool's own citations resolve | `test_dangling_references_check_pages_and_anchors`, `test_own_source_cites_nothing_dangling` |
| Scope by folder, not name prefix | `test_scope_matches_folders_not_name_prefixes` |
| Missing site dependencies: report warns, check exits 2 | `test_missing_site_dependencies_warn_in_report_and_fail_check` |
| Report, check, scope, JSON, usage error | `test_report_is_default_and_exits_zero`, `test_check_fails_on_unjustified_page_and_dangling_reference`, `test_check_is_scoped_to_the_named_paths`, `test_json_output`, `test_missing_table_is_a_usage_error` |
| Repository table covers every page | `test_repository_table_covers_every_page` |
