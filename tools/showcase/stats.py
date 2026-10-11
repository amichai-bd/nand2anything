"""Project stats panel: code, tests, hardware size and recorded FPGA fit.

Counting rules (the snapshot part, stamped with the commit it was counted at):

* Files are the git-tracked files under `src/<project>/` of a clean checkout
  (`git ls-files`), so `workdir/`, `worktrees/` and untracked output never
  count. Any path with a `third_party` component is vendored and excluded.
* Only code files count: the suffixes in `CODE_SUFFIXES` plus files named
  `Makefile`; data, images, JSON, Markdown and hex images do not.
* LOC is the number of non-blank lines (a line with only whitespace is blank).
* Category is the third path component: `rtl` RTL, `dv` DV, `sw` software,
  `tools` tools; anything else (`fpga`, `cfg`, `asic`, top-level files) is
  "other".
* Common usage is the `src/common/` files named in the `sources` list of any
  profile of the project's RTL diagram JSON, counted by the same rules.
* Tests per level are the non-physical regression entries of the project's
  area with that level, as `tools/build/regress.py` loads them from
  `cfg/regression.json`.
* Python test functions are functions named `test*` in files named
  `test_*.py`, plus functions decorated with `cocotb.test`, in tracked
  `.py` files under `src/<project>/`.

The live part is recomputed from the current tree on every render and check:
hardware size from the configured RTL diagram profile's `stats`, and each FPGA
fit from its named recorded evidence (every shown number must appear in that
source; no fit is ever run or guessed).
"""
from __future__ import annotations

import ast
from html import escape, unescape
import json
from pathlib import Path
import re
import subprocess
import sys

CODE_SUFFIXES = frozenset({
    ".sv", ".svh", ".v", ".vh", ".py", ".c", ".h", ".S", ".s", ".asm", ".inc",
    ".jack", ".vm", ".ld", ".tcl", ".sdc", ".qsf", ".mk", ".sh", ".dts"})
CATEGORIES = (("rtl", "RTL"), ("dv", "DV"), ("sw", "Software"), ("tools", "Tools"), ("other", "Other"))
LEVELS = ("level0", "level1", "level2", "levellong")
CAT_COLORS = {"rtl": "#1D76DB", "dv": "#0E8A16", "sw": "#8250DF", "tools": "#BC4C00", "other": "#6E7781"}
COMMON_COLOR = "#1B7C83"
WIDTH = 1100
META = re.compile(r'<metadata id="showcase-snapshot">(.*?)</metadata>', re.S)


# ---------------------------------------------------------------- counting

def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout


