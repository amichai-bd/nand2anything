"""Bounded mapped-graph transform proof for full-SoC physical admission.

Not a universal equivalence engine or an admission bypass. Inputs must come from
independently admitted no-opt Yosys readbacks of the original mapped Verilog
and the candidate OpenROAD signal export.
Uses #593's existing pinned-Liberty parser/evaluator and exact binding checker.
"""
from collections import Counter
import hashlib
import itertools
import json


class PreservationError(ValueError):
    pass


def require(value, message):
    if not value:
        raise PreservationError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def load_models(texts, binding):
    """Reuse #593 parsing, with a finite guard against tri-state semantics."""
    models = {}
    for text in texts:
        loaded = binding.liberty_models(text)
        require(not models.keys() & loaded.keys(), 'Duplicate Liberty model')
        for library in binding.parse_liberty(text).children('library'):
            for cell in library.children('cell'):
                unsupported = any('three_state' in pin.attrs for pin in cell.children('pin'))
                loaded[cell.args[0]].preservation_unsupported = 'tri-state output' if unsupported else None
        models.update(loaded)
    return models


class Graph:
    def __init__(self, data, top, models, macro_masters, binding):
        self.b = binding
        self.n = binding.Netlist(data, top, models)
        self.cells, self.models = self.n.cells, models
        self.macros = set(macro_masters)
        self.opaque, self.transparent, self.comb = set(), {}, set()
        self.cache = {}
        self.ports = {name: {k: port.get(k, 0) for k in ('direction', 'offset', 'upto', 'signed')}
                      | {'width': len(port['bits'])} for name, port in self.n.top['ports'].items()}
        require(not self.n.top.get('memories') and not self.n.top.get('processes'), 'Unmapped memory/process')
        require(not self.n.top.get('parameter_default_values'), 'Parameterized top unsupported')
        for name, cell in self.cells.items():
            require(not cell.get('parameters'), f'Parameterized cell unsupported: {name}')
            model = models[cell['type']]
            require(hasattr(model, 'preservation_unsupported'), 'Use finite load_models, not unchecked model objects')
            require(not model.preservation_unsupported, f'Unsupported {model.preservation_unsupported}: {name}')
            require(all(d in ('input', 'output') for d in model.directions.values()), f'Unsupported pin direction: {name}')
            ins = sorted(p for p, direction in model.directions.items() if direction == 'input')
            outs = sorted(p for p, direction in model.directions.items() if direction == 'output')
            require(set(cell['connections']) <= set(model.directions), f'Unknown pin: {name}')
            require(all(p in cell['connections'] for p in ins), f'Missing input pin: {name}')
            require(all(cell['connections'][p] for p in cell['connections']), f'Empty pin: {name}')
            if model.sequential or cell['type'] in self.macros:
                self.opaque.add(name)
                continue
            require(not model.bus_widths, f'Combinational bus cell unsupported: {name}')
            require(set(model.functions) == set(outs), f'Unknown combinational output function: {name}')
            require(len(ins) <= 8, f'Cell function exceeds bounded eight-input support: {name}')
            for out in outs:
                self.function_table(cell['type'], out)  # all functions, even dead logic
            if len(outs) == 1 and len(cell['connections']) == len(ins) + 1:
                function = model.functions[outs[0]]
                literal = binding.simple_literal(function)
                if len(ins) == 1 and literal == (ins[0], 0):
                    self.transparent[name] = ('buffer', ins[0])
                elif not ins and function.strip() in ('0', '1'):
                    self.transparent[name] = ('tie', function.strip())
            self.comb.add(name)
        # Validate every signal driver, including unobserved pins. No floating,
        # multi-driver, X/Z, unknown cell or combinational-loop escape hatch.
        for bit in set(self.n.drivers) | set(self.n.sinks) | set(self.n.port_inputs) | set(self.n.port_outputs):
            self.driver(bit)
        self.check_acyclic()

    def driver(self, bit):
        if isinstance(bit, str):
            require(bit in ('0', '1'), f'Unknown/high-Z signal {bit}')
            require(not self.n.drivers[bit] and not self.n.port_inputs[bit], 'Driven constant')
            return ('constant', bit)
        pins, ports = self.n.drivers[bit], self.n.port_inputs[bit]
        require(len(pins) + len(ports) == 1, f'Floating/multiple-driver signal bit {bit}')
        if ports:
            return ('input', ports[0])
        return ('pin', pins[0].cell, pins[0].port)

    def check_acyclic(self):
        dependencies = {name: set() for name in self.comb}
        users = {name: set() for name in self.comb}
        for name in self.comb:
            for port, bits in self.cells[name]['connections'].items():
                if self.models[self.cells[name]['type']].directions[port] != 'input':
                    continue
                for bit in bits:
                    source = self.driver(bit)
                    if source[0] == 'pin' and source[1] in self.comb:
                        dependencies[name].add(source[1]); users[source[1]].add(name)
        ready = [name for name, deps in dependencies.items() if not deps]
        count = 0
        while ready:
            name = ready.pop(); count += 1
            for user in users[name]:
                dependencies[user].remove(name)
                if not dependencies[user]: ready.append(user)
        require(count == len(self.comb), 'Combinational loop (including dead logic)')

    def resolve(self, bit):
        path = []
        while bit not in self.cache:
            source = self.driver(bit)
            if source[0] != 'pin' or source[1] not in self.transparent:
                self.cache[bit] = source; break
            name = source[1]; kind, value = self.transparent[name]
            path.append(bit)
            if kind == 'tie':
                self.cache[bit] = ('constant', value); break
            bit = self.cells[name]['connections'][value][0]
        result = self.cache[bit]
        for item in path: self.cache[item] = result
        return result

    def function_table(self, master, output):
        model = self.models[master]
        pins = sorted(p for p, d in model.directions.items() if d == 'input')
        return tuple(self.b.logic_value(model.functions[output], dict(zip(pins, values)).__getitem__)
                     for values in itertools.product((0, 1), repeat=len(pins)))

    def local_signature(self, name):
        cell = self.cells[name]; model = self.models[cell['type']]
        inputs = {p: self.resolve(bits[0]) for p, bits in cell['connections'].items()
                  if model.directions[p] == 'input'}
        variables = sorted({origin for origin in inputs.values() if origin[0] != 'constant'})
        functions = {}
        for output in sorted(model.functions):
            table = []
            for values in itertools.product((0, 1), repeat=len(variables)):
                env = dict(zip(variables, values))
                def read(pin):
                    origin = inputs[pin]
                    return int(origin[1]) if origin[0] == 'constant' else env[origin]
                table.append(self.b.logic_value(model.functions[output], read))
            functions[output] = table
        return {'variables': variables, 'functions': functions}

    def roots(self, contract):
        roots = {}
        for name, port in self.n.top['ports'].items():
            if port['direction'] == 'output':
                for i, bit in enumerate(port['bits']): roots[f'port:{name}:{i}'] = self.resolve(bit)
        for name in sorted(self.opaque):
            cell = self.cells[name]; model = self.models[cell['type']]
            for port, bits in cell['connections'].items():
                if model.directions[port] == 'input':
                    for i, bit in enumerate(bits): roots[f'cell:{name}:{port}:{i}'] = self.resolve(bit)
        selectors = [s for spec in contract['bindings'] for s in spec['signals']]
        selectors += [c['synchronous_reset']['signal'] for c in contract.get('chains', []) if 'synchronous_reset' in c]
        for selector in selectors:
            for name, i, bit in self.n.signal(selector): roots[f'witness:{name}:{i}'] = self.resolve(bit)
        for name, net in self.n.top.get('netnames', {}).items():
            if 'init' in net.get('attributes', {}):
                roots[f'init:{name}'] = (net['attributes']['init'], tuple(self.resolve(bit) for bit in net['bits']))
        return roots

    def live_cells(self, roots):
        pending = list(roots.values()); live = set()
        while pending:
            origin = pending.pop()
            if origin[0] != 'pin' or origin[1] not in self.comb: continue
            name = origin[1]
            if name in live: continue
            live.add(name)
            cell = self.cells[name]; model = self.models[cell['type']]
            pending += [self.resolve(bit) for p, bits in cell['connections'].items()
                        if model.directions[p] == 'input' for bit in bits]
        return live

    def opaque_inventory(self):
        return {name: {'master': self.cells[name]['type'],
                       'pins': {p: {'direction': self.models[self.cells[name]['type']].directions[p], 'width': len(bits)}
                                for p, bits in self.cells[name]['connections'].items()}}
                for name in sorted(self.opaque)}


