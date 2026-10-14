"""asic.py parsing, doctor, planning and summary behavior; no EDA tool is run."""
import contextlib
import io
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/asic'))
import asic  # noqa: E402

CFG = asic.load_config()
HOME = Path('/fake/asic')
PINNED = {dest: digest for _, dest, digest in asic.sram_files(CFG, HOME)}


class FakeHost:
    """Executables map an argv[0] to (rc, output); files is a set of paths."""

    def __init__(self, executables=None, files=(), which=('make', 'git', 'python3', 'nix-build'),
                 yaml_ok=True, head=CFG['orfs']['commit']):
        self.env = {CFG['home_env']: str(HOME)}
        self.executables = dict(executables or {})
        self.files = {Path(f) for f in files}
        self.found = set(which)
        self.yaml_ok = yaml_ok
        self.head = head
        self.digests = {}

    def which(self, name):
        return f'/usr/bin/{name}' if name in self.found else None

    def sha256(self, path):
        # A present file has its pinned digest unless a test overrides it.
        return self.digests.get(Path(path), PINNED.get(Path(path))) if Path(path) in self.files else None

    def exists(self, path):
        return Path(path) in self.files

    def run(self, argv, cwd=None):
        if argv[1:] == ['-c', 'import yaml']:
            return (0, '') if self.yaml_ok else (1, 'ModuleNotFoundError')
        if argv[0] == 'git':
            return 0, self.head + '\n'
        return self.executables.get(argv[0], (127, 'not found'))


def healthy(**overrides):
    paths = asic.tool_paths(HOME)
    versions = CFG['toolchain']['versions']
    executables = {
        str(paths['yosys']): (0, f"Yosys {versions['yosys']} (git sha1 abc, clang)\n"),
        str(paths['openroad']): (0, f"{versions['openroad']} \n"),
        str(paths['klayout']): (0, f"KLayout {versions['klayout']}\n"),
    }
    files = [paths[name] for name in ('yosys', 'openroad', 'sta', 'klayout')]
    files.append(paths['orfs'] / 'flow/Makefile')
    files += [paths['orfs'] / 'flow/platforms' / p / 'config.mk' for p in CFG['platforms']]
    files.append(paths['orfs'] / 'flow/platforms/sky130hs/rcx_patterns.rules')
    files += list(PINNED)
    options = {'executables': executables, 'files': files}
    options.update(overrides)
    return FakeHost(**options)


def failed(checks):
    return sorted(c.name for c in checks if not c.ok)


class VersionParsing(unittest.TestCase):
    def test_yosys(self):
        self.assertEqual('0.62', asic.parse_yosys_version('Yosys 0.62 (git sha1 c0ffee, g++ 14)'))
        self.assertEqual('0.69', asic.parse_yosys_version('Yosys 0.69+post (git sha1 v0.69)'))
        self.assertIsNone(asic.parse_yosys_version('command not found'))

    def test_openroad(self):
        self.assertEqual('26Q2', asic.parse_openroad_version('26Q2 \n'))
        self.assertEqual('26Q2', asic.parse_openroad_version('OpenROAD 26Q2 \nFeatures included'))
        self.assertEqual('v2.0-123-gabc', asic.parse_openroad_version('v2.0-123-gabc'))
        self.assertIsNone(asic.parse_openroad_version(''))

    def test_klayout(self):
        self.assertEqual('0.30.8', asic.parse_klayout_version('KLayout 0.30.8\n'))
        self.assertIsNone(asic.parse_klayout_version('klayout: not found'))


