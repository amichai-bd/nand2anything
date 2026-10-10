"""Loader-only217-site disposition: exact control, closure and target guards."""
import copy
import hashlib
import json
from pathlib import Path
import re
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/fpga/n2l_loader_lint.v'
# The control carries TIMESCALEMOD waivers for the UART host bridge sources (n2l_hostbridge_pkg,
# n2l_uart_mux, n2l_hostbridge), the shared host window (n2l_hostwin, right after n2l_hostbridge.sv)
# and its n2a_tdp_ram byte planes (after n2a_sdp_ram_portable.sv); the companion has no such waivers.
CONTROL_SHA = '3066968d4351f265566258d500910a4a9af21bd032b2d27d1b003c074f69cb4b'
# The strict inventory has 219 raw subjects (192 unique) with the default-disabled consumer ports.
# CLOSURE_SHA binds the exact loader closure (55 sources, including the three UART host bridge
# sources, the UART timing, ROM record and default-disabled SoC boot-owner logic). Both strict
# diagnostic controls keep their exact target membership.
CLOSURE_SHA = '0b2ee0b5c2851c9e1fdcb46a789ceee540d4700b2f65f1cfa65f1dec80a8a4b1'
COMPANION = 'src/nand2linux/dv/fpga/n2l_loader_current_lint.v'
COMPANION_SHA = '8dbea9eb4e0ebc7d1de8f4097eb9aba85c6b2911c2a59f9230e0c092dcfed154'
# Kept import-free so the regression recipe stays `unittest discover`; test_jtag_soc_lint owns
# this companion's hash and rules and cross-checks this path.
JTAG_SOC_LINT = 'src/nand2linux/dv/input/n2l_jtag_soc_lint.v'
CASES = {'n2l_loader_smoke': 'cached_loader_smoke',
         'n2l_loader_new_rom_smoke': 'new_rom_loader_smoke',
         'n2l_loader_r_observed_oe': 'loader_r_observed_oe',
         'n2l_loader_w_observed_oe': 'loader_w_observed_oe',
         'n2l_loader_late_r_observed_oe': 'loader_late_r_observed_oe'}
BOOT_CONTROL = 'src/nand2linux/dv/memory/n2l_boot_dma_soc_lint.v'
BOOT_MUX = 'src/nand2linux/rtl/ls/n2l_boot_sdram_mux.sv'
BOOT_FIXTURE = 'src/nand2linux/dv/memory/n2l_boot_dma_soc_fixture.sv'
BOOT_PINS = {
    BOOT_CONTROL: '2860bd1b6bda207614398fbdb6592083b9d46bf9c160652b142cd1adf7915141',
    BOOT_MUX: 'b276c2e2ebf2e907b760728dc5efacdc4d6304ce1209362331a216e1d03c1cf1',
    BOOT_FIXTURE: 'd41fed79e7f68dcab1b9e907fec4bc1883e946858e209bdb4f8c2a53a9e3859d',
    'src/nand2linux/dv/memory/n2l_boot_dma_rom_fixture.sv': '4863fc16f792b92ba1f5a6cd422cb53fb3b09556d8ede9467f54d8ab627ec32d',
    'src/nand2linux/dv/memory/n2l_boot_dma_rom_lint.v': 'ba4c149aa1d557bd1ae83490004226d76000f534e2aa5ac29b5fd058256badb0',
}
PIN_ROM_TARGET_SHA = '34521a28f9a626f95ad83e0f6d2a460514da5ca0f8c09a3e4ea6c59c5df43dda'
# The terminal sequence guard changes the product engine/receiver/epoch closure.
PIN_ROM_CLOSURE_SHA = '8d4106160be51f0a86f6b74f4b4ac45ff0df47de46a9276179dbc34134d43eae'
PIN_ROM_PINS = {
    'src/nand2linux/dv/memory/n2l_boot_dma_pin_rom_fixture.sv': '584fee7182c5ace8ccc4790d5c579b817b59f897c7b5f2f292ea3173d153c854',
    'src/nand2linux/dv/memory/n2l_boot_dma_pin_rom_lint.v':
        'a8220ea777fbc5e2ff4038ee56c16230bf2248f16595552c2db3c7c12948bb14',
}
ROM_UART_TARGET_SHA = 'eb5adc7cb973ea64d9199b8f5606abe216e71b6a3b81bcae0246020e62be9898'
ROM_UART_CLOSURE_SHA = '16820074526595908e1e62baef171ee70738e478d812dac8fee901c747441828'
ROM_UART_PINS = {
    'src/nand2linux/dv/memory/n2l_boot_dma_rom_uart_fixture.sv': '66c624a0277a87dc26671946a3d6d14016e33d536a5723ba94f36a276bfcb34f',
    'src/nand2linux/dv/memory/n2l_boot_dma_rom_uart_lint.v':
        'd0e24e4d218cc2d85f9db0ccafc609befb41481bb0902990e52d7faab4673245',
    'src/nand2linux/dv/other/rom_images/n2l_boot_dma_rom_uart.hex':
        'c471c69a575aecf8166cc04403cb04ee57e0c994064393c0dc6e5304c2622a8c',
}


