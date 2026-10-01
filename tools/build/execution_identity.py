"""Retain timing provenance without equating a partial tool inventory to qualification."""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

try:
    from .regression import recipe_digest
except ImportError:
    from regression import recipe_digest

COMPILER_CACHE_ENV = {'CCACHE_DISABLE': '1', 'SCCACHE_DISABLE': '1'}


def resolve_tool(root, requested, *, environment=None):
    """Resolve exactly as a child launched in root, without global chdir."""
    root = Path(root).resolve()
    if os.path.dirname(requested):
        candidate = Path(requested)
        return shutil.which(str(candidate if candidate.is_absolute() else root / candidate))
    environment = os.environ if environment is None else environment
    paths = [str(Path(part) if Path(part).is_absolute() else root / part)
             for part in environment.get('PATH', os.defpath).split(os.pathsep)]
    return shutil.which(requested, path=os.pathsep.join(paths))


def input_available(root, name):
    path = root / name
    return (path.is_file() and path.resolve().is_relative_to(root.resolve())
            and not any(part.is_symlink() for part in (path, *path.parents)))


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def snapshot(root, entry, *, effective_argv=None):
    def git(*args):
        return subprocess.run(['git', '-C', str(root), *args], check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5).stdout
    # Object IDs bind the tracked tree. Dirty/untracked input prevents this
    # snapshot being interpreted as exact executed bytes of that tree.
    head = git('rev-parse', 'HEAD').decode().strip()
    tree = git('rev-parse', 'HEAD^{tree}').decode().strip()
    clean = not git('status', '--porcelain', '--untracked-files=normal')
    command = list(effective_argv if effective_argv is not None else entry.argv)
    if command[0] == 'python3':
        command[0] = sys.executable
    tools = {}
    for name, requested in [('launcher_python', sys.executable), ('command', command[0]),
                            ('verilator', os.environ.get('VERILATOR', 'verilator')),
                            ('make', 'make'), ('c++', os.environ.get('CXX', 'g++')),
                            *((name, os.environ.get(name, default)) for name, default in entry.tools.items())]:
        resolved = resolve_tool(root, requested)
        if resolved:
            tools[name] = dict(path=str(Path(resolved).resolve()), sha256=digest(resolved))
        else:
            tools[name] = None
    packages = sorted((dist.metadata.get('Name', ''), dist.version)
                      for dist in importlib.metadata.distributions())
    identity = dict(schema_version=2, revision=head, tree=tree, clean_checkout=clean,
                    recipe_sha256=recipe_digest(entry),
                    entry=entry.id, argv=list(entry.argv), effective_argv=command, timeout=entry.timeout,
                    workers=entry.workers, heavy=entry.heavy,
                    scheduler=dict(max_entries=4, max_cpu_workers=8, max_heavy_jobs=1),
                    launcher_python=sys.version, platform=platform.platform(), machine=platform.machine(),
                    tools=tools, launcher_python_packages=packages,
                    declared_inputs={name: digest(root / name) if input_available(root, name) else None
                                     for name in entry.inputs},
                    compiler_cache_environment=dict(COMPILER_CACHE_ENV),
                    build_artifacts='fresh entry output; entry-owned caches require audit',
                    qualification='pending full external-input and resource audit')
    encoded = json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()
    return identity | {'snapshot_sha256': hashlib.sha256(encoded).hexdigest()}
