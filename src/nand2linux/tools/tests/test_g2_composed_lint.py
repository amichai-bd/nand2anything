"""Exact g2_composed diagnostic admission; no product or oracle waiver."""
import copy
import hashlib
import json
from pathlib import Path
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/platform/n2l_g2_composed_lint.v'
# The control carries TIMESCALEMOD waivers for the UART host bridge sources (n2l_hostbridge_pkg,
# n2l_uart_mux, n2l_hostbridge), the shared host window (n2l_hostwin) and its n2a_tdp_ram byte
# planes. The closure lists those sources at their registry positions; PINS bind the exact bytes of
# every closure source, including n2l_pkg (whose line 18 records the memory-map description digest).
# The JTAG keyboard sources (n2a_reset_sync.sv, n2l_jtag_keyboard.sv, n2l_jtag_soc_lint.v) follow
# n2l_soc.sv in the closure; the two .sv sources are pinned, the .v lint config is not (as in
# test_reset_reservation_lint).
CONTROL_SHA = 'ef2aee2654d428c9b54db5f71c0386debe6e65fdd1715c6f7b9c93e88d85ba07'
TARGET = 'n2l_g2_composed'
EXPECTED = json.loads(r'''{"kind":"cocotb","description":"G2 composed cold atomic wait, identical store owners and redirect with real cached CPU; no retained adapter","top":"n2l_g2_composed_fixture","sources":["src/nand2linux/dv/platform/n2l_g2_composed_lint.v","src/nand2linux/rtl/other/n2l_reset_sync.sv","src/nand2linux/rtl/core/n2l_pkg.sv","src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv","src/nand2linux/rtl/ls/n2l_cache_pkg.sv","src/nand2linux/rtl/ls/n2l_sdram_pkg.sv","src/common/rtl/n2a_sync_ram.sv","src/common/rtl/n2a_sync_ram_held.sv","src/common/rtl/n2a_sdp_ram_dc_portable.sv","src/common/rtl/n2a_sdp_ram_portable.sv","src/common/rtl/n2a_tdp_ram_portable.sv","src/common/rtl/n2a_rom_portable.sv","src/common/rtl/n2a_cdc_bit_sync.sv","src/common/rtl/n2a_ps2_rx.sv","src/nand2linux/rtl/core/n2l_regfile.sv","src/nand2linux/rtl/core/n2l_ctrl.sv","src/nand2linux/rtl/core/n2l_if.sv","src/nand2linux/rtl/core/n2l_dec.sv","src/nand2linux/rtl/core/n2l_exe.sv","src/nand2linux/rtl/core/n2l_muldiv.sv","src/nand2linux/rtl/ls/n2l_atomic.sv","src/nand2linux/rtl/ls/n2l_tlb.sv","src/nand2linux/rtl/ls/n2l_mmu.sv","src/nand2linux/rtl/core/n2l_csr.sv","src/nand2linux/rtl/ls/n2l_ma.sv","src/nand2linux/rtl/core/n2l_wb.sv","src/nand2linux/rtl/core/n2l_cpu.sv","src/nand2linux/rtl/ls/n2l_cache_array.sv","src/nand2linux/rtl/ls/n2l_cache_pipe.sv","src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv","src/nand2linux/rtl/ls/n2l_dcache_tq_entry.sv","src/nand2linux/rtl/ls/n2l_dcache_tq.sv","src/nand2linux/rtl/ls/n2l_icache_tq.sv","src/nand2linux/rtl/ls/n2l_cache_top.sv","src/nand2linux/rtl/ls/n2l_icache.sv","src/nand2linux/rtl/ls/n2l_dcache.sv","src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv","src/nand2linux/rtl/ls/n2l_mem_ctrl.sv","src/nand2linux/rtl/other/n2l_boot_rom.sv","src/nand2linux/rtl/other/n2l_bus.sv","src/nand2linux/rtl/other/n2l_clint.sv","src/nand2linux/rtl/other/n2l_plic.sv","src/nand2linux/rtl/other/n2l_uart16550.sv","src/nand2linux/rtl/other/n2l_vga_ram.sv","src/nand2linux/rtl/other/n2l_vga_sync_gen.sv","src/nand2linux/rtl/other/n2l_vga_engine.sv","src/nand2linux/rtl/other/n2l_vga.sv","src/nand2linux/rtl/other/n2l_ps2.sv","src/nand2linux/rtl/other/n2l_warm_reset.sv","src/nand2linux/rtl/other/n2l_uart_mux.sv","src/nand2linux/rtl/other/n2l_hostbridge.sv","src/nand2linux/rtl/other/n2l_hostwin.sv","src/nand2linux/rtl/other/n2l_soc.sv","src/common/rtl/n2a_reset_sync.sv","src/nand2linux/rtl/other/n2l_jtag_keyboard.sv","src/nand2linux/dv/input/n2l_jtag_soc_lint.v","src/nand2linux/dv/memory/n2l_sdram_model.sv","src/nand2linux/dv/platform/n2l_memset_shadow.sv","src/nand2linux/dv/platform/n2l_halt_fixture.sv","src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv"],"clock_hz":25000000,"timeout_seconds":120,"test_module":"src.nand2linux.dv.platform.test_g2_composed","testcase":"canonical_g2_composed","default_seed":85,"max_cycles":26500,"public_depth":1}''')
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = json.loads(r'''{"src/nand2linux/rtl/other/n2l_reset_sync.sv":"6d5274ce7ab2eda7ba52125185010ee4d9d38ac63ac5556bf6d66511cab48947","src/nand2linux/rtl/core/n2l_pkg.sv":"2397c6589f0202f49958763dc304292673cf43ca14bb3fe56941062383ba1e5a","src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv":"bfe1bf8003661fa75385bd8b3b0f5e587c329c703f2e13fb7634ab48c1476df0","src/nand2linux/rtl/ls/n2l_cache_pkg.sv":"d9029b1ab504e5bd40a2223153b6f328d46eb9bc553d4fd12b01b56c648535f7","src/nand2linux/rtl/ls/n2l_sdram_pkg.sv":"d681cde1a531eec632d6728d5a89ecd60542bd2fc1ca9a67236106decf1db4fc","src/common/rtl/n2a_sync_ram.sv":"0691c3987a461375028ed3b4286c5929b6042dfa92567a1d85d2eb8535a0628c","src/common/rtl/n2a_sync_ram_held.sv":"8ba716b909452fbd65307471dd1e6593080d47ef5ce3e9a357ceb68215c4142b","src/common/rtl/n2a_sdp_ram_dc_portable.sv":"3708c9a17f0f9766b1ce7ed8ffaa943d1e76a10ffde0c5e63f61572258043dca","src/common/rtl/n2a_sdp_ram_portable.sv":"39ab3f0679fe27b40d2e9ca66505ad4ea6f57309ca2d8a4d0c488f8499db4d5e","src/common/rtl/n2a_tdp_ram_portable.sv":"5fb53314e49275f26adccfbf06dc5540192d7eedd340edb53b09b5c5deeca1f4","src/common/rtl/n2a_rom_portable.sv":"44097894f8af227e14998b03e2a1f091e990874a84f128e9cf64ca06f511fa5d","src/common/rtl/n2a_cdc_bit_sync.sv":"52e37f54a3bd9a277720d4a7ac0b1950c5984ca29cfc948c02bb351906b4ced5","src/common/rtl/n2a_ps2_rx.sv":"4c895ac001de78b28ea0d9edd18c618a5948a8ec841049bd163a4cd2422b21f3","src/nand2linux/rtl/core/n2l_regfile.sv":"b540776d20a061051414ac55366c16eebdd6a74beb2007d9f387c3757897d3d6","src/nand2linux/rtl/core/n2l_ctrl.sv":"c138dcb09d0e5195111dafaf47315f21fa0d6fc217d86da5b59f2991fd63dd34","src/nand2linux/rtl/core/n2l_if.sv":"ff68f0d5a8bd1a4c11fc115c82e6510d04b7a3eee58b7a154e73aa9109e4db11","src/nand2linux/rtl/core/n2l_dec.sv":"eed02fe5ddbaed5fcceda875db2535e6c93ad31b751b2b15aeeb3398705c6cc0","src/nand2linux/rtl/core/n2l_exe.sv":"63431230ba11fcd4bf171c25e23a70c86567b0ea90e85ed86776f65e8d9d772a","src/nand2linux/rtl/core/n2l_muldiv.sv":"3b2d3508be8e93ffbf539a21fbd1b8bc56c4ca430215ad4b3abc3b5b6f1a74df","src/nand2linux/rtl/ls/n2l_atomic.sv":"f8c94213d5765596a822474254419965bdd3cd98b1dda3a3722c3396e19041b4","src/nand2linux/rtl/ls/n2l_tlb.sv":"8ad686d880511c0f14fda4498df2fd70a11170e161fecbbd57ebbfcc8a9deb62","src/nand2linux/rtl/ls/n2l_mmu.sv":"0dc0b557a4591f1da95e90ce17b4e0960923570a27116b7ceb23cd924d27720b","src/nand2linux/rtl/core/n2l_csr.sv":"2aeb3fe41dc99de33e585b1b1f20807b66ecee4e47275ed6440dd532cec09d65","src/nand2linux/rtl/ls/n2l_ma.sv":"68b3cffd145e07b93354c33751da67f18641e70ffe5f330fdf8269c53ac7a6fb","src/nand2linux/rtl/core/n2l_wb.sv":"bb895b01bf9e134662443a34bcb0a931dd0956f8dcc2945d22bae15ff976576f","src/nand2linux/rtl/core/n2l_cpu.sv":"8a6783cf43f853f2bb2f4e7ded5271e1db8e598088e5342203e1f545cb5b022c","src/nand2linux/rtl/ls/n2l_cache_array.sv":"ee9c83b6596069bb83eaaecd7202e5c2d0471097456e9ec59e836e8d15167152","src/nand2linux/rtl/ls/n2l_cache_pipe.sv":"001c0b31fe987132a5892c930a5754c545b02f6d1cc73d6fdbbf8e9e7d3e50ff","src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv":"340d34d777f6f75126deb0cf30d564d4e3ca10a16aa753422eda14dc03466689","src/nand2linux/rtl/ls/n2l_dcache_tq_entry.sv":"707c733f782e77b19059acc060c725d033ffc40160912c84a1c3256672d634af","src/nand2linux/rtl/ls/n2l_dcache_tq.sv":"ae1dfa3ee5aa311385af1a4d294c7d8b7d088fb669afa2fd24a268342661a307","src/nand2linux/rtl/ls/n2l_icache_tq.sv":"76f18ffd4db8cb863de4412ec5c182caf735a4396c00a18300c55d43801daf6c","src/nand2linux/rtl/ls/n2l_cache_top.sv":"c49b03eb46f349b67fafa144baf71f2b1e61e61998a187479d5596d2842163fb","src/nand2linux/rtl/ls/n2l_icache.sv":"220401ac84ad75cc1b772720a71d2035e3c7603f8af7ea61aa05f8edecbcbd0e","src/nand2linux/rtl/ls/n2l_dcache.sv":"971467dd685d6f54d6aa5e2c96c18f88cf0b8bdebe304a8035e5ada4d22f8d8c","src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv":"8f9c181df532272e4d6d5b8c00c2d0425bbee0695fa5694791ecb312000b5d04","src/nand2linux/rtl/ls/n2l_mem_ctrl.sv":"9a00e5bac58bc173daaefa9ea8c594c98cf9a5d6874befba94c3b6d8b8d7f9de","src/nand2linux/rtl/other/n2l_boot_rom.sv":"3ca0a4ffc12873bc657a7f0df02403d1838075870c1ddf61718a892491dacac5","src/nand2linux/rtl/other/n2l_bus.sv":"2027635f2fad3a9f4b0f707716cf73c78ed62e0d7d9a330ad96d2f56b44de474","src/nand2linux/rtl/other/n2l_clint.sv":"bb4b3fbc13a1f634a13d5ccd19cdee9071d83254487dbb8d65c094d30cac3bc4","src/nand2linux/rtl/other/n2l_plic.sv":"904bc5a6913c8c0b77af8e54515fe1c212f6cc9cf003b2c36eb0edee54242ccb","src/nand2linux/rtl/other/n2l_uart16550.sv":"eeb12b2d6d0fbf9e85cc634ac210731f32fcd17493ad9451b52cd22401ad1fb0","src/nand2linux/rtl/other/n2l_vga_ram.sv":"b30c042a3cd7cc31269d5ac65e5fc2b110e256eb99b890d5ad2717fd176b34a2","src/nand2linux/rtl/other/n2l_vga_sync_gen.sv":"557eacf250f7b3ada4441c5292d8d347adbb602dc881377cf54effe2b589bfbd","src/nand2linux/rtl/other/n2l_vga_engine.sv":"257f14d025e456fb3b3d5fe150f6c65ff9694bf99666fba1f226b8da549c70eb","src/nand2linux/rtl/other/n2l_vga.sv":"5a60ee9daf3a69794e581674f4ee1baf42f94ee441aa9dc988fa1cc1dd95f779","src/nand2linux/rtl/other/n2l_ps2.sv":"6127fbe642d7a935a291e0a47e5e21809d27bc878c6b595a71dfe85da8e19848","src/nand2linux/rtl/other/n2l_warm_reset.sv":"0e4f64af807ffe6b604b5e4d36f1544e24c6de8fcf2fb7583ea599673f716b51","src/nand2linux/rtl/other/n2l_uart_mux.sv":"398fa991e4abafd073cd93f10e26aa91981df991c71819d797a3931eb21b7f44","src/nand2linux/rtl/other/n2l_hostbridge.sv":"ecff7232641b0dbef5012c4b1e5ba8282b85513ba612e03f44d30f2c78a9bad7","src/nand2linux/rtl/other/n2l_hostwin.sv":"167e3fec0d54f55dfcf3ce27c8b0512dfe2c7abecdd0dd0debd4b9030205f478","src/nand2linux/rtl/other/n2l_soc.sv":"7788a69bd16c232008ef56d588d69315a41663ece2d5c0f8c1df298ff9767a74","src/common/rtl/n2a_reset_sync.sv":"205ede2e19864809f93f10432635971538ade842805cb5b3755dc9daf46f4160","src/nand2linux/rtl/other/n2l_jtag_keyboard.sv":"bd2544ac5d646b9ecd13b5b36d5cae78844b51abadc7fbb812c3b2632066e161","src/nand2linux/dv/memory/n2l_sdram_model.sv":"3a262f42da9a0eb608faa8b1837081ae6129ba19d6931ea059701d4065a1b397","src/nand2linux/dv/platform/n2l_memset_shadow.sv":"45ab7f4bec8b88830ddbad1bf0617f16a8c5197dfebe2962b8862cbee841d762","src/nand2linux/dv/platform/n2l_halt_fixture.sv":"6ccf7221b4aac5136912d17b9a75ff769e70ad7d9fe9abfb9dc632c9b257cfed","src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv":"099b4f2a246f7bea7d60cc217226c814c255f266ee74cc1d9bbdc2829dc825df","src/common/rtl/macros.vh":"28e04763dc2994cf3f80185251bac85851deeeb221a1efd68687b112c6b75105","src/common/rtl/assertion_macros.vh":"cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210"}''')

