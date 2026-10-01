"""Run Verilator's front end and turn its JSON AST into an instance model.

Only ``--json-only`` is used: Verilator parses, links, resolves parameters,
unrolls generate constructs, and removes unreferenced module clones, then
dumps the remaining AST without inlining, scoping, or C++ generation. The
``CELL`` nodes that survive inside each ``MODULE`` are the elaborated
instances; ``GENBLOCK`` names give generate scopes. No source text is
interpreted to discover hierarchy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import subprocess
from typing import Any

from diagram_config import Profile

CELL_RANGE_CONST_RE = re.compile(r"^(-?\d+)'s?[hdb]([0-9a-fA-F_]+)$")
IGNORED_MODULE_NAMES = {"@CONST-POOL@"}
MAX_INSTANCES = 20000


WARNING_POLICY = (
    "-Wno-fatal keeps the front end running for metadata extraction only. Every "
    "%Warning line is retained verbatim below and any other diagnostic is flagged; "
    "this record is not lint, timing or physical approval, which the shared builder owns."
)
MAX_DIAGNOSTIC_LINES = 400


class ElaborationError(Exception):
    """Verilator failed or produced metadata the tool cannot trust."""

    def __init__(self, message: str, warning_lines: tuple[str, ...] = (), diagnostics: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.warning_lines = warning_lines
        self.diagnostics = diagnostics


def classify_output(text: str) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Split Verilator output into exact warning lines, error lines and any
    other `%` diagnostic the tool does not recognize (flagged, never dropped).
    Continuation lines (indented `:` notes) stay attached to their diagnostic."""
    warnings: list[str] = []
    errors: list[str] = []
    other: list[str] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("%Warning"):
            current = warnings
        elif line.startswith("%Error"):
            current = errors
        elif line.startswith("%"):
            current = other
        elif line.startswith("- V") or not line.strip():
            current = None
            continue
        elif current is None:
            current = other
        current.append(line)
    clip = lambda items: tuple(items[:MAX_DIAGNOSTIC_LINES]) + ((f"... {len(items) - MAX_DIAGNOSTIC_LINES} more lines in verilator.log",) if len(items) > MAX_DIAGNOSTIC_LINES else ())
    return clip(warnings), clip(errors), clip(other)


@dataclass(frozen=True)
class ElabModule:
    name: str
    orig_name: str
    kind: str
    file_id: str
    line: int
    recursive: bool = False


@dataclass
class ElabInstance:
    path: str
    name: str
    module: str
    parent: int | None
    gen_scope: str
    file_id: str
    line: int
    nets: tuple[str, ...]
    children: list[int] = field(default_factory=list)


@dataclass
class Elaboration:
    top: str
    modules: dict[str, ElabModule]
    packages: dict[str, ElabModule]
    instances: list[ElabInstance]
    files: dict[str, str]
    verilator_version: str
    command: tuple[str, ...]
    warning_lines: tuple[str, ...]
    diagnostics: tuple[str, ...]
    input_files: tuple[str, ...] = ()
    """Every repository file Verilator read (sources and included headers),
    from the metadata file map, ordered and de-duplicated."""

    @property
    def warnings(self) -> int:
        return sum(1 for line in self.warning_lines if line.startswith("%Warning"))


def verilator_command(profile: Profile, verilator: str, output_dir: Path, repo_root: Path) -> tuple[str, ...]:
    rel = output_dir.relative_to(repo_root).as_posix()
    return (
        verilator,
        "--json-only",
        "--timing",
        "--assert",
        "-Wno-fatal",
        "--top-module",
        profile.top,
        "--Mdir",
        rel,
        "--json-only-output",
        f"{rel}/{profile.top}.tree.json",
        "--json-only-meta-output",
        f"{rel}/{profile.top}.meta.json",
        *(f"-D{define}" for define in profile.defines),
        *profile.all_sources,
    )