def check_companion(text):
    assert hashlib.sha256(text.encode()).hexdigest() == COMPANION_SHA
    lines = [line for line in text.splitlines() if line.startswith('lint_off')]
    assert len(lines) == len(set(lines)) == 6
    for a,b in zip(lines[::2],lines[1::2]):
        x,y=shlex.split(a),shlex.split(b)
        assert len(x)==7 and x[1::2]==['-rule','-file','-match']
        assert x[4].startswith('src/') and y==x[:4]+['*/'+x[4]]+x[5:]

def check_control(text):
    assert hashlib.sha256(text.encode()).hexdigest() == CONTROL_SHA
    rules = []
    for line in text.splitlines():
        if line.startswith('//') or line == '`verilator_config':
            continue
        t = shlex.split(line)
        assert len(t) == 7 and t[0] == 'lint_off' and t[1::2] == ['-rule', '-file', '-match']
        assert t[6].startswith('*') and t[6].endswith('*')
        assert '*' not in t[6][1:-1] and '?' not in t[6]
        rules.append((t[2], t[4], t[6]))
    assert len(rules) == len(set(rules)) == 268
    for a,b in zip(rules[::2], rules[1::2]):
        assert a[1].startswith('src/') and a[1].endswith('.sv')
        assert b == (a[0], '*/' + a[1], a[2])
    return rules

def inventoried_bytes(path, data):
    # Only the reviewed assertion-history correction is
    # normalized. Bind its complete bytes first: no arbitrary reset edit passes.
    history = {
        'src/nand2linux/rtl/ls/n2l_tlb.sv': (
            '4ec6f0e8369c554c995e7e6f1816afbb31e479da9a77a4e75ff01e05bf4e91db',
            ('fill_lands',)),
        'src/nand2linux/rtl/ls/n2l_mmu.sv': (
            '9a2bc7e5545c3220bd3638340170649792a864c20ec82d42de70bf7904876df4',
            ('dtlb_fill_Q102H', 'itlb_fill_Q100H')),
    }
    if path in history:
        digest, signals = history[path]
        assert hashlib.sha256(data).hexdigest() == digest
        assert sum(data.count(f'$past(!rst && {s})'.encode()) for s in signals) == 2
        for signal in signals:
            data = data.replace(f'$past(!rst && {signal})'.encode(),
                                f'$past({signal})'.encode())
    return data

