"""Inventory the #361 related-clock crossings from a flattened Verilator JSON AST.

Generate JSON with Verilator --json-only --flatten -DN2A_DISABLE_ASSERTIONS
for n2l_linux_shell_fast. This conservative dependency analysis may list
extra destinations within a combinational procedure; it never drops a read
because it appears in a different branch. Fit still owns physical timing.
"""
import argparse
from collections import defaultdict
import json
import fnmatch
import hashlib
import os
import subprocess
from pathlib import Path
import re


def walk(value):
    if isinstance(value, dict):
        if 'type' in value:
            yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


class Netlist:
    def __init__(self, tree):
        self.nodes = list(walk(tree))
        self.names = {n['addr']: n['name'] for n in self.nodes if n['type'] == 'VAR'}
        self.regs = {}
        self.graph = defaultdict(set)
        self.procedures = {}
        self.expressions = {}
        self.guard_maps = {}
        for node in self.nodes:
            if node['type'] != 'ALWAYS':
                continue
            clocks = []
            for sense in walk(node.get('sentreep', [])):
                if sense['type'] == 'SENITEM' and sense.get('edgeType') == 'POS':
                    clocks += [self.names[r] for r in self.refs(sense.get('sensp', []))]
            clock = next(('mem' if c.endswith(('.controller_clk', '.clk_mem')) else 'cpu'
                          for c in clocks if c == 'clk' or
                          c.endswith(('.controller_clk', '.clk_mem'))), None)
            statements = node.get('stmtsp', [])
            if clock:
                for statement in walk(statements):
                    if statement['type'] != 'ASSIGNDLY':
                        continue
                    for dest in self.refs(statement.get('lhsp', [])):
                        self.regs[dest] = clock
                        self.procedures[dest] = node
                        self.graph[dest] |= self.refs(statements, 'RD')
            else:
                for dest in self.refs(statements, 'WR'):
                    self.graph[dest] |= self.refs(statements, 'RD')
            for statement in walk(statements):
                if statement['type'] == 'ASSIGNW':
                    for dest in self.refs(statement.get('lhsp', [])):
                        self.expressions[dest] = statement['rhsp']

    @staticmethod
    def refs(value, access=None):
        return {n['varp'] for n in walk(value) if n['type'] == 'VARREF' and
                (access is None or n.get('access') == access)}

    def leaves(self, start):
        todo, seen, found = [start], set(), set()
        while todo:
            value = todo.pop()
            if value in self.regs:
                found.add(value)
            elif value not in seen:
                seen.add(value)
                todo.extend(self.graph[value])
        return found

    def pairs(self):
        result = set()
        for dest, clock in self.regs.items():
            if '.u_n2l_soc.' not in self.names[dest]:
                continue  # Fixture/model observation registers are outside FPGA RTL.
            for value in self.graph[dest]:
                for source in self.leaves(value):
                    if self.regs[source] != clock:
                        result.add((self.regs[source], self.names[source], clock, self.names[dest]))
        return sorted(result)

    def requires(self, expr, qualifier, seen=frozenset()):
        """Does asserting this boolean expression require qualifier high?"""
        if isinstance(expr, list):
            return len(expr) == 1 and self.requires(expr[0], qualifier, seen)
        if expr['type'] == 'VARREF':
            ref = expr['varp']
            if ref == qualifier:
                return True
            return ref not in seen and ref in self.expressions and self.requires(
                self.expressions[ref], qualifier, seen | {ref})
        if expr['type'] in ('AND', 'LOGAND'):
            return self.requires(expr['lhsp'], qualifier, seen) or self.requires(expr['rhsp'], qualifier, seen)
        if expr['type'] in ('OR', 'LOGOR'):
            return self.requires(expr['lhsp'], qualifier, seen) and self.requires(expr['rhsp'], qualifier, seen)
        return False

    def request_guarded(self, value, request, qualifier, sanitized=()):
        # Least fixed point of request taint. A visited-node shortcut would
        # incorrectly cache a cycle as safe before another edge reaches the
        # raw request. Monotone propagation visits every edge, including SCCs.
        key = (request,qualifier,tuple(sanitized))
        def tainted(expr, values):
            if isinstance(expr,list): return any(tainted(v,values) for v in expr)
            if expr['type']=='VARREF': return values.get(expr['varp'],False)
            if self.requires(expr,qualifier): return False
            if expr['type']=='COND' and self.requires(expr['condp'],qualifier):
                return tainted(expr['elsep'],values)
            return any(tainted(v,values) for v in expr.values() if isinstance(v,(dict,list)))
        if key not in self.guard_maps:
            values = {name:False for name in self.names}
            values[request] = True
            combinational = set(self.graph)|set(self.expressions)
            for _ in range(len(combinational)+1):
                changed = False
                for name in combinational:
                    if name in self.regs or name in sanitized or values.get(name): continue
                    bad = tainted(self.expressions[name],values) if name in self.expressions else any(
                        values.get(source,False) for source in self.graph[name])
                    if bad: values[name]=True;changed=True
                if not changed: break
            else: raise AssertionError('request dependency fixed point did not converge')
            self.guard_maps[key] = values
        return not tainted(value,self.guard_maps[key])

    def request_state_guard(self, request, qualifier, state):
        writes = []
        def visit(value, conditions=()):
            if isinstance(value,list):
                for v in value:visit(v,conditions)
            elif isinstance(value,dict):
                if value.get('type')=='IF':
                    visit(value.get('thensp',[]),conditions+(value['condp'],))
                    visit(value.get('elsesp',[]),conditions)
                elif value.get('type')=='ASSIGN' and state in self.refs(value.get('lhsp',[])):
                    if not self.request_guarded(value['rhsp'],request,qualifier):
                        writes.append(any(self.requires(c,qualifier) for c in conditions))
                else:
                    for v in value.values():
                        if isinstance(v,(dict,list)):visit(v,conditions)
        for node in self.nodes:
            if node['type']=='ALWAYS' and not node.get('sentreep'):visit(node)
        assert writes and all(writes), 'unqualified request payload into controller next state'

    def one(self, suffix):
        matches = [key for key, name in self.names.items() if name.endswith(suffix)]
        assert len(matches) == 1, (suffix, [self.names[m] for m in matches])
        return matches[0]

    def check(self):
        pairs = self.pairs()
        sources = {source for domain, source, _, _ in pairs if domain == 'cpu'}
        allowed = ('.soc_rst', '.u_crossing.phase_toggle_q', '.u_crossing.request_q',
                   '.u_n2l_warm_reset.reset_commit_q', '.warm_commit_pending', '.warm_mem_quiesce')
        assert len(sources) == len(allowed), sorted(sources)
        assert all(sum(s.endswith(a) for s in sources) == 1 for a in allowed), sorted(sources)
        assert all(source.endswith('.u_crossing.xdom_hold_view')
                   for domain, source, _, _ in pairs if domain == 'mem'), pairs
        request = self.one('.u_crossing.request_q')
        hold = self.one('.u_crossing.xdom_hold_view')
        last = self.one('.g_controller_crossing.unused_mem_last')
        assert self.regs[request] == 'cpu' and self.regs[hold] == self.regs[last] == 'mem'
        for suffix in ('.u_n2l_soc.ctrl_valid', '.u_crossing.fast_take', '.u_n2l_soc.ctrl_commit', '.u_n2l_sdram_ctrl.take'):
            assert self.requires(self.expressions[self.one(suffix)], last), suffix
        state = self.one('.u_n2l_sdram_ctrl.next_state')
        self.request_state_guard(request,last,state)
        for suffix in ('.u_crossing.seen_d','.u_crossing.write_d','.u_crossing.active_d'):
            assert self.request_guarded(self.expressions[self.one(suffix)],request,last), suffix
        # Pin next-state decode may depend on the already-qualified next state,
        # but cannot bypass it with a raw request payload or selector.
        pins = self.one('.u_n2l_sdram_ctrl.pins_q')
        assert all(self.request_guarded({'type':'VARREF','varp':r},request,last,(state,))
                   for r in self.graph[pins]), 'unqualified request bypass into IO decode'
        # Every non-reset assignment to the returned hold is guarded by mem_last.
        writes = []
        def guarded(node, conditions=()):
            if isinstance(node, list):
                for child in node: guarded(child, conditions)
            elif isinstance(node, dict):
                if node.get('type') == 'IF':
                    guarded(node.get('thensp', []), conditions + (node['condp'],))
                    guarded(node.get('elsesp', []), conditions)
                elif node.get('type') == 'ASSIGNDLY' and hold in self.refs(node.get('lhsp', [])):
                    if self.refs(node.get('rhsp', [])):
                        writes.append(any(self.requires(c, last) for c in conditions))
                else:
                    for value in node.values():
                        if isinstance(value, (list, dict)): guarded(value, conditions)
        guarded(self.procedures[hold])
        assert writes and all(writes), 'hold updated outside aligned enable'
        # Product MC queue/state registers stay in the CPU domain for #361.
        mc = [key for key in self.regs if '.u_n2l_mem_ctrl.' in self.names[key]]
        assert mc and all(self.regs[key] == 'cpu' for key in mc)
        return pairs


