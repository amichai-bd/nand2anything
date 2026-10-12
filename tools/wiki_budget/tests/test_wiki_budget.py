"""Unit tests for tools/wiki_budget on synthetic trees, plus the repository's
budget table in wiki/bkm/bkm_wiki.md."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import wiki_budget  # noqa: E402

BKM = """# Wiki BKM

## Word budgets

| Page type | Paths | Words |
| --- | --- | --- |
| DV | `**/DV.md` | 5 |
| Index | `**/README.md` | 3 |
| Block design | `src/*/*/**` | 6 |
| Tool | `tools/**` | 8 |
| Reference | `**` | 1,000 |

## Next section

| Not | a | rule |
"""

LONG = " ".join(["word"] * 12)
FILES = {
    "wiki/bkm/bkm_wiki.md": BKM,
    "wiki/README.md": "# Wiki\n\nindex\n",
    "wiki/src/p/blk/HAS.md": f"# Blk\n\n{LONG}\n",
    "wiki/src/p/blk/MAS.md": "# Blk MAS\n\n## Heading\n\nsmall\n",
    "wiki/src/p/blk/DV.md": f"# Blk DV\n<!-- wiki-budget: one test table per opcode -->\n\n## Map\n\n{LONG}\n",
    "wiki/tools/t/SPEC.md": "# T\n\n## Command line\n\nrun it\n",
    "wiki/tools/t/PRD.md": "# T PRD\n",
    "src/p/a.py": "# see wiki/tools/t/SPEC.md#command-line and wiki/src/p/blk/MAS.md#heading\n"
                  "# stale wiki/src/p/gone/HAS.md, wiki/tools/t/SPEC.md#nope\n"
                  "# url https://github.com/o/r/blob/abc/wiki/x/y.md is not ours\n",
    "src/p/tests/test_a.py": "FIXTURE = 'wiki/fake/page.md'\n",
}


class WikiBudgetTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        for rel, body in FILES.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)

    def tearDown(self):
        self._tmp.cleanup()

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wiki_budget.main([*argv, "--root", str(self.root)])
        return code, out.getvalue(), err.getvalue()

    def test_rules_parse_only_the_budget_table(self):
        rules = wiki_budget.parse_rules(BKM)
        self.assertEqual([r.kind for r in rules], ["DV", "Index", "Block design", "Tool", "Reference"])
        self.assertEqual(rules[0].globs, ("**/DV.md",))
        self.assertEqual(rules[-1].budget, 1000)
        with self.assertRaises(ValueError):
            wiki_budget.parse_rules("# no table\n")

    def test_first_matching_rule_wins(self):
        rules = wiki_budget.parse_rules(BKM)
        kind = lambda rel: wiki_budget.classify(rel, rules).kind  # noqa: E731
        self.assertEqual(kind("DV.md"), "DV")
        self.assertEqual(kind("src/p/blk/DV.md"), "DV")
        self.assertEqual(kind("src/p/rtl-diagram/README.md"), "Index")
        self.assertEqual(kind("src/p/blk/HAS.md"), "Block design")
        self.assertEqual(kind("src/p/blk/deep/x.md"), "Block design")
        self.assertEqual(kind("src/p/lineage.md"), "Reference")
        self.assertEqual(kind("tools/t/SPEC.md"), "Tool")

    def test_glob_stars_respect_folders(self):
        self.assertTrue(wiki_budget.glob_regex("src/*/README.md").match("src/p/README.md"))
        self.assertFalse(wiki_budget.glob_regex("src/*/README.md").match("src/p/q/README.md"))
        self.assertTrue(wiki_budget.glob_regex("**/x.md").match("x.md"))

    def test_words_justification_legacy_and_area(self):
        self.assertEqual(wiki_budget.words("a  b\n\tc | d"), 5)
        self.assertEqual(wiki_budget.justification("# T\n<!-- wiki-budget: big map -->\n"), "big map")
        self.assertEqual(wiki_budget.justification("# T\n## S\n<!-- wiki-budget: late -->\n"), "")
        self.assertEqual(wiki_budget.justification("# T\n<!-- wiki-budget: -->\n"), "")
        self.assertTrue(wiki_budget.legacy("src/p/blk/MAS.md"))
        self.assertFalse(wiki_budget.legacy("src/p/blk/HAS.md"))
        self.assertTrue(wiki_budget.legacy("tools/t/PRD.md"))
        self.assertFalse(wiki_budget.legacy("tools/t/DV.md"))
        self.assertFalse(wiki_budget.legacy("src/p/lineage.md"))
        self.assertEqual(wiki_budget.area("src/p/blk/HAS.md"), "src/p")
        self.assertEqual(wiki_budget.area("tools/t/SPEC.md"), "tools")
        self.assertEqual(wiki_budget.area("README.md"), "(root)")

    def test_dangling_references_check_pages_and_anchors(self):
        refs, unchecked = wiki_budget.dangling(self.root)
        self.assertEqual(unchecked, [])
        self.assertEqual(sorted(map(str, refs)), ["src/p/a.py:2: missing anchor wiki/tools/t/SPEC.md#nope",
                                                  "src/p/a.py:2: missing page wiki/src/p/gone/HAS.md"])
        self.assertEqual(refs[0].page, "src/p/gone/HAS.md")

    def test_own_source_cites_nothing_dangling(self):
        source = (HERE.parent / "wiki_budget.py").read_text()
        cited = [m.group(0) for m in wiki_budget.REF.finditer(source)]
        self.assertTrue(cited)  # it does cite real pages, e.g. the BKM
        for ref in cited:
            self.assertTrue((wiki_budget.REPO / ref.partition("#")[0]).is_file(), ref)
        self.assertEqual(wiki_budget.REF.findall("`wiki/...md` and wiki/<page>.md"), [])

    def test_scope_matches_folders_not_name_prefixes(self):
        (self.root / "wiki/src/p/platform2").mkdir(parents=True)
        (self.root / "wiki/src/p/platform2/HAS.md").write_text("# P2\n")
        (self.root / "src/p/b.py").write_text("# wiki/src/p/platform2/GONE.md\n")
        code, out, err = self.run_main("--check", "wiki/src/p/platform")
        self.assertEqual(code, 0, err)
        self.assertIn("files=0", out)
        code, _, err = self.run_main("--check", "wiki/src/p/platform2")
        self.assertEqual(code, 1)
        self.assertIn("platform2/GONE.md", err)

    def test_missing_site_dependencies_warn_in_report_and_fail_check(self):
        saved = sys.modules.get("wiki_site")
        sys.modules["wiki_site"] = None  # makes `import wiki_site` raise ImportError
        try:
            code, out, err = self.run_main()
            self.assertEqual(code, 0)
            self.assertIn("WARN: 3 anchor checks skipped", err)
            self.assertIn("dangling_refs=1", out)
            code, _, err = self.run_main("--check")
            self.assertEqual(code, 2)
            self.assertIn("ERROR: 3 anchor checks skipped", err)
            self.assertIn("markdown-it-py", err)
        finally:
            if saved is None:
                del sys.modules["wiki_site"]
            else:
                sys.modules["wiki_site"] = saved

    def test_report_is_default_and_exits_zero(self):
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        first = out.splitlines()[0]
        self.assertIn("files=7", first)
        self.assertIn("over_budget=2", first)
        self.assertIn("legacy=2", first)
        self.assertIn("dangling_refs=2", first)
        self.assertIn("wiki/src/p/blk/HAS.md", out)
        self.assertIn("wiki/src/p/blk/DV.md [justified]", out)

    def test_check_fails_on_unjustified_page_and_dangling_reference(self):
        code, out, err = self.run_main("--check")
        self.assertEqual(code, 1)
        self.assertIn("FAIL: wiki/src/p/blk/HAS.md: 14 words > 6 (Block design)", err)
        self.assertNotIn("blk/DV.md", err)
        self.assertIn("missing anchor", err)
        self.assertIn("FAIL: check failures=3", out)

    def test_check_is_scoped_to_the_named_paths(self):
        code, out, _ = self.run_main("--check", "wiki/src/p/blk/MAS.md")
        self.assertEqual(code, 0, out)
        self.assertIn("files=1", out)
        code, out, err = self.run_main("--check", "wiki/tools")
        self.assertEqual(code, 1)
        self.assertIn("files=2", out)
        self.assertIn("SPEC.md#nope", err)
        self.assertNotIn("gone/HAS.md", err)

    def test_json_output(self):
        code, out, _ = self.run_main("--json", "wiki/src/p")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["files"], 3)
        self.assertEqual(data["areas"]["src/p"]["legacy"], 1)
        self.assertEqual(len(data["dangling"]), 1)

    def test_missing_table_is_a_usage_error(self):
        (self.root / "wiki/bkm/bkm_wiki.md").write_text("# empty\n")
        code, _, err = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("Word budgets", err)

    def test_repository_table_covers_every_page(self):
        rules = wiki_budget.parse_rules((wiki_budget.REPO / wiki_budget.BKM).read_text())
        self.assertEqual(rules[-1].globs, ("**",), "the last row must be the catch-all")
        for rel in wiki_budget.wiki_pages(wiki_budget.REPO):
            wiki_budget.classify(rel, rules)


if __name__ == "__main__":
    unittest.main()
