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
    def __init__(self, tree, clock_names=None):
        self.nodes = list(walk(tree))
        self.names = {n['addr']: n['name'] for n in self.nodes if n['type'] == 'VAR'}
        self.regs = {}
        self.graph = defaultdict(set)
        self.procedures = {}
        # Preserve every writer for exact inventories. The legacy joined
        # report retains its last-procedure view; it cannot qualify a memory
        # with two physical ports as one register/capture process.
        self.all_procedures = defaultdict(list)
        self.expressions = {}
        self.guard_maps = {}
        for node in self.nodes:
            if node['type'] != 'ALWAYS':
                continue
            clocks = []
            for sense in walk(node.get('sentreep', [])):
                if sense['type'] == 'SENITEM' and sense.get('edgeType') == 'POS':
                    clocks += [self.names[r] for r in self.refs(sense.get('sensp', []))]
            if clock_names is None:
                clock = next(('mem' if c.endswith(('.controller_clk', '.clk_mem', '.mc_clk', '.mem_clk')) else 'cpu'
                              for c in clocks if c == 'clk' or c.endswith('.cpu_clock') or
                              c.endswith(('.controller_clk', '.clk_mem', '.mc_clk', '.mem_clk'))), None)
            else:
                matched = {clock_names[c] for c in clocks if c in clock_names}
                assert len(matched) <= 1, ('multiple mapped clocks', clocks)
                clock = next(iter(matched), None)
                assert clock is not None or not any(n['type']=='ASSIGNDLY' for n in walk(node.get('stmtsp', []))), (
                    'unclassified sequential clock', clocks)
            statements = node.get('stmtsp', [])
            if clock:
                procedure_destinations = set()
                for statement in walk(statements):
                    if statement['type'] != 'ASSIGNDLY':
                        continue
                    for dest in self.refs(statement.get('lhsp', []), 'WR'):
                        self.regs[dest] = clock
                        self.procedures[dest] = node
                        procedure_destinations.add(dest)
                        self.graph[dest] |= self.refs(statements, 'RD')
                for dest in procedure_destinations:
                    self.all_procedures[dest].append(node)
            else:
                for dest, reads in self.assignment_dependencies(statements):
                    self.graph[dest] |= reads
            for statement in walk(statements):
                if statement['type'] == 'ASSIGNW':
                    for dest in self.refs(statement.get('lhsp', []), 'WR'):
                        self.expressions[dest] = statement['rhsp']

    @classmethod
    def assignment_dependencies(cls, value, controls=frozenset()):
        """Join every assignment and branch selector, without joining sibling payloads.

        Both IF arms depend on its condition; every CASE arm depends on the
        selector. This remains conservative across procedural overwrites and
        arrays. Packed bit identity still requires the separate endpoint proof.
        """
        if isinstance(value, list):
            for child in value:
                yield from cls.assignment_dependencies(child, controls)
        elif isinstance(value, dict):
            kind = value.get('type')
            if kind in ('ASSIGN', 'ASSIGNW'):
                reads = cls.refs(value.get('rhsp', []), 'RD') | controls
                # Dynamic array/part-select indices are real launch controls.
                reads |= cls.refs(value.get('lhsp', []), 'RD')
                for dest in cls.refs(value.get('lhsp', []), 'WR'):
                    yield dest, reads
            elif kind == 'IF':
                selected = controls | cls.refs(value.get('condp', []), 'RD')
                yield from cls.assignment_dependencies(value.get('thensp', []), selected)
                yield from cls.assignment_dependencies(value.get('elsesp', []), selected)
            elif kind == 'CASE':
                selected = controls | cls.refs(value.get('exprp', []), 'RD')
                for item in value.get('itemsp', []):
                    yield from cls.assignment_dependencies(item.get('stmtsp', []),
                        selected | cls.refs(item.get('condsp', []), 'RD'))
            else:
                for child in value.values():
                    if isinstance(child, (dict, list)):
                        yield from cls.assignment_dependencies(child, controls)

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
            if not any(scope in self.names[dest] for scope in ('.u_n2l_soc.', '.u_soc.')):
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



