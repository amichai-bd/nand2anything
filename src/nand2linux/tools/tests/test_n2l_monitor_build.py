"""Pins and pure helpers of the bring-up monitor build tool, plus one real build when the
pinned toolchain is present (it is on the qualified machines; the halt regression needs the same one)."""
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from src.nand2linux.tools import n2l_monitor_build as mb
from src.nand2linux.tools import n2l1
from src.nand2linux.tools.n2l_console_sdk import repository_root

FIRMWARE_BASE, RAM_BASE = 0x80200000, 0x80000000
# A qualified Linux v2 profile (read-only local evidence in the main checkout); N2L_LINUX_PROFILE overrides it.
RETAINED_LINUX_PROFILE = Path(os.environ.get('N2L_LINUX_PROFILE',
                                             repository_root() / 'workdir/evidence/linux-profile.json'))


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def fake_monitor_image(filler=b'\x13\x00\x00\x00' * 8):
    return mb.embed_digest(filler + mb.DIGEST_MARKER + mb.DIGEST_PLACEHOLDER + b'\0\0' + filler)[0]


class PinsTests(unittest.TestCase):
    def test_pinned_inputs_exist_and_are_the_monitor_closure(self):
        self.assertEqual(mb.SOURCES, ('src/nand2linux/sw/monitor/start.S', 'src/nand2linux/sw/monitor/monitor.c',
                                      'src/nand2linux/sw/workbench/sha256.c'))
        self.assertEqual(mb.HEADERS, ('src/nand2linux/sw/include/n2l/memory_map.h', 'src/nand2linux/sw/include/n2l/uart16550.h',
                                      'src/nand2linux/sw/workbench/sha256.h', 'src/nand2linux/sw/monitor/string.h'))
        self.assertEqual(mb.LINKER, 'src/nand2linux/sw/monitor/monitor.ld')
        for rel in mb.SOURCES + mb.HEADERS + (mb.LINKER,):
            self.assertTrue((ROOT / rel).is_file(), rel)
        digests = mb.source_digests()
        self.assertEqual(set(digests), set(mb.SOURCES + mb.HEADERS + (mb.LINKER,)))
        self.assertTrue(all(len(v) == 64 for v in digests.values()))

    def test_pinned_flags_are_freestanding_static_rv32ima(self):
        self.assertEqual(mb.FLAGS[:2], ('-march=rv32ima_zicsr_zifencei', '-mabi=ilp32'))
        for flag in ('-ffreestanding', '-fno-builtin', '-nostdlib', '-nostartfiles', '-static', '-fno-pie',
                     '-mno-relax', '-Wall', '-Wextra', '-Werror', '-Os'):
            self.assertIn(flag, mb.FLAGS)
        self.assertEqual(mb.LIBS, ('-lgcc',))
        self.assertEqual(mb.IMAGE_BUDGET, 64 * 1024)
        self.assertEqual(mb.VERSION, 1)
        self.assertEqual(mb.firmware_region()['base'], FIRMWARE_BASE)
        # The monitor's linker script places the image at the pinned firmware base
        self.assertIn('ORIGIN = 0x80200000', (ROOT / mb.LINKER).read_text())

    def test_reset_trampoline_encodes_the_rom_jump_contract(self):
        # csrr a0, mhartid ; addi a1, x0, 0 ; lui t0, 0x80200 ; jalr x0, 0(t0)
        csrrs = (0xF14 << 20) | (0 << 15) | (2 << 12) | (10 << 7) | 0x73
        addi = (11 << 7) | 0x13
        lui = 0x80200000 | (5 << 7) | 0x37
        jalr = (5 << 15) | 0x67
        self.assertEqual(mb.RESET_TRAMPOLINE, (csrrs, addi, lui, jalr))


class DigestTests(unittest.TestCase):
    def image(self, filler=b'\x13\x00\x00\x00' * 8):
        return filler + mb.DIGEST_MARKER + mb.DIGEST_PLACEHOLDER + b'\0\0' + filler

    def test_embed_hashes_the_placeholder_form_and_patches_eight_hex_digits(self):
        image = self.image()
        patched, digest = mb.embed_digest(image)
        self.assertEqual(digest, hashlib.sha256(image).hexdigest())
        self.assertEqual(len(patched), len(image))
        slot = image.index(mb.DIGEST_MARKER) + len(mb.DIGEST_MARKER)
        self.assertEqual(patched[slot:slot + 8], digest[:8].encode())
        self.assertEqual(patched[:slot] + patched[slot + 8:], image[:slot] + image[slot + 8:])
        self.assertEqual(mb.build_digest_of(patched), digest)

    def test_embed_rejects_missing_duplicate_or_prefilled_slots(self):
        with self.assertRaises(ValueError):
            mb.embed_digest(b'\x13' * 64)
        with self.assertRaises(ValueError):
            mb.embed_digest(self.image() + mb.DIGEST_MARKER + mb.DIGEST_PLACEHOLDER)
        with self.assertRaises(ValueError):
            mb.embed_digest(self.image().replace(mb.DIGEST_PLACEHOLDER, b'deadbeef'))


