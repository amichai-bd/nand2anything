"""Profile configuration for the RTL instance diagram generator.

The shared ``cfg/rtl_diagram.json`` names, per project, the elaboration
profiles that the diagram documents. A profile never lists RTL sources
itself: it points at the owning fact (a Verilator registry target, a JSON
board configuration list, or a Quartus ``.qsf`` file list) so the diagram
cannot drift from the build and synthesis inputs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any

PROJECT_NAME_RE = re.compile(r"^[a-z][a-z0-9]*$")
PROFILE_NAME_RE = re.compile(r"^[a-z][a-z0-9-]*$")
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
DEFINE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(=[A-Za-z0-9_'\"]*)?$")
QSF_FILE_RE = re.compile(
    r"^\s*set_global_assignment\s+-name\s+(?:SYSTEM)?VERILOG_FILE\s+(\S+)\s*$"
)
QSF_MACRO_RE = re.compile(r'^\s*set_global_assignment\s+-name\s+VERILOG_MACRO\s+"?([^"\s]+)"?\s*$')
SOURCE_SUFFIXES = (".sv", ".v")
SUPPORTED_SCHEMA = 1
KINDS = ("simulation", "synthesis")
STUB_FILES = {
    "altpll": "tools/rtl_diagram/stubs/altpll_opaque.sv",
    "altsyncram": "tools/rtl_diagram/stubs/altsyncram_opaque.sv",
    "sld_virtual_jtag": "tools/rtl_diagram/stubs/sld_virtual_jtag_opaque.sv",
}


class DiagramConfigError(Exception):
    """An actionable configuration error."""


@dataclass(frozen=True)
class AreaScaling:
    min_area_px2: int
    max_area_px2: int
    loc_scale: int
    aspect_ratio: float


@dataclass(frozen=True)
class Profile:
    project: str
    name: str
    kind: str
    summary: str
    top: str
    sources: tuple[str, ...]
    source_origin: str
    defines: tuple[str, ...] = ()
    opaque_modules: tuple[str, ...] = ()
    timeout_seconds: int = 30
    blocked: str = ""

    @property
    def stub_sources(self) -> tuple[str, ...]:
        return tuple(STUB_FILES[name] for name in self.opaque_modules)

    @property
    def all_sources(self) -> tuple[str, ...]:
        return self.sources + self.stub_sources


@dataclass(frozen=True)
class Project:
    name: str
    rtl_roots: tuple[str, ...]
    wiki_dir: str
    profiles: tuple[Profile, ...]


@dataclass(frozen=True)
class DiagramConfig:
    path: str
    loc_metric: str
    area_scaling: AreaScaling
    sibling_link_max_fanout: int
    projects: tuple[Project, ...]

    def project(self, name: str) -> Project:
        for project in self.projects:
            if project.name == name:
                return project
        names = ", ".join(project.name for project in self.projects)
        raise DiagramConfigError(f"unknown project '{name}'; known projects: {names}")


def _require(mapping: Any, key: str, context: str) -> Any:
    if not isinstance(mapping, dict) or key not in mapping:
        raise DiagramConfigError(f"{context} is missing required field '{key}'")
    return mapping[key]


def _positive_int(value: Any, context: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise DiagramConfigError(f"{context} must be a positive integer")
    return value


def _repo_relative(path: str, repo_root: Path, context: str, must_exist: bool = True) -> str:
    if not isinstance(path, str) or not path or path.startswith("/") or ".." in Path(path).parts:
        raise DiagramConfigError(f"{context} must be a repository-relative path without '..': {path!r}")
    if must_exist and not (repo_root / path).is_file():
        raise DiagramConfigError(f"{context} does not exist: {path}")
    return path


def _load_json(path: Path, context: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise DiagramConfigError(f"{context} not found: {path}") from error
    except json.JSONDecodeError as error:
        raise DiagramConfigError(f"{context} is not valid JSON: {path}: {error}") from error


def _registry_sources(spec: dict[str, Any], repo_root: Path, context: str) -> tuple[tuple[str, ...], str, tuple[str, ...]]:
    registry = _repo_relative(_require(spec, "registry", context), repo_root, f"{context} registry")
    target_name = _require(spec, "target", context)
    data = _load_json(repo_root / registry, f"{context} registry")
    targets = data.get("targets") if isinstance(data, dict) else None
    if not isinstance(targets, dict) or target_name not in targets:
        raise DiagramConfigError(f"{context} target '{target_name}' is not defined in {registry}")
    target = targets[target_name]
    sources = target.get("sources")
    if not isinstance(sources, list) or not sources:
        raise DiagramConfigError(f"{context} target '{target_name}' has no sources")
    defines = tuple(target.get("defines") or ())
    return tuple(sources), f"{registry}#targets.{target_name}", defines


def _qsf_macros(qsf_path: str, repo_root: Path) -> tuple[str, ...]:
    """`VERILOG_MACRO` assignments of a Quartus settings file, in order. A
    hand-maintained QSF carries the flow's macros here; a settings fragment
    sourced by a generated QSF may carry none, in which case the profile must
    declare the generator's macros explicitly (tests compare the two)."""
    macros: list[str] = []
    for line in (repo_root / qsf_path).read_text(encoding="utf-8").splitlines():
        match = QSF_MACRO_RE.match(line)
        if match and match.group(1) not in macros:
            macros.append(match.group(1))
    return tuple(macros)


