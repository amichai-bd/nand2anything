"""Linux-owned source closure checks, separate from root composition coverage."""
import hashlib
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import re
import shlex
import sys
import unittest
from .test_perf_lint import NAMES as PERF_TARGET_NAMES

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT/'tools/build'))
import build


class LinuxPathsTests(unittest.TestCase):
    def check_includes(self, path, seen=None):
        seen = set() if seen is None else seen
        if path in seen:
            return
        seen.add(path)
        self.assertTrue(path.is_file(), str(path))
        for name in re.findall(r'`include\s+"([^"]+)"', path.read_text()):
            self.check_includes(ROOT/name, seen)

    def test_both_profile_registries_resolve(self):
        for registry in ('targets.json',):
            targets = build.load_targets(ROOT/'src/nand2linux/cfg'/registry, ROOT)
            for name, target in targets.items():
                for source in target.sources:
                    with self.subTest(target=name, source=source):
                        self.check_includes(ROOT/source)

    def test_cached_qsf_sources_and_top_resolve(self):
        path = ROOT/'src/nand2linux/fpga/n2l_de2_115.qsf'
        sources = []
        top = None
        for line in path.read_text().splitlines():
            words = shlex.split(line, comments=True)
            if words[:2] != ['set_global_assignment', '-name']:
                continue
            if words[2] == 'SYSTEMVERILOG_FILE':
                source = (path.parent/words[3]).resolve()
                self.assertTrue(source.is_relative_to(ROOT))
                self.check_includes(source)
                sources.append(source)
            if words[2] == 'TOP_LEVEL_ENTITY':
                top = words[3]
        self.assertEqual(top, 'n2l_de2_115')
        self.assertIn(top+'.sv', [p.name for p in sources])
        self.assertEqual(len(sources), len(set(sources)))
        self.assertTrue((path.parent/'n2l_de2_115.sdc').is_file())

    def _cached_qsf_sources(self):
        path = ROOT/'src/nand2linux/fpga/n2l_de2_115.qsf'
        qsf = []
        for line in path.read_text().splitlines():
            words = shlex.split(line, comments=True)
            if words[:3] == ['set_global_assignment', '-name', 'SYSTEMVERILOG_FILE']:
                qsf.append((path.parent/words[3]).resolve().relative_to(ROOT).as_posix())
            if words[:3] == ['set_global_assignment', '-name', 'SDC_FILE']:
                self.assertTrue((path.parent/words[3]).is_file(), words[3])
        return qsf

    def test_cached_qsf_closure_matches_registry_order(self):
        # The QSF lists the cached RTL closure in the registry's compile order,
        # adds the board-only and boot-DMA product modules, and
        # selects the Intel file of every common memory contract the registry
        # uses through its portable file (see check_cached_backend_selection).
        qsf = self._cached_qsf_sources()
        for entry in qsf:
            self.assertRegex(entry, r'^(src/nand2linux/rtl/(core|ls|other)/n2l_\w+|src/common/rtl/n2a_\w+)\.sv$')
            self.assertNotIn('n2l_cached_', entry, 'product sources carry no cached qualifier')
        targets = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)
        registry = [s for s in targets['n2l_loader_smoke'].sources if s.startswith('src/nand2linux/rtl/')]
        board_only = {s for s in CACHED_QSF_ONLY if s.startswith('src/nand2linux/')}
        project_qsf = [s for s in qsf if s.startswith('src/nand2linux/')]
        self.assertEqual(set(project_qsf) - set(registry), board_only)
        self.assertEqual(set(registry) - set(project_qsf), set())
        self.assertEqual([s for s in project_qsf if s in set(registry)], registry)
        check_cached_backend_selection(targets['n2l_loader_smoke'].sources, qsf)
        # The focused consumer targets compose the same common contracts, portable side.
        vga = set(targets['n2l_vga_ram_contract'].sources)
        self.assertIn('src/nand2linux/rtl/other/n2l_vga_ram.sv', vga)
        self.assertTrue({'src/common/rtl/n2a_sync_ram.sv', 'src/common/rtl/n2a_sdp_ram_dc_portable.sv'}
                        | CACHED_REQUIRED_NEUTRAL <= vga)
        self.assertFalse(any('_intel.sv' in s or '/dv/memory/' in s for s in vga))
        array = targets['n2l_cache_array_contract'].sources
        self.assertEqual(array.index('src/common/rtl/n2a_sdp_ram_portable.sv') + 1,
                         array.index('src/nand2linux/rtl/ls/n2l_cache_array.sv'))
        self.assertFalse(any('_intel.sv' in s or '/dv/memory/' in s for s in array))

    def test_cached_unit_lint_control_is_exact_first_and_scoped(self):
        # The focused cached VGA RAM target lists the DV-only Verilator control
        # file first, and nowhere else lists it; the file carries exactly the
        # two documented package-scoped exceptions.
        text = (ROOT/CACHED_UNIT_LINT).read_text()
        check_cached_lint_control(text)
        for registry in ('targets.json',):
            targets = build.load_targets(ROOT/'src/nand2linux/cfg'/registry, ROOT)
            for name, target in targets.items():
                with self.subTest(registry=registry, target=name):
                    if name != 'n2l_perf_mem_dump':
                        self.assertNotIn(PERF_MEM_DUMP_LINT, target.sources)
                    for owner_control in set(MC50_UNIT_PREFIXES.values()):
                        if MC50_UNIT_PREFIXES.get(name) != owner_control:
                            self.assertNotIn(owner_control, target.sources)
                    if (registry, name) in CACHED_UNIT_LINT_TARGETS:
                        if name in MC50_UNIT_PREFIXES:
                            self.assertEqual(target.sources[:2],
                                             (MC50_UNIT_PREFIXES[name], CACHED_UNIT_LINT))
                            self.assertEqual(target.sources.count(MC50_UNIT_PREFIXES[name]), 1)
                            first = 2
                        else:
                            self.assertEqual(target.sources[0], CACHED_UNIT_LINT)
                            first = 1
                        if name in PMON_CACHED_UNIT_TARGETS:
                            self.assertEqual(target.sources[1], PMON_CACHE_LINT)
                            first = 2
                        elif name == 'n2l_perf_mem_dump':
                            self.assertEqual(target.sources[1], PERF_MEM_DUMP_LINT)
                            self.assertEqual(target.sources.count(PERF_MEM_DUMP_LINT), 1)
                            first = 2
                        self.assertEqual(target.sources[first], 'src/nand2linux/rtl/core/n2l_pkg.sv')
                        self.assertEqual(target.sources.count(CACHED_UNIT_LINT), 1)
                    else:
                        self.assertNotIn(CACHED_UNIT_LINT, target.sources)
        self.assertEqual(set(CACHED_UNIT_LINT_TARGET_NAMES) <= set(build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)), True)
        self.assertNotIn(CACHED_UNIT_LINT, self._cached_qsf_sources())
        self.assertFalse(any(s.endswith('.v') for s in self._cached_qsf_sources()))

    def test_halt_lint_control_is_exact_first_in_its_targets_only(self):
        text = (ROOT/HALT_LINT).read_text()
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), HALT_LINT_SHA256)
        check_halt_lint_control(text)
        cached = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)
        for registry in ('targets.json',):
            targets = build.load_targets(ROOT/'src/nand2linux/cfg'/registry, ROOT)
            for name, target in targets.items():
                with self.subTest(registry=registry, target=name):
                    if (registry, name) in HALT_LINT_TARGETS:
                        self.assertEqual(target.sources[0], HALT_LINT)
                        first_hdl = 2 if name in WARM_HALT_TARGET_NAMES or name in ('n2l_linux_rom_shell','n2l_software_console') else 1
                        self.assertEqual(target.sources[first_hdl], 'src/nand2linux/rtl/other/n2l_reset_sync.sv')
                        self.assertEqual(target.sources.count(HALT_LINT), 1)
                        self.assertNotIn(CACHED_UNIT_LINT, target.sources)
                    elif name in FAST_HALT_TARGET_NAMES:
                        check_fast_target_admission(name, target)
                    elif name in PERF_TARGET_NAMES:
                        from src.nand2linux.tools.tests.test_perf_lint import check_performance
                        check_performance(targets, lambda p: (ROOT/p).read_bytes())
                    elif name in PERF_SOC_TARGET_NAMES:
                        check_perf_soc_admission(name, target, targets['n2l_halt_regression'])
                    elif name in MC_VIRTUAL_SOURCE_CASES:
                        check_mc_virtual_source_admission(name, target, targets)
                    else:
                        self.assertNotIn(HALT_LINT, target.sources)
        self.assertTrue(set(HALT_LINT_TARGET_NAMES) <= set(cached))
        # A DV-only 'retained_' twin of a canonical target would be a different closure; none may list
        # the control, and no retained_n2l_linux_extensions target exists.
        for name in HALT_LINT_TARGET_NAMES:
            twin = 'retained_' + name
            if twin in cached:
                self.assertNotIn(HALT_LINT, cached[twin].sources, twin)
        self.assertNotIn('retained_n2l_linux_extensions', cached)
        # The halt consumers share one identical closure. ROM has its own strict
        # inventory, exact source/header digest and explicit top, not inheritance.
        halt = cached[HALT_LINT_TARGET_NAMES[0]]
        for name in HALT_LINT_TARGET_NAMES:
            other = cached[name]
            if name == 'n2l_linux_rom_shell':
                # Exact ROM closure and adverse cases belong to test_rom_exact_admission_and_adversaries.
                continue
            check_halt_peer_contract(name, other, halt)
        self.assertNotIn(HALT_LINT, self._cached_qsf_sources())

    def test_rom_exact_admission_and_adversaries(self):
        targets = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)
        read = lambda p: (ROOT/p).read_bytes()
        check_rom_admission(targets, read)
        for p in list(targets['n2l_linux_rom_shell'].sources) + ['src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh']:
            with self.subTest(path=p), self.assertRaises(AssertionError):
                check_rom_admission(targets, lambda q: read(q) + (b' ' if p == q else b''))
        for field, value in [('top', 'n2l_halt_fixture'), ('clock_hz', 12500000),
                             ('default_seed', 88), ('public_depth', 2),
                             ('timeout_seconds', 2101), ('max_cycles', 300000001),
                             ('test_module', 'other'), ('testcase', 'other'),
                             ('defines', ('OTHER',)), ('timescale', None)]:
            bad = dict(targets)
            bad['n2l_linux_rom_shell'] = replace(bad['n2l_linux_rom_shell'], **{field:value})
            with self.subTest(field=field), self.assertRaises(AssertionError): check_rom_admission(bad, read)
        bad = dict(targets)
        bad['n2l_halt_regression'] = replace(bad['n2l_halt_regression'], sources=bad['n2l_halt_regression'].sources + (ROM_LINT,))
        with self.assertRaises(AssertionError): check_rom_admission(bad, read)
        text = read(ROM_LINT)
        for changed in (text.replace(b'u_fixture.', b''), text.replace(b'*/src/', b'*src/'),
                        text + text, b'\n'.join(text.splitlines()[:-1])+b'\n'):
            with self.assertRaises(AssertionError):
                check_rom_admission(targets, lambda p: changed if p == ROM_LINT else read(p))

    def test_halt_peer_contract_rejects_seed_and_closure_drift(self):
        targets = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)
        halt = targets['n2l_halt_regression']
        for name in ('n2l_halt_regression', *WARM_HALT_TARGET_NAMES):
            target = targets[name]
            for change in ({'default_seed': 85 if name in WARM_HALT_TARGET_NAMES else 88},
                           {'top': 'wrong_top'}, {'clock_hz': 12500000},
                           {'public_depth': 2}, {'sources': target.sources[:-1]}):
                with self.subTest(target=name, change=change):
                    with self.assertRaises(AssertionError):
                        check_halt_peer_contract(name, replace(target, **change), halt)

    def test_halt_peer_contract_rejects_unregistered_warm_names_and_rom(self):
        targets = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)
        halt = targets['n2l_halt_regression']
        for name in ('n2l_warm_reset_soc_future', 'n2l_linux_rom_shell', 'unknown'):
            with self.subTest(target=name), self.assertRaises(AssertionError):
                check_halt_peer_contract(name, halt, halt)

    def test_cached_linux_extensions_budget_is_derived_not_tuned(self):
        """max_cycles = programs x (retained bound + SDRAM power-up + margin + load overhead),
        every term read from its owning source; the cocotb test asserts the same equality."""
        cached = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)
        target = cached['n2l_linux_extensions']
        oracle = (ROOT/'src/nand2linux/dv/platform/test_linux_extensions.py').read_text()
        wrapper = (ROOT/'src/nand2linux/dv/platform/test_linux_extensions_soc.py').read_text()
        pkg = (ROOT/'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv').read_text()
        programs = int(re.search(r'^PROGRAM_COUNT=(\d+)', oracle, re.M).group(1))
        bound = int(re.search(r'^RETIRE_BOUND=(\d+)', oracle, re.M).group(1))
        powerup = int(re.search(r'localparam int SDRAM_POWERUP_CYCLES\s*=\s*(\d+)\s*;', pkg).group(1))
        margin = int(re.search(r'^STARTUP_MARGIN_CYCLES = (\d+)', wrapper, re.M).group(1))
        overhead = int(re.search(r'^LOAD_OVERHEAD_CYCLES = (\d+)', wrapper, re.M).group(1))
        self.assertEqual((programs, bound), (25, 20000))
        self.assertEqual(target.max_cycles, programs * (bound + powerup + margin + overhead))
        self.assertEqual((target.timeout_seconds, target.default_seed, target.testcase), (300, 85, 'cached_linux_extensions'))
        self.assertIn("assert limit == budget", wrapper)
        self.assertIn('linux_extensions_vectors(dut, startup=startup)', wrapper)

    def test_cached_platform_registers_budget_is_derived_not_tuned(self):
        """max_cycles = (SDRAM power-up + margin) + retained fetch bound + the two retained timers in
        cycles + ten host operations x 3 + load overhead, every term read from its owning source;
        the cocotb test asserts the same equality. The retained wrapper keeps the default bound."""
        cached = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)
        target = cached['n2l_platform_registers']
        oracle = (ROOT/'src/nand2linux/dv/platform/test_linux_platform.py').read_text()
        wrapper = (ROOT/'src/nand2linux/dv/platform/test_platform_registers.py').read_text()
        pkg = (ROOT/'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv').read_text()
        const = lambda name, text: int(re.search(rf'^{name}\s*=\s*(\d+)', text, re.M).group(1))
        fetch, ack_ns, gap_ns, hosts = (const(n, oracle) for n in ('FORWARD_BOUND', 'HALT_ACK_NS', 'MTIME_GAP_NS', 'HOST_CALLS'))
        clock_ns, margin, overhead, per_host = (const(n, wrapper) for n in ('CLOCK_NS', 'STARTUP_MARGIN_CYCLES', 'LOAD_OVERHEAD_CYCLES', 'HOST_CALL_CYCLES'))
        powerup = int(re.search(r'localparam int SDRAM_POWERUP_CYCLES\s*=\s*(\d+)\s*;', pkg).group(1))
        self.assertEqual((fetch, ack_ns, gap_ns, hosts, clock_ns, per_host), (100, 800, 400, 10, 40, 3))
        self.assertEqual(len(re.findall(r'await host\(', oracle)), hosts)
        self.assertEqual(target.max_cycles, powerup + margin + fetch + ack_ns // clock_ns + gap_ns // clock_ns + hosts * per_host + overhead)
        self.assertEqual((target.timeout_seconds, target.default_seed, target.testcase), (300, 85, 'cached_platform_registers'))
        self.assertEqual(target.clock_hz, 10**9 // clock_ns)
        self.assertIn("assert limit == budget", wrapper)
        self.assertIn('platform_register_checks(dut, startup=startup)', wrapper)

    def test_halt_lint_control_guard_rejects_mutations(self):
        text = (ROOT/HALT_LINT).read_text()
        plic = 'lint_off -rule CMPCONST -file "src/nand2linux/rtl/other/n2l_plic.sv" -match'
        self.assertIn(plic, text)
        cases = {
            'v7 form: -lines with -match': text.replace(plic, plic.replace(' -match', ' -lines 243 -match'), 1),
            'indented lint_off': text.replace('\n' + plic, '\n  ' + plic, 1),
            'one path form dropped': '\n'.join(l for l in text.split('\n') if not l.startswith('lint_off -rule CMPCONST -file "*/')) ,
            'lint_on present': text + 'lint_on -rule UNUSEDPARAM\n',
            '-Wno directive': text + '-Wno-UNUSEDSIGNAL\n',
            'file-only rule': text + 'lint_off -rule BLKSEQ -file "src/nand2linux/dv/memory/n2l_sdram_model.sv"\n',
            'wildcard file': text.replace('-file "src/nand2linux/rtl/other/n2l_plic.sv"', '-file "*plic.sv"', 1),
            'wildcard inside message': text.replace('Comparison is constant due to limited range', 'Comparison is constant*', 2),
            'truncated message': text.replace('Comparison is constant due to limited range', 'Comparison is constant', 2),
            'duplicated rule': text + plic + ' "*Comparison is constant due to limited range*"\n',
            'second verilator_config': text.replace('`verilator_config\n', '`verilator_config\n`verilator_config\n'),
            'missing verilator_config': text.replace('`verilator_config\n', ''),
            'non-src file': text.replace('-file "src/nand2linux/rtl/other/n2l_plic.sv"', '-file "notsrc/nand2linux/rtl/other/n2l_plic.sv"', 1),
            'no trailing newline': text.rstrip('\n'),
            'resurrect dead parameter pair': text + ''.join(
                f'lint_off -rule UNUSEDPARAM -file "{prefix}src/nand2linux/rtl/other/n2l_soc.sv" '
                '-match "*Parameter is not used: \'RAM_UNWRITTEN_WORD\'*"\n'
                for prefix in ('', '*/')),
        }
        for name, bad in cases.items():
            with self.subTest(case=name):
                self.assertNotEqual(bad, text, 'mutation did not apply')
                with self.assertRaises(AssertionError):
                    check_halt_lint_control(bad)


    def test_cached_unit_lint_control_guard_rejects_widening(self):
        text = (ROOT/CACHED_UNIT_LINT).read_text()
        rel, absolute = CACHED_PKG_FILE_RELATIVE, CACHED_PKG_FILE_ABSOLUTE
        rel_only = '\n'.join(l for l in text.splitlines() if absolute not in l) + '\n'
        abs_only = '\n'.join(l for l in text.splitlines() if rel not in l) + '\n'
        cases = {
            # The shape that failed the first native plusarg gate: only the
            # slash-bound absolute pattern, inert for the native relative path.
            'absolute-suffix only (native path form uncovered)': abs_only,
            'relative only (cocotb absolute form uncovered)': rel_only,
            'single *src glob (matches notsrc/...)': rel_only.replace(rel, '"*src/nand2linux/rtl/core/n2l_pkg.sv"'),
            'basename-only pattern': rel_only.replace(rel, '"*n2l_pkg.sv"'),
            'notsrc relative pattern': text.replace(rel, '"notsrc/nand2linux/rtl/core/n2l_pkg.sv"'),
            'patterns reordered': text.replace(f'-rule UNUSEDPARAM -file {rel}', 'TMP').replace(f'-rule UNUSEDPARAM -file {absolute}', f'-rule UNUSEDPARAM -file {rel}').replace('TMP', f'-rule UNUSEDPARAM -file {absolute}'),
            'widened file on UNUSEDPARAM': text.replace(f'lint_off -rule UNUSEDPARAM -file {rel}', 'lint_off -rule UNUSEDPARAM -file "*"'),
            'file dropped on UNUSEDPARAM': text.replace(f'lint_off -rule UNUSEDPARAM -file {rel}', 'lint_off -rule UNUSEDPARAM'),
            'widened file on UNUSEDSIGNAL': text.replace(f'lint_off -rule UNUSEDSIGNAL -file {absolute}', 'lint_off -rule UNUSEDSIGNAL -file "*"'),
            'message differs between path forms': text.replace(f'-file {absolute} -match {CACHED_UNUSEDSIGNAL_MATCHES[0]}', f'-file {absolute} -match "*"'),
            'widened message': re.sub(r'-match "[^"]*"', '-match "*"', text),
            'message dropped': re.sub(r' -match "[^"]*"', '', text),
            'wrong subject in message': text.replace("'access'[67:36,31:0]", "'access'[67:0]"),
            'missing UNUSEDSIGNAL rule': '\n'.join(l for l in text.splitlines() if 'UNUSEDSIGNAL' not in l) + '\n',
            'missing SDRAM package rule': '\n'.join(l for l in text.splitlines() if 'n2l_sdram_pkg.sv"' not in l or 'UNUSEDSIGNAL' in l) + '\n',
            'SDRAM package rule widened to UNUSEDSIGNAL': text.replace('lint_off -rule UNUSEDPARAM -file "src/nand2linux/rtl/ls/n2l_sdram_pkg.sv"', 'lint_off -rule UNUSEDSIGNAL -file "src/nand2linux/rtl/ls/n2l_sdram_pkg.sv"'),
            'SDRAM rule points at the controller': text.replace('n2l_sdram_pkg.sv"', 'n2l_sdram_ctrl.sv"'),
            'missing UNUSEDPARAM rule': '\n'.join(l for l in text.splitlines() if 'UNUSEDPARAM' not in l) + '\n',
            'extra rule': text + f'lint_off -rule WIDTH -file {rel}\n',
            'rule without -rule': text + f'lint_off -file {rel}\n',
            'other file': text.replace('n2l_pkg.sv', 'n2l_vga_ram.sv'),
            'missing verilator_config': text.replace('`verilator_config\n', ''),
            'lint_on present': text + 'lint_on -rule UNUSEDPARAM\n',
        }
        for name, bad in cases.items():
            with self.subTest(case=name):
                self.assertNotEqual(bad, text, 'mutation did not apply')
                with self.assertRaises(AssertionError):
                    check_cached_lint_control(bad)

    def test_cached_rom_fixture_image_is_tracked_exact_and_pinned_in_the_plusarg_fixture(self):
        import subprocess
        sys.path.insert(0, str(ROOT/'tools/build'))
        import rom_image
        image = ROOT/'src/nand2linux/dv/other/rom_images/n2l_boot_rom_fixture.hex'
        tracked = subprocess.run(['git', 'ls-files', '--', image.relative_to(ROOT).as_posix()],
                                 cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(tracked, [image.relative_to(ROOT).as_posix()])
        text = rom_image.read_text_exact(image)
        generated = rom_image.fixture_image(128, 256)
        self.assertEqual(text, rom_image.format_hex_text(generated))
        rom_image.parse_hex_text(text, 128, 256)
        fixture = (ROOT/'src/nand2linux/dv/other/n2l_boot_rom_plusarg_fixture.sv').read_text()
        self.assertIn(f"ROW_FIRST = 128'h{generated.words[0]:032x}", fixture)
        self.assertIn(f"ROW_LAST  = 128'h{generated.words[255]:032x}", fixture)
        # The composed cached fixture and the loader target select the same bare image names.
        targets = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)
        self.assertEqual(targets['n2l_boot_rom_contract'].runtime_inputs, (image.relative_to(ROOT).as_posix(),))
        self.assertIn('.BOOT_ROM_HEX_NAME ("n2l_boot_rom_fixture.hex")',
                      (ROOT/'src/nand2linux/dv/other/n2l_boot_rom_fixture.sv').read_text())
        retained = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)
        self.assertNotIn('n2l_board_memory_contract', retained)

    def test_image_parameter_forwarding_is_pinned_per_profile(self):
        # Cached: cached top.BOOT_ROM_HEX_NAME -> soc -> cached boot rom -> n2a_rom.INIT_FILE
        sys.path.insert(0, str(ROOT/'src/nand2linux/tools'))
        import n2l_quartus as quartus
        # Only the current canonical board ROM chain remains selectable.
        qsf = ROOT/'src/nand2linux/fpga/n2l_de2_115.qsf'
        sources = quartus._qsf_rows(qsf.read_text(), qsf.parent)[0]
        cmodules = quartus._modules({s: (ROOT/s).read_text() for s in sources})
        self.assertEqual(quartus.check_instance_chain('u_n2l_soc.gen_boot_rom.u_n2l_boot_rom.u_rom', 'n2l_de2_115',
                                                      'BOOT_ROM_HEX_NAME', cmodules)[:2], ('n2l_boot_rom', 'u_rom'))
        owner = json.loads((ROOT/'src/nand2linux/cfg/de2_115.json').read_text())
        self.assertEqual(list(owner['rom_images']), ['u_n2l_soc.gen_boot_rom.u_n2l_boot_rom.u_rom'])

    def test_cached_backend_selection_rejects_both_and_neither(self):
        # Adverse: the pair rule fails closed on both files, neither file (on
        # one side or on both sides while the consumer remains), a portable
        # file leaking into the QSF, a missing or misplaced common member, an
        # Intel file without a consumer, and the DV stub in the QSF.
        targets = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)
        registry = list(targets['n2l_loader_smoke'].sources)
        qsf = self._cached_qsf_sources()
        check_cached_backend_selection(registry, qsf)  # the real closure passes
        sync, sync_intel = 'src/common/rtl/n2a_sync_ram.sv', 'src/common/rtl/n2a_sync_ram_intel.sv'
        held = 'src/common/rtl/n2a_sync_ram_held.sv'
        dc, dc_intel = 'src/common/rtl/n2a_sdp_ram_dc_portable.sv', 'src/common/rtl/n2a_sdp_ram_dc_intel.sv'

        def swap(seq, a, b):
            seq = list(seq); i, j = seq.index(a), seq.index(b); seq[i], seq[j] = seq[j], seq[i]; return seq
        qsf_cases = {
            'both backends in QSF': qsf + [sync],
            'neither backend in QSF': [s for s in qsf if s != sync_intel],
            'portable instead of Intel': [(dc if s == dc_intel else s) for s in qsf],
            'wrapper missing from QSF': [s for s in qsf if s != held],
            'common member out of order in QSF': swap(qsf, sync_intel, held),
            'project member out of order in QSF': swap(qsf, 'src/nand2linux/rtl/other/n2l_bus.sv',
                                                       'src/nand2linux/rtl/other/n2l_soc.sv'),
            'Intel file without a registry consumer': qsf + ['src/common/rtl/n2a_rom_intel.sv'],
            'DV stub in QSF': qsf + ['src/common/dv/memory/n2a_altsyncram_port_stub.sv'],
            'board-only extra missing': [s for s in qsf if not s.endswith('n2l_de2_115_pll.sv')],
        }
        for name, bad_qsf in qsf_cases.items():
            with self.subTest(case=name), self.assertRaises(AssertionError):
                check_cached_backend_selection(registry, bad_qsf)
        registry_cases = {
            'both backends in registry': (registry + [sync_intel], qsf),
            'registry portable without QSF Intel': (registry + ['src/common/rtl/n2a_rom_portable.sv'], qsf),
            'sync backend removed on both sides while the VGA consumer remains':
                ([s for s in registry if s != sync], [s for s in qsf if s != sync_intel]),
            'DC backend removed on both sides while the VGA consumer remains':
                ([s for s in registry if s != dc], [s for s in qsf if s != dc_intel]),
            'SDP backend removed on both sides while the cache array consumer remains':
                ([s for s in registry if s != 'src/common/rtl/n2a_sdp_ram_portable.sv'],
                 [s for s in qsf if s != 'src/common/rtl/n2a_sdp_ram_intel.sv']),
            'held wrapper removed on both sides while the VGA consumer remains':
                ([s for s in registry if s != held], [s for s in qsf if s != held]),
            'common member out of order in registry': (swap(registry, sync, held), qsf),
        }
        for name, (bad_registry, bad_qsf) in registry_cases.items():
            with self.subTest(case=name), self.assertRaises(AssertionError):
                check_cached_backend_selection(bad_registry, bad_qsf)


