"""Independent byte-mask and tag-layout adversarial vectors."""

import unittest

from src.nand2linux.dv.cache.cache_geometry import SMALLEST, PRODUCT, I_PRODUCT, CacheGeometry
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
        for geometry in (PRODUCT, SMALLEST):
            packed = geometry.encode_entry(tags, valid=15)
            for way, tag in enumerate(tags):
                for index in (0, 1, geometry.sets-1):
                    addr = (tag << geometry.tag_lsb) | (index << 4)
                    with self.subTest(geometry=geometry, way=way, index=index):
                        self.assertEqual(selected_data_address(addr, 1, packed, geometry), index*4+way)
            self.assertIsNone(selected_data_address(0x789 << geometry.tag_lsb, 1, packed, geometry))

    def test_product_split_is_page_number_tag(self):
        # 16 KiB: offset [3:0], set [11:4], tag [31:12] = the Sv32 PPN
        self.assertEqual((PRODUCT.sets, PRODUCT.tag_bits, PRODUCT.way_bytes, PRODUCT.size_bytes),
                         (256, 20, 4096, 16384))
        self.assertEqual((SMALLEST.sets, SMALLEST.tag_bits, SMALLEST.way_bytes, SMALLEST.size_bytes),
                         (64, 22, 1024, 4096))
        address = 0x8123_4567
        self.assertEqual((PRODUCT.tag_of(address), PRODUCT.set_of(address)), (0x81234, 0x56))
        self.assertEqual(PRODUCT.entry_bits, 92)
        self.assertEqual(SMALLEST.entry_bits, 100)
        # The 4 KiB tag RAM layout is unchanged: tag[way] at 12 + 22*way
        self.assertEqual(SMALLEST.encode_entry([0, 1, 0, 0]), 1 << 34)
        # A way larger than one page is rejected (VIPT-ready bound)
        with self.assertRaises(ValueError):
            CacheGeometry(9)

    def test_per_side_geometry_rule(self):
        # The D side keeps one way within the 4 KiB page; the physically
        # indexed I side has no page rule (64 KiB: 1024 sets x 4 ways)
        with self.assertRaises(ValueError):
            CacheGeometry(9, data_side=True)
        large_i = CacheGeometry(10, data_side=False)
        self.assertEqual((large_i.sets, large_i.ways, large_i.way_bytes, large_i.size_bytes, large_i.tag_bits),
                         (1024, 4, 16384, 65536, 18))
        with self.assertRaises(ValueError):
            CacheGeometry(6, way_bits=0)

    def test_product_i_geometry(self):
        # D2: 64 KiB, 8 ways, 512 sets, 8 KiB per way; the set index uses the
        # translated address bit 12 (physically indexed)
        self.assertEqual((I_PRODUCT.sets, I_PRODUCT.ways, I_PRODUCT.way_bytes, I_PRODUCT.size_bytes,
                          I_PRODUCT.tag_bits, I_PRODUCT.tag_lsb), (512, 8, 8192, 65536, 19, 13))

    def test_eight_way_layout_round_trips(self):
        geometry = CacheGeometry(9, way_bits=3, data_side=False)  # 64 KiB, 8 ways
        self.assertEqual(geometry.entry_bits, 8 * (geometry.tag_bits + 3))
        tags = [0x100 + way for way in range(8)]
        packed = geometry.encode_entry(tags, valid=0xff, modified=0x0f, mru=0x81)
        self.assertEqual(geometry.decode_entry(packed), (0xff, 0x0f, 0x81, tags))
        address = (tags[5] << geometry.tag_lsb) | (0x1a3 << 4)
        self.assertEqual(selected_data_address(address, 1, packed, geometry), (0x1a3 << 3) | 5)

    def test_fill_only_reads_dirty_victim(self):
        for geometry in (PRODUCT, SMALLEST):
            tags = geometry.encode_entry([1, 2, 3, 4])
            self.assertIsNone(selected_data_address(0, 3, 0, geometry))
            self.assertIsNone(selected_data_address(0, 3, tags | (15 << 8), geometry))
            self.assertEqual(selected_data_address(0x30, 3, tags | (15 << 8) | (2 << 4) | 1, geometry), 13)

    def test_duplicate_tag_is_rejected(self):
        with self.assertRaisesRegex(AssertionError, 'duplicate valid tags'):
            selected_data_address(0, 1, 3 << 8, PRODUCT)
