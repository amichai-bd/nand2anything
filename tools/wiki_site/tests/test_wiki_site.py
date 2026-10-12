"""Unit tests for tools/wiki_site on small synthetic trees, plus the
repository's nav-drift check against cfg/wiki_nav.json."""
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
import wiki_site  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"
BLOB = f"https://github.com/amichai-bd/nand2anything/blob/{SHA}"
TREE = f"https://github.com/amichai-bd/nand2anything/tree/{SHA}"


def tree(root: Path, files: dict[str, str | bytes]) -> None:
    for rel, body in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body if isinstance(body, bytes) else body.encode())


BASE = {
    "README.md": "# Home\n\nSee [the guide](wiki/guide.md#second-step), [code](src/a.py), "
                 "[rtl](src/rtl/), [specs](wiki/specs) and [top](#home).\n\n"
                 '<img src="wiki/pic.png" alt="pic">\n',
    "wiki/README.md": "# Wiki\n\n[back](../README.md) [skill](../.agents/SKILL.md#run)\n",
    "wiki/guide.md": "# Guide\n\n## First step\n\n## Second step\n\n## First step\n\n"
                     "![pic](pic.png) [dup](#first-step-1) [deck](deck.html#slide)\n\n"
                     "```python\nx = 1\n```\n",
    "wiki/specs/blk/HAS.md": "# Block HAS\n\n[guide](../../guide.md) [up](..)\n",
    "wiki/pic.png": b"\x89PNG fake",
    "wiki/deck.html": "<html><head><title>The  Deck</title></head><body id=\"slide\"></body></html>",
    "docs/n2l-perf/index.html": "<html>dashboard</html>",
    "src/a.py": "",
    "src/rtl/top.sv": "",
    ".agents/SKILL.md": "# Skill\n\n## Run\n",
}
NAV = {
    "schema_version": 1,
    "title": "Test",
    "tabs": [
        {"label": "Home", "items": ["README.md", "wiki/README.md", "wiki/guide.md"]},
        {"label": "Specs", "items": [{"dir": "wiki/specs", "items": [
            {"dir": "wiki/specs/blk", "items": [{"path": "wiki/specs/blk/HAS.md", "label": "HAS"}]}]}]},
        {"label": "More", "items": ["wiki/deck.html",
                                    {"label": "Dashboard", "href": "n2l-perf/index.html"}]},
    ],
}


class SiteCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        self.out = Path(self.tmp.name) / "out"
        tree(self.root, BASE)
        self.write_nav(NAV)

    def tearDown(self):
        self.tmp.cleanup()

    def write_nav(self, nav: dict) -> None:
        tree(self.root, {"cfg/wiki_nav.json": json.dumps(nav)})

    def build(self):
        return wiki_site.build(self.root, self.out, SHA)

    def page(self, rel: str) -> str:
        return (self.out / rel).read_text()


class SlugTest(unittest.TestCase):
    def test_github_rules(self):
        self.assertEqual(wiki_site.github_slug("Exact reset/SVA diagnostic admission"),
                         "exact-resetsva-diagnostic-admission")
        self.assertEqual(wiki_site.github_slug("Doom · BOARD: DE2-115, readback"), "doom--board-de2-115-readback")
        self.assertEqual(wiki_site.github_slug("`n2l_perf.py` record_hw"), "n2l_perfpy-record_hw")