def tracked(root: Path, prefix: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", prefix], cwd=root, check=True, capture_output=True).stdout
    return sorted(p for p in out.decode().split("\0") if p)


def is_code(path: str) -> bool:
    p = Path(path)
    return "third_party" not in p.parts and (p.suffix in CODE_SUFFIXES or p.name == "Makefile")


def nonblank(root: Path, path: str) -> int:
    text = (root / path).read_bytes().decode("utf-8", errors="replace")
    return sum(1 for line in text.splitlines() if line.strip())


def category(path: str) -> str:
    parts = Path(path).parts
    kind = parts[2] if len(parts) > 3 else "other"
    return kind if kind in dict(CATEGORIES) else "other"


def code_counts(root: Path, project: str) -> dict:
    counts = {key: {"files": 0, "loc": 0} for key, _ in CATEGORIES}
    for path in tracked(root, f"src/{project}/"):
        if is_code(path) and (root / path).is_file():
            bucket = counts[category(path)]
            bucket["files"] += 1
            bucket["loc"] += nonblank(root, path)
    return counts


def common_used(root: Path, diagram: dict) -> dict:
    paths = sorted({s["path"] for prof in diagram["profiles"] for s in prof["sources"]
                    if s["path"].startswith("src/common/")})
    present = set(tracked(root, "src/common/"))
    used = [p for p in paths if p in present and is_code(p)]
    return {"files": len(used), "loc": sum(nonblank(root, p) for p in used)}


def is_cocotb_test(node) -> bool:
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if (isinstance(target, ast.Attribute) and target.attr == "test"
                and isinstance(target.value, ast.Name) and target.value.id == "cocotb"):
            return True
    return False


def test_functions(root: Path, project: str) -> int:
    total = 0
    for path in tracked(root, f"src/{project}/"):
        if not path.endswith(".py") or "third_party" in Path(path).parts:
            continue
        try:
            tree = ast.parse((root / path).read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        named = Path(path).name.startswith("test_")
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if (named and node.name.startswith("test")) or is_cocotb_test(node):
                    total += 1
    return total


def level_counts(entries, area: str) -> dict:
    counts = {level: 0 for level in LEVELS}
    for entry in entries:
        if entry.area == area and not entry.physical and entry.level in counts:
            counts[entry.level] += 1
    return counts


def load_entries(root: Path):
    tools_build = str(Path(__file__).resolve().parents[1] / "build")
    if tools_build not in sys.path:
        sys.path.insert(0, tools_build)
    import regress  # noqa: E402  (shared regression loader)
    return regress.load(root)[0]


def snapshot(root: Path, cfg: dict, *, allow_dirty: bool = False, entries=None) -> dict:
    """Count code and tests at the clean checkout `root`; stamp its HEAD commit."""
    project = cfg["project"]
    dirty = git(root, "status", "--porcelain", "--untracked-files=no", "--", "src", "cfg").strip()
    revision = git(root, "rev-parse", "--short=7", "HEAD").strip()
    if dirty:
        if not allow_dirty:
            raise ValueError(f"{root}: src/ or cfg/ has uncommitted changes; counts need a clean commit")
        revision += "-dirty"
    diagram = json.loads((root / cfg["hierarchy"]["diagram"]).read_text())
    return {
        "revision": revision,
        "code": code_counts(root, project),
        "common": common_used(root, diagram),
        "tests": {"levels": level_counts(entries if entries is not None else load_entries(root), cfg["area"]),
                  "functions": test_functions(root, project)},
    }


def read_snapshot(svg_text: str) -> dict:
    match = META.search(svg_text)
    if not match:
        raise ValueError("stats SVG carries no showcase-snapshot metadata; render with --refresh-counts")
    return json.loads(unescape(match.group(1)))


# ---------------------------------------------------------------- live part

def hardware(diagram: dict, profile: str) -> dict:
    prof = next((p for p in diagram["profiles"] if p["name"] == profile), None)
    if prof is None:
        raise ValueError(f"profile {profile!r} not in diagram")
    top = next(i for i in prof["instances"] if i["parent"] is None)
    st = prof["stats"]
    return {"profile": profile, "top": top["module"], "instances": st["instances"],
            "modules": st["modules"], "depth": st["max_depth"], "packages": st["packages"]}


def section(text: str, heading: str) -> str:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"(#+)\s+(.*)", line)
        if m and m.group(2).strip() == heading:
            level, body = len(m.group(1)), []
            for nxt in lines[i + 1:]:
                n = re.match(r"(#+)\s", nxt)
                if n and len(n.group(1)) <= level:
                    break
                body.append(nxt)
            return "\n".join(body)
    raise ValueError(f"heading {heading!r} not found")


def num(text: str) -> float:
    return float(text.replace(",", ""))


FIT_VALUES = ("le", "m9k", "setup_slack_ns")
TOTAL_VALUES = ("le_total", "m9k_total")


def recorded(value: str, text: str) -> bool:
    """`value` appears in `text` as a whole token: "51" matches "51 of" or "51)"
    but not "151", "51,509" or "51.2"."""
    pattern = r"(?<![\w.,])" + re.escape(value) + r"(?![\w]|[.,]\d)"
    return re.search(pattern, text) is not None


def require(value: str, text: str, where: str, key: str):
    if not recorded(value, text):
        raise ValueError(f"{where}: {key} {value!r} not recorded there")


def fit(root: Path, spec: dict) -> dict:
    """One recorded fit, every shown number checked against its named source."""
    text = (root / spec["source"]).read_text()
    out = {k: spec.get(k, "") for k in ("board", "device", "recorded", "source", "section")}
    if spec["kind"] == "markdown":
        where = f"{spec['source']} § {spec['section']}"
        body = section(text, spec["section"])
        for key in FIT_VALUES + (("registers",) if "registers" in spec else ()):
            require(spec[key], body, where, key)
        # Device capacity may be recorded in another section of the project's own docs.
        t_src = spec.get("totals_source", spec["source"])
        t_sec = spec.get("totals_section", spec["section"])
        totals = section((root / t_src).read_text(), t_sec)
        for key in TOTAL_VALUES:
            require(spec[key], totals, f"{t_src} § {t_sec}", key)
        if spec.get("revision"):
            require(spec["revision"], text, spec["source"], "revision")
        t_text = (root / t_src).read_text()
        if not (recorded(spec["device"], text) or recorded(spec["device"], t_text)):
            raise ValueError(f"{spec['source']} and {t_src}: device {spec['device']!r} not recorded there")
        out.update({k: spec[k] for k in FIT_VALUES + TOTAL_VALUES})
        out["registers"] = spec.get("registers", "")
        out["totals"] = f"{t_src} § {t_sec}"
        out["revision"] = spec.get("revision", "")[:7]
    elif spec["kind"] == "n2l-perf-record":
        q = json.loads(text)["quartus"]
        # Device totals come from the fitter reports summarized in the n2l
        # performance history: the latest row fitted on the same device.
        rows = json.loads((root / spec["totals_source"]).read_text())["rows"]
        fpga = [r["fpga"] for r in rows if (r.get("fpga") or {}).get("device") == spec["device"]]
        if not fpga:
            raise ValueError(f"{spec['totals_source']}: no fit row for device {spec['device']!r}")
        util = fpga[-1]["utilization"]
        out["totals"] = spec["totals_source"]
        out.update(le=f"{q['le']:,}", registers=f"{q['regs']:,}" if q.get("regs") is not None else "",
                   m9k=f"{q['m9k']:,}", le_total=f"{util['le']['total']:,}", m9k_total=f"{util['m9k']['total']:,}",
                   setup_slack_ns=f"{min(q['slack_ns'].values()):.3f}", revision=q["measured"][:7])
    else:
        raise ValueError(f"unknown fit kind {spec['kind']!r}")
    return out


# ---------------------------------------------------------------- rendering

CSS = ("text{font-family:ui-monospace,Menlo,Consolas,monospace;fill:#222}"
       ".t{font-size:22px;font-weight:700}.s{font-size:12px;fill:#555}.h{font-size:15px;font-weight:700}"
       ".l{font-size:12.5px}.v{font-size:12.5px;fill:#444}.n{font-size:26px;font-weight:700}"
       ".k{font-size:11px;fill:#666}.src{font-size:10.5px;fill:#777}.na{font-size:14px;fill:#777;font-style:italic}")


def panel(x, y, w, h, color, title):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#fff" stroke="#d0d7de"/>'
            f'<rect x="{x}" y="{y}" width="6" height="{h}" rx="3" fill="{color}"/>'
            f'<text x="{x + 18}" y="{y + 24}" class="h">{escape(title)}</text>')