class Doctor(unittest.TestCase):
    def test_healthy_host_passes(self):
        checks = asic.doctor(CFG, healthy())
        self.assertEqual([], failed(checks))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, asic.print_checks(checks))
        self.assertIn('doctor: PASS', out.getvalue())

    def test_wrong_versions_and_checkout_fail_with_fix(self):
        paths = asic.tool_paths(HOME)
        host = healthy(head='0' * 40)
        host.executables[str(paths['yosys'])] = (0, 'Yosys 0.69+post (git sha1 v0.69)')
        host.executables[str(paths['klayout'])] = (1, 'crash')
        checks = asic.doctor(CFG, host)
        self.assertEqual(['klayout', 'orfs', 'yosys'], failed(checks))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(1, asic.print_checks(checks))
        self.assertIn('0.69 (want 0.62)', out.getvalue())
        self.assertIn('fix: python3 -B tools/asic/asic.py install', out.getvalue())

    def test_missing_install_and_host_tools(self):
        host = FakeHost(which=('git',), yaml_ok=False)
        names = failed(asic.doctor(CFG, host))
        for name in ('make', 'python3', 'python3 yaml', 'yosys', 'openroad',
                     'klayout', 'sta', 'orfs'):
            self.assertIn(name, names)
        self.assertNotIn('git', names)

    def test_ihp_sram_views_missing_or_changed_fail(self):
        host = healthy()
        changed = next(iter(PINNED))
        host.digests[changed] = '0' * 64
        host.files.discard(list(PINNED)[-1])
        checks = asic.doctor(CFG, host)
        self.assertEqual(['ihp sram views'], failed(checks))
        detail = next(c.detail for c in checks if c.name == 'ihp sram views')
        self.assertIn(f'{len(PINNED) - 2}/{len(PINNED)}', detail)
        self.assertIn(changed.name, detail)

    def test_missing_nix_build_only_warns(self):
        host = healthy(which=('make', 'git', 'python3'))
        checks = asic.doctor(CFG, host)
        self.assertEqual([], failed(checks))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, asic.print_checks(checks))
        self.assertIn('WARN  nix-build', out.getvalue())
        self.assertIn('doctor: PASS', out.getvalue())


class Planning(unittest.TestCase):
    def test_install_plan_pins_toolchain_and_orfs(self):
        plan = [argv for argv, _ in asic.install_plan(CFG, HOME)]
        self.assertEqual(['nix-build', str(ROOT / 'tools/asic/toolchain.nix'), '-o',
                          str(HOME / 'toolchain')], plan[0])
        self.assertIn(['git', 'remote', 'add', 'origin', CFG['orfs']['url']], plan)
        self.assertEqual(['git', 'checkout', '-q', '--detach', CFG['orfs']['commit']], plan[-1])
        orfs_only = [argv for argv, _ in asic.install_plan(CFG, HOME, orfs_only=True)]
        self.assertEqual(plan[1:], orfs_only)
        sparse = next(a for a in plan if a[1] == 'sparse-checkout')
        for platform in CFG['platforms']:
            self.assertIn(f'/flow/platforms/{platform}/', sparse)

    def test_sram_views_are_pinned_once_under_home(self):
        spec = CFG['ihp_sram']
        self.assertRegex(spec['commit'], r'^[0-9a-f]{40}$')
        self.assertIn(spec['commit'], spec['url'])
        files = asic.sram_files(CFG, HOME)
        self.assertEqual(len(spec['files']), len(files))
        for url, dest, digest in files:
            self.assertTrue(url.startswith(spec['url']), url)
            self.assertEqual(HOME / spec['dir'], dest.parents[1])
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
        cells = {Path(name).name.split('_bm_bist')[0] for name in spec['files']}
        self.assertEqual({'RM_IHPSG13_1P_4096x16_c3', 'RM_IHPSG13_2P_1024x16_c2'}, cells)

    def test_fetch_keeps_only_matching_digests(self):
        import tempfile
        from unittest import mock
        parent = ROOT / 'workdir/unit-tests'
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as temporary:
            home = Path(temporary)
            _, dest, _ = asic.sram_files(CFG, home)[0]

            def fake_curl(argv, env=None):
                Path(argv[argv.index('-o') + 1]).write_bytes(b'tampered')
                return mock.Mock(returncode=0)
            with mock.patch.object(asic.subprocess, 'run', fake_curl), \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(asic.AsicError) as caught:
                    asic.fetch_sram(CFG, home, {}, dry_run=False)
            self.assertIn('sha256 mismatch', str(caught.exception))
            self.assertFalse(dest.exists())
            self.assertFalse(dest.with_name(dest.name + '.part').exists())

    def test_design_and_period(self):
        path = asic.design_config('nand2tetris/hack_cpu', 'ihp-sg13g2')
        self.assertEqual(ROOT / 'src/nand2tetris/asic/openroad/ihp-sg13g2/hack_cpu/config.mk', path)
        for bad in ('hack_cpu', 'a/b/c', '../x/y', 'nand2tetris/missing'):
            with self.subTest(design=bad), self.assertRaises(asic.AsicError):
                asic.design_config(bad, 'sky130hd')
        self.assertEqual('40', asic.period_in_platform_units(CFG, 'sky130hd', 40.0))
        self.assertEqual('40000', asic.period_in_platform_units(CFG, 'asap7', 40.0))
        self.assertEqual('1250', asic.period_in_platform_units(CFG, 'asap7', 1.25))

    def test_make_argv_uses_pinned_tools_and_workdir(self):
        work = ROOT / 'workdir/asic/nand2tetris/hack_cpu/asap7/p40ns'
        argv = asic.make_argv(CFG, HOME, 'nand2tetris/hack_cpu', 'asap7', work, 'route', 2)
        self.assertEqual(['make', '-C', str(HOME / 'orfs/flow')], argv[:3])
        self.assertIn(f'WORK_HOME={work}', argv)
        self.assertIn(f"YOSYS_EXE={HOME / 'toolchain/bin/yosys'}", argv)
        self.assertEqual('route', argv[-1])
        self.assertEqual(work, asic.work_dir('nand2tetris/hack_cpu', 'asap7', 'p40ns'))

    def test_periods(self):
        self.assertEqual([40.0, 10.0, 5.0], asic.parse_periods('5,40,10,10'))
        for bad in ('', 'x', '10,-1', '0'):
            with self.subTest(text=bad), self.assertRaises(asic.AsicError):
                asic.parse_periods(bad)