# Complete registry configurations of the consumers. Canonical
# JSON sorts object keys but preserves source/control list order and duplicates.
# These consumers share TARGET's complete HDL/header closure in PINS.
ADDITIONAL_CONFIG_SHA = {
    'n2l_pipeline_composed': '7d6d1eaa20768abadf054bbb87434657e7c5c0ccd92f2c435b10e0625f1080f4',
    # The same closure at the 4 KiB (DE10-Lite) cache geometry (parameters override)
    'n2l_pipeline_composed_4k': 'eb7132ea7df80e282e044c8a8bd3eff2022d362ca55d15ce6c96f028dd1f98c9',
    'n2l_pipeline_trap': 'faba954506781d8e4805868699cf2289908c3033ad212f1ad02807d969b62939',
    'n2l_pipeline_warm_permission': 'ac59f0df35df514511d1d0ba48eb6a53148bb6eb19c0f13f8e1e9807db0327a9',
    'n2l_pipeline_dirty_fence': 'fcdb10cd7d4784d8748b25dbf7bf68516340dea40e0820440336032a62c27764',
}


def check_control(text):
    assert hashlib.sha256(text.encode()).hexdigest() == CONTROL_SHA
    rows = []
    for line in text.splitlines():
        if line.startswith('//') or line == '`verilator_config':
            continue
        t = shlex.split(line)
        assert len(t) == 7 and t[0] == 'lint_off'
        assert t[1::2] == ['-rule', '-file', '-match']
        rows.append((t[2], t[4], t[6]))
    assert len(rows) == len(set(rows)) == 414
    for a, b in zip(rows[::2], rows[1::2]):
        assert b == (a[0], '*/' + a[1], a[2])
        assert a[1] in PINS
        assert a[0] in {'UNUSEDPARAM', 'UNUSEDSIGNAL', 'TIMESCALEMOD',
                        'BLKSEQ', 'CMPCONST', 'SYNCASYNCNET'}
        assert '*' not in a[2] and '?' not in a[2]
    return rows