def check_sdc(text, register_names=None):
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith('#')]
    multicycles = [line for line in lines if line.startswith('set_multicycle_path')]
    expected = {
        'set_multicycle_path -setup -end 4 -from $qualified -to [get_clocks $clk_mem]',
        'set_multicycle_path -hold -end 3 -from $qualified -to [get_clocks $clk_mem]',
        'set_multicycle_path -setup -start 4 -from $views -to [get_clocks $clk_cpu]',
        'set_multicycle_path -hold -start 3 -from $views -to [get_clocks $clk_cpu]',
        'set_multicycle_path -setup -end 2 -from [get_clocks sdram_clk] -to $captures',
    }
    actual = {line for line in multicycles if any(v in line for v in
              ('$qualified', '$views', '$captures'))}
    assert actual == expected, actual
    assert not any('hold' in line and ('sdram_clk' in line or 'dq_capture' in line) for line in multicycles)
    collections = dict(re.findall(r'set (qualified|views|captures) \[n2l_memory_required \[get_registers \{([^}]+)\}\]', text))
    assert collections == {
        'qualified': '*u_crossing*request_q*',
        'views': '*u_crossing*xdom_hold_view*',
        'captures': '*u_n2l_sdram_ctrl*g_fast_io*dq_input_q*',
    }, collections
    if register_names is not None:
        for role, pattern in collections.items():
            matches = [name for name in register_names if fnmatch.fnmatchcase(name, pattern)]
            assert len(matches) == 1, (role, matches)
    groups = re.findall(r'-group \[get_clocks \{([^}]+)\}\]', text)
    memory_groups = [group for group in groups if 'clk[0]' in group]
    assert memory_groups and all(all(f'clk[{index}]' in group for index in (1, 2)) and
                                 'sdram_clk' in group for group in memory_groups)
    assert not any(('clk[1]' in group or 'clk[2]' in group) and 'clk[0]' not in group for group in groups)
    # No additional memory multicycle may hide an unqualified source or path.
    assert not any(line not in expected and ('clk_mem' in line or 'sdram_clk' in line)
                   for line in multicycles)


