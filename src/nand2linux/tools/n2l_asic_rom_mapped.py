"""Extract the exact final mapped Linux ROM cone without optimizing it.

This is a cut-boundary proof:
address arbitration, boot-record overlays and complete SoC boot are outside it.
Only the exact canonicalization-proven 8-bit address and clock are cut inputs.
No RTL ROM or newly synthesized ROM is substituted for the mapped cell cone.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
import subprocess
import signal
from pathlib import Path
import re
import sys

TOP = 'n2l_asic_core'
PREFIX = 'u_n2l_soc.gen_boot_rom.u_n2l_boot_rom'
ALIASES = {'clk_i': 'clk', 'address_i': PREFIX + '.pick_idx',
           'read_data_o': PREFIX + '.rom_line_Q2H'}
WIDTHS = {'clk_i': 1, 'address_i': 8, 'read_data_o': 128}
# These are Yosys primitives produced by read_liberty, not hand-coded models.
# Unsupported state/tri-state/blackbox functions are rejected, never guessed.
MODEL_PRIMITIVES = {'$_NOT_', '$_AND_', '$_OR_', '$_XOR_', '$_DFF_PN0_'}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(data)
    return h.hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def exact_boundaries(module):
    result = {}
    for port, alias in ALIASES.items():
        require(alias in module['netnames'], f'missing exact boundary alias: {alias}')
        net = module['netnames'][alias]
        bits = net['bits']
        require(len(bits) == WIDTHS[port] and not net.get('offset', 0)
                and not net.get('upto', 0), f'boundary width/order drift: {alias}')
        require(all(type(b) is int or b in ('0', '1') for b in bits),
                f'unknown boundary bit: {alias}')
        result[port] = {'alias': alias, 'bits': bits}
    inputs = result['clk_i']['bits'] + result['address_i']['bits']
    require(all(type(b) is int for b in inputs) and len(set(inputs)) == 9,
            'clock/address cut must contain nine distinct nonconstant nets')
    require(not set(inputs).intersection(result['read_data_o']['bits']),
            'input/output cut overlap')
    return result


def validate_model(name, model):
    require(not model.get('attributes', {}).get('blackbox'), f'blackbox model: {name}')
    require(not model.get('processes') and not model.get('memories'),
            f'unlowered model: {name}')
    primitives = {c['type'] for c in model.get('cells', {}).values()}
    require(primitives <= MODEL_PRIMITIVES,
            f'unsupported Liberty model primitives in {name}: {primitives - MODEL_PRIMITIVES}')
    driven = {b for c in model.get('cells', {}).values()
              for p, bs in c['connections'].items()
              if c['port_directions'][p] == 'output' for b in bs}
    inputs = {b for p in model['ports'].values()
              if p['direction'] == 'input' for b in p['bits']}
    for p, port in model['ports'].items():
        require(port['direction'] in ('input', 'output'), f'inout model pin: {name}.{p}')
        if port['direction'] == 'output':
            require(all(b in ('0', '1') or b in driven or b in inputs for b in port['bits']),
                    f'missing Liberty output function: {name}.{p}')
    return '$_DFF_PN0_' in primitives


def extract(design, models):
    require(TOP in design['modules'], 'missing exact top')
    module = design['modules'][TOP]
    require(not module.get('processes') and not module.get('memories'), 'unmapped top state')
    boundary = exact_boundaries(module)
    cut = {b for p in ('clk_i', 'address_i') for b in boundary[p]['bits']}
    drivers = defaultdict(list)
    for name, cell in module['cells'].items():
        directions = cell.get('port_directions', {})
        require(set(directions) == set(cell['connections']), f'unknown pin direction: {name}')
        for pin, bits in cell['connections'].items():
            require(directions[pin] in ('input', 'output'), f'inout or unknown pin: {name}.{pin}')
            if directions[pin] == 'output':
                for bit in bits:
                    if type(bit) is int:
                        drivers[bit].append((name, pin))
    selected, visited, pending, stateful = {}, set(), list(boundary['read_data_o']['bits']), []
    used_inputs = set()
    while pending:
        bit = pending.pop()
        require(type(bit) is int or bit in ('0', '1'), f'unknown cone net: {bit}')
        if bit in cut:
            used_inputs.add(bit)
            continue
        if type(bit) is not int or bit in visited:
            continue
        visited.add(bit)
        require(len(drivers[bit]) == 1, f'missing/multiple driver for net {bit}: {drivers[bit]}')
        name, _ = drivers[bit][0]
        if name in selected:
            continue
        cell = module['cells'][name]
        kind = cell['type']
        require(kind in models and kind.startswith('sg13g2_'), f'unsupported mapped cell: {kind}')
        model = models[kind]
        sequential = validate_model(kind, model)
        require(not cell.get('parameters'), f'parameterized mapped cell: {name}')
        required_inputs = {p for p, d in model['ports'].items() if d['direction'] == 'input'}
        require(required_inputs <= set(cell['connections']) <= set(model['ports']),
                f'missing/extra cell pin: {name}')
        # A final Verilog instance may omit an unused output (e.g. Q_N).
        # Preserve that omission exactly; never omit or invent an input.
        for pin, bits in cell['connections'].items():
            port = model['ports'][pin]
            require(cell['port_directions'][pin] == port['direction']
                    and (len(bits) == len(port['bits']) or (port['direction'] == 'output' and not bits)),
                    f'cell pin schema differs from Liberty: {name}.{pin}')
            require(all(type(b) is int or b in ('0', '1') for b in bits), f'unknown connection: {name}.{pin}')
            if port['direction'] == 'input':
                pending.extend(bits)
            else:
                require(all(type(b) is int and b not in cut for b in bits),
                        f'cell output drives a constant or cut input: {name}.{pin}')
                for b in bits:
                    require(drivers[b] == [(name, pin)], f'multiple selected output drivers: {name}.{pin}')
        if sequential:
            # Pin semantics and edge polarity come from Yosys's Liberty model.
            for ff in model['cells'].values():
                if ff['type'] != '$_DFF_PN0_':
                    continue
                cbit = ff['connections']['C']
                cpins = [p for p, d in model['ports'].items()
                         if d['direction'] == 'input' and d['bits'] == cbit]
                require(len(cpins) == 1 and cell['connections'][cpins[0]] == boundary['clk_i']['bits'],
                        f'storage clock not exact positive-edge ROM clock: {name}')
            stateful.append(name)
        selected[name] = cell
    require(stateful, 'ROM cone has no supported positive-edge storage')
    require(used_inputs == cut, f'unused/missing boundary inputs: {sorted(cut - used_inputs)}')
    return {'top': TOP, 'boundary': boundary, 'cells': dict(sorted(selected.items())),
            'cell_types': dict(sorted(Counter(c['type'] for c in selected.values()).items())),
            'stateful_cells': sorted(stateful), 'cut_inputs': sorted(cut),
            'claim': 'exhaustive zero-delay mapped ROM cut-boundary contents and clock behavior only'}


def verilog(cone):
    def bit(b):
        return f'n_{b}' if type(b) is int else "1'b" + b
    def bus(bs):
        if not bs:
            return ''
        return '{' + ', '.join(bit(b) for b in reversed(bs)) + '}' if len(bs) > 1 else bit(bs[0])
    def ident(value):
        require(not re.search(r'\s', value), 'whitespace in Verilog identifier')
        return '\\' + value + ' '
    nets = {b for cell in cone['cells'].values() for bs in cell['connections'].values()
            for b in bs if type(b) is int}
    nets |= {b for p in cone['boundary'].values() for b in p['bits'] if type(b) is int}
    lines = ['// Exact cell/pin/bit extraction; no logic optimization or resynthesis.',
             'module n2l_mapped_rom_cone(input wire clk_i, input wire [7:0] address_i,',
             '  output wire [127:0] read_data_o);']
    lines += [f'  wire n_{b};' for b in sorted(nets)]
    for port in ('clk_i', 'address_i'):
        for i, b in enumerate(cone['boundary'][port]['bits']):
            rhs = port if port == 'clk_i' else f'{port}[{i}]'
            lines.append(f'  assign {bit(b)} = {rhs};')
    lines.append(f"  assign read_data_o = {bus(cone['boundary']['read_data_o']['bits'])};")
    for name, cell in cone['cells'].items():
        pins = ', '.join(f'.{ident(p)}({bus(bs)})' for p, bs in sorted(cell['connections'].items()))
        lines.append(f"  {ident(cell['type'])}{ident(name)}({pins});")
    return '\n'.join(lines + ['endmodule', ''])


def verify_emitted(cone, readback):
    """Independently re-read emitted Verilog and check exact original bit IDs."""
    module = readback['modules']['n2l_mapped_rom_cone']
    require(set(module['cells']) == set(cone['cells']), 'emitted cell set differs')
    translation = {}
    for alias, net in module['netnames'].items():
        if re.fullmatch(r'n_[0-9]+', alias):
            require(len(net['bits']) == 1 and type(net['bits'][0]) is int,
                    'emitted original-net alias is not a scalar wire')
            original = int(alias[2:])
            actual = net['bits'][0]
            require(actual not in translation or translation[actual] == original,
                    'emitted distinct original nets became aliased')
            translation[actual] = original
    def restore(bits):
        return [translation[b] if type(b) is int else b for b in bits]
    for name, original in cone['cells'].items():
        actual = module['cells'][name]
        require(actual['type'] == original['type'] and actual.get('parameters', {}) == original.get('parameters', {}),
                f'emitted cell type/parameters differ: {name}')
        require(actual['port_directions'] == original['port_directions'], f'emitted pin directions differ: {name}')
        require({p: restore(bs) for p, bs in actual['connections'].items()} == original['connections'],
                f'emitted cell pin/bit connections differ: {name}')
    require(set(module['ports']) == set(WIDTHS), 'emitted boundary ports differ')
    for name in WIDTHS:
        require(restore(module['ports'][name]['bits']) == cone['boundary'][name]['bits'],
                f'emitted boundary bit mapping differs: {name}')
    return {'status': 'pass', 'cells_compared': len(cone['cells']),
            'boundary_bits_compared': sum(WIDTHS.values()), 'original_net_aliases': len(translation)}


def canonical_boundary(path, words=None):
    """Check exact original ROM memory and its output register, without parsing all RTLIL."""
    names = {'memory': '\\' + PREFIX + '.u_rom.memory',
             'register': '$flatten\\u_n2l_soc.\\gen_boot_rom.u_n2l_boot_rom.\\u_rom.$driver$read_data_o'}
    blocks, active = {}, None
    with Path(path).open() as stream:
        for line in stream:
            stripped = line.strip()
            if stripped.startswith('cell '):
                for role, name in names.items():
                    if stripped.split(maxsplit=2)[2] == name:
                        require(role not in blocks, 'duplicate canonical ROM identity')
                        active = role
                        blocks[role] = [stripped]
            elif active:
                blocks[active].append(stripped)
                if stripped == 'end':
                    active = None
    require(set(blocks) == set(names), 'missing exact canonical ROM/register')
    mem, reg = blocks['memory'], blocks['register']
    require(mem[0] == 'cell $mem_v2 ' + names['memory'], 'canonical ROM cell type changed')
    require(reg[0] == 'cell $dff ' + names['register'], 'canonical ROM register type changed')
    def value(block, key):
        values = [x.split(' ', 2)[2] for x in block if x.startswith(key + ' ')]
        require(len(values) == 1, f'missing/duplicate canonical field {key}')
        return values[0]
    require(value(mem, 'connect \\RD_ADDR') == '\\' + ALIASES['address_i'], 'canonical address alias mismatch')
    require(value(mem, 'connect \\RD_DATA') == value(reg, 'connect \\D'), 'canonical ROM/register disconnect')
    require(value(reg, 'connect \\Q') == '\\' + ALIASES['read_data_o'], 'canonical output alias mismatch')
    require(value(reg, 'connect \\CLK') == '\\' + ALIASES['clk_i'], 'canonical clock alias mismatch')
    require(value(reg, 'parameter \\CLK_POLARITY') == '1'
            and value(reg, 'parameter \\WIDTH') == '128', 'canonical register semantics changed')
    for field, expected in [('WIDTH', '128'), ('SIZE', '256'), ('ABITS', '8'), ('WR_PORTS', '0'), ('RD_PORTS', '1')]:
        require(value(mem, 'parameter \\' + field) == expected, f'canonical geometry mismatch: {field}')
    require(value(mem, 'parameter \\RD_CLK_ENABLE') == "1'0"
            and value(mem, 'connect \\RD_EN') == "1'1"
            and value(mem, 'connect \\RD_ARST') == "1'0"
            and value(mem, 'connect \\RD_SRST') == "1'0", 'canonical ROM read controls changed')
    init = value(mem, 'parameter \\INIT')
    require(init.startswith("32768'") and len(init[6:]) == 32768
            and set(init[6:]) <= {'0', '1'}, 'canonical ROM INIT is not fully defined')
    if words is not None:
        require(init[6:] == ''.join(f'{w:0128b}' for w in reversed(words)),
                'canonical ROM INIT differs from validated producer image')
    return {'blocks': {role: [line for line in block if not line.startswith('parameter \\INIT ')]
                       for role, block in blocks.items()},
            'init_sha256': hashlib.sha256(init[6:].encode()).hexdigest(),
            'image_bits_checked': 32768 if words is not None else 0}


def expected_image(root, prepared):
    p = json.loads(prepared.read_text())
    binding = prepared.parent / 'rom/bind-rom.tcl'
    require(sha(binding) == p['generated_sha256']['rom/bind-rom.tcl'], 'prepared ROM binding changed')
    match = re.fullmatch(r'# Generated only from a validated n2l_boot_build.py product; SHA256 ([0-9a-f]{64})',
                         binding.read_text().splitlines()[0])
    require(match is not None, 'missing validated image binding')
    image = Path(p['boot']) / 'n2l_boot_rom.hex'
    require(sha(image) == match[1], 'validated ROM image changed')
    sys.path.insert(0, str(root / 'tools/build'))
    import rom_image
    words = rom_image.parse_hex_file(image, 128, 256).words
    return words, {'path': str(image), 'sha256': sha(image), 'binding_sha256': sha(binding),
                   'prepared_sha256': sha(prepared)}


def gatesim_command(root, cone, models, output, verilator, test_module):
    """Reuse the repository's one supported simulator driver, with exact inputs."""
    root, output = Path(root).resolve(), Path(output).resolve()
    require(output.is_relative_to(root / 'workdir'), 'simulation output must be below workdir')
    return [sys.executable, str(root / 'tools/build/cocotb_driver.py'),
            '--action', 'test', '--top', 'n2l_mapped_rom_cone',
            '--test-module', test_module, '--testcase', 'exhaustive_contents_and_clock',
            '--seed', '593', '--clock-hz', '25000000', '--max-cycles', '131585',
            '--verilator', str(verilator), '--timescale', '1ns/1ps',
            '--build-dir', str(output / 'build'), '--test-dir', str(output / 'test'),
            '--results', str(output / 'test/results.xml'),
            '--build-log', str(output / 'build.log'), '--test-log', str(output / 'test.log'),
            '--source', str(output / 'generated.vlt'),
            '--source', str(Path(models).resolve()), '--source', str(Path(cone).resolve())]


