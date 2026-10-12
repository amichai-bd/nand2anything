"""Build the wiki as a static, Docusaurus-style HTML site.

The root README becomes `index.html`, every `wiki/**/*.md` page becomes an
HTML page at its mirrored path (`README.md` -> `index.html`), every other wiki
file and `docs/n2l-perf/` are copied byte for byte, and `cfg/wiki_nav.json`
supplies the tabs and sidebars. Links are rewritten: `.md` -> `.html`, folders
-> their index page, and paths outside the published tree -> GitHub URLs at
the built commit. `--strict` turns every broken link, anchor, missing asset
and nav drift into a failure. The same tree always builds the same bytes.
See wiki/tools/wiki-site/SPEC.md.
"""
from __future__ import annotations

import argparse
from html import escape
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from urllib.parse import quote, unquote

from markdown_it import MarkdownIt
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
NAV = "cfg/wiki_nav.json"
GITHUB = "https://github.com/amichai-bd/nand2anything"
DASHBOARD = ("docs/n2l-perf", "n2l-perf")  # copied unchanged to keep its URL
LEXER_ALIASES = {"sh": "bash", "shell": "bash", "console": "bash", "sv": "systemverilog"}
PLAIN = {"", "text", "txt", "plain"}
# Mermaid 11.4.1 (MIT), pinned and vendored so the site needs no view-time CDN.
MERMAID = ("vendor/mermaid.min.js", "vendor/mermaid-LICENSE.txt")
ATTR = re.compile(r"""(\b(?:href|src)\s*=\s*)(["'])(.*?)\2""", re.I | re.S)
HTML_ID = re.compile(r"""\b(?:id|name)\s*=\s*["']([^"']+)["']""", re.I)
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


def github_slug(text: str) -> str:
    """GitHub's heading anchor (github-slugger): lowercase, drop everything but
    letters, marks, numbers, `_`, `-` and spaces, then spaces -> `-`."""
    kept = (c for c in text.lower()
            if c in " -_" or unicodedata.category(c)[0] in "LMN" or unicodedata.category(c) == "Pc")
    return "".join(kept).replace(" ", "-")


def unique_slug(base: str, seen: dict[str, int]) -> str:
    """github-slugger's allocation: a taken slug gets the base's next free
    `-N`, skipping every slug already allocated (A, A-1, A -> a, a-1, a-2)."""
    slug = base
    while slug in seen:
        seen[base] += 1
        slug = f"{base}-{seen[base]}"
    seen[slug] = 0
    return slug


def site_path(src: str) -> str:
    """Published path of a source file (repo-relative POSIX)."""
    if src == "README.md":
        return "index.html"
    if src.startswith(DASHBOARD[0] + "/"):
        return DASHBOARD[1] + src[len(DASHBOARD[0]):]
    if src.endswith("/README.md"):
        return src[:-len("README.md")] + "index.html"
    if src.endswith(".md"):
        return src[:-3] + ".html"
    return src


def published(src: str) -> bool:
    return src == "README.md" or src.startswith("wiki/") or src.startswith(DASHBOARD[0] + "/")


def inline_text(token) -> str:
    out = []
    for child in token.children or ():
        if child.type in ("text", "code_inline", "text_special"):
            out.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            out.append(" ")
    return "".join(out).strip()


def new_md() -> MarkdownIt:
    return MarkdownIt("commonmark", {"html": True}).enable("table").enable("strikethrough")


