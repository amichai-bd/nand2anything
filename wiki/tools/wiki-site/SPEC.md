# Wiki Site Specification

The [PRD](PRD.md) owns the outcomes. This page owns the command line, the nav
file, the publishing and link rules, the theme and the Pages workflow.

## Ownership and files

| Path | Role |
| --- | --- |
| [`tools/wiki_site/wiki_site.py`](../../../tools/wiki_site/wiki_site.py) | The generator: scan, nav check, link rewriting, rendering, search index. |
| [`tools/wiki_site/theme/wiki.css`](../../../tools/wiki_site/theme/wiki.css) | The theme; pygments light (`default`) and dark (`github-dark`) rules are appended at build time. |
| [`tools/wiki_site/theme/wiki.js`](../../../tools/wiki_site/theme/wiki.js) | Theme toggle, mobile sidebar, "On this page" scroll spy, title/heading search. |
| [`tools/wiki_site/tests/test_wiki_site.py`](../../../tools/wiki_site/tests/test_wiki_site.py) | Unit tests on synthetic trees, plus the repository nav-drift check. |
| [`cfg/wiki_nav.json`](../../../cfg/wiki_nav.json) | Tabs and sidebars. |
| [`.github/workflows/pages.yml`](../../../.github/workflows/pages.yml) | PR link check and `main` deployment. |

The generator needs `markdown-it-py` 3.x (CommonMark plus GFM tables and
strikethrough; no plugins) and `pygments` 2.x. The WSL runners have the Ubuntu
packages `python3-markdown-it` 3.0.0 and `python3-pygments` 2.17.2; both are
`level0_python_modules` in [`cfg/host.json`](../../../cfg/host.json), so the
[host check](../host/SPEC.md) reports them.

## Command-line contract

```text
python3 -B tools/wiki_site/wiki_site.py build [--strict] [--out DIR] [--sha SHA]
```

`build` replaces `--out` (default `workdir/wiki-site/`) with the site. `--sha`
names the commit in GitHub links (default `git rev-parse HEAD`). Every problem
is printed to stderr as `WARN: <file>: <problem>`, or `ERROR:` with
`--strict`, followed by one summary line on stdout:

```text
PASS: pages=251 standalone=8 assets=174 generated_indexes=80 links=2794 search_index_bytes=104878 problems=0 seconds=1.8 out=...
```

Exit status is 0 on success, 1 when `--strict` found a problem, and 2 when the
built commit cannot be resolved. Without `--strict` the site is still written
and problems are warnings.

## Published tree

| Source | Site path |
| --- | --- |
| `README.md` | `index.html` (the landing page) |
| `wiki/**/README.md` | `<folder>/index.html` |
| `wiki/**/*.md` | the same path with `.html` |
| any other file under `wiki/`, including the standalone `.html` pages | the same path, byte for byte |
| `docs/n2l-perf/**` | `n2l-perf/**`, byte for byte |
| a folder without `README.md` that a page links to, or that is a nav category | a generated `<folder>/index.html` listing its pages, subfolders and files |
| theme and search index | `assets/wiki.css`, `assets/wiki.js`, `assets/search-index.js` |

Two sources that publish to one path are a problem. Hidden files are skipped.
`docs/index.html` is not published; the landing page replaces it.

## Links

Every Markdown link, image and raw-HTML `href`/`src` in a published page is
resolved relative to its source file:

- URLs with a scheme, and `//host` links, are unchanged.
- A target inside the published tree becomes a relative link to its site
  path: `.md` becomes `.html`, `README.md` becomes `index.html`, a folder
  becomes its `index.html`, and the `#anchor` is kept. Every site URL is
  relative, so the site works from `file://`, a local server and under
  `/nand2anything/`.
- A target anywhere else in the repository (`src/`, `tools/`, `cfg/`,
  `.agents/`, `.github/`, `AGENTS.md`, ...) becomes
  `https://github.com/amichai-bd/nand2anything/blob/<sha>/<path>`, or `tree/`
  for a folder; an image adds `?raw=true`.

A link is a problem when its file or folder does not exist, when it leaves the
repository, or when its anchor is not in the target. Anchors are checked for
every Markdown target, in or out of the wiki, and for `.html` targets (their
`id` and `name` attributes). A folder link's anchor is checked against the page
it resolves to: the folder's `README.md`, else its generated index (whose only
anchor is its heading); an anchor on an unpublished folder without a README is
a problem. The fragment is percent-decoded before matching (`#caf%C3%A9`
matches `## Café`) and emitted unchanged.

