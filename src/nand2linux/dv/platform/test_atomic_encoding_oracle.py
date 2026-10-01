"""Cheap negative checks; synthetic records are never execution evidence."""
import copy
import struct
import unittest
from .atomic_encoding_vectors import CODE, MASK, vectors, check, check_guard, check_image


class AtomicEncodingOracle(unittest.TestCase):
    def setUp(self):
        self.v = vectors()
        self.records = [{k: v for k, v in r.items() if k != 'nonzero_sc'} for r in self.v['rows']]
        for r, w in zip(self.records, self.v['rows']):
            if w['nonzero_sc']:
                r['rf_data'] = 7  # portable nonzero failure, deliberately not RTL's code
        self.reads = [(1, value) for value in self.v['reads']]

    def test_exact_positive_and_encoding_matrix(self):
        self.assertEqual(check(self.records, self.reads)['atomics'], 32)
        for flags in range(4):
            atoms = [r for r in self.records if r['instruction'] & 127 == 47 and (r['instruction'] >> 25) & 3 == flags]
            self.assertEqual(len(atoms), 8)
            self.assertEqual(sum((r['instruction'] >> 7) & 31 == 0 for r in atoms), 3)
            self.assertEqual({r['instruction'] >> 27 for r in atoms}, {0, 2, 3, 20, 28})
            self.assertEqual([r['mem_wdata'] for r in atoms if r.get('mem_write')],
                             [9, 11, 16, 16, 0xffffffff])
            self.assertEqual([r['rf_data'] for r in atoms if r['instruction'] >> 27 in (20, 28)], [16, 16])
            self.assertIn('lr.w' + ('', '.rl', '.aq', '.aqrl')[flags] + ' x0,(x8)', self.v['assembly'])
        self.assertLess(len(self.v['words'])*4, 512)

    def test_each_retirement_field_is_required(self):
        for i, row in enumerate(self.records):
            for key in row:
                bad = copy.deepcopy(self.records)
                bad[i][key] ^= 1
                if key == 'rf_data' and self.v['rows'][i]['nonzero_sc']:
                    bad[i][key] = 0
                with self.subTest(i=i, field=key), self.assertRaises(AssertionError):
                    check(bad, self.reads)

    def test_missing_duplicate_reordered_and_x0_effect(self):
        for bad in (self.records[:-1], self.records + [self.records[-1]], list(reversed(self.records))):
            with self.assertRaises(AssertionError): check(bad, self.reads)
        for i, row in enumerate(self.records):
            if row['instruction'] & 127 == 47 and (row['instruction'] >> 7) & 31 == 0:
                for field in ('rf_write_en', 'mem_valid'):
                    bad = copy.deepcopy(self.records); bad[i][field] ^= 1
                    with self.assertRaises(AssertionError): check(bad, self.reads)

    def test_coherent_read_values_status_and_count(self):
        for i in range(5):
            for replacement in ((0, self.reads[i][1]), (2, self.reads[i][1]), (1, self.reads[i][1] ^ 1)):
                bad = list(self.reads); bad[i] = replacement
                with self.assertRaises(AssertionError): check(self.records, bad)
        with self.assertRaises(AssertionError): check(self.records, self.reads[:-1])

    def test_guard_has_no_effect(self):
        raw = dict(pc=self.v['labels']['guard'], instruction=0x6f, rf_write_en=0,
                   mem_valid=0, csr_valid=0, csr_write=0, trap=0, priv=3)
        check_guard(raw)
        for key in raw:
            with self.assertRaises(AssertionError): check_guard(dict(raw, **{key: raw[key] ^ 1}))

    def test_total_budget_includes_unobserved_setup(self):
        from .atomic_encoding_vectors import MAX_CYCLES, STARTUP, EXECUTION, HALT, READ
        # initialize Timer100ns plus load_hex <=3 periods at40ns and
        # first sampler <=one period: <260ns; 16periods reserve640ns.
        self.assertGreater(16*40, 100 + 4*40)
        self.assertEqual(MAX_CYCLES, 16 + STARTUP + EXECUTION + HALT + 5*(READ+1))
        self.assertLess(len(self.v['words']), 128)
        self.assertLess((len(self.v['words']) + 3)//4 + 2, 32)

    def test_compiler_image_and_symbols_fail_closed(self):
        binary = b''.join(w.to_bytes(4, 'little') for w in self.v['words'])
        ident = b'\x7fELF\x01\x01\x01' + bytes(9)
        elf = struct.pack('<16sHHIIIIIHHHHHH', ident, 2, 243, 1, CODE, 52, 0, 0, 52, 32, 1, 0, 0, 0)
        elf += struct.pack('<8I', 1, 84, CODE, CODE, len(binary), len(binary), 5, 4) + binary
        check_image(elf, binary, self.v['labels'])
        for offset in (4, 5, 18, 24, 52, 60, 64, 68, 72, 84):
            bad = bytearray(elf); bad[offset] ^= 1
            with self.assertRaises((AssertionError, struct.error)): check_image(bad, binary, self.v['labels'])
        bad = bytearray(binary); bad[8] ^= 1
        with self.assertRaises(AssertionError): check_image(elf, bad, self.v['labels'])
        for name in self.v['labels']:
            with self.assertRaises(AssertionError): check_image(elf, binary, dict(self.v['labels'], **{name: CODE + 3}))