# One entry per common memory contract: (portable file, Intel file). The
# simulation registry lists exactly the portable file of every contract it
# uses; the QSF lists exactly the Intel file of those same contracts and no
# other pair member. Backend-neutral common files appear in both.
COMMON_MEMORY_PAIRS = (
    ('src/common/rtl/n2a_sync_ram.sv', 'src/common/rtl/n2a_sync_ram_intel.sv'),
    ('src/common/rtl/n2a_sdp_ram_portable.sv', 'src/common/rtl/n2a_sdp_ram_intel.sv'),
    ('src/common/rtl/n2a_sdp_ram_dc_portable.sv', 'src/common/rtl/n2a_sdp_ram_dc_intel.sv'),
    ('src/common/rtl/n2a_tdp_ram_portable.sv', 'src/common/rtl/n2a_tdp_ram_intel.sv'),  # n2l_hostwin byte planes
    ('src/common/rtl/n2a_rom_portable.sv', 'src/common/rtl/n2a_rom_intel.sv'),
)
PORTABLE_TO_INTEL = dict(COMMON_MEMORY_PAIRS)
DV_STUB = 'src/common/dv/memory/n2a_altsyncram_port_stub.sv'
# Contracts the cached product closure must carry because a real consumer
# composes them (n2l_vga_ram: held bus lanes over n2a_sync_ram plus
# n2a_sdp_ram_dc pixel replicas; n2l_cache_array: n2a_sdp_ram).
# Removing one on both sides is a defect.
CACHED_REQUIRED_PORTABLE = {'src/common/rtl/n2a_sync_ram.sv', 'src/common/rtl/n2a_sdp_ram_dc_portable.sv',
                            'src/common/rtl/n2a_sdp_ram_portable.sv', 'src/common/rtl/n2a_rom_portable.sv'}