def _run_driver(argv, *, cwd, env, timeout, terminate_grace=2):
    """Bound the whole owned driver process group; always reap the driver."""
    require(timeout > 0 and terminate_grace >= 0, 'driver timeout/grace must be positive')
    process = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, start_new_session=True)
    timed_out = False
    signals_sent = []

    def signal_group(sig):
        try:
            os.killpg(process.pid, sig)
            signals_sent.append(sig.name)
        except ProcessLookupError:
            pass

    try:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            signal_group(signal.SIGTERM)
            try:
                process.communicate(timeout=terminate_grace)
            except subprocess.TimeoutExpired:
                pass
            # The driver may have exited while a compiler grandchild that
            # redirects its own output survives. Kill the remaining group even
            # if communicate() already returned, then reap our direct child.
            signal_group(signal.SIGKILL)
            stdout, stderr = process.communicate()
    except BaseException:
        signal_group(signal.SIGKILL)
        process.communicate()
        raise
    result = subprocess.CompletedProcess(argv, 124 if timed_out else process.returncode,
                                         stdout, stderr)
    return result, {'timed_out': timed_out, 'driver_returncode': process.returncode,
                    'owned_process_group': process.pid, 'signals_sent': signals_sent,
                    'driver_reaped': process.poll() is not None}