def tile(x, y, w, value, label, color):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="58" rx="6" fill="#f6f8fa" stroke="{color}" stroke-opacity="0.5"/>'
            f'<text x="{x + w / 2:.1f}" y="{y + 31}" class="n" text-anchor="middle" fill="{color}" style="fill:{color}">{escape(value)}</text>'
            f'<text x="{x + w / 2:.1f}" y="{y + 49}" class="k" text-anchor="middle">{escape(label)}</text>')


def bar(x, y, w, frac, color):
    filled = max(min(frac, 1.0), 0.0) * w
    return (f'<rect x="{x}" y="{y}" width="{w}" height="10" rx="5" fill="#eaeef2"/>'
            f'<rect x="{x}" y="{y}" width="{filled:.1f}" height="10" rx="5" fill="{color}"/>')


def render(cfg: dict, snap: dict, hw: dict, fits: list[dict], diagram_path: str) -> str:
    accent = cfg["accent"]
    left, right, colw = 24, 562, 514
    y1 = 96
    body = []

    # Code panel
    code = snap["code"]
    scale = max([c["loc"] for c in code.values()] + [snap["common"]["loc"], 1])
    rows = [(label, code[key], CAT_COLORS[key]) for key, label in CATEGORIES]
    code_h = 48 + 26 * len(rows) + 50 + 34
    body.append(panel(left, y1, colw, code_h, accent, "Code · non-blank lines and files"))
    yy = y1 + 50
    for label, c, color in rows:
        body.append(f'<text x="{left + 18}" y="{yy + 9}" class="l">{label}</text>')
        body.append(bar(left + 110, yy, 190, c["loc"] / scale, color))
        body.append(f'<text x="{left + 312}" y="{yy + 9}" class="v">{c["loc"]:,} LOC · {c["files"]:,} files</text>')
        yy += 26
    total_loc = sum(c["loc"] for c in code.values())
    total_files = sum(c["files"] for c in code.values())
    body.append(f'<text x="{left + 18}" y="{yy + 9}" class="l" font-weight="700" style="font-weight:700">Total</text>'
                f'<text x="{left + 312}" y="{yy + 9}" class="v" font-weight="700" style="font-weight:700">{total_loc:,} LOC · {total_files:,} files</text>')
    yy += 22
    body.append(f'<line x1="{left + 18}" y1="{yy}" x2="{left + colw - 14}" y2="{yy}" stroke="#d0d7de" stroke-dasharray="4 3"/>')
    yy += 12
    com = snap["common"]
    body.append(f'<text x="{left + 18}" y="{yy + 9}" class="l">Common</text>')
    body.append(bar(left + 110, yy, 190, com["loc"] / scale, COMMON_COLOR))
    body.append(f'<text x="{left + 312}" y="{yy + 9}" class="v">{com["loc"]:,} LOC · {com["files"]:,} files</text>')
    body.append(f'<text x="{left + 18}" y="{y1 + code_h - 10}" class="src">src/{escape(cfg["project"])}/ · common = src/common files in its RTL diagram</text>')

    # Tests panel
    tests = snap["tests"]
    test_h = code_h
    body.append(panel(right, y1, colw, test_h, accent, "Tests · regression entries by level"))
    tw = (colw - 36 - 3 * 10) / 4
    for i, level in enumerate(LEVELS):
        body.append(tile(right + 18 + i * (tw + 10), y1 + 44, tw, f"{tests['levels'][level]:,}", level, "#1D76DB"))
    ty = y1 + 44 + 58 + 22
    body.append(f'<text x="{right + 18}" y="{ty + 16}" class="l">Python test functions</text>'
                f'<text x="{right + colw - 18}" y="{ty + 20}" class="n" text-anchor="end" style="fill:#0E8A16" fill="#0E8A16">{tests["functions"]:,}</text>')
    ty += 34
    body.append(f'<text x="{right + 18}" y="{ty + 16}" class="k">area {escape(cfg["area"])} in cfg/regression.json, as regress.py loads it;</text>'
                f'<text x="{right + 18}" y="{ty + 31}" class="k">functions: def test* in test_*.py plus @cocotb.test</text>')
    body.append(f'<text x="{right + 18}" y="{y1 + test_h - 10}" class="src">counted at commit {escape(snap["revision"])}</text>')

    # Hardware panel
    y2 = y1 + code_h + 16
    hw_h = 48 + 58 + 62
    fit_rows = max(len(fits), 1)
    fit_h = 52 + 84 * fit_rows + 28
    row2 = max(hw_h, fit_h)
    body.append(panel(left, y2, colw, row2, accent, "Hardware size · elaborated RTL"))
    hw_tiles = (("instances", hw["instances"]), ("modules", hw["modules"]), ("depth", hw["depth"]), ("packages", hw["packages"]))
    for i, (label, value) in enumerate(hw_tiles):
        body.append(tile(left + 18 + i * (tw + 10), y2 + 44, tw, f"{value:,}", label, "#8250DF"))
    body.append(f'<text x="{left + 18}" y="{y2 + 44 + 58 + 24}" class="k">top {escape(hw["top"])}, profile "{escape(hw["profile"])}"</text>')
    body.append(f'<text x="{left + 18}" y="{y2 + row2 - 10}" class="src">{escape(diagram_path)}</text>')

    # Fit panel
    body.append(panel(right, y2, colw, row2, accent, "FPGA fit · recorded evidence only"))
    fy = y2 + 52
    if not fits:
        body.append(f'<text x="{right + 18}" y="{fy + 24}" class="na">no recorded fit</text>')
    for f in fits:
        le, le_t, m9, m9_t = (num(f[k]) for k in ("le", "le_total", "m9k", "m9k_total"))
        head = f'{f["board"]} {f["device"]}' + (f' · {f["revision"]}' if f["revision"] else "")
        body.append(f'<text x="{right + 18}" y="{fy + 4}" class="l" font-weight="700" style="font-weight:700">{escape(head)}</text>')
        body.append(f'<text x="{right + colw - 14}" y="{fy + 4}" class="k" text-anchor="end">{escape(f["recorded"])}</text>')
        body.append(f'<text x="{right + 18}" y="{fy + 25}" class="k">LE</text>' + bar(right + 52, fy + 16, 120, le / le_t, "#1D76DB")
                    + f'<text x="{right + 180}" y="{fy + 25}" class="v">{f["le"]} / {f["le_total"]} ({round(100 * le / le_t)}%)</text>')
        body.append(f'<text x="{right + 18}" y="{fy + 43}" class="k">M9K</text>' + bar(right + 52, fy + 34, 120, m9 / m9_t, "#0E8A16")
                    + f'<text x="{right + 180}" y="{fy + 43}" class="v">{f["m9k"]} / {f["m9k_total"]} ({round(100 * m9 / m9_t)}%)</text>')
        body.append(f'<text x="{right + 18}" y="{fy + 60}" class="v">{"registers " + f["registers"] if f["registers"] else "registers not recorded"} · worst setup slack {f["setup_slack_ns"]} ns @25 MHz</text>')
        fy += 84
    srcs = sorted({f["source"] + (f' § {f["section"]}' if f["section"] else "") for f in fits})
    caps = sorted({f["totals"] for f in fits if f.get("totals")} - set(srcs))
    if caps:
        body.append(f'<text x="{right + 18}" y="{y2 + row2 - 24}" class="src">{escape("capacity: " + "; ".join(caps))}</text>')
    body.append(f'<text x="{right + 18}" y="{y2 + row2 - 10}" class="src">{escape("; ".join(srcs) or "no fit evidence in the repository")}</text>')

    height = y2 + row2 + 40
    meta = escape(json.dumps(snap, sort_keys=True, separators=(",", ":")), quote=False)
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" role="img" '
            f'aria-label="{escape(cfg["project"])} project stats: {total_loc:,} lines of code, '
            f'{sum(tests["levels"].values()):,} leveled regression entries, {hw["instances"]} elaborated instances">'
            f'<metadata id="showcase-snapshot">{meta}</metadata><style>{CSS}</style>'
            f'<rect width="{WIDTH}" height="{height}" rx="10" fill="#f6f8fa" stroke="#d0d7de"/>'
            f'<text x="24" y="38" class="t">{escape(cfg["project"])} — project stats</text>'
            f'<text x="24" y="62" class="s">Code and tests counted at commit {escape(snap["revision"])} by tools/showcase; '
            'hardware and FPGA fit read live from the files named in each panel.</text>'
            f'<text x="24" y="78" class="s">Simulation, tooling and synthesis data, not board measurements.</text>')
    foot = (f'<text x="24" y="{height - 14}" class="s">Regenerate: python3 -B tools/showcase/showcase.py render '
            f'--project {escape(cfg["project"])} --refresh-counts</text></svg>\n')
    return head + "".join(body) + foot