CACHED_REQUIRED_NEUTRAL = {'src/common/rtl/n2a_sync_ram_held.sv'}
CACHED_QSF_ONLY = (
    'src/nand2linux/rtl/other/n2l_de2_115_pll.sv',
    'src/nand2linux/rtl/other/n2l_de2_115.sv',
    'src/nand2linux/rtl/ls/n2l_boot_dma_pkg.sv',
    'src/nand2linux/rtl/ls/n2l_boot_types_pkg.sv',
    # FAST-profile MC50 crossing modules; ratio1 registry closures elaborate them out (#362).
    'src/nand2linux/rtl/ls/n2l_memory_phase.sv',
    'src/nand2linux/rtl/ls/n2l_mc_sdram_crossing.sv',
    'src/nand2linux/rtl/ls/n2l_sdram_crossing.sv',
    *('src/nand2linux/rtl/ls/' + name + '.sv' for name in (
        'n2l_boot_dma_manifest_check', 'n2l_boot_dma_epoch',
        'n2l_boot_dma_manifest_rx', 'n2l_boot_dma_dispatch',
        'n2l_boot_dma_status', 'n2l_boot_dma_replies',
        'n2l_boot_dma_verify', 'n2l_boot_dma_readback',
        'n2l_boot_dma_release',
        'n2l_boot_dma_write_check', 'n2l_boot_dma_rx',
        'n2l_boot_dma_writer', 'n2l_boot_dma_scan',
        'n2l_boot_sdram_mux', 'n2l_boot_dma_engine')),
    'src/nand2linux/rtl/other/n2l_boot_dma_board.sv',
    'src/nand2linux/rtl/other/n2l_boot_uart_handoff.sv',
)
# DV-only Verilator control file of the focused cached VGA RAM target: exactly
# two package-scoped exceptions (cached/DV.md "Cached VGA RAM contract").
CACHED_UNIT_LINT = 'src/nand2linux/dv/other/n2l_unit_lint.v'
HALT_LINT = 'src/nand2linux/dv/platform/n2l_halt_lint.v'
# Membership is bound to (registry, target), never to a bare target name; only the canonical
# n2l_linux_extensions target in targets.json lists the control.
HALT_LINT_REGISTRY = 'targets.json'
# n2l_ps2_soc_fault is one more oracle over the identical halt closure (same sources, top, clock,
# seed, visibility), so it lists the same control first; the control body itself is frozen (see below).
HALT_LINT_TARGETS = tuple((HALT_LINT_REGISTRY, t) for t in ('n2l_halt_regression', 'n2l_linux_extensions', 'n2l_platform_registers', 'n2l_linux_shell', 'n2l_linux_rom_shell', 'n2l_g2_cache_events', 'n2l_ps2_soc_fault', 'n2l_warm_reset_soc', 'n2l_warm_reset_soc_stalls'))
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_canonical_baremetal'),
                      (HALT_LINT_REGISTRY, 'n2l_canonical_m_vectors'))
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_canonical_csr_vectors'),)
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_canonical_trap_vectors'),)
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_branch_predict'),)
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_canonical_compiled_checkpoint'),)
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_atomic_encoding_vectors'),)
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_software_console'),)
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_interrupt_take'),)
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_vipt_ipc'),)
# The store-miss SoC oracle (#176): the identical halt closure and top under its own seed and
# explicit 16 KiB cache geometry parameters
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_store_miss_soc'),)
# The donut SoC perf workload: the identical halt closure under its own seed and cycle bound
HALT_LINT_TARGETS += ((HALT_LINT_REGISTRY, 'n2l_donut_soc'),)
STORE_MISS_PARAMETERS = {'ICACHE_SET_ADRS_WIDTH': 8, 'ICACHE_WAY_WIDTH': 2,
                         'DCACHE_SET_ADRS_WIDTH': 8, 'DCACHE_WAY_WIDTH': 2}