class BitCones:
    """Conservative bit launch cones; separate from physical endpoint admission.

    Preserve packed selects, concatenation and branch controls. Arithmetic
    conservatively depends on all operand bits. Unpacked array elements are
    joined and explicitly reported; a physical-pair generator must expand and
    qualify them before using this result in SDC.
    """
    def __init__(self, netlist, boundaries=(), expand_dynamic=False):
        self.expand_dynamic = expand_dynamic
        self.expanded_dynamic_assignments = []
        self.boundaries=set(boundaries)
        self.net = netlist
        self.by_addr = {node['addr']: node for node in netlist.nodes if 'addr' in node}
        self.widths = {}
        self.assignments = defaultdict(list)
        self.graph = {}
        self.joined_arrays = set()
        self.joined_dynamic_destinations = set()
        self.opaque_types = set()
        self.excluded_class_members = set()
        for node in netlist.nodes:
            if node['type'] in ('ALWAYS','INITIAL','INITIALSTATIC'):
                self.collect(node.get('stmtsp', []))
            elif node['type'] == 'ASSIGNW':
                self.collect(node)

    @staticmethod
    def single(value):
        if isinstance(value, list):
            assert len(value) == 1, ('ambiguous expression',value)
            return value[0]
        return value

    @classmethod
    def constant(cls, value):
        node = cls.single(value)
        if node.get('type') != 'CONST':
            return None
        match = re.fullmatch(r"\d+'s?([hbd])([0-9a-fA-F]+)",node['name'])
        assert match, ('unsupported constant',node)
        return int(match[2],{'h':16,'b':2,'d':10}[match[1]])

    def dtype_width(self, addr):
        if addr in self.widths:
            return self.widths[addr]
        node = self.by_addr[addr]
        kind = node['type']
        if kind == 'BASICDTYPE':
            if 'range' in node:
                left,right = map(int,node['range'].split(':'))
                width = abs(left-right)+1
            else:
                width = {'int':32,'integer':32,'byte':8,'shortint':16,
                         'longint':64,'time':64}.get(node['keyword'],1)
        elif kind == 'STRUCTDTYPE':
            assert node.get('packed'), ('unpacked struct requires explicit field identity',node)
            width = max(int(member.get('lsb',0)) + self.dtype_width(member['refDTypep'])
                        for member in node['membersp'])
        elif kind == 'PACKARRAYDTYPE':
            left,right = map(int,node['declRange'].strip('[]').split(':'))
            width = (abs(left-right)+1)*self.dtype_width(node['refDTypep'])
        elif kind in ('REFDTYPE','ENUMDTYPE','UNPACKARRAYDTYPE'):
            width = self.dtype_width(node['refDTypep'])
        elif kind=='CLASSREFDTYPE':
            self.opaque_types.add(addr)
            width=1  # traversal sentinel; NEVER a physical width
        else:
            raise AssertionError(('unclassified data type',node))
        self.widths[addr] = width
        return width

    def width(self, value):
        node = self.single(value)
        return int(node['widthConst']) if 'widthConst' in node else self.dtype_width(node['dtypep'])

    def lvalue(self, value):
        node = self.single(value)
        kind = node['type']
        if kind == 'VARREF':
            assert node['access'] == 'WR', node
            return node['varp'],0,self.width(node),set()
        if kind == 'ARRAYSEL':
            variable,offset,width,controls = self.lvalue(node['fromp'])
            self.joined_arrays.add(variable)
            return variable,offset,width,controls | self.references(node['bitp'])
        if kind == 'SEL':
            variable,offset,parent_width,controls = self.lvalue(node['fromp'])
            lsb = self.constant(node['lsbp'])
            if lsb is None or offset is None:
                self.joined_dynamic_destinations.add(variable)
                return variable,None,parent_width,controls | self.references(node['lsbp'])
            return variable,offset+lsb,self.width(node),controls
        raise AssertionError(('unclassified destination',node))

    def bounded_values(self, value):
        """Exact small index ranges; refuse unknown/wide dynamic destinations."""
        node=self.single(value)
        const=self.constant(node)
        if const is not None:return {const}
        kind=node['type']
        if kind=='EXTEND':return self.bounded_values(node['lhsp'])
        if kind=='CONCAT':
            high=self.bounded_values(node['lhsp']);low=self.bounded_values(node['rhsp'])
            assert len(high)*len(low)<=16, ('unbounded concatenated index',node)
            return {(h<<self.width(node['rhsp']))|l for h in high for l in low}
        if kind in ('VARREF','SEL') and self.width(node)<=4:
            return set(range(1<<self.width(node)))
        raise AssertionError(('unclassified dynamic index range',node))

    def expanded_lvalue(self, value):
        node=self.single(value)
        if node['type']!='SEL':return None
        if self.constant(node['lsbp']) is not None:return None
        parent=self.single(node['fromp'])
        assert parent['type']=='VARREF' and parent['access']=='WR', ('unclassified dynamic lvalue parent',node)
        offsets=self.bounded_values(node['lsbp'])
        width=self.width(node);variable=parent['varp']
        assert all(0<=offset and offset+width<=self.width(parent) for offset in offsets), ('out-of-range dynamic slice',node)
        self.expanded_dynamic_assignments.append({'variable':self.net.names[variable],
            'offsets':sorted(offsets),'width':width,'lvalue_ast':node})
        return variable,offsets,width,self.references(node['lsbp'])

    def collect(self, value, controls=frozenset()):
        if isinstance(value,list):
            for child in value:self.collect(child,controls)
        elif isinstance(value,dict):
            kind = value.get('type')
            if kind in ('ASSIGN','ASSIGNW','ASSIGNDLY'):
                lhs=self.single(value['lhsp'])
                if lhs['type']=='MEMBERSEL':
                    owner=self.single(lhs['fromp'])
                    assert self.by_addr[owner['dtypep']]['type']=='CLASSREFDTYPE', ('unclassified non-class member',lhs)
                    self.excluded_class_members.add(lhs['varp'])
                    return
                expanded=self.expanded_lvalue(value['lhsp']) if self.expand_dynamic else None
                if expanded is not None:
                    variable,offsets,width,index_refs=expanded
                    for offset in offsets:
                        self.assignments[variable].append((offset,width,value['rhsp'],controls|index_refs))
                else:
                    variable,offset,width,index_refs = self.lvalue(value['lhsp'])
                    if offset is None:
                        offset=0
                        index_refs |= self.references(value['rhsp'])
                    self.assignments[variable].append((offset,width,value['rhsp'],controls|index_refs))
                # Verilator lowers function arguments/results into assignments
                # embedded in RHS STMTEXPR nodes; retain their launch cones.
                self.collect(value['rhsp'],controls)
            elif kind == 'IF':
                # Function calls in selectors also contain lowered argument
                # assignments. Their leaves must resolve before either arm.
                self.collect(value['condp'],controls)
                condition = controls | self.references(value['condp'])
                self.collect(value.get('thensp',[]),condition)
                self.collect(value.get('elsesp',[]),condition)
            elif kind == 'CASE':
                self.collect(value['exprp'],controls)
                condition = controls | self.references(value['exprp'])
                for item in value.get('itemsp',[]):
                    self.collect(item.get('condsp',[]),controls)
                    self.collect(item.get('stmtsp',[]),condition|self.references(item.get('condsp',[])))
            else:
                for child in value.values():
                    if isinstance(child,(dict,list)):self.collect(child,controls)

    def references(self, value, bits=None):
        if isinstance(value,list):
            if not value:return set()
            return set().union(*(self.references(child,bits) for child in value))
        if not isinstance(value,dict) or 'type' not in value:return set()
        kind = value['type']
        if kind == 'CONST':return set()
        if 'dtypep' not in value and 'widthConst' not in value:
            result=set()
            for child in value.values():
                if isinstance(child,(dict,list)):result |= self.references(child)
            return result
        width = self.width(value)
        selected = set(range(width)) if bits is None else {b for b in bits if 0<=b<width}
        if not selected:return set()
        if kind == 'VARREF':
            if value.get('access')=='WR':return set()
            return {(value['varp'],bit) for bit in selected}
        if kind == 'SEL':
            lsb = self.constant(value['lsbp'])
            if lsb is not None:
                return self.references(value['fromp'],{lsb+bit for bit in selected})
            return self.references(value['fromp'])|self.references(value['lsbp'])
        if kind == 'ARRAYSEL':
            self.joined_arrays |= self.net.refs(value['fromp'])
            return self.references(value['fromp'],selected)|self.references(value['bitp'])
        if kind == 'CONCAT':
            low_width = self.width(value['rhsp'])
            return (self.references(value['rhsp'],{b for b in selected if b<low_width}) |
                    self.references(value['lhsp'],{b-low_width for b in selected if b>=low_width}))
        if kind == 'COND':
            return (self.references(value['condp'])|self.references(value['thenp'],selected)|
                    self.references(value['elsep'],selected))
        if kind in ('AND','OR','XOR','NOT'):
            return set().union(*(self.references(value.get(key,[]),selected) for key in ('lhsp','rhsp')))
        if kind in ('EXTEND','EXTENDS'):
            child_width = self.width(value['lhsp'])
            child_bits = {b for b in selected if b<child_width}
            if kind=='EXTENDS' and any(b>=child_width for b in selected):child_bits.add(child_width-1)
            return self.references(value['lhsp'],child_bits)
        # Comparisons, variable shifts and arithmetic may affect every output
        # bit from every selected operand bit; retain their complete cones.
        result = set()
        for child in value.values():
            if isinstance(child,(dict,list)):
                if isinstance(child,list):
                    for item in child:result |= self.references(item)
                else:result |= self.references(child)
        return result

    def dependencies(self, variable, bit):
        key = variable,bit
        if key not in self.graph:
            refs = set()
            for offset,width,rhs,controls in self.assignments.get(variable,[]):
                if offset<=bit<offset+width:
                    refs |= self.references(rhs,{bit-offset}) | controls
            self.graph[key] = refs
        return self.graph[key]

    def leaves(self, variable, bits):
        todo=[(variable,bit) for bit in bits]
        seen=set();registered=set();external=set()
        while todo:
            key=todo.pop()
            if key[0] in self.boundaries:
                external.add(key)
                continue
            assert key[0] not in self.excluded_class_members, ('opaque class member launch',key)
            assert self.by_addr[key[0]]['dtypep'] not in self.opaque_types, ('opaque non-RTL launch',key)
            if key[0] in self.net.regs:registered.add(key)
            elif key not in seen:
                seen.add(key)
                if key[0] not in self.assignments:external.add(key)
                else:todo.extend(self.dependencies(*key))
        return registered,external


