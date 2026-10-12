"""Report wiki page word counts against the page-type budgets.

Budgets and page types come from the `## Word budgets` table in
wiki/bkm/bkm_wiki.md. The report also counts files per area, legacy pages the
two-file layout merges, and page paths/anchors cited outside the wiki that no
longer resolve. `--check` fails on unjustified over-budget pages and dangling
references. See wiki/tools/wiki-budget/SPEC.md.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
BKM = "wiki/bkm/bkm_wiki.md"
JUSTIFY = re.compile(r"<!--\s*wiki-budget:\s*(\S.*?)\s*-->")
# A repository-relative citation, not a URL into another repository or commit.
REF = re.compile(r"(?<![\w-])(?<![\w-]/)wiki/[A-Za-z0-9_][A-Za-z0-9_./-]*?\.md(?:#[A-Za-z0-9_-]+)?")
NO_SITE = ("anchor checks skipped: the wiki site dependencies (markdown-it-py 3.x, pygments 2.x) "
           "are not installed; see wiki/tools/wiki-site/SPEC.md")
WORD = re.compile(r"[^ \t\n\r\f\v]+")
CANONICAL = {"src": {"HAS.md", "DV.md", "README.md"}, "tools": {"SPEC.md", "DV.md"}}
REF_ROOTS = ("AGENTS.md", "README.md", ".agents", ".github", "cfg", "src", "tools")
REF_SUFFIXES = {".py", ".md", ".json", ".yml", ".yaml", ".sh", ".sv", ".svh", ".tcl", ".sdc", ".mk", ".txt"}


@dataclass(frozen=True)
class Rule:
    kind: str
    globs: tuple[str, ...]
    budget: int


@dataclass(frozen=True)
class PageReport:
    path: str
    kind: str
    words: int
    budget: int
    justification: str
    legacy: bool

    @property
    def over(self) -> int:
        return max(0, self.words - self.budget)


def glob_regex(pattern: str) -> re.Pattern:
    """`**/` matches zero or more folders, `*` and `?` stay inside one folder."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def parse_rules(bkm_text: str) -> list[Rule]:
    """Rows of the table under `## Word budgets`: type | `glob`, ... | words."""
    rules, inside = [], False
    for line in bkm_text.splitlines():
        if line.startswith("## "):
            inside = line.strip() == "## Word budgets"
            continue
        if not inside or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3 or not cells[2].replace(",", "").isdigit():
            continue
        globs = tuple(re.findall(r"`([^`]+)`", cells[1]))
        if globs:
            rules.append(Rule(cells[0], globs, int(cells[2].replace(",", ""))))
    if not rules:
        raise ValueError(f"{BKM}: no rows in the '## Word budgets' table")
    return rules


def classify(rel: str, rules: list[Rule]) -> Rule:
    """First matching rule; `rel` is relative to wiki/. The table must end in a catch-all."""
    for rule in rules:
        if any(glob_regex(g).match(rel) for g in rule.globs):
            return rule
    raise ValueError(f"wiki/{rel}: no budget rule matches (add a catch-all row)")


def words(text: str) -> int:
    """ASCII-whitespace-separated tokens of the whole file, code and tables included."""
    return len(WORD.findall(text))


def justification(text: str) -> str:
    """The `<!-- wiki-budget: reason -->` marker before the first `##` heading."""
    for line in text.splitlines():
        if line.startswith("## "):
            break
        m = JUSTIFY.search(line)
        if m:
            return m.group(1)
    return ""


def legacy(rel: str) -> bool:
    """A Markdown page outside the canonical set of a block or tool folder."""
    parts = PurePosixPath(rel).parts
    if parts[0] == "src" and len(parts) == 4:
        return parts[3] not in CANONICAL["src"]
    if parts[0] == "tools" and len(parts) == 3:
        return parts[2] not in CANONICAL["tools"]
    return False


def area(rel: str) -> str:
    parts = PurePosixPath(rel).parts
    if len(parts) == 1:
        return "(root)"
    return "/".join(parts[:2]) if parts[0] == "src" and len(parts) > 2 else parts[0]


def wiki_pages(root: Path) -> list[str]:
    wiki = root / "wiki"
    return sorted(p.relative_to(wiki).as_posix() for p in wiki.rglob("*.md") if p.is_file())


def scan(root: Path) -> list[PageReport]:
    rules = parse_rules((root / BKM).read_text(encoding="utf-8"))
    pages = []
    for rel in wiki_pages(root):
        text = (root / "wiki" / rel).read_text(encoding="utf-8")
        rule = classify(rel, rules)
        pages.append(PageReport(rel, rule.kind, words(text), rule.budget, justification(text), legacy(rel)))
    return pages


def tracked(root: Path) -> list[str]:
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "--", *REF_ROOTS],
                             check=True, capture_output=True, text=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        out = [p.relative_to(root).as_posix() for r in REF_ROOTS for p in
               ([root / r] if (root / r).is_file() else (root / r).rglob("*")) if p.is_file()]
    return sorted(p for p in out if PurePosixPath(p).suffix in REF_SUFFIXES or "/" not in p)


@dataclass(frozen=True)
class Dangling:
    source: str  # repository-relative citing file
    line: int
    ref: str  # the citation, `wiki/<page>.md[#anchor]`
    what: str  # "page" or "anchor"

    @property
    def page(self) -> str:
        """Cited page relative to wiki/."""
        return self.ref.partition("#")[0].removeprefix("wiki/")

    def __str__(self) -> str:
        return f"{self.source}:{self.line}: missing {self.what} {self.ref}"


