#!/usr/bin/env python3
"""Portable open ASIC flow: run a product block's RTL through
OpenROAD-flow-scripts (ORFS) on sky130hd, ihp-sg13g2 or asap7 and write a
summary JSON (area, cells, slack, fmax, utilization, power, DRC).

Contract: wiki/tools/asic/SPEC.md. Pinned facts: cfg/asic.json.
Install procedure: wiki/bkm/bkm_host.md#asic-toolchain.
All generated output goes below workdir/asic/.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "cfg/asic.json"
PROBE_TIMEOUT = 120
DEFAULT_TIMEOUT = 3600

# Make target per stage; each ORFS target also runs every earlier stage.
STAGE_TARGETS = {
    "synth": "synth",
    "floorplan": "floorplan",
    "place": "place",
    "cts": "cts",
    "route": "route",
    "finish": "finish",
}
# ORFS metric prefixes, latest stage first.
METRIC_PREFIXES = ("finish", "detailedroute", "globalroute", "cts", "detailedplace",
                   "globalplace", "floorplan", "synth")


class AsicError(Exception):
    """A user-facing failure; main() prints it and exits nonzero."""


def load_config(path: Path = CONFIG) -> dict:
    config = json.loads(path.read_text())
    if config.get("schema_version") != 1:
        raise AsicError(f"{path}: unsupported schema_version")
    return config


def asic_home(config: dict, env: dict) -> Path:
    return Path(os.path.expanduser(env.get(config["home_env"]) or config["home_default"]))


def tool_paths(home: Path) -> dict[str, Path]:
    bin_dir = home / "toolchain/bin"
    return {
        "yosys": bin_dir / "yosys",
        "openroad": bin_dir / "openroad",
        "sta": bin_dir / "sta",
        "klayout": bin_dir / "klayout",
        "orfs": home / "orfs",
    }


# ---------------------------------------------------------------- versions

def parse_yosys_version(text: str) -> str | None:
    match = re.search(r"\bYosys\s+(\d+\.\d+)", text)
    return match.group(1) if match else None


def parse_openroad_version(text: str) -> str | None:
    match = re.search(r"\bOpenROAD\s+(\S+)", text)
    if match:
        return match.group(1)
    first = text.strip().splitlines()[:1]
    return first[0].strip() or None if first else None


def parse_klayout_version(text: str) -> str | None:
    match = re.search(r"\bKLayout\s+(\d+(?:\.\d+)+)", text)
    return match.group(1) if match else None


# ---------------------------------------------------------------- doctor

@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    fix: list[str] = field(default_factory=list)
    warn: bool = False  # reported as WARN; never fails doctor


class Host:
    """The real host; tests substitute a fake with the same methods."""

    def __init__(self, env: dict | None = None):
        self.env = dict(os.environ if env is None else env)

    def run(self, argv: list[str], cwd: Path | None = None) -> tuple[int, str]:
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=PROBE_TIMEOUT,
                                  env=self.env, cwd=cwd, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as error:
            return 127, f"{type(error).__name__}: {error}"
        return done.returncode, done.stdout + done.stderr

    def which(self, name: str) -> str | None:
        return shutil.which(name, path=self.env.get("PATH"))

    def exists(self, path: Path) -> bool:
        return path.exists()

    def sha256(self, path: Path) -> str | None:
        try:
            return file_sha256(path)
        except OSError:
            return None


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def sram_dir(config: dict, home: Path) -> Path:
    """Where `install` puts the pinned IHP SRAM views ORFS 26Q2 lacks."""
    return home / config["ihp_sram"]["dir"]


def sram_files(config: dict, home: Path) -> list[tuple[str, Path, str]]:
    """(url, destination, sha256) of every pinned IHP SRAM view."""
    spec = config["ihp_sram"]
    return [(spec["url"] + name, sram_dir(config, home) / name, digest)
            for name, digest in spec["files"].items()]


def doctor(config: dict, host: Host) -> list[Check]:
    home = asic_home(config, host.env)
    paths = tool_paths(home)
    want = config["toolchain"]["versions"]
    install = "python3 -B tools/asic/asic.py install"
    guide = "see wiki/bkm/bkm_host.md#asic-toolchain"
    checks: list[Check] = [Check("home", True, f"{config['home_env']}={home}")]

    for name in ("make", "git", "python3"):
        found = host.which(name)
        checks.append(Check(name, bool(found), found or "not on PATH",
                            [] if found else [f"install {name} with the host package manager"]))
    rc, _ = host.run([sys.executable, "-c", "import yaml"])
    checks.append(Check("python3 yaml", rc == 0, "importable" if rc == 0 else "missing",
                        [] if rc == 0 else ["sudo apt install python3-yaml (ORFS reads YAML)"]))
    nix = host.which("nix-build")
    checks.append(Check("nix-build", True, nix or "not on PATH (only `install` needs it)",
                        [] if nix else [guide], warn=not nix))

    probes = (
        ("yosys", [str(paths["yosys"]), "-V"], parse_yosys_version),
        ("openroad", [str(paths["openroad"]), "-version"], parse_openroad_version),
        ("klayout", [str(paths["klayout"]), "-zz", "-v"], parse_klayout_version),
    )
    for name, argv, parse in probes:
        if not host.exists(paths[name]):
            checks.append(Check(name, False, f"{paths[name]} missing", [install, guide]))
            continue
        rc, out = host.run(argv)
        version = parse(out) if rc == 0 else None
        ok = version == want[name]
        detail = f"{version} (want {want[name]})" if version else f"probe failed rc={rc}"
        checks.append(Check(name, ok, detail, [] if ok else [install]))
    if host.exists(paths["sta"]):
        checks.append(Check("sta", True, str(paths["sta"])))
    else:
        checks.append(Check("sta", False, f"{paths['sta']} missing", [install]))

    if host.exists(paths["yosys"]):
        rc, out = host.run([str(paths["yosys"]), "-q", "-p", "plugin -i slang; help read_slang"])
        checks.append(Check("yosys slang", rc == 0,
                            "plugin -i slang loads" if rc == 0 else out.strip()[-200:],
                            [] if rc == 0 else [install]))

    orfs = paths["orfs"]
    want_commit = config["orfs"]["commit"]
    if not host.exists(orfs / "flow/Makefile"):
        checks.append(Check("orfs", False, f"{orfs} has no flow/Makefile", [install]))
    else:
        rc, out = host.run(["git", "-C", str(orfs), "rev-parse", "HEAD"])
        head = out.strip() if rc == 0 else "unknown"
        ok = head == want_commit
        checks.append(Check("orfs", ok, f"{head[:12]} (want {want_commit[:12]} = {config['orfs']['tag']})",
                            [] if ok else [install]))
        for platform in config["platforms"]:
            path = orfs / "flow/platforms" / platform / "config.mk"
            found = host.exists(path)
            checks.append(Check(f"platform {platform}", found, str(path.parent),
                                [] if found else [install]))
        rcx = orfs / "flow/platforms/sky130hs/rcx_patterns.rules"
        found = host.exists(rcx)
        checks.append(Check("sky130hd rcx rules", found, str(rcx), [] if found else [install]))

    # IHP SRAM views ORFS 26Q2 does not ship (the 2P macro), pinned by sha256.
    files = sram_files(config, home)
    bad = [dest.name for _, dest, digest in files if host.sha256(dest) != digest]
    checks.append(Check("ihp sram views",
                        not bad,
                        f"{len(files) - len(bad)}/{len(files)} pinned files in {sram_dir(config, home)}"
                        + (f"; missing or changed: {', '.join(bad)}" if bad else ""),
                        [] if not bad else [install]))
    return checks


def print_checks(checks: list[Check]) -> int:
    for check in checks:
        status = "FAIL" if not check.ok else "WARN" if check.warn else "PASS"
        print(f"{status}  {check.name:<20} {check.detail}")
        for hint in check.fix:
            print(f"      fix: {hint}")
    failed = [c.name for c in checks if not c.ok]
    print("doctor: " + ("PASS" if not failed else f"FAIL ({', '.join(failed)})"))
    return 1 if failed else 0


# ---------------------------------------------------------------- install

def install_plan(config: dict, home: Path, orfs_only: bool = False
                 ) -> list[tuple[list[str], Path | None]]:
    orfs = home / "orfs"
    spec = config["orfs"]
    plan: list[tuple[list[str], Path | None]] = [] if orfs_only else [
        (["nix-build", str(ROOT / config["toolchain"]["nix_file"]), "-o", str(home / "toolchain")], None),
    ]
    if not (orfs / ".git").exists():
        plan += [
            (["git", "init", "-q", str(orfs)], None),
            (["git", "remote", "add", "origin", spec["url"]], orfs),
        ]
    plan += [
        (["git", "sparse-checkout", "set", "--no-cone", *spec["sparse"]], orfs),
        (["git", "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", spec["commit"]], orfs),
        (["git", "checkout", "-q", "--detach", spec["commit"]], orfs),
    ]
    return plan


def fetch_argv(url: str, dest: Path) -> list[str]:
    return ["curl", "-fsSL", "--retry", "3", "-o", str(dest), url]


def fetch_sram(config: dict, home: Path, env: dict, dry_run: bool) -> None:
    """Download each pinned IHP SRAM view and keep it only if its sha256
    matches cfg/asic.json (fail closed: a mismatch is deleted and fatal)."""
    for url, dest, digest in sram_files(config, home):
        if not dry_run and dest.is_file() and file_sha256(dest) == digest:
            print(f"ok: {dest} (sha256 {digest[:12]})")
            continue
        partial = dest.with_name(dest.name + ".part")
        print(f"{'plan' if dry_run else 'run'}: {' '.join(fetch_argv(url, partial))}"
              f"  then sha256 {digest[:12]} -> {dest}")
        if dry_run:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(fetch_argv(url, partial), env=env)
        if done.returncode != 0:
            partial.unlink(missing_ok=True)
            raise AsicError(f"install fetch failed rc={done.returncode}: {url}")
        found = file_sha256(partial)
        if found != digest:
            partial.unlink()
            raise AsicError(f"sha256 mismatch for {url}: got {found}, pinned {digest}")
        partial.replace(dest)


def run_install(config: dict, env: dict, dry_run: bool, orfs_only: bool = False) -> int:
    home = asic_home(config, env)
    plan = install_plan(config, home, orfs_only)
    for argv, cwd in plan:
        print(f"{'plan' if dry_run else 'run'}: {' '.join(argv)}" + (f"  (in {cwd})" if cwd else ""))
    if dry_run:
        fetch_sram(config, home, env, dry_run=True)
        return 0
    home.mkdir(parents=True, exist_ok=True)
    for argv, cwd in plan:
        if cwd is not None:
            cwd.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(argv, cwd=cwd, env=env)
        if done.returncode != 0:
            raise AsicError(f"install step failed rc={done.returncode}: {' '.join(argv)}")
    fetch_sram(config, home, env, dry_run=False)
    return 0


# ---------------------------------------------------------------- run

def design_parts(design: str) -> tuple[str, str]:
    parts = design.split("/")
    if len(parts) != 2 or not all(re.fullmatch(r"[A-Za-z0-9_]+", p) for p in parts):
        raise AsicError(f"--design must be <project>/<design>: {design!r}")
    return parts[0], parts[1]


def design_config(design: str, platform: str, root: Path = ROOT) -> Path:
    project, name = design_parts(design)
    path = root / "src" / project / "asic/openroad" / platform / name / "config.mk"
    if not path.is_file():
        raise AsicError(f"no ORFS config for {design} on {platform}: {path.relative_to(root)}")
    return path


def period_in_platform_units(config: dict, platform: str, period_ns: float) -> str:
    unit = config["platforms"][platform]["time_unit_ns"]
    return f"{period_ns / unit:g}"


def work_dir(design: str, platform: str, tag: str, root: Path = ROOT) -> Path:
    project, name = design_parts(design)
    return root / "workdir/asic" / project / name / platform / tag


def make_argv(config: dict, home: Path, design: str, platform: str, work: Path,
              target: str, jobs: int) -> list[str]:
    paths = tool_paths(home)
    return [
        "make", "-C", str(paths["orfs"] / "flow"),
        f"DESIGN_CONFIG={design_config(design, platform)}",
        f"WORK_HOME={work}",
        f"NUM_CORES={jobs}",
        f"YOSYS_EXE={paths['yosys']}",
        f"OPENROAD_EXE={paths['openroad']}",
        f"OPENSTA_EXE={paths['sta']}",
        f"KLAYOUT_CMD={paths['klayout']}",
        target,
    ]


def read_metrics(work: Path, platform: str, design: str) -> dict:
    _, name = design_parts(design)
    metrics: dict = {}
    logs = work / "logs" / platform / name / "base"
    for path in sorted(logs.glob("*.json")):
        try:
            metrics.update(json.loads(path.read_text()))
        except (OSError, ValueError):
            continue
    return read_synth_stat(work, platform, design) | metrics


def parse_synth_stat(text: str) -> dict:
    """Cell count and area from Yosys `stat` (synth_stat.txt); ORFS 26Q2 does
    not put synthesis metrics in its JSON logs."""
    cells = re.search(r"^\s*(\d+)\s+\S+\s+cells\s*$", text, re.M)
    area = re.search(r"Chip area for (?:module|top module) '\\?[^']*':\s*([0-9.]+)", text)
    return {
        "synth__design__instance__count__stdcell": int(cells.group(1)) if cells else None,
        "synth__design__instance__area__stdcell": float(area.group(1)) if area else None,
    }


def read_synth_stat(work: Path, platform: str, design: str) -> dict:
    _, name = design_parts(design)
    path = work / "reports" / platform / name / "base/synth_stat.txt"
    try:
        found = parse_synth_stat(path.read_text())
    except OSError:
        return {}
    return {k: v for k, v in found.items() if v is not None}


def latest(metrics: dict, suffix: str):
    for prefix in METRIC_PREFIXES:
        key = f"{prefix}__{suffix}"
        if key in metrics:
            return metrics[key]
    return None


def summarize(config: dict, metrics: dict, *, design: str, platform: str, stage: str,
              period_ns: float, drc: dict | None) -> dict:
    unit = config["platforms"][platform]["time_unit_ns"]
    setup_ws = latest(metrics, "timing__setup__ws")
    hold_ws = latest(metrics, "timing__hold__ws")
    reg2reg = latest(metrics, "timing__fmax__clock:core_clock")
    setup_ns = None if setup_ws is None else setup_ws * unit
    route_drc = metrics.get("detailedroute__route__drc_errors")
    return {
        "design": design,
        "platform": platform,
        "stage": stage,
        "clock_period_ns": period_ns,
        "clock_mhz": round(1e3 / period_ns, 3),
        "area_um2": {
            "stdcell": latest(metrics, "design__instance__area__stdcell"),
            # Hard macros (SRAM) and the pad ring, present only on full chips.
            "macros": latest(metrics, "design__instance__area__macros"),
            "padcells": latest(metrics, "design__instance__area__padcells"),
            "core": latest(metrics, "design__core__area"),
            "die": latest(metrics, "design__die__area"),
        },
        "cells": latest(metrics, "design__instance__count__stdcell"),
        "macros": latest(metrics, "design__instance__count__macros"),
        "utilization": latest(metrics, "design__instance__utilization"),
        "setup_ws_ns": setup_ns,
        "hold_ws_ns": None if hold_ws is None else hold_ws * unit,
        "timing_met": (setup_ws is not None and setup_ws >= 0
                       and (hold_ws is None or hold_ws >= 0)),
        # Register-to-register only; IO paths are covered by `sweep`.
        "fmax_reg2reg_mhz": None if reg2reg is None else round(reg2reg / 1e6, 3),
        "power_w": latest(metrics, "power__total"),
        "drc": {
            "route_violations": route_drc,
            "klayout_violations": None if drc is None else sum(drc.values()),
            "klayout_rules": drc,
        },
        "warnings": latest(metrics, "flow__warnings__count"),
        "errors": latest(metrics, "flow__errors__count"),
    }


def parse_drc_report(text: str) -> dict[str, int]:
    """Violation count per rule from a KLayout report database (.lyrdb)."""
    counts: dict[str, int] = {}
    for item in re.findall(r"<item>(.*?)</item>", text, re.S):
        match = re.search(r"<category>'?([^<']*)'?</category>", item)
        if match:
            rule = match.group(1).strip() or "(unnamed)"
            counts[rule] = counts.get(rule, 0) + 1
    return dict(sorted(counts.items()))


def read_drc(work: Path, platform: str, design: str) -> dict | None:
    _, name = design_parts(design)
    path = work / "reports" / platform / name / "base/6_drc.lyrdb"
    try:
        return parse_drc_report(path.read_text())
    except OSError:
        return None


def tool_versions(config: dict, env: dict) -> dict:
    host = Host(env)
    versions = {}
    for check in doctor(config, host):
        if check.name in ("yosys", "openroad", "klayout", "orfs"):
            versions[check.name] = check.detail.split(" (want")[0]
    return versions


def run_flow(config: dict, env: dict, *, design: str, platform: str, stage: str,
             period_ns: float, jobs: int, drc: bool, tag: str, timeout: int) -> dict:
    if platform not in config["platforms"]:
        raise AsicError(f"unknown platform {platform}; known: {', '.join(config['platforms'])}")
    if stage not in STAGE_TARGETS:
        raise AsicError(f"unknown stage {stage}; known: {', '.join(STAGE_TARGETS)}")
    home = asic_home(config, env)
    work = work_dir(design, platform, tag)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    run_env = dict(env)
    run_env["N2A_CLOCK_PERIOD"] = period_in_platform_units(config, platform, period_ns)
    # ORFS derives the ABC target from the SDC text with per-platform unit
    # rules; pass it explicitly so a sweep also retargets synthesis.
    run_env["ABC_CLOCK_PERIOD_IN_PS"] = f"{period_ns * 1000:g}"
    run_env["PATH"] = f"{home / 'toolchain/bin'}{os.pathsep}{env.get('PATH', '')}"
    # Design configs that use the extra IHP SRAM views find them here.
    run_env[config["ihp_sram"]["env"]] = str(sram_dir(config, home))
    source = source_revision()  # at start: the commit the flow actually read
    log = work / "flow.log"
    targets = [STAGE_TARGETS[stage]] + (["drc"] if drc and stage == "finish" else [])
    started = time.monotonic()
    status = "pass"
    with log.open("w") as handle:
        for target in targets:
            argv = make_argv(config, home, design, platform, work, target, jobs)
            print(f"run: {' '.join(argv)}  [N2A_CLOCK_PERIOD={run_env['N2A_CLOCK_PERIOD']}]",
                  flush=True)
            try:
                done = subprocess.run(argv, stdout=handle, stderr=subprocess.STDOUT,
                                      env=run_env, timeout=timeout)
            except subprocess.TimeoutExpired:
                status = (f"timeout after {timeout}s (a recommended bound, not an acceptance "
                          "limit; rerun with a larger --timeout-seconds)")
                break
            if done.returncode != 0:
                status = f"make {target} failed rc={done.returncode}; see {log}"
                break
    summary = summarize(config, read_metrics(work, platform, design), design=design,
                        platform=platform, stage=stage, period_ns=period_ns,
                        drc=read_drc(work, platform, design) if drc else None)
    summary["status"] = status
    summary["elapsed_s"] = round(time.monotonic() - started, 1)
    summary["toolchain"] = tool_versions(config, env)
    summary["source"] = source
    summary["work"] = str(work.relative_to(ROOT))
    (work / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def source_revision() -> dict:
    """The repository commit a run or render used, and whether the working
    tree differed from it (so a published number can be pinned)."""
    def git(*args):
        done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else None
    status = git("status", "--porcelain", "--untracked-files=no")
    return {"revision": git("rev-parse", "HEAD"), "dirty": None if status is None else bool(status)}


# ---------------------------------------------------------------- render

RENDER_SCRIPT = ROOT / "tools/asic/render_layout.py"


def render_specs(config: dict, design: str, platform: str, gds: Path, out_dir: Path) -> list[dict]:
    """KLayout specs for the whole-die view and, on a design with SRAM macros,
    the macro-corner view; layer colours come from cfg/asic.json `render`."""
    spec = config["render"]
    _, name = design_parts(design)
    base = {"gds": str(gds), "layers": spec["layers"][platform], "detail_max_um": spec["detail_max_um"],
            "outline_cells": spec["outline_cells"], "corner": spec["corner"]}
    return [
        base | {"view": "die", "box": "fit", "width": spec["width_px"],
                "out": str(out_dir / f"{name}-{platform}.png")},
        base | {"view": "corner", "box": "corner", "width": spec["corner"]["width_px"],
                "out": str(out_dir / f"{name}-{platform}-corner.png")},
    ]


def compact_png(path: Path, colors: int) -> None:
    """Re-encode as an optimized palette PNG without metadata: deterministic
    (median cut, no dither) and small enough to publish."""
    from PIL import Image
    with Image.open(path) as image:
        palette = image.convert("RGB").quantize(colors=colors, method=Image.Quantize.MEDIANCUT,
                                                dither=Image.Dither.NONE)
    palette.save(path, format="PNG", optimize=True)


def run_render(config: dict, env: dict, *, design: str, platform: str, tag: str,
               out_dir: Path | None) -> dict:
    """Render a finished run's GDS (6_final.gds) to PNGs with KLayout batch
    mode and write render.json beside them."""
    if platform not in config["platforms"]:
        raise AsicError(f"unknown platform {platform}; known: {', '.join(config['platforms'])}")
    _, name = design_parts(design)
    work = work_dir(design, platform, tag)
    gds = work / "results" / platform / name / "base/6_final.gds"
    if not gds.is_file():
        raise AsicError(f"no final GDS to render: {gds.relative_to(ROOT)} (run --stage finish first)")
    out_dir = out_dir or work / "render"
    out_dir.mkdir(parents=True, exist_ok=True)
    klayout = tool_paths(asic_home(config, env))["klayout"]
    images = []
    for spec in render_specs(config, design, platform, gds, out_dir):
        spec_path = Path(spec["out"]).with_suffix(".spec.json")
        spec_path.write_text(json.dumps(spec, indent=2) + "\n")
        done = subprocess.run([str(klayout), "-zz", "-rd", f"spec={spec_path}", "-r", str(RENDER_SCRIPT)],
                              capture_output=True, text=True, env=env, timeout=DEFAULT_TIMEOUT)
        spec_path.unlink()
        info_path = Path(spec["out"] + ".info.json")
        if spec["view"] == "corner" and "no instance matches" in done.stdout + done.stderr:
            continue  # a design without SRAM macros has no corner view
        if done.returncode != 0 or not info_path.is_file():
            raise AsicError(f"klayout render failed rc={done.returncode}: {(done.stdout + done.stderr)[-400:]}")
        info = json.loads(info_path.read_text())
        info_path.unlink()
        compact_png(Path(spec["out"]), config["render"]["colors"])
        images.append({"view": spec["view"], "file": Path(spec["out"]).name,
                       "bytes": Path(spec["out"]).stat().st_size,
                       "sha256": file_sha256(Path(spec["out"])), "box_um": info["box_um"],
                       "outlined_instances": info["outlined"]})
    summary_path = work / "summary.json"
    run_source = json.loads(summary_path.read_text()).get("source") if summary_path.is_file() else None
    record = {"design": design, "platform": platform, "evidence": "post-route layout, not fabricated",
              "run_source": run_source, "render_source": source_revision(), "gds_sha256": file_sha256(gds),
              "klayout": tool_versions(config, env).get("klayout"), "images": images}
    (out_dir / "render.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


# ---------------------------------------------------------------- gatesim

NETLISTS = {"synth": "1_2_yosys.v", "final": "6_final.v"}
# Product RTL that the netlist replaces in a registry target's source list.
RTL_PREFIXES = ("src/common/rtl/",)


def registry_target(name: str) -> dict:
    """A cocotb target from the root registry or a project registry."""
    root = json.loads((ROOT / "cfg/targets.json").read_text())
    for registry in ["cfg/targets.json", *root["project_registries"]]:
        targets = json.loads((ROOT / registry).read_text())["targets"]
        if name in targets:
            if targets[name].get("kind") != "cocotb":
                raise AsicError(f"gatesim needs a cocotb target: {name}")
            return targets[name]
    raise AsicError(f"no registry target {name}")


def gatesim_sources(target: dict, netlist: Path, cells: Path, waiver: Path) -> list[str]:
    """The target's sources with product RTL replaced by the cell models and
    the netlist; DV models, fixtures and the waiver stay, in order."""
    kept = [s for s in target["sources"]
            if not (s.startswith(RTL_PREFIXES) or re.match(r"src/[^/]+/rtl/", s))]
    return [str(waiver), str(cells), *kept, str(netlist)]


def run_gatesim(config: dict, env: dict, *, design: str, platform: str, tag: str, target_name: str,
                netlist_kind: str, timeout: int) -> dict:
    """Simulate a run's gate-level netlist (synthesis or final) under a
    registry cocotb target: the std cells become functional models generated
    from the platform liberty by Yosys, product RTL is dropped, the target's
    DV macro/pad models, fixture and test stay."""
    facts = config["platforms"].get(platform)
    if not facts or "gatesim_liberty" not in facts:
        raise AsicError(f"no gatesim liberty for platform {platform}")
    _, name = design_parts(design)
    work = work_dir(design, platform, tag)
    netlist = work / "results" / platform / name / "base" / NETLISTS[netlist_kind]
    if not netlist.is_file():
        raise AsicError(f"no {netlist_kind} netlist: {netlist.relative_to(ROOT)}")
    target = registry_target(target_name)
    home = asic_home(config, env)
    out = work / f"gatesim-{netlist_kind}"
    if out.exists():
        shutil.rmtree(out)
    (out / "test").mkdir(parents=True)
    liberty = tool_paths(home)["orfs"] / "flow/platforms" / platform / facts["gatesim_liberty"]
    cells = out / "cells.v"
    done = subprocess.run([str(tool_paths(home)["yosys"]), "-q", "-p",
                           f"read_liberty -ignore_miss_func {liberty}; write_verilog -noattr {cells}"],
                          capture_output=True, text=True, env=env, timeout=PROBE_TIMEOUT)
    if done.returncode != 0:
        raise AsicError(f"yosys cell models failed: {done.stderr[-300:]}")
    # Generated cell models and the netlist are not repository RTL: lint off
    # for those two files only; the DV models and fixture keep full lint.
    waiver = out / "gatesim.vlt"
    waiver.write_text("`verilator_config\n"
                      f'lint_off -file "{cells}"\nlint_off -file "{netlist}"\n')
    for name_ in target.get("runtime_inputs", []):
        shutil.copy2(ROOT / name_, out / "test" / Path(name_).name)
    sources = gatesim_sources(target, netlist, cells, waiver)
    argv = [sys.executable, str(ROOT / "tools/build/cocotb_driver.py"), "--action", "test",
            "--top", target["top"], "--test-module", target["test_module"],
            "--testcase", target["testcase"], "--seed", str(target["default_seed"]),
            "--clock-hz", str(target["clock_hz"]), "--max-cycles", str(target["max_cycles"]),
            "--verilator", env.get("VERILATOR") or shutil.which("verilator", path=env.get("PATH")) or "verilator",
            "--build-dir", str(out / "build"), "--test-dir", str(out / "test"),
            "--results", str(out / "test/results.xml"), "--build-log", str(out / "build.log"),
            "--test-log", str(out / "test.log")]
    for source in sources:
        argv += ["--source", source]
    started = time.monotonic()
    try:
        ran = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
        (out / "driver.log").write_text(ran.stdout + ran.stderr)
        status = "pass" if ran.returncode == 0 else f"fail rc={ran.returncode}; see {out / 'driver.log'}"
    except subprocess.TimeoutExpired:
        status = f"timeout after {timeout}s (a recommended bound; rerun with a larger --timeout-seconds)"
    record = {"design": design, "platform": platform, "netlist": netlist_kind,
              "netlist_sha256": file_sha256(netlist), "liberty": facts["gatesim_liberty"],
              "target": target_name, "testcase": target["testcase"], "seed": target["default_seed"],
              "status": status, "elapsed_s": round(time.monotonic() - started, 1),
              "source": source_revision(), "work": str(out.relative_to(ROOT))}
    (out / "gatesim.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def parse_periods(text: str) -> list[float]:
    try:
        periods = [float(item) for item in text.split(",") if item.strip()]
    except ValueError as error:
        raise AsicError(f"--periods-ns must be comma-separated numbers: {text!r}") from error
    if not periods or any(p <= 0 for p in periods):
        raise AsicError("--periods-ns needs at least one positive period")
    return sorted(set(periods), reverse=True)


def sweep_result(points: list[dict]) -> dict:
    met = [p for p in points if p["status"] == "pass" and p["timing_met"]]
    best = min(met, key=lambda p: p["clock_period_ns"]) if met else None
    return {
        "points": [{k: p[k] for k in ("clock_period_ns", "clock_mhz", "setup_ws_ns", "hold_ws_ns",
                                      "timing_met", "fmax_reg2reg_mhz", "status")}
                   for p in points],
        "fastest_met_mhz": best["clock_mhz"] if best else None,
        "fastest_met_period_ns": best["clock_period_ns"] if best else None,
    }


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="check every tool, version and the ORFS checkout")
    install = sub.add_parser("install", help="build the pinned toolchain and fetch ORFS")
    install.add_argument("--dry-run", action="store_true")
    install.add_argument("--orfs-only", action="store_true",
                         help="skip nix-build (toolchain built another way, e.g. nix-portable)")

    def flow_args(p, stage_default):
        p.add_argument("--design", required=True, help="<project>/<design>, e.g. nand2tetris/hack_cpu")
        p.add_argument("--platform", required=True)
        p.add_argument("--stage", default=stage_default, choices=list(STAGE_TARGETS))
        p.add_argument("--jobs", type=int, default=2)
        p.add_argument("--timeout-seconds", type=int, default=DEFAULT_TIMEOUT)

    run = sub.add_parser("run", help="run ORFS to a stage and write summary.json")
    flow_args(run, "finish")
    run.add_argument("--period-ns", type=float, default=40.0,
                     help="study clock; default is the 25 MHz product clock")
    run.add_argument("--no-drc", action="store_true", help="skip KLayout DRC after finish")
    sweep = sub.add_parser("sweep", help="rerun at several clock periods; report the fastest met")
    flow_args(sweep, "cts")
    sweep.add_argument("--periods-ns", required=True, help="comma-separated, e.g. 40,20,10,5")
    sub.add_parser("smoke", help="synthesis-only hack_cpu check of an installed toolchain")
    gatesim = sub.add_parser("gatesim", help="simulate a run's gate-level netlist under a cocotb target")
    gatesim.add_argument("--design", required=True)
    gatesim.add_argument("--platform", required=True)
    gatesim.add_argument("--target", required=True, help="registry cocotb target, e.g. hack_chip_smoke")
    gatesim.add_argument("--netlist", choices=list(NETLISTS), default="final")
    gatesim.add_argument("--tag", default="p40ns")
    gatesim.add_argument("--timeout-seconds", type=int, default=DEFAULT_TIMEOUT)
    render = sub.add_parser("render", help="render a finished run's GDS to PNGs (KLayout batch)")
    render.add_argument("--design", required=True)
    render.add_argument("--platform", required=True)
    render.add_argument("--tag", default="p40ns", help="run tag under workdir/asic (default p40ns)")
    render.add_argument("--out", type=Path, help="output directory (default <run>/render)")
    args = parser.parse_args(argv)

    try:
        config = load_config()
        env = dict(os.environ)
        if args.command == "doctor":
            return print_checks(doctor(config, Host(env)))
        if args.command == "install":
            return run_install(config, env, args.dry_run, args.orfs_only)
        if args.command == "smoke":
            smoke = config["smoke"]
            summary = run_flow(config, env, design=smoke["design"], platform=smoke["platform"],
                               stage=smoke["stage"], period_ns=40.0, jobs=2, drc=False,
                               tag="smoke", timeout=600)
            ok = summary["status"] == "pass" and (summary["cells"] or 0) > 0
            print(json.dumps({k: summary[k] for k in ("design", "platform", "stage", "cells",
                                                      "area_um2", "status", "elapsed_s")}, indent=2))
            print("smoke: " + ("PASS" if ok else "FAIL"))
            return 0 if ok else 1
        if args.command == "run":
            summary = run_flow(config, env, design=args.design, platform=args.platform,
                               stage=args.stage, period_ns=args.period_ns, jobs=args.jobs,
                               drc=not args.no_drc, tag=f"p{args.period_ns:g}ns",
                               timeout=args.timeout_seconds)
            print(json.dumps(summary, indent=2))
            return 0 if summary["status"] == "pass" else 1
        if args.command == "gatesim":
            record = run_gatesim(config, env, design=args.design, platform=args.platform,
                                 tag=args.tag, target_name=args.target, netlist_kind=args.netlist,
                                 timeout=args.timeout_seconds)
            print(json.dumps(record, indent=2))
            return 0 if record["status"] == "pass" else 1
        if args.command == "render":
            record = run_render(config, env, design=args.design, platform=args.platform,
                                tag=args.tag, out_dir=args.out)
            print(json.dumps(record, indent=2))
            return 0
        if args.command == "sweep":
            points = []
            for period in parse_periods(args.periods_ns):
                points.append(run_flow(config, env, design=args.design, platform=args.platform,
                                       stage=args.stage, period_ns=period, jobs=args.jobs,
                                       drc=False, tag=f"sweep/p{period:g}ns",
                                       timeout=args.timeout_seconds))
            result = sweep_result(points) | {"design": args.design, "platform": args.platform,
                                             "stage": args.stage}
            out = work_dir(args.design, args.platform, "sweep") / "sweep.json"
            out.write_text(json.dumps(result, indent=2) + "\n")
            print(json.dumps(result, indent=2))
            return 0 if all(p["status"] == "pass" for p in points) else 1
    except AsicError as error:
        print(f"asic: error: {error}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
