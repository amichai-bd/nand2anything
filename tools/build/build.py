#!/usr/bin/env python3
"""Minimal deterministic Verilator build entry point."""

from __future__ import annotations

import argparse
import hashlib
from dataclasses import asdict, dataclass, replace
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from typing import Sequence

try:
    from . import run_history as history
except ImportError:
    import run_history as history


TARGET_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
TOP_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
DEFINE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PYTHON_MODULE_RE = re.compile(r"^[A-Za-z_]\w*(\.[A-Za-z_]\w*)*$")
COCOTB_VERSION = "2.1.0"
BASE_TARGET_FIELDS = {
    "kind",
    "description",
    "top",
    "sources",
    "clock_hz",
    "timeout_seconds",
}
OPTIONAL_TARGET_FIELDS = {"defines", "public_depth", "runtime_inputs", "timescale", "regression_action", "native_plusargs",
                          "parameters", "trace_fst"}
# Basenames a runtime input may never take: the cocotb test directory owns
# these artifacts itself.
RESERVED_RUNTIME_INPUT_BASENAMES = {"results.xml", "dump.vcd", "runtime_inputs.json"}
RUNTIME_INPUTS_MANIFEST = "runtime_inputs.json"
COCOTB_TARGET_FIELDS = {
    "test_module",
    "testcase",
    "default_seed",
    "max_cycles",
}


class BuildError(Exception):
    """An actionable user or configuration error."""


def parse_timescale(value: object) -> tuple[str, str]:
    """Validate an HDL default time unit/precision without floating-point math."""
    if not isinstance(value, str) or not re.fullmatch(
        r"(1|10|100)(s|ms|us|ns|ps|fs)/(1|10|100)(s|ms|us|ns|ps|fs)", value
    ):
        raise BuildError("timescale must be unit/precision, e.g. 1ns/1ps")
    unit, precision = value.split("/")
    units = {"s": 10**15, "ms": 10**12, "us": 10**9,
             "ns": 10**6, "ps": 10**3, "fs": 1}
    def femtoseconds(part: str) -> int:
        match = re.fullmatch(r"(\d+)([a-z]+)", part)
        return int(match[1]) * units[match[2]]
    if femtoseconds(precision) > femtoseconds(unit):
        raise BuildError("timescale precision must not be coarser than its unit")
    return unit, precision


@dataclass(frozen=True)
class Target:
    name: str
    kind: str
    description: str
    top: str
    sources: tuple[str, ...]
    clock_hz: int
    timeout_seconds: int
    defines: tuple[str, ...]
    test_module: str | None = None
    testcase: str | None = None
    default_seed: int | None = None
    max_cycles: int | None = None
    public_depth: int | None = None
    runtime_inputs: tuple[str, ...] = ()
    timescale: str | None = None
    regression_action: str = "test"
    native_plusargs: tuple[str, ...] = ()
    parameters: tuple[tuple[str, int], ...] = ()
    trace_fst: bool = False


