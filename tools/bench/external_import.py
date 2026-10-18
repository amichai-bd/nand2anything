"""Offline import of explicitly pinned retained n2d fit evidence. Never opens a device.

Original files are copied byte-for-byte. This is external-import provenance,
not a queue receipt or a claim that the source was rebuilt at the current head.
"""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from catalog import COMMIT, canonical, digest, read_file
from registry import ROOT, load


def source_bytes(commit, name):
    if not COMMIT.fullmatch(commit) or not name.startswith('src/') or '..' in Path(name).parts:
        raise ValueError('invalid original source identity/path')
    try:
        return subprocess.check_output(['git', '-C', str(ROOT), 'show', f'{commit}:{name}'],
                                       stderr=subprocess.DEVNULL, timeout=10)
    except (subprocess.SubprocessError, OSError) as exc:
        raise ValueError('original source object is unavailable') from exc


def verify(directory, board, registry, source_reader=None):
    """Revalidate copied original proofs and source closure at catalog/confirm/execute time."""
    source_reader = source_reader or source_bytes
    directory = Path(directory)
    record = json.loads(read_file(directory / 'external-import.json'))
    if record.get('kind') != 'external-import' or record.get('board') != board or record.get('project') != 'n2d':
        raise ValueError('external import board/project/kind mismatch')
    raw_manifest = read_file(directory / 'retention-manifest.json')
    if digest(raw_manifest) != record.get('retention_sha256'):
        raise ValueError('retention manifest digest mismatch')
    manifest = json.loads(raw_manifest)
    source = manifest.get('source')
    if not isinstance(source, str) or not COMMIT.fullmatch(source) or record.get('source') != source:
        raise ValueError('external import source mismatch')
    original_board = board.replace('-', '_')
    prefix = f'transfer-{original_board}/'
    names = [f'n2d_{original_board}.sof', 'inputs.json', 'evidence.json', f'{original_board}.summary.json']
    captured = {}
    for name in names:
        content = read_file(directory / name)
        proof = manifest['files'].get(prefix + name, {})
        if digest(content) != proof.get('sha256') or len(content) != proof.get('bytes'):
            raise ValueError(f'external import missing/mismatched retained proof: {name}')
        captured[name] = content
    inputs = json.loads(captured['inputs.json'])
    evidence = json.loads(captured['evidence.json'])
    summary = json.loads(captured[f'{original_board}.summary.json'])
    config = inputs['config']
    if (config.get('board') != original_board or config.get('device') != registry.board(board).device
            or config.get('project') != f'n2d_{original_board}' or config.get('clock_hz') != 25000000):
        raise ValueError('external input board/device/clock mismatch')
    if (summary.get('source') != source or summary.get('name') != original_board
            or type(summary.get('returncode')) is not int or summary['returncode'] != 0
            or not isinstance(summary.get('quartus_version'), str) or 'Version ' not in summary['quartus_version']):
        raise ValueError('external source/tool/success proof missing')
    flow = registry.projects['n2d']['boards'][board]['synthesis']['argv']
    if summary.get('command') != ['python3', '-B', *flow]:
        raise ValueError('external original command differs from registered flow')
    required = set(config['sources'] + config['headers'] + [config['settings'], config['constraints']])
    hashes = inputs.get('sha256', {})
    if not required or set(hashes) != required:
        raise ValueError('external input hash closure is incomplete')
    for name, sha in hashes.items():
        if digest(source_reader(source, name)) != sha:
            raise ValueError(f'external original source/input digest mismatch: {name}')
    # These are original successful full-flow gate outputs, not recomputed fits.
    if (evidence.get('warning_summary', {}).get('stage') != 'full_compile'
            or not evidence.get('timing') or not evidence.get('resources')
            or not evidence.get('reviewed_warnings') or not evidence.get('sdram_timing', {}).get('worst_margin_ns')):
        raise ValueError('external full timing/resource/warning proof missing')
    margins = [evidence.get('minimum_slack_ns'), *[r.get('slack_ns') for r in evidence['timing']],
               *evidence['sdram_timing']['worst_margin_ns'].values()]
    if any(type(n) not in (int, float) or not 0 <= n < float('inf') for n in margins):
        raise ValueError('external timing gate failed')
    proof_digest = digest(canonical({name: digest(data) for name, data in captured.items()}))
    return dict(image=captured[names[0]], provenance=dict(kind='external-import', source=source,
                retention_sha256=digest(raw_manifest), proof_sha256=proof_digest,
                tool=summary['quartus_version'])), [raw_manifest, read_file(directory / 'external-import.json'), *captured.values()]


def stage(retained, manifest_sha256, board, destination, registry):
    retained, destination = Path(retained), Path(destination)
    raw = read_file(retained / 'retention-manifest.json')
    if digest(raw) != manifest_sha256:
        raise ValueError('supplied retention manifest SHA-256 mismatch')
    manifest = json.loads(raw)
    original_board = board.replace('-', '_')
    prefix = retained / f'transfer-{original_board}'
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.import-', dir=destination) as temp:
        temp = Path(temp)
        (temp / 'retention-manifest.json').write_bytes(raw)
        names = [f'n2d_{original_board}.sof', 'inputs.json', 'evidence.json', f'{original_board}.summary.json']
        for name in names:
            (temp / name).write_bytes(read_file(prefix / name))
        record = dict(kind='external-import', project='n2d', board=board,
                      source=manifest['source'], retention_sha256=manifest_sha256)
        (temp / 'external-import.json').write_bytes(canonical(record))
        content, _ = verify(temp, board, registry)
        target = destination / 'images' / 'n2d' / board / digest(content['image'])
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise ValueError('catalog destination already exists; refusing overwrite')
        # Rename only after all proofs pass; staging never creates a partial admitted item.
        temp.rename(target)
        return target


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--retained', type=Path, required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--board', choices=('de2-115', 'de10-lite'), required=True)
    parser.add_argument('--destination', type=Path, default=ROOT / 'workdir/bench')
    args = parser.parse_args()
    try:
        print(stage(args.retained, args.manifest_sha256, args.board, args.destination, load()))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f'import refused: {exc}\n')


if __name__ == '__main__':
    main()