def verilator_version(verilator: str) -> str:
    try:
        result = subprocess.run([verilator, "--version"], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ElaborationError(f"cannot query Verilator version from '{verilator}': {error}") from error
    if result.returncode != 0 or not result.stdout.strip():
        raise ElaborationError(f"'{verilator} --version' failed with status {result.returncode}")
    return result.stdout.strip().splitlines()[0]


def run_verilator(profile: Profile, verilator: str, output_dir: Path, repo_root: Path) -> tuple[Path, Path, tuple[str, ...], int]:
    output_dir.mkdir(parents=True, exist_ok=True)
    command = verilator_command(profile, verilator, output_dir, repo_root)
    try:
        result = subprocess.run(
            list(command),
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=profile.timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ElaborationError(
            f"profile '{profile.project}/{profile.name}' exceeded {profile.timeout_seconds}s in Verilator"
        ) from error
    except OSError as error:
        raise ElaborationError(f"cannot run Verilator '{verilator}': {error}") from error
    output = result.stdout + result.stderr
    (output_dir / "verilator.log").write_text(output, encoding="utf-8")
    warning_lines, error_lines, other = classify_output(output)
    if result.returncode != 0:
        tail = "\n".join(output.splitlines()[-25:])
        raise ElaborationError(
            f"Verilator failed for profile '{profile.project}/{profile.name}' (status {result.returncode}):\n{tail}",
            warning_lines,
            error_lines + other,
        )
    tree = output_dir / f"{profile.top}.tree.json"
    meta = output_dir / f"{profile.top}.meta.json"
    if not tree.is_file() or not meta.is_file():
        raise ElaborationError("Verilator exited successfully but did not write the JSON tree and metadata", warning_lines, other)
    return tree, meta, command, warning_lines, error_lines + other


def _const_int(node: dict[str, Any]) -> int:
    name = node.get("name", "")
    match = CELL_RANGE_CONST_RE.match(name)
    if node.get("type") != "CONST" or not match:
        raise ElaborationError(f"instance array bound is not an integer constant: {name!r}")
    digits = match.group(2).replace("_", "")
    if "'h" in name or "'sh" in name:
        value = int(digits, 16)
    elif "'b" in name or "'sb" in name:
        value = int(digits, 2)
    else:
        value = int(digits, 10)
    width = int(match.group(1))
    if "'s" in name and width > 0 and value >= 1 << (width - 1):
        value -= 1 << width
    return value


def _cell_range(cell: dict[str, Any]) -> list[str]:
    ranges = cell.get("rangep") or []
    if not ranges:
        return [""]
    if len(ranges) != 1:
        raise ElaborationError(f"instance '{cell.get('name')}' has an unsupported multi-dimensional range")
    left = _const_int(ranges[0]["leftp"][0])
    right = _const_int(ranges[0]["rightp"][0])
    step = 1 if right >= left else -1
    return [f"[{index}]" for index in range(left, right + step, step)]


def _iter_varrefs(node: Any) -> list[str]:
    names: list[str] = []
    if isinstance(node, list):
        for child in node:
            names.extend(_iter_varrefs(child))
    elif isinstance(node, dict):
        if node.get("type") == "VARREF" and node.get("name"):
            names.append(node["name"])
        for value in node.values():
            if isinstance(value, list):
                for child in value:
                    names.extend(_iter_varrefs(child))
    return names


def _split_loc(loc: str) -> tuple[str, int]:
    file_id, _, rest = loc.partition(",")
    line = rest.split(":", 1)[0]
    return file_id, int(line) if line.isdigit() else 0


def _collect_cells(node: dict[str, Any], scope: str, out: list[tuple[str, dict[str, Any]]]) -> None:
    for key, value in node.items():
        if not isinstance(value, list):
            continue
        for child in value:
            if not isinstance(child, dict):
                continue
            kind = child.get("type")
            if kind == "CELL":
                out.append((scope, child))
            elif kind == "GENBLOCK":
                name = child.get("name", "")
                child_scope = scope
                if name and not child.get("implied"):
                    child_scope = f"{scope}.{name}" if scope else name
                _collect_cells(child, child_scope, out)
            elif kind in ("BEGIN",):
                _collect_cells(child, scope, out)
            elif kind in ("MODULE", "PACKAGE", "IFACE", "CLASS", "VAR", "ASSIGNW", "ALWAYS", "INITIAL", "FINAL", "CFUNC"):
                continue
            else:
                _collect_cells(child, scope, out)


def parse_elaboration(tree_path: Path, meta_path: Path, top: str) -> tuple[dict[str, ElabModule], dict[str, ElabModule], list[ElabInstance], dict[str, str]]:
    tree = json.loads(tree_path.read_text(encoding="utf-8"))
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    files = {key: value.get("filename", "") for key, value in meta.get("files", {}).items()}
    if tree.get("type") != "NETLIST":
        raise ElaborationError("JSON root is not a Verilator NETLIST")
    modules: dict[str, ElabModule] = {}
    packages: dict[str, ElabModule] = {}
    by_addr: dict[str, dict[str, Any]] = {}
    for node in tree.get("modulesp", []):
        kind = node.get("type")
        name = node.get("name", "")
        if name in IGNORED_MODULE_NAMES:
            continue
        file_id, line = _split_loc(node.get("loc", ",0:0"))
        record = ElabModule(
            name=name,
            orig_name=node.get("origName", name),
            kind=kind.lower(),
            file_id=file_id,
            line=line,
            recursive=bool(node.get("recursive")),
        )
        if kind == "PACKAGE":
            packages[name] = record
        elif kind in ("MODULE", "IFACE"):
            modules[name] = record
            by_addr[node.get("addr", "")] = node
        else:
            raise ElaborationError(f"unsupported design unit type {kind!r} for '{name}'")
    if top not in modules:
        raise ElaborationError(f"top module '{top}' is not present after elaboration")
    top_node = next(node for node in tree["modulesp"] if node.get("name") == top)
    instances: list[ElabInstance] = []

    def expand(module_node: dict[str, Any], parent: int | None, parent_path: str) -> None:
        cells: list[tuple[str, dict[str, Any]]] = []
        _collect_cells(module_node, "", cells)
        for scope, cell in cells:
            mod_name = cell.get("modName", "")
            target = by_addr.get(cell.get("modp", ""))
            if target is None or target.get("name") != mod_name:
                raise ElaborationError(f"instance '{cell.get('name')}' references unknown module '{mod_name}'")
            file_id, line = _split_loc(cell.get("loc", ",0:0"))
            nets = tuple(sorted(set(_iter_varrefs(cell.get("pinsp") or []))))
            for suffix in _cell_range(cell):
                name = f"{cell.get('name')}{suffix}"
                local = f"{scope}.{name}" if scope else name
                path = f"{parent_path}.{local}" if parent_path else local
                if len(instances) >= MAX_INSTANCES:
                    raise ElaborationError(f"instance count exceeded the bound of {MAX_INSTANCES}")
                index = len(instances)
                instances.append(ElabInstance(path, name, mod_name, parent, scope, file_id, line, nets))
                if parent is not None:
                    instances[parent].children.append(index)
                if cell.get("recursive") or modules[mod_name].recursive:
                    continue
                expand(target, index, path)

    file_id, line = _split_loc(top_node.get("loc", ",0:0"))
    instances.append(ElabInstance(top, top, top, None, "", file_id, line, ()))
    expand(top_node, 0, top)
    return modules, packages, instances, files


def elaborate(profile: Profile, verilator: str, output_dir: Path, repo_root: Path) -> Elaboration:
    version = verilator_version(verilator)
    tree, meta, command, warning_lines, diagnostics = run_verilator(profile, verilator, output_dir, repo_root)
    modules, packages, instances, files = parse_elaboration(tree, meta, profile.top)
    inputs = input_closure(files, profile, repo_root)
    return Elaboration(
        profile.top, modules, packages, instances, files, version, command, warning_lines, diagnostics, inputs
    )


def normalize_input_name(name: str, repo_root: Path) -> str | None:
    """Bind one Verilator file-map name to a repository-relative path.

    Returns None for Verilator pseudo files (`<built-in>`, `<command-line>`,
    `<verilated_std>` ...). Every other name, whether relative with `./`
    segments or absolute under the repository, must resolve to an existing
    file inside the repository; otherwise an ElaborationError names it so a
    header the tool cannot hash never disappears silently from the closure.
    """
    if not name or name.startswith("<"):
        return None
    candidate = Path(name)
    resolved = (candidate if candidate.is_absolute() else repo_root / candidate).resolve()
    root = repo_root.resolve()
    try:
        relative = resolved.relative_to(root).as_posix()
    except ValueError as error:
        raise ElaborationError(f"Verilator read a file outside the repository: {name!r}") from error
    if not resolved.is_file():
        raise ElaborationError(f"Verilator file map names a file that does not exist: {name!r}")
    return relative


def input_closure(files: dict[str, str], profile: Profile, repo_root: Path) -> tuple[str, ...]:
    """Repository-relative paths of every file Verilator read for this profile.

    The metadata file map lists command-line sources and every `include
    target as Verilator resolved them. Each name is normalized and verified
    by normalize_input_name; the profile's own sources are always present so
    a missing map entry cannot hide a file.
    """
    closure: list[str] = list(profile.all_sources)
    for name in files.values():
        relative = normalize_input_name(name, repo_root)
        if relative is not None and relative not in closure:
            closure.append(relative)
    return tuple(closure)