class Page:
    """One Markdown source: tokens, title, heading anchors and explicit ids."""

    def __init__(self, md: MarkdownIt, src: str, text: str):
        self.src = src
        self.env: dict = {}
        self.tokens = md.parse(text, self.env)
        self.title = ""
        self.headings: list[tuple[int, str, str]] = []  # (level, text, anchor)
        self.ids: set[str] = set()
        seen: dict[str, int] = {}  # github-slugger occurrences
        for i, tok in enumerate(self.tokens):
            if tok.type == "heading_open":
                text_ = inline_text(self.tokens[i + 1])
                anchor = unique_slug(github_slug(text_), seen)
                tok.attrSet("id", anchor)
                self.tokens[i + 2].meta["anchor"] = anchor
                level = int(tok.tag[1])
                self.headings.append((level, text_, anchor))
                if level == 1 and not self.title:
                    self.title = text_
            for html in self._html(tok):
                self.ids.update(HTML_ID.findall(html))
        self.ids.update(a for _, _, a in self.headings)
        self.title = self.title or PurePosixPath(src).stem

    @staticmethod
    def _html(tok):
        if tok.type == "html_block":
            yield tok.content
        for child in tok.children or ():
            if child.type == "html_inline":
                yield child.content


class Site:
    def __init__(self, root: Path, sha: str):
        self.root = root
        self.sha = sha
        self.md = new_md()
        self.md.add_render_rule("fence", self._fence)
        self.md.add_render_rule("heading_close", self._heading_close)
        self.problems: list[str] = []
        self.links = 0
        self.pages: dict[str, Page] = {}
        self.standalone: dict[str, str] = {}  # wiki .html -> <title>
        self.assets: list[str] = []
        self.foreign: dict[str, Page | None] = {}  # out-of-site Markdown, for anchors
        self.index_dirs: set[str] = set()  # folders that need a generated index

    # ---------------------------------------------------------------- inputs
    def scan(self) -> None:
        files = ["README.md"] + sorted(self._walk("wiki")) + sorted(self._walk(DASHBOARD[0]))
        for src in files:
            if src.endswith(".md") and not src.startswith(DASHBOARD[0] + "/"):
                self.pages[src] = Page(self.md, src, (self.root / src).read_text(encoding="utf-8"))
            elif src.startswith("wiki/") and src.endswith(".html"):
                match = TITLE.search((self.root / src).read_text(encoding="utf-8", errors="replace"))
                self.standalone[src] = " ".join(match.group(1).split()) if match else PurePosixPath(src).stem
                self.assets.append(src)
            else:
                self.assets.append(src)
        taken = {}
        for src in list(self.pages) + self.assets:
            out = site_path(src)
            if out in taken:
                self.problems.append(f"{src}: publishes to {out}, already written by {taken[out]}")
            taken[out] = src

    def _walk(self, top: str):
        base = self.root / top
        if not base.is_dir():
            return
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            rel = Path(dirpath).relative_to(self.root).as_posix()
            for name in filenames:
                if not name.startswith("."):
                    yield f"{rel}/{name}"

    def anchors_of(self, src: str) -> set[str] | None:
        """Anchors a link may name in `src`, or None when not checkable."""
        if src in self.pages:
            return self.pages[src].ids
        if src.endswith(".md"):
            if src not in self.foreign:
                self.foreign[src] = Page(self.md, src, (self.root / src).read_text(encoding="utf-8"))
            return self.foreign[src].ids
        if src.endswith(".html"):
            return set(HTML_ID.findall((self.root / src).read_text(encoding="utf-8", errors="replace")))
        return None

    # ----------------------------------------------------------------- links
    def resolve(self, page: str, href: str, raw: bool = False) -> str:
        """Rewrite one link found in source `page`; record any problem."""
        if not href or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", href) or href.startswith("//"):
            return href
        self.links += 1
        path, _, frag = href.partition("#")
        path = path.split("?", 1)[0]
        anchor = unquote(frag)  # IDs are compared decoded; the emitted URL keeps `frag`
        if not path:
            if frag and anchor not in self.pages[page].ids:
                self.problems.append(f"{page}: broken anchor #{frag}")
            return href
        target = posixpath.normpath(posixpath.join(posixpath.dirname(page), unquote(path)))
        if target == ".." or target.startswith("../") or target.startswith("/"):
            self.problems.append(f"{page}: link {href} leaves the repository")
            return href
        full = self.root / target
        if not full.exists():
            self.problems.append(f"{page}: broken link {href} ({target} does not exist)")
            return href
        if frag:
            # A folder's anchors are those of the page it resolves to: its
            # README, else (inside the site) the generated index's heading.
            dest, known = target, None
            if full.is_file():
                known = self.anchors_of(target)
            elif (full / "README.md").is_file():
                dest = f"{target}/README.md" if target != "." else "README.md"
                known = self.anchors_of(dest)
            elif published(target):
                dest, known = f"{target}/index.html", {github_slug(PurePosixPath(target).name)}
            else:
                known = set()
            if known is not None and anchor not in known:
                self.problems.append(f"{page}: broken anchor {href} (no #{anchor} in {dest})")
        suffix = "#" + frag if frag else ""
        if not published(target) or target == DASHBOARD[0]:
            kind = "tree" if full.is_dir() else "blob"
            tail = "?raw=true" if raw and kind == "blob" else ""
            return f"{GITHUB}/{kind}/{self.sha}/{quote(target)}{tail}{suffix}"
        if full.is_dir():
            if (full / "README.md").is_file():
                out = site_path(f"{target}/README.md")
            else:
                self.index_dirs.add(target)
                out = f"{target}/index.html"
        else:
            out = site_path(target)
        rel = posixpath.relpath(out, posixpath.dirname(site_path(page)) or ".")
        return quote(rel, safe="/-._~") + suffix

    def _rewrite_html(self, page: str, html: str) -> str:
        def sub(m):
            raw = m.group(1).strip().lower().startswith("src")
            return f"{m.group(1)}{m.group(2)}{self.resolve(page, m.group(3), raw)}{m.group(2)}"
        return ATTR.sub(sub, html)

    def rewrite(self, page: Page) -> None:
        for tok in page.tokens:
            if tok.type == "html_block":
                tok.content = self._rewrite_html(page.src, tok.content)
            for child in tok.children or ():
                if child.type == "link_open":
                    child.attrSet("href", self.resolve(page.src, child.attrGet("href") or ""))
                elif child.type == "image":
                    child.attrSet("src", self.resolve(page.src, child.attrGet("src") or "", raw=True))
                    child.attrSet("loading", "lazy")
                elif child.type == "html_inline":
                    child.content = self._rewrite_html(page.src, child.content)

    # ------------------------------------------------------------- rendering
    @staticmethod
    def _fence(renderer, tokens, idx, options, env):
        tok = tokens[idx]
        lang = tok.info.strip().split()[0].lower() if tok.info.strip() else ""
        if lang == "mermaid":  # drawn in the browser by assets/mermaid.min.js (wiki.js)
            return f'<pre class="mermaid">{escape(tok.content)}</pre>\n'
        lexer = None
        if lang not in PLAIN:
            try:
                lexer = get_lexer_by_name(LEXER_ALIASES.get(lang, lang))
            except ClassNotFound:
                lexer = None
        body = highlight(tok.content, lexer, HtmlFormatter(nowrap=True)) if lexer else escape(tok.content)
        label = f' data-lang="{escape(lang)}"' if lang else ""
        return f'<pre class="highlight"{label}><code>{body}</code></pre>\n'

    @staticmethod
    def _heading_close(renderer, tokens, idx, options, env):
        anchor = tokens[idx].meta.get("anchor", "")
        return f'<a class="hash-link" href="#{escape(anchor)}" aria-label="Link to this heading">#</a></{tokens[idx].tag}>\n'

    def render(self, page: Page) -> str:
        return self.md.renderer.render(page.tokens, self.md.options, page.env)


