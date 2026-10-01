"""Pinned ROM inputs and bounded, public-retirement handoff oracle (no builds)."""
import hashlib
import json
from pathlib import Path
import struct
from .shell_image import check_dtb
from src.nand2linux.tools.n2l_boot import pack_rom

CONTRACT = Path(__file__).resolve().parents[2] / 'cfg/rom_shell.json'
BANNER = '\r\nn2l-boot N2L1\r\n'
ACK = '\x06'


def checked_rom(directory, images, staged=None):
    """Check existing artifacts; staging MUST precede simulator elaboration."""
    if not directory or not Path(directory).is_absolute():
        raise ValueError('N2L_ROM_INPUTS must explicitly name an absolute ROM directory')
    pins = json.loads(CONTRACT.read_text())
    blobs = {}
    for name, key in (('n2l_boot_rom.hex', 'rom_hex_sha256'),
                      ('boot_loader.bin', 'rom_bin_sha256'),
                      ('boot_loader.elf', 'rom_elf_sha256')):
        path = Path(directory) / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'missing/nonregular ROM input: {name}')
        blobs[name] = path.read_bytes()
        if hashlib.sha256(blobs[name]).hexdigest() != pins[key]:
            raise ValueError(f'ROM input hash mismatch: {name}')
    binary, elf = blobs['boot_loader.bin'], blobs['boot_loader.elf']
    if pack_rom(binary).encode('ascii') != blobs['n2l_boot_rom.hex']:
        raise ValueError('ROM packing mismatch')
    # Exact ELF pin above fixes its format and segment layout. Bind the loaded
    # executable bytes to the binary, not just two unrelated artifact names.
    if (elf[:7] != b'\x7fELF\x01\x01\x01' or
            struct.unpack_from('<I', elf, 24)[0] != pins['rom_base'] or
            elf[0x1000:0x1000 + len(binary)] != binary):
        raise ValueError('ROM ELF/binary binding mismatch')
    offset = pins['jump_pc'] - pins['rom_base']
    if list(struct.unpack_from('<6I', binary, offset)) != pins['jump_words']:
        raise ValueError('ROM jump instruction binding mismatch')
    check_dtb((Path(images) / 'nand2linux.dtb').read_bytes(), pins['dtb_properties'])
    if staged is not None:
        staged = Path(staged)
        if staged.is_symlink() or not staged.is_file() or staged.read_bytes() != blobs['n2l_boot_rom.hex']:
            raise ValueError('ROM was not staged exactly before simulator start')
    return pins


class HandoffWitness:
    """Constant-size witness; unknown registers never inferred across a gap."""
    def __init__(self, pins):
        self.pins = pins
        self.first = None
        self.jump = []
        self.last_count = None
        self.done = False
        self.g_cycle = None

    def arm(self, cycle):
        assert self.first is not None and self.g_cycle is None, 'G before real ROM reset or duplicate G'
        self.g_cycle = cycle

    def observe(self, cycle, count, record):
        if cycle >= self.pins['handoff_max_cycles']:
            raise AssertionError('ROM handoff cycle bound')
        if record is None:
            return
        assert not record['trap'], 'trap before ROM handoff'
        pc = record['pc']
        if self.first is None:
            assert count == 1 and pc == self.pins['rom_base'] and record['instruction'] == 0x00110117, 'not real ROM reset'
            self.first = {'cycle': cycle, 'count': count, 'pc': pc}
        if self.done:
            return
        if self.jump:
            assert count == self.last_count + 1, 'retirement gap during ROM jump'
        elif pc != self.pins['jump_pc']:
            assert pc != self.pins['entry'], 'OpenSBI reached without ROM jump'
            return
        index = len(self.jump)
        assert self.g_cycle is not None and cycle >= self.g_cycle, 'ROM jump before G command'
        if index == 6:
            assert pc == self.pins['entry'], 'ROM jump did not enter OpenSBI'
            self.done = True
        else:
            assert pc == self.pins['jump_pc'] + 4 * index, 'reordered ROM jump'
            assert record['instruction'] == self.pins['jump_words'][index], 'wrong ROM jump instruction'
            expected = {0: (5, self.pins['entry']), 1: (11, self.pins['dtb']), 4: (10, 0)}.get(index)
            if expected:
                assert record['rf_write_en'] and (record['rf_rd'], record['rf_data']) == expected, 'wrong/unknown handoff register'
            else:
                assert not record['rf_write_en'], 'unexpected fence/jump register write'
        self.jump.append({'cycle': cycle, 'count': count, 'pc': pc,
                          'instruction': record['instruction']})
        self.last_count = count

    def report(self):
        return {'rom_reset': self.first, 'g_command_cycle': self.g_cycle,
                'jump': self.jump, 'entered_opensbi': self.done}


def protocol_end(text):
    """Exactly banner, B ACK, G ACK; preserve every following Linux byte."""
    prefix = BANNER + ACK + ACK
    assert ''.join(text[:len(prefix)]) == prefix, 'unexpected ROM protocol prefix'
    return len(prefix)