HALT_LINT_TARGET_NAMES = tuple(t for _, t in HALT_LINT_TARGETS)
# The performance-analysis SoC targets (#221) list the halt control first, then the perf
# control (and the 4 KiB profile's control), then the halt closure and the perf monitors
PERF_SOC_LINT = 'src/nand2linux/dv/performance/n2l_perf_lint.v'
PERF_SOC_4K_LINT = 'src/nand2linux/dv/performance/n2l_perf_4k_lint.v'
FAST_HALT_TARGET_NAMES = ('n2l_linux_extensions_fast', 'n2l_linux_shell_fast',
                          'n2l_warm_reset_soc_fast', 'n2l_warm_reset_soc_stalls_fast')
FAST_MEMORY_CONTROL = 'src/nand2linux/dv/memory/n2l_sdram_fast_lint.v'
PERF_SOC_TARGET_NAMES = ('n2l_perf_linux', 'n2l_perf_linux_4k', 'n2l_perf_linux_off', 'n2l_perf_directed')
MC_VIRTUAL_SOURCE_CASES = {
    'n2l_mc_virtual_source': 'virtual_source_operations',
    'n2l_mc_virtual_source_negative': 'virtual_source_offphase_negative',
    'n2l_mc_virtual_source_short_negative': 'virtual_source_short_hold_negative',
    'n2l_mc_virtual_held_fill': 'virtual_source_held_fill',
}
PERF_SOC_SOURCES = tuple('src/nand2linux/dv/performance/' + name + '.sv' for name in (
    'n2l_perf_pkg', 'n2l_perf_count', 'n2l_perf_hist', 'n2l_perf_burst', 'n2l_perf_handshake',
    'n2l_perf_occupancy', 'n2l_perf_bank', 'n2l_perf_recent', 'n2l_perf_cpi', 'n2l_perf_ifetch',
    'n2l_perf_dside', 'n2l_perf_mem', 'n2l_perf_core', 'n2l_perf_xlate', 'n2l_perf_fixture'))
