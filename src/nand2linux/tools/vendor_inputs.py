#!/usr/bin/env python3
"""Verify or stage the project's pinned public software without network access."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

import linux_software as software

VENDOR = software.PROJECT / 'sw/third_party'


def verify(root=VENDOR):
    manifest = json.loads((root / 'manifest.json').read_text())
    if manifest.get('schema') != 1 or not manifest.get('files'):
        raise ValueError('unknown or empty vendor manifest')
    seen = set()
    for row in manifest['files']:
        for key in ('file', 'output'):
            path = Path(row[key])
            if path.is_absolute() or '..' in path.parts or not path.parts:
                raise ValueError('unsafe vendor path')
        if row['output'] in seen:
            raise ValueError('duplicate output')
        seen.add(row['output'])
        path = root / row['file']
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('vendor source escapes project')
        if not path.is_file() or path.stat().st_size != row['bytes'] or software.sha(path) != row['sha256']:
            raise ValueError(f'vendor bytes missing or changed: {row["file"]}; run git lfs pull')
        if row['kind'] == 'git-bundle':
            name = row['output'].removesuffix('-source')
            if name not in ('buildroot', 'opensbi') or row['output'] != name + '-source':
                raise ValueError('unexpected source output')
            if row['commit'] != software.config()[name]['commit']:
                raise ValueError('source pin differs from project configuration')
        elif row['kind'] != 'download' or not row['output'].startswith('downloads/'):
            raise ValueError('unknown vendor input')
    expected = set(software.config()['downloads'])
    actual = {r['output'].removeprefix('downloads/') for r in manifest['files'] if r['kind'] == 'download'}
    if actual != expected or {'buildroot-source', 'opensbi-source'} - seen:
        raise ValueError('incomplete vendor input set')
    return manifest


def stage(output):
    manifest = verify()
    output = software.output_path(output)
    if output.exists():
        raise ValueError('output must be fresh; previous attempts are preserved')
    cfg = software.config()
    output.mkdir(parents=True)
    for row in manifest['files']:
        source = VENDOR / row['file']
        target = output / row['output']
        if row['kind'] == 'git-bundle':
            software.run(['git', 'clone', '--no-checkout', str(source), str(target)], timeout=180,
                         log=output / (target.name + '-clone.log'))
            software.run(['git', '-C', str(target), 'checkout', '--detach', row['commit']], timeout=60,
                         log=output / (target.name + '-checkout.log'))
            software.run(['git', '-C', str(target), 'remote', 'remove', 'origin'])
            software.check_pinned_source(output, target.name.removesuffix('-source'), cfg)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            if software.sha(target) != row['sha256']:
                raise ValueError('input changed during staging')
    record = {'commit': cfg['buildroot']['commit'], 'recipe_sha256': cfg['buildroot']['inputs_sha256'],
              'network': False, 'compiled_outputs_imported': False,
              'downloads': [dict(path=r['output'].removeprefix('downloads/'), bytes=r['bytes'],
                                 sha256=r['sha256'], upstream_hashes=r.get('upstream_hashes', []))
                            for r in manifest['files'] if r['kind'] == 'download']}
    (output / 'input-manifest.json').write_text(json.dumps(record, indent=2) + '\n')
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('verify', 'stage'))
    parser.add_argument('--output', type=Path)
    parser.add_argument('--profile', help=argparse.SUPPRESS)  # retired selector (#102): refused, never remapped
    args = parser.parse_args()
    if args.profile is not None:
        parser.exit(1, f'--profile {args.profile}: {software.RETIRED_PROFILE}\n')
    if args.action == 'stage' and args.output is None:
        parser.error('stage requires an explicit fresh --output below workdir/')
    try:
        result = verify() if args.action == 'verify' else stage(args.output)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, str(error) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