def check_target(targets, reader):
    # New fast consumer keeps both existing controls byte-identical; its exact
    # source/config closure is owned by the dedicated #361 admission guard.
    from src.nand2linux.tools.tests.test_sdram_fast_lint import check as check_fast, MANIFEST
    check_fast(targets, reader, json.loads(MANIFEST.read_text()))
    for control in (CONTROL,COMPANION):
        assert {n for n,t in targets.items() if control in t['sources']} == set(CASES) | {'n2l_boot_dma_soc', 'n2l_boot_dma_core_reset', 'n2l_boot_dma_rom', 'n2l_boot_dma_pin_rom', 'n2l_boot_dma_rom_uart', 'n2l_boot_dma_fast_soc',
            # #362 related-clock FAST consumers of the same boot SoC closure.
            'n2l_mc_related_clock_contract', 'n2l_mc_related_clock_negative', 'n2l_mc_related_reset_boundaries'}
    for name,case in CASES.items():
        t = targets[name]
        # 60 plus n2l_mc_read_queue (#176), n2l_ps2_pkg (#273) and n2l_mc_crossing (#362)
        assert t['sources'][:2] == [CONTROL,COMPANION] and len(t['sources']) == len(set(t['sources'])) == 63
        assert [p for p in t['sources'][2:] if not p.endswith('.sv')] == [JTAG_SOC_LINT]
        assert (t['kind'],t['top'],t['test_module'],t['testcase']) == (
            'cocotb','n2l_loader_fixture',
            'src.nand2linux.dv.fpga.test_loader_observed_oe' if name.endswith('_observed_oe')
            else 'src.nand2linux.dv.fpga.test_loader',case)
        assert (t['clock_hz'],t['default_seed'],t['max_cycles'],t['timeout_seconds'],t['public_depth'],t['timescale']) == (
            12500000,85,6000000,300,1,'1ns/1ps')
        assert set(t)=={'kind','description','top','sources','test_module','testcase','clock_hz',
                        'default_seed','max_cycles','timeout_seconds','public_depth','timescale'}
        paths=t['sources'][2:]+['src/common/rtl/macros.vh','src/common/rtl/assertion_macros.vh']
        pins=[[p,hashlib.sha256(inventoried_bytes(p, reader(p))).hexdigest()] for p in paths]
        assert hashlib.sha256(json.dumps(pins,separators=(',',':')).encode()).hexdigest() == CLOSURE_SHA
    check_control(reader(CONTROL).decode())
    check_companion(reader(COMPANION).decode())

def check_boot_dma_target(targets, reader):
    base = copy.deepcopy(targets['n2l_loader_smoke'])
    sources = base['sources']
    sources.insert(1, BOOT_CONTROL)
    sources.insert(sources.index('src/nand2linux/rtl/other/n2l_boot_rom.sv'), BOOT_MUX)
    # The mux's type-only package precedes it (#273)
    sources.insert(sources.index(BOOT_MUX), 'src/nand2linux/rtl/ls/n2l_boot_types_pkg.sv')
    sources[-1] = BOOT_FIXTURE
    sources.insert(-1, 'src/nand2linux/rtl/other/n2l_boot_uart_handoff.sv')
    base.update(description='Synthetic boot DMA line store, drained release, and first CPU retirement through the composed SoC and SDRAM model',
                top='n2l_boot_dma_soc_fixture', timeout_seconds=90,
                test_module='src.nand2linux.dv.memory.test_boot_dma_soc',
                testcase='boot_dma_soc_first_retire', default_seed=223,
                max_cycles=30000)
    assert targets['n2l_boot_dma_soc'] == base
    reset = copy.deepcopy(base)
    reset.update(description='CPU MMIO warm reset after DMA release',
                 test_module='src.nand2linux.dv.memory.test_boot_dma_core_reset',
                 testcase='boot_dma_core_store_rearms', default_seed=253)
    assert targets['n2l_boot_dma_core_reset'] == reset
    rom = copy.deepcopy(base)
    rom.update(description='DMA-written firmware first retirement through verified record and actual reset ROM',
               top='n2l_boot_dma_rom_fixture', timeout_seconds=90,
               test_module='src.nand2linux.dv.memory.test_boot_dma_rom',
               testcase='boot_dma_rom_first_firmware_retire', default_seed=245,
               runtime_inputs=['src/nand2linux/dv/other/rom_images/n2l_boot_rom_fixture.hex'])
    rom['sources'].insert(2, 'src/nand2linux/dv/memory/n2l_boot_dma_rom_lint.v')
    rom['sources'].append('src/nand2linux/dv/memory/n2l_boot_dma_rom_fixture.sv')
    assert targets['n2l_boot_dma_rom'] == rom
    assert {name for name, target in targets.items() if BOOT_CONTROL in target['sources']} == {'n2l_boot_dma_soc', 'n2l_boot_dma_core_reset', 'n2l_boot_dma_rom', 'n2l_boot_dma_pin_rom', 'n2l_boot_dma_rom_uart', 'n2l_boot_dma_fast_soc',
        'n2l_mc_related_clock_contract', 'n2l_mc_related_clock_negative', 'n2l_mc_related_reset_boundaries'}
    for path, digest in BOOT_PINS.items():
        assert hashlib.sha256(reader(path)).hexdigest() == digest, path
    check_pin_rom_target(targets['n2l_boot_dma_pin_rom'], reader)
    check_rom_uart_target(targets['n2l_boot_dma_rom_uart'], reader)