@dataclass(frozen=True)
class BuildPlan:
    target: Target
    action: str
    output_dir: Path
    object_dir: Path
    binary_path: Path
    commands: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class CocotbPlan:
    target: Target
    action: str
    seed: int
    waves: bool
    output_dir: Path
    build_dir: Path
    test_dir: Path
    binary_path: Path
    results_path: Path
    build_log: Path
    test_log: Path
    wave_path: Path
    command: tuple[str, ...]
    # (repository-relative source, staged destination) pairs and the manifest
    # written beside results.xml; empty when the target declares no inputs.
    runtime_inputs: tuple[tuple[str, Path], ...] = ()
    runtime_manifest: Path | None = None


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _positive_int(value: object, field: str, target_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise BuildError(
            f"target '{target_name}' field '{field}' must be a positive integer"
        )
    return value


def _nonnegative_int(value: object, field: str, target_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BuildError(
            f"target '{target_name}' field '{field}' must be a non-negative integer"
        )
    return value


def _load_target(name: object, raw: object, repo_root: Path) -> Target:
    if not isinstance(name, str) or not TARGET_NAME_RE.fullmatch(name):
        raise BuildError(
            f"target name {name!r} must match {TARGET_NAME_RE.pattern!r}"
        )
    if not isinstance(raw, dict):
        raise BuildError(f"target '{name}' must be a JSON object")

    kind = raw.get("kind")
    if kind not in {"native", "cocotb"}:
        raise BuildError(f"target '{name}' field 'kind' must be 'native' or 'cocotb'")
    required_fields = BASE_TARGET_FIELDS | (
        COCOTB_TARGET_FIELDS if kind == "cocotb" else set()
    )
    fields = set(raw)
    missing = sorted(required_fields - fields)
    unknown = sorted(fields - required_fields - OPTIONAL_TARGET_FIELDS)
    if missing:
        raise BuildError(f"target '{name}' is missing fields: {', '.join(missing)}")
    if unknown:
        raise BuildError(f"target '{name}' has unknown fields: {', '.join(unknown)}")

    description = raw["description"]
    if not isinstance(description, str) or not description.strip():
        raise BuildError(f"target '{name}' field 'description' must be non-empty")

    top = raw["top"]
    if not isinstance(top, str) or not TOP_NAME_RE.fullmatch(top):
        raise BuildError(f"target '{name}' field 'top' is not a module identifier")

    raw_sources = raw["sources"]
    if not isinstance(raw_sources, list) or not raw_sources:
        raise BuildError(f"target '{name}' field 'sources' must be a non-empty list")

    sources: list[str] = []
    for source in raw_sources:
        if not isinstance(source, str) or not source:
            raise BuildError(f"target '{name}' contains a non-string source path")
        pure_source = PurePosixPath(source)
        if pure_source.is_absolute() or ".." in pure_source.parts:
            raise BuildError(
                f"target '{name}' source '{source}' must be repository-relative"
            )
        if pure_source.suffix not in {".sv", ".v"}:
            raise BuildError(
                f"target '{name}' source '{source}' must end in .sv or .v"
            )
        resolved_source = (repo_root / source).resolve()
        if (
            not _is_relative_to(resolved_source, repo_root)
            or not resolved_source.is_file()
        ):
            raise BuildError(f"target '{name}' source '{source}' does not exist")
        sources.append(source)

    raw_defines = raw.get("defines", [])
    if not isinstance(raw_defines, list) or any(
        not isinstance(define, str) or not DEFINE_RE.fullmatch(define)
        for define in raw_defines
    ):
        raise BuildError(
            f"target '{name}' field 'defines' must be a list of macro identifiers"
        )
    if len(set(raw_defines)) != len(raw_defines):
        raise BuildError(f"target '{name}' field 'defines' contains duplicates")
    if kind != "native" and raw_defines:
        raise BuildError(f"target '{name}' field 'defines' is native-only")

    test_module = None
    testcase = None
    default_seed = None
    max_cycles = None
    if kind == "cocotb":
        test_module = raw["test_module"]
        if not isinstance(test_module, str) or not PYTHON_MODULE_RE.fullmatch(
            test_module
        ):
            raise BuildError(
                f"target '{name}' field 'test_module' must be a Python module name"
            )
        test_path = repo_root.joinpath(*test_module.split(".")).with_suffix(".py")
        resolved_test_path = test_path.resolve()
        if (
            not _is_relative_to(resolved_test_path, repo_root)
            or not resolved_test_path.is_file()
        ):
            raise BuildError(
                f"target '{name}' test module '{test_module}' does not exist"
            )
        testcase = raw["testcase"]
        if not isinstance(testcase, str) or not TOP_NAME_RE.fullmatch(testcase):
            raise BuildError(
                f"target '{name}' field 'testcase' must be a Python identifier"
            )
        default_seed = _nonnegative_int(raw["default_seed"], "default_seed", name)
        max_cycles = _positive_int(raw["max_cycles"], "max_cycles", name)

    public_depth = raw.get("public_depth")
    if "public_depth" in raw:
        if kind != "cocotb":
            raise BuildError(f"target '{name}' public_depth is cocotb-only")
        _positive_int(public_depth, "public_depth", name)

    runtime_inputs = _load_runtime_inputs(name, kind, raw, repo_root)
    native_plusargs = raw.get('native_plusargs', [])
    if 'native_plusargs' in raw:
        if (kind != 'native' or not isinstance(native_plusargs, list)
                or any(not isinstance(arg, str) or not arg.startswith('+') or len(arg) < 2
                       or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in arg) for arg in native_plusargs)
                or len(set(native_plusargs)) != len(native_plusargs)):
            raise BuildError(f"target '{name}' native_plusargs must be unique native simulator +arguments")
    trace_fst = raw.get('trace_fst', False)
    if 'trace_fst' in raw and (kind != 'native' or trace_fst is not True):
        raise BuildError(f"target '{name}' trace_fst must be true and is native-only")
    regression_action = raw.get("regression_action", "test")
    if regression_action not in ("test", "compile") or (regression_action == "compile" and kind != "native"):
        raise BuildError(f"target '{name}' regression_action must be test, or compile for native targets")
    timescale = raw.get("timescale")
    if "timescale" in raw:
        if kind != "cocotb":
            raise BuildError(f"target '{name}' timescale is cocotb-only")
        parse_timescale(timescale)
    raw_parameters = raw.get("parameters", {})
    if "parameters" in raw:
        if kind != "cocotb":
            raise BuildError(f"target '{name}' parameters is cocotb-only")
        if (not isinstance(raw_parameters, dict) or not raw_parameters
                or any(not DEFINE_RE.fullmatch(key) or type(value) is not int
                       for key, value in raw_parameters.items())):
            raise BuildError(
                f"target '{name}' parameters must map top-level parameter names to integers"
            )

    return Target(
        name=name,
        kind=kind,
        description=description.strip(),
        top=top,
        sources=tuple(sources),
        clock_hz=_positive_int(raw["clock_hz"], "clock_hz", name),
        timeout_seconds=_positive_int(
            raw["timeout_seconds"], "timeout_seconds", name
        ),
        defines=tuple(raw_defines),
        test_module=test_module,
        testcase=testcase,
        default_seed=default_seed,
        max_cycles=max_cycles,
        public_depth=public_depth,
        runtime_inputs=runtime_inputs,
        timescale=timescale,
        regression_action=regression_action,
        native_plusargs=tuple(native_plusargs),
        parameters=tuple(sorted(raw_parameters.items())),
        trace_fst=trace_fst,
    )


def _check_runtime_source(entry: str, repo_root: Path, label: str) -> Path:
    """A runtime input source is a repository-relative regular file with no
    absolute path, `..` or symbolic-link component. Returns the resolved path.
    Used at registry load and again at the staging boundary."""
    pure = PurePosixPath(entry)
    if pure.is_absolute() or ".." in pure.parts or not pure.name:
        raise BuildError(f"{label} '{entry}' must be repository-relative")
    component = repo_root
    for part in pure.parts:
        component /= part
        if component.is_symlink():
            raise BuildError(
                f"{label} '{entry}' contains a symbolic-link component: {component}"
            )
    resolved = (repo_root / entry).resolve()
    if not _is_relative_to(resolved, repo_root) or not resolved.is_file():
        raise BuildError(f"{label} '{entry}' is not a regular repository file")
    return resolved


def _load_runtime_inputs(
    name: str, kind: str, raw: dict, repo_root: Path
) -> tuple[str, ...]:
    """Validate the optional cocotb-only `runtime_inputs` list.

    Each entry is a repository-relative regular file (no absolute path, no
    `..`, no symbolic-link component) that the test action copies
    byte-for-byte into the target's test directory under its basename before
    the simulator starts. Duplicate sources, colliding basenames and reserved
    artifact basenames are rejected at load time. The field is never
    generated or defaulted from elsewhere: absent means no inputs.
    """
    if "runtime_inputs" not in raw:
        return ()
    if kind != "cocotb":
        raise BuildError(f"target '{name}' runtime_inputs is cocotb-only")
    raw_inputs = raw["runtime_inputs"]
    if not isinstance(raw_inputs, list):
        raise BuildError(f"target '{name}' field 'runtime_inputs' must be a list")
    inputs: list[str] = []
    basenames: set[str] = set()
    for entry in raw_inputs:
        if not isinstance(entry, str) or not entry:
            raise BuildError(f"target '{name}' contains a non-string runtime input")
        pure = PurePosixPath(entry)
        _check_runtime_source(entry, repo_root, f"target '{name}' runtime input")
        if entry in inputs:
            raise BuildError(f"target '{name}' runtime input '{entry}' is listed twice")
        if pure.name in RESERVED_RUNTIME_INPUT_BASENAMES:
            raise BuildError(
                f"target '{name}' runtime input '{entry}' uses the reserved "
                f"basename '{pure.name}'"
            )
        if pure.name in basenames:
            raise BuildError(
                f"target '{name}' runtime inputs collide on basename '{pure.name}'"
            )
        basenames.add(pure.name)
        inputs.append(entry)
    return tuple(inputs)


def _read_registry(registry_path: Path, read_source=None) -> dict:
    try:
        raw_registry = json.loads(read_source(registry_path) if read_source else registry_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise BuildError(f"target registry not found: {registry_path}") from error
    except OSError as error:
        raise BuildError(
            f"cannot read target registry {registry_path}: {error}"
        ) from error
    except json.JSONDecodeError as error:
        raise BuildError(
            f"invalid JSON in target registry {registry_path}: "
            f"line {error.lineno}, column {error.colno}: {error.msg}"
        ) from error

    if not isinstance(raw_registry, dict):
        raise BuildError("target registry root must be a JSON object")
    if set(raw_registry) not in (
        {"schema_version", "targets"},
        {"schema_version", "targets", "project_registries"},
    ):
        raise BuildError(
            "target registry requires 'schema_version', 'targets', and optionally "
            "'project_registries'"
        )
    if raw_registry["schema_version"] != 2:
        raise BuildError("target registry 'schema_version' must be 2")
    raw_targets = raw_registry["targets"]
    if not isinstance(raw_targets, dict) or not raw_targets:
        raise BuildError("target registry 'targets' must be a non-empty object")
    if read_source is not None and len(raw_targets) > 2000:
        raise BuildError('bounded registry exceeds 2000 targets')

    return raw_registry


def load_targets(registry_path: Path, repo_root: Path, *, read_source=None) -> dict[str, Target]:
    """Compose one root registry and explicit, non-recursive project registries."""
    raw_registry = _read_registry(registry_path, read_source)
    raw_targets = dict(raw_registry["targets"])
    includes = raw_registry.get("project_registries", [])
    if not isinstance(includes, list):
        raise BuildError("'project_registries' must be a list of repository-relative JSON paths")
    if read_source is not None and len(includes) > 32:
        raise BuildError('bounded composition exceeds 32 project registries')
    seen = set()
    for include in includes:
        if not isinstance(include, str) or not include:
            raise BuildError("project registry path must be a non-empty string")
        path = PurePosixPath(include)
        if path.is_absolute() or ".." in path.parts or path.suffix != ".json":
            raise BuildError(f"project registry '{include}' must be repository-relative JSON")
        resolved = (repo_root / include).resolve()
        if not _is_relative_to(resolved, repo_root):
            raise BuildError(f"project registry '{include}' escapes repository")
        if resolved in seen:
            raise BuildError(f"duplicate project registry: {include}")
        seen.add(resolved)
        project = _read_registry(repo_root / include if read_source else resolved, read_source)
        if "project_registries" in project:
            raise BuildError(f"nested project registries are not supported: {include}")
        duplicates = raw_targets.keys() & project["targets"].keys()
        if duplicates:
            raise BuildError(f"duplicate targets in {include}: {', '.join(sorted(duplicates))}")
        raw_targets.update(project["targets"])
    return {
        name: _load_target(name, raw_targets[name], repo_root)
        for name in sorted(raw_targets)
    }


def resolve_workdir(value: str, repo_root: Path) -> Path:
    requested = Path(value)
    candidate = requested if requested.is_absolute() else repo_root / requested
    return validate_generated_path(candidate, repo_root, "output directory")


def validate_generated_path(path: Path, repo_root: Path, label: str) -> Path:
    logical_root = repo_root / "workdir"
    if logical_root.is_symlink():
        raise BuildError("repository workdir must not be a symbolic link")
    allowed_root = logical_root.resolve()
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError) as error:
        raise BuildError(f"cannot resolve {label} {path}: {error}") from error
    if not _is_relative_to(resolved, allowed_root):
        raise BuildError(f"{label} escapes the repository workdir: {path}")

    try:
        relative_parts = path.relative_to(logical_root).parts
        component = logical_root
    except ValueError:
        relative_parts = resolved.relative_to(allowed_root).parts
        component = allowed_root
    for part in relative_parts:
        component /= part
        if component.is_symlink():
            raise BuildError(f"{label} contains a symbolic-link component: {component}")
    return resolved


def make_plan(
    target: Target,
    action: str,
    verilator: str,
    workdir: Path,
    repo_root: Path,
) -> BuildPlan:
    if target.kind != "native":
        raise BuildError(f"target '{target.name}' is not a native target")
    output_dir = validate_generated_path(
        workdir / "verilator" / target.name,
        repo_root,
        f"target '{target.name}' output directory",
    )
    object_dir = validate_generated_path(
        output_dir / "obj",
        repo_root,
        f"target '{target.name}' object directory",
    )
    binary_name = f"{target.name}_sim"
    binary_path = validate_generated_path(
        object_dir / binary_name,
        repo_root,
        f"target '{target.name}' simulator executable",
    )

    def relative(path: Path) -> str:
        return path.relative_to(repo_root).as_posix()

    compile_command = (
        verilator,
        "--binary",
        "--timing",
        "--assert",
        "--Wall",
        *(("--trace-fst",) if target.trace_fst else ()),
        "--top-module",
        target.top,
        "--Mdir",
        relative(object_dir),
        "-o",
        binary_name,
        *(f"-D{define}" for define in target.defines),
        *target.sources,
    )
    commands = (compile_command,)
    if action == "test":
        commands += ((relative(binary_path), *target.native_plusargs),)
    elif action != "compile":
        raise BuildError(f"unsupported action: {action}")

    return BuildPlan(
        target=target,
        action=action,
        output_dir=output_dir,
        object_dir=object_dir,
        binary_path=binary_path,
        commands=commands,
    )


def render_plan(plan: BuildPlan, repo_root: Path) -> str:
    output = plan.output_dir.relative_to(repo_root).as_posix()
    lines = [
        f"target: {plan.target.name}",
        "kind: native",
        f"action: {plan.action}",
        f"clock_hz: {plan.target.clock_hz}",
        f"output: {output}",
    ]
    lines.extend(f"$ {shlex.join(command)}" for command in plan.commands)
    return "\n".join(lines)


def make_cocotb_plan(
    target: Target,
    action: str,
    python: str,
    verilator: str,
    workdir: Path,
    repo_root: Path,
    seed: int | None,
    waves: bool,
) -> CocotbPlan:
    if target.kind != "cocotb":
        raise BuildError(f"target '{target.name}' is not a cocotb target")
    if target.test_module is None or target.testcase is None:
        raise BuildError(f"target '{target.name}' has no cocotb test contract")
    if target.default_seed is None or target.max_cycles is None:
        raise BuildError(f"target '{target.name}' has no cocotb bounds")
    selected_seed = target.default_seed if seed is None else seed
    if selected_seed < 0:
        raise BuildError("seed must be a non-negative integer")
    if action not in {"compile", "test"}:
        raise BuildError(f"unsupported action: {action}")

    output_dir = validate_generated_path(
        workdir / "cocotb" / target.name,
        repo_root,
        f"target '{target.name}' output directory",
    )
    build_dir = validate_generated_path(
        output_dir / "build", repo_root, f"target '{target.name}' build directory"
    )
    test_dir = validate_generated_path(
        output_dir / "test", repo_root, f"target '{target.name}' test directory"
    )
    binary_path = validate_generated_path(
        build_dir / target.top,
        repo_root,
        f"target '{target.name}' simulator executable",
    )
    results_path = validate_generated_path(
        test_dir / "results.xml",
        repo_root,
        f"target '{target.name}' results file",
    )
    build_log = validate_generated_path(
        output_dir / "build.log", repo_root, f"target '{target.name}' build log"
    )
    test_log = validate_generated_path(
        output_dir / "test.log", repo_root, f"target '{target.name}' test log"
    )
    wave_path = test_dir / "dump.vcd"
    if action == "test" and waves:
        wave_path = validate_generated_path(
            wave_path, repo_root, f"target '{target.name}' waveform"
        )
    for source in target.runtime_inputs:
        # A source below this target's own output would alias a generated
        # artifact or its own staged copy, which the action removes and
        # rewrites; refuse before anything is touched.
        if _is_relative_to((repo_root / source).resolve(), output_dir):
            raise BuildError(
                f"target '{target.name}' runtime input '{source}' lies under the "
                f"target output directory {output_dir}"
            )
    runtime_inputs = tuple(
        (
            source,
            validate_generated_path(
                test_dir / PurePosixPath(source).name,
                repo_root,
                f"target '{target.name}' runtime input '{source}' destination",
            ),
        )
        for source in target.runtime_inputs
    )
    runtime_manifest = (
        validate_generated_path(
            test_dir / RUNTIME_INPUTS_MANIFEST,
            repo_root,
            f"target '{target.name}' runtime inputs manifest",
        )
        if runtime_inputs
        else None
    )

    def relative(path: Path) -> str:
        return path.relative_to(repo_root).as_posix()

    command = [
        python,
        "tools/build/cocotb_driver.py",
        "--action",
        action,
        "--top",
        target.top,
        "--test-module",
        target.test_module,
        "--testcase",
        target.testcase,
        "--seed",
        str(selected_seed),
        "--clock-hz",
        str(target.clock_hz),
        "--max-cycles",
        str(target.max_cycles),
        "--verilator",
        verilator,
        "--build-dir",
        relative(build_dir),
        "--test-dir",
        relative(test_dir),
        "--results",
        relative(results_path),
        "--build-log",
        relative(build_log),
        "--test-log",
        relative(test_log),
    ]
    if target.public_depth is not None:
        command.extend(("--public-depth", str(target.public_depth)))
    if target.timescale is not None:
        parse_timescale(target.timescale)
        command.extend(("--timescale", target.timescale))
    for parameter, value in target.parameters:
        command.extend(("--parameter", f"{parameter}={value}"))
    for source in target.sources:
        command.extend(("--source", source))
    if waves:
        command.append("--waves")

    return CocotbPlan(
        target=target,
        action=action,
        seed=selected_seed,
        waves=waves,
        output_dir=output_dir,
        build_dir=build_dir,
        test_dir=test_dir,
        binary_path=binary_path,
        results_path=results_path,
        build_log=build_log,
        test_log=test_log,
        wave_path=wave_path,
        command=tuple(command),
        runtime_inputs=runtime_inputs,
        runtime_manifest=runtime_manifest,
    )


def render_cocotb_plan(plan: CocotbPlan, repo_root: Path) -> str:
    output = plan.output_dir.relative_to(repo_root).as_posix()
    lines = [
        f"target: {plan.target.name}",
        "kind: cocotb",
        f"action: {plan.action}",
        f"clock_hz: {plan.target.clock_hz}",
        f"seed: {plan.seed}",
        f"max_cycles: {plan.target.max_cycles}",
        f"waves: {'on' if plan.waves else 'off'}",
        f"output: {output}",
    ]
    if plan.runtime_inputs and plan.action == "test":
        lines.extend(
            f"runtime_input: {source} -> {destination.relative_to(repo_root).as_posix()}"
            for source, destination in plan.runtime_inputs
        )
    lines.append(f"$ {shlex.join(plan.command)}")
    return "\n".join(lines)


def stage_runtime_inputs(plan: CocotbPlan, repo_root: Path) -> int:
    """Copy each declared runtime input byte-for-byte into the test directory
    and record source path plus source and staged SHA-256 in the manifest.

    Three phases, so a source or link that changed after the plan was made
    can neither be followed nor leave a partial staging: (1) revalidate every
    source (regular repository file, no symbolic-link component, not under
    this target's output) and confine every destination and the manifest;
    (2) capture every source's bytes; (3) write the staged files and the
    manifest, verifying each staged copy against its source hash. Nothing is
    generated or substituted; any failure is an actionable nonzero status.
    """
    if not plan.runtime_inputs or plan.action != "test":
        return 0
    assert plan.runtime_manifest is not None
    try:
        captured: list[tuple[str, Path, bytes]] = []
        for source, destination in plan.runtime_inputs:
            resolved = _check_runtime_source(source, repo_root, "runtime input")
            if _is_relative_to(resolved, plan.output_dir):
                raise BuildError(
                    f"runtime input '{source}' lies under the target output directory"
                )
            validate_generated_path(
                destination, repo_root, f"runtime input '{source}' destination"
            )
            if destination.exists() and not destination.is_file():
                raise BuildError(
                    f"runtime input destination is not a regular file: {destination}"
                )
            captured.append((source, destination, resolved.read_bytes()))
        validate_generated_path(plan.runtime_manifest, repo_root, "runtime inputs manifest")
        if plan.runtime_manifest.exists() and not plan.runtime_manifest.is_file():
            raise BuildError(
                f"runtime inputs manifest is not a regular file: {plan.runtime_manifest}"
            )

        records = []
        plan.test_dir.mkdir(parents=True, exist_ok=True)
        for source, destination, data in captured:
            if destination.exists():
                destination.unlink()
            destination.write_bytes(data)
            source_sha256 = hashlib.sha256(data).hexdigest()
            staged_sha256 = hashlib.sha256(destination.read_bytes()).hexdigest()
            if staged_sha256 != source_sha256:
                raise BuildError(
                    f"staged runtime input differs from its source: {destination}"
                )
            records.append(
                {
                    "source": source,
                    "basename": destination.name,
                    "source_sha256": source_sha256,
                    "staged_sha256": staged_sha256,
                    "bytes": len(data),
                }
            )
        plan.runtime_manifest.write_text(
            json.dumps({"target": plan.target.name, "runtime_inputs": records}, indent=2)
            + "\n",
            encoding="utf-8",
        )
    except (BuildError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def find_verilator(requested: str | None) -> str:
    candidate = requested or os.environ.get("VERILATOR") or "verilator"
    resolved = shutil.which(candidate)
    if resolved is None:
        raise BuildError(
            f"Verilator executable '{candidate}' was not found or is not executable; "
            "pass --verilator /path/to/verilator, set VERILATOR, or add it to PATH"
        )
    return resolved


def require_cocotb() -> None:
    try:
        available = importlib.util.find_spec("cocotb_tools.runner") is not None
        version = importlib.metadata.version("cocotb") if available else None
    except (ImportError, importlib.metadata.PackageNotFoundError, ValueError):
        available = False
        version = None
    if not available:
        raise BuildError(
            "cocotb is not installed; install the pinned dependency with "
            "'python3 -m pip install -r tools/build/requirements-dv.txt'"
        )
    if version != COCOTB_VERSION:
        raise BuildError(
            f"cocotb {COCOTB_VERSION} is required, but version {version} is installed; "
            "install tools/build/requirements-dv.txt"
        )


def run_plan(plan: BuildPlan, repo_root: Path) -> int:
    for path, label in (
        (plan.output_dir, "output directory"),
        (plan.object_dir, "object directory"),
        (plan.binary_path, "simulator executable"),
    ):
        validate_generated_path(path, repo_root, label)

    if plan.binary_path.exists():
        if not plan.binary_path.is_file():
            print(
                f"error: expected simulator path is not a regular file: "
                f"{plan.binary_path}",
                file=sys.stderr,
            )
            return 1
        plan.binary_path.unlink()

    plan.output_dir.mkdir(parents=True, exist_ok=True)
    for index, command in enumerate(plan.commands):
        print(f"$ {shlex.join(command)}", flush=True)
        try:
            returncode = history.call_step(
                "compile" if index == 0 else "test",
                lambda: subprocess.run(command, cwd=repo_root, check=False,
                                       timeout=plan.target.timeout_seconds).returncode)
        except subprocess.TimeoutExpired:
            print(_timeout_message("command", plan.target.timeout_seconds), file=sys.stderr)
            return 124
        except OSError as error:
            print(f"error: could not execute {command[0]}: {error}", file=sys.stderr)
            return 127
        if returncode:
            print(
                f"error: command exited with status {returncode}",
                file=sys.stderr,
            )
            return returncode
        if index == 0:
            try:
                validated_binary = validate_generated_path(
                    plan.binary_path, repo_root, "simulator executable"
                )
            except BuildError as error:
                print(f"error: {error}", file=sys.stderr)
                return 1
            if (
                validated_binary.is_symlink()
                or not validated_binary.is_file()
                or not os.access(validated_binary, os.X_OK)
            ):
                print(
                    "error: Verilator exited successfully but did not produce "
                    f"the expected executable: {validated_binary}",
                    file=sys.stderr,
                )
                return 1
    return 0


def run_cocotb_plan(plan: CocotbPlan, repo_root: Path, verilator: str) -> int:
    confined_paths = (
        (plan.output_dir, "output directory"),
        (plan.build_dir, "build directory"),
        (plan.test_dir, "test directory"),
        (plan.binary_path, "simulator executable"),
        (plan.results_path, "results file"),
        (plan.build_log, "build log"),
        (plan.test_log, "test log"),
    )
    wave_paths = (
        ((plan.wave_path, "waveform"),)
        if plan.action == "test" and plan.waves
        else ()
    )
    runtime_paths: tuple[tuple[Path, str], ...] = ()
    if plan.action == "test" and plan.runtime_inputs:
        runtime_paths = tuple(
            (destination, f"runtime input '{source}' destination")
            for source, destination in plan.runtime_inputs
        ) + ((plan.runtime_manifest, "runtime inputs manifest"),)
    confined_paths = confined_paths + runtime_paths
    for path, label in confined_paths + wave_paths:
        validate_generated_path(path, repo_root, label)

    stale_files = [plan.binary_path, plan.build_log]
    if plan.action == "test":
        stale_files.extend((plan.results_path, plan.test_log))
        stale_files.extend(path for path, _ in runtime_paths)
        if plan.waves:
            stale_files.append(plan.wave_path)
    for path in stale_files:
        if path.exists():
            if not path.is_file():
                print(
                    f"error: expected generated file is not regular: {path}",
                    file=sys.stderr,
                )
                return 1
            path.unlink()

    plan.output_dir.mkdir(parents=True, exist_ok=True)
    staging_status = stage_runtime_inputs(plan, repo_root)
    if staging_status:
        return staging_status
    environment = os.environ.copy()
    environment["PATH"] = (
        str(Path(verilator).parent)
        + os.pathsep
        + environment.get("PATH", "")
    )
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.pop("PYTHONPYCACHEPREFIX", None)
    environment.update(history.child_environment())

    print(f"$ {shlex.join(plan.command)}", flush=True)
    try:
        process = subprocess.Popen(
            plan.command,
            cwd=repo_root,
            env=environment,
            start_new_session=True,
        )
        try:
            returncode = process.wait(timeout=plan.target.timeout_seconds)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as interrupted:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            if isinstance(interrupted, KeyboardInterrupt):
                raise
            print(_timeout_message("cocotb action", plan.target.timeout_seconds),
                  file=sys.stderr)
            return 124
    except OSError as error:
        print(f"error: could not execute {plan.command[0]}: {error}", file=sys.stderr)
        return 127
    if returncode:
        print(f"error: cocotb action exited with status {returncode}", file=sys.stderr)
        return returncode

    for path, label in confined_paths + wave_paths:
        try:
            validate_generated_path(path, repo_root, label)
        except BuildError as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
    if not plan.binary_path.is_file() or not os.access(plan.binary_path, os.X_OK):
        print(
            f"error: cocotb build did not produce the expected executable: "
            f"{plan.binary_path}",
            file=sys.stderr,
        )
        return 1
    if plan.action == "test" and not plan.results_path.is_file():
        print(
            f"error: cocotb test did not produce results: {plan.results_path}",
            file=sys.stderr,
        )
        return 1
    if plan.action == "test" and plan.waves:
        if plan.wave_path.is_symlink() or not plan.wave_path.is_file():
            print(
                f"error: cocotb test did not produce a fresh waveform: "
                f"{plan.wave_path}",
                file=sys.stderr,
            )
            return 1
    return 0


def _timeout_override(text: str) -> int:
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("timeout must be a positive number of seconds")
    return value


def _timeout_message(what: str, seconds: int) -> str:
    # Registry wall-clock bounds are recommendations, not acceptance limits.
    return (f"error: {what} timed out after {seconds} seconds (recommended wall-clock "
            "bound, not an acceptance limit; if the run was progressing, rerun with "
            "a larger --timeout-seconds and record the measured duration)")


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Plan and run focused native or cocotb Verilator targets."
    )
    parser.set_defaults(seed=None, waves=False, verilator=None)
    parser.add_argument(
        "--registry",
        default="cfg/targets.json",
        help="target registry path relative to the repository root",
    )
    parser.add_argument(
        "--workdir",
        default="workdir",
        help="output directory at or below the repository workdir/",
    )
    parser.add_argument(
        "--no-record",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("list", help="list configured targets")

    plan_parser = subparsers.add_parser("plan", help="print a non-mutating plan")
    plan_parser.add_argument("target")
    plan_parser.add_argument(
        "--action", choices=("compile", "test"), default="test"
    )
    plan_parser.add_argument(
        "--verilator", default="verilator", help="executable shown in the plan"
    )
    plan_parser.add_argument("--seed", type=int, help="cocotb random seed override")
    plan_parser.add_argument(
        "--waves", action="store_true", help="enable cocotb wave generation"
    )

    for action in ("compile", "test"):
        action_parser = subparsers.add_parser(action, help=f"{action} one target")
        action_parser.add_argument("target")
        action_parser.add_argument(
            "--verilator",
            help="Verilator path/name (defaults to VERILATOR, then PATH)",
        )
        action_parser.add_argument(
            "--waves", action="store_true", help="enable cocotb wave generation"
        )
        action_parser.add_argument(
            "--timeout-seconds", type=_timeout_override,
            help="wall-clock bound override; the registry value is a recommendation",
        )
        if action == "test":
            action_parser.add_argument(
                "--seed", type=int, help="cocotb random seed override"
            )

    return parser


def main(argv: Sequence[str] | None = None, repo_root: Path | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    root = (repo_root or repository_root()).resolve()
    registry = Path(args.registry)
    if not registry.is_absolute():
        registry = root / registry

    try:
        targets = load_targets(registry.resolve(), root)
        if args.command == "list":
            for name in sorted(targets):
                print(f"{name}\t{targets[name].description}")
            return 0

        if args.target not in targets:
            choices = ", ".join(sorted(targets))
            raise BuildError(
                f"unknown target '{args.target}'; choose one of: {choices}"
            )

        workdir = resolve_workdir(args.workdir, root)
        target = targets[args.target]
        if getattr(args, "timeout_seconds", None) is not None:
            target = replace(target, timeout_seconds=args.timeout_seconds)
        if args.command == "plan":
            if target.kind == "native":
                if args.seed is not None or args.waves:
                    raise BuildError("native targets do not support --seed or --waves")
                plan = make_plan(target, args.action, args.verilator, workdir, root)
                print(render_plan(plan, root))
            else:
                cocotb_plan = make_cocotb_plan(
                    target,
                    args.action,
                    "python3",
                    args.verilator,
                    workdir,
                    root,
                    args.seed,
                    args.waves,
                )
                print(render_cocotb_plan(cocotb_plan, root))
            return 0

        if args.no_record:
            raise BuildError('--no-record is retired: recording is mandatory; repair the database instead')

        def execute():
            executable = find_verilator(args.verilator)
            if target.kind == "native":
                if args.seed is not None or args.waves:
                    raise BuildError("native targets do not support --seed or --waves")
                plan = make_plan(target, args.command, executable, workdir, root)
                return run_plan(plan, root)

            require_cocotb()
            cocotb_plan = make_cocotb_plan(
                target, args.command, sys.executable, executable, workdir,
                root, args.seed, args.waves,
            )
            return run_cocotb_plan(cocotb_plan, root, executable)

        return history.record_action(
            root, f"registry:{target.name}:{args.command}",
            {"registry": str(registry.relative_to(root)) if registry.is_relative_to(root) else str(registry),
             "action": args.command, "seed": args.seed if args.seed is not None else target.default_seed,
             "waves": args.waves, "verilator_requested": args.verilator,
             "workdir": str(workdir), "target_configuration": asdict(target),
             "source_state": "working-tree snapshot; HEAD alone is not exact-source evidence",
             "builder_sha256": {
                 name: hashlib.sha256((Path(__file__).parent / name).read_bytes()).hexdigest()
                 for name in ("build.py", "cocotb_driver.py", "run_history.py")},
             "source_sha256": {
                 source: hashlib.sha256((root / source).read_bytes()).hexdigest()
                 for source in target.sources}}, execute)
    except history.RecordingError as error:
        print(f"error: {error}", file=sys.stderr)
        return 75
    except BuildError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
