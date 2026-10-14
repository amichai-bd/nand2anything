"""Source-derived logical register selectors for the neutral full-SoC SDCs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

try:
    from .bindings import BindingError, require, sha256
except ImportError:
    from bindings import BindingError, require, sha256


def packed_fields(text, type_name):
    """Resolve a simple packed logic/enum struct; reject unsupported declarations."""
    text = re.sub(r'/\*[\s\S]*?\*/|//[^\n]*', '', text)
    enums = {}
    for match in re.finditer(r'typedef\s+enum\s+logic\s*\[(\d+):(\d+)\]\s*\{[^}]*\}\s*(\w+)\s*;', text):
        enums[match[3]] = abs(int(match[1]) - int(match[2])) + 1
    matches = re.findall(r'typedef\s+struct\s+packed\s*\{([^}]*)\}\s*' + re.escape(type_name) + r'\s*;', text)
    require(len(matches) == 1, f'Expected exactly one packed declaration {type_name}')
    fields = []
    for declaration in matches[0].split(';'):
        if not declaration.strip():
            continue
        match = re.fullmatch(r'\s*(\w+)\s*(?:\[(\d+):(\d+)\])?\s+([\w,\s]+)\s*', declaration)
        require(match, f'Unsupported field declaration in {type_name}: {declaration!r}')
        base, high, low, names = match.groups()
        require(base == 'logic' or base in enums, f'Unsupported packed field type {base}')
        require(high is None or base == 'logic', f'Unsupported enum array in {type_name}')
        width = abs(int(high) - int(low)) + 1 if high is not None else enums.get(base, 1)
        for name in (item.strip() for item in names.split(',')):
            require(re.fullmatch(r'\w+', name), f'Invalid packed field name {name!r}')
            require(name not in [field for field, _ in fields], f'Duplicate packed field {name}')
            fields.append((name, width))
    offsets = {}
    offset = 0
    for name, width in reversed(fields):
        offsets[name] = list(range(offset, offset + width))
        offset += width
    return offset, offsets


def integer_parameter(text, name):
    pattern = (r'\b' + re.escape(name) + r"\s*=\s*(?:(\d+)'([dhb])([0-9a-fA-F_]+)|(\d+))\s*;")
    matches = re.findall(pattern, text)
    require(len(matches) == 1, f'Expected one literal parameter {name}')
    width, base, value, decimal = matches[0]
    answer = int(decimal) if decimal else int(value.replace('_', ''), {'d': 10, 'h': 16, 'b': 2}[base])
    require(not width or answer < 2 ** int(width), f'Overflowing parameter {name}')
    return answer


def profile(kind, root):
    require(kind in ('n2d', 'n2l'), f'Unknown SoC profile {kind}')
    root = Path(root).resolve()
    common_types = root / 'src/common/rtl/n2a_types_pkg.sv'
    types = common_types.read_text()
    scan_width, scan_fields = packed_fields(types, 'jtag_keyboard_scan_t')
    sys_width, sys_fields = packed_fields(types, 'jtag_keyboard_system_t')
    # The semantic field inventory is fixed; widths come from the source.
    require(set(scan_fields) == {'shift_data', 'command', 'response', 'bits_shifted',
        'instruction', 'scan_open', 'request', 'busy', 'error_seen', 'bypass'}, 'Scan record field drift')
    require(set(sys_fields) == {'phase', 'command', 'last_command', 'response', 'ack',
        'have_last', 'fault', 'valid', 'take', 'expected_seq', 'byte_data', 'accepted', 'code', 'total'}, 'System record field drift')
    for fields, name in [(scan_fields, 'command'), (scan_fields, 'response'),
                         (sys_fields, 'command'), (sys_fields, 'response')]:
        require(len(fields[name]) == 64, f'JTAG {name} width drift')
    core = 'clk_i' if kind == 'n2d' else 'clk'
    scan = 'scan_tck_i' if kind == 'n2d' else 'jtag_tck'
    prefix = 'u_system.u_jtag_keyboard' if kind == 'n2d' else 'u_n2l_soc.u_jtag_keyboard'
    result = {'schema': 'n2a-soc-timing-binding/1',
              'top': 'n2d_asic_soc' if kind == 'n2d' else 'n2l_asic_core',
              'sources': [{'path': str(common_types), 'sha256': sha256(common_types)}],
              'bindings': [], 'chains': [], 'fanout_checks': []}

    def signal(net, width=1, indices=None):
        entry = {'net': net, 'width': width, 'layout': 'vector_or_bits'}
        if indices is not None:
            entry['indices'] = indices
        return entry

    def group(key, pin_kind, signals, clock=core, count=None, constants=False):
        entry = {'key': key, 'kind': pin_kind, 'clock': clock, 'signals': signals}
        if count is not None:
            entry['pin_count'] = count
        if constants:
            entry['allow_constants'] = True
        result['bindings'].append(entry)

    def pair(first, second, first_signals, second_signals, clock=core, count=1):
        group(first, 'd', first_signals, clock, count)
        group(second, 'd', second_signals, clock, count)
        result['chains'].append({'first': first, 'second': second})

    if kind == 'n2d':
        root_first = signal('u_reset.stages_q', 2, [0])
        root_second = signal('u_reset.stages_q', 2, [1])
    else:
        root_first = signal('u_n2l_reset_sync_soc.reset_meta')
        root_second = signal('u_n2l_reset_sync_soc.rst')
    group('root_reset_async', 'async', [root_first, root_second], count=2)
    pair('root_reset_first_d', 'root_reset_second_d', [root_first], [root_second])
    for side, clock in [('sys', core), ('scan', scan)]:
        first = signal(f'{prefix}.u_{side}_reset.stages_q', 2, [0])
        second = signal(f'{prefix}.u_{side}_reset.stages_q', 2, [1])
        group(f'jtag_{side}_reset_first_async', 'async', [first], clock, 1)
        group(f'jtag_{side}_reset_second_async', 'async', [second], clock, 1)
        pair(f'jtag_{side}_reset_first_d', f'jtag_{side}_reset_second_d', [first], [second], clock)
    for key, record, field, pin_kind, clock in [
            ('jtag_command_q', 'scan_q', 'command', 'q', scan),
            ('jtag_command_d', 'q', 'command', 'd', core),
            ('jtag_response_q', 'q', 'response', 'q', core),
            ('jtag_response_d', 'scan_q', 'response', 'd', scan),
            ('jtag_request_q', 'scan_q', 'request', 'q', scan),
            ('jtag_ack_q', 'q', 'ack', 'q', core)]:
        fields, width = (scan_fields, scan_width) if record == 'scan_q' else (sys_fields, sys_width)
        group(key, pin_kind, [signal(f'{prefix}.{record}', width, fields[field])], clock,
              1 if field in ('request', 'ack') else None, field in ('command', 'response'))
    for name, clock in [('req', core), ('ack', scan)]:
        pair(f'jtag_{name}_first_d', f'jtag_{name}_second_d',
             [signal(f'{prefix}.u_{name}.stages_q', 2, [0])],
             [signal(f'{prefix}.u_{name}.stages_q', 2, [1])], clock)
    if kind == 'n2d':
        uart = 'u_system.u_debug.uart_rx.rx_synchronizer.stages_q'
        pair('uart_first_d', 'uart_second_d', [signal(uart, 2, [0])], [signal(uart, 2, [1])])
        ps2 = 'u_system.u_keyboard'
        for name in ('clock', 'data'):
            net = f'{ps2}.u_ps2_{name}_sync.stages_q'
            pair(f'ps2_{name}_first_d', f'ps2_{name}_second_d', [signal(net, 2, [0])], [signal(net, 2, [1])])
        result['fanout_checks'] = [
            {'port': port, 'allow_bindings': [key]}
            for port, key in [('reset_ni', 'root_reset_async'), ('clock_ready_i', 'root_reset_async'),
                              ('uart_rx_i', 'uart_first_d'), ('ps2_clk_i', 'ps2_clock_first_d'),
                              ('ps2_data_i', 'ps2_data_first_d')]]
    else:
        uarts = ['u_n2l_uart_phy', 'gen_boot_dma_board.u_boot_uart_phy']
        pair('uart_first_d', 'uart_second_d', [signal(f'{uart}.rx_meta_Q1H') for uart in uarts],
             [signal(f'{uart}.rx_sync_Q2H') for uart in uarts], count=2)
        for name in ('clock', 'data'):
            net = f'u_n2l_soc.u_n2l_ps2.u_receiver.u_{name}.stages_q'
            pair(f'ps2_{name}_first_d', f'ps2_{name}_second_d', [signal(net, 2, [0])], [signal(net, 2, [1])])
        pkg_path = root / 'src/nand2linux/rtl/core/n2l_pkg.sv'
        pkg_text = pkg_path.read_text()
        reset_control = integer_parameter(pkg_text, 'N2L_VGA_CTRL_RESET')
        reset_color = integer_parameter(pkg_text, 'N2L_VGA_COLOR_RESET')
        enable_bit = integer_parameter(pkg_text, 'N2L_VGA_CTRL_ENABLE_BIT')
        reset_settings = (((reset_control >> enable_bit) & 1) << 8) | (reset_color & 255)
        for path in (pkg_path, root / 'src/nand2linux/rtl/other/n2l_vga.sv',
                     root / 'src/nand2linux/rtl/other/n2l_vga_engine.sv'):
            result['sources'].append({'path': str(path), 'sha256': sha256(path)})
        vga = 'u_n2l_soc.u_n2l_vga'
        engine = f'{vga}.gen_scanout.u_n2l_vga_engine'
        pair('pixel_settings_first_d', 'pixel_settings_second_d',
             [signal(f'{engine}.settings_meta_Q1H', 9)], [signal(f'{engine}.settings_sync_Q2H', 9)], 'clk_vga', 9)
        result['chains'][-1]['synchronous_reset'] = {
            'signal': signal(f'{vga}.pix_rst'), 'active': 1,
            'values': [(reset_settings >> index) & 1 for index in range(9)]}
        pair('pixel_status_first_d', 'pixel_status_second_d',
             [signal(f'{vga}.status_meta_Q1H', 3)], [signal(f'{vga}.status_sync_Q2H', 3)], count=3)
        result['chains'][-1]['synchronous_reset'] = {
            'signal': signal(f'{vga}.rst'), 'active': 1, 'values': [0, 0, 0]}
        pair('pixel_reset_first_d', 'pixel_reset_second_d',
             [signal(f'{vga}.pix_rst_meta_Q1H')], [signal(f'{vga}.pix_rst_sync_Q2H')], 'clk_vga')
        mem_types = root / 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv'
        mem_text = mem_types.read_text()
        result['sources'].append({'path': str(mem_types), 'sha256': sha256(mem_types)})
        request_width, _ = packed_fields(mem_text, 't_sdram_cross_request')
        view_width, _ = packed_fields(mem_text, 't_sdram_cross_view')
        crossing = 'u_n2l_soc.g_controller_crossing.u_crossing'
        group('memory_request_q', 'q', [signal(f'{crossing}.request_q', request_width)], constants=True)
        group('memory_hold_view_q', 'q', [signal(f'{crossing}.xdom_hold_view', view_width)], 'clk_mem', constants=True)
        group('sdram_dq_capture_d', 'd', [signal('u_n2l_soc.u_n2l_sdram_ctrl.g_fast_io.dq_input_q', 32)], 'clk_mem', 32)
        result['fanout_checks'] = [
            {'port': 'async_reset', 'allow_bindings': ['root_reset_async']},
            {'port': 'clocks_valid', 'allow_bindings': ['root_reset_async'], 'allow_ports': ['LEDR[1]']},
            {'port': 'status_key', 'allow_ports': ['LEDR[9]']},
            {'port': 'UART_RX', 'allow_bindings': ['uart_first_d']},
            {'port': 'PS2_CLK', 'allow_bindings': ['ps2_clock_first_d']},
            {'port': 'PS2_DAT', 'allow_bindings': ['ps2_data_first_d']}]
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', choices=('n2d', 'n2l'))
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        require('workdir' in args.output.resolve().parts, 'Generated output must be below workdir/')
        require(not args.output.exists(), 'Output contract already exists; use a fresh tag')
        result = profile(args.profile, args.root)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
        print(f'WROTE {len(result["bindings"])} exact selectors to {args.output}')
        return 0
    except (BindingError, OSError, KeyError, TypeError) as error:
        print(f'BLOCKED: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
