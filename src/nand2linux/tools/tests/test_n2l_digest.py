"""xxHash32 in the guest (sw/workbench/digest.c) and on the host (n2l_digest.py).

Anchors: published known answers, the `xxhash` package when installed, and the
two implementations against each other over every word misalignment and update
split. Each listed mutant of either implementation must be detected.
"""
import hashlib
import importlib.util
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

from src.nand2linux.tools import n2l_digest as digests

ROOT = Path(__file__).resolve().parents[4]
WORKBENCH = ROOT/'src/nand2linux/sw/workbench'
SEED = 0x4E324C31
# Published XXH32 seed-0 answers: empty input, "a" and "abc".
KNOWN = ((b'', 0x02CC5D05), (b'a', 0x550D7456), (b'abc', 0x32D153FF))
LENGTHS = (0, 1, 3, 4, 15, 16, 17, 31, 32, 33, 63, 64, 65, 1000, 4093, 65400, 65505, 262147)
C_MUTANTS = (
    ('#define P1 0x9E3779B1u', '#define P1 0x9E3779B3u'),
    ('rotl(acc+in*P2,13)', 'rotl(acc+in*P2,12)'),
    ('v[3]=lane(v[3],word(p+12));', 'v[3]=lane(v[3],word(p+8));'),
    ('v[3]=lane(v[3],le(p+12));', 'v[3]=lane(v[3],le(p+8));'),
    ('if(s->used<16)return;', 'if(s->used<15)return;'),
    ('s->bytes>=16?', 's->bytes>16?'),
    ('h+=(uint32_t)s->bytes;', 'h+=(uint32_t)s->used;'),
    ('h^=h>>15;', 'h^=h>>14;'),
    ('for(;p<end;p++)h=rotl(h+*p*P5,11)*P1;', ''),
    ('.v={P1+P2,P2,0,0u-P1}', '.v={P1+P2,P2,0,0u-P2}'),
)
PY_MUTANTS = (
    ('_P1, _P2, _P3, _P4, _P5 = 0x9E3779B1', '_P1, _P2, _P3, _P4, _P5 = 0x9E3779B3'),
    ('v4 = ((v4 << 13 | v4 >> 19)', 'v4 = ((v4 << 12 | v4 >> 20)'),
    ('h = (h + n) & _M', 'h = (h + stripes) & _M'),
    ("h = ((h << 11 | h >> 21) & _M) * _P1 & _M", "h = ((h << 11 | h >> 21) & _M) * _P4 & _M"),
    ('h ^= h >> 13', 'h ^= h >> 12'),
    ("return xxh32(data).to_bytes(4, 'little') + bytes(28)", "return xxh32(data).to_bytes(4, 'big') + bytes(28)"),
)


def bench_pattern(n=1 << 20):
    """n2l-cksum-bench --gen: little-endian xorshift32 words from seed "N2L1"."""
    x, out = 0x4E324C31, bytearray()
    while len(out) < n:
        x ^= (x << 13) & 0xFFFFFFFF; x ^= x >> 17; x ^= (x << 5) & 0xFFFFFFFF
        out += x.to_bytes(4, 'little')
    return bytes(out[:n])


# Stripe-path anchors independent of the optional xxhash package: the 12.5 MHz
# board computed these over the bench pattern (bench/board-*.txt, ref PASS).
BENCH = ((1 << 20, 0x02BDD06A), (256 * 1024, 0xA7B1F59E))


def samples():
    r = random.Random(SEED)
    return [(n, r.randbytes(n)) for n in LENGTHS] + [(256, bytes(range(256)))]


def build_driver(directory, source=WORKBENCH/'digest.c'):
    target = Path(directory)/'digest_test'
    result = subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-I'+str(WORKBENCH),
                             str(WORKBENCH/'digest_test.c'), str(source), str(WORKBENCH/'sha256.c'), '-o', str(target)],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr)
    return target