def anchors(path: Path) -> set[str] | None:
    """Heading anchors and explicit ids, as the wiki site computes them; None
    when the site's Markdown dependencies are not installed."""
    site_dir = str(REPO / "tools" / "wiki_site")
    if site_dir not in sys.path:
        sys.path.insert(0, site_dir)
    try:
        import wiki_site  # noqa: PLC0415 - lazy: only anchor checks need markdown-it/pygments
    except ImportError:
        return None
    return wiki_site.Page(wiki_site.new_md(), path.name, path.read_text(encoding="utf-8")).ids


def dangling(root: Path) -> tuple[list[Dangling], list[Dangling]]:
    """Citations of `wiki/<page>.md[#anchor]` outside the wiki whose page or
    anchor is gone, and the anchor citations that could not be checked."""
    problems, cache, unchecked = [], {}, []
    for rel in tracked(root):
        path = root / rel
        if PurePosixPath(rel).name.startswith("test_") or not path.is_file():
            # A test's wiki paths are synthetic fixtures, or pages the test reads itself.
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for ref in REF.findall(line):
                page, _, anchor = ref.partition("#")
                target = root / page
                if not target.is_file():
                    problems.append(Dangling(rel, lineno, ref, "page"))
                elif anchor:
                    if page not in cache:
                        cache[page] = anchors(target)
                    if cache[page] is None:
                        unchecked.append(Dangling(rel, lineno, ref, "unchecked anchor"))
                    elif anchor not in cache[page]:
                        problems.append(Dangling(rel, lineno, ref, "anchor"))
    return problems, unchecked


def scope(prefixes: list[str]) -> list[str] | None:
    """Wiki-relative folders or pages named on the command line; None = everything."""
    norm = [p.removeprefix("wiki/").rstrip("/") for p in prefixes]
    return None if not norm or "" in norm or "wiki" in prefixes else norm


def in_scope(rel: str, norm: list[str] | None) -> bool:
    return norm is None or any(rel == n or rel.startswith(n + "/") for n in norm)


def selected(pages: list[PageReport], prefixes: list[str]) -> list[PageReport]:
    norm = scope(prefixes)
    return [p for p in pages if in_scope(p.path, norm)]


def summary(pages: list[PageReport]) -> dict:
    areas: dict[str, dict] = {}
    for p in pages:
        a = areas.setdefault(area(p.path), {"files": 0, "words": 0, "over": 0, "legacy": 0})
        a["files"] += 1
        a["words"] += p.words
        a["over"] += bool(p.over)
        a["legacy"] += p.legacy
    return {"files": len(pages), "words": sum(p.words for p in pages),
            "over": sum(bool(p.over) for p in pages), "legacy": sum(p.legacy for p in pages),
            "areas": dict(sorted(areas.items()))}


def render(pages: list[PageReport], refs: list[Dangling], top: int) -> str:
    s = summary(pages)
    lines = [f"wiki: files={s['files']} words={s['words']} over_budget={s['over']} "
             f"legacy={s['legacy']} dangling_refs={len(refs)}", "",
             f"{'area':<24} {'files':>5} {'words':>7} {'over':>4} {'legacy':>6}"]
    for name, a in s["areas"].items():
        lines.append(f"{name:<24} {a['files']:>5} {a['words']:>7} {a['over']:>4} {a['legacy']:>6}")
    over = sorted((p for p in pages if p.over), key=lambda p: (-p.over, p.path))
    if over:
        lines += ["", f"top {min(top, len(over))} of {len(over)} over budget (words/budget, type):"]
        for p in over[:top]:
            mark = " [justified]" if p.justification else ""
            lines.append(f"  {p.words:>6}/{p.budget:<5} {p.kind:<16} wiki/{p.path}{mark}")
    if refs:
        lines += ["", "dangling references:"] + [f"  {r}" for r in refs]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", help="limit to these wiki folders or pages (default: whole wiki)")
    ap.add_argument("--check", action="store_true",
                    help="exit 1 on an unjustified over-budget page or a dangling reference")
    ap.add_argument("--top", type=int, default=25, help="over-budget pages to list (default 25)")
    ap.add_argument("--json", action="store_true", help="print the summary and pages as JSON")
    ap.add_argument("--root", type=Path, default=REPO, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        pages = selected(scan(args.root), args.paths)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    refs, unchecked = dangling(args.root)
    norm = scope(args.paths)
    refs = [r for r in refs if in_scope(r.page, norm)]
    unchecked = [r for r in unchecked if in_scope(r.page, norm)]
    if unchecked:
        print(f"{'ERROR' if args.check else 'WARN'}: {len(unchecked)} {NO_SITE}", file=sys.stderr)
        if args.check:
            return 2
    if args.json:
        print(json.dumps({**summary(pages), "dangling": [str(r) for r in refs],
                          "pages": [{**p.__dict__, "over": p.over} for p in pages]}, indent=1))
    else:
        print(render(pages, refs, args.top))
    if not args.check:
        return 0
    failures = [f"wiki/{p.path}: {p.words} words > {p.budget} ({p.kind}) without a wiki-budget justification"
                for p in pages if p.over and not p.justification] + [str(r) for r in refs]
    for f in failures:
        print(f"FAIL: {f}", file=sys.stderr)
    print(f"{'FAIL' if failures else 'PASS'}: check failures={len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