def prove(reference, candidate, contract, models, macro_masters, binding):
    """Finite transform proof; artifact/tool admission is the separate producer's job."""
    try:
        gold = Graph(reference, contract['top'], models, macro_masters, binding)
        gate = Graph(candidate, contract['top'], models, macro_masters, binding)
        require(gold.ports == gate.ports, 'Top-level port inventory changed')
        require(gold.opaque_inventory() == gate.opaque_inventory(), 'Sequential/macro state or pin inventory changed')
        roots = gold.roots(contract)
        require(roots == gate.roots(contract), 'Observable/protected/clock/reset/macro input connectivity changed')
        old = gold.comb - set(gold.transparent); new = gate.comb - set(gate.transparent)
        require(not new - old, f'Unsupported new non-buffer/tie logic: {sorted(new-old)}')
        live = gold.live_cells(roots)
        require(not (old - new) & live, 'Live combinational cell removed')
        resized = []
        for name in sorted(old & new):
            a, b = gold.cells[name]['type'], gate.cells[name]['type']
            ma, mb = models[a], models[b]
            require(ma.directions == mb.directions and ma.bus_widths == mb.bus_widths,
                    f'Unsupported combinational pin/interface change: {name}')
            require(set(ma.functions) == set(mb.functions) and all(gold.function_table(a, p) == gate.function_table(b, p) for p in ma.functions),
                    f'Non-equivalent Liberty master functions: {name}')
            require(gold.local_signature(name) == gate.local_signature(name), f'Combinational input/function drift: {name}')
            if a != b: resized.append({'instance': name, 'before': a, 'after': b})
        # Existing full binder is run afresh, not replaced by a declared endpoint map.
        before = binding.bind(reference, contract, models)
        after = binding.bind(candidate, contract, models)
        require(binding.binding_tcl(before) == binding.binding_tcl(after), 'Protected exact binding pins changed')
        # Logical aliases/polarity/state identity must also agree; numeric Yosys bit
        # IDs and buffer-chain path records are expected to differ after repair.
        def identities(receipt):
            keys = ('net', 'index', 'kind', 'cell', 'cell_type', 'pin', 'q_pin', 'polarity', 'value', 'register_alias_of')
            return {key: [{k: record[k] for k in keys if k in record} for record in group['records']]
                    for key, group in receipt['bindings'].items()}
        require(identities(before) == identities(after), 'Protected logical witness identity changed')
        return {'schema': 'n2a-bounded-mapped-preservation-proposal/1', 'status': 'PASS',
                'scope': 'identity buffer/tie changes, same-instance function-equivalent sizing/pin swaps, dead combinational removal only',
                'qualified_physical_stage': False,
                'ports': len(gold.ports), 'port_bits': sum(x['width'] for x in gold.ports.values()), 'sequential_cells': sum(models[gold.cells[n]['type']].sequential and gold.cells[n]['type'] not in macro_masters for n in gold.opaque),
                'macros': sum(gold.cells[n]['type'] in macro_masters for n in gold.opaque),
                'opaque_inventory_sha256': digest(gold.opaque_inventory()), 'root_connectivity_sha256': digest(roots),
                'protected_binding_identity_sha256': digest(identities(before)),
                'reference_cells': len(gold.cells), 'candidate_cells': len(gate.cells),
                'reference_transparent': dict(Counter(x[0] for x in gold.transparent.values())),
                'candidate_transparent': dict(Counter(x[0] for x in gate.transparent.values())),
                'resized': resized, 'removed_dead_combinational': sorted(old-new),
                'added_transparent_cells': [{'instance': n, 'master': gate.cells[n]['type'], 'kind': gate.transparent[n][0]}
                                            for n in sorted(set(gate.transparent)-set(gold.transparent))],
                'removed_transparent_cells': [{'instance': n, 'master': gold.cells[n]['type'], 'kind': gold.transparent[n][0]}
                                              for n in sorted(set(gold.transparent)-set(gate.transparent))],
                'limitations': ['no retiming, state/master/macro/port changes, logic cloning or general remapping',
                                'no unsupported or over-eight-input combinational functions',
                                'finite independent readback/view/contract/tool admission remains required',
                                'does not establish timing, CDC analog safety, physical legality or RTL-to-mapped equivalence']}
    except (binding.BindingError, KeyError, TypeError, RecursionError) as exc:
        raise PreservationError(str(exc)) from exc


