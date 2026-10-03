"""Read-only regression inventory; discovery never establishes qualification."""
from __future__ import annotations

import argparse
import ast
from dataclasses import asdict
import hashlib
import json
import os
from itertools import islice
from pathlib import Path

try:
    from .build import load_targets
except ImportError:
    from build import load_targets

AREAS = ("tetris", "mario", "doom", "linux", "fabric", "common", "infra")


def area_for(source: str) -> str:
    parts = Path(source).parts
    if len(parts) > 1 and parts[0] == "src":
        if parts[1] == "common":
            return "common"
        if parts[1].startswith("nand2") and parts[1][5:] in AREAS:
            return parts[1][5:]
    return "infra"


def identity(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


def has_unittest_cases(tree):
    """Recognize direct unittest classes without importing DV/simulator code."""
    modules, bases = set(), set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            modules.update(alias.asname or alias.name for alias in node.names if alias.name == 'unittest')
        elif isinstance(node, ast.ImportFrom) and node.module == 'unittest':
            bases.update(alias.asname or alias.name for alias in node.names
                         if alias.name in {'TestCase', 'IsolatedAsyncioTestCase'})
    return any(
        (isinstance(base, ast.Name) and base.id in bases)
        or (isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name)
            and base.value.id in modules and base.attr in {'TestCase', 'IsolatedAsyncioTestCase'})
        for node in tree.body if isinstance(node, ast.ClassDef) for base in node.bases)


def standalone(root, read_source=None):
    """Explicit reviewed non-physical actions; never discover executable CLIs."""
    path = root / 'cfg/regression_actions.json'
    config = json.loads(read_source(path) if read_source else path.read_text())
    if not isinstance(config, dict) or set(config) != {'schema_version', 'entries'} or config['schema_version'] != 1:
        raise ValueError('invalid standalone action configuration')
    if not isinstance(config['entries'], list) or len(config['entries']) > 512:
        raise ValueError('invalid standalone action count')
    seen, result = set(), []
    for item in config['entries']:
        required = {'id', 'area', 'purpose', 'argv', 'stages', 'timeout_seconds', 'source', 'physical'}
        if not isinstance(item, dict) or not required <= set(item) or set(item) - required - {'inputs', 'artifacts', 'tools'}:
            raise ValueError('invalid standalone action fields')
        if (not isinstance(item['id'], str) or not item['id'].startswith('check:')
                or item['id'] in seen or item['area'] not in AREAS or item['physical'] is not False):
            raise ValueError('invalid standalone identity/ownership/safety')
        for key in ('purpose', 'source'):
            if not isinstance(item[key], str) or not item[key]:
                raise ValueError('invalid standalone description/source')
        source = Path(item['source'])
        source_path = root / source
        if (source.is_absolute() or '..' in source.parts or not source_path.is_file()
                or any(part.is_symlink() for part in (source_path, *source_path.parents))):
            raise ValueError('standalone source must exist inside repository')
        for key in ('argv', 'stages'):
            if not isinstance(item[key], list) or not item[key] or any(not isinstance(v, str) or not v for v in item[key]):
                raise ValueError('standalone argv/stages must be explicit')
        for key in ('inputs', 'artifacts'):
            if key in item and (not isinstance(item[key], list) or any(not isinstance(v, str) for v in item[key])):
                raise ValueError('standalone inputs/artifacts must be path lists')
        timeout = item['timeout_seconds']
        if type(timeout) not in (int, float) or not 0 < timeout < float('inf'):
            raise ValueError('standalone timeout must be finite and positive')
        seen.add(item['id'])
        result.append({**item, 'kind': 'check', 'configuration_sha256': identity(item),
                       'level': None, 'qualification': 'pending'})
    return result