# The two declared warm-reset oracles use seed88; sharing HDL does not change
# their deterministic stimulus seed to the halt oracle's seed85.
WARM_HALT_TARGET_NAMES = ('n2l_warm_reset_soc', 'n2l_warm_reset_soc_stalls')
WARM_SOC_LINT = 'src/nand2linux/dv/reset/n2l_warm_soc_lint.v'
WARM_SOC_LINT_SHA256 = 'f1daf5c7681ed776d6b4bfbf08e684fabbe1d8c628c9060785f491889c0e4ddd'
# The warm closure includes n2l_hostbridge_pkg, n2l_uart_mux and n2l_hostbridge, n2l_ps2 (inject
# port) and n2l_soc (mux/bridge instances, bridge-first host port select).
WARM_SOC_CLOSURE_SHA256 = 'c459683e5cb466f63aeba4c1fac22bf5f8ba5656b0f23766da733c271d64e033'
# The board-only Virtual JTAG wrapper is a common module (src/common/rtl); it is the one
# common QSF extra, so the project-only comparison below filters it out.
CACHED_QSF_ONLY += ('src/common/rtl/n2a_jtag_virtual.sv',)


def check_halt_peer_contract(name, target, halt):
    """Non-ROM peer metadata only; does not admit diagnostics or repin ROM."""
    assert name in HALT_LINT_TARGET_NAMES and name != 'n2l_linux_rom_shell', name
    expected = list(halt.sources)
    if name == 'n2l_software_console':
        expected.insert(1, 'src/nand2linux/dv/input/n2l_software_console_lint.v')
        expected.append('src/nand2linux/dv/input/n2l_software_console_fixture.sv')
        assert list(target.sources) == expected
        assert (target.top,target.clock_hz,target.default_seed,target.public_depth) == (
            'n2l_software_console_fixture',25000000,74,1)
        return
    if name == 'n2l_store_miss_soc':
        assert list(target.sources) == expected, name
        assert (target.top, target.clock_hz, target.default_seed, target.public_depth, dict(target.parameters)) == (
            halt.top, halt.clock_hz, 175, halt.public_depth, STORE_MISS_PARAMETERS), name
        return
    if name == 'n2l_donut_soc':
        assert list(target.sources) == expected, name
        assert (target.top, target.clock_hz, target.default_seed, target.public_depth) == (
            halt.top, halt.clock_hz, 1, halt.public_depth), name
        return
    if name in WARM_HALT_TARGET_NAMES:
        expected.insert(1, WARM_SOC_LINT)
    assert list(target.sources) == expected, name
    seed = 88 if name in WARM_HALT_TARGET_NAMES else 85
    assert (target.top, target.clock_hz, target.default_seed, target.public_depth) == (
        halt.top, halt.clock_hz, seed, halt.public_depth), name