def elaborate(netlist_path, verilator):
    root = Path(__file__).resolve().parents[3]
    target = json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_linux_shell_fast']
    sources = [root/path for path in target['sources'] if path.endswith('.sv')]
    before = {str(path.relative_to(root)):hashlib.sha256(path.read_bytes()).hexdigest() for path in sources}
    assert netlist_path.resolve().is_relative_to(root/'workdir'), 'generated netlist belongs under workdir'
    netlist_path.parent.mkdir(parents=True, exist_ok=True)
    command = ['setsid','--wait','timeout','--signal=TERM','--kill-after=10s','60s',verilator,
               '--json-only','--flatten','--timing','--Wall','--Wno-fatal',
               '-DN2A_DISABLE_ASSERTIONS','--Mdir',str(netlist_path.parent.resolve()),
               '--json-only-output',str(netlist_path.resolve()),
               '--json-only-meta-output',str(netlist_path.with_suffix('.meta.json').resolve()),
               '--top-module',target['top'],'--timescale',target['timescale']]
    command += [f'-G{name}={value}' for name,value in target['parameters'].items()]
    command += [str(path) for path in sources]
    result = subprocess.run(command,cwd=root,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    netlist_path.with_suffix('.elaboration.log').write_text(result.stdout)
    if result.returncode:
        raise RuntimeError(f'netlist elaboration exited {result.returncode}; see elaboration log')
    assert before == {path:hashlib.sha256((root/path).read_bytes()).hexdigest() for path in before}, 'source changed during elaboration'
    return before


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--netlist', type=Path, required=True)
    parser.add_argument('--elaborate', action='store_true', help='generate the canonical fast SoC AST first; run the host compile gate before this action')
    parser.add_argument('--verilator', default=os.environ.get('VERILATOR','verilator'))
    parser.add_argument('--sdc', type=Path, default=Path('src/nand2linux/fpga/n2l_de2_115.sdc'))
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    closure = elaborate(args.netlist,args.verilator) if args.elaborate else None
    netlist = Netlist(json.loads(args.netlist.read_text()))
    pairs = netlist.check()
    check_sdc(args.sdc.read_text(), [netlist.names[key] for key in netlist.regs])
    args.out.write_text(json.dumps({'register_pairs': pairs, 'pair_count': len(pairs), 'elaborated_sources': closure}, indent=2) + '\n')
    print(f'PASS: {len(pairs)} conservative product register pairs; registered sources and scoped SDC')


if __name__ == '__main__':
    main()
