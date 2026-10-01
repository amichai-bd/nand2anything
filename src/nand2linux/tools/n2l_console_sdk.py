"""Default SDK location and relocation for the console.

The qualified RISC-V musl toolchain is a machine-local artifact (~210 MB) that must survive
worktree cleanup, so its home is the repository root's `workdir/sdk/<name>/` with the
manifest beside it. `relocate()` copies a qualified SDK tree there, rewrites only the manifest
`root`, re-hashes every pinned file (the hashes must be unchanged) and re-runs the workbench's
`verify_sdk` before the new manifest is accepted. Nothing is executed from the SDK.
"""
from __future__ import annotations
import hashlib
import json
import os
import shutil
from pathlib import Path

from src.nand2linux.tools import n2l_workbench as host

CHECKOUT = Path(__file__).resolve().parents[3]
SDK_NAME = 'riscv32-buildroot-linux-musl'
MANIFEST_NAME = 'adapter-manifest.json'


def repository_root(checkout=CHECKOUT):
    """The main checkout that every worktree shares (same rule as the console's owner records)."""
    common = checkout / '.git'
    if common.is_file():
        marker = common.read_text().strip()
        if marker.startswith('gitdir: '):
            gitdir = (checkout / marker[8:]).resolve()
            common = (gitdir / (gitdir / 'commondir').read_text().strip()).resolve()
    return common.parent if common.is_dir() else checkout


def default_manifest(checkout=CHECKOUT):
    """The machine's default SDK manifest if one is installed, else None (existence check only)."""
    path = repository_root(checkout) / 'workdir/sdk' / SDK_NAME / MANIFEST_NAME
    return path if path.is_file() else None


def sdk_summary(manifest):
    """Short human text for the SDK chip: compiler version and libc from the manifest provenance."""
    try:
        data = json.loads(Path(manifest).read_text())
        provenance = data.get('provenance', {})
        version = provenance.get('compiler_version', '')
        version = version.splitlines()[0] if isinstance(version, str) and version else str(version)[:40]
        return f"{data.get('target', '?')} · {version or 'gcc'}"
    except (OSError, ValueError):
        return 'manifest unreadable'


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        while block := stream.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


def relocate(manifest, destination, *, log=print):
    """Copy the SDK named by `manifest` to `destination` (a fresh directory), write a manifest with
    the new root and verify it. Returns the new manifest path. Refuses to overwrite anything."""
    manifest = Path(manifest).absolute()
    data = json.loads(manifest.read_text())
    source_root = Path(data['root'])
    destination = Path(destination).absolute()
    if destination.exists():
        raise ValueError(f'destination exists: {destination} (choose a fresh directory)')
    if not source_root.is_dir():
        raise ValueError(f'SDK root missing: {source_root}')
    host.verify_sdk(manifest)  # the source must be intact before it is copied
    log(f'copying {source_root} -> {destination} ({len(data["files"])} files, {len(data.get("symlinks", {}))} links)')
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source_root, destination, symlinks=True)
    mismatched = []
    for name, expected in data['files'].items():
        if _sha256(destination / name) != expected:
            mismatched.append(name)
    if mismatched:
        raise ValueError('copied files differ from the pinned hashes: ' + ', '.join(mismatched[:5]))
    new = dict(data, root=str(destination))
    new.setdefault('provenance', {})
    if isinstance(new['provenance'], dict):
        new['provenance'] = dict(new['provenance'], relocated_from=str(manifest))
    target = destination / MANIFEST_NAME
    target.write_text(json.dumps(new, indent=1) + '\n')
    host.verify_sdk(target)  # the relocated tree must pass the same complete check
    os.chmod(target, 0o644)
    log(f'verified {target}')
    return target