def driver_lines(driver, data, directory):
    path = Path(directory)/'input.bin'
    path.write_bytes(data)
    done = subprocess.run([str(driver), str(path)], capture_output=True, text=True, timeout=10)
    return done.returncode, done.stdout.splitlines()


def expected_lines(data):
    splits = (0, 1, 3, 4, 5, 15, 16, 17, 31, 64, 4093, 65400)
    value = f'{digests.xxh32(data):08x}'
    return ([f'xxh32 {a} {s} {value}' for a in range(4) for s in splits] +
            [f'sha256 {hashlib.sha256(data).hexdigest()}'])


class HostDigestTests(unittest.TestCase):
    def test_known_answers_field_and_value_shapes(self):
        for data, value in KNOWN:
            self.assertEqual(digests.xxh32(data), value, data)
        for size, value in BENCH:
            self.assertEqual(digests.xxh32(bench_pattern(size)), value, size)
        self.assertEqual(digests.field(digests.XXH32, b'abc'), bytes.fromhex('ff53d132') + bytes(28))
        self.assertEqual(digests.value(digests.XXH32, b'abc'), '32d153ff')
        self.assertEqual(digests.field(digests.SHA256, b'abc'), hashlib.sha256(b'abc').digest())
        self.assertEqual(digests.value(digests.SHA256, b'abc'), hashlib.sha256(b'abc').hexdigest())
        with self.assertRaises(ValueError):
            digests.field('crc32', b'')

    @unittest.skipUnless(importlib.util.find_spec('xxhash'), 'xxhash package not installed')
    def test_matches_the_xxhash_package(self):
        import xxhash
        for n, data in samples():
            self.assertEqual(digests.xxh32(data), xxhash.xxh32_intdigest(data, 0), n)

    def test_python_mutants_are_detected(self):
        source = Path(digests.__file__).read_text()
        for before, after in PY_MUTANTS:
            with self.subTest(mutant=after):
                self.assertEqual(source.count(before), 1, before)
                namespace = {}
                exec(compile(source.replace(before, after), 'mutant', 'exec'), namespace)
                killed = any(namespace['xxh32'](d) != v for d, v in KNOWN) or namespace['xxh32'](
                    bench_pattern(BENCH[1][0])) != BENCH[1][1] or any(
                    namespace['field']('xxh32', d) != digests.field('xxh32', d) for _, d in samples()[:8])
                self.assertTrue(killed, after)


class GuestDigestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (ROOT/'workdir').mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(prefix='digest-', dir=ROOT/'workdir')
        cls.driver = build_driver(cls.temp.name)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_every_alignment_and_split_matches_the_host(self):
        print(f'\ndigest sample seed {SEED:#x}', flush=True)
        for n, data in samples():
            with self.subTest(length=n):
                code, lines = driver_lines(self.driver, data, self.temp.name)
                self.assertEqual((code, lines), (0, expected_lines(data)))

    def test_board_bench_values_at_every_alignment_and_split(self):
        for size, value in BENCH:
            with self.subTest(size=size):
                code, lines = driver_lines(self.driver, bench_pattern(size), self.temp.name)
                self.assertEqual(code, 0)
                self.assertEqual({l.split()[-1] for l in lines if l.startswith('xxh32 ')}, {f'{value:08x}'})

    def test_guest_mutants_are_detected(self):
        source = (WORKBENCH/'digest.c').read_text()
        for index, (before, after) in enumerate(C_MUTANTS):
            with self.subTest(mutant=after or 'no byte tail'), tempfile.TemporaryDirectory(dir=self.temp.name) as d:
                self.assertEqual(source.count(before), 1, before)
                mutant = Path(d)/'digest.c'
                mutant.write_text(source.replace(before, after))
                driver = build_driver(d, mutant)
                killed = any(driver_lines(driver, data, d) != (0, expected_lines(data)) for _, data in samples())
                self.assertTrue(killed, f'mutant {index} survived: {after!r}')


if __name__ == '__main__':
    unittest.main()
