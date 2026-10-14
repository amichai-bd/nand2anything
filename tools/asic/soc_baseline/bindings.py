"""Fail-closed timing-pin provenance for a flattened technology-mapped Yosys JSON.

This establishes structural bindings, not RTL equivalence or timing closure.
Liberty recognizes only simple one-bit D flip-flops and exact buffer/inverter
chains. Unsupported sequential structures remain explicit blockers.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import sys


class BindingError(ValueError):
    """A required witness is absent, ambiguous, or outside the supported model."""


def require(condition, message):
    if not condition:
        raise BindingError(message)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@dataclass
class Group:
    name: str
    args: list[str]
    attrs: dict[str, str] = field(default_factory=dict)
    groups: list['Group'] = field(default_factory=list)

    def children(self, name):
        return [group for group in self.groups if group.name == name]


def parse_liberty(text):
    """Parse Liberty grouping/attributes; never evaluate function expressions."""
    tokens = re.findall(r'/\*[\s\S]*?\*/|//[^\n]*|"(?:\\[\s\S]|[^"\\])*"|[^\s{}():;,]+|[{}():;,]', text)
    tokens = [token for token in tokens if not token.startswith(('/*', '//'))]
    pos = 0

    def value(token):
        return token[1:-1] if token.startswith('"') else token

    def items(parent, end=False):
        nonlocal pos
        while pos < len(tokens):
            name = tokens[pos]
            pos += 1
            if name == '}':
                require(end, f'Unexpected Liberty closing brace near {tokens[max(0, pos-15):pos]}')
                return
            require(pos < len(tokens), 'Truncated Liberty attribute/group')
            marker = tokens[pos]
            pos += 1
            if marker == ':':
                require(pos < len(tokens) and tokens[pos] not in ('{', '}', ';'),
                        'Missing Liberty scalar attribute value')
                parent.attrs[name] = value(tokens[pos])
                pos += 1
                # Liberty readers accept an omitted semicolon after a simple
                # scalar. Official IHP SRAM timing conditions use this form.
                if pos < len(tokens) and tokens[pos] == ';':
                    pos += 1
            elif marker == '(':
                args = []
                while pos < len(tokens) and tokens[pos] != ')':
                    if tokens[pos] != ',':
                        args.append(value(tokens[pos]))
                    pos += 1
                require(pos + 1 < len(tokens), 'Unterminated Liberty group')
                pos += 1
                marker = tokens[pos]; pos += 1
                if marker == '{':
                    child = Group(name, args)
                    items(child, True)
                    parent.groups.append(child)
                else:
                    require(marker == ';', f'Unexpected Liberty group marker {marker!r}')
                    parent.attrs[name] = ','.join(args)
            else:
                raise BindingError(f'Unexpected Liberty token after {name!r}: {marker!r}; near {tokens[max(0, pos-12):pos+8]}')
        require(not end, 'Unterminated Liberty body')

    root = Group('root', [])
    items(root)
    return root


def simple_literal(expression):
    text = expression.replace(' ', '')
    match = re.fullmatch(r"(!?)(?:\(([A-Za-z_][A-Za-z0-9_]*)\)|([A-Za-z_][A-Za-z0-9_]*))(\'?)", text)
    return ((match[2] or match[3]), int(bool(match[1])) ^ int(bool(match[4]))) if match else None


def logic_value(expression, read_pin):
    """Evaluate a supported Liberty Boolean expression, never Python eval."""
    text = re.sub(r'\s+', '', expression)
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|[01!~'&*^+|()]", text)
    require(''.join(tokens) == text, f'Unsupported Liberty Boolean syntax {expression!r}')
    pos = 0

    def atom():
        nonlocal pos
        require(pos < len(tokens), 'Truncated Liberty Boolean expression')
        token = tokens[pos]; pos += 1
        if token in ('!', '~'):
            answer = 1 ^ atom()
        elif token == '(':
            answer = binary(0)
            require(pos < len(tokens) and tokens[pos] == ')', 'Unclosed Boolean parentheses')
            pos += 1
        elif token in ('0', '1'):
            answer = int(token)
        else:
            require(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', token), f'Invalid Boolean operand {token}')
            answer = read_pin(token)
        while pos < len(tokens) and tokens[pos] == "'":
            answer ^= 1; pos += 1
        return answer

    levels = ('+|', '^', '*&')

    def binary(level):
        nonlocal pos
        if level == len(levels):
            return atom()
        answer = binary(level + 1)
        while pos < len(tokens) and tokens[pos] in levels[level]:
            operator = tokens[pos]; pos += 1
            operand = binary(level + 1)
            answer = (answer | operand) if operator in '+|' else ((answer ^ operand) if operator == '^' else (answer & operand))
        return answer

    result = binary(0)
    require(pos == len(tokens), f'Trailing Boolean tokens in {expression!r}')
    return result


@dataclass
class CellModel:
    directions: dict[str, str]
    functions: dict[str, str]
    sequential: bool
    clock: str | None = None
    clock_inverted: int = 0
    data: str | None = None
    async_controls: tuple[str, ...] = ()
    q_polarity: dict[str, int] = field(default_factory=dict)
    bus_widths: dict[str, int] = field(default_factory=dict)


def liberty_models(text):
    result = {}
    for library in parse_liberty(text).children('library'):
        bus_types = {group.args[0]: int(group.attrs['bit_width'])
                     for group in library.children('type') if 'bit_width' in group.attrs}
        for cell in library.children('cell'):
            require(len(cell.args) == 1, 'Liberty cell must have one name')
            name = cell.args[0]
            require(name not in result, f'Duplicate Liberty cell {name}')
            pins = cell.children('pin')
            directions = {pin.args[0]: pin.attrs.get('direction', '') for pin in pins}
            functions = {pin.args[0]: pin.attrs['function'] for pin in pins if 'function' in pin.attrs}
            seqs = cell.children('ff')
            model = CellModel(directions, functions, bool(seqs or cell.children('latch') or cell.children('ff_bank') or cell.children('memory') or cell.children('statetable')))
            for bus in cell.children('bus'):
                bus_name = bus.args[0]
                bus_type = bus.attrs.get('bus_type')
                require(bus_type in bus_types, f'{name}/{bus_name}: missing bus type {bus_type}')
                model.bus_widths[bus_name] = bus_types[bus_type]
                model.directions[bus_name] = bus.attrs.get('direction', '')
            if len(seqs) == 1 and not cell.children('latch'):
                seq = seqs[0]
                clock = simple_literal(seq.attrs.get('clocked_on', ''))
                data = simple_literal(seq.attrs.get('next_state', ''))
                controls = [simple_literal(seq.attrs[key]) for key in ('clear', 'preset') if key in seq.attrs]
                if clock and data and not data[1] and all(controls) and len(seq.args) == 2:
                    model.clock, model.clock_inverted = clock
                    model.data = data[0]
                    model.async_controls = tuple(control[0] for control in controls)
                    for pin, function in functions.items():
                        lit = simple_literal(function)
                        if lit and lit[0] in seq.args:
                            model.q_polarity[pin] = seq.args.index(lit[0]) ^ lit[1]
                    for pin in [model.clock, model.data, *model.async_controls]:
                        require(directions.get(pin) == 'input', f'{name}: invalid sequential input {pin}')
            result[name] = model
    require(result, 'No Liberty cell models found')
    return result


@dataclass(frozen=True)
class Pin:
    cell: str
    port: str

    @property
    def name(self):
        return f'{self.cell}/{self.port}'


class Netlist:
    def __init__(self, data, top, models):
        require(top in data.get('modules', {}), f'Missing top module {top}')
        self.top = data['modules'][top]
        self.models = models
        self.cells = self.top.get('cells', {})
        self.drivers = defaultdict(list)
        self.sinks = defaultdict(list)
        self.port_inputs = defaultdict(list)
        self.port_outputs = defaultdict(list)
        self.pin_bits = {}
        for name, cell in self.cells.items():
            require(cell['type'] in models, f'No Liberty model for mapped cell {name} ({cell["type"]})')
            model = models[cell['type']]
            for port, bits in cell['connections'].items():
                if not bits:
                    continue
                require(len(bits) == model.bus_widths.get(port, 1), f'Wrong/unsupported cell pin width {name}/{port}')
                direction = model.directions.get(port)
                require(direction in ('input', 'output'), f'Unknown/inout Liberty direction {name}/{port}')
                recorded = cell.get('port_directions', {}).get(port)
                require(recorded is None or recorded == direction, f'JSON/Liberty direction mismatch {name}/{port}')
                collection = self.drivers if direction == 'output' else self.sinks
                for index, bit in enumerate(bits):
                    pin = Pin(name, f'{port}[{index}]' if port in model.bus_widths else port)
                    self.pin_bits[pin] = bit
                    collection[bit].append(pin)
        for name, port in self.top.get('ports', {}).items():
            for index, bit in enumerate(port['bits']):
                bitname = name if len(port['bits']) == 1 else f'{name}[{index + port.get("offset", 0)}]'
                require(port['direction'] in ('input', 'output'), f'Unsupported inout port {name}')
                collection = self.port_inputs if port['direction'] == 'input' else self.port_outputs
                collection[bit].append(bitname)

    def bit(self, pin):
        require(pin in self.pin_bits, f'Missing scalar pin {pin.name}')
        return self.pin_bits[pin]

    def trace(self, bit, seen=None):
        """Trace only semantic identity/inversion to one register, port or constant."""
        seen = set() if seen is None else seen
        require(bit not in seen, f'Combinational buffer/inverter loop at bit {bit}')
        if isinstance(bit, str):
            require(bit in ('0', '1'), f'Unknown/high-impedance value {bit!r}')
            return {'kind': 'constant', 'value': int(bit), 'path': []}
        drivers = self.drivers[bit]
        ports = self.port_inputs[bit]
        require(len(drivers) + len(ports) == 1, f'Bit {bit}: expected one driver, got pins={drivers}, ports={ports}')
        if ports:
            return {'kind': 'port', 'port': ports[0], 'polarity': 0, 'path': []}
        pin = drivers[0]
        cell = self.cells[pin.cell]
        model = self.models[cell['type']]
        if model.sequential:
            require(model.clock and model.data and pin.port in model.q_polarity,
                    f'Unsupported sequential output {pin.name} ({cell["type"]})')
            return {'kind': 'register', 'cell': pin.cell, 'cell_type': cell['type'],
                    'q_pin': pin.name, 'polarity': model.q_polarity[pin.port], 'path': []}
        function = model.functions.get(pin.port, '')
        if function in ('0', '1'):
            return {'kind': 'constant', 'value': int(function), 'path': [pin.name]}
        literal = simple_literal(function)
        require(literal and model.directions.get(literal[0]) == 'input',
                f'Non-identity combinational logic drives logical register bit: {pin.name} function={function!r}')
        source = Pin(pin.cell, literal[0])
        origin = self.trace(self.bit(source), seen | {bit})
        origin['path'] = [pin.name, source.name, *origin['path']]
        if origin['kind'] == 'constant':
            origin['value'] ^= literal[1]
        else:
            origin['polarity'] ^= literal[1]
        return origin

    def signal(self, signal):
        name = signal['net']
        nets = self.top.get('netnames', {})
        if name not in nets and signal.get('layout') == 'vector_or_bits':
            width = signal.get('width')
            require(isinstance(width, int) and width > 0, f'{name}: invalid declared width')
            indices = signal.get('indices', list(range(width)))
            require(indices and len(indices) == len(set(indices)), f'{name}: empty/duplicate logical selection')
            for index in indices:
                require(isinstance(index, int) and 0 <= index < width, f'{name}: invalid logical index {index}')
                exact = f'{name}[{index}]'
                require(exact in nets and len(nets[exact]['bits']) == 1, f'Missing retained logical bit {exact}')
                yield name, index, nets[exact]['bits'][0]
            return
        require(name in nets, f'Missing retained logical net {name}')
        net = nets[name]
        width = len(net['bits'])
        require(signal.get('width') == width, f'{name}: logical width drift {width}, expected {signal.get("width")}')
        indices = signal.get('indices', list(range(net.get('offset', 0), net.get('offset', 0) + width)))
        require(indices and len(indices) == len(set(indices)), f'{name}: empty/duplicate logical selection')
        for index in indices:
            position = index - net.get('offset', 0)
            require(isinstance(index, int) and 0 <= position < width, f'{name}: invalid logical index {index}')
            if net.get('upto', 0):
                position = width - position - 1
            yield name, index, net['bits'][position]

    def clock(self, cell, expected, edge):
        model = self.models[self.cells[cell]['type']]
        trace = self.trace(self.bit(Pin(cell, model.clock)))
        require(trace['kind'] == 'port' and trace['port'] == expected,
                f'{cell}: clock does not trace to expected input {expected}: {trace}')
        polarity = trace['polarity'] ^ model.clock_inverted
        require(polarity == (edge == 'fall'), f'{cell}: wrong clock edge at {expected}')
        return trace

    def evaluate(self, bit, values, seen=None):
        if bit in values:
            return values[bit]
        seen = set() if seen is None else seen
        require(bit not in seen, f'Boolean cone loop at bit {bit}')
        if isinstance(bit, str):
            require(bit in ('0', '1'), f'Unknown Boolean cone bit {bit}')
            return int(bit)
        require(not self.port_inputs[bit] and len(self.drivers[bit]) == 1,
                f'Unexpected unbound input/multiple driver in reset cone at bit {bit}')
        pin = self.drivers[bit][0]
        model = self.models[self.cells[pin.cell]['type']]
        require(not model.sequential, f'Unexpected sequential leaf in reset cone: {pin.name}')
        function = model.functions.get(pin.port)
        require(function is not None, f'Missing Boolean function for {pin.name}')
        return logic_value(function, lambda port: self.evaluate(self.bit(Pin(pin.cell, port)), values, seen | {bit}))

    def chain_reset(self, first, second, reset, reset_value):
        resets = list(self.signal(reset['signal']))
        require(len(resets) == 1, 'Synchronous reset must select exactly one bit')
        reset_bit = resets[0][2]
        require(isinstance(reset_bit, int), 'Synchronous reset witness was optimized to a constant')
        first_model = self.models[self.cells[first['cell']]['type']]
        second_model = self.models[self.cells[second['cell']]['type']]
        for level in (0, 1):
            for first_logical in (0, 1):
                values = {reset_bit: level}
                for q, polarity in first_model.q_polarity.items():
                    pin = Pin(first['cell'], q)
                    if pin in self.pin_bits:
                        bit = self.bit(pin)
                        require(bit != reset_bit, 'Reset aliases synchronizer first-stage state')
                        values[bit] = first_logical ^ first['polarity'] ^ polarity
                actual = self.evaluate(self.bit(Pin(second['cell'], second_model.data)), values) ^ second['polarity']
                expected = reset_value if level == reset.get('active', 1) else first_logical
                require(actual == expected, f'Incorrect synchronous-reset stage function: {first["cell"]} -> {second["cell"]}')

    def endpoints(self, bit, seen=None):
        """Conservative combinational fanout, stopping at sequential pin boundaries."""
        seen = set() if seen is None else seen
        require(bit not in seen, f'Combinational fanout loop at bit {bit}')
        result = {f'port:{name}' for name in self.port_outputs[bit]}
        for pin in self.sinks[bit]:
            model = self.models[self.cells[pin.cell]['type']]
            if model.sequential:
                result.add(pin.name)
            else:
                for port, direction in model.directions.items():
                    if direction == 'output' and port in self.cells[pin.cell]['connections']:
                        result.update(self.endpoints(self.bit(Pin(pin.cell, port)), seen | {bit}))
        return result


def bind(data, contract, models):
    require(contract.get('schema') == 'n2a-soc-timing-binding/1', 'Unsupported binding contract schema')
    netlist = Netlist(data, contract['top'], models)
    groups = {}
    aliases = {}
    for spec in contract['bindings']:
        key, kind = spec['key'], spec['kind']
        require(re.fullmatch('[a-z][a-z0-9_]*', key) and key not in groups, f'Duplicate/invalid binding key {key}')
        require(kind in ('q', 'd', 'async'), f'{key}: invalid pin kind {kind}')
        require(spec.get('edge', 'rise') in ('rise', 'fall'), f'{key}: invalid edge')
        records = []
        logical_seen = set()
        for signal in spec['signals']:
            for name, index, bit in netlist.signal(signal):
                identity = (name, index)
                require(identity not in logical_seen, f'{key}: duplicate logical bit {identity}')
                logical_seen.add(identity)
                origin = netlist.trace(bit)
                record = {'net': name, 'index': index, 'bit': bit, **origin}
                if origin['kind'] == 'constant':
                    require(spec.get('allow_constants') is True, f'{key}: required register witness optimized to {origin["value"]}: {name}[{index}]')
                else:
                    require(origin['kind'] == 'register', f'{key}: logical register resolves to {origin["kind"]}: {name}[{index}]')
                    cell = origin['cell']; model = models[netlist.cells[cell]['type']]
                    record['clock_trace'] = netlist.clock(cell, spec['clock'], spec.get('edge', 'rise'))
                    if kind == 'q':
                        pin = origin['q_pin']
                    elif kind == 'd':
                        pin = Pin(cell, model.data).name
                    else:
                        require(len(model.async_controls) == 1, f'{key}: expected one asynchronous control on {cell}, got {model.async_controls}')
                        pin = Pin(cell, model.async_controls[0]).name
                    record['pin'] = pin
                    alias_key = (cell, origin['polarity'])
                    if alias_key in aliases:
                        record['register_alias_of'] = aliases[alias_key]
                    else:
                        aliases[alias_key] = f'{name}[{index}]'
                records.append(record)
        pins = sorted({record['pin'] for record in records if 'pin' in record})
        require(pins, f'{key}: no retained sequential pins; all witnesses optimized away')
        if 'pin_count' in spec:
            require(len(pins) == spec['pin_count'], f'{key}: retained pin count {len(pins)}, expected {spec["pin_count"]}')
        groups[key] = {'kind': kind, 'clock': spec['clock'], 'pins': pins, 'records': records}
    checks = []
    for chain in contract.get('chains', []):
        first = groups[chain['first']]['records']; second = groups[chain['second']]['records']
        require(len(first) == len(second), f'Chain width mismatch: {chain}')
        for index, (a, b) in enumerate(zip(first, second)):
            require(a['kind'] == b['kind'] == 'register', f'Optimized synchronizer stage: {chain}')
            require(a['cell'] != b['cell'], f'Collapsed synchronizer stages: {chain}')
            model = models[netlist.cells[b['cell']]['type']]
            data_pin = Pin(b['cell'], model.data)
            if 'synchronous_reset' in chain:
                reset = chain['synchronous_reset']
                reset_values = reset['values']
                require(len(reset_values) == len(first) and all(value in (0, 1) for value in reset_values),
                        f'Invalid synchronous reset values: {chain}')
                require(reset.get('active', 1) in (0, 1), 'Invalid reset active level')
                netlist.chain_reset(a, b, reset, reset_values[index])
            else:
                origin = netlist.trace(netlist.bit(data_pin))
                require(origin['kind'] == 'register' and origin['cell'] == a['cell']
                        and origin['polarity'] ^ b['polarity'] == a['polarity'],
                        f'Broken synchronizer first-Q/second-D topology: {chain}: {origin}')
            require(groups[chain['first']]['clock'] == groups[chain['second']]['clock'], f'Cross-clock synchronizer stages: {chain}')
            if chain.get('exclusive_first_fanout', True):
                actual = set()
                first_model = models[netlist.cells[a['cell']]['type']]
                for q in first_model.q_polarity:
                    if q in netlist.cells[a['cell']]['connections'] and netlist.cells[a['cell']]['connections'][q]:
                        actual.update(netlist.endpoints(netlist.bit(Pin(a['cell'], q))))
                require(actual == {data_pin.name}, f'Unexpected first-stage fanout: {chain}: {sorted(actual)}')
        checks.append({'kind': 'chain', **chain, 'status': 'pass'})
    for check in contract.get('fanout_checks', []):
        port = netlist.top.get('ports', {}).get(check['port'])
        require(port and port['direction'] == 'input' and len(port['bits']) == 1, f'Expected scalar input {check["port"]}')
        actual = netlist.endpoints(port['bits'][0])
        expected = {f'port:{name}' for name in check.get('allow_ports', [])}
        for key in check.get('allow_bindings', []):
            require(key in groups, f'Missing fanout binding {key}')
            expected.update(groups[key]['pins'])
        require(actual == expected, f'{check["port"]}: async fanout mismatch; unexpected={sorted(actual-expected)}, missing={sorted(expected-actual)}')
        checks.append({'kind': 'fanout', 'port': check['port'], 'endpoints': sorted(actual), 'status': 'pass'})
    return {'schema': 'n2a-soc-timing-binding-receipt/1', 'status': 'bound',
            'qualification': 'structural binding only; RTL equivalence and STA remain required',
            'top': contract['top'], 'bindings': groups, 'checks': checks}


def tcl_word(value):
    require(isinstance(value, str) and not any(ord(char) < 32 for char in value), 'Unsafe control character in Tcl name')
    return '"' + re.sub(r'([\\"$\[\]])', r'\\\1', value) + '"'


def binding_tcl(receipt):
    lines = ['# Generated exact mapped-pin bindings; structural receipt must match this netlist.',
             'set ::n2a_pin_bindings [dict create]']
    for key, group in sorted(receipt['bindings'].items()):
        pins = ' '.join(tcl_word(pin) for pin in group['pins'])
        lines.append(f'dict set ::n2a_pin_bindings {tcl_word(key)} [list {pins}]')
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mapped-json', type=Path, required=True)
    parser.add_argument('--mapped-verilog', type=Path, required=True)
    parser.add_argument('--liberty', type=Path, action='append', required=True)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        require('workdir' in args.output_dir.resolve().parts, 'Generated output must be below workdir/')
        require(not args.output_dir.exists(), 'Output directory already exists; use a fresh evidence tag')
        models = {}
        for path in args.liberty:
            additions = liberty_models(path.read_text())
            require(not (models.keys() & additions.keys()), f'Duplicate cells across Liberty views: {path}')
            models.update(additions)
        contract = json.loads(args.contract.read_text())
        for source in contract.get('sources', []):
            require(sha256(source['path']) == source['sha256'], f'Contract source hash drift: {source["path"]}')
        receipt = bind(json.loads(args.mapped_json.read_text()), contract, models)
        receipt['inputs'] = [{'path': str(path.resolve()), 'sha256': sha256(path)}
                             for path in [args.mapped_json, args.mapped_verilog, args.contract, *args.liberty]]
        receipt['netlist_pair_verification'] = 'Hashes recorded; caller must prove JSON/Verilog same synthesis image and verify pins in OpenSTA'
        tcl = binding_tcl(receipt)
        serialized = json.dumps(receipt, indent=2, sort_keys=True) + '\n'
        args.output_dir.mkdir(parents=True)
        (args.output_dir / 'binding-receipt.json').write_text(serialized)
        (args.output_dir / 'bindings.tcl').write_text(tcl)
        print(f'BOUND {len(receipt["bindings"])} groups; structural only: {args.output_dir}')
        return 0
    except (BindingError, OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f'BLOCKED: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