def discover(root: Path, *, read_source=None, walk=None) -> dict:
    """Use validated builder targets and static Python discovery, without tools.

    Fingerprints identify configuration, not a complete source/tool closure.
    Identical fingerprints are review candidates, never automatic deletions.
    """
    root = root.resolve()
    entries, notes = [], []
    targets = load_targets(root / "cfg/targets.json", root, read_source=read_source)
    for name, target in sorted(targets.items()):
        facts = asdict(target)
        facts.pop("name")
        facts.pop("description")
        if not facts['native_plusargs']:
            facts.pop('native_plusargs')
        if not facts['parameters']:
            facts.pop('parameters')
        if not facts.get('trace_fst'):
            facts.pop('trace_fst', None)
        action = facts.pop("regression_action")
        if action != 'test':
            facts['regression_action'] = action
        areas = {area_for(source) for source in target.sources} - {"common", "infra"}
        if len(areas) > 1:
            raise ValueError(f"{name}: cross-product ownership needs explicit resolution")
        area = next(iter(areas)) if areas else (
            "common" if any(area_for(s) == "common" for s in target.sources) else "infra")
        entries.append(dict(id=f"registry:{name}:{action}", area=area,
                            kind=target.kind, purpose=target.description,
                            argv=["python3", "-B", "tools/build/build.py", action, name],
                            stages=["compile"] if action == 'compile' else ["prepare", "compile", "test"],
                            timeout_seconds=target.timeout_seconds,
                            configuration_sha256=identity(facts), level=None,
                            qualification="pending", source="cfg/targets.json"))

    # Never import modules to discover tests: import-time actions can be physical.
    # Keep malformed candidates visible instead of silently losing coverage.
    if walk is not None:
        with os.scandir(root / 'src') as stream:
            children = list(islice(stream, 2049))
        projects = [Path(item.path) for item in children
                    if not item.is_symlink() and item.is_dir(follow_symlinks=False)]
        if len(children) > 2048 or len(projects) > 32:
            raise ValueError('project discovery bound exceeded')
        roots = [root / 'tools'] + [project / kind for project in sorted(projects)
                                   for kind in ('tools', 'dv')]
    else:
        roots = ([root / "tools"] + sorted((root / "src").glob("*/tools"))
                 + sorted((root / "src").glob("*/dv")))
    for base in roots:
        for path in (walk(base) if walk else sorted(base.rglob("test_*.py"))):
            relative = path.relative_to(root)
            if any(p.startswith(".") or p in ("workdir", "__pycache__", "fixtures")
                   for p in relative.parts):
                continue
            if any(p.is_symlink() for p in (path, *path.parents) if p != root.parent):
                notes.append(f"Symlink candidate refused: {relative}")
                continue
            source = relative.as_posix()
            relative_imports = False
            try:
                tree = ast.parse(read_source(path) if read_source else path.read_text(encoding="utf-8"))
                relative_imports = any(isinstance(node, ast.ImportFrom) and node.level for node in ast.walk(tree))
                if base.name == 'dv' and not has_unittest_cases(tree):
                    continue  # Cocotb modules execute through registry targets.
                purpose = ast.get_docstring(tree) or "Python test module; review discovery and dependencies."
            except (OSError, UnicodeError, SyntaxError) as error:
                notes.append(f"Unreadable candidate {source}: {type(error).__name__}")
                purpose = "Unreadable Python candidate; qualification blocked."
            argv = ["python3", "-B", "-m", "unittest", "discover", "-s",
                    relative.parent.as_posix(), "-p", path.name]
            if relative_imports:
                # Namespace-package invocation preserves explicit sibling imports.
                argv = ['python3', '-B', '-m', 'unittest', '.'.join(relative.with_suffix('').parts)]
            entries.append(dict(id=f"python:{source}", area=area_for(source),
                                kind="python", purpose=purpose, argv=argv,
                                stages=["test"], timeout_seconds=None,
                                configuration_sha256=identity(argv), level=None,
                                qualification="pending", source=source))
    entries.extend(standalone(root, read_source))
    groups = {}
    for entry in entries:
        groups.setdefault(entry["configuration_sha256"], []).append(entry["id"])
    return dict(schema_version=1, entries=entries,
                overlap_candidates=[v for v in groups.values() if len(v) > 1],
                areas={area: sum(e["area"] == area for e in entries) for area in AREAS},
                complete=False,
                notes=notes + ["Software builds, standalone checks and Quartus flows require explicit inventory.",
                               "Python commands are discovery candidates, not qualified execution recipes.",
                               "Test actions include compilation; compile-only contracts still require audit.",
                               "No entry is classified or measured by discovery."])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(discover(Path(__file__).resolve().parents[2]), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