def dq_input_boundary(netlist, cones):
    """Identify the direct physical DQ capture input, including flattened aliases.

    A fixture can replace the SoC port reference with its connected net. Cut
    only that verified, direct 32-bit input, never arbitrary model dependencies.
    """
    captures=[key for key,name in netlist.names.items()
              if name.endswith('.u_n2l_sdram_ctrl.g_fast_io.dq_input_q')]
    assert len(captures)==1, ('missing DQ capture',captures)
    assignments=cones.assignments[captures[0]]
    assert len(assignments)==1, ('DQ capture assignments',assignments)
    offset,width,rhs,controls=assignments[0]
    expression=cones.single(rhs)
    assert offset==0 and width==32 and not controls and expression['type']=='VARREF', (
        'DQ input is not a direct 32-bit pin net',assignments)
    pin=expression['varp']
    assert pin not in netlist.regs and cones.dtype_width(cones.by_addr[pin]['dtypep'])==32
    assert netlist.names[pin].split('.')[-1] in ('dram_dq','DRAM_DQ'), (
        'unrecognized flattened physical DQ alias',netlist.names[pin])
    return {pin},dict(capture=netlist.names[captures[0]],input=netlist.names[pin],bits=[31,0])


def bit_pair_inventory(netlist):
    """Inventory conservative real variable/bit dependencies before SDC admission.

    Array elements remain explicitly joined, so this report cannot supply
    physical endpoints yet. Includes same-fast-domain aligned-held launch
    pairs as well as both directions of the related-clock boundary.
    """
    cones=BitCones(netlist)
    pin_boundaries,pin_binding=dq_input_boundary(netlist,cones)
    cones.boundaries=pin_boundaries
    cache={}
    filtered={}
    grouped=defaultdict(lambda:defaultdict(set))
    external_grouped=defaultdict(lambda:defaultdict(set))
    for destination_index,(destination,clock) in enumerate(netlist.regs.items()):
        if destination_index%100==0:
            print(f'bit inventory progress: register {destination_index}/{len(netlist.regs)}; cached cones {len(cache)}',flush=True)
        if not any(scope in netlist.names[destination] for scope in ('.u_n2l_soc.','.u_soc.')):
            continue
        width=cones.dtype_width(cones.by_addr[destination]['dtypep'])
        for destination_bit in range(width):
            for variable,bit in cones.dependencies(destination,destination_bit):
                key=variable,bit
                if key not in cache:
                    cache[key]=cones.leaves(variable,[bit])
                role=key,clock
                if role not in filtered:
                    registered,external=cache[key]
                    filtered[role]={(source,source_bit) for source,source_bit in registered
                        if netlist.regs[source]!=clock or
                        (clock=='mem' and netlist.names[source].endswith(
                            ('.xdom_hold_view','.xdom_boot_view')))}
                for source,source_bit in filtered[role]:
                    grouped[source,destination][destination_bit].add(source_bit)
                for source,source_bit in cache[key][1]:
                    external_grouped[source,destination][destination_bit].add(source_bit)
    pairs=[]
    for (source,destination),bits in sorted(grouped.items(),key=lambda item:
            (netlist.names[item[0][0]],netlist.names[item[0][1]])):
        pairs.append(dict(source=netlist.names[source],source_clock=netlist.regs[source],
                          destination=netlist.names[destination],destination_clock=netlist.regs[destination],
                          destination_bits={str(bit):sorted(sources) for bit,sources in sorted(bits.items())}))
    external_pairs=[dict(source=netlist.names[source],
        source_kind='physical_dq_input' if source in pin_boundaries else 'unclassified_external',
        destination=netlist.names[destination],destination_clock=netlist.regs[destination],
        destination_bits={str(bit):sorted(sources) for bit,sources in sorted(bits.items())})
        for (source,destination),bits in sorted(external_grouped.items(),key=lambda item:
            (netlist.names[item[0][0]],netlist.names[item[0][1]]))]
    return dict(physical_input_boundaries=[netlist.names[v] for v in pin_boundaries],
                physical_input_binding=pin_binding,external_pairs=external_pairs,
                qualification='Conservative bit pairs only; joined array elements and physical identity/enable/SDC classification pending.',
                register_pair_count=len(pairs),bit_pair_count=sum(len(sources) for pair in pairs
                    for sources in pair['destination_bits'].values()),register_pairs=pairs,
                joined_arrays=sorted(netlist.names[v] for v in cones.joined_arrays),
                joined_dynamic_destinations=sorted(netlist.names[v] for v in cones.joined_dynamic_destinations))