# -------------------------------------------------------------------- nav
class Nav:
    """The tab/sidebar tree of cfg/wiki_nav.json and its drift check."""

    def __init__(self, data: dict, site: Site):
        self.site = site
        self.title = data.get("title", "nand2anything")
        self.tabs: list[dict] = data["tabs"]
        self.listed: dict[str, str] = {}  # source path -> tab label
        self.category_dirs: dict[str, str] = {}
        self.problems: list[str] = []
        for tab in self.tabs:
            for item in tab["items"]:
                self._visit(item, tab["label"], None)
        wanted = set(site.pages) | set(site.standalone)
        for src in sorted(wanted - set(self.listed)):
            self.problems.append(f"{NAV}: page {src} is not listed (add it to the tab and folder it belongs to)")

    def _claim(self, src: str, tab: str) -> None:
        if src in self.listed:
            self.problems.append(f"{NAV}: {src} is listed more than once")
        self.listed[src] = tab

    def _visit(self, item, tab: str, folder: str | None) -> None:
        site = self.site
        if isinstance(item, str):
            item = {"path": item}
        if "dir" in item:
            d = item["dir"].rstrip("/")
            if not (site.root / d).is_dir():
                self.problems.append(f"{NAV}: category dir {d} does not exist")
                return
            if folder and not d.startswith(folder + "/"):
                self.problems.append(f"{NAV}: category {d} is not inside its parent folder {folder}")
            self.category_dirs[d] = tab
            readme = f"{d}/README.md"
            if readme in site.pages:
                self._claim(readme, tab)
            else:
                site.index_dirs.add(d)
            for child in item.get("items", []):
                self._visit(child, tab, d)
        elif "path" in item:
            p = item["path"]
            if p not in site.pages and p not in site.standalone:
                self.problems.append(f"{NAV}: lists {p}, which is not a published page")
                return
            if folder and not p.startswith(folder + "/"):
                self.problems.append(f"{NAV}: {p} is not inside its category folder {folder}")
            self._claim(p, tab)
        elif "href" in item:
            h = item["href"]
            if not re.match(r"^https?://", h) and h not in self.site_outputs():
                self.problems.append(f"{NAV}: link {h} is not a published file")
        else:
            self.problems.append(f"{NAV}: unrecognised item {json.dumps(item, sort_keys=True)}")

    def site_outputs(self) -> set[str]:
        return {site_path(s) for s in self.site.assets} | {site_path(s) for s in self.site.pages}

    def tab_of(self, src: str) -> str:
        if src in self.listed:
            return self.listed[src]
        if src in self.category_dirs:
            return self.category_dirs[src]
        d = src
        while "/" in d:
            d = d.rsplit("/", 1)[0]
            if d in self.category_dirs:
                return self.category_dirs[d]
        for page, tab in sorted(self.listed.items()):
            if page.startswith(src + "/"):
                return tab
        return self.tabs[0]["label"]

    # ------------------------------------------------------------- sidebar
    def label(self, item) -> str:
        if isinstance(item, str):
            item = {"path": item}
        if "label" in item:
            return item["label"]
        if "dir" in item:
            return PurePosixPath(item["dir"].rstrip("/")).name
        p = item["path"]
        return self.site.pages[p].title if p in self.site.pages else self.site.standalone.get(p, p)

    @staticmethod
    def target(item) -> str:
        """Site path an item links to."""
        if isinstance(item, str):
            item = {"path": item}
        if "dir" in item:
            return f'{item["dir"].rstrip("/")}/index.html'
        if "href" in item:
            return item["href"]
        return site_path(item["path"])

    def tab_target(self, tab: dict) -> str:
        return tab.get("href") or self.target(tab["items"][0])

    def sidebar(self, tab: dict, active: str, root: str) -> str:
        return "<ul class=\"menu\">" + "".join(self._entry(i, active, root) for i in tab["items"]) + "</ul>"

    def _href(self, target: str, root: str) -> str:
        return target if re.match(r"^https?://", target) else root + target

    def _entry(self, item, active: str, root: str) -> str:
        label = escape(self.label(item))
        target = self.target(item)
        cls = ' class="active"' if target == active else ""
        ext = "" if not isinstance(item, dict) or "href" not in item else ' class="external"'
        if isinstance(item, dict) and "dir" in item:
            inside = active.startswith(item["dir"].rstrip("/") + "/")
            kids = "".join(self._entry(c, active, root) for c in item.get("items", []))
            return (f'<li><details{" open" if inside else ""}><summary><a{cls} href="{self._href(target, root)}">'
                    f"{label}</a></summary><ul>{kids}</ul></details></li>")
        return f'<li><a{cls or ext} href="{self._href(target, root)}">{label}</a></li>'