def run_gatesim(root, cone, models, expected, output, verilator, *, timeout=600,
                test_module='src.nand2linux.dv.other.test_n2l_asic_rom_mapped'):
    """Run only the generated cone; Liberty models/netlist get exact-file lint exclusions.

    This mirrors tools/asic/asic.py. Product RTL is not present in these sources.
    The caller separately validates original artifact binding and cone readback.
    """
    root, output = Path(root).resolve(), Path(output).resolve()
    require(output.is_relative_to(root / 'workdir'), 'simulation output must be below workdir')
    output.mkdir(parents=True, exist_ok=False)
    cone, models, expected = map(lambda p: Path(p).resolve(), (cone, models, expected))
    before = {str(p): sha(p) for p in (cone, models, expected)}
    (output / 'generated.vlt').write_text('`verilator_config\n' +
        ''.join(f'lint_off -file "{p}"\n' for p in (models, cone)))
    argv = gatesim_command(root, cone, models, output, verilator, test_module)
    env = dict(os.environ, MAPPED_ROM_EXPECTED=str(expected),
               MAPPED_ROM_COVERAGE=str(output / 'coverage.json'))
    result, lifecycle = _run_driver(argv, cwd=root, env=env, timeout=timeout)
    (output / 'driver.log').write_text(result.stdout + result.stderr)
    record = {'driver': 'tools/build/cocotb_driver.py', 'argv': argv,
              'exit_code': result.returncode, 'compile_jobs': 2, 'input_sha256': before,
              **lifecycle, 'timeout_seconds': timeout,
              'inputs_unchanged': before == {str(p): sha(p) for p in (cone, models, expected)}}
    (output / 'run.json').write_text(json.dumps(record, indent=2) + '\n')
    require(record['inputs_unchanged'], 'simulation inputs changed during run')
    require(not lifecycle['timed_out'], f'mapped ROM test exceeded recommended {timeout}s bound; rerun with a larger timeout')
    require(result.returncode == 0, f'mapped ROM behavioral test failed: {output / "test.log"}')
    coverage = json.loads((output / 'coverage.json').read_text())
    require(coverage['status'] == 'pass' and coverage['distinct_image_bits'] == 32768
            and coverage['distinct_ordered_address_pairs'] == 65536, 'incomplete mapped ROM coverage')
    return coverage