def request_cone_report(netlist, suffix='.g_mc_crossing.u_mc_crossing.cpu_request'):
    cones=BitCones(netlist)
    request=netlist.one(suffix)
    dtype=cones.by_addr[cones.by_addr[request]['dtypep']]
    while dtype['type']=='REFDTYPE':dtype=cones.by_addr[dtype['refDTypep']]
    assert dtype['type']=='STRUCTDTYPE' and dtype.get('packed'), dtype
    fields={}
    for member in dtype['membersp']:
        offset=int(member.get('lsb',0))
        width=cones.dtype_width(member['refDTypep'])
        registered,external=cones.leaves(request,range(offset,offset+width))
        sources=defaultdict(list)
        for variable,bit in registered:sources[variable].append(bit)
        fields[member['name']]={
            'request_bits':[offset+width-1,offset],
            'sources':[{'name':netlist.names[variable],'clock':netlist.regs[variable],
                        'bits':sorted(bits)} for variable,bits in
                       sorted(sources.items(),key=lambda item:netlist.names[item[0]])],
            'external':[{'name':netlist.names[variable],'bit':bit}
                        for variable,bit in sorted(external)],
        }
    return {
        'qualification':'Conservative packed-bit source cones only; NOT physical register-pair or SDC admission.',
        'fields':fields,
        'joined_arrays':sorted(netlist.names[variable] for variable in cones.joined_arrays),
        'joined_dynamic_destinations':sorted(netlist.names[variable]
                                            for variable in cones.joined_dynamic_destinations),
    }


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