class LinkRewriteTest(SiteCase):
    def test_clean_tree_builds_without_problems(self):
        problems, stats = self.build()
        self.assertEqual(problems, [])
        self.assertEqual(stats["pages"], 4)

    def test_links_are_rewritten(self):
        self.build()
        home = self.page("index.html")
        self.assertIn('href="wiki/guide.html#second-step"', home)
        self.assertIn(f'href="{BLOB}/src/a.py"', home)
        self.assertIn(f'href="{TREE}/src/rtl"', home)
        self.assertIn('href="wiki/specs/index.html"', home)
        self.assertIn('src="wiki/pic.png"', home)  # raw HTML attribute
        wiki = self.page("wiki/index.html")
        self.assertIn('href="../index.html"', wiki)
        self.assertIn(f'href="{BLOB}/.agents/SKILL.md#run"', wiki)
        has = self.page("wiki/specs/blk/HAS.html")
        self.assertIn('href="../../guide.html"', has)
        self.assertIn('href="../index.html"', has)  # `..` -> generated folder index

    def test_heading_anchors_follow_github_duplicates(self):
        self.build()
        guide = self.page("wiki/guide.html")
        self.assertIn('<h2 id="first-step">', guide)
        self.assertIn('<h2 id="first-step-1">', guide)
        self.assertIn('href="#first-step-1"', guide)
        self.assertIn('class="toc-l2"><a href="#second-step">Second step</a>', guide)

    def test_code_is_highlighted(self):
        self.build()
        self.assertIn('<pre class="highlight" data-lang="python"><code><span class="n">x</span>',
                      self.page("wiki/guide.html"))

    def test_mermaid_blocks_become_diagrams_and_ship_the_vendored_bundle(self):
        tree(self.root, {"wiki/guide.md": "# Guide\n\n## Second step\n\n```mermaid\nflowchart LR\n  A[a & <b>] --> B\n```\n\n"
                                          "```python\nx = 1\n```\n\n```text\nA --> B\n```\n"})
        self.assertEqual(self.build()[0], [])
        guide = self.page("wiki/guide.html")
        self.assertIn('<pre class="mermaid">flowchart LR\n  A[a &amp; &lt;b&gt;] --&gt; B\n</pre>', guide)
        self.assertEqual(guide.count('class="mermaid"'), 1)
        self.assertIn('<pre class="highlight" data-lang="python"><code><span class="n">x</span>', guide)
        self.assertIn('<pre class="highlight" data-lang="text"><code>A --&gt; B\n</code></pre>', guide)
        for vendored in wiki_site.MERMAID:
            src = wiki_site.HERE / "theme" / vendored
            self.assertEqual((self.out / "assets" / Path(vendored).name).read_bytes(), src.read_bytes())
        self.assertIn('assets/mermaid.min.js', (self.out / "assets" / "wiki.js").read_text())

    def test_broken_links_anchors_and_assets_are_reported(self):
        tree(self.root, {"wiki/guide.md": "# Guide\n\n[gone](missing.md) [bad](#nope) "
                                          "[far](../README.md#nope) ![img](no.png) [out](../src/none.py)\n"})
        problems, _ = self.build()
        text = "\n".join(problems)
        self.assertIn("wiki/guide.md: broken link missing.md", text)
        self.assertIn("wiki/guide.md: broken anchor #nope", text)
        self.assertIn("broken anchor ../README.md#nope", text)
        self.assertIn("broken link no.png", text)
        self.assertIn("broken link ../src/none.py", text)
        self.assertEqual(len(problems), 5 + 1)  # README's #second-step link now breaks too

    def test_strict_cli_fails_and_lenient_cli_warns(self):
        tree(self.root, {"wiki/guide.md": "# Guide\n\n[gone](missing.md)\n"})
        args = ["build", "--root", str(self.root), "--out", str(self.out), "--sha", SHA]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(wiki_site.main(args + ["--strict"]), 1)
            self.assertIn("ERROR: wiki/guide.md: broken link missing.md", err.getvalue())
            self.assertEqual(wiki_site.main(args), 0)
            self.assertIn("WARN: wiki/guide.md: broken link missing.md", err.getvalue())

    def test_build_is_deterministic(self):
        self.build()
        first = {p.relative_to(self.out): p.read_bytes() for p in sorted(self.out.rglob("*")) if p.is_file()}
        self.build()
        second = {p.relative_to(self.out): p.read_bytes() for p in sorted(self.out.rglob("*")) if p.is_file()}
        self.assertEqual(first, second)