class HexTests(unittest.TestCase):
    def test_hex_words_places_the_image_at_the_firmware_word_index(self):
        words = (0x00020117, 0x00010113, 0xdeadbeef)
        image = struct.pack('<3I', *words)
        text = mb.hex_words(image, FIRMWARE_BASE, RAM_BASE)
        self.assertEqual(text, '@80000\n00020117\n00010113\ndeadbeef\n')
        with_tramp = mb.hex_words(image, FIRMWARE_BASE, RAM_BASE, trampoline=True)
        self.assertEqual(with_tramp.splitlines()[:5], ['@0'] + [f'{w:08x}' for w in mb.RESET_TRAMPOLINE])
        self.assertEqual(with_tramp.splitlines()[5:], text.splitlines())
        with self.assertRaises(ValueError):
            mb.hex_words(b'\x13\x00\x00', FIRMWARE_BASE, RAM_BASE)

    def test_hex_image_round_trips_bytes_and_a_path(self):
        image = struct.pack('<4I', 1, 2, 3, 0x80200000)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'm.bin'
            source.write_bytes(image)
            from_bytes = mb.hex_image(image, Path(tmp) / 'a.hex')
            from_path = mb.hex_image(source, Path(tmp) / 'b.hex', trampoline=True)
            self.assertEqual((Path(tmp) / 'a.hex').read_text(), from_bytes)
            self.assertTrue(from_path.startswith('@0\n'))
            self.assertIn('\n@80000\n00000001\n', from_path)


class ElfTests(unittest.TestCase):
    def test_parse_elf_rejects_non_elf(self):
        with self.assertRaises(ValueError):
            mb.parse_elf(b'not an elf' * 8, {'base': FIRMWARE_BASE, 'size': 0x200000})


@unittest.skipUnless(RETAINED_LINUX_PROFILE.is_file(), 'qualified Linux profile evidence not present on this machine')
class ProfileForTests(unittest.TestCase):
    """`profile_for` exercises profile shape using a synthetic current-policy variant of retained
    metadata; the retained file is only read and no new hardware binding is claimed."""
    def setUp(self):
        (ROOT / 'workdir').mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT / 'workdir'); self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.linux = self.dir / 'linux-profile.json'
        value = json.loads(RETAINED_LINUX_PROFILE.read_bytes())
        value['uart'] = n2l1.current_uart()
        protocol = n2l1.ROOT/value['provenance']['current_protocol']['path']
        value['provenance']['current_protocol']['sha256'] = sha256(protocol.read_bytes())
        value['provenance']['qualified_protocol']['sha256'] = sha256(protocol.read_bytes())
        self.linux.write_text(json.dumps(value))
        self.linux_sha = sha256(self.linux.read_bytes())
        self.bin = self.dir / 'monitor.bin'
        self.bin.write_bytes(fake_monitor_image())

    def test_derives_the_monitor_payload_set_with_the_same_hardware_binding(self):
        source = json.loads(self.linux.read_text())
        derived = mb.profile_for(self.linux, self.bin, approved_sha256=self.linux_sha)
        self.assertEqual(list(derived), list(mb.PROFILE_KEYS))
        self.assertEqual((derived['schema'], derived['id']), ('n2l.console-loader.v2', 'aa76-image160-v2-monitor'))
        self.assertEqual((derived['roles'], derived['entry_role'], derived['dtb_role']), (['monitor'], 'monitor', None))
        self.assertEqual(derived['payloads'], {'monitor': sha256(self.bin.read_bytes())})
        for key in ('layout', 'layout_sha256', 'uart', 'limits', 'hardware', 'provenance', 'binding'):
            self.assertEqual(derived[key], source[key], key)
        self.assertTrue(derived['hardware']['sof_sha256'].startswith('aa76'))
        path = self.dir / 'monitor-profile.json'
        approved = mb.write_profile(derived, path)
        self.assertEqual(approved, sha256(path.read_bytes()))
        self.assertEqual(mb.write_profile(derived, path), approved)                    # identical bytes: fine
        with self.assertRaises(ValueError):
            mb.write_profile(dict(derived, id='other'), path)                          # never silently replaced
        # When the retained profile pins an older memory-map edition, the derived profile is refused exactly
        # like the Linux one until a reviewed re-pin.
        current_map = sha256(n2l1.n2l_boot.MAP.read_bytes())
        if current_map != source['layout_sha256']:
            with self.assertRaisesRegex(ValueError, 'layout_sha256 differs from the current memory map'):
                n2l1.load_profile(path, approved_sha256=approved)
        repinned = mb.profile_for(self.linux, self.bin, approved_sha256=self.linux_sha, layout_sha256=current_map)
        repinned_path = self.dir / 'monitor-profile-repinned.json'
        loaded = n2l1.load_profile(repinned_path, approved_sha256=mb.write_profile(repinned, repinned_path))
        self.assertEqual((loaded['payload_set'], loaded['id']), ('monitor', 'aa76-image160-v2-monitor'))
        self.assertEqual(dict(loaded['reservations']), {'monitor': (FIRMWARE_BASE, FIRMWARE_BASE + 0x200000)})
        self.assertEqual(loaded['hardware'], source['hardware'])

    def test_rejections(self):
        with self.assertRaisesRegex(ValueError, 'approved SHA256'):
            mb.profile_for(self.linux, self.bin, approved_sha256='0' * 64)
        with self.assertRaisesRegex(ValueError, 'layout_sha256'):
            mb.profile_for(self.linux, self.bin, layout_sha256='xyz')
        source = json.loads(self.linux.read_text())
        for name, edit in {'v1 source': lambda v: v.update(schema='n2l.console-loader.v1'),
                           'not the Linux set': lambda v: v.update(roles=['monitor'], entry_role='monitor', dtb_role=None),
                           'missing binding': lambda v: v.pop('binding')}.items():
            value = json.loads(json.dumps(source)); edit(value)
            other = self.dir / f'{name}.json'; other.write_text(json.dumps(value))
            with self.subTest(name=name), self.assertRaises(ValueError):
                mb.profile_for(other, self.bin)
        plain = self.dir / 'plain.bin'; plain.write_bytes(b'\x13\0\0\0' * 16)
        with self.assertRaisesRegex(ValueError, 'digest marker'):
            mb.profile_for(self.linux, plain)
        big = self.dir / 'big.bin'; big.write_bytes(fake_monitor_image(bytes(mb.IMAGE_BUDGET)))
        with self.assertRaisesRegex(ValueError, 'within'):
            mb.profile_for(self.linux, big)