def _json_list_sources(spec: dict[str, Any], repo_root: Path, context: str) -> tuple[tuple[str, ...], str, tuple[str, ...]]:
    """Sources from a JSON list; when the same file names Quartus `settings`,
    its VERILOG_MACRO defines are imported as the owner's defines."""
    path = _repo_relative(_require(spec, "json", context), repo_root, f"{context} json")
    key = _require(spec, "key", context)
    data = _load_json(repo_root / path, f"{context} json")
    sources = data.get(key) if isinstance(data, dict) else None
    if not isinstance(sources, list) or not sources:
        raise DiagramConfigError(f"{context} key '{key}' in {path} is not a non-empty list")
    defines: tuple[str, ...] = ()
    settings = data.get("settings") if isinstance(data, dict) else None
    if isinstance(settings, str) and settings.endswith(".qsf"):
        defines = _qsf_macros(_repo_relative(settings, repo_root, f"{context} settings"), repo_root)
    return tuple(sources), f"{path}#{key}", defines


def _qsf_sources(spec: dict[str, Any], repo_root: Path, context: str) -> tuple[tuple[str, ...], str, tuple[str, ...]]:
    path = _repo_relative(_require(spec, "qsf", context), repo_root, f"{context} qsf")
    base = (repo_root / path).parent
    sources: list[str] = []
    for line in (repo_root / path).read_text(encoding="utf-8").splitlines():
        match = QSF_FILE_RE.match(line)
        if match:
            resolved = (base / match.group(1)).resolve()
            try:
                sources.append(resolved.relative_to(repo_root.resolve()).as_posix())
            except ValueError as error:
                raise DiagramConfigError(f"{context} qsf source escapes the repository: {match.group(1)}") from error
    if not sources:
        raise DiagramConfigError(f"{context} qsf {path} lists no Verilog or SystemVerilog files")
    return tuple(sources), f"{path}#*_FILE", _qsf_macros(path, repo_root)


def _load_profile(project: str, name: str, raw: Any, repo_root: Path) -> Profile:
    context = f"profile '{project}/{name}'"
    if not PROFILE_NAME_RE.match(name):
        raise DiagramConfigError(f"{context} has an invalid name")
    if not isinstance(raw, dict):
        raise DiagramConfigError(f"{context} must be an object")
    allowed = {"kind", "summary", "sources", "top", "defines", "opaque_modules", "timeout_seconds", "blocked"}
    unknown = set(raw) - allowed
    if unknown:
        raise DiagramConfigError(f"{context} has unknown fields: {sorted(unknown)}")
    kind = _require(raw, "kind", context)
    if kind not in KINDS:
        raise DiagramConfigError(f"{context} kind must be one of {KINDS}")
    summary = _require(raw, "summary", context)
    if not isinstance(summary, str) or not summary.strip():
        raise DiagramConfigError(f"{context} summary must be a non-empty string")
    top = _require(raw, "top", context)
    if not isinstance(top, str) or not IDENT_RE.match(top):
        raise DiagramConfigError(f"{context} top must be an HDL identifier")
    spec = _require(raw, "sources", context)
    if not isinstance(spec, dict):
        raise DiagramConfigError(f"{context} sources must be an object")
    target_defines: tuple[str, ...] = ()
    if "registry" in spec:
        sources, origin, target_defines = _registry_sources(spec, repo_root, context)
    elif "json" in spec:
        sources, origin, target_defines = _json_list_sources(spec, repo_root, context)
    elif "qsf" in spec:
        sources, origin, target_defines = _qsf_sources(spec, repo_root, context)
    else:
        raise DiagramConfigError(f"{context} sources must name a 'registry', 'json', or 'qsf' owner")
    checked: list[str] = []
    for source in sources:
        source = _repo_relative(source, repo_root, f"{context} source")
        if not source.endswith(SOURCE_SUFFIXES):
            raise DiagramConfigError(f"{context} source is not an HDL file: {source}")
        if source in checked:
            raise DiagramConfigError(f"{context} repeats source {source}")
        checked.append(source)
    defines = list(target_defines)
    for define in raw.get("defines", ()):
        if not isinstance(define, str) or not DEFINE_RE.match(define):
            raise DiagramConfigError(f"{context} define is not a macro identifier: {define!r}")
        if define not in defines:
            defines.append(define)
    opaque = tuple(raw.get("opaque_modules", ()))
    for module in opaque:
        if module not in STUB_FILES:
            raise DiagramConfigError(
                f"{context} opaque module '{module}' has no reviewed stub; known: {sorted(STUB_FILES)}"
            )
        _repo_relative(STUB_FILES[module], repo_root, f"{context} opaque stub")
    timeout = _positive_int(raw.get("timeout_seconds", 30), f"{context} timeout_seconds")
    blocked = raw.get("blocked", "")
    if not isinstance(blocked, str):
        raise DiagramConfigError(f"{context} blocked must be a string reason")
    return Profile(
        project=project,
        name=name,
        kind=kind,
        summary=summary.strip(),
        top=top,
        sources=tuple(checked),
        source_origin=origin,
        defines=tuple(defines),
        opaque_modules=opaque,
        timeout_seconds=timeout,
        blocked=blocked.strip(),
    )


