# Wiki site

Publishes the root [README](../../../README.md) and the whole `wiki/` tree as
a fast static HTML site (navigation, search, page outline) at
`https://amichai-bd.github.io/nand2anything/`, rebuilt from `main` on every
push, and fails a pull request that would publish a broken link or an
unlisted page.

## Outcomes

Readers:

1. Land on the root README and move between tabs: Home, Project, Specs,
   Tools, BKM, Showcase, Perf, Presentations.
2. Browse a collapsible sidebar following the `wiki/` folders, an "On this
   page" outline following the scroll, and title/heading search on every page.
3. See highlighted code, Mermaid diagrams, tables, GitHub-compatible heading
   anchors, images and GIFs, in light or dark mode (OS default, remembered toggle), at
   desktop or phone width.
4. Open standalone HTML pages (presentations, RTL diagrams) full screen; the
   [n2l performance dashboard](https://amichai-bd.github.io/nand2anything/n2l-perf/)
   keeps its URL.
5. Follow links into code to the file on GitHub at the built commit.

Maintainers build locally in seconds (previewable from `file://` or any
static server) and get a failing PR check naming the file for a broken link,
anchor or asset, an unlisted wiki page, or a dangling nav entry.

Requirements: one Python generator using only `markdown-it-py` 3.x
(CommonMark plus GFM tables and strikethrough, no plugins) and `pygments`
2.x; no Node, framework or view-time CDN (the one browser library, Mermaid,
is vendored); same tree and commit give the same
bytes; navigation explicit in [`cfg/wiki_nav.json`](../../../cfg/wiki_nav.json)
with every published page listed exactly once; deployment on the self-hosted
runners, independent of `ci-gate`. Every runner has markdown-it-py 3.0.0 and
pygments 2.17.2 (the Omarchy runner through a user-site pip pin, per the
[host BKM](../../bkm/bkm_host.md#inventory)), both `level0_python_modules` in
[`cfg/host.json`](../../../cfg/host.json) checked by the
[host check](../host/SPEC.md).

Exclusions: full-text search, edit links, last-updated dates, versions,
custom domain, PR previews, restructuring wiki content, owning the n2l
dashboard (its generator writes `docs/n2l-perf/`). The repository is private
while Pages is public by owner choice; code links show GitHub's 404 to
readers without access.

## Command line

```text
python3 -B tools/wiki_site/wiki_site.py build [--strict] [--out DIR] [--sha SHA]
```

`build` replaces `--out` (default `workdir/wiki-site/`). `--sha` names the
commit in GitHub links (default `git rev-parse HEAD`). Each problem prints to
stderr as `WARN: <file>: <problem>` (`ERROR:` with `--strict`), then one
stdout summary:

```text
PASS: pages=251 standalone=8 assets=174 generated_indexes=80 links=2794 search_index_bytes=104878 problems=0 seconds=1.8 out=...
```

Exit 0 success; 1 `--strict` found a problem; 2 the commit cannot be
resolved. Without `--strict` the site is still written.

## Published tree

| Source | Site path |
| --- | --- |
| `README.md` | `index.html` (landing page) |
| `wiki/**/README.md` | `<folder>/index.html` |
| `wiki/**/*.md` | same path with `.html` |
| other files under `wiki/`, including standalone `.html` | same path, byte for byte |
| `docs/n2l-perf/**` | `n2l-perf/**`, byte for byte |
| linked folder or nav category without `README.md` | generated `<folder>/index.html` listing pages, subfolders, files |
| theme and search | `assets/wiki.css`, `assets/wiki.js`, `assets/search-index.js` |
| vendored Mermaid | `assets/mermaid.min.js`, `assets/mermaid-LICENSE.txt`, byte for byte |

Two sources publishing one path is a problem. Hidden files are skipped;
`docs/index.html` is not published.

## Links

Every Markdown link, image and raw-HTML `href`/`src` resolves relative to its
source:

| Target | Output |
| --- | --- |
| Scheme URL or `//host` | Unchanged. |
| Inside the published tree | Relative site link: `.md` to `.html`, `README.md` and folders to `index.html`, `#anchor` kept. All site URLs are relative (works from `file://`, a local server, `/nand2anything/`). |
| Elsewhere in the repository | `https://github.com/amichai-bd/nand2anything/blob/<sha>/<path>` (`tree/` for a folder); images add `?raw=true`. |

A problem: a missing file or folder, a link leaving the repository, or a
missing anchor. Anchors are checked for every Markdown target, in or out of
the wiki, and `.html` targets (`id` and `name`). A folder link's anchor is
checked against its `README.md`, else its generated index (only its heading);
an anchor on an unpublished README-less folder is a problem. Fragments are
percent-decoded for matching (`#caf%C3%A9` matches `## Café`) and emitted
unchanged.

Heading anchors follow GitHub: plain text (inline code included) lowercased,
every character not a letter, mark, number, `_`, `-` or space removed, spaces
to `-`. Slugs are allocated in page order as github-slugger does: a taken slug
(natural or generated) becomes `<base>-N` with the next free `N`, so `A`,
`A-1`, `A` give `a`, `a-1`, `a-2`, and `A`, `A`, `A-1` give `a`, `a-1`,
`a-1-1`. Raw-HTML `id` and `name` are anchors too.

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

A tab has a `label` and ordered `items` and links to its first item.

| Item | Meaning |
| --- | --- |
| `"path"` or `{"path", "label"}` | Markdown or standalone `.html` page; label defaults to the first H1 or `<title>`. |
| `{"dir", "label", "items"}` | Collapsible category for one folder, linking its `README.md` (listed implicitly) or a generated index; label defaults to the folder name; every item must be inside the folder. |
| `{"label", "href"}` | Another published file (site-root relative) or an `http(s)` URL. |

Nav drift problems: an unlisted published page (`README.md`, `wiki/**/*.md`,
`wiki/**/*.html`: `cfg/wiki_nav.json: page <path> is not listed ...`); a
listed path that is not a published page, a missing category folder or an
`href` to an unpublished file; a page listed twice or an item outside its
category. New pages join the nav in the same PR
([wiki BKM](../../bkm/bkm_wiki.md#site-navigation)).

## Pages

Every page has a sticky navbar (title, tabs, search, theme toggle), the active
tab's sidebar with the page highlighted and its categories open, a content
column of at most 75 characters, and above 1200 px an "On this page" list of
H2/H3 headings highlighting the one at the viewport top. Below 997 px the
sidebar is a drawer that also holds the tabs. A page belongs to the tab that
lists it; a generated index to its category's tab, or the tab of the first
listed page under it.

Fenced code is highlighted when the info string names a pygments lexer (`sh`,
`shell` map to `bash`); `text`, empty and unknown are plain. The theme is set
before first paint from `localStorage.theme`, else `prefers-color-scheme`.

A `mermaid` fence becomes `<pre class="mermaid">` holding its escaped
source, not highlighted. On a page that has one, `wiki.js` loads
`assets/mermaid.min.js` (a script, so `file://` works; no network), draws
every diagram with `securityLevel: "strict"` and Mermaid's `default` (light)
or `dark` theme, and redraws from the kept source when the theme changes.
Other pages never load it. The bundle is Mermaid 11.4.1 `dist/mermaid.min.js`
from the npm tarball `mermaid-11.4.1.tgz` (integrity `sha512-Mb01JT/x6CKDWaxigwfZYuYmDZ6xtrNwNlidKZwkSrDaY9n90tdrJTV5Umk+wP1fZscGptmKFXHsXMDEVZ+Q6A==`),
unmodified (SHA-256 `a43bc1afd446f9c4cc66ac5dd45d02e8d65e26fc5344ec0ef787f88d6ddb6f9e`), MIT
licensed; it is plain Git (not LFS, which the Pages checkout skips), marked
`-whitespace -diff linguist-vendored` in `.gitattributes`. An
upgrade replaces both vendored files and this provenance in one PR.

Search loads `assets/search-index.js` (a script, so `file://` works) on first
focus: every listed page's title, site path and H2/H3 headings with anchors,
about 100 KiB. Title matches rank before heading matches; every
whitespace-separated word must appear (case-insensitive). `/` focuses; arrows
and Enter pick.

## Pages workflow

[`.github/workflows/pages.yml`](../../../.github/workflows/pages.yml) runs on
`[self-hosted, n2a-ci]` ([CI runners](../../bkm/bkm_host.md#ci-runners)):

| Event | Jobs |
| --- | --- |
| PR to `main` touching `wiki/**`, `README.md`, `docs/**`, `cfg/wiki_nav.json`, `tools/wiki_site/**` or the workflow | `build`: `wiki_site.py build --strict --sha $GITHUB_SHA`; no deployment. |
| Push to `main`, `workflow_dispatch` | `build`, `actions/upload-pages-artifact`, then `deploy` with `actions/deploy-pages` (`pages: write`, `id-token: write`, environment `github-pages`, concurrency group `pages` without cancellation). |

Actions are SHA-pinned as in `ci.yml`. The Pages source is "GitHub Actions";
the workflow is not a required check.

## Files

| Path | Role |
| --- | --- |
| [`tools/wiki_site/wiki_site.py`](../../../tools/wiki_site/wiki_site.py) | Scan, nav check, link rewriting, rendering, search index. |
| [`tools/wiki_site/theme/wiki.css`](../../../tools/wiki_site/theme/wiki.css) | Theme; pygments `default` (light) and `github-dark` rules appended at build. |
| [`tools/wiki_site/theme/wiki.js`](../../../tools/wiki_site/theme/wiki.js) | Theme toggle, mobile sidebar, scroll spy, search, Mermaid drawing. |
| [`tools/wiki_site/theme/vendor/`](../../../tools/wiki_site/theme/vendor/) | Pinned Mermaid bundle and its license. |
| [`tools/wiki_site/tests/test_wiki_site.py`](../../../tools/wiki_site/tests/test_wiki_site.py) | Unit tests and the repository nav-drift check. |

## Tests

`python3 -B -m unittest tools/wiki_site/tests/test_wiki_site.py` (about
1.5 s): slug rules and collision allocation; link rewriting (wiki, folder,
out-of-wiki file and folder, raw HTML, anchors); broken link, anchor and asset
reports; folder-link anchors against README or generated index;
percent-encoded anchors; strict and lenient CLI; determinism; nav drift
(unlisted, dangling, duplicate, missing folder, dead `href`, item outside
folder); sidebar labels and active state; generated indexes; byte-identical
passthrough of HTML, assets and the dashboard; Mermaid fences to escaped
`pre.mermaid` with other fences unchanged and the vendored bundle shipped. The repository test checks
`cfg/wiki_nav.json` against the tree, so `ci-gate` selects it when the nav
changes.
