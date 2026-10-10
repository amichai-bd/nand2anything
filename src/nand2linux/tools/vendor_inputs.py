#!/usr/bin/env python3
"""Verify or stage the project's pinned public software without network access."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import linux_software as software

VENDOR = software.PROJECT / 'sw/third_party'


def lfs_media(root):
    result = subprocess.run(['git', '-C', str(root), 'lfs', 'env'],
                            capture_output=True, text=True, timeout=10)
    media = next((line.removeprefix('LocalMediaDir=') for line in result.stdout.splitlines()
                  if line.startswith('LocalMediaDir=')), None)
    if result.returncode or not media or not Path(media).is_absolute():
        raise ValueError('cannot locate shared LFS store; run git lfs install and git lfs fetch')
    return Path(media).resolve()


def source_path(root, row):
    """Resolve a checked-out input or its exact pointer in Git's shared LFS store."""
    path = root / row['file']
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('vendor source escapes project')
    if not path.is_file() or path.stat().st_size > 1024:
        return path
    pointer = re.fullmatch(
        rb'version https://git-lfs.github.com/spec/v1\n'
        rb'oid sha256:([0-9a-f]{64})\nsize ([0-9]+)\n', path.read_bytes())
    if pointer is None:
        return path
    digest, size = pointer.groups()
    digest = digest.decode('ascii')
    if digest != row['sha256'] or int(size) != row['bytes']:
        raise ValueError('LFS pointer differs from vendor manifest')
    store = lfs_media(root)
    source = store / digest[:2] / digest[2:4] / digest
    if any(p.is_symlink() for p in (source, source.parent, source.parent.parent)):
        raise ValueError('shared LFS source escapes store')
    return source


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
        path = source_path(root, row)
        if not path.is_file() or path.stat().st_size != row['bytes'] or software.sha(path) != row['sha256']:
            raise ValueError(f'vendor bytes missing or changed: {row["file"]}; '
                             'run git lfs fetch to populate the shared store; '
                             'git lfs checkout src/nand2linux/sw/third_party optionally materializes this worktree')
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


def tag_release(source, commit, tag, log=None):
    """Recreate the pinned release tag the vendored bundle lacks (it carries only HEAD).

    Buildroot's setlocalversion and OpenSBI's Makefile take their version from a plain
    `git describe`, which needs an annotated tag; without it they fall back to `-g<commit>`
    or an empty string and the rebuilt bytes differ from a tagged checkout. The tag date is
    the commit's own, so staging stays deterministic.
    """
    if not re.fullmatch(r'v?[0-9][0-9A-Za-z.]*', tag):
        raise ValueError(f'unexpected release tag: {tag!r}')
    git = ['git', '-C', str(source)]
    # The bundle omits the commit's parents, so read its committer stamp from the object itself.
    committer = [line for line in software.run(git + ['cat-file', 'commit', commit]).splitlines()
                 if line.startswith('committer ')]
    date = ' '.join(committer[0].split()[-2:]) if committer else None
    if not date or not re.fullmatch(r'[0-9]+ [+-][0-9]{4}', date):
        raise ValueError('pinned commit has no readable committer date')
    software.run(['env', f'GIT_COMMITTER_DATE={date}', *git, '-c', 'user.name=nand2anything vendor stage',
                  '-c', 'user.email=vendor-stage@localhost', 'tag', '-a', tag, '-m',
                  f'{tag}: recreated at the pinned commit (the vendored bundle carries no tags)', commit],
                 log=log)
    described = software.run(git + ['describe']).strip()
    if described != tag:
        raise ValueError(f'staged source describes as {described!r}, not the pinned tag {tag!r}')


def stage(output):
    manifest = verify()
    output = software.output_path(output)
    if output.exists():
        raise ValueError('output must be fresh; previous attempts are preserved')
    cfg = software.config()
    output.mkdir(parents=True)
    for row in manifest['files']:
        source = source_path(VENDOR, row)
        target = output / row['output']
        if row['kind'] == 'git-bundle':
            software.run(['git', 'clone', '--no-checkout', str(source), str(target)], timeout=180,
                         log=output / (target.name + '-clone.log'))
            software.run(['git', '-C', str(target), 'checkout', '--detach', row['commit']], timeout=60,
                         log=output / (target.name + '-checkout.log'))
            software.run(['git', '-C', str(target), 'remote', 'remove', 'origin'])
            kind = target.name.removesuffix('-source')
            tag_release(target, row['commit'], cfg[kind]['tag'], log=output / (target.name + '-tag.log'))
            software.check_pinned_source(output, kind, cfg)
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
    parser.add_argument('--profile', help=argparse.SUPPRESS)  # unsupported selector: refused, never remapped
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
