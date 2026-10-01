"""Offline helper tests. Fake memory/syscalls only; never run the target ELF."""
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / 'src/nand2linux/sw/vga_text/vga_text_read.c'
HARNESS = r'''
#define _DEFAULT_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
static int mode, opens, maps, unmaps, closes, writes;
static uint32_t cells[1024];
static long fake_call(long nr, long a, long b, long c, long d, long e, long f)
{
    switch (nr) {
    case 56:
        assert(a == -100 && strcmp((char *)b, "/dev/mem") == 0);
        assert(c == 04010000 && d == 0 && e == 0 && f == 0);
        opens++;
        return mode == 1 ? -13 : 9;
    case 222:
        assert(a == 0 && b == 4096 && c == 1 && d == 1 && e == 9 && f == 0x30001);
        maps++;
        return mode == 2 ? -22 : (long)cells;
    case 215:
        assert(a == (long)cells && b == 4096);
        unmaps++;
        /* Formatting must use the acquired snapshot, never the unmapped page. */
        memset(cells, 0, sizeof(cells));
        return mode == 3 ? -22 : 0;
    case 57:
        assert(a == 9);
        closes++;
        return mode == 4 ? -5 : 0;
    case 64:
        assert(a == 1 || a == 2);
        if (a == 1) {
            assert(unmaps == 1 && closes == 1);
            writes++;
            if (mode == 6 && writes == 3) return 0;
            if (mode == 7 && writes == 3) return -5;
            if (mode == 8 && writes == 3) return -4;
            if (mode == 9 && writes == 3) return c + 1;
            if (mode == 10 && writes == 602) return -5;
            if (mode == 5 && c > 3) c = 3;
        }
        return (long)fwrite((void *)b, 1, (size_t)c, a == 1 ? stdout : stderr);
    default: abort();
    }
}
#ifdef TEST_LIBC
static int fake_open(const char *p, int flags, ...) {
    long r = fake_call(56, -100, (long)p, flags, 0, 0, 0);
    if (r < 0) { errno = (int)-r; return -1; } return (int)r;
}
static void *fake_mmap(void *p, size_t n, int prot, int flags, int fd, off_t off) {
    assert(off == 0x30001000);
    long r = fake_call(222, (long)p, (long)n, prot, flags, fd, off / 4096);
    return r == -22 ? MAP_FAILED : (void *)r;
}
static int fake_munmap(void *p, size_t n) { return (int)fake_call(215, (long)p, (long)n, 0, 0, 0, 0); }
static int fake_close(int fd) { return (int)fake_call(57, fd, 0, 0, 0, 0, 0); }
static ssize_t fake_write(int fd, const void *p, size_t n) {
    long r = fake_call(64, fd, (long)p, (long)n, 0, 0, 0);
    if (r < 0) { errno = (int)-r; return -1; } return r;
}
#define open fake_open
#define mmap fake_mmap
#define munmap fake_munmap
#define close fake_close
#define write fake_write
#else
#define N2L_VGA_FREESTANDING
#define N2L_VGA_TEST
#define linux_call fake_call
#endif
#define main helper_main
#include "vga_text_read.c"
#undef main
int main(int argc, char **argv) {
    assert(argc == 2);
    mode = atoi(argv[1]);
    for (unsigned i = 0; i < 1024; i++) cells[i] = 0xFF00807FU ^ (i * 0x01020408U);
    int rc = helper_main();
    assert(opens == 1 && maps == (mode != 1));
    assert(closes == (mode != 1));
    assert(unmaps == (mode != 1 && mode != 2));
    return rc;
}
'''


class HelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = ROOT / 'workdir/vga-text-tests'
        out.mkdir(parents=True, exist_ok=True)
        cls.out = Path(tempfile.mkdtemp(prefix='fake-', dir=out))
        harness = cls.out / 'fake.c'
        harness.write_text(HARNESS)
        cls.binaries = []
        for backend in ('syscall', 'libc'):
            binary = cls.out / backend
            argv = [os.environ.get('N2L_CLANG', 'cc'), '-std=c11', '-O2',
                    '-Wall', '-Wextra', '-Werror', '-I', str(SOURCE.parent),
                    str(harness), '-o', str(binary)]
            if backend == 'libc':
                argv.append('-DTEST_LIBC')
            subprocess.run(argv, check=True, capture_output=True, timeout=30)
            cls.binaries.append(binary)

    def run_case(self, mode):
        return [subprocess.run([str(binary), str(mode)], capture_output=True,
                               timeout=3) for binary in self.binaries]

    def test_exact_frame_and_partial_writes(self):
        expected = (b'VGA-TEXT-BEGIN 600\n' + b''.join(
            f'0x{0xFF00807F ^ ((i * 0x01020408) & 0xffffffff):08X}\n'.encode()
            for i in range(600)) + b'VGA-TEXT-END\n')
        for mode in (0, 5):
            for result in self.run_case(mode):
                self.assertEqual((result.returncode, result.stderr), (0, b''))
                self.assertEqual(result.stdout, expected)

    def test_acquisition_failure_never_emits_frame(self):
        for mode, error in ((1, 'open /dev/mem failed'), (2, 'mmap of text window failed'),
                            (3, 'unmap/close failed'), (4, 'unmap/close failed')):
            for result in self.run_case(mode):
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, b'')
                self.assertEqual(result.stderr, f'vga_text_read: {error}\n'.encode())

    def test_output_failure_is_bounded_and_frame_incomplete(self):
        for mode in (6, 7, 8, 9, 10):
            for result in self.run_case(mode):
                self.assertEqual(result.returncode, 1)
                self.assertNotIn(b'VGA-TEXT-END', result.stdout)
                self.assertEqual(result.stderr, b'vga_text_read: write failed\n')


@unittest.skipUnless(os.environ.get('N2L_VGA_ELF'), 'set N2L_VGA_ELF to the built target (never executed)')
class ElfTests(unittest.TestCase):
    def test_static_rv32_linux_layout(self):
        path = Path(os.environ['N2L_VGA_ELF'])
        data = path.read_bytes()
        self.assertLessEqual(len(data), 32768)
        self.assertEqual(data[:7], b'\x7fELF\x01\x01\x01')
        header = struct.unpack_from('<HHIIIIIHHHHHH', data, 16)
        kind, machine, version, entry, phoff, shoff, flags, ehsize, phsize, phnum, *_ = header
        self.assertEqual((kind, machine, version, flags, ehsize, phsize), (2, 243, 1, 0, 52, 32))
        segments = [struct.unpack_from('<IIIIIIII', data, phoff + i*phsize) for i in range(phnum)]
        self.assertTrue(any(p[0] == 1 and p[6] & 1 and p[2] <= entry < p[2]+p[5] for p in segments))
        self.assertFalse(any(p[0] in (2, 3) for p in segments), 'no dynamic segment/interpreter')
        self.assertFalse(any(p[0] == 1 and p[6] & 3 == 3 for p in segments), 'no writable executable segment')
        attrs = subprocess.run([os.environ.get('READELF', 'readelf'), '-A', str(path)], check=True,
                               capture_output=True, text=True, timeout=5).stdout
        self.assertEqual(re.findall(r'Tag_RISCV_arch: "([^"]+)"', attrs),
                         ['rv32i2p1_m2p0_a2p1_zicsr2p0_zifencei2p0'])
        self.assertIn('16-bytes', attrs)
        self.assertTrue(any(p[0] == 0x6474E551 and p[6] == 6 for p in segments),
                        'explicit non-executable stack')
        # Every executable instruction is a 32-bit instruction, never RVC.
        for p in segments:
            if p[0] == 1 and p[6] & 1:
                self.assertEqual(p[4] % 4, 0)
                for pos in range(p[1], p[1]+p[4], 4):
                    self.assertEqual(data[pos] & 3, 3)


if __name__ == '__main__':
    unittest.main()