class Reports(unittest.TestCase):
    def test_synth_stat(self):
        text = ('      11 - ports\n      967 1.15E+04 cells\n       17  215.914   sg13g2_a21o_1\n'
                "   Chip area for module '\\hack_cpu': 11537.089200\n")
        self.assertEqual({'synth__design__instance__count__stdcell': 967,
                          'synth__design__instance__area__stdcell': 11537.0892},
                         asic.parse_synth_stat(text))
        self.assertEqual({'synth__design__instance__count__stdcell': None,
                          'synth__design__instance__area__stdcell': None},
                         asic.parse_synth_stat('empty'))

    def test_drc_report(self):
        text = ('<items><item><category>\'M1.j/k\'</category><values/></item>'
                '<item><category>M4.S.5</category></item><item><category>M4.S.5</category></item>'
                "<item><category>'  '</category></item></items>")
        self.assertEqual({'(unnamed)': 1, 'M1.j/k': 1, 'M4.S.5': 2}, asic.parse_drc_report(text))
        self.assertEqual({}, asic.parse_drc_report('<items></items>'))

    def test_summary_converts_platform_units_and_prefers_latest_stage(self):
        metrics = {
            'synth__design__instance__count__stdcell': 900,
            'finish__design__instance__count__stdcell': 815,
            'finish__design__instance__area__stdcell': 80.5,
            'finish__design__core__area': 178.6,
            'finish__design__die__area': 241.8,
            'finish__design__instance__utilization': 0.45,
            'finish__timing__setup__ws': 23438.5,
            'finish__timing__hold__ws': 61.0,
            'finish__timing__fmax__clock:core_clock': 1388810000.0,
            'finish__power__total': 5.2e-06,
            'detailedroute__route__drc_errors': 0,
        }
        summary = asic.summarize(CFG, metrics, design='nand2tetris/hack_cpu', platform='asap7',
                                 stage='finish', period_ns=40.0, drc={'M4.S.5': 2})
        self.assertEqual(815, summary['cells'])
        self.assertAlmostEqual(23.4385, summary['setup_ws_ns'])
        self.assertAlmostEqual(0.061, summary['hold_ws_ns'])
        self.assertTrue(summary['timing_met'])
        self.assertEqual(1388.81, summary['fmax_reg2reg_mhz'])
        self.assertEqual(25.0, summary['clock_mhz'])
        self.assertEqual({'route_violations': 0, 'klayout_violations': 2,
                          'klayout_rules': {'M4.S.5': 2}}, summary['drc'])
        self.assertIsNone(summary['macros'])
        self.assertIsNone(summary['area_um2']['macros'])
        chip = asic.summarize(CFG, {'finish__design__instance__area__macros': 2786880.0,
                                    'finish__design__instance__count__macros': 14,
                                    'finish__design__instance__area__padcells': 1944000.0},
                              design='nand2tetris/hack_chip', platform='ihp-sg13g2',
                              stage='finish', period_ns=40.0, drc=None)
        self.assertEqual(14, chip['macros'])
        self.assertEqual(2786880.0, chip['area_um2']['macros'])
        self.assertEqual(1944000.0, chip['area_um2']['padcells'])
        failing = asic.summarize(CFG, {'cts__timing__setup__ws': -0.1}, design='nand2tetris/hack_cpu',
                                 platform='sky130hd', stage='cts', period_ns=5.0, drc=None)
        self.assertFalse(failing['timing_met'])
        self.assertIsNone(failing['drc']['klayout_violations'])

    def test_sweep_picks_fastest_met_point(self):
        def point(period, met, status='pass'):
            return {'clock_period_ns': period, 'clock_mhz': 1e3 / period, 'setup_ws_ns': 0.0,
                    'hold_ws_ns': 0.0, 'timing_met': met, 'fmax_reg2reg_mhz': None,
                    'status': status}
        result = asic.sweep_result([point(40, True), point(10, True), point(5, False),
                                    point(4, True, status='make route failed')])
        self.assertEqual(10, result['fastest_met_period_ns'])
        self.assertEqual(100.0, result['fastest_met_mhz'])
        self.assertIsNone(asic.sweep_result([point(5, False)])['fastest_met_mhz'])


