"""Validation (not generation) of the transferred memory-map consumers against the current map.

`src/nand2linux/rtl/core/n2l_pkg.sv`, `src/nand2linux/sw/include/n2l/memory_map.h` and
`src/nand2linux/sw/platform/nand2linux.dts` carry values generated upstream and transferred by the source
manifest; no generator exists in this repository. Every value they annotate with `cfg: <path>` (and every
device-tree `reg` annotated with `regions.<name>`) must equal the value in `cfg/memory_map.yaml`, and each
consumer's provenance header must name the current map hash. A mismatch is a finding to fix deliberately in the
map or the consumer, never by editing an expected literal here.

Run: python3 -m unittest src.nand2linux.tools.tests.test_memory_map_consumers
"""
import hashlib
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
PROJECT = ROOT / 'src/nand2linux'
MAP = PROJECT / 'cfg/memory_map.yaml'
PIN = PROJECT / 'cfg/memory_map_pin.json'
PKG = PROJECT / 'rtl/core/n2l_pkg.sv'
HEADER = PROJECT / 'sw/include/n2l/memory_map.h'
DTS = PROJECT / 'sw/platform/nand2linux.dts'
PKG_LINE_RE = re.compile(r'^\s*(?:localparam|parameter)\s+(?:[\w ]+?\s+)?(?:\[[^\]]*\]\s+)?(\w+)\s*=\s*([^;]+);\s*// cfg: ([\w./]+)\s*$')
H_LINE_RE = re.compile(r'^#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\d+)u?\s*/\* cfg: ([\w./]+) \*/\s*$')
DTS_REG_RE = re.compile(r'reg = <(0x[0-9a-fA-F]+) (0x[0-9a-fA-F]+)>;\s*/\* regions\.(\w+)')
RANGE_RE = re.compile(r'^(\d+):(\d+)$')


def load_map():
    """The map's free-text `description:` values contain ': ' sequences PyYAML rejects; they carry no values."""
    raw = MAP.read_text()
    text = '\n'.join(l for l in raw.split('\n') if not re.match(r'^\s*description:', l))
    return yaml.safe_load(text), hashlib.sha256(raw.encode()).hexdigest()


def lookup(doc, path):
    node = doc
    for part in path.split('.'):
        if isinstance(node, list):
            hits = [x for x in node if isinstance(x, dict) and x.get('name') == part]
            if len(hits) != 1:
                raise KeyError(path)
            node = hits[0]
        elif isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, dict):
            hits = [x for v in node.values() if isinstance(v, list) for x in v if isinstance(x, dict) and x.get('name') == part]
            if len(hits) != 1:
                raise KeyError(path)
            node = hits[0]
        else:
            raise KeyError(path)
    return node


def to_int(value):
    if isinstance(value, bool):
        raise ValueError(value)
    if isinstance(value, int):
        return value
    return int(str(value).replace('_', ''), 0)


def sv_literal(text):
    tok = text.strip()
    m = re.match(r"^(?:\d+)?'([hdb])([0-9a-fA-F_xX]+)$", tok)
    if m:
        return int(m.group(2).replace('_', ''), {'h': 16, 'd': 10, 'b': 2}[m.group(1)])
    return int(tok.replace('_', ''), 0)


def expected_for(name, spec):
    """The scalar a consumer parameter encodes for a map entry: a plain value, or for a field spec
    ('msb:lsb' or {'bit': n}) the part its name suffix selects (_BIT/_LSB -> lsb, _MSB -> msb, _WIDTH -> width,
    _MASK -> mask)."""
    if isinstance(spec, dict) and 'bit' in spec:
        msb = lsb = int(spec['bit'])
    elif isinstance(spec, str) and RANGE_RE.match(spec):
        msb, lsb = (int(x) for x in RANGE_RE.match(spec).groups())
    else:
        return to_int(spec)
    if name.endswith(('_BIT', '_LSB', '_SHIFT')):
        return lsb
    if name.endswith('_MSB'):
        return msb
    if name.endswith('_WIDTH'):
        return msb - lsb + 1
    if name.endswith('_MASK'):
        return ((1 << (msb - lsb + 1)) - 1) << lsb
    raise ValueError(f'{name}: field spec {spec!r} but the name selects no part')


class MemoryMapConsumerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc, cls.map_sha = load_map()

    def expect(self, name, path):
        if '/' in path:
            # a 64-bit constant assembled from two 32-bit map values: `...hi/...lo`
            head, tail = path.rsplit('.', 1)
            hi, lo = tail.split('/')
            return (to_int(lookup(self.doc, f'{head}.{hi}')) << 32) | to_int(lookup(self.doc, f'{head}.{lo}'))
        return expected_for(name, lookup(self.doc, path))

    def test_package_constants_match_the_map(self):
        checked = 0
        names = set()
        for i, line in enumerate(PKG.read_text().split('\n'), 1):
            if '// cfg:' not in line:
                continue
            m = PKG_LINE_RE.match(line)
            self.assertIsNotNone(m, f'n2l_pkg.sv:{i}: annotated line outside the parameter grammar: {line.strip()[:90]}')
            name, literal, path = m.groups()
            names.add(name)
            with self.subTest(line=i, name=name, path=path):
                self.assertEqual(sv_literal(literal), self.expect(name, path))
            checked += 1
        self.assertEqual(checked, 186)
        self.assertTrue({"UART16550_RX_DIAG_OFFSET",
                         "UART16550_MUX_RX_DROPPED_OFFSET"} <= names)

    def test_header_defines_match_the_map(self):
        checked = 0
        names = set()
        text = HEADER.read_text()
        for i, line in enumerate(text.split('\n'), 1):
            if '/* cfg:' not in line:
                continue
            m = H_LINE_RE.match(line)
            self.assertIsNotNone(m, f'memory_map.h:{i}: annotated define outside the grammar: {line.strip()[:90]}')
            name, literal, path = m.groups()
            names.add(name)
            with self.subTest(line=i, name=name, path=path):
                self.assertEqual(int(literal, 0), self.expect(name, path))
            checked += 1
        self.assertEqual(checked, 140)
        self.assertTrue({"N2L_UART16550_RX_DIAG_OFFSET",
                         "N2L_UART16550_MUX_RX_DROPPED_OFFSET"} <= names)
        # unannotated MASK/SHIFT pairs are consistent with each other (contiguous mask, shift = its lsb)
        defines = dict(re.findall(r'^#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\d+)u?', text, re.M))
        pairs = 0
        for name, value in defines.items():
            if name.endswith('_MASK'):
                mask = int(value, 0)
                self.assertNotEqual(mask, 0, name)
                lsb = (mask & -mask).bit_length() - 1
                if mask >> lsb != (1 << (mask >> lsb).bit_length()) - 1:
                    # a register-level mask: the union of that register's field masks
                    fields = [int(v, 0) for n, v in defines.items() if n.startswith(name[:-5] + '_') and n.endswith('_MASK')]
                    self.assertTrue(fields, f'{name}: mask not contiguous and no field masks share its prefix')
                    union = 0
                    for f in fields:
                        union |= f
                    self.assertEqual(mask, union, f'{name}: register mask is not the union of its field masks')
                    continue
                shift = defines.get(name[:-5] + '_SHIFT')
                if shift is not None:
                    self.assertEqual(int(shift, 0), lsb, name)
                    pairs += 1
        self.assertGreater(pairs, 0)

    def test_device_tree_regs_match_the_map_regions(self):
        checked = 0
        for i, line in enumerate(DTS.read_text().split('\n'), 1):
            m = DTS_REG_RE.search(line)
            if not m:
                continue
            region = lookup(self.doc, 'regions.' + m.group(3))
            with self.subTest(line=i, region=m.group(3)):
                self.assertEqual((int(m.group(1), 16), int(m.group(2), 16)), (to_int(region['base']), to_int(region['size'])))
            checked += 1
        self.assertEqual(checked, 9)

    def test_provenance_headers_name_the_current_map_and_this_validation(self):
        import json
        self.assertEqual(json.loads(PIN.read_text())['sha256'], self.map_sha)
        for path in (PKG, HEADER, DTS):
            head = '\n'.join(path.read_text().split('\n')[:24])
            with self.subTest(file=path.name):
                self.assertIn(f'cfg/memory_map.yaml (sha256 {self.map_sha})', head)
                self.assertIn('verified against', head)
                self.assertIn('test_memory_map_consumers', head)
                self.assertNotIn('cfg/cached/memory_map.yaml', head)
                self.assertNotIn('tools/build/dts.py', head)


if __name__ == '__main__':
    unittest.main()
