"""Reproducible 4 KiB boot-DMA release witness firmware (N2L-UART-DMA-03)."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / 'src/nand2linux/sw/dma_probe/marker.S'
SHA256 = '694370fa2acbf12a17c14b1a87113399cc73ad29c80597916caca78ffe27f0b6'
MARKER = b'<<N2L-DMA-03-6-CPU-RELEASED>>\r\n'
EMITTED_LIMIT = 64 * 1024


def emitted_bytes(image):
    """Decode the loop bound (`li t5, N`) and its exit to the silent park."""
    words = [int.from_bytes(image[i:i + 4], 'little')
             for i in range(0, image.index(MARKER) & ~3, 4)]
    counts = [(index, word >> 20) for index, word in enumerate(words)
              if word & 0xFFFFF == (30 << 7) | 0x13]   # addi t5, zero, imm
    assert len(counts) == 1, counts
    index, count = counts[0]
    branch = words[index + 1]                          # beq t5, zero, park
    assert branch & 0x1FFF07F == (30 << 15) | 0x63, hex(branch)
    offset = (((branch >> 31) & 1) << 12 | ((branch >> 7) & 1) << 11 |
              ((branch >> 25) & 0x3F) << 5 | ((branch >> 8) & 0xF) << 1)
    assert words[index + 1 + offset // 4] == 0x0000006F   # jal zero, 0
    return count * len(MARKER)


def build(directory):
    elf = Path(directory) / 'marker.elf'
    binary = Path(directory) / 'marker.bin'
    subprocess.run([
        'riscv64-unknown-elf-gcc', '-march=rv32ima_zicsr_zifencei',
        '-mabi=ilp32', '-mno-relax', '-nostdlib', '-nostartfiles',
        '-Wl,--build-id=none', '-Wl,-Ttext=0x80200000', '-o', str(elf),
        str(SOURCE)], check=True, capture_output=True, timeout=30)
    subprocess.run([
        'riscv64-unknown-elf-objcopy', '-O', 'binary', '--only-section=.text',
        str(elf), str(binary)], check=True, capture_output=True, timeout=30)
    return binary.read_bytes()


class DmaProbeMarker(unittest.TestCase):
    @unittest.skipUnless(shutil.which('riscv64-unknown-elf-gcc') and
                         shutil.which('riscv64-unknown-elf-objcopy'),
                         'RISC-V bare-metal toolchain unavailable')
    def test_documented_build_is_pinned(self):
        with tempfile.TemporaryDirectory() as directory:
            image = build(directory)
        self.assertEqual(len(image), 4096)
        self.assertEqual(hashlib.sha256(image).hexdigest(), SHA256)
        self.assertEqual(image.count(MARKER), 1)
        self.assertNotIn(b'N2DMA', image)
        self.assertEqual(emitted_bytes(image), 16 * 31)
        self.assertLess(emitted_bytes(image), EMITTED_LIMIT)
        # lui t0,0x10000; li t1,0x83; sb t1,3(t0); li t1,6; sb t1,0(t0)
        self.assertEqual(image[:20], bytes.fromhex(
            'b7020010' '13033008' 'a3816200' '13036000' '23806200'))


if __name__ == '__main__':
    unittest.main()