class Pins(unittest.TestCase):
    def test_toolchain_nix_reads_its_source_pins_from_cfg(self):
        nix = (ROOT / CFG['toolchain']['nix_file']).read_text()
        self.assertIn('builtins.readFile ../../cfg/asic.json', nix)
        for key in ('nixpkgs', 'nixpkgs_sha256', 'yosys_slang_url', 'yosys_slang_rev'):
            with self.subTest(key=key):
                self.assertTrue(CFG['toolchain'][key])
                self.assertIn(f'pins.{key}', nix)
                self.assertNotIn(CFG['toolchain'][key], nix)
        self.assertNotRegex(nix, r'"[0-9a-f]{40}"|https?://')

    def test_nix_portable_pin_is_verified_and_stored_once(self):
        pin = CFG['nix_portable']
        self.assertRegex(pin['sha256'], r'^[0-9a-f]{64}$')
        self.assertRegex(pin['url'], r'^https://github\.com/DavHau/nix-portable/releases/download/v\d+/')
        guide = (ROOT / 'wiki/bkm/bkm_host.md').read_text()
        self.assertNotIn(pin['sha256'], guide)
        self.assertNotIn(pin['url'], guide)
        self.assertIn("['nix_portable']", guide)
        start = guide.index('### No-root route')
        block = guide[guide.index('```bash', start):]
        block = block[:block.index('\n```', 7)].splitlines()[1:]
        # Fail closed: the block is one `set -euo pipefail` subshell, and the
        # checksum is a standalone pipeline (set -e ignores failures inside an
        # `&&` list), immediately followed by chmod, before any use.
        self.assertTrue(block[0].startswith('( set -euo pipefail'), block[0])
        self.assertEqual(')', block[-1])
        check = next(i for i, line in enumerate(block) if 'sha256sum -c -' in line)
        self.assertRegex(block[check], r'^echo .*\| sha256sum -c -(\s+#.*)?$')
        self.assertEqual('chmod +x ~/bin/nix-portable', block[check + 1])
        download = next(i for i, line in enumerate(block) if 'curl -fL -o ~/bin/nix-portable' in line)
        first_use = next(i for i, line in enumerate(block) if line.startswith('~/bin/nix-portable'))
        self.assertLess(download, check)
        self.assertLess(check, first_use)
        self.assertEqual(1, sum('chmod' in line for line in block))