class AnchorTest(SiteCase):
    """Review findings on #552: slug allocation, folder fragments, encoded fragments."""

    def strict(self) -> tuple[int, str]:
        args = ["build", "--strict", "--root", str(self.root), "--out", str(self.out), "--sha", SHA]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            rc = wiki_site.main(args)
        return rc, err.getvalue()

    def test_slug_allocation_skips_every_taken_slug(self):
        md = wiki_site.new_md()
        for text, want in (("# A\n## A-1\n## A\n", ["a", "a-1", "a-2"]),
                           ("# A\n## A\n## A-1\n", ["a", "a-1", "a-1-1"]),
                           ("# X\n## X\n## X\n## X-2\n", ["x", "x-1", "x-2", "x-2-1"])):
            page = wiki_site.Page(md, "p.md", text)
            self.assertEqual([a for _, _, a in page.headings], want, text)

    def test_link_to_third_collision_resolves(self):
        tree(self.root, {"wiki/guide.md": "# A\n\n## A-1\n\n## A\n\n[third](#a-2) [own](#a-1)\n"})
        tree(self.root, {"README.md": "# Home\n\n[g](wiki/guide.md#a-2)\n"})
        problems, _ = self.build()
        self.assertEqual(problems, [])
        guide = self.page("wiki/guide.html")
        self.assertEqual([guide.count(f'<h{n} id="{a}">') for n, a in ((1, "a"), (2, "a-1"), (2, "a-2"))], [1, 1, 1])

    def test_folder_link_fragments_are_checked_against_the_destination(self):
        tree(self.root, {"README.md": "# Home\n\n[readme ok](wiki/#wiki) [index ok](wiki/specs/#specs) "
                                      "[nested ok](wiki/specs/blk#blk)\n"})
        problems, _ = self.build()
        self.assertEqual(problems, [])
        self.assertIn('href="wiki/specs/index.html#specs"', self.page("index.html"))
        tree(self.root, {"README.md": "# Home\n\n[readme bad](wiki/#nope) [index bad](wiki/specs#nope) "
                                      "[tree bad](src/rtl/#nope)\n"})
        problems, _ = self.build()
        self.assertEqual(problems, [
            "README.md: broken anchor wiki/#nope (no #nope in wiki/README.md)",
            "README.md: broken anchor wiki/specs#nope (no #nope in wiki/specs/index.html)",
            "README.md: broken anchor src/rtl/#nope (no #nope in src/rtl)",
        ])
        rc, err = self.strict()
        self.assertEqual(rc, 1)
        self.assertIn("ERROR: README.md: broken anchor wiki/specs#nope", err)

    def test_percent_encoded_fragments_are_decoded_for_matching(self):
        tree(self.root, {"wiki/guide.md": "# Guide\n\n## Café\n\n[same](#caf%C3%A9) [enc](#%67uide)\n",
                         "README.md": "# Home\n\n[cross](wiki/guide.md#caf%C3%A9) [self](#%68ome)\n"})
        problems, _ = self.build()
        self.assertEqual(problems, [])
        self.assertIn('href="wiki/guide.html#caf%C3%A9"', self.page("index.html"))  # emitted encoded
        tree(self.root, {"README.md": "# Home\n\n[cross](wiki/guide.md#caf%C3%A8) [self](#%68omes)\n"})
        problems, _ = self.build()
        self.assertEqual(problems, [
            "README.md: broken anchor wiki/guide.md#caf%C3%A8 (no #cafè in wiki/guide.md)",
            "README.md: broken anchor #%68omes",
        ])
        self.assertEqual(self.strict()[0], 1)