def create_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    extraction = commands.add_parser('extract', help='extract exact cells/pins from no-opt final readback')
    for name in ('root', 'prepared', 'canonical', 'netlist', 'readback', 'models', 'output'):
        extraction.add_argument('--' + name, type=Path, required=True)
    extraction.add_argument('--netlist-sha256', required=True)
    extraction.add_argument('--readback-sha256', required=True)
    emitted = commands.add_parser('verify-emitted', help='compare emitted cone readback to the exact manifest')
    for name in ('root', 'manifest', 'readback', 'output'):
        emitted.add_argument('--' + name, type=Path, required=True)
    simulation = commands.add_parser('simulate', help='run the cone through the unchanged shared simulator driver')
    for name in ('root', 'cone', 'models', 'expected', 'output', 'verilator'):
        simulation.add_argument('--' + name, type=Path, required=True)
    simulation.add_argument('--timeout-seconds', type=int, default=600)
    return parser


def main(argv=None):
    parser = create_parser()
    args = parser.parse_args(argv)
    try:
        require(args.output.resolve().is_relative_to(args.root.resolve() / 'workdir'),
                'output must be under workdir')
        if args.command == 'extract':
            args.output.mkdir(parents=True, exist_ok=False)
            require(sha(args.netlist) == args.netlist_sha256, 'netlist digest mismatch')
            require(sha(args.readback) == args.readback_sha256, 'readback digest mismatch')
            words, expected = expected_image(args.root, args.prepared)
            binding = canonical_boundary(args.canonical, words)
            cone = extract(json.loads(args.readback.read_text()), json.loads(args.models.read_text())['modules'])
            cone['provenance'] = {'netlist': str(args.netlist), 'netlist_sha256': sha(args.netlist),
                                  'readback': str(args.readback), 'readback_sha256': sha(args.readback),
                                  'models_json': str(args.models), 'models_json_sha256': sha(args.models),
                                  'canonical_sha256': sha(args.canonical), 'canonical_boundary': binding,
                                  'expected_image': expected, 'helper_sha256': sha(Path(__file__))}
            (args.output / 'cone.json').write_text(json.dumps(cone, indent=2) + '\n')
            (args.output / 'cone.v').write_text(verilog(cone))
            (args.output / 'expected.json').write_text(json.dumps([f'{w:032x}' for w in words]) + '\n')
            require(sha(args.netlist) == args.netlist_sha256 and sha(args.readback) == args.readback_sha256,
                    'source artifacts changed during extraction')
            result = {'status': 'extracted', 'cells': len(cone['cells']), 'cell_types': cone['cell_types'],
                      'stateful_cells': len(cone['stateful_cells']), 'boundary': cone['boundary']}
        elif args.command == 'verify-emitted':
            require(not args.output.exists(), 'emission receipt already exists; choose a fresh output')
            before = {'manifest_sha256': sha(args.manifest), 'readback_sha256': sha(args.readback)}
            result = verify_emitted(json.loads(args.manifest.read_text()), json.loads(args.readback.read_text()))
            require(before == {'manifest_sha256': sha(args.manifest), 'readback_sha256': sha(args.readback)},
                    'emission verification inputs changed')
            result.update(before)
            result['status'] = 'verified-emitted'
            result['scope'] = 'exact emitted cone cell/pin/bit identity only'
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, indent=2) + '\n')
        else:
            coverage = run_gatesim(args.root, args.cone, args.models, args.expected,
                                   args.output, args.verilator, timeout=args.timeout_seconds)
            result = {'status': 'simulated', 'coverage': coverage,
                      'scope': 'behavioral run only; composite mapped proof also requires provenance and negative controls'}
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, KeyError, OSError, TypeError) as error:
        parser.exit(1, f'n2l_asic_rom_mapped: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
