"""Source-file facts for the RTL diagram: definition spans, LOC, hashes, and
header summaries.

The LOC metric is ``definition-span``: the number of physical lines from the
line holding the ``module``/``package`` keyword of a definition through the
line holding its matching ``endmodule``/``endpackage``, inclusive of blank
and comment lines. It is a rough source-complexity proxy, not a resource,
timing, or utilization measurement. Verilator supplies the start line; this
module only scans forward to the end keyword.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re

MODULE_DECL_RE = re.compile(r"^\s*(module|macromodule|interface|package|program)\s+([A-Za-z_][A-Za-z0-9_$]*)")
END_KEYWORDS = {
    "module": "endmodule",
    "macromodule": "endmodule",
    "interface": "endinterface",
    "package": "endpackage",
    "program": "endprogram",
}
LINE_COMMENT_RE = re.compile(r"^\s*//\s?(.*)$")
MAX_TLDR_CHARS = 280


class SourceError(Exception):
    """A source file could not be measured."""


@dataclass(frozen=True)
class Definition:
    kind: str
    name: str
    path: str
    line: int
    end_line: int

    @property
    def loc(self) -> int:
        return self.end_line - self.line + 1


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError as error:
        raise SourceError(f"source file not found: {path}") from error


def scan_definitions(path: Path, repo_relative: str) -> list[Definition]:
    """Return every module/package/interface definition span in a file.

    Nested definitions are not legal in the supported subset, so the first
    matching end keyword after a declaration closes it. Declarations inside
    preprocessor branches are all reported; elaboration decides which exist.
    """
    lines = read_lines(path)
    definitions: list[Definition] = []
    open_kind: str | None = None
    open_name = ""
    open_line = 0
    for index, text in enumerate(lines, start=1):
        stripped = text.split("//", 1)[0]
        if open_kind is None:
            match = MODULE_DECL_RE.match(stripped)
            if match:
                open_kind, open_name, open_line = match.group(1), match.group(2), index
                if re.search(rf"\b{END_KEYWORDS[open_kind]}\b", stripped[match.end() :]):
                    # One-line definition: `module x; endmodule`.
                    definitions.append(Definition(open_kind, open_name, repo_relative, open_line, index))
                    open_kind = None
            continue
        if re.match(rf"^\s*{END_KEYWORDS[open_kind]}\b", stripped):
            definitions.append(Definition(open_kind, open_name, repo_relative, open_line, index))
            open_kind = None
    if open_kind is not None:
        raise SourceError(f"{repo_relative}:{open_line}: {open_kind} {open_name} has no {END_KEYWORDS[open_kind]}")
    return definitions


def definition_at(definitions: list[Definition], name: str, line: int) -> Definition | None:
    """Find the definition Verilator located at ``line`` for ``name``."""
    for definition in definitions:
        if definition.name == name and definition.line == line:
            return definition
    for definition in definitions:
        if definition.name == name and definition.line <= line <= definition.end_line:
            return definition
    return None


LICENSE_LINE_RE = re.compile(r"^\s*(SPDX-License-Identifier|Copyright|\(c\)|©|Licensed under|Retain LICENSE|License:)", re.IGNORECASE)
SEPARATOR_LINE_RE = re.compile(r"^\s*[-=*_#/]{3,}\s*$")


def _comment_block_text(block: list[str]) -> str:
    """Join a comment block into one line, dropping separator rows and
    license/notice lines; return '' when nothing descriptive remains."""
    kept = [part.strip() for part in block if part.strip() and not SEPARATOR_LINE_RE.match(part) and not LICENSE_LINE_RE.match(part)]
    if len(kept) != len([part for part in block if part.strip() and not SEPARATOR_LINE_RE.match(part)]):
        # A block that carries any license or notice line is a file header, not a module summary.
        return ""
    summary = re.sub(r"\s+", " ", " ".join(kept)).strip(" -=/*")
    if len(summary) > MAX_TLDR_CHARS:
        summary = summary[: MAX_TLDR_CHARS - 1].rstrip() + "…"
    return summary


def header_summary(lines: list[str], definition: Definition) -> str:
    """Return the comment block immediately above the definition, or the
    comment lines directly following the declaration line.

    The block above the declaration wins. Include directives and blank
    lines between that block and the declaration are tolerated, but a block
    containing license or copyright notices is a file header and is
    rejected, as are separator-only rows. The in-body fallback takes only
    comment lines contiguous with the declaration line, so port and body
    comments deeper in the module are never promoted to a summary. This is
    a hint for reviewers; a curated summary is the reviewed TL;DR.
    """
    above: list[str] = []
    index = definition.line - 2
    while index >= 0:
        text = lines[index]
        if text.strip() == "" or text.lstrip().startswith("`"):
            if above:
                break
            index -= 1
            continue
        match = LINE_COMMENT_RE.match(text)
        if not match:
            break
        above.insert(0, match.group(1).rstrip())
        index -= 1
    summary = _comment_block_text(above) if above else ""
    if not summary:
        body: list[str] = []
        for text in lines[definition.line : definition.end_line]:
            match = LINE_COMMENT_RE.match(text)
            if not match:
                break
            body.append(match.group(1).rstrip())
        summary = _comment_block_text(body) if body else ""
    return summary


INCLUDE_RE = re.compile(r'^\s*`include\s+"([^"]+)"')


def lexical_includes(repo_root: Path, paths: tuple[str, ...] | list[str]) -> tuple[list[str], list[str]]:
    """Recursively follow `include "..." directives from the given files.

    Returns (resolved repository-relative include paths in discovery order,
    unresolved include strings). Include strings are tried relative to the
    repository root, as the build runs from there, then relative to the
    including file. This is a lexical approximation used only when Verilator
    could not elaborate a profile; conditional includes are followed
    regardless of preprocessor state, so the result is a superset hint, and
    unresolved names are reported rather than dropped.
    """
    seen: list[str] = []
    unresolved: list[str] = []
    pending = list(paths)
    while pending:
        current = pending.pop(0)
        for line in read_lines(repo_root / current):
            match = INCLUDE_RE.match(line)
            if not match:
                continue
            target = match.group(1)
            for base in (repo_root, (repo_root / current).parent):
                candidate = (base / target)
                if candidate.is_file():
                    try:
                        relative = candidate.resolve().relative_to(repo_root.resolve()).as_posix()
                    except ValueError:
                        continue
                    if relative not in seen and relative not in paths:
                        seen.append(relative)
                        pending.append(relative)
                    break
            else:
                if target not in unresolved:
                    unresolved.append(target)
    return seen, unresolved


def project_module_inventory(repo_root: Path, roots: tuple[str, ...]) -> list[Definition]:
    """Lexically declared modules under the project RTL roots, sorted by path."""
    found: list[Definition] = []
    for root in roots:
        for path in sorted((repo_root / root).rglob("*")):
            if path.suffix in (".sv", ".v") and path.is_file():
                rel = path.relative_to(repo_root).as_posix()
                found.extend(d for d in scan_definitions(path, rel) if d.kind in ("module", "macromodule"))
    return sorted(found, key=lambda d: (d.path, d.line))