def check_fast_target_admission(name, target):
    # Preserve the existing controls; dedicated #361 guard binds the exact
    # new consumer configurations and complete HDL/header/control closure.
    from src.nand2linux.tools.tests.test_sdram_fast_lint import check, MANIFEST
    raw = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
    check(raw, lambda path:(ROOT/path).read_bytes(), json.loads(MANIFEST.read_text()))
    expected = build.load_targets(ROOT/'src/nand2linux/cfg/targets.json', ROOT)[name]
    assert target == expected, name


def check_perf_soc_admission(name, target, halt):
    """Exact control order and closure of a performance-analysis SoC target."""
    assert name in PERF_SOC_TARGET_NAMES, name
    controls = [HALT_LINT, PERF_SOC_LINT, FAST_MEMORY_CONTROL] + ([PERF_SOC_4K_LINT] if name == 'n2l_perf_linux_4k' else [])
    hdl = list(halt.sources[1:])
    hdl.remove('src/nand2linux/rtl/ls/n2l_mc_crossing.sv')
    hdl.insert(hdl.index('src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv'),
               'src/nand2linux/rtl/ls/n2l_sdram_crossing.sv')
    hdl.insert(hdl.index('src/nand2linux/rtl/ls/n2l_sdram_crossing.sv'),
               'src/nand2linux/rtl/ls/n2l_mc_crossing.sv')
    hdl.insert(hdl.index('src/nand2linux/rtl/ls/n2l_mc_crossing.sv'),
               'src/nand2linux/rtl/ls/n2l_memory_phase.sv')
    hdl.insert(hdl.index('src/nand2linux/rtl/ls/n2l_sdram_crossing.sv') + 1,
               'src/nand2linux/rtl/ls/n2l_mc_sdram_crossing.sv')
    assert list(target.sources) == controls + hdl + list(PERF_SOC_SOURCES), name
    check_fast_target_admission(name, target)


def check_mc_virtual_source_admission(name, target, targets):
    """Four exact simulation producer oracles over the performance SoC."""
    assert name in MC_VIRTUAL_SOURCE_CASES, name
    assert list(target.sources[:3]) == [HALT_LINT, PERF_SOC_LINT, FAST_MEMORY_CONTROL]
    assert target.sources == targets['n2l_perf_linux'].sources, name
    assert (target.top, target.clock_hz, target.default_seed, target.max_cycles,
            target.public_depth, target.timeout_seconds, target.timescale) == (
        'n2l_perf_fixture', 25000000, 221, 12000, 1, 600, '1ns/1ps'), name
    assert (target.test_module, target.testcase) == (
        'src.nand2linux.dv.platform.test_virtual_cpu_source', MC_VIRTUAL_SOURCE_CASES[name])
    expected_parameters = {'SDRAM_FAST': 1}
    if name == 'n2l_mc_virtual_held_fill':
        expected_parameters['MC_BACKPRESSURE_STUDY'] = 1
    assert dict(target.parameters) == expected_parameters, name
    assert not target.defines and not target.runtime_inputs, name
    check_fast_target_admission(name, target)


def check_warm_soc_admission(targets, read_bytes):
    """Exact two-target companion and ordered HDL/header binding, fail closed."""
    assert hashlib.sha256(read_bytes(WARM_SOC_LINT)).hexdigest() == WARM_SOC_LINT_SHA256
    assert hashlib.sha256(read_bytes(HALT_LINT)).hexdigest() == HALT_LINT_SHA256
    for name, target in targets.items():
        if name in ('n2l_warm_reset_soc_fast', 'n2l_warm_reset_soc_stalls_fast'):
            check_fast_target_admission(name, target)
            continue
        if name not in WARM_HALT_TARGET_NAMES:
            assert WARM_SOC_LINT not in target.sources, name
            continue
        check_halt_peer_contract(name, target, targets['n2l_halt_regression'])
        assert (target.top, target.clock_hz, target.default_seed, target.public_depth) == (
            'n2l_halt_fixture', 25000000, 88, 1), name
        paths = list(target.sources[2:]) + ['src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh']
        bindings = [[p, hashlib.sha256(read_bytes(p)).hexdigest()] for p in paths]
        assert hashlib.sha256(json.dumps(bindings, separators=(',', ':')).encode()).hexdigest() == WARM_SOC_CLOSURE_SHA256
    assert set(WARM_HALT_TARGET_NAMES) <= set(targets)


# The ROM inventory (227 raw / 200 unique subjects) is matched exactly, including line, column and
# multiplicity, with explicit idle PS2 bindings only. Shared halt forms cover 199 identities; the
# companion matches the exact ROM reset net. The halt control carries TIMESCALEMOD waivers for the
# UART host bridge sources (n2l_hostbridge_pkg, n2l_uart_mux, n2l_hostbridge), n2l_hostwin and the
# n2a_tdp_ram byte planes (205 rules, 410 lint_off lines); n2l_pkg line 18 records the memory-map
# description digest.
ROM_LINT = 'src/nand2linux/dv/platform/n2l_rom_shell_lint.v'
ROM_LINT_SHA256 = '807722b341ec59ad28445ed0c1a9493da17b980580ec0e9f2f82461cf9f0099d'
ROM_LINT_CLOSURE_SHA256 = '4e68664c34264857c612c01a9c2c4367d5d24f211d92c535382fa36bd63a9596'
HALT_LINT_SHA256 = '3f38cb75bb06bcc600107d21a1325a50ac60fbdaca0fe359a6b5aca40dca0758'
HALT_LINT_BODY_SHA256 = '4a6eee1b67ddc8f3f8a5f2c725402fcd028f282bc79f16131c214da180179f20'
HALT_LINT_RULES, HALT_LINT_LINES = 163, 326
HALT_LINT_LINE_RE = re.compile(r'^lint_off -rule ([A-Z][A-Z0-9_]*) -file "([^"*]+|\*/[^"*]+)" -match "\*([^"*?]*)\*"$')