def elaborate(netlist_path, verilator, target_name='n2l_linux_shell_fast'):
    root = Path(__file__).resolve().parents[3]
    target = json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets'][target_name]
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
    parser.add_argument('--bit-pairs', action='store_true', help='inventory conservative bit pairs, including aligned-held same-fast paths; not physical SDC admission')
    parser.add_argument('--request-cones', action='store_true', help='inventory step(c) packed request launch bits; does not qualify physical endpoints or SDC')
    parser.add_argument('--target', default='n2l_linux_shell_fast', help='registry composition for AST elaboration')
    parser.add_argument('--elaborate', action='store_true', help='generate the canonical fast SoC AST first; run the host compile gate before this action')
    parser.add_argument('--verilator', default=os.environ.get('VERILATOR','verilator'))
    parser.add_argument('--sdc', type=Path, default=Path('src/nand2linux/fpga/n2l_de2_115.sdc'))
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    analyzer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    closure = elaborate(args.netlist,args.verilator,args.target) if args.elaborate else None
    netlist_bytes=args.netlist.read_bytes()
    netlist = Netlist(json.loads(netlist_bytes))
    if args.request_cones or args.bit_pairs:
        assert not (args.request_cones and args.bit_pairs), 'choose one inventory mode'
        report=request_cone_report(netlist) if args.request_cones else bit_pair_inventory(netlist)
        report.update(netlist=str(args.netlist),
                      netlist_sha256=hashlib.sha256(netlist_bytes).hexdigest(),
                      analyzer_sha256=analyzer_sha256,elaborated_sources=closure)
        args.out.write_text(json.dumps(report,indent=2)+'\n')
        print('INVENTORY: source/bit dependencies; physical pair/enable/SDC proof remains separate')
        return
    pairs = netlist.check()
    check_sdc(args.sdc.read_text(), [netlist.names[key] for key in netlist.regs])
    args.out.write_text(json.dumps({'register_pairs': pairs, 'pair_count': len(pairs), 'elaborated_sources': closure}, indent=2) + '\n')
    print(f'PASS: {len(pairs)} conservative product register pairs; registered sources and scoped SDC')


if __name__ == '__main__':
    main()
