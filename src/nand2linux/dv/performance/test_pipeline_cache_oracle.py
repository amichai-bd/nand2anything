"""Independent byte-mask and tag-layout adversarial vectors."""

import unittest

from .pipeline_cache_oracle import ByteMemory, selected_data_address


class CacheOracle(unittest.TestCase):
    def test_every_mask_preserves_other_bytes(self):
        for mask in range(16):
            mem = ByteMemory()
            before = [mem.byte(0x100+i) for i in range(16)]
            mem.store(0x104, 0x87654321, mask)
            wanted = before[:]
            for lane in range(4):
                if mask & (1 << lane):
                    wanted[4+lane] = [0x21, 0x43, 0x65, 0x87][lane]
            self.assertEqual(mem.line(0x100).to_bytes(16, 'little'), bytes(wanted))

    def test_overlapping_and_disjoint_writes(self):
        mem = ByteMemory()
        mem.store(0, 0x11223344, 15)
        mem.store(0, 0xaabbccdd, 5)
        mem.store(0, 0x87654321, 6)
        self.assertEqual(mem.read(0), 0x116543dd)

    def test_distinct_way_and_set_addresses(self):
        tags = [0x123, 0x234, 0x345, 0x456]
        packed = (15 << 8) | sum(tag << (12+22*way) for way, tag in enumerate(tags))
        for way, tag in enumerate(tags):
            for index in (0, 1, 63):
                addr = (tag << 10) | (index << 4)
                self.assertEqual(selected_data_address(addr, 1, packed), index*4+way)
        self.assertIsNone(selected_data_address(0x789 << 10, 1, packed))

    def test_fill_only_reads_dirty_victim(self):
        tags = sum((way+1) << (12+22*way) for way in range(4))
        self.assertIsNone(selected_data_address(0, 3, 0))
        self.assertIsNone(selected_data_address(0, 3, tags | (15 << 8)))
        self.assertEqual(selected_data_address(0x30, 3, tags | (15 << 8) | (2 << 4) | 1), 13)

    def test_duplicate_tag_is_rejected(self):
        with self.assertRaisesRegex(AssertionError, 'duplicate valid tags'):
            selected_data_address(0, 1, 3 << 8)