def check_rom_admission(targets, read):
    assert {name for name, target in targets.items() if ROM_LINT in target.sources} == {'n2l_linux_rom_shell'}
    target = targets['n2l_linux_rom_shell']
    halt = targets['n2l_halt_regression']
    assert list(target.sources) == [HALT_LINT, ROM_LINT] + list(halt.sources[1:]) + ['src/nand2linux/dv/platform/n2l_rom_shell_fixture.sv']
    assert (target.top, target.clock_hz, target.default_seed, target.public_depth,
            target.timeout_seconds, target.max_cycles, target.test_module, target.testcase,
            target.defines, target.runtime_inputs, target.timescale) == (
        'n2l_rom_shell_fixture', 25000000, 85, 1, 2100, 300000000,
        'src.nand2linux.dv.platform.test_linux_rom_shell', 'canonical_rom_filesystem_shell', (), (), '1ns/1ps')
    assert hashlib.sha256(read(HALT_LINT)).hexdigest() == HALT_LINT_SHA256
    assert hashlib.sha256(read(ROM_LINT)).hexdigest() == ROM_LINT_SHA256
    paths = list(target.sources[2:]) + ['src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh']
    bindings = [[p, hashlib.sha256(read(p)).hexdigest()] for p in paths]
    assert hashlib.sha256(json.dumps(bindings, separators=(',', ':')).encode()).hexdigest() == ROM_LINT_CLOSURE_SHA256


def check_halt_lint_control(text):
    """Exact grammar and shape of the halt-regression control file (fail-closed)."""
    lines = text.split('\n')
    assert lines[-1] == '', 'file must end with a newline'
    config_seen = False
    rules = {}
    for raw in lines[:-1]:
        if raw.startswith('//'):
            assert not config_seen, 'comments only before `verilator_config'
            continue
        if raw == '`verilator_config':
            assert not config_seen, 'one `verilator_config'
            config_seen = True
            continue
        assert config_seen, 'lint_off before `verilator_config'
        m = HALT_LINT_LINE_RE.match(raw)
        assert m, f'line outside the exact grammar: {raw[:80]!r}'
        rule, form, message = m.groups()
        rel = form[2:] if form.startswith('*/') else form
        assert rel.startswith('src/') and rel.endswith('.sv'), f'file pattern must be a repository .sv path: {form}'
        rules.setdefault((rule, rel, message), []).append(form)
    assert config_seen, 'missing `verilator_config'
    for (rule, rel, message), forms in rules.items():
        assert sorted(forms) == sorted([rel, '*/' + rel]), f'rule must appear exactly once per path form: {(rule, rel, message)}'
    assert len(rules) == HALT_LINT_RULES, len(rules)
    body = '\n'.join(l for l in lines if l.startswith('lint_off')) + '\n'
    assert body.count('\n') == HALT_LINT_LINES
    assert hashlib.sha256(body.encode()).hexdigest() == HALT_LINT_BODY_SHA256, 'lint_off body differs from the reviewed proposal'
    return rules
# Focused cached unit targets that compile the full package with a small top.
G5_TARGET_NAMES = (
    'n2l_vga_scanout',
    'n2l_vga_palette',
    'n2l_vga_runtime_disabled',
    'n2l_vga_structural_disabled',
    'n2l_vga_color_before7',
    'n2l_vga_color_after19',
    'n2l_vga_disable_before19',
    'n2l_vga_enable_after7',
    'n2l_vga_reset_reacquire',
)
# Cached unit targets that list the cache-monitor control second, between the unit control and
# n2l_pkg (exactly these; any other cached unit target keeps n2l_pkg second). Each needs both
# controls: the unit control alone covers its 16 n2l_sdram_pkg UNUSEDPARAM diagnostics, the
# cache-monitor control alone covers 10 D-cache composition diagnostics, 310 are covered by both
# (strict inventory at 1ce8014, 0 uncovered).
PMON_CACHE_LINT = 'src/nand2linux/dv/pmon/n2l_pmon_cache_lint.v'
PERF_MEM_DUMP_LINT = 'src/nand2linux/dv/performance/n2l_perf_mem_dump_lint.v'
# Exact #362 compositions: the three fixture controls precede the unchanged
# package control; crossing-only compositions use the package control first.
MC50_UNIT_PREFIXES = {
    'n2l_mc_response_reset': 'src/nand2linux/dv/memory/n2l_mc_response_reset_lint.v',
    'n2l_mc50_feasibility': 'src/nand2linux/dv/memory/n2l_mc50_lint.v',
    'n2l_mc50_phase_negative': 'src/nand2linux/dv/memory/n2l_mc50_lint.v',
    'n2l_mc50_pulse_negative': 'src/nand2linux/dv/memory/n2l_mc50_lint.v',
    'n2l_mc50_owner': 'src/nand2linux/dv/memory/n2l_mc50_owner_lint.v',
    'n2l_mc50_owner_stale_idle_negative': 'src/nand2linux/dv/memory/n2l_mc50_owner_lint.v',
    'n2l_mc50_warm': 'src/nand2linux/dv/reset/n2l_mc50_warm_lint.v',
    'n2l_mc50_warm_delayed_negative': 'src/nand2linux/dv/reset/n2l_mc50_warm_lint.v',
}
MC_CROSS_UNIT_TARGETS = (
    'n2l_mc_cross_device_forward', 'n2l_mc_cross_enable_negative',
    'n2l_mc_cross_fill_capacity', 'n2l_mc_cross_forward_capacity',
    'n2l_mc_cross_forward_channels', 'n2l_mc_cross_merge_hold',
    'n2l_mc_cross_physical_negative', 'n2l_mc_cross_preinit',
    'n2l_mc_cross_preinit_lost_negative', 'n2l_mc_cross_ungated_negative',
    'n2l_mc_cross_word_credits', 'n2l_mc_cross_word_raw_negative',
    'n2l_mc_cross_word_uncredited_negative',
)
PMON_CACHED_UNIT_TARGETS = {
    # all three compose n2l_dcache_mc_fixture: the D-cache (cache-monitor waivers) over the
    # queued MC and its n2l_sdram_pkg (unit-control waivers)
    'n2l_dcache_mc_composed': 'issue 175 D-cache and MC ownership and byte scoreboard (#176)',
    'n2l_dcache_mc_full_wb': 'issue 175 full MC write buffer and dirty replacement (#176)',
    'n2l_dcache_fence_clean': 'issue 241 fence.i D-cache clean through the MC (#280)',
}
CACHED_UNIT_LINT_TARGETS = tuple(('targets.json', t) for t in
                                 ('n2l_vga_ram_contract', 'n2l_boot_rom_contract', 'n2l_boot_rom_record',
                                  'n2l_boot_rom_plusarg',
                                  'n2l_boot_dma_manifest', 'n2l_boot_dma_epoch',
                                  'n2l_boot_dma_write_check',
                                  'n2l_boot_dma_rx', 'n2l_boot_dma_writer',
                                  'n2l_mem_ctrl_witness', 'n2l_boot_sdram_mux',
                                  'n2l_warm_reset_contract', 'n2l_sdram_warm_engine',
                                  'n2l_uart_observed_overrun', 'n2l_uart_exact_2m_16550',
                                  'n2l_uart_exact_2m_phy_stream', 'n2l_uart_exact_2m_phy_duplex_seed',
                                  'n2l_uart_exact_2m_16550_stream', 'n2l_uart_irq_registered',
                                  'n2l_uart_diag',
                                  # DE2-115 25 MHz twins and clock-derived checks
                                  'n2l_uart_exact_2m_16550_25mhz',
                                  'n2l_uart_16550_500k_25mhz', 'n2l_boot_dma_rx_gap_25m',
                                  'n2l_clint_divide',
                                  # Memory-controller unit compositions (#176): the same
                                  # n2l_pkg/n2l_sdram_pkg constant exemptions, re-qualified by
                                  # strict inventory (#203)
                                  'n2l_mc_bounded_read_classes', 'n2l_mc_full_writeback_forward',
                                  'n2l_mc_mixed_classes', 'n2l_mc_partial_write_order',
                                  'n2l_mc_queued_owners', 'n2l_perf_mem_dump') + G5_TARGET_NAMES
                                  + MC_CROSS_UNIT_TARGETS + tuple(MC50_UNIT_PREFIXES)
                                  + tuple(PMON_CACHED_UNIT_TARGETS))
