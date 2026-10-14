"""Validate the neutral full-SoC technology lock and emit a view receipt.

This checks installed external files; it downloads nothing and does not imply
functional, timing, floorplan or signoff qualification. PDK files stay external.
Tool versions remain owned by cfg/asic.json and its existing doctor command.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / 'cfg/asic_soc_baseline.json'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_files(base, expected):
    """Reject missing, modified, escaping or non-regular view paths."""
    base = base.resolve(strict=True)
    result = {}
    for name, want in expected.items():
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError(f'unsafe locked path: {name}')
        path = (base / relative).resolve(strict=True)
        if not path.is_relative_to(base) or not path.is_file():
            raise ValueError(f'view escapes its root or is not a file: {name}')
        got = digest(path)
        if got != want:
            raise ValueError(f'view hash mismatch: {name}: {got} != {want}')
        result[name] = got
    return result


def validate(orfs, sram, *, config=CONFIG, root=ROOT):
    lock = json.loads(config.read_text())
    if lock['schema_version'] != 1:
        raise ValueError('unsupported full-SoC technology lock')
    owner = lock['tool_owner']
    check_files(root, {owner['path']: owner['sha256']})
    tools = json.loads((root / owner['path']).read_text())
    head = subprocess.check_output(
        ['git', '-C', str(orfs), 'rev-parse', 'HEAD'], text=True).strip()
    if head != lock['orfs_platform']['commit'] or head != tools['orfs']['commit']:
        raise ValueError(f'ORFS commit mismatch: {head}')
    files = {'orfs': check_files(orfs, lock['orfs_platform']['files']),
             'sram': check_files(sram, lock['sram']['files'])}
    receipt = {'schema_version': 1, 'comparison_id': lock['comparison_id'],
               'technology_lock_sha256': digest(config), 'orfs_commit': head,
               'sram_commit': lock['sram']['commit'], 'files': files,
               'analysis': lock['analysis'],
               'qualification': 'view hashes only; behavioral and timing gates are separate'}
    encoded = json.dumps(receipt, sort_keys=True, separators=(',', ':')).encode()
    return {**receipt, 'view_receipt_sha256': hashlib.sha256(encoded).hexdigest()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    home = Path(os.environ.get('N2A_ASIC_HOME', '~/.cache/n2a-asic')).expanduser()
    parser.add_argument('--orfs', type=Path, default=home / 'orfs')
    parser.add_argument('--sram', type=Path,
                        default=Path(os.environ['N2A_IHP_SRAM'])
                        if 'N2A_IHP_SRAM' in os.environ else None)
    args = parser.parse_args(argv)
    if args.sram is None:
        parser.error('--sram or N2A_IHP_SRAM is required')
    try:
        print(json.dumps(validate(args.orfs, args.sram), indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'soc_inputs: {error}\n')


if __name__ == '__main__':
    main()
