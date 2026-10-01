"""Build the publishable diagram data model from configuration, elaboration,
and source facts.

The model is plain JSON. Everything the viewer shows comes from here, so the
same file is the freshness/provenance record: the complete input closure
(sources and included headers with SHA-256), the profile identity (top,
kind, defines, ordered sources, source owner, opaque list), the summaries and
viewer assets that shaped the output, the Verilator version and command, and
the metric definitions travel with the instance data.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from diagram_config import DiagramConfig, Profile, Project
from diagram_elaborate import WARNING_POLICY, Elaboration
from diagram_render import VIEWER_DIR
import diagram_sources as sources

MODEL_SCHEMA = 3  # 3: unreached/cross-profile accounting keyed by (name, source) definition identity
COMMON_SUMMARIES = "wiki/src/common/rtl-diagram/summaries.json"
SUMMARIES_FILE = "summaries.json"
LOC_METRIC_TEXT = (
    "definition-span: physical lines from the module's 'module' keyword line "
    "through its 'endmodule' line inclusive, counting blank and comment lines. "
    "A rough source-complexity proxy only; not resources, timing, or FPGA utilization."
)


def category_for(path: str, project: str, stub_paths: set[str]) -> str:
    if path in stub_paths:
        return "vendor-opaque"
    if "/dv/" in path or path.startswith("tools/"):
        return "simulation-only"
    if path.startswith("src/common/"):
        return "common"
    if path.startswith(f"src/{project}/"):
        return "product"
    return "other"


def _specialization(module_name: str, orig_name: str) -> str:
    if module_name == orig_name or not module_name.startswith(orig_name + "__"):
        return ""
    return module_name[len(orig_name) + 2 :]


def canonical_hash(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def profile_identity(profile: Profile) -> dict[str, Any]:
    """Every configuration fact that changes what a profile elaborates or shows."""
    return {
        "name": profile.name,
        "kind": profile.kind,
        "top": profile.top,
        "defines": list(profile.defines),
        "sources": list(profile.sources),
        "source_origin": profile.source_origin,
        "opaque_modules": list(profile.opaque_modules),
        "blocked": profile.blocked,
        "summary": profile.summary,
    }


def render_identity(config: DiagramConfig, project: Project) -> dict[str, Any]:
    """Every global rendering/layout fact and project scan root that shapes
    the published output but is not a profile fact."""
    return {
        "model_schema": MODEL_SCHEMA,
        "loc_metric": config.loc_metric,
        "area_scaling": {
            "min_area_px2": config.area_scaling.min_area_px2,
            "max_area_px2": config.area_scaling.max_area_px2,
            "loc_scale": config.area_scaling.loc_scale,
            "aspect_ratio": config.area_scaling.aspect_ratio,
        },
        "sibling_link_max_fanout": config.sibling_link_max_fanout,
        "rtl_roots": list(project.rtl_roots),
        "wiki_dir": project.wiki_dir,
    }


def inventory_record(project: Project, repo_root: Path) -> dict[str, Any]:
    """The scanned RTL module inventory bound to the model: every declared
    module with its span, plus the SHA-256 of every scanned HDL file, so a
    module added or removed under rtl_roots turns the publication stale."""
    definitions = sources.project_module_inventory(repo_root, project.rtl_roots)
    files: list[str] = []
    for root in project.rtl_roots:
        for path in sorted((repo_root / root).rglob("*")):
            if path.suffix in (".sv", ".v") and path.is_file():
                files.append(path.relative_to(repo_root).as_posix())
    return {
        "modules": [{"name": d.name, "source": d.path, "line": d.line, "end_line": d.end_line} for d in definitions],
        "files": [{"path": path, "sha256": sources.sha256_of(repo_root / path)} for path in files],
    }


def tool_inputs(project: Project, repo_root: Path) -> dict[str, Path]:
    """Checked-in non-HDL inputs that shape the published output, as
    recorded (repository-relative) path -> actual file. Viewer assets are
    read from the tool's own directory so the check follows the tool that
    runs, not a copy under the repository root."""
    inputs = {f"tools/rtl_diagram/viewer/{path.name}": path for path in sorted(VIEWER_DIR.iterdir()) if path.is_file()}
    for candidate in (COMMON_SUMMARIES, f"{project.wiki_dir}/{SUMMARIES_FILE}"):
        if (repo_root / candidate).is_file():
            inputs[candidate] = repo_root / candidate
    return inputs


def file_records(paths: list[str] | tuple[str, ...], repo_root: Path, roles: dict[str, str], actual: dict[str, Path] | None = None) -> list[dict[str, Any]]:
    records = []
    for path in paths:
        file_path = (actual or {}).get(path, repo_root / path)
        records.append(
            {
                "path": path,
                "sha256": sources.sha256_of(file_path),
                "lines": len(sources.read_lines(file_path)),
                "role": roles.get(path, "include"),
            }
        )
    return records


def instance_depths(instances: list[dict[str, Any]]) -> list[int]:
    """Depth by parent edges (the top is 0), never by counting path dots,
    so generate scopes do not add levels."""
    depths = [0] * len(instances)
    for inst in instances:
        parent = inst["parent"]
        depths[inst["id"]] = 0 if parent is None else depths[parent] + 1
    return depths


def _source_roles(profile: Profile) -> dict[str, str]:
    roles = {path: "design" for path in profile.sources}
    roles.update({path: "opaque-stub" for path in profile.stub_sources})
    return roles


def build_profile_model(
    config: DiagramConfig,
    project: Project,
    profile: Profile,
    elaboration: Elaboration,
    repo_root: Path,
    curated: dict[str, str],
) -> dict[str, Any]:
    stub_paths = set(profile.stub_sources)
    scanned: dict[str, list[sources.Definition]] = {}
    lines_cache: dict[str, list[str]] = {}

    def definitions(path: str) -> list[sources.Definition]:
        if path not in scanned:
            scanned[path] = sources.scan_definitions(repo_root / path, path)
        return scanned[path]

    def lines(path: str) -> list[str]:
        if path not in lines_cache:
            lines_cache[path] = sources.read_lines(repo_root / path)
        return lines_cache[path]

    def resolve_file(file_id: str, what: str) -> str:
        path = elaboration.files.get(file_id, "")
        if path not in profile.all_sources:
            raise sources.SourceError(f"{what} resolved to a file outside the profile sources: {path!r}")
        return path

    instance_counts: dict[str, int] = {}
    for instance in elaboration.instances:
        instance_counts[instance.module] = instance_counts.get(instance.module, 0) + 1

    modules: dict[str, Any] = {}
    for name in sorted(elaboration.modules):
        module = elaboration.modules[name]
        if name not in instance_counts:
            # Present in the AST but never instantiated below the top: Verilator
            # keeps only reachable clones, so this is unexpected; report it.
            raise sources.SourceError(f"module '{name}' survived elaboration without an instance")
        path = resolve_file(module.file_id, f"module {name}")
        definition = sources.definition_at(definitions(path), module.orig_name, module.line)
        if definition is None:
            raise sources.SourceError(f"cannot locate the definition span of {module.orig_name} at {path}:{module.line}")
        header = sources.header_summary(lines(path), definition)
        tldr_source = "none"
        tldr = ""
        if module.orig_name in curated:
            tldr, tldr_source = curated[module.orig_name], "curated"
        elif header:
            tldr, tldr_source = header, "source-header"
        category = category_for(path, project.name, stub_paths)
        if category == "vendor-opaque":
            tldr = (
                "Opaque vendor boundary: only the stub's parameter and port names were "
                "elaborated; the megafunction internals are not part of this diagram."
            )
            tldr_source = "opaque-boundary"
        modules[name] = {
            "orig_name": module.orig_name,
            "specialization": _specialization(name, module.orig_name),
            "source": path,
            "line": definition.line,
            "end_line": definition.end_line,
            "loc": definition.loc,
            "category": category,
            "opaque": category == "vendor-opaque",
            "instance_count": instance_counts[name],
            "tldr": tldr,
            "tldr_source": tldr_source,
        }

    opaque_boundaries: dict[str, int] = {}
    for opaque in profile.opaque_modules:
        count = sum(m["instance_count"] for m in modules.values() if m["orig_name"] == opaque)
        if count == 0:
            raise sources.SourceError(
                f"profile '{profile.name}' declares opaque module '{opaque}' but no instance of it was elaborated; "
                "the vendor boundary would be advertised without appearing in the diagram (check the source list "
                "and defines, or remove the declaration)"
            )
        opaque_boundaries[opaque] = count

    packages = []
    for name in sorted(elaboration.packages):
        package = elaboration.packages[name]
        path = resolve_file(package.file_id, f"package {name}")
        definition = sources.definition_at(definitions(path), package.orig_name, package.line)
        if definition is None:
            raise sources.SourceError(f"cannot locate the definition span of package {name} at {path}:{package.line}")
        packages.append(
            {
                "name": name,
                "source": path,
                "line": definition.line,
                "end_line": definition.end_line,
                "loc": definition.loc,
                "category": category_for(path, project.name, stub_paths),
                "tldr": curated.get(name) or sources.header_summary(lines(path), definition),
            }
        )

    instances = []
    for index, instance in enumerate(elaboration.instances):
        instances.append(
            {
                "id": index,
                "path": instance.path,
                "name": instance.name,
                "module": instance.module,
                "parent": instance.parent,
                "children": list(instance.children),
                "gen_scope": instance.gen_scope,
                "source": resolve_file(instance.file_id, f"instance {instance.path}") if index else modules[instance.module]["source"],
                "line": instance.line,
                "nets": list(instance.nets),
            }
        )
    depths = instance_depths(instances)
    for inst, depth in zip(instances, depths):
        inst["depth"] = depth

    # Definition identity is (module name, normalized source path): two
    # backends sharing one module name in different files are two definitions,
    # and only the elaborated file counts as reached.
    reached = {(m["orig_name"], m["source"]) for m in modules.values()}
    inventory = sources.project_module_inventory(repo_root, project.rtl_roots)
    unreached = [
        {"name": d.name, "source": d.path, "line": d.line, "end_line": d.end_line, "loc": d.loc}
        for d in inventory
        if (d.name, d.path) not in reached
    ]

    identity = profile_identity(profile)
    unreviewed = sorted(m["orig_name"] for m in modules.values() if m["tldr_source"] in ("none", "source-header"))
    return {
        "name": profile.name,
        "kind": profile.kind,
        "summary": profile.summary,
        "top": profile.top,
        "source_origin": profile.source_origin,
        "defines": list(profile.defines),
        "opaque_modules": list(profile.opaque_modules),
        "opaque_boundaries": opaque_boundaries,
        "identity": identity,
        "identity_sha256": canonical_hash(identity),
        "verilator": {
            "version": elaboration.verilator_version,
            "command": list(elaboration.command),
            "warnings": elaboration.warnings,
            "warning_lines": list(elaboration.warning_lines),
            "diagnostics": list(elaboration.diagnostics),
            "policy": WARNING_POLICY,
        },
        "sources": file_records(elaboration.input_files, repo_root, _source_roles(profile)),
        "closure": {"origin": "verilator-file-map", "complete": True, "unresolved_includes": []},
        "modules": modules,
        "packages": packages,
        "instances": instances,
        "unreached_modules": unreached,
        "stats": {
            "instances": len(instances),
            "modules": len(modules),
            "packages": len(packages),
            "max_depth": max(depths) if depths else 0,
            "unreached_modules": len(unreached),
            "modules_without_curated_summary": unreviewed,
        },
    }


def build_blocked_profile_model(
    project: Project,
    profile: Profile,
    repo_root: Path,
    verilator_version: str,
    command: tuple[str, ...],
    error_excerpt: str,
    warning_lines: tuple[str, ...] = (),
    diagnostics: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Record a documented profile whose elaboration the installed Verilator
    rejects. Nothing is drawn or fabricated; the failure is published as is."""
    inventory = sources.project_module_inventory(repo_root, project.rtl_roots)
    unreached = [
        {"name": d.name, "source": d.path, "line": d.line, "end_line": d.end_line, "loc": d.loc}
        for d in inventory
    ]
    identity = profile_identity(profile)
    includes, unresolved = sources.lexical_includes(repo_root, profile.all_sources)
    return {
        "name": profile.name,
        "kind": profile.kind,
        "summary": profile.summary,
        "top": profile.top,
        "source_origin": profile.source_origin,
        "defines": list(profile.defines),
        "opaque_modules": list(profile.opaque_modules),
        "identity": identity,
        "identity_sha256": canonical_hash(identity),
        "blocked": {"reason": profile.blocked, "error_excerpt": error_excerpt},
        "verilator": {
            "version": verilator_version,
            "command": list(command),
            "warnings": sum(1 for line in warning_lines if line.startswith("%Warning")),
            "warning_lines": list(warning_lines),
            "diagnostics": list(diagnostics),
            "policy": WARNING_POLICY,
        },
        "sources": file_records(tuple(profile.all_sources) + tuple(includes), repo_root, _source_roles(profile)),
        "closure": {
            "origin": "lexical-include-scan",
            "complete": False,
            "note": (
                "Verilator did not elaborate this profile, so its file map is unavailable. Included headers "
                "were found by a lexical scan that ignores preprocessor conditions; the closure is a best-effort "
                "superset and is not claimed complete."
            ),
            "unresolved_includes": unresolved,
        },
        "modules": {},
        "packages": [],
        "instances": [],
        "unreached_modules": unreached,
        "stats": {
            "instances": 0,
            "modules": 0,
            "packages": 0,
            "max_depth": 0,
            "unreached_modules": len(unreached),
            "modules_without_curated_summary": [],
        },
        "layout": {"width": 0, "height": 0, "nodes": {}, "order": {}, "sibling_links": [], "rows": {}},
    }


