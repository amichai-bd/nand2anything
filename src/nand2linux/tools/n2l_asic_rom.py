"""Fail-closed, image-bound ROM INIT hook for the full Linux ASIC hierarchy.

The pinned slang frontend drops $readmemh, so canonicalization must bind the
validated image before any memory optimization. No RTL or read pipeline changes.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/build'))
import rom_image

TOP = 'n2l_asic_core'
CELL = 'u_n2l_soc.gen_boot_rom.u_n2l_boot_rom.u_rom.memory'
GEOMETRY = {'WIDTH': 128, 'SIZE': 256, 'ABITS': 8, 'OFFSET': 0,
            'RD_PORTS': 1, 'WR_PORTS': 0}


def image_bits(image: Path, expected_sha256: str):
    if hashlib.sha256(image.read_bytes()).hexdigest() != expected_sha256:
        raise ValueError('ROM image changed after validated binding generation')
    words = rom_image.parse_hex_file(image, 128, 256).words
    # Yosys INIT packs address zero into the least-significant 128 bits.
    return ''.join(f'{word:0128b}' for word in reversed(words))


def rom_cell(design):
    try:
        cell = design['modules'][TOP]['cells'][CELL]
        params = cell['parameters']
        if cell['type'] != '$mem_v2' or any(int(params[key], 2) != value
                                            for key, value in GEOMETRY.items()):
            raise ValueError('ROM must be the exact read-only 256 x 128 memory')
        if params['MEMID'] != '\\' + CELL:
            raise ValueError('ROM MEMID differs from its full hierarchical identity')
        if len(params['INIT']) != 32768:
            raise ValueError('ROM INIT width differs from 32768 bits')
        return cell
    except (KeyError, TypeError) as error:
        raise ValueError('missing exact Linux ASIC boot ROM hierarchy/parameters') from error


def verify(design, bits, *, before=None, unbound=False):
    cell = rom_cell(design)
    init = cell['parameters']['INIT']
    if unbound:
        if init not in ('x' * 32768, bits):
            raise ValueError('unbound ROM has unexpected partial or conflicting initialization')
    elif init != bits:
        raise ValueError('ROM INIT differs from the validated image (all 256 words checked)')
    if before is not None:
        expected = copy.deepcopy(before)
        rom_cell(expected)['parameters']['INIT'] = bits
        if design != expected:
            raise ValueError('binding changed design state other than the selected ROM INIT')
    return {'rom_words_checked': 256, 'rom_bits_checked': 32768,
            'only_rom_init_changed': before is not None}


def tcl_word(value):
    value = str(value)
    if any(c in value for c in '{}\\\n\r'):
        raise ValueError('unsupported Tcl path character')
    return '{' + value + '}'


def emit_binding(image: Path, output: Path):
    """Caller must validate current-source boot provenance first."""
    image, output = image.resolve(), output.resolve()
    if not output.is_relative_to(ROOT / 'workdir'):
        raise ValueError('ROM binding output must be under this worktree workdir/')
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    bits = image_bits(image, digest)
    output.mkdir(parents=True, exist_ok=True)
    helper = Path(__file__).resolve()
    selection = tcl_word(TOP + '/c:' + CELL)
    command = (f'exec python3 {tcl_word(helper)} --image {tcl_word(image)} '
               f'--sha256 {digest}')
    # Keep before/after snapshots as the exhaustive, independently parsed proof.
    text = f'''# Generated only from a validated n2l_boot_build.py product; SHA256 {digest}
# ORFS SYNTH_CANONICALIZE_TCL: run before opt_clean and memory optimization.
set n2l_rom_dir [file dirname [file normalize [info script]]]
yosys flatten
yosys proc
yosys memory_collect
yosys select -assert-count 1 {selection}
yosys write_json $n2l_rom_dir/rom-before.json
{command} --design $n2l_rom_dir/rom-before.json --unbound >@ stdout 2>@ stderr
yosys setparam -set INIT 32768'h{int(bits, 2):08192x} {selection}
yosys write_json $n2l_rom_dir/rom-after.json
{command} --design $n2l_rom_dir/rom-after.json --before $n2l_rom_dir/rom-before.json >@ stdout 2>@ stderr
'''
    path = output / 'bind-rom.tcl'
    if path.exists() and path.read_text() != text:
        raise ValueError('refusing to replace a different ROM binding; choose a fresh output')
    path.write_text(text)
    return {'hook': 'SYNTH_CANONICALIZE_TCL', 'path': str(path),
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'verifier': str(helper.relative_to(ROOT)),
            'verifier_sha256': hashlib.sha256(helper.read_bytes()).hexdigest(),
            'image_sha256': digest, 'memory': TOP + '/' + CELL,
            'geometry': GEOMETRY,
            'proof': ['rom-before.json', 'rom-after.json']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--design', type=Path, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--before', type=Path)
    group.add_argument('--unbound', action='store_true')
    args = parser.parse_args()
    try:
        bits = image_bits(args.image, args.sha256)
        result = verify(json.loads(args.design.read_text()), bits,
                        before=json.loads(args.before.read_text()) if args.before else None,
                        unbound=args.unbound)
        print(json.dumps(result, sort_keys=True))
    except (OSError, ValueError) as error:
        parser.exit(1, f'n2l_asic_rom: {error}\n')


if __name__ == '__main__':
    main()
