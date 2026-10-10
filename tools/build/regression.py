"""Exclusive regression selection and fixed-resource scheduling policy."""
# CI demo: a shared-tools module change (throwaway).
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
import re
import time

try:
    from .inventory import AREAS
    from .negative_oracle import witnesses
except ImportError:
    from inventory import AREAS
    from negative_oracle import witnesses

LEVELS = ("level0", "level1", "level2", "levellong", "levelfail")
BUDGETS = {"level0": 30, "level1": 600, "level2": 1800}
# Concurrent adapter ceiling; a caller may lower it (regress.py --jobs) to fit
# a shared host, never raise it.
MAX_ADAPTERS = 4
RESULTS = {"PASS", "FAIL", "SKIPPED", "TIMEOUT", "CANCELLED", "INTERRUPTED", "INCOMPLETE", "RECORDING_ERROR"}


@dataclass(frozen=True)
class Entry:
    id: str
    area: str
    level: str | None
    argv: tuple[str, ...]
    timeout: float
    workers: int = 2
    heavy: bool = False
    physical: bool = False
    dependencies: tuple[str, ...] = ()
    measurement: dict | None = None
    failure_issue: str | None = None
    optimization_issue: str | None = None
    owner: str | None = None
    expected_fatal: dict | None = None
    inputs: tuple[str, ...] = ()
    artifacts: tuple[str, ...] = ()
    stage: str | None = None
    tools: dict[str, str] = field(default_factory=dict)
    configuration_sha256: str | None = None


@dataclass(frozen=True)
class Outcome:
    result: str
    elapsed: float
    detail: str = ""
    metrics: dict = field(default_factory=dict)


def recipe_digest(entry: Entry) -> str:
    """Bind execution policy, not classification bookkeeping or source closure."""
    recipe = asdict(entry)
    for key in ('level', 'measurement', 'failure_issue', 'optimization_issue', 'owner'):
        recipe.pop(key)
    payload = json.dumps({'schema_version': 1, 'recipe': recipe}, sort_keys=True,
                         separators=(',', ':'), allow_nan=False).encode()
    return hashlib.sha256(payload).hexdigest()


def finite(value):
    try:
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value) and value >= 0)
    except OverflowError:
        return False