def build_project_model(
    config: DiagramConfig,
    project: Project,
    profile_models: list[dict[str, Any]],
    repository_head: str,
    repo_root: Path,
) -> dict[str, Any]:
    """Assemble the per-project model and the cross-profile accounting."""
    # Cross-profile accounting by definition identity (name, source), so an
    # unselected backend file is listed as never reached even when another
    # file with the same module name was elaborated.
    reached_any: set[tuple[str, str]] = set()
    for model in profile_models:
        reached_any.update((module["orig_name"], module["source"]) for module in model["modules"].values())
    unreached_all: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int]] = set()
    elaborated = [model for model in profile_models if "blocked" not in model]
    for model in elaborated or profile_models[:1]:
        for entry in model["unreached_modules"]:
            key = (entry["name"], entry["source"], entry["line"])
            if key in seen or (entry["name"], entry["source"]) in reached_any:
                continue
            seen.add(key)
            unreached_all.append(entry)
    expected = sorted(profile.name for profile in project.profiles)
    published = sorted(model["name"] for model in profile_models)
    render = render_identity(config, project)
    inventory = inventory_record(project, repo_root)
    return {
        "schema_version": MODEL_SCHEMA,
        "project": project.name,
        "repository_head": repository_head,
        "config_path": config.path,
        "complete": expected == published,
        "configured_profiles": expected,
        "render_identity": render,
        "render_identity_sha256": canonical_hash(render),
        "inventory": inventory,
        "inventory_sha256": canonical_hash(inventory),
        "tool_inputs": file_records(list(tool_inputs(project, repo_root)), repo_root, {}, tool_inputs(project, repo_root)),
        "loc_metric": {"name": config.loc_metric, "definition": LOC_METRIC_TEXT},
        "area_scaling": {
            "min_area_px2": config.area_scaling.min_area_px2,
            "max_area_px2": config.area_scaling.max_area_px2,
            "loc_scale": config.area_scaling.loc_scale,
            "aspect_ratio": config.area_scaling.aspect_ratio,
            "definition": (
                "area = min + (max - min) * (1 - exp(-loc / loc_scale)); "
                "width = sqrt(area * aspect_ratio), height = area / width. "
                "Monotonic in LOC and bounded on both ends."
            ),
        },
        "sibling_link_max_fanout": config.sibling_link_max_fanout,
        "rtl_roots": list(project.rtl_roots),
        "profiles": profile_models,
        "cross_profile": {
            "reached_in_some_profile": [{"name": name, "source": source} for name, source in sorted(reached_any)],
            "unreached_in_every_profile": unreached_all,
        },
    }


