import unittest
from src.nand2linux.tools import n2l_boot as boot


class CachedBootTests(unittest.TestCase):
    def test_pinned_layout_and_link_assertions(self):
        regions = boot.pinned_layout()
        self.assertEqual(regions["bootrom"], {"base": 0x80000000, "size": 4096})
        self.assertEqual(regions["n2l_data"], {"base": 0x80100000, "size": 65536})
        linker = boot.render_linker(regions)
        for text in ("__stack_size = 0x1000", "__stack_top = ORIGIN(DATA) + LENGTH(DATA)",
                     "ASSERT(_start == ORIGIN(BOOTROM)", "ASSERT(SIZEOF(.data) == 0",
                     "ASSERT(__bss_end <= __stack_bottom", "KEEP(*(.text.start))"):
            self.assertIn(text, linker)

    def test_packing_independent_roundtrip(self):
        for size in (4, 16, 20, 4096):
            data = bytes((index * 37 + 11) & 255 for index in range(size))
            rows = boot.pack_rom(data).splitlines()
            self.assertEqual(len(rows), 256)
            self.assertTrue(all(len(row) == 32 for row in rows))
            decoded = b"".join(int(row, 16).to_bytes(16, "little") for row in rows)
            self.assertEqual(decoded, data + bytes(4096 - size))
        self.assertEqual(boot.pack_rom(bytes(range(16))).splitlines()[0], "0f0e0d0c0b0a09080706050403020100")

    def test_bad_sizes(self):
        for size in (0, 1, 3, 4095, 4097, 4100):
            with self.assertRaises(ValueError):
                boot.pack_rom(bytes(size))

    def test_map_mutations(self):
        text = boot.MAP.read_text()
        for wrong in (text.replace("  - name: bootrom", "  - name: ram"),
                      text.replace("  - name: bootrom", "  - name: absent"),
                      text + "\nregions:\n", text.replace("    base: 0x80100000", "    base: 0x80000000"),
                      text.replace("    base: 0x80100000", "    base: 0xffffffff"),
                      text.replace("    base: 0x80100000", "    base: 0x80100000\n    base: 0x80100000")):
            with self.assertRaises(ValueError):
                boot.layout_from_text(wrong)


if __name__ == "__main__":
    unittest.main()
