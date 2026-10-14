"""Exhaustive image ordering and fail-closed ROM canonicalization checks."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest
from src.nand2linux.tools import n2l_asic_rom as rom


class RomBindingTests(unittest.TestCase):
    def setUp(self):
        self.image = rom.ROOT/'src/nand2linux/dv/other/rom_images/n2l_boot_rom_fixture.hex'
        self.sha = hashlib.sha256(self.image.read_bytes()).hexdigest()
        self.bits = rom.image_bits(self.image, self.sha)
        self.cell = {'type': '$mem_v2', 'parameters': {
            **{k: f'{v:032b}' for k,v in rom.GEOMETRY.items()},
            'MEMID': '\\'+rom.CELL, 'INIT': 'x'*32768},
            'connections': {'RD_DATA': list(range(128))}}
        self.before = {'modules': {rom.TOP: {'cells': {rom.CELL: self.cell}}}}
        self.after = copy.deepcopy(self.before)
        self.after['modules'][rom.TOP]['cells'][rom.CELL]['parameters']['INIT'] = self.bits

    def test_every_address_matches_image_and_mutation_is_rejected(self):
        words = rom.rom_image.parse_hex_file(self.image,128,256).words
        for address, word in enumerate(words):
            low = (255-address)*128
            self.assertEqual(int(self.bits[low:low+128],2), word)
            altered = copy.deepcopy(self.after)
            bits = list(self.bits)
            bits[low] = '1' if bits[low] == '0' else '0'
            rom.rom_cell(altered)['parameters']['INIT'] = ''.join(bits)
            with self.assertRaisesRegex(ValueError, 'all 256 words'):
                rom.verify(altered, self.bits)
        result = rom.verify(self.after, self.bits, before=self.before)
        self.assertEqual(result['rom_bits_checked'], 32768)
        self.assertTrue(result['only_rom_init_changed'])

    def test_unknown_partial_wrong_geometry_and_other_mutation_rejected(self):
        rom.verify(self.before,self.bits,unbound=True)
        with self.assertRaisesRegex(ValueError, 'all 256 words'):
            rom.verify(self.before,self.bits)
        for key in rom.GEOMETRY:
            wrong=copy.deepcopy(self.before)
            wrong['modules'][rom.TOP]['cells'][rom.CELL]['parameters'][key] = '111111111'
            with self.assertRaisesRegex(ValueError,'exact read-only'):
                rom.verify(wrong,self.bits,unbound=True)
        wrong=copy.deepcopy(self.before)
        rom.rom_cell(wrong)['parameters']['INIT']='0'+'x'*32767
        with self.assertRaisesRegex(ValueError,'partial'):
            rom.verify(wrong,self.bits,unbound=True)
        wrong=copy.deepcopy(self.after)
        rom.rom_cell(wrong)['connections']['RD_DATA'][0]=999
        with self.assertRaisesRegex(ValueError,'other than'):
            rom.verify(wrong,self.bits,before=self.before)
        with self.assertRaisesRegex(ValueError,'hierarchy'):
            rom.verify({'modules':{}},self.bits)

    def test_binding_is_generated_under_workdir_and_pins_bytes(self):
        with tempfile.TemporaryDirectory(dir=rom.ROOT/'workdir') as tmp:
            result=rom.emit_binding(self.image,Path(tmp))
            text=Path(result['path']).read_text()
            self.assertIn('select -assert-count 1',text)
            self.assertLess(text.index('yosys flatten'), text.index('yosys proc'))
            self.assertIn('setparam -set INIT 32768\'h',text)
            self.assertEqual(result['image_sha256'],self.sha)
            self.assertEqual(result,rom.emit_binding(self.image,Path(tmp)))
            Path(result['path']).write_text(text+'# changed\n')
            with self.assertRaisesRegex(ValueError,'different ROM binding'):
                rom.emit_binding(self.image,Path(tmp))
        with self.assertRaisesRegex(ValueError,'workdir'):
            rom.emit_binding(self.image,rom.ROOT/'src')
        with self.assertRaisesRegex(ValueError,'changed'):
            rom.image_bits(self.image,'0'*64)


if __name__=='__main__':
    unittest.main()