# ------------------------------------------------------------------- pages
def theme_css() -> str:
    light = HtmlFormatter(style="default").get_style_defs(".highlight")
    dark = HtmlFormatter(style="github-dark").get_style_defs('[data-theme="dark"] .highlight')
    return (HERE / "theme" / "wiki.css").read_text() + "\n/* pygments: default (light) */\n" + light + \
        "\n/* pygments: github-dark */\n" + dark + "\n"


def layout(nav: Nav, tab_label: str, out: str, title: str, body: str, toc: list[tuple[int, str, str]]) -> str:
    depth = out.count("/")
    root = "../" * depth
    tabs = "".join(
        f'<a class="navbar-item{" active" if t["label"] == tab_label else ""}" '
        f'href="{nav._href(nav.tab_target(t), root)}">{escape(t["label"])}</a>' for t in nav.tabs)
    tab = next(t for t in nav.tabs if t["label"] == tab_label)
    toc_html = ""
    entries = [(lvl, text, a) for lvl, text, a in toc if lvl in (2, 3)]
    if entries:
        toc_html = ('<aside class="toc"><div class="toc-title">On this page</div><ul>' + "".join(
            f'<li class="toc-l{lvl}"><a href="#{escape(a)}">{escape(text)}</a></li>' for lvl, text, a in entries)
            + "</ul></aside>")
    page_title = escape(title if title == nav.title else f"{title} | {nav.title}")
    return f"""<!doctype html>
<html lang="en" data-root="{root}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{page_title}</title>
<script>try{{var t=localStorage.getItem("theme")}}catch(e){{}}document.documentElement.dataset.theme=t||(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light")</script>
<link rel="stylesheet" href="{root}assets/wiki.css">
</head>
<body>
<nav class="navbar">
<button class="navbar-toggle" type="button" aria-label="Toggle navigation">&#9776;</button>
<a class="navbar-brand" href="{root}index.html">{escape(nav.title)}</a>
<div class="navbar-tabs">{tabs}</div>
<div class="navbar-right">
<div class="search"><input type="search" placeholder="Search" aria-label="Search titles and headings" autocomplete="off"><ul class="search-results" hidden></ul></div>
<button class="theme-toggle" type="button" aria-label="Toggle dark mode" title="Toggle dark mode"><span class="sun">&#9728;</span><span class="moon">&#9790;</span></button>
</div>
</nav>
<div class="layout">
<aside class="sidebar"><div class="sidebar-tabs">{tabs}</div>{nav.sidebar(tab, out, root)}</aside>
<main class="doc"><article class="markdown">
{body}</article></main>
{toc_html}
</div>
<script src="{root}assets/wiki.js"></script>
</body>
</html>
"""