CACHED_UNIT_LINT_TARGET_NAMES = tuple(t for _, t in CACHED_UNIT_LINT_TARGETS)
# Two exact -file patterns per exemption: the repository-relative path the native
# compile passes, and the slash-bound absolute suffix the cocotb driver passes.
CACHED_PKG_FILE_RELATIVE = '"src/nand2linux/rtl/core/n2l_pkg.sv"'
CACHED_PKG_FILE_ABSOLUTE = '"*/src/nand2linux/rtl/core/n2l_pkg.sv"'
CACHED_PKG_FILE_PATTERNS = (CACHED_PKG_FILE_RELATIVE, CACHED_PKG_FILE_ABSOLUTE)
CACHED_SDRAM_PKG_FILE_PATTERNS = ('"src/nand2linux/rtl/ls/n2l_sdram_pkg.sv"', '"*/src/nand2linux/rtl/ls/n2l_sdram_pkg.sv"')
CACHED_UNUSEDSIGNAL_MATCHES = (
    '"*Bits of function variable are not used: \'access\'[67:36,31:0]*"',
    '"*Bits of signal are not used: \'access\'[67:36,31:0]*"',
)


def check_cached_lint_control(text):
    """Fail closed unless the control file is `verilator_config followed by
    exactly eight lint_off rules: UNUSEDPARAM confined to the cached package
    file (relative pattern, then slash-bound absolute pattern), and
    UNUSEDSIGNAL confined to that file AND to the two Verilator wordings of
    the one exact subject/bit-range, again for both path forms. No other
    directive, no lint_on, no wider file or message, no single-glob shortcut."""
    lines = [l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith('//')]
    assert lines and lines[0] == '`verilator_config', 'control file must start with `verilator_config'
    rules = lines[1:]
    expected = [f'lint_off -rule UNUSEDPARAM -file {pattern}' for pattern in CACHED_PKG_FILE_PATTERNS]
    for pattern in CACHED_PKG_FILE_PATTERNS:
        for match in CACHED_UNUSEDSIGNAL_MATCHES:
            expected.append(f'lint_off -rule UNUSEDSIGNAL -file {pattern} -match {match}')
    expected += [f'lint_off -rule UNUSEDPARAM -file {pattern}' for pattern in CACHED_SDRAM_PKG_FILE_PATTERNS]
    assert rules == expected, f'control rules differ from the eight exact exemptions:\n{rules}\n{expected}'
    assert not any(l.startswith('lint_on') for l in rules)
    # Path-form coverage: together the -file patterns match the package path
    # exactly as each builder flow hands it to Verilator (native: repository-
    # relative; cocotb: resolved absolute) and no other path.
    import fnmatch
    patterns = [pattern.strip('"') for pattern in CACHED_PKG_FILE_PATTERNS]
    package = 'src/nand2linux/rtl/core/n2l_pkg.sv'
    for form in (package, str(ROOT/package), '/abs/elsewhere/' + package):
        assert any(fnmatch.fnmatchcase(form, pattern) for pattern in patterns), f'control file does not cover {form}'
    sdram_patterns = [pattern.strip('"') for pattern in CACHED_SDRAM_PKG_FILE_PATTERNS]
    sdram_pkg = 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv'
    for form in (sdram_pkg, str(ROOT/sdram_pkg)):
        assert any(fnmatch.fnmatchcase(form, pattern) for pattern in sdram_patterns), f'control file does not cover {form}'
    assert not any(fnmatch.fnmatchcase(sdram_pkg, pattern) for pattern in patterns), 'core package rules must not cover the SDRAM package'
    assert not any(fnmatch.fnmatchcase('src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv', pattern) for pattern in sdram_patterns)
    assert not any(fnmatch.fnmatchcase('notsrc/nand2linux/rtl/ls/n2l_sdram_pkg.sv', pattern) for pattern in sdram_patterns)
    for other in ('notsrc/nand2linux/rtl/core/n2l_pkg.sv', 'evilsrc/nand2linux/rtl/core/n2l_pkg.sv',
                  '/abs/notsrc/nand2linux/rtl/core/n2l_pkg.sv',
                  'src/nand2linux/dv/retained/core/n2l_pkg.sv', 'src/nand2linux/rtl/other/n2l_boot_rom.sv',
                  'src/common/rtl/n2a_rom_portable.sv', 'src/nand2linux/dv/other/n2l_boot_rom_plusarg_fixture.sv',
                  'src/nand2linux/rtl/core/n2l_pkg.svh', package + '.bak'):
        assert not any(fnmatch.fnmatchcase(other, pattern) for pattern in patterns), f'control file scope leaks to {other}'


def check_cached_backend_selection(registry_sources, qsf_sources):
    """Fail closed unless the QSF is exactly the ordered product closure of the
    simulation registry with every portable backend replaced by its Intel
    file, plus the explicitly pinned board-only modules, and the closure carries the
    contracts the cached VGA RAM consumer requires."""
    registry = list(registry_sources)
    qsf = list(qsf_sources)
    assert DV_STUB not in qsf and DV_STUB not in registry, 'DV port stub in a product closure'
    assert not any('/dv/' in s for s in qsf), 'DV source in the QSF'
    registry_set, qsf_set = set(registry), set(qsf)
    for portable, intel in COMMON_MEMORY_PAIRS:
        assert not ({portable, intel} <= registry_set), f'both backends in registry: {portable}'
        assert not ({portable, intel} <= qsf_set), f'both backends in QSF: {portable}'
        assert intel not in registry_set, f'Intel backend in the simulation registry: {intel}'
        assert portable not in qsf_set, f'portable backend in the QSF: {portable}'
    missing = (CACHED_REQUIRED_PORTABLE | CACHED_REQUIRED_NEUTRAL) - registry_set
    assert not missing, f'cached VGA consumer requires {sorted(missing)} in the simulation registry'
    # Full ordered closure: product registry (no DV sources) with substitution
    # must equal the QSF minus the pinned board-only extras, in order.
    product = [s for s in registry if not s.startswith('src/nand2linux/dv/')]
    expected_qsf = [PORTABLE_TO_INTEL.get(s, s) for s in product]
    extras = [s for s in qsf if s not in set(expected_qsf)]
    assert extras == list(CACHED_QSF_ONLY), f'QSF extras beyond the board-only modules: {extras}'
    ordered = [s for s in qsf if s in set(expected_qsf)]
    assert ordered == expected_qsf, (
        'QSF closure is not the substituted registry order; first difference at '
        + next((f'{i}: qsf={a} registry={b}' for i, (a, b) in enumerate(zip(ordered, expected_qsf)) if a != b),
               f'length {len(ordered)} vs {len(expected_qsf)}'))


if __name__ == '__main__':
    unittest.main()