class Render(unittest.TestCase):
    def test_specs_name_views_and_take_platform_colours(self):
        out = Path('/fake/out')
        for platform in CFG['platforms']:
            with self.subTest(platform=platform):
                die, corner = asic.render_specs(CFG, 'nand2tetris/hack_chip', platform,
                                                Path('/fake/6_final.gds'), out)
                self.assertEqual(('die', 'fit', str(out / f'hack_chip-{platform}.png')),
                                 (die['view'], die['box'], die['out']))
                self.assertEqual(('corner', 'corner', str(out / f'hack_chip-{platform}-corner.png')),
                                 (corner['view'], corner['box'], corner['out']))
                self.assertEqual(CFG['render']['layers'][platform], die['layers'])
                for layer in die['layers']:
                    self.assertRegex(layer['layer'], r'^\d+/\d+$')
                    self.assertRegex(layer['color'], r'^#[0-9a-f]{6}$')

    def test_compact_png_is_deterministic_palette_without_metadata(self):
        import tempfile
        from PIL import Image
        parent = ROOT / 'workdir/unit-tests'
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as temporary:
            digests = []
            for name in ('a.png', 'b.png'):
                path = Path(temporary) / name
                image = Image.new('RGB', (64, 32), '#ffffff')
                for x in range(64):
                    image.putpixel((x, x % 32), (x * 4, 255 - x * 4, 128))
                image.info['Software'] = 'test'
                image.save(path)
                asic.compact_png(path, 8)
                with Image.open(path) as result:
                    self.assertEqual('P', result.mode)
                    self.assertLessEqual(len(result.getcolors()), 8)
                    self.assertNotIn('Software', result.info)
                digests.append(asic.file_sha256(path))
            self.assertEqual(digests[0], digests[1])

    def test_render_needs_a_finished_run(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            rc = asic.main(['render', '--design', 'nand2tetris/hack_cpu', '--platform', 'sky130hd',
                            '--tag', 'no-such-run'])
        self.assertEqual(2, rc)
        self.assertIn('no final GDS to render', err.getvalue())


class GateSim(unittest.TestCase):
    def test_sources_replace_product_rtl_with_cells_and_netlist(self):
        target = asic.registry_target('hack_chip_smoke')
        sources = asic.gatesim_sources(target, Path('/w/6_final.v'), Path('/w/cells.v'), Path('/w/g.vlt'))
        self.assertEqual(['/w/g.vlt', '/w/cells.v'], sources[:2])
        self.assertEqual('/w/6_final.v', sources[-1])
        middle = sources[2:-1]
        self.assertTrue(middle)
        self.assertTrue(all('/dv/' in s for s in middle), middle)
        self.assertIn('src/nand2tetris/dv/chip/hack_chip_fixture.sv', middle)
        self.assertIn('src/common/dv/memory/RM_IHPSG13_2P_1024x16_c2_bm_bist.sv', middle)
        dropped = [s for s in target['sources'] if s not in middle]
        self.assertTrue(dropped)
        self.assertTrue(all('/rtl/' in s for s in dropped), dropped)

    def test_only_cocotb_registry_targets_and_known_netlists(self):
        with self.assertRaises(asic.AsicError):
            asic.registry_target('no_such_target')
        self.assertEqual({'synth': '1_2_yosys.v', 'final': '6_final.v'}, asic.NETLISTS)
        self.assertIn('gatesim_liberty', CFG['platforms']['ihp-sg13g2'])

    def test_gatesim_errors_are_clean(self):
        for argv, message in (
                (['gatesim', '--design', 'nand2tetris/hack_chip', '--platform', 'asap7',
                  '--target', 'hack_chip_smoke'], 'no gatesim liberty'),
                (['gatesim', '--design', 'nand2tetris/hack_chip', '--platform', 'ihp-sg13g2',
                  '--target', 'hack_chip_smoke', '--tag', 'no-such-run'], 'no final netlist')):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(2, asic.main(argv))
            self.assertIn(message, err.getvalue())


class Cli(unittest.TestCase):
    def test_bad_design_is_a_clean_error(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            rc = asic.main(['run', '--design', 'nope', '--platform', 'sky130hd'])
        self.assertEqual(2, rc)
        self.assertIn('--design must be <project>/<design>', err.getvalue())

    def test_install_dry_run_mutates_nothing(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, asic.main(['install', '--dry-run']))
        self.assertIn('plan: nix-build', out.getvalue())
        self.assertIn(CFG['orfs']['commit'], out.getvalue())
        self.assertIn(CFG['ihp_sram']['commit'], out.getvalue())


if __name__ == '__main__':
    unittest.main()