def folder_index(site: Site, d: str) -> tuple[str, str]:
    """Generated body and title for a folder without README.md."""
    full = site.root / d
    title = PurePosixPath(d).name
    lines = [f'<h1 id="{escape(github_slug(title))}">{escape(title)}</h1>',
             "<p>Generated index of this folder.</p>", "<ul>"]
    here = site_path(d + "/index.html")
    for child in sorted(full.iterdir(), key=lambda p: (not p.is_dir(), p.name)):
        if child.name.startswith("."):
            continue
        src = f"{d}/{child.name}"
        if child.is_dir():
            label = child.name + "/"
            if (child / "README.md").is_file():
                out = site_path(f"{src}/README.md")
            else:
                site.index_dirs.add(src)
                out = f"{src}/index.html"
        elif src in site.pages:
            out, label = site_path(src), site.pages[src].title
        else:
            out, label = site_path(src), child.name
        rel = posixpath.relpath(out, posixpath.dirname(here))
        lines.append(f'<li><a href="{quote(rel, safe="/-._~")}">{escape(label)}</a></li>')
    lines.append("</ul>")
    return "\n".join(lines) + "\n", title


def search_index(site: Site, nav: Nav) -> str:
    entries = []
    for src in sorted(nav.listed):
        if src in site.pages:
            p = site.pages[src]
            heads = [[t, a] for lvl, t, a in p.headings if lvl in (2, 3)]
            entries.append([p.title, site_path(src), heads])
        else:
            entries.append([site.standalone[src], site_path(src), []])
    return "window.WIKI_SEARCH=" + json.dumps(entries, ensure_ascii=False, separators=(",", ":")) + ";\n"


