#!/usr/bin/env python3
"""Generate offline interactive RTL instance diagrams from Verilator elaboration.

Commands never write outside ``workdir/`` except ``publish``, which copies a
reviewed build into the owning project wiki directory.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import diagram_config as config_mod  # noqa: E402
import diagram_elaborate as elaborate_mod  # noqa: E402
import diagram_layout as layout_mod  # noqa: E402
import diagram_model as model_mod  # noqa: E402
import diagram_render as render_mod  # noqa: E402
import diagram_sources as sources_mod  # noqa: E402

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_STALE = 3
EXIT_FAILURE = 1
DEFAULT_CONFIG = "cfg/rtl_diagram.json"
SUMMARIES_FILE = model_mod.SUMMARIES_FILE
COMMON_SUMMARIES = model_mod.COMMON_SUMMARIES


class ToolError(Exception):
    """An actionable failure reported with a nonzero status."""


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def find_verilator(requested: str | None) -> str:
    candidate = requested or os.environ.get("VERILATOR") or "verilator"
    resolved = shutil.which(candidate) if os.sep not in candidate else (candidate if os.access(candidate, os.X_OK) else None)
    if not resolved:
        raise ToolError(
            f"Verilator executable '{candidate}' was not found or is not executable; "
            "pass --verilator PATH, set VERILATOR, or add it to PATH"
        )
    return resolved


def repository_head(repo_root: Path) -> str:
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def resolve_workdir(requested: str | None, repo_root: Path) -> Path:
    """Absolute output root inside the repository; relative paths are taken
    from the repository root so `plan`, `build` and `publish` agree."""
    workdir = (repo_root / requested).resolve() if requested else repo_root / "workdir"
    if not workdir.is_relative_to(repo_root):
        raise ToolError("--workdir must stay inside the repository")
    return workdir


def output_names(project: str) -> tuple[str, str]:
    return f"{project}-rtl-diagram.json", f"{project}-rtl-diagram.html"


def load_curated(repo_root: Path, project: config_mod.Project) -> dict[str, str]:
    """Reviewed module summaries: the common file first, then project overrides."""
    merged: dict[str, str] = {}
    for path in (repo_root / COMMON_SUMMARIES, repo_root / project.wiki_dir / SUMMARIES_FILE):
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
            raise ToolError(f"{path} must map module names to summary strings")
        merged.update(data)
    return merged


def sanitize_command(command: tuple[str, ...]) -> tuple[str, ...]:
    """Record the tool by name only: a local install path is not publication data."""
    return ("verilator",) + tuple(command[1:])


def select_profiles(project: config_mod.Project, names: list[str] | None) -> list[config_mod.Profile]:
    if not names:
        return list(project.profiles)
    by_name = {profile.name: profile for profile in project.profiles}
    chosen = []
    for name in names:
        if name not in by_name:
            raise ToolError(f"project '{project.name}' has no profile '{name}'; known: {sorted(by_name)}")
        chosen.append(by_name[name])
    return chosen


def build_project(
    cfg: config_mod.DiagramConfig,
    project: config_mod.Project,
    profiles: list[config_mod.Profile],
    verilator: str,
    workdir: Path,
    repo_root: Path,
) -> tuple[Path, Path, dict[str, Any]]:
    out_dir = workdir / "rtl_diagram" / project.name
    out_dir.mkdir(parents=True, exist_ok=True)
    curated = load_curated(repo_root, project)
    scaling = {
        "min_area_px2": cfg.area_scaling.min_area_px2,
        "max_area_px2": cfg.area_scaling.max_area_px2,
        "loc_scale": cfg.area_scaling.loc_scale,
        "aspect_ratio": cfg.area_scaling.aspect_ratio,
    }
    profile_models = []
    for profile in profiles:
        print(f"elaborating {project.name}/{profile.name} (top {profile.top}, {len(profile.all_sources)} sources)")
        profile_dir = out_dir / "verilator" / profile.name
        try:
            elaboration = elaborate_mod.elaborate(profile, verilator, profile_dir, repo_root)
        except elaborate_mod.ElaborationError as error:
            if not profile.blocked:
                raise
            excerpt = "\n".join(line for line in str(error).splitlines() if line.startswith("%Error"))[:1200]
            command = sanitize_command(elaborate_mod.verilator_command(profile, verilator, profile_dir, repo_root))
            version = elaborate_mod.verilator_version(verilator)
            print(f"  BLOCKED: {profile.blocked}")
            print(f"  {len(error.warning_lines)} retained warning lines, {len(error.diagnostics)} error/other diagnostic lines")
            profile_models.append(
                model_mod.build_blocked_profile_model(
                    project, profile, repo_root, version, command, excerpt, error.warning_lines, error.diagnostics
                )
            )
            continue
        if profile.blocked:
            raise ToolError(
                f"profile '{profile.name}' is marked blocked ({profile.blocked}) but elaborated successfully; "
                "remove the 'blocked' field"
            )
        elaboration.command = sanitize_command(elaboration.command)
        model = model_mod.build_profile_model(cfg, project, profile, elaboration, repo_root, curated)
        model["layout"] = layout_mod.layout(model, scaling, cfg.sibling_link_max_fanout)
        collisions = layout_mod.overlaps(model["layout"])
        if collisions:
            raise ToolError(f"layout produced overlapping boxes in {profile.name}: {collisions[:3]}")
        stats = model["stats"]
        print(
            f"  {stats['instances']} instances, {stats['modules']} module specializations, "
            f"{stats['packages']} packages, depth {stats['max_depth']}, "
            f"{stats['unreached_modules']} unreached project modules, {elaboration.warnings} Verilator warnings retained"
        )
        for line in elaboration.warning_lines:
            print(f"    {line}")
        if elaboration.diagnostics:
            print(f"  {len(elaboration.diagnostics)} unrecognized diagnostic lines flagged:")
            for line in elaboration.diagnostics:
                print(f"    {line}")
        unreviewed = stats["modules_without_curated_summary"]
        if unreviewed:
            print(f"  {len(unreviewed)} modules without a curated summary (header text or none): {' '.join(unreviewed)}")
        profile_models.append(model)
    project_model = model_mod.build_project_model(cfg, project, profile_models, repository_head(repo_root), repo_root)
    if not project_model["complete"]:
        print(
            f"  PARTIAL build: {len(profile_models)} of {len(project.profiles)} configured profiles; "
            "publish will refuse it"
        )
    json_name, html_name = output_names(project.name)
    json_path = out_dir / json_name
    html_path = out_dir / html_name
    text = json.dumps(project_model, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    json_path.write_text(text, encoding="utf-8")
    html_path.write_text(render_mod.render_html(project_model, f"{project.name} RTL instance diagram"), encoding="utf-8")
    forbid_local_paths(text, repo_root)
    print(f"wrote {json_path.relative_to(repo_root).as_posix()} and {html_path.relative_to(repo_root).as_posix()}")
    return json_path, html_path, project_model


def forbid_local_paths(text: str, repo_root: Path) -> None:
    root = repo_root.resolve().as_posix()
    for needle in (root, str(Path.home()), "/home/", "/Users/", "C:\\"):
        if needle and needle in text:
            raise ToolError(f"publication data contains a local machine path fragment: {needle!r}")


def check_freshness(model: dict[str, Any], cfg: config_mod.DiagramConfig, project: config_mod.Project, repo_root: Path) -> list[str]:
    """Return every reason the model is stale; empty means fresh. Shared by
    `publish` and `check` so both apply the identical closure comparison."""
    return model_mod.staleness(model, cfg, project, repo_root)


def cmd_list(cfg: config_mod.DiagramConfig, args: argparse.Namespace) -> int:
    for project in cfg.projects:
        print(f"{project.name}  wiki={project.wiki_dir}")
        for profile in project.profiles:
            print(f"  {profile.name:32s} {profile.kind:10s} top={profile.top:32s} sources={len(profile.all_sources):3d} defines={' '.join(profile.defines) or '-'} opaque={','.join(profile.opaque_modules) or '-'}")
    return EXIT_OK


def cmd_plan(cfg: config_mod.DiagramConfig, args: argparse.Namespace) -> int:
    repo_root = repository_root()
    project = cfg.project(args.project)
    workdir = resolve_workdir(args.workdir, repo_root)
    for profile in select_profiles(project, args.profile):
        out_dir = workdir / "rtl_diagram" / project.name / "verilator" / profile.name
        command = elaborate_mod.verilator_command(profile, args.verilator or "verilator", out_dir, repo_root)
        print(f"profile: {project.name}/{profile.name} ({profile.kind})")
        print(f"sources from: {profile.source_origin}")
        print(f"timeout_seconds: {profile.timeout_seconds}")
        print(f"$ {shlex.join(command)}")
    json_name, html_name = output_names(project.name)
    print(f"outputs: {workdir.relative_to(repo_root).as_posix()}/rtl_diagram/{project.name}/{{{json_name},{html_name}}}")
    return EXIT_OK


def cmd_build(cfg: config_mod.DiagramConfig, args: argparse.Namespace) -> int:
    repo_root = repository_root()
    project = cfg.project(args.project)
    workdir = resolve_workdir(args.workdir, repo_root)
    verilator = find_verilator(args.verilator)
    build_project(cfg, project, select_profiles(project, args.profile), verilator, workdir, repo_root)
    return EXIT_OK


def cmd_publish(cfg: config_mod.DiagramConfig, args: argparse.Namespace) -> int:
    repo_root = repository_root()
    project = cfg.project(args.project)
    workdir = resolve_workdir(args.workdir, repo_root)
    json_name, html_name = output_names(project.name)
    src_dir = workdir / "rtl_diagram" / project.name
    for name in (json_name, html_name):
        if not (src_dir / name).is_file():
            raise ToolError(f"missing build output {src_dir / name}; run 'build {project.name}' first")
    model = json.loads((src_dir / json_name).read_text(encoding="utf-8"))
    reasons = check_freshness(model, cfg, project, repo_root)
    if reasons:
        print("refusing to publish stale or partial build:\n  " + "\n  ".join(reasons), file=sys.stderr)
        return EXIT_STALE
    forbid_local_paths((src_dir / json_name).read_text(encoding="utf-8"), repo_root)
    dest = repo_root / project.wiki_dir
    dest.mkdir(parents=True, exist_ok=True)
    for name in (json_name, html_name):
        shutil.copyfile(src_dir / name, dest / name)
        print(f"published {project.wiki_dir}/{name}")
    return EXIT_OK


def cmd_check(cfg: config_mod.DiagramConfig, args: argparse.Namespace) -> int:
    repo_root = repository_root()
    status = EXIT_OK
    for project in cfg.projects if args.project == "all" else [cfg.project(args.project)]:
        json_name, html_name = output_names(project.name)
        path = repo_root / project.wiki_dir / json_name
        if not path.is_file():
            print(f"{project.name}: no published model at {project.wiki_dir}/{json_name}")
            status = EXIT_STALE
            continue
        model = json.loads(path.read_text(encoding="utf-8"))
        problems = check_freshness(model, cfg, project, repo_root)
        if not (repo_root / project.wiki_dir / html_name).is_file():
            problems.append(f"missing {html_name}")
        try:
            forbid_local_paths(path.read_text(encoding="utf-8"), repo_root)
        except ToolError as error:
            problems.append(str(error))
        if problems:
            status = EXIT_STALE
            print(f"{project.name}: STALE\n  " + "\n  ".join(problems))
        else:
            print(f"{project.name}: fresh ({len(model['profiles'])} profiles, head {model['repository_head'][:12]})")
    return status


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Elaborated RTL instance diagrams as offline HTML.")
    parser.add_argument("--config", default=DEFAULT_CONFIG, help=f"profile configuration (default {DEFAULT_CONFIG})")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list projects and profiles without running anything").set_defaults(func=cmd_list)
    plan = sub.add_parser("plan", help="print the Verilator front-end commands without executing")
    plan.add_argument("project")
    plan.add_argument("--profile", action="append", help="restrict to one profile (repeatable)")
    plan.add_argument("--verilator", help="executable name shown in the plan")
    plan.add_argument("--workdir", help="output root (default workdir/)")
    plan.set_defaults(func=cmd_plan)
    build = sub.add_parser("build", help="elaborate every profile and write JSON + HTML under workdir/")
    build.add_argument("project")
    build.add_argument("--profile", action="append", help="restrict to one profile (repeatable)")
    build.add_argument("--verilator", help="Verilator path/name (defaults to VERILATOR, then PATH)")
    build.add_argument("--workdir", help="output root (default workdir/)")
    build.set_defaults(func=cmd_build)
    publish = sub.add_parser("publish", help="copy a fresh workdir build into the project wiki directory")
    publish.add_argument("project")
    publish.add_argument("--workdir", help="build root (default workdir/)")
    publish.set_defaults(func=cmd_publish)
    check = sub.add_parser("check", help="verify published diagrams match current sources and profiles")
    check.add_argument("project", nargs="?", default="all")
    check.set_defaults(func=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_root = repository_root()
    try:
        cfg = config_mod.load_config(repo_root / args.config, repo_root)
        return args.func(cfg, args)
    except (config_mod.DiagramConfigError, ToolError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE if isinstance(error, config_mod.DiagramConfigError) else EXIT_FAILURE
    except (elaborate_mod.ElaborationError, sources_mod.SourceError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE


if __name__ == "__main__":
    sys.exit(main())