def check_pin_rom_target(target, reader):
    assert hashlib.sha256(json.dumps(target, sort_keys=True, separators=(',', ':')).encode()).hexdigest() == PIN_ROM_TARGET_SHA
    pins = [[path, hashlib.sha256(inventoried_bytes(path, reader(path))).hexdigest()]
            for path in target['sources']]
    assert hashlib.sha256(json.dumps(pins, separators=(',', ':')).encode()).hexdigest() == PIN_ROM_CLOSURE_SHA
    for path, digest in PIN_ROM_PINS.items():
        assert hashlib.sha256(reader(path)).hexdigest() == digest, path

def check_rom_uart_target(target, reader):
    assert hashlib.sha256(json.dumps(target, sort_keys=True, separators=(',', ':')).encode()).hexdigest() == ROM_UART_TARGET_SHA
    pins = [[path, hashlib.sha256(inventoried_bytes(path, reader(path))).hexdigest()]
            for path in target['sources']]
    assert hashlib.sha256(json.dumps(pins, separators=(',', ':')).encode()).hexdigest() == ROM_UART_CLOSURE_SHA
    for path, digest in ROM_UART_PINS.items():
        assert hashlib.sha256(reader(path)).hexdigest() == digest, path

class LoaderLintTests(unittest.TestCase):
    def setUp(self):
        self.targets=json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.reader=lambda p:(ROOT/p).read_bytes()

    def test_exact_source_and_selection(self):
        check_target(self.targets,self.reader)
        check_boot_dma_target(self.targets,self.reader)

    def test_pin_rom_target_and_control_drift_fails(self):
        target = self.targets['n2l_boot_dma_pin_rom']
        for field, value in [('max_cycles', 100001), ('testcase', 'wrong'),
                             ('sources', target['sources'][:-1])]:
            changed = copy.deepcopy(target)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(AssertionError):
                check_pin_rom_target(changed, self.reader)
        for path in (*PIN_ROM_PINS, 'src/nand2linux/rtl/other/n2l_boot_dma_board.sv'):
            with self.subTest(path=path), self.assertRaises(AssertionError):
                check_pin_rom_target(target, lambda name: self.reader(name) + b'\n'
                                     if name == path else self.reader(name))

    def test_rom_uart_target_and_control_drift_fails(self):
        target = self.targets['n2l_boot_dma_rom_uart']
        for field, value in [('max_cycles', 12000001), ('testcase', 'wrong'),
                             ('sources', target['sources'][:-1]),
                             ('runtime_inputs', [])]:
            changed = copy.deepcopy(target)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(AssertionError):
                check_rom_uart_target(changed, self.reader)
        for path in (*ROM_UART_PINS, BOOT_CONTROL, CONTROL):
            with self.subTest(path=path), self.assertRaises(AssertionError):
                check_rom_uart_target(target, lambda name: self.reader(name) + b'\n'
                                      if name == path else self.reader(name))
        for control, checker in ((BOOT_CONTROL, check_boot_dma_target),
                                 (CONTROL, check_target)):
            changed = copy.deepcopy(self.targets)
            changed['n2l_boot_dma_rom_uart']['sources'].remove(control)
            with self.subTest(control=control), self.assertRaises(AssertionError):
                checker(changed, self.reader)
            changed = copy.deepcopy(self.targets)
            changed['n2l_halt_regression']['sources'].insert(0, control)
            with self.subTest(extra_control=control), self.assertRaises(AssertionError):
                checker(changed, self.reader)

    def test_reset_history_qualification_rejects_old_or_other_edits(self):
        for path in ('src/nand2linux/rtl/ls/n2l_tlb.sv',
                     'src/nand2linux/rtl/ls/n2l_mmu.sv'):
            original = self.reader(path)
            for changed in (original + b'\n', original.replace(b'!rst && ', b'', 1),
                            original.replace(b'!rst && ', b'rst && ', 1)):
                with self.subTest(path=path), self.assertRaises(AssertionError):
                    inventoried_bytes(path, changed)

    def test_exact_delta_from_current_halt_not_blanket_inheritance(self):
        current=set(check_control(self.reader(CONTROL).decode())[::2])
        check_companion(self.reader(COMPANION).decode())
        for line in self.reader(COMPANION).decode().splitlines():
            if line.startswith('lint_off'):
                t=shlex.split(line)
                if t[4].startswith('src/'):
                    # Only the known identical reset construct changes top.
                    message=t[6].replace('n2l_loader_fixture.u_n2l_soc.rst_func_i',
                                          'n2l_halt_fixture.u_n2l_soc.rst_func_i')
                    current.add((t[2],t[4],message))
        prior=set()
        for line in (ROOT/'src/nand2linux/dv/platform/n2l_halt_lint.v').read_text().splitlines():
            if line.startswith('lint_off'):
                t=shlex.split(line)
                if t[4].startswith('src/'):
                    prior.add((t[2],t[4],t[6]))
        # The loader control is a subset of the halt control (#301 pruned its only extra, the dead
        # n2l_uart_phy TIMESCALEMOD pair). #362: the halt fixture consumes MC_CLOCK_HZ to drive its
        # MC clock; the loader fixture has no MC clock, so that one constant is loader-only.
        self.assertEqual(current-prior,{('UNUSEDPARAM','src/nand2linux/rtl/ls/n2l_sdram_pkg.sv',
                                         "*Parameter is not used: 'MC_CLOCK_HZ'*")})
        removed=prior-current
        # Halt-only: nine VGA subjects; the cache-pipe geometry pair of n2l_store_miss_soc (non-default
        # cache geometry); and the CPU-core TIMESCALEMOD and VGA-text parameter rules live only on the
        # CPU-only performance targets (n2l_cpu_profile, n2l_donut_cpu, n2l_muldiv_fast, no timescale).
        # No loader target compiles any of these.
        geometry={('UNUSEDSIGNAL','src/nand2linux/rtl/ls/n2l_cache_pipe.sv',f"*Bits of signal are not used: {m}*")
                  for m in ("'cache_pipe_lu_Q3H'[284:183,22:21]", "'wr_data_set_Q3H'[100:92]")}
        core=('n2l_atomic','n2l_cpu','n2l_csr','n2l_ctrl','n2l_dec','n2l_exe','n2l_if','n2l_ma',
              'n2l_mmu','n2l_muldiv','n2l_pkg','n2l_regfile','n2l_tlb','n2l_wb')
        timescale={(c,p,m) for c,p,m in removed if c=='TIMESCALEMOD'}
        self.assertEqual({p.rsplit('/',1)[1][:-3] for _,p,_ in timescale},set(core))
        self.assertEqual(len(timescale),14)
        text={('UNUSEDPARAM','src/nand2linux/rtl/core/n2l_pkg.sv',f"*Parameter is not used: '{n}'*")
              for n in ('N2L_N2L_VGA_TEXT_BASE_ADDR','N2L_N2L_VGA_TEXT_SIZE_BYTES')}
        self.assertEqual(removed&geometry, geometry)
        self.assertEqual(removed&text, text)
        vga=removed-geometry-timescale-text
        self.assertEqual(len(vga),9)
        self.assertTrue(all(c=='UNUSEDSIGNAL' and p=='src/nand2linux/rtl/other/n2l_vga.sv' for c,p,_ in vga))

    def test_control_mutations_fail(self):
        text=self.reader(CONTROL).decode()
        for changed in (text.replace('*/src/','*src/',1),text.replace('UNUSEDSIGNAL','WIDTH',1),
                        text.replace('Signal is not used','*',1),text+text.splitlines()[-1]+'\n',
                        '\n'.join(text.splitlines()[:-1])+'\n'):
            with self.assertRaises(AssertionError):check_control(changed)

    def test_target_source_and_budget_mutations_fail(self):
        for field,value in [('max_cycles',6000001),('timeout_seconds',301),('default_seed',86),
                            ('clock_hz',25000000),('public_depth',2),('top','other')]:
            changed=copy.deepcopy(self.targets);changed['n2l_loader_smoke'][field]=value
            with self.subTest(field=field),self.assertRaises(AssertionError):check_target(changed,self.reader)
        changed=copy.deepcopy(self.targets);changed['n2l_halt_regression']['sources'].insert(0,CONTROL)
        with self.assertRaises(AssertionError):check_target(changed,self.reader)
        with self.assertRaises(AssertionError):check_target(self.targets,lambda p:self.reader(p)+b' ')

    def test_path_message_category_scope(self):
        rules=check_control(self.reader(CONTROL).decode())
        matches=lambda c,p,m:any(c==a and re.fullmatch(re.escape(b).replace(r'\*','.*'),p)
                                 and re.fullmatch(re.escape(d).replace(r'\*','.*'),m) for a,b,d in rules)
        # The first control rule (its TIMESCALEMOD example was pruned as dead, #301)
        category,path,message=rules[0][0],rules[0][1],rules[0][2][1:-1]
        self.assertTrue(matches(category,'/tree/'+path,message))
        for c,p,m in [('WIDTH',path,message),(category,'/tree/not'+path,message),
                      (category,path,'different message'),(category,'src/other.sv',message)]:
            self.assertFalse(matches(c,p,m))

    def test_companion_hierarchy_rule_path_and_membership_mutants(self):
        text=self.reader(COMPANION).decode()
        for changed in (text.replace('n2l_loader_fixture','n2l_halt_fixture'),
                        text.replace('*/src/','*src/',1),text.replace('SYNCASYNCNET','WIDTH'),
                        text.replace("'icache_any_valid'","'icache_any'"),text+text.splitlines()[-1]+'\n'):
            with self.assertRaises(AssertionError):check_companion(changed)
        for name in CASES:
            for field,value in [('testcase','wrong'),('sources',self.targets[name]['sources'][1:]),
                                ('clock_hz',25000000),('default_seed',86),('timeout_seconds',301),
                                ('max_cycles',6000001),('public_depth',2)]:
                bad=copy.deepcopy(self.targets);bad[name][field]=value
                with self.assertRaises(AssertionError):check_target(bad,self.reader)
        bad=copy.deepcopy(self.targets);bad['n2l_halt_regression']['sources'].insert(0,COMPANION)
        with self.assertRaises(AssertionError):check_target(bad,self.reader)

if __name__ == '__main__':
    unittest.main()