class NavTest(SiteCase):
    def test_unlisted_page_fails(self):
        tree(self.root, {"wiki/new.md": "# New\n"})
        problems, _ = self.build()
        self.assertEqual(problems, ["cfg/wiki_nav.json: page wiki/new.md is not listed "
                                    "(add it to the tab and folder it belongs to)"])

    def test_dangling_entry_fails(self):
        nav = json.loads(json.dumps(NAV))
        nav["tabs"][0]["items"].append("wiki/gone.md")
        self.write_nav(nav)
        problems, _ = self.build()
        self.assertEqual(problems, ["cfg/wiki_nav.json: lists wiki/gone.md, which is not a published page"])

    def test_duplicate_missing_dir_and_dead_href_fail(self):
        nav = json.loads(json.dumps(NAV))
        nav["tabs"][0]["items"].append("wiki/guide.md")
        nav["tabs"][1]["items"].append({"dir": "wiki/nowhere", "items": []})
        nav["tabs"][2]["items"].append({"label": "x", "href": "nowhere/index.html"})
        self.write_nav(nav)
        problems, _ = self.build()
        self.assertEqual(sorted(problems), sorted([
            "cfg/wiki_nav.json: wiki/guide.md is listed more than once",
            "cfg/wiki_nav.json: category dir wiki/nowhere does not exist",
            "cfg/wiki_nav.json: link nowhere/index.html is not a published file",
        ]))

    def test_item_outside_its_category_folder_fails(self):
        nav = json.loads(json.dumps(NAV))
        nav["tabs"][0]["items"].remove("wiki/guide.md")
        nav["tabs"][1]["items"][0]["items"].append("wiki/guide.md")
        self.write_nav(nav)
        problems, _ = self.build()
        self.assertEqual(problems, ["cfg/wiki_nav.json: wiki/guide.md is not inside its category folder wiki/specs"])

    def test_sidebar_labels_tabs_and_active_page(self):
        self.build()
        has = self.page("wiki/specs/blk/HAS.html")
        self.assertIn('<a class="navbar-item active" href="../../../wiki/specs/index.html">Specs</a>', has)
        self.assertIn('<a class="active" href="../../../wiki/specs/blk/HAS.html">HAS</a>', has)
        self.assertIn("<details open><summary>", has)
        home = self.page("index.html")
        self.assertIn('<a class="active" href="index.html">Home</a>', home)
        self.assertIn('href="wiki/guide.html">Guide</a>', home)  # label defaults to the H1


class FolderIndexTest(SiteCase):
    def test_generated_index_lists_children(self):
        self.build()
        index = self.page("wiki/specs/index.html")
        self.assertIn('<h1 id="specs">specs</h1>', index)
        self.assertIn('<a href="blk/index.html">blk/</a>', index)
        blk = self.page("wiki/specs/blk/index.html")
        self.assertIn('<a href="HAS.html">Block HAS</a>', blk)

    def test_readme_folder_uses_the_readme(self):
        self.build()
        self.assertIn("<h1 id=\"wiki\">Wiki", self.page("wiki/index.html"))


class PassthroughTest(SiteCase):
    def test_html_and_assets_are_copied_unchanged(self):
        self.build()
        for src, out in (("wiki/deck.html", "wiki/deck.html"), ("wiki/pic.png", "wiki/pic.png"),
                         ("docs/n2l-perf/index.html", "n2l-perf/index.html")):
            self.assertEqual((self.out / out).read_bytes(), (self.root / src).read_bytes(), src)

    def test_html_label_comes_from_title(self):
        self.build()
        site = wiki_site.Site(self.root, SHA)
        site.scan()
        nav = wiki_site.Nav(NAV, site)
        self.assertIn('<li><a class="active" href="../wiki/deck.html">The Deck</a></li>',
                      nav.sidebar(NAV["tabs"][2], "wiki/deck.html", "../"))
        index = (self.out / "assets" / "search-index.js").read_text()
        self.assertIn('["The Deck","wiki/deck.html",[]]', index)


class RepositoryNavTest(unittest.TestCase):
    """cfg/wiki_nav.json lists every wiki page exactly once and nothing else."""

    def test_repository_nav_has_no_drift(self):
        site = wiki_site.Site(wiki_site.REPO, SHA)
        site.scan()
        nav = wiki_site.Nav(json.loads((wiki_site.REPO / "cfg/wiki_nav.json").read_text()), site)
        self.assertEqual(nav.problems + site.problems, [])


if __name__ == "__main__":
    unittest.main()
