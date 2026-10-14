"""Describe the full padless Linux core and hash its complete elaboration inputs.

A fixture receipt is explicitly structural-only. A product receipt requires the
existing boot producer validation; neither receipt qualifies technology mapping,
timing, power, physical behavior or Linux boot.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'src/nand2linux/tools'))
import n2l_quartus as board
import n2l_asic_rom as rom_binding

CONFIG = ROOT / 'src/nand2linux/cfg/asic_core.json'
REMOVED = {'n2l_de2_115.sv', 'n2l_de2_115_pll.sv', 'n2a_jtag_virtual.sv'}
IHP_SOURCES = {
    'src/common/rtl/n2a_sync_ram.sv': 'src/common/rtl/n2a_sync_ram_ihp_edge.sv',
    'src/common/rtl/n2a_sdp_ram_portable.sv': 'src/common/rtl/n2a_sdp_ram_ihp_edge.sv',
    'src/common/rtl/n2a_tdp_ram_portable.sv': 'src/common/rtl/n2a_tdp_ram_ihp_edge.sv',
}


def profile(backend='portable'):
    """Fail closed if the board source closure has drifted from this adapter."""
    data = json.loads(CONFIG.read_text())
    qsf = board._repo_file(data['reference_qsf'])
    source_rows, _, _, _ = board._qsf_rows(qsf.read_text(), qsf.parent)
    expected = [name.replace('_intel.sv', '_portable.sv').replace(
        'n2a_sync_ram_portable.sv', 'n2a_sync_ram.sv')
        for name in source_rows if Path(name).name not in REMOVED]
    expected.append('src/nand2linux/rtl/other/n2l_asic_core.sv')
    if data['sources'] != expected or len(set(expected)) != len(expected):
        raise ValueError('ASIC sources differ from the explicit full board adaptation')
    for name in expected:
        board._repo_file(name)
    if backend not in ('portable', 'ihp'):
        raise ValueError('backend must be portable or ihp')
    if backend == 'ihp':
        data['sources'] = [IHP_SOURCES.get(name, name) for name in expected]
        for name in data['sources']:
            board._repo_file(name)
        data['backend'] = ('ihp edge sync/SDP/TDP; full-capacity portable dual-clock '
                           'VGA pixel replicas mapped to standard cells')
        data['macro_cell'] = 'RM_IHPSG13_2P_1024x16_c2_bm_bist'
        data['dc_fallback'] = {
            'source': 'src/common/rtl/n2a_sdp_ram_dc_portable.sv',
            'reason': 'cross-clock overlapping-access storage integrity is unqualified',
            'pixel_copies': 8, 'bits_per_copy': 8192, 'total_bits': 65536,
        }
    return data


def receipt(*, boot: Path | None = None, fixture_rom: Path | None = None,
            backend='portable', emit_rom_binding: Path | None = None):
    if (boot is None) == (fixture_rom is None):
        raise ValueError('select exactly one of current-source boot or structural fixture ROM')
    if emit_rom_binding is not None and boot is None:
        raise ValueError('ROM synthesis binding requires a validated product boot producer')
    data = profile(backend)
    sources = data['sources']
    headers = board.header_closure(sources)
    files = {name: board.digest(board._repo_file(name).read_bytes())
             for name in sources + headers}
    if boot is not None:
        owner = board.validate_cached(boot)
        image = boot / data['rom']['filename']
        boot_hashes = {name: board.digest(content) for name, content in owner['_files'].items()
                       if name.startswith('boot/')}
        purpose = 'current-source-boot-image'
    else:
        image = fixture_rom
        boot_hashes = {}
        purpose = 'structural-fixture-only'
    rom = data['rom']
    board.rom_image.parse_hex_file(image, rom['width_bits'], rom['depth'])
    result = {**data, 'purpose': purpose, 'headers': headers, 'file_sha256': files,
              'profile_sha256': board.digest(CONFIG.read_bytes()),
              'reference_qsf_sha256': board.digest(board._repo_file(data['reference_qsf']).read_bytes()),
              'rom_sha256': board.digest(image.read_bytes()), 'boot_sha256': boot_hashes,
              'qualification': 'unqualified: technology mapping and timing require separate evidence'}
    if emit_rom_binding is not None:
        result['rom_binding'] = rom_binding.emit_binding(image, emit_rom_binding)
        result['synthesis_eligible'] = True
    else:
        result['rom_binding'] = None
        result['synthesis_eligible'] = False
        result['synthesis_blocker'] = 'validated ROM canonicalization binding is required'
    encoded = json.dumps(result, sort_keys=True, separators=(',', ':')).encode()
    return {**result, 'closure_sha256': board.digest(encoded)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--sources', action='store_true', help='print ordered source paths')
    group.add_argument('--boot', type=Path, help='fresh n2l_boot_build.py output')
    group.add_argument('--fixture-rom', type=Path, help='structural-only complete 256x128 fixture')
    parser.add_argument('--backend', choices=('portable', 'ihp'), default='portable')
    parser.add_argument('--emit-rom-binding', type=Path,
                        help='emit validated ROM canonicalization hook under workdir/')
    args = parser.parse_args(argv)
    try:
        if args.sources:
            if args.emit_rom_binding:
                raise ValueError('--emit-rom-binding requires --boot')
            print('\n'.join(profile(args.backend)['sources']))
        else:
            print(json.dumps(receipt(boot=args.boot, fixture_rom=args.fixture_rom,
                                     backend=args.backend,
                                     emit_rom_binding=args.emit_rom_binding), indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f'n2l_asic_core: {error}\n')


if __name__ == '__main__':
    main()