Heading anchors follow GitHub: the heading's plain text (inline code
included) is lowercased, every character that is not a letter, mark, number,
`_`, `-` or space is removed, and each space becomes `-`. Slugs are allocated
in page order as github-slugger does: a slug already taken, whether natural or
generated, becomes `<base>-N` with the base's next free `N`, so `A`, `A-1`, `A`
give `a`, `a-1`, `a-2`, and `A`, `A`, `A-1` give `a`, `a-1`, `a-1-1`. Raw-HTML `id` and `name` attributes are
also anchors.

## Navigation file

```json
{
  "schema_version": 1,
  "title": "nand2anything",
  "tabs": [
    {"label": "Home", "items": ["README.md", "wiki/README.md"]},
    {"label": "Specs", "items": [{"dir": "wiki/src/nand2linux", "items": ["wiki/src/nand2linux/HAS.md"]}]},
    {"label": "Perf", "items": [{"label": "n2l performance dashboard", "href": "n2l-perf/index.html"}]}
  ]
}
```

Each tab has a `label` and ordered `items`; the tab links to its first item.
An item is one of:

| Form | Meaning |
| --- | --- |
| `"path"` or `{"path": ..., "label": ...}` | A Markdown page or standalone `.html` page. The label defaults to the page's first H1, or the HTML `<title>`. |
| `{"dir": ..., "label": ..., "items": [...]}` | A collapsible category for one folder. Its link is the folder's `README.md`, which the category lists implicitly, or a generated index. The label defaults to the folder name. Every item inside must be inside the folder. |
| `{"label": ..., "href": ...}` | A link to another published file (relative to the site root) or an `http(s)` URL. |

The build reports nav drift as problems:

- a published page (`README.md`, `wiki/**/*.md`, `wiki/**/*.html`) that is not
  listed: `cfg/wiki_nav.json: page <path> is not listed ...`;
- a listed path that is not a published page, a category folder that does not
  exist, or an `href` to an unpublished file;
- a page listed twice, or an item outside its category's folder.

A new wiki page is added to the nav file in the same PR, per the
[Wiki BKM](../../bkm/bkm_wiki.md#site-navigation).

## Pages

Every Markdown page has a sticky navbar (site title, tabs, search, theme
toggle), the active tab's sidebar with the current page highlighted and its
categories open, a content column of at most 75 characters, and, above
1200 px, an "On this page" list of its H2 and H3 headings that highlights the
heading at the top of the viewport. Below 997 px the sidebar becomes a drawer
that also holds the tabs. A page belongs to the tab that lists it; a
generated index belongs to its category's tab, or to the tab of the first
listed page under it.

Fenced code is highlighted by pygments when the info string names a lexer
(`sh` and `shell` map to `bash`); `text`, an empty info string and unknown
names are plain. The theme is chosen before first paint from
`localStorage.theme`, else `prefers-color-scheme`; the toggle stores the
choice.

Search loads `assets/search-index.js` (a script, so it works from `file://`)
on first focus. It holds every listed page's title, site path and H2/H3
headings with anchors; results are title matches first, then heading matches,
where every whitespace-separated word must appear (case-insensitive). `/`
focuses the box; arrows and Enter pick a result. The index is about 100 KiB.

## Pages workflow

`.github/workflows/pages.yml` runs on `[self-hosted, n2a-ci]`, the
[CI runners](../../bkm/bkm_host.md#ci-runners):

| Event | Jobs |
| --- | --- |
| Pull request to `main` touching `wiki/**`, `README.md`, `docs/**`, `cfg/wiki_nav.json`, `tools/wiki_site/**` or the workflow | `build`: `wiki_site.py build --strict --sha $GITHUB_SHA`. No deployment. |
| Push to `main`, `workflow_dispatch` | `build`, then upload with `actions/upload-pages-artifact`, then `deploy` with `actions/deploy-pages` (`pages: write`, `id-token: write`, environment `github-pages`, concurrency group `pages` without cancellation). |

Both actions are pinned by commit SHA, as in `ci.yml`. The Pages source is
"GitHub Actions"; the workflow is not a required check and does not change
`ci-gate`.

## Verification

`python3 -B -m unittest tools/wiki_site/tests/test_wiki_site.py` covers the
slug rules and github-slugger collision allocation, link rewriting (wiki, folder, out-of-wiki file and folder, raw
HTML, anchors), problem reports for broken links, anchors and assets, folder-link anchors
checked against the README or generated index, percent-encoded anchors, the
strict and lenient CLI, determinism, nav drift (unlisted page, dangling entry,
duplicate, missing folder, dead `href`, item outside its folder), sidebar
labels and the active state, generated folder indexes, and byte-identical
passthrough of HTML, assets and the dashboard. Its repository test checks that
`cfg/wiki_nav.json` has no drift against the current tree, so `ci-gate`
selects it when the nav file changes. The suite takes about 1.5 s.