def membership_digest(entries, adapters=MAX_ADAPTERS):
    """Bind group timing to exact recipes and classification, not debt prose."""
    members = sorted((e.id, e.area, e.level, recipe_digest(e)) for e in entries)
    payload = dict(schema_version=1, members=members,
                   resources=dict(adapters=adapters, cpu_workers=8, heavy_jobs=1))
    return hashlib.sha256(json.dumps(payload, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


def validate(entries: list[Entry], *, allow_missing_dependencies=False) -> dict[str, Entry]:
    """Fail before scheduling: no implied quarantine or guessed classification."""
    index = {}
    for entry in entries:
        if not isinstance(entry.id, str) or not entry.id or entry.id in index:
            raise ValueError("missing or duplicate regression identity")
        if entry.area not in AREAS or entry.level not in (*LEVELS, None):
            raise ValueError(f"{entry.id}: invalid area/level")
        if entry.configuration_sha256 is not None and (
                not isinstance(entry.configuration_sha256, str)
                or re.fullmatch(r'[0-9a-f]{64}', entry.configuration_sha256) is None):
            raise ValueError(f'{entry.id}: invalid configuration fingerprint')
        if not finite(entry.timeout) or entry.timeout <= 0:
            raise ValueError(f"{entry.id}: finite positive per-entry timeout required")
        if type(entry.workers) is not int or not 1 <= entry.workers <= 8:
            raise ValueError(f"{entry.id}: workers must be 1..8")
        if type(entry.heavy) is not bool or type(entry.physical) is not bool:
            raise ValueError(f"{entry.id}: resource/safety flags must be booleans")
        if not entry.argv or any(not isinstance(arg, str) or not arg for arg in entry.argv):
            raise ValueError(f"{entry.id}: explicit argv required")
        if entry.stage is not None and (not isinstance(entry.stage, str) or not entry.stage):
            raise ValueError(f'{entry.id}: named stage required')
        if (not isinstance(entry.tools, dict) or any(
                not isinstance(key, str) or re.fullmatch(r'[A-Z][A-Z0-9_]*', key) is None
                or not isinstance(value, str) or not value or '\x00' in value
                for key, value in entry.tools.items())):
            raise ValueError(f'{entry.id}: tool environment/default mapping required')
        if any(not isinstance(paths, (tuple, list)) for paths in (entry.inputs, entry.artifacts)):
            raise ValueError(f'{entry.id}: inputs/artifacts must be path sequences')
        for path in (*entry.inputs, *entry.artifacts):
            if (not isinstance(path, str) or not path or path.startswith('/')
                    or '\\' in path or any(p in ('', '.', '..') for p in path.split('/'))):
                raise ValueError(f'{entry.id}: normalized relative inputs/artifacts required')
        if entry.expected_fatal is not None:
            if not entry.id.startswith('registry:'):
                raise ValueError(f'{entry.id}: exact RTL fatal file/hierarchy/message required')
            witnesses(entry.expected_fatal)
        if entry.physical and entry.level is not None:
            raise ValueError(f"{entry.id}: physical gate cannot belong to automated levels")
        if entry.level is not None:
            evidence = entry.measurement
            if (not isinstance(evidence, dict)
                    or any(not isinstance(evidence.get(key), str) or not evidence[key].strip()
                           for key in ('run_id', 'profile'))
                    or evidence.get('entry') != entry.id
                    or evidence.get('recipe_sha256') != recipe_digest(entry)
                    or evidence.get("cache") != "clean"
                    or not finite(evidence.get("elapsed"))
                    or evidence["profile"] == "unknown"
                    or evidence.get('result') != ('FAIL' if entry.level == 'levelfail' else 'PASS')):
                raise ValueError(f"{entry.id}: qualifying clean measurement required")
            if entry.level in {"levellong", "levelfail"} and not entry.owner:
                raise ValueError(f"{entry.id}: debt owner required")
            if entry.level == "levellong" and not entry.optimization_issue:
                raise ValueError(f"{entry.id}: optimization issue required")
            if entry.level == "levelfail" and not entry.failure_issue:
                raise ValueError(f"{entry.id}: failure issue required")
            if entry.failure_issue and entry.level != "levelfail":
                raise ValueError(f"{entry.id}: known failure takes precedence")
        if len(set(entry.dependencies)) != len(entry.dependencies):
            raise ValueError(f"{entry.id}: duplicate dependencies")
        index[entry.id] = entry
    visited, active = set(), set()
    def visit(key):
        if key not in index:
            if allow_missing_dependencies:
                return
            raise ValueError(f"unknown dependency: {key}")
        if key in active:
            raise ValueError(f"dependency cycle: {key}")
        if key in visited:
            return
        active.add(key)
        for dependency in index[key].dependencies:
            if dependency in index and index[dependency].physical:
                raise ValueError(f"{key}: automatic dependency is physical")
            visit(dependency)
        active.remove(key)
        visited.add(key)
    for key in index:
        visit(key)
    return index


def select(entries: list[Entry], areas: set[str], levels: set[str]) -> list[Entry]:
    validate(entries)
    if not areas <= set(AREAS) or not levels <= set(LEVELS):
        raise ValueError("unknown selected area/level")
    if levels == set(LEVELS):
        unknown = [e.id for e in entries if e.area in areas and not e.physical and e.level is None]
        if unknown:
            raise ValueError("all-tests classification incomplete: " + ", ".join(unknown))
    # Dependencies are not silently promoted into another level's coverage.
    # The scheduler will explicitly skip entries with unavailable dependencies.
    return [e for e in entries if not e.physical and e.area in areas and e.level in levels]


def cost(entries: list[Entry]) -> dict:
    """Estimates remain estimates, not whole-level budget evidence."""
    known = [e.measurement["elapsed"] for e in entries if e.measurement]
    return dict(measured_entries=len(known), unknown_entries=len(entries)-len(known),
                summed_measured_seconds=sum(known),
                serial_timeout_bound=sum(e.timeout for e in entries),
                note="Summed historical samples are not parallel-level wall time.")


def run(entries: list[Entry], execute, *, cancelled=lambda: False,
        clock=time.monotonic, stop_after=lambda: False, adapters=MAX_ADAPTERS) -> dict:
    """Schedule a bounded execution adapter, not arbitrary unbounded callbacks.

    execute(entry, cancelled) owns its finite timeout, prerequisites, mandatory
    recording, actual oracle and process cleanup. Tokens are released only after
    it returns terminal evidence. No executor future timeout strands children.
    """
    validate(entries, allow_missing_dependencies=True)
    if type(adapters) is not int or not 1 <= adapters <= MAX_ADAPTERS:
        raise ValueError(f"adapters must be an integer in 1..{MAX_ADAPTERS}")
    if any(e.physical for e in entries):
        raise ValueError("physical operations require a separate authorized runner")
    start = clock()
    pending = list(entries)
    outcomes, active = {}, {}
    used_workers = heavy_jobs = 0
    area_started, area_finished = {}, {}
    recording_failed = False
    cleanup_failed = False
    def stop_requested():
        return cancelled() or cleanup_failed
    with ThreadPoolExecutor(max_workers=adapters) as pool:
        while pending or active:
            for entry in list(pending):
                if stop_requested() or recording_failed or stop_after():
                    outcomes[entry.id] = Outcome("CANCELLED" if cancelled() or stop_after() else "SKIPPED", 0,
                                                 "not started: stop after active jobs" if stop_after() else
                                                 "not started: cancellation, cleanup or mandatory recording failure")
                    pending.remove(entry)
                    continue
                missing = [key for key in entry.dependencies if key not in {e.id for e in entries}]
                failed = [key for key in entry.dependencies if key in outcomes and outcomes[key].result != "PASS"]
                if missing or failed:
                    outcomes[entry.id] = Outcome("SKIPPED", 0, "unavailable dependencies: " + ", ".join(missing + failed))
                    pending.remove(entry)
                    continue
                if any(key not in outcomes for key in entry.dependencies):
                    continue
                if len(active) >= adapters or used_workers + entry.workers > 8 or (entry.heavy and heavy_jobs):
                    continue
                used_workers += entry.workers
                heavy_jobs += int(entry.heavy)
                area_started.setdefault((entry.area, entry.level), clock())
                active[pool.submit(execute, entry, stop_requested)] = entry
                pending.remove(entry)
            if not active:
                if pending:
                    raise RuntimeError("no schedulable entries after dependency validation")
                break
            done, _ = wait(active, timeout=0.05, return_when=FIRST_COMPLETED)
            for future in done:
                entry = active.pop(future)
                try:
                    outcome = future.result()
                    if not isinstance(outcome, Outcome) or outcome.result not in RESULTS or not finite(outcome.elapsed):
                        raise ValueError("execution adapter returned invalid terminal evidence")
                except Exception as error:
                    outcome = Outcome("FAIL", 0, f"execution adapter error: {error}")
                outcomes[entry.id] = outcome
                recording_failed |= outcome.result == "RECORDING_ERROR"
                if outcome.metrics.get("leftover_owned"):
                    cleanup_failed = True
                    outcomes[entry.id] = Outcome("FAIL", outcome.elapsed,
                                                 "owned processes remain after cleanup", outcome.metrics)
                used_workers -= entry.workers
                heavy_jobs -= int(entry.heavy)
                area_finished[(entry.area, entry.level)] = clock()
    groups = []
    for area, level in sorted({(e.area, e.level) for e in entries}, key=str):
        selected = [e for e in entries if (e.area, e.level) == (area, level)]
        elapsed = area_finished.get((area, level), start) - area_started.get((area, level), start)
        budget = BUDGETS.get(level)
        groups.append(dict(area=area, level=level, elapsed=elapsed,
                           members=sorted(e.id for e in selected),
                           membership_sha256=membership_digest(selected, adapters),
                           budget_seconds=budget, over_budget=budget is not None and elapsed > budget,
                           result="PASS" if all(outcomes[e.id].result == "PASS" for e in selected) else "INCOMPLETE_OR_FAILED"))
    return dict(outcomes=outcomes, groups=groups, elapsed=clock()-start, adapters=adapters,
                returncode=0 if entries and all(o.result == "PASS" for o in outcomes.values()) else 1,
                empty=not entries)
