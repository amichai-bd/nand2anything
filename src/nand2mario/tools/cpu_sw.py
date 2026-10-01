#!/usr/bin/env python3
"""Build original LR35902 direct-entry programs using only local Python tools."""
import argparse
import json
from pathlib import Path
import sys

if __package__:
    from .sw.assembler import assemble
    from .sw.linker import link
    from .sw.package import package
    from .sw.expressions import AssemblyError
else:
    from sw.assembler import assemble
    from sw.linker import link
    from sw.package import package
    from sw.expressions import AssemblyError

ROOT = Path(__file__).resolve().parents[3]


def output_path(path, directory=False):
    """Reject existing links/special files before creating any output artifact."""
    path = Path(path).absolute()
    for ancestor in reversed(path.parents):
        if ancestor.is_symlink() or (ancestor.exists() and not ancestor.is_dir()):
            raise ValueError('output ancestors must be directories, not symlinks')
    if path.is_symlink():
        raise ValueError('output must not be a symlink')
    if path.exists() and not (path.is_dir() if directory else path.is_file()):
        raise ValueError('output has an incompatible file type')
    resolved = path.resolve()
    if not resolved.is_relative_to(ROOT / 'workdir') or resolved == ROOT / 'workdir':
        raise ValueError('output must be below repository workdir')
    return resolved


def build(sources, layout, entry, output, dry_run=False):
    sources = [Path(s).resolve() for s in sources]
    output = output_path(output, directory=True)
    if not sources or len({p.stem for p in sources}) != len(sources):
        raise ValueError('sources require unique unit names (filename stems)')
    for source in sources:
        if not source.is_file() or not source.is_relative_to(ROOT):
            raise ValueError('source must be a local repository file')
    # Validate every destination before any mkdir/write, including dry-run.
    names = ['program.gb', 'map.json', 'symbols.json', 'listing.json']
    names.extend(source.stem + '.object.json' for source in sources)
    for name in names:
        output_path(output / name)
    layout_data = json.loads(Path(layout).read_text())
    unit, separator, symbol = entry.partition('::')
    if not separator or not unit or not symbol:
        raise ValueError('entry must be unit::symbol')
    # Dry-run performs assembly/link validation too; no generated prelude needed.
    prelude = ROOT / 'src/nand2mario/sw/cpu/interfaces.inc'
    objects = [(source.stem, assemble(source, ROOT, prelude)) for source in sources]
    linked = link(objects, layout_data, {'unit': unit, 'symbol': symbol})
    image = package(linked, 'CPU SMOKE', 1)
    plan = {'sources': [str(p.relative_to(ROOT)) for p in sources],
            'entry': entry, 'bytes': len(image), 'output': str(output),
            'dry_run': dry_run}
    if not dry_run:
        output.mkdir(parents=True, exist_ok=True)
        (output / 'program.gb').write_bytes(image)
        for name, obj in objects:
            (output / (name + '.object.json')).write_text(json.dumps(obj, indent=2) + '\n')
        for name in ('map', 'symbols', 'listing'):
            (output / (name + '.json')).write_text(json.dumps(linked[name], indent=2) + '\n')
    return plan


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', action='append', required=True,
                        help='local assembly file; repeat for multiple units')
    parser.add_argument('--layout', required=True, help='version-one section layout JSON')
    parser.add_argument('--entry', required=True, help='entry as unit::symbol')
    parser.add_argument('--output', required=True, help='directory below repository workdir')
    parser.add_argument('--dry-run', action='store_true', help='validate and print plan without writing')
    args = parser.parse_args(argv)
    try:
        print(json.dumps(build(args.source, args.layout, args.entry, args.output, args.dry_run), indent=2))
        return 0
    except AssemblyError as error:
        print(json.dumps(error.diagnostic), file=sys.stderr)
    except (OSError, ValueError) as error:
        print(f'error: {error}', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