def _load_project(name: str, raw: Any, repo_root: Path) -> Project:
    context = f"project '{name}'"
    if not PROJECT_NAME_RE.match(name):
        raise DiagramConfigError(f"{context} has an invalid name")
    if not isinstance(raw, dict):
        raise DiagramConfigError(f"{context} must be an object")
    unknown = set(raw) - {"rtl_roots", "wiki_dir", "profiles"}
    if unknown:
        raise DiagramConfigError(f"{context} has unknown fields: {sorted(unknown)}")
    roots = _require(raw, "rtl_roots", context)
    if not isinstance(roots, list) or not roots:
        raise DiagramConfigError(f"{context} rtl_roots must be a non-empty list")
    for root in roots:
        _repo_relative(root, repo_root, f"{context} rtl root", must_exist=False)
        if not (repo_root / root).is_dir():
            raise DiagramConfigError(f"{context} rtl root is not a directory: {root}")
    wiki_dir = _repo_relative(_require(raw, "wiki_dir", context), repo_root, f"{context} wiki_dir", must_exist=False)
    profiles_raw = _require(raw, "profiles", context)
    if not isinstance(profiles_raw, dict) or not profiles_raw:
        raise DiagramConfigError(f"{context} profiles must be a non-empty object")
    profiles = tuple(_load_profile(name, key, value, repo_root) for key, value in profiles_raw.items())
    return Project(name=name, rtl_roots=tuple(roots), wiki_dir=wiki_dir, profiles=profiles)


def load_config(path: Path, repo_root: Path) -> DiagramConfig:
    """Load and validate the diagram configuration before any elaboration."""
    data = _load_json(path, "diagram configuration")
    if not isinstance(data, dict):
        raise DiagramConfigError("diagram configuration root must be an object")
    if data.get("schema_version") != SUPPORTED_SCHEMA:
        raise DiagramConfigError(f"diagram configuration schema_version must be {SUPPORTED_SCHEMA}")
    unknown = set(data) - {"schema_version", "loc_metric", "area_scaling", "sibling_link_max_fanout", "projects"}
    if unknown:
        raise DiagramConfigError(f"diagram configuration has unknown fields: {sorted(unknown)}")
    if data.get("loc_metric") != "definition-span":
        raise DiagramConfigError("loc_metric must be 'definition-span'")
    scaling_raw = _require(data, "area_scaling", "diagram configuration")
    scaling = AreaScaling(
        min_area_px2=_positive_int(_require(scaling_raw, "min_area_px2", "area_scaling"), "min_area_px2"),
        max_area_px2=_positive_int(_require(scaling_raw, "max_area_px2", "area_scaling"), "max_area_px2"),
        loc_scale=_positive_int(_require(scaling_raw, "loc_scale", "area_scaling"), "loc_scale"),
        aspect_ratio=float(_require(scaling_raw, "aspect_ratio", "area_scaling")),
    )
    if scaling.max_area_px2 <= scaling.min_area_px2 or scaling.aspect_ratio <= 0:
        raise DiagramConfigError("area_scaling must have max_area_px2 > min_area_px2 and a positive aspect_ratio")
    fanout = _positive_int(_require(data, "sibling_link_max_fanout", "diagram configuration"), "sibling_link_max_fanout")
    projects_raw = _require(data, "projects", "diagram configuration")
    if not isinstance(projects_raw, dict) or not projects_raw:
        raise DiagramConfigError("projects must be a non-empty object")
    projects = tuple(_load_project(name, raw, repo_root) for name, raw in projects_raw.items())
    try:
        rel = path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        rel = path.name
    return DiagramConfig(
        path=rel,
        loc_metric=data["loc_metric"],
        area_scaling=scaling,
        sibling_link_max_fanout=fanout,
        projects=projects,
    )