def build(root: Path, out: Path, sha: str, nav_path: Path | None = None) -> tuple[list[str], dict]:
    """Build the site into `out`; return (problems, stats)."""
    site = Site(root, sha)
    site.scan()
    nav_file = nav_path or root / NAV
    try:
        data = json.loads(nav_file.read_text())
    except (OSError, ValueError) as exc:
        return [f"{NAV}: cannot read: {exc}"], {}
    nav = Nav(data, site)
    for page in site.pages.values():
        site.rewrite(page)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for src, page in sorted(site.pages.items()):
        dest = out / site_path(src)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(layout(nav, nav.tab_of(src), site_path(src), page.title, site.render(page), page.headings))
    for src in site.assets:
        dest = out / site_path(src)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / src, dest)
    done: set[str] = set()
    while site.index_dirs - done:
        d = sorted(site.index_dirs - done)[0]
        done.add(d)
        body, title = folder_index(site, d)
        target = d + "/index.html"
        (out / target).parent.mkdir(parents=True, exist_ok=True)
        (out / target).write_text(layout(nav, nav.tab_of(d), target, title, body, []))
    assets = out / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "wiki.css").write_text(theme_css())
    shutil.copyfile(HERE / "theme" / "wiki.js", assets / "wiki.js")
    for vendored in MERMAID:
        shutil.copyfile(HERE / "theme" / vendored, assets / PurePosixPath(vendored).name)
    index = search_index(site, nav)
    (assets / "search-index.js").write_text(index)
    problems = nav.problems + site.problems
    stats = {"pages": len(site.pages), "standalone": len(site.standalone), "assets": len(site.assets),
             "generated_indexes": len(done), "links": site.links, "search_index_bytes": len(index.encode())}
    return problems, stats


def head_sha(root: Path) -> str:
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="build the site")
    b.add_argument("--strict", action="store_true", help="fail on any broken link, anchor, asset or nav drift")
    b.add_argument("--out", type=Path, default=REPO / "workdir" / "wiki-site", help="output directory (replaced)")
    b.add_argument("--sha", help="commit for GitHub links (default: git rev-parse HEAD)")
    b.add_argument("--root", type=Path, default=REPO, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    start = time.monotonic()
    try:
        sha = args.sha or head_sha(args.root)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: cannot resolve the built commit ({exc}); pass --sha", file=sys.stderr)
        return 2
    problems, stats = build(args.root.resolve(), args.out.resolve(), sha)
    tag = "ERROR" if args.strict else "WARN"
    for p in problems:
        print(f"{tag}: {p}", file=sys.stderr)
    seconds = time.monotonic() - start
    summary = " ".join(f"{k}={v}" for k, v in stats.items())
    print(f"{'FAIL' if problems and args.strict else 'PASS'}: {summary} problems={len(problems)} "
          f"seconds={seconds:.1f} out={args.out}")
    return 1 if problems and args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