def checked(record):
    from pathlib import Path
    path = Path(record['path'])
    require(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == record['sha256'],
            f'Input/view hash mismatch: {path}')
    return path


def prove_files(lock, binding):
    """Proposal boundary. Caller separately admits finite JSON/Verilog readback.

    No caller-supplied endpoint replacement map, assumptions or ignore patterns.
    Consumer must recompute this result and match the exact authoritative lock.
    """
    require(lock['schema'] == 'n2a-bounded-preservation-input-proposal/1', 'Unsupported input lock')
    require(set(lock) == {'schema', 'reference_json', 'candidate_json', 'contract', 'liberty', 'macro_masters'}, 'Unexpected input-lock fields')
    files = [lock['reference_json'], lock['candidate_json'], lock['contract'], *lock['liberty']]
    for item in files: checked(item)
    models = load_models([checked(item).read_text() for item in lock['liberty']], binding)
    require(all(m in models and models[m].sequential for m in lock['macro_masters']), 'Unknown/non-memory macro model')
    contract = json.loads(checked(lock['contract']).read_text())
    result = prove(json.loads(checked(lock['reference_json']).read_text()),
                   json.loads(checked(lock['candidate_json']).read_text()),
                   contract, models, lock['macro_masters'], binding)
    result['input_lock_sha256'] = digest(lock)
    result['inputs'] = files
    return result
