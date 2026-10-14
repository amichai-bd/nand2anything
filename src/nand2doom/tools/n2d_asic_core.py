"""Emit the full Doom ASIC source closure or a reproducible input manifest.

The canonical logical boundary is cfg/asic_soc.json. No memory is reduced or
black-boxed by this helper. Portable sources support elaboration/DV; ihp selects
only separately verified edge-exact memory backends, with actual macro Liberty
views supplied to synthesis. Generated manifests belong below workdir/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / 'src/nand2doom/cfg/asic_soc.json'
BACKENDS = {
    'src/common/rtl/n2a_sync_ram.sv': 'src/common/rtl/n2a_sync_ram_ihp_edge.sv',
    'src/common/rtl/n2a_sdp_ram_portable.sv': 'src/common/rtl/n2a_sdp_ram_ihp_edge.sv',
    'src/common/rtl/n2a_tdp_ram_portable.sv': 'src/common/rtl/n2a_tdp_ram_ihp_edge.sv',
}


def source_paths(backend='portable', root=ROOT):
    if backend not in ('portable', 'ihp'):
        raise ValueError(f'unsupported memory backend: {backend}')
    config = json.loads((root / CONFIG.relative_to(ROOT)).read_text())
    result = [root / (BACKENDS.get(p, p) if backend == 'ihp' else p)
              for p in config['sources']]
    for path in result:
        if not path.is_file():
            raise ValueError(f'missing source: {path.relative_to(root)}')
    return result


def manifest(backend='portable', root=ROOT):
    config_path = root / CONFIG.relative_to(ROOT)
    config = json.loads(config_path.read_text())
    paths = source_paths(backend, root) + [root / p for p in config['headers']] + [config_path]
    files = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    result = {'schema_version': 1, 'top': config['top'], 'backend': backend,
              'feature_parameters': config['feature_parameters'],
              'clock_hz': config['clock_hz'], 'external_sdram_bytes': config['external_sdram_bytes'],
              'defines': config['defines'], 'slang_args': config['slang_args'],
              'sources': [str(p.relative_to(root)) for p in source_paths(backend, root)],
              'files': files}
    result['input_sha256'] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    result['source_commit'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    result['source_dirty'] = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=root, text=True).strip())
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['sources', 'manifest'])
    parser.add_argument('--backend', choices=['portable', 'ihp'], default='portable')
    args = parser.parse_args(argv)
    try:
        if args.command == 'sources':
            print(' '.join(str(p) for p in source_paths(args.backend)))
        else:
            print(json.dumps(manifest(args.backend), indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'{error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
