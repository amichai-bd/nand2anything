"""ROM image staging, snapshot verification and profile ownership; no vendor tool.

Every test uses a fresh temporary directory under workdir/ and synthetic boot
fixtures. Retained: the production board configuration and a complete 4096 x 32
image. Cached: the checked-in QSF bound by cfg/de10_lite.json and a
synthetic fresh-build boot directory whose manifest carries exactly the declared
producer inputs. Adverse cases cover both/neither backend selection, wrong
image/geometry/parameter/chain, malformed images, snapshot tampering and paths.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import n2l_quartus as quartus  # noqa: E402
import n2l_boot  # noqa: E402

ROOT = quartus.ROOT
ROM_INTEL = 'src/common/rtl/n2a_rom_intel.sv'
ROM_PORTABLE = 'src/common/rtl/n2a_rom_portable.sv'


def fake_quartus(test, root):
    """Synthetic vendor input, no tool installation needed for staging tests."""
    vendor = root / 'fake-quartus/libraries/megafunctions/sld_hub.vhd'
    vendor.parent.mkdir(parents=True)
    vendor.write_text('-- synthetic test library, never a native compile input\n')
    patcher = patch.dict(os.environ, {'QUARTUS_ROOTDIR': str(root / 'fake-quartus')})
    patcher.start()
    test.addCleanup(patcher.stop)
    return vendor


def _cached_boot(root, owner=None, binary=None):
    owner = owner or json.loads(quartus.CACHED_STAGING.read_text())
    boot = root/'cboot'
    boot.mkdir()
    binary = binary if binary is not None else bytes(range(256)) * 4 + b'\x11\x22\x33\x44'
    outputs = {'n2l_boot_rom.hex': n2l_boot.pack_rom(binary).encode('ascii'), 'boot_loader.bin': binary,
               'boot_loader.elf': b'elf-bytes', 'nand2linux.dtb': b'dtb-bytes'}
    for name, data in outputs.items():
        (boot/name).write_bytes(data)
    manifest = {'protocol': 'N2L1',
                'inputs': {name: quartus.digest((ROOT/name).read_bytes()) for name in owner['boot_manifest']['inputs']},
                'outputs': {name: quartus.digest(data) for name, data in outputs.items()},
                'linker_sha256': quartus.digest(n2l_boot.render_linker(n2l_boot.pinned_layout()).encode()),
                'map_sha256': quartus.digest(n2l_boot.MAP.read_bytes())}
    (boot/'manifest.json').write_text(json.dumps(manifest))
    return boot, manifest


class StagingTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'workdir').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT/'workdir')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        fake_quartus(self, self.root)

    def test_vendor_library_is_explicit_and_snapshot_bound(self):
        boot, _ = _cached_boot(self.root)
        owner = quartus.validate_cached(boot)
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, 'requires --quartus-root'):
                quartus.stage_cached(self.root/'missing-root', owner)
        self.assertFalse((self.root/'missing-root').exists())
        out = self.root/'vendor-stage'
        staged = quartus.stage_cached(out, owner, self.root/'fake-quartus')
        manifest = json.loads((out/quartus.MANIFEST).read_text())
        vendor = manifest['vendor_libraries']['altera_sld']
        self.assertEqual(vendor['sha256'], quartus.digest((out/vendor['staged']).read_bytes()))
        qsf = (out/manifest['qsf']).read_text()
        self.assertNotIn('@QUARTUS_MEGAFUNCTIONS@', qsf)
        self.assertIn('vendor/megafunctions/sld_hub.vhd -library altera_sld', qsf)
        self.assertEqual(quartus.verify_snapshot(out, staged['manifest_sha256'])['profile'], 'cached')
        (out/vendor['staged']).write_text('-- changed vendor bytes\n')
        with self.assertRaisesRegex(ValueError, 'modified: .*sld_hub.vhd'):
            quartus.verify_snapshot(out, staged['manifest_sha256'])

    def test_snapshot_tampering_is_detected_against_pinned_hash(self):
        # Snapshot layout: QSF, MIF and audit script under the QSF directory, boot outputs
        # under boot/.
        boot, _ = _cached_boot(self.root)
        owner = quartus.validate_cached(boot)
        Q = 'src/nand2linux/fpga'
        cases = {
            'modified source': lambda out: (out/'src/common/rtl/n2a_rom_intel.sv').write_bytes(b'// tampered\n' + (out/'src/common/rtl/n2a_rom_intel.sv').read_bytes()),
            'modified header': lambda out: (out/'src/common/rtl/assertion_macros.vh').write_bytes(b'x'),
            'modified mif': lambda out: (out/Q/'n2l_boot_rom.mif').write_text((out/Q/'n2l_boot_rom.mif').read_text().replace(' : ', ' : 0', 1)),
            'modified qsf trailer': lambda out: (out/Q/'n2l_de10_lite.qsf').write_text((out/Q/'n2l_de10_lite.qsf').read_text().replace('n2l_boot_rom.mif', 'other.mif')),
            'missing file': lambda out: (out/Q/'audit.tcl').unlink(),
            'extra file': lambda out: (out/'extra.sv').write_text('module x; endmodule\n'),
            'symlinked file': lambda out: ((out/'boot/boot_loader.bin').unlink(), (out/'boot/boot_loader.bin').symlink_to(out/'boot/boot_loader.elf')),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                out = self.root/f'snap-{name.replace(" ", "-")}'
                staged = quartus.stage_cached(out, owner)
                mutate(out)
                with self.assertRaisesRegex(ValueError, 'verification failed|pinned manifest hash'):
                    quartus.verify_snapshot(out, staged['manifest_sha256'])
        # Manifest and file co-tampering: a rewritten manifest matching the tampered
        # file is rejected because the caller's pinned hash is the original one.
        out = self.root/'snap-cotamper'
        staged = quartus.stage_cached(out, owner)
        (out/'boot/boot_loader.bin').write_bytes(b'tampered')
        recorded = json.loads((out/'inputs.json').read_text())
        recorded['files']['boot/boot_loader.bin'] = quartus.digest(b'tampered')
        (out/'inputs.json').write_text(json.dumps(recorded, indent=2, sort_keys=True) + '\n')
        with self.assertRaisesRegex(ValueError, 'pinned manifest hash'):
            quartus.verify_snapshot(out, staged['manifest_sha256'])
        # Symlinked snapshot root or manifest is refused before reading through it.
        (self.root/'alias').symlink_to(out, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            quartus.verify_snapshot(self.root/'alias', staged['manifest_sha256'])
        (out/'inputs.json').unlink()
        (out/'inputs.json').symlink_to(out/Q/'audit.tcl')
        with self.assertRaisesRegex(ValueError, 'symbolic link|symlink'):
            quartus.verify_snapshot(out, staged['manifest_sha256'])

    def test_rom_geometry_follows_the_actual_consumer_parameters(self):
        """Staging geometry is resolved from the consumer's real parameter
        expressions (site overrides, consumer defaults, package constants), so a
        changed WIDTH/DEPTH anywhere in that chain is rejected even when the owner
        JSON still says 128x256 / 32x4096."""
        import re
        # ---- cached: real staged closure texts from the checked-in QSF.
        qsf = ROOT/'src/nand2linux/fpga/n2l_de10_lite.qsf'
        sources = quartus._qsf_rows(qsf.read_text(), qsf.parent)[0]
        texts = {name: (ROOT/name).read_text() for name in sources}
        owner = json.loads(quartus.CACHED_STAGING.read_text())
        binary = bytes(range(256)) * 4
        images = {'n2l_boot_rom.hex': n2l_boot.pack_rom(binary).encode('ascii')}
        BOOT = 'src/nand2linux/rtl/other/n2l_boot_rom.sv'
        PKG = 'src/nand2linux/rtl/core/n2l_pkg.sv'
        SOC = 'src/nand2linux/rtl/other/n2l_soc.sv'

        def cached(mutations):
            mutated = dict(texts)
            for name, old, new in mutations:
                pattern = re.compile(old)
                self.assertEqual(len(pattern.findall(mutated[name])), 1, f'{name}: {old} must match once')
                mutated[name] = pattern.sub(new, mutated[name])
            return quartus._rom_records(owner['rom_images'], images, quartus._cached_geometry(mutated), owner['top'], mutated)

        records = cached([])
        self.assertEqual(list(records), ['u_n2l_soc.gen_boot_rom.u_n2l_boot_rom.u_rom'])
        self.assertEqual(records['u_n2l_soc.gen_boot_rom.u_n2l_boot_rom.u_rom'][0]['qsf_parameter_line'],
                         'set_parameter -name BOOT_ROM_HEX_NAME "n2l_boot_rom.mif"')
        for name, mutations, message in (
            ('site width literal 32', [(BOOT, r'\.DATA_WIDTH(\s*)\(n2l_pkg::CACHE_LINE_W\)', r'.DATA_WIDTH\1(32)')], 'DATA_WIDTH must be'),
            ('site width other constant', [(BOOT, r'\.DATA_WIDTH(\s*)\(n2l_pkg::CACHE_LINE_W\)', r'.DATA_WIDTH\1(n2l_pkg::RV_ADDR_W)')], 'DATA_WIDTH must be'),
            ('site depth literal', [(BOOT, r'\.DEPTH(\s*)\(DEPTH\)', r'.DEPTH\1(128)')], 'DEPTH must be'),
            ('site depth override removed (n2a_rom default 256 coincides)', [(BOOT, r'\.DEPTH\s*\(DEPTH\),\n', '')], 'need DATA_WIDTH and DEPTH'),
            ('site adds ADDR_WIDTH', [(BOOT, r'\.DEPTH(\s*)\(DEPTH\),', r'.DEPTH\1(DEPTH), .ADDR_WIDTH(8),')], 'need DATA_WIDTH and DEPTH'),
            ('consumer DEPTH formula', [(BOOT, r'localparam int DEPTH = SIZE_BYTES / n2l_pkg::CACHE_LINE_BYTES;', 'localparam int DEPTH = SIZE_BYTES / 32;')], 'consumer DEPTH'),
            ('consumer SIZE_BYTES default', [(BOOT, r'parameter int\s+SIZE_BYTES\s+= n2l_pkg::N2L_BOOTROM_SIZE_BYTES,', 'parameter int SIZE_BYTES = 2048,')], 'SIZE_BYTES default'),
            ('SoC overrides SIZE_BYTES', [(SOC, r"\.PLUSARG_INIT(\s*)\(1'b0\),", r".SIZE_BYTES(2048), .PLUSARG_INIT\1(1'b0),")], 'overrides n2l_boot_rom SIZE_BYTES'),
            ('package line bytes 32 (width 256)', [(PKG, r'parameter int CACHE_LINE_BYTES    = 16;', 'parameter int CACHE_LINE_BYTES    = 32;')], 'geometry 128x256 differs from consumer 256x128'),
            ('package ROM size halved', [(PKG, r"parameter int N2L_BOOTROM_SIZE_BYTES = 32'h0000_1000;", "parameter int N2L_BOOTROM_SIZE_BYTES = 32'h0000_0800;")], 'differs from consumer 128x128'),
            ('package CACHE_LINE_W decoupled', [(PKG, r'parameter int CACHE_LINE_W        = CACHE_LINE_BYTES \* 8;', 'parameter int CACHE_LINE_W        = 128;')], 'CACHE_LINE_W is not'),
        ):
            with self.subTest(case=name), self.assertRaisesRegex(ValueError, message):
                cached(mutations)

    def test_instance_chain_adversaries_on_synthetic_modules(self):
        good = {'t.sv': 'module top #(parameter IMAGE = "x") (); mid #(.NAME(IMAGE)) u_mid (); endmodule\n'
                        'module mid #(parameter NAME = "y") (); n2a_rom #(.DATA_WIDTH(8), .DEPTH(16), .INIT_FILE(NAME)) u_rom (); endmodule\n'}
        modules = quartus._modules(good)
        self.assertEqual(quartus.check_instance_chain('u_mid.u_rom', 'top', 'IMAGE', modules)[:2], ('mid', 'u_rom'))
        bad = {
            'literal instead of forwarded parameter': good['t.sv'].replace('.NAME(IMAGE)', '.NAME("x")'),
            'child does not declare the forwarded parameter': good['t.sv'].replace('module mid #(parameter NAME = "y")', 'module mid #(parameter OTHER = "y")'),
            'rom without INIT_FILE forwarding': good['t.sv'].replace('.INIT_FILE(NAME)', '.INIT_FILE("z.hex")'),
            'two forwards of the same parameter': good['t.sv'].replace('.NAME(IMAGE)', '.NAME(IMAGE), .ALT(IMAGE)'),
            'generate scope escape': 'module top #(parameter IMAGE="x")(); if (1) begin : gen_rom logic unused; end n2a_rom #(.INIT_FILE(IMAGE)) outside_rom(); endmodule',
        }
        for name, text in bad.items():
            path = 'gen_rom.outside_rom' if 'escape' in name else 'u_mid.u_rom'
            with self.subTest(case=name), self.assertRaises(ValueError):
                quartus.check_instance_chain(path, 'top', 'IMAGE', quartus._modules({'t.sv': text}))
        inside = 'module top #(parameter IMAGE="x")(); if (1) begin : gen_rom n2a_rom #(.INIT_FILE(IMAGE)) inside_rom(); end endmodule'
        self.assertEqual(quartus.check_instance_chain('gen_rom.inside_rom', 'top', 'IMAGE', quartus._modules({'t.sv': inside}))[1], 'inside_rom')
        # Omitting the generate label does not reach an instance declared inside it.
        with self.assertRaisesRegex(ValueError, 'instance inside_rom not found'):
            quartus.check_instance_chain('inside_rom', 'top', 'IMAGE', quartus._modules({'t.sv': inside}))
        # Two consumer sites with one rom_images entry, or one site with two entries, are rejected.
        two_sites = {'t.sv': good['t.sv'].replace('u_rom ();', 'u_rom (); n2a_rom #(.INIT_FILE(NAME)) u_rom2 ();')}
        with self.assertRaisesRegex(ValueError, 'consumer site'):
            quartus._rom_selection([ROM_INTEL, 't.sv'], {'u_mid.u_rom': {}}, two_sites)
        with self.assertRaisesRegex(ValueError, 'consumer site'):
            quartus._rom_selection([ROM_INTEL, 't.sv'], {'a': {}, 'b': {}}, good)

    # ------------------------------------------------------------ cached
    def test_cached_stages_complete_snapshot_with_headers_and_verifies(self):
        boot, manifest = _cached_boot(self.root)
        owner = quartus.validate_cached(boot)
        staged = quartus.stage_cached(self.root/'cached', owner)
        out = self.root/'cached'
        files = staged['files']
        # The QSF changes only the explicit vendor token plus one ROM trailer.
        qsf = (out/'src/nand2linux/fpga/n2l_de10_lite.qsf').read_text()
        self.assertTrue(qsf.startswith((ROOT/'src/nand2linux/fpga/n2l_de10_lite.qsf').read_text().replace('@QUARTUS_MEGAFUNCTIONS@', 'vendor/megafunctions').rstrip('\n')))
        self.assertEqual(qsf.count('set_parameter -name BOOT_ROM_HEX_NAME "n2l_boot_rom.mif"'), 1)
        self.assertEqual(qsf.count('set_parameter -name BOOT_DMA_ENABLE 1'), 1)
        self.assertIn(ROM_INTEL, files)
        self.assertNotIn(ROM_PORTABLE, files)
        # Transitive headers, SDC and settings are in the snapshot at their relative paths.
        for name in ('src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh',
                     'src/nand2linux/fpga/n2l_de10_lite.sdc'):
            self.assertIn(name, files)
            self.assertTrue((out/name).is_file())
        self.assertTrue((out/'src/nand2linux/fpga/n2l_de10_lite.qpf').is_file())
        mif = quartus.rom_image.parse_mif_text((out/'src/nand2linux/fpga/n2l_boot_rom.mif').read_text())
        self.assertEqual(mif, quartus.rom_image.parse_hex_text((boot/'n2l_boot_rom.hex').read_text(), 128, 256))
        self.assertEqual(quartus.verify_snapshot(out, staged['manifest_sha256'])['profile'], 'cached')
        with self.assertRaisesRegex(ValueError, 'fresh directory'):
            quartus.stage_cached(out, owner)

    def test_cached_boot_manifest_must_match_declared_producer_exactly(self):
        boot, manifest = _cached_boot(self.root)

        def save():
            (boot/'manifest.json').write_text(json.dumps(manifest))
        original = json.loads(json.dumps(manifest))
        extra = json.loads(json.dumps(original)); extra['inputs']['src/nand2linux/tools/retained_n2l_boot.py'] = '0'*64
        missing = json.loads(json.dumps(original)); del missing['inputs']['src/nand2linux/cfg/memory_map_pin.json']
        stale = json.loads(json.dumps(original)); stale['inputs']['src/nand2linux/tools/n2l_boot.py'] = '0'*64
        bad_out = json.loads(json.dumps(original)); bad_out['outputs']['boot_loader.elf'] = '0'*64
        no_dtb = json.loads(json.dumps(original)); del no_dtb['outputs']['nand2linux.dtb']
        bad_linker = json.loads(json.dumps(original)); bad_linker['linker_sha256'] = '0'*64
        wrong_protocol = json.loads(json.dumps(original)); wrong_protocol['protocol'] = 'N2A1'
        for name, bad, message in (('extra input', extra, 'differ from the declared producer inputs'),
                                   ('missing input', missing, 'differ from the declared producer inputs'),
                                   ('stale input', stale, 'stale cached boot input'),
                                   ('output hash mismatch', bad_out, 'output hash mismatch'),
                                   ('missing output', no_dtb, 'outputs differ'),
                                   ('linker not from the pinned map', bad_linker, 'linker differs'),
                                   ('wrong protocol', wrong_protocol, 'N2L1')):
            with self.subTest(case=name):
                manifest = bad; save()
                with self.assertRaisesRegex(ValueError, message):
                    quartus.validate_cached(boot)
        # The hex must be the producer packing of the binary (no padding change).
        manifest = json.loads(json.dumps(original)); save()
        hexed = (boot/'n2l_boot_rom.hex').read_text().splitlines()
        hexed[5] = '0' * 32
        (boot/'n2l_boot_rom.hex').write_text('\n'.join(hexed) + '\n')
        manifest['outputs']['n2l_boot_rom.hex'] = quartus.digest((boot/'n2l_boot_rom.hex').read_bytes()); save()
        with self.assertRaisesRegex(ValueError, 'producer packing'):
            quartus.validate_cached(boot)

    def test_cached_owner_and_qsf_adversaries(self):
        boot, _ = _cached_boot(self.root)
        owner_text = quartus.CACHED_STAGING.read_text()
        real_qsf = ROOT/'src/nand2linux/fpga/n2l_de10_lite.qsf'
        qsf_dir = self.root/'fpga'
        qsf_dir.mkdir()
        # The real QSF names its SDC by bare file name beside itself; give the
        # re-rooted copy the same neighbour (a byte copy, not a link).
        (qsf_dir/'n2l_de10_lite.sdc').write_bytes((ROOT/'src/nand2linux/fpga/n2l_de10_lite.sdc').read_bytes())

        def run(qsf_text, owner_mutation=None):
            (qsf_dir/'n2l_de10_lite.qsf').write_text(qsf_text)
            owner = json.loads(owner_text)
            owner['qsf'] = (qsf_dir/'n2l_de10_lite.qsf').relative_to(ROOT).as_posix()
            if owner_mutation:
                owner_mutation(owner)
            path = self.root/'quartus_staging.json'
            path.write_text(json.dumps(owner))
            with patch.object(quartus, 'CACHED_STAGING', path):
                return quartus.validate_cached(boot)

        # The real QSF text re-rooted to the temp directory (its ../ references from
        # src/nand2linux/fpga are rewritten to repository-relative form) validates.
        rerooted = real_qsf.read_text().replace('../../../', '').replace('../', 'src/nand2linux/')
        rerooted = rerooted.replace('set_global_assignment -name SEARCH_PATH ', 'set_global_assignment -name SEARCH_PATH ')
        rel_root = os.path.relpath(ROOT, qsf_dir)
        rerooted_fixed = rerooted.replace('SYSTEMVERILOG_FILE src/', f'SYSTEMVERILOG_FILE {rel_root}/src/') \
                                 .replace('SDC_FILE src/', f'SDC_FILE {rel_root}/src/') \
                                 .replace('source src/', f'source {rel_root}/src/')
        run(rerooted_fixed)
        cases = {
            'pre-existing parameter assignment': (rerooted_fixed + 'set_parameter -name BOOT_ROM_HEX_NAME "old.mif"\n', None, 'already assigns'),
            'portable ROM in QSF': (rerooted_fixed.replace('n2a_rom_intel.sv', 'n2a_rom_portable.sv'), None, 'portable ROM backend'),
            'both ROM backends': (rerooted_fixed + f'set_global_assignment -name SYSTEMVERILOG_FILE {rel_root}/src/common/rtl/n2a_rom_portable.sv\n', None, 'portable ROM backend'),
            'neither ROM backend': (rerooted_fixed.replace(f'set_global_assignment -name SYSTEMVERILOG_FILE {rel_root}/src/common/rtl/n2a_rom_intel.sv\n', ''), None, 'present together'),
            'escaping source reference': (rerooted_fixed + 'set_global_assignment -name SYSTEMVERILOG_FILE ../../../../../../etc/passwd.sv\n', None, 'escapes|invalid|missing'),
            'wrong top': (rerooted_fixed, lambda o: o.__setitem__('top', 'n2l_soc'), 'top'),   # any top other than the QSF's n2l_de10_lite
            'wrong cached geometry': (rerooted_fixed, lambda o: o['rom_images']['u_n2l_soc.gen_boot_rom.u_n2l_boot_rom.u_rom'].__setitem__('depth', 128), 'geometry'),
            'wrong cached chain': (rerooted_fixed, lambda o: o.__setitem__('rom_images', {'u_n2l_soc.u_n2l_boot_rom.u_rom': o['rom_images']['u_n2l_soc.gen_boot_rom.u_n2l_boot_rom.u_rom']}), 'not found'),
        }
        for name, (qsf_text, mutation, message) in cases.items():
            with self.subTest(case=name), self.assertRaisesRegex(ValueError, message):
                run(qsf_text, mutation)
        # Symlinked source, SDC and settings references are refused (not followed).
        link = self.root/'linked_top.sv'
        link.symlink_to(ROOT/'src/nand2linux/rtl/other/n2l_de10_lite.sv')
        symlinked = rerooted_fixed.replace(f'SYSTEMVERILOG_FILE {rel_root}/src/nand2linux/rtl/other/n2l_de10_lite.sv',
                                           f'SYSTEMVERILOG_FILE ../{link.name}')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            run(symlinked)
        sdc_link = self.root/'linked.sdc'
        sdc_link.symlink_to(ROOT/'src/nand2linux/fpga/n2l_de10_lite.sdc')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            run(rerooted_fixed.replace('SDC_FILE n2l_de10_lite.sdc', f'SDC_FILE ../{sdc_link.name}'))
        # A source whose include is missing from the repository fails the header closure.
        broken = qsf_dir/'broken.sv'
        broken.write_text('`include "src/common/rtl/does_not_exist.vh"\nmodule broken; endmodule\n')
        with self.assertRaisesRegex(ValueError, 'HDL include'):
            run(rerooted_fixed + f'set_global_assignment -name SYSTEMVERILOG_FILE {broken.name}\n')

    def test_header_closure_is_transitive_and_confined(self):
        headers = quartus.header_closure(['src/nand2linux/rtl/other/n2l_boot_rom.sv'])
        self.assertEqual(headers, ['src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh'])
        with self.assertRaisesRegex(ValueError, 'HDL source'):
            quartus.header_closure(['src/common/rtl/nope.sv'])
        with self.assertRaisesRegex(ValueError, 'invalid'):
            quartus.header_closure(['../etc/passwd.sv'])

    def test_plan_schedules_the_staged_timing_audit(self):
        """The plan lists quartus_sta -t audit.tcl after the flow compile, matching the
        audit.tcl the stage writes; the analysis/elaboration entry is a proposal only."""
        import io
        from contextlib import redirect_stdout
        (self.root/'c').mkdir()
        cboot, _ = _cached_boot(self.root/'c')
        out = io.StringIO()
        with redirect_stdout(out):
            rc = quartus.main(['--plan', '--boot', str(cboot), '--output', str(self.root/'plan')])
        self.assertEqual(rc, 0)
        plan = json.loads(out.getvalue())
        self.assertEqual(plan['scheduled_commands'][-2:], [['quartus_sh', '--flow', 'compile', 'n2l_de10_lite'], ['quartus_sta', '-t', 'audit.tcl']])
        self.assertFalse((self.root/'plan').exists(), 'plan must not write')

    def test_board_selection_stages_the_de2_115_project(self):
        """`--board de2_115` stages the DE2-115 QSF and top through its own owner; both
        owners declare the same boot contract and ROM chain, and the default stays DE10-Lite."""
        import contextlib, io
        de10 = json.loads(quartus.CACHED_STAGING.read_text())
        de2 = json.loads(quartus.BOARD_STAGING['de2_115'].read_text())
        self.assertEqual((de2['project'], de2['top'], de2['qsf']),
                         ('n2l_de2_115', 'n2l_de2_115', 'src/nand2linux/fpga/n2l_de2_115.qsf'))
        self.assertEqual((de2['boot_manifest'], de2['rom_images']), (de10['boot_manifest'], de10['rom_images']))
        cboot, _ = _cached_boot(self.root)
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(quartus.main(['--stage', '--board', 'de2_115', '--boot', str(cboot),
                                           '--output', str(self.root/'de2')]), 0)
        result = json.loads(stream.getvalue())
        self.assertEqual(result['qsf'], de2['qsf'])
        self.assertIn(['quartus_sh', '--flow', 'compile', 'n2l_de2_115'], result['scheduled_commands'])
        staged = self.root/'de2'
        self.assertEqual(json.loads((staged/quartus.MANIFEST).read_text())['project'], 'n2l_de2_115')
        self.assertEqual((staged/'cached-staging.json').read_bytes(), quartus.BOARD_STAGING['de2_115'].read_bytes())
        self.assertIn('set_parameter -name BOOT_ROM_HEX_NAME "n2l_boot_rom.mif"',
                      (staged/'src/nand2linux/fpga/n2l_de2_115.qsf').read_text())
        self.assertEqual(quartus.verify_snapshot(staged, result['staged']['manifest_sha256'])['profile'], 'cached')
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(quartus.main(['--plan', '--boot', str(cboot), '--output', str(self.root/'p')]), 0)
        self.assertEqual(json.loads(stream.getvalue())['qsf'], de10['qsf'])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            quartus.main(['--plan', '--board', 'de1_soc', '--boot', str(cboot)])

    def test_cli_stage_verify_and_unsupported_selector(self):
        """The default (and `--profile cached`) is the single profile; `retained` is refused
        as unsupported and stages nothing."""
        import contextlib, io
        cboot, _ = _cached_boot(self.root)
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(quartus.main(['--stage', '--boot', str(cboot), '--output', str(self.root/'cli')]), 0)
        result = json.loads(stream.getvalue())
        self.assertEqual(result['profile'], quartus.PROFILE)
        manifest_sha = result['staged']['manifest_sha256']
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(quartus.main(['--verify', str(self.root/'cli'), '--expected-manifest-sha256', manifest_sha]), 0)
        self.assertEqual(json.loads(stream.getvalue())['manifest_sha256'], manifest_sha)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(quartus.main(['--verify', str(self.root/'cli')]), 1)
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(quartus.main(['--profile', 'cached', '--plan', '--boot', str(cboot), '--output', str(self.root/'cplan')]), 0)
        self.assertEqual(json.loads(stream.getvalue())['profile'], quartus.PROFILE)
        self.assertFalse((self.root/'cplan').exists())
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(quartus.main(['--profile', 'retained', '--stage', '--boot', str(cboot), '--output', str(self.root/'rstage')]), 1)
        self.assertIn('is not supported', err.getvalue())
        self.assertFalse((self.root/'rstage').exists())


if __name__ == '__main__':
    unittest.main()
