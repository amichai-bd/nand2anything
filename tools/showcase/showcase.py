#!/usr/bin/env python3
"""Render and check the per-project showcase panels: hierarchy, level0 replay and stats.

Each project's facts live in its `src/<project>/cfg/showcase.json`; this tool
owns only the shared rendering. Three committed SVGs per project land in the
configured showcase directory:

* `system-hierarchy.svg` from the published RTL diagram JSON (hierarchy.py);
* `build-and-tests.svg` replaying the committed `regress-level0-summary.json`
  of one real level0 run (replay.py);
* `project-stats.svg` (stats.py): code and tests counted at a stated commit
  (a snapshot embedded in the SVG), plus hardware size and recorded FPGA fit
  read live from the current tree.

`check` re-renders everything in memory and fails on any byte difference, an
SVG over the size bound, or an embedded raster. See wiki/tools/showcase/SPEC.md.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import hierarchy  # noqa: E402
import replay  # noqa: E402
import stats  # noqa: E402

# The explicit project registry composition (one config per product project).
PROJECT_CONFIGS = (
    "src/nand2tetris/cfg/showcase.json",
    "src/nand2mario/cfg/showcase.json",
    "src/nand2doom/cfg/showcase.json",
    "src/nand2linux/cfg/showcase.json",
)
OUTPUTS = {"hierarchy": "system-hierarchy.svg", "replay": "build-and-tests.svg", "stats": "project-stats.svg"}
SUMMARY = "regress-level0-summary.json"
MAX_BYTES = 200 * 1024
CONFIG_KEYS = {"schema_version", "project", "area", "accent", "output_dir", "hierarchy", "replay", "fits"}


def load_config(root: Path, rel: str) -> dict:
    cfg = json.loads((root / rel).read_text())
    if cfg.get("schema_version") != 1 or set(cfg) != CONFIG_KEYS:
        raise ValueError(f"{rel}: expected schema_version 1 with keys {sorted(CONFIG_KEYS)}")
    if not rel.startswith(f"src/{cfg['project']}/"):
        raise ValueError(f"{rel}: project {cfg['project']!r} does not own this config")
    return cfg


def configs(root: Path, names=None) -> list[tuple[str, dict]]:
    found = [(rel, load_config(root, rel)) for rel in PROJECT_CONFIGS]
    if names:
        unknown = set(names) - {c["project"] for _, c in found}
        if unknown:
            raise ValueError(f"unknown project(s): {sorted(unknown)}")
        found = [(rel, c) for rel, c in found if c["project"] in names]
    return found


def inputs(cfg_rel: str, cfg: dict) -> list[str]:
    """Every repository file a project's panels are rendered from."""
    out = cfg["output_dir"]
    paths = {cfg_rel, cfg["hierarchy"]["diagram"], f"{out}/{SUMMARY}"}
    for f in cfg["fits"]:
        paths.add(f["source"])
        if "totals_source" in f:
            paths.add(f["totals_source"])
    paths |= {f"{out}/{name}" for name in OUTPUTS.values()}
    return sorted(paths)


def render_project(root: Path, cfg_rel: str, cfg: dict, *, snap=None) -> dict[str, str]:
    """All three SVG texts. Without `snap`, reuse the committed stats snapshot."""
    out = root / cfg["output_dir"]
    hcfg = cfg["hierarchy"]
    diagram = json.loads((root / hcfg["diagram"]).read_text())
    texts = {"hierarchy": hierarchy.render(diagram, hcfg, hcfg["diagram"])}
    summary_rel = f"{cfg['output_dir']}/{SUMMARY}"
    summary = json.loads((root / summary_rel).read_text())
    texts["replay"] = replay.render(summary, cfg["replay"], cfg["area"], summary_rel)
    if snap is None:
        snap = stats.read_snapshot((out / OUTPUTS["stats"]).read_text())
    fits = []
    for n, spec in enumerate(cfg["fits"]):
        try:
            fits.append(stats.fit(root, spec))
        except (OSError, ValueError, KeyError) as error:
            raise ValueError(f"{cfg_rel} fits[{n}] ({spec.get('board', '?')}): {error}; "
                             f"update the recorded value or source in {cfg_rel}") from error
    texts["stats"] = stats.render(cfg, snap, stats.hardware(diagram, hcfg["profile"]), fits, hcfg["diagram"])
    return texts


def problems(name: str, text: str) -> list[str]:
    found = []
    if len(text.encode()) > MAX_BYTES:
        found.append(f"{name}: {len(text.encode())} bytes exceeds {MAX_BYTES}")
    if "<image" in text or "data:" in text:
        found.append(f"{name}: embedded raster or data URI")
    return found


def cmd_render(args) -> int:
    root = ROOT
    counts_root = Path(args.counts_root).resolve() if args.counts_root else root
    for rel, cfg in configs(root, args.project):
        snap = None
        if args.refresh_counts:
            snap = stats.snapshot(counts_root, cfg, allow_dirty=args.allow_dirty)
        texts = render_project(root, rel, cfg, snap=snap)
        for kind, text in texts.items():
            bad = problems(kind, text)
            if bad:
                raise ValueError("; ".join(bad))
            path = root / cfg["output_dir"] / OUTPUTS[kind]
            path.write_text(text)
            print(f"wrote {path.relative_to(root)} ({len(text.encode())} bytes)")
    return 0


def cmd_check(args) -> int:
    root = Path(args.root).resolve() if args.root else ROOT
    failed = 0
    for rel, cfg in configs(root, args.project):
        try:
            texts = render_project(root, rel, cfg)
        except (OSError, ValueError, KeyError) as error:
            print(f"FAIL {cfg['project']}: {error}")
            failed += 1
            continue
        for kind, text in texts.items():
            path = root / cfg["output_dir"] / OUTPUTS[kind]
            committed = path.read_text() if path.is_file() else None
            issues = problems(str(path.relative_to(root)), committed or "")
            if committed != text:
                issues.append(f"{path.relative_to(root)} is stale; run: python3 -B tools/showcase/showcase.py render --project {cfg['project']}")
            for issue in issues:
                print(f"FAIL {issue}")
            failed += bool(issues)
            if not issues:
                print(f"PASS {path.relative_to(root)}")
    print("FAIL" if failed else "PASS")
    return 1 if failed else 0


def cmd_inputs(args) -> int:
    for rel, cfg in configs(ROOT, args.project):
        for path in inputs(rel, cfg):
            print(path)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("render", help="write the three SVGs of each selected project")
    r.add_argument("--project", action="append", help="project name (repeatable); default all")
    r.add_argument("--refresh-counts", action="store_true",
                   help="recount code and tests at the HEAD commit of --counts-root instead of reusing the snapshot")
    r.add_argument("--counts-root", help="clean checkout to count (default: this repository)")
    r.add_argument("--allow-dirty", action="store_true", help="count uncommitted src/cfg changes (stamped -dirty)")
    r.set_defaults(func=cmd_render)
    c = sub.add_parser("check", help="fail when a committed SVG differs from a fresh render")
    c.add_argument("--project", action="append")
    c.add_argument("--root", help=argparse.SUPPRESS)
    c.set_defaults(func=cmd_check)
    i = sub.add_parser("inputs", help="list the files each project's panels are rendered from")
    i.add_argument("--project", action="append")
    i.set_defaults(func=cmd_inputs)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, KeyError, StopIteration) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