@unittest.skipUnless(mb.toolchain_present(), 'pinned riscv64-unknown-elf toolchain not present')
class RealBuildTests(unittest.TestCase):
    def test_cached_build_reuses_one_build_per_source_closure(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as tmp:
            root = Path(tmp) / 'monitor'
            notes = []
            first = mb.cached_build(root, note=notes.append)
            key = mb.build_key()
            self.assertEqual(Path(first['artifacts']['bin']).parent, root / key)
            second = mb.cached_build(root, note=notes.append)
            self.assertEqual(second, first)
            self.assertTrue(any('cache hit' in line for line in notes))
            (root / key / 'result.json').write_text('{"broken": true}')          # unusable evidence is left alone
            third = mb.cached_build(root, note=notes.append)
            self.assertEqual(Path(third['artifacts']['bin']).parent, root / f'{key}-1')
            self.assertEqual((third['sha256'], third['build_digest']), (first['sha256'], first['build_digest']))
            self.assertTrue((root / key / 'result.json').exists())

    @unittest.skipUnless(RETAINED_LINUX_PROFILE.is_file(), 'qualified Linux profile evidence not present on this machine')
    def test_cli_builds_and_derives_the_profile(self):
        import io
        from contextlib import redirect_stdout, redirect_stderr
        with tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as tmp:
            linux = Path(tmp) / 'linux.json'; linux.write_bytes(RETAINED_LINUX_PROFILE.read_bytes())
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = mb.main(['--output', str(Path(tmp) / 'build'), '--linux-profile', str(linux),
                                '--approved-sha256', sha256(linux.read_bytes())])
            self.assertEqual(code, 1)
            self.assertIn('matching console baud', err.getvalue())
            self.assertFalse((Path(tmp)/'build/profile.json').exists())

    def test_build_is_reproducible_inside_budget_at_the_firmware_base(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as tmp:
            first = mb.build(Path(tmp) / 'one')
            second = mb.build(Path(tmp) / 'two')
            self.assertEqual((first['sha256'], first['build_digest'], first['bytes']),
                             (second['sha256'], second['build_digest'], second['bytes']))
            image = Path(first['artifacts']['bin']).read_bytes()
            self.assertEqual(len(image), first['bytes'])
            self.assertLessEqual(len(image), mb.IMAGE_BUDGET)
            self.assertEqual(len(image) % 4, 0)
            self.assertEqual(first['entry'], FIRMWARE_BASE)
            self.assertEqual(hashlib.sha256(image).hexdigest(), first['sha256'])
            self.assertEqual(mb.build_digest_of(image), first['build_digest'])
            self.assertIn(mb.DIGEST_MARKER + first['build_digest'][:8].encode(), image)
            # The ELF's loadable text starts at the firmware base and .bss stays inside the window
            names = {s['name']: s for s in first['sections']}
            self.assertEqual(names['.text']['address'], FIRMWARE_BASE)
            self.assertTrue(names['.bss']['nobits'])
            self.assertLess(names['.bss']['address'] + names['.bss']['size'], FIRMWARE_BASE + 0x20000)
            # The hex is the image at word index 0x80000, word for word
            hex_lines = Path(first['artifacts']['hex']).read_text().splitlines()
            self.assertEqual(hex_lines[0], '@80000')
            self.assertEqual(hex_lines[1:], [f'{w:08x}' for (w,) in struct.iter_unpack('<I', image)])
            self.assertEqual(json.loads((Path(tmp) / 'one/result.json').read_text())['sha256'], first['sha256'])
            self.assertEqual(first['inputs'], mb.source_digests())
            with self.assertRaises(ValueError):
                mb.build(Path(tmp) / 'one')     # never overwrite an existing build


if __name__ == '__main__':
    unittest.main()