def check(targets, reader):
    assert targets[TARGET] == EXPECTED
    assert [n for n,t in targets.items() if CONTROL in t['sources']] == [TARGET, *ADDITIONAL_CONFIG_SHA]
    for name, digest in ADDITIONAL_CONFIG_SHA.items():
        encoded = json.dumps(targets[name], sort_keys=True, separators=(',', ':')).encode()
        assert hashlib.sha256(encoded).hexdigest() == digest, name
    check_control(reader(CONTROL).decode())
    for path, digest in PINS.items():
        assert hashlib.sha256(reader(path)).hexdigest() == digest, path

class ExactAdmission(unittest.TestCase):
    def setUp(self):
        self.targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.reader = lambda p: (ROOT/p).read_bytes()

    def test_exact_target_control_and_closure(self):
        check(self.targets, self.reader)

    def test_additional_consumers_reject_config_drift(self):
        for name in ADDITIONAL_CONFIG_SHA:
            original = self.targets[name]
            mutations = [('top', 'other'), ('public_depth', 2),
                         ('max_cycles', original['max_cycles'] + 1),
                         ('timeout_seconds', original['timeout_seconds'] + 1),
                         ('default_seed', original['default_seed'] + 1),
                         ('clock_hz', 12500000), ('testcase', 'other'),
                         ('test_module', 'other'), ('build_args', ['-Wno-fatal']),
                         ('defines', ['UNREVIEWED'])]
            sources = original['sources']
            mutations += [('sources', sources[1:]),
                          ('sources', [CONTROL] + sources),
                          ('sources', [sources[1], sources[0]] + sources[2:]),
                          ('sources', sources[:2] + [sources[3], sources[2]] + sources[4:]),
                          ('sources', sources[:-1]),
                          ('sources', sources + ['src/common/rtl/n2a_fifo.sv'])]
            for field, value in mutations:
                targets = copy.deepcopy(self.targets)
                targets[name][field] = value
                with self.subTest(target=name, field=field, value=value), self.assertRaises(AssertionError):
                    check(targets, self.reader)

    def test_additional_consumer_omission_rejected(self):
        for name in ADDITIONAL_CONFIG_SHA:
            targets = copy.deepcopy(self.targets)
            del targets[name]
            with self.subTest(target=name), self.assertRaises(AssertionError):
                check(targets, self.reader)

    def test_missing_duplicate_widened_changed_subjects(self):
        text = self.reader(CONTROL).decode()
        lines = text.splitlines(keepends=True)
        for bad in (''.join(lines[:-1]), text+lines[-1],
                    text.replace('UNUSEDPARAM', 'WIDTH', 1),
                    text.replace('*/src/', '*src/', 1),
                    text.replace('rst_func_i', '*', 1),
                    text.replace('-match "', '-match "*', 1)):
            with self.subTest(bad=bad[-60:]), self.assertRaises(AssertionError):
                check_control(bad)

    def test_each_source_and_header_drift(self):
        for path in PINS:
            with self.subTest(path=path), self.assertRaises(AssertionError):
                check(self.targets, lambda p: self.reader(p)+(b'\n' if p==path else b''))

    def test_target_order_other_consumer_and_budget_rejected(self):
        for field, value in [('top','other'),('public_depth',2),
                             ('max_cycles', EXPECTED['max_cycles']+1),
                             ('timeout_seconds',121),('default_seed',86),
                             ('clock_hz',12500000),('build_args',['-Wno-fatal'])]:
            targets=copy.deepcopy(self.targets)
            targets[TARGET][field]=value
            with self.subTest(field=field),self.assertRaises(AssertionError):
                check(targets,self.reader)
        targets=copy.deepcopy(self.targets)
        targets[TARGET]['sources'].reverse()
        with self.assertRaises(AssertionError): check(targets,self.reader)
        targets=copy.deepcopy(self.targets)
        targets['n2l_halt_regression']['sources'].insert(0,CONTROL)
        with self.assertRaises(AssertionError): check(targets,self.reader)

if __name__ == '__main__':
    unittest.main()