def staleness(model: dict[str, Any], config: DiagramConfig, project: Project, repo_root: Path) -> list[str]:
    """Every reason a model no longer matches the repository; empty means fresh.

    Compares the model schema, the configured profile set and each profile's
    identity (top, kind, defines, ordered sources, source owner, opaque list,
    blocked reason, summary), the global render identity (LOC metric, area
    scaling, sibling fanout, rtl_roots, wiki_dir), the scanned RTL inventory
    (declared modules and hashes of every HDL file under rtl_roots), the
    SHA-256 of every recorded input file (sources, opaque stubs and included
    headers) and of every tool input (viewer assets and summaries files),
    and the completeness flag.
    """
    reasons: list[str] = []
    if model.get("schema_version") != MODEL_SCHEMA:
        reasons.append(f"model schema {model.get('schema_version')} differs from tool schema {MODEL_SCHEMA}; regenerate")
        return reasons
    if model.get("render_identity_sha256") != canonical_hash(render_identity(config, project)):
        reasons.append("render identity (LOC metric, area scaling, sibling fanout, rtl_roots or wiki_dir) changed in configuration")
    current_inventory = inventory_record(project, repo_root)
    if model.get("inventory_sha256") != canonical_hash(current_inventory):
        recorded_modules = {(m["name"], m["source"]) for m in model.get("inventory", {}).get("modules", [])}
        current_modules = {(m["name"], m["source"]) for m in current_inventory["modules"]}
        added = sorted(name for name, _ in current_modules - recorded_modules)
        removed = sorted(name for name, _ in recorded_modules - current_modules)
        detail = f" (added {added}, removed {removed})" if added or removed else " (HDL file content under rtl_roots changed)"
        reasons.append("scanned RTL inventory under rtl_roots changed" + detail)
    expected = {profile.name: profile for profile in project.profiles}
    published = {profile["name"]: profile for profile in model.get("profiles", [])}
    if set(expected) != set(published) or not model.get("complete", False):
        reasons.append(f"profiles differ: config {sorted(expected)} vs published {sorted(published)}")
    for name, recorded in published.items():
        if name in expected and recorded.get("identity_sha256") != canonical_hash(profile_identity(expected[name])):
            reasons.append(f"{name}: profile identity (top/kind/defines/sources/owner/opaque/blocked) changed in configuration")
        for source in recorded.get("sources", []):
            path = repo_root / source["path"]
            if not path.is_file():
                reasons.append(f"{name}: missing input {source['path']}")
                continue
            digest = sources.sha256_of(path)
            if digest != source["sha256"]:
                reasons.append(f"{name}: {source['path']} changed (recorded {source['sha256'][:12]}, now {digest[:12]})")
    recorded_tools = {entry["path"]: entry["sha256"] for entry in model.get("tool_inputs", [])}
    current_tools = tool_inputs(project, repo_root)
    if set(recorded_tools) != set(current_tools):
        reasons.append(f"tool inputs differ: recorded {sorted(recorded_tools)} vs current {sorted(current_tools)}")
    for path, digest in recorded_tools.items():
        actual = current_tools.get(path)
        if actual is not None and sources.sha256_of(actual) != digest:
            reasons.append(f"tool input {path} changed since publication")
    return reasons
