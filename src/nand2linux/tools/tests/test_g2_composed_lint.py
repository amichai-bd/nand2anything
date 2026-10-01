"""Exact g2_composed diagnostic admission; no product or oracle waiver."""
import copy
import hashlib
import json
from pathlib import Path
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/platform/n2l_g2_composed_lint.v'
# #161 (UART host bridge): the control gains exactly the three TIMESCALEMOD waivers for
# n2l_hostbridge_pkg, n2l_uart_mux and n2l_hostbridge (400 -> 406 rows); the closure lists
# those three sources at the registry positions and re-pins n2l_ps2 (inject port) and n2l_soc.
# #167 (shared host window): n2l_hostwin.sv joins the closure right after n2l_hostbridge.sv, one more
# TIMESCALEMOD waiver pair in the control, and n2l_pkg (hostwin/mailbox constants and predicates),
# n2l_bus (hostwin/mailbox arms), n2l_hostbridge(_pkg) (WRITE op) and n2l_soc (u_n2l_hostwin, PLIC
# source 3) are re-pinned.
# #167 round 3: the shared window is four n2a_tdp_ram byte planes, so n2a_tdp_ram_portable.sv joins the
# closure after n2a_sdp_ram_portable.sv with one more TIMESCALEMOD waiver pair; core writes reach the
# window through n2l_bus; n2l_pkg carries the description-only map revision on line 18.
# JTAG-01 (84ba8942) added n2a_reset_sync.sv, n2l_jtag_keyboard.sv and n2l_jtag_soc_lint.v to the
# closure after n2l_soc.sv and changed n2l_ps2, n2l_hostbridge(_pkg), n2l_soc and n2l_halt_fixture; the
# control and its waivers are unchanged. The two new .sv sources are pinned (the .v lint config is
# not, as in test_reset_reservation_lint); values re-derived from that commit's tree (LINT-PIN-01).
CONTROL_SHA = '67794c82fa0ab5504c924b7612db66a671c54630bad86f81268b768531b1b41d'
TARGET = 'n2l_g2_composed'
EXPECTED = json.loads(r'''{"kind":"cocotb","description":"G2 composed cold atomic wait, identical store owners and redirect with real cached CPU; no retained adapter","top":"n2l_g2_composed_fixture","sources":["src/nand2linux/dv/platform/n2l_g2_composed_lint.v","src/nand2linux/rtl/other/n2l_reset_sync.sv","src/nand2linux/rtl/core/n2l_pkg.sv","src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv","src/nand2linux/rtl/ls/n2l_cache_pkg.sv","src/nand2linux/rtl/ls/n2l_sdram_pkg.sv","src/common/rtl/n2a_sync_ram.sv","src/common/rtl/n2a_sync_ram_held.sv","src/common/rtl/n2a_sdp_ram_dc_portable.sv","src/common/rtl/n2a_sdp_ram_portable.sv","src/common/rtl/n2a_tdp_ram_portable.sv","src/common/rtl/n2a_rom_portable.sv","src/common/rtl/n2a_cdc_bit_sync.sv","src/common/rtl/n2a_ps2_rx.sv","src/nand2linux/rtl/core/n2l_regfile.sv","src/nand2linux/rtl/core/n2l_ctrl.sv","src/nand2linux/rtl/core/n2l_if.sv","src/nand2linux/rtl/core/n2l_dec.sv","src/nand2linux/rtl/core/n2l_exe.sv","src/nand2linux/rtl/core/n2l_muldiv.sv","src/nand2linux/rtl/ls/n2l_atomic.sv","src/nand2linux/rtl/ls/n2l_tlb.sv","src/nand2linux/rtl/ls/n2l_mmu.sv","src/nand2linux/rtl/core/n2l_csr.sv","src/nand2linux/rtl/ls/n2l_ma.sv","src/nand2linux/rtl/core/n2l_wb.sv","src/nand2linux/rtl/core/n2l_cpu.sv","src/nand2linux/rtl/ls/n2l_cache_array.sv","src/nand2linux/rtl/ls/n2l_cache_pipe.sv","src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv","src/nand2linux/rtl/ls/n2l_dcache_tq_entry.sv","src/nand2linux/rtl/ls/n2l_dcache_tq.sv","src/nand2linux/rtl/ls/n2l_icache_tq.sv","src/nand2linux/rtl/ls/n2l_cache_top.sv","src/nand2linux/rtl/ls/n2l_icache.sv","src/nand2linux/rtl/ls/n2l_dcache.sv","src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv","src/nand2linux/rtl/ls/n2l_mem_ctrl.sv","src/nand2linux/rtl/other/n2l_boot_rom.sv","src/nand2linux/rtl/other/n2l_bus.sv","src/nand2linux/rtl/other/n2l_clint.sv","src/nand2linux/rtl/other/n2l_plic.sv","src/nand2linux/rtl/other/n2l_uart16550.sv","src/nand2linux/rtl/other/n2l_vga_ram.sv","src/nand2linux/rtl/other/n2l_vga_sync_gen.sv","src/nand2linux/rtl/other/n2l_vga_engine.sv","src/nand2linux/rtl/other/n2l_vga.sv","src/nand2linux/rtl/other/n2l_ps2.sv","src/nand2linux/rtl/other/n2l_warm_reset.sv","src/nand2linux/rtl/other/n2l_uart_mux.sv","src/nand2linux/rtl/other/n2l_hostbridge.sv","src/nand2linux/rtl/other/n2l_hostwin.sv","src/nand2linux/rtl/other/n2l_soc.sv","src/common/rtl/n2a_reset_sync.sv","src/nand2linux/rtl/other/n2l_jtag_keyboard.sv","src/nand2linux/dv/input/n2l_jtag_soc_lint.v","src/nand2linux/dv/memory/n2l_sdram_model.sv","src/nand2linux/dv/platform/n2l_memset_shadow.sv","src/nand2linux/dv/platform/n2l_halt_fixture.sv","src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv"],"clock_hz":25000000,"timeout_seconds":120,"test_module":"src.nand2linux.dv.platform.test_g2_composed","testcase":"canonical_g2_composed","default_seed":85,"max_cycles":26500,"public_depth":1}''')
# DMA-04 map provenance changed n2l_pkg header text; behavioral constants remain pinned.
PINS = json.loads(r'''{"src/nand2linux/rtl/other/n2l_reset_sync.sv":"8ea9571820dd7347b6140a03146a2164caea98f849390310cc08c5565646167e","src/nand2linux/rtl/core/n2l_pkg.sv":"15d64af2f2161569bbf1f818299996e105efe5ef3a9ecb5f4dccef95ed36f0ac","src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv":"5fe075ae234be608e3bf75f196a5b83dc055c0f1508b037d1a34d6912082d81a","src/nand2linux/rtl/ls/n2l_cache_pkg.sv":"440f8e8c6b5063008e23c517251cfcbf1c915746dc508c616301d7811b2f0d9a","src/nand2linux/rtl/ls/n2l_sdram_pkg.sv":"e3d48e5cd9d26151990725da7b29eeb94826652fe038fefaba99648e21294bd0","src/common/rtl/n2a_sync_ram.sv":"0691c3987a461375028ed3b4286c5929b6042dfa92567a1d85d2eb8535a0628c","src/common/rtl/n2a_sync_ram_held.sv":"8ba716b909452fbd65307471dd1e6593080d47ef5ce3e9a357ceb68215c4142b","src/common/rtl/n2a_sdp_ram_dc_portable.sv":"3708c9a17f0f9766b1ce7ed8ffaa943d1e76a10ffde0c5e63f61572258043dca","src/common/rtl/n2a_sdp_ram_portable.sv":"39ab3f0679fe27b40d2e9ca66505ad4ea6f57309ca2d8a4d0c488f8499db4d5e","src/common/rtl/n2a_tdp_ram_portable.sv":"5fb53314e49275f26adccfbf06dc5540192d7eedd340edb53b09b5c5deeca1f4","src/common/rtl/n2a_rom_portable.sv":"44097894f8af227e14998b03e2a1f091e990874a84f128e9cf64ca06f511fa5d","src/common/rtl/n2a_cdc_bit_sync.sv":"52e37f54a3bd9a277720d4a7ac0b1950c5984ca29cfc948c02bb351906b4ced5","src/common/rtl/n2a_ps2_rx.sv":"4c895ac001de78b28ea0d9edd18c618a5948a8ec841049bd163a4cd2422b21f3","src/nand2linux/rtl/core/n2l_regfile.sv":"b540776d20a061051414ac55366c16eebdd6a74beb2007d9f387c3757897d3d6","src/nand2linux/rtl/core/n2l_ctrl.sv":"873a11f8927649dadd28644871d0c41f03cf74a3351238094f77594d4bdf6618","src/nand2linux/rtl/core/n2l_if.sv":"d92f7d031004db0d33aa47edc37b30305259285561934cad7b5e33a809555079","src/nand2linux/rtl/core/n2l_dec.sv":"eed02fe5ddbaed5fcceda875db2535e6c93ad31b751b2b15aeeb3398705c6cc0","src/nand2linux/rtl/core/n2l_exe.sv":"764962e4f691718505368b7459bc82246a713e43ff82449e368f6c4fdbf97508","src/nand2linux/rtl/core/n2l_muldiv.sv":"3b2d3508be8e93ffbf539a21fbd1b8bc56c4ca430215ad4b3abc3b5b6f1a74df","src/nand2linux/rtl/ls/n2l_atomic.sv":"f8c94213d5765596a822474254419965bdd3cd98b1dda3a3722c3396e19041b4","src/nand2linux/rtl/ls/n2l_tlb.sv":"54e2df618301bb954e84a32242c4d27e7e00b5c2f2d11ec739c369edf9511521","src/nand2linux/rtl/ls/n2l_mmu.sv":"ecb598f678a9863ca6402a2da9fddea9f7f030acff83880d40b02eaa9b14ffac","src/nand2linux/rtl/core/n2l_csr.sv":"57ee2805be40ce2527ef8bf6d3227bb9840bfaa5dce8c88cd3ce5f390d7ec250","src/nand2linux/rtl/ls/n2l_ma.sv":"f4bcadbc6160d34bda8175aa13ca2934a3239431df970d423f2b534895c95469","src/nand2linux/rtl/core/n2l_wb.sv":"bb895b01bf9e134662443a34bcb0a931dd0956f8dcc2945d22bae15ff976576f","src/nand2linux/rtl/core/n2l_cpu.sv":"1787a00b9331293baef84f3825e7d2fe10566c3a0cb45fecc56e6f468b18d73c","src/nand2linux/rtl/ls/n2l_cache_array.sv":"42c444bd96f905774c62de38052974a4d31eafd35dcf24d6cde51e8b78cfbbf4","src/nand2linux/rtl/ls/n2l_cache_pipe.sv":"14b246f99637e5ca5278a4eb0d3dfa41edf8b7d3062a84b7af0972b1cb0bb208","src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv":"27928ef3539ba38e1fb0488de8a537b8a1af376dcd3cab1d8b351a0aebd5db38","src/nand2linux/rtl/ls/n2l_dcache_tq_entry.sv":"e4bb42dc19dd555d275d176cb3d8a5892dd8afcc5b3545028b4aadd2868e4a1f","src/nand2linux/rtl/ls/n2l_dcache_tq.sv":"af1413a6c0ede98c5c38011905ca47d737897e06ece98060a5f6bf4fc0a65174","src/nand2linux/rtl/ls/n2l_icache_tq.sv":"979e89709e5975e8276fc6e53655e30faad1941693fcfb3a8a6a24e9208ac34f","src/nand2linux/rtl/ls/n2l_cache_top.sv":"838643b22040a475fb7c2290b4fca66a489680150ddd6fb5342fd382159e95d6","src/nand2linux/rtl/ls/n2l_icache.sv":"540aa6d144d208f6af5257855a496564f7a6c16f6c9b298432b620a35e504831","src/nand2linux/rtl/ls/n2l_dcache.sv":"f8d788b1cb518bef65a67e4c803c4c0360e187743c588cacdb0b38a728fa7df8","src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv":"84a87e71531e133f9516e00a7b8c807eb9174530e860928963de0ca5d9ddefe1","src/nand2linux/rtl/ls/n2l_mem_ctrl.sv":"57085cb081ecf902f4d64c88726e68431485e8ce78f6d223d11ef1365d443476","src/nand2linux/rtl/other/n2l_boot_rom.sv":"2b86b53adfaac886e934d1be2136a87aeff1519ee265f38018afc61ba022e5e0","src/nand2linux/rtl/other/n2l_bus.sv":"a3213559167f80de5fb73766d5cea86d9a3fd5326dc4b4b02de930bdf22b84b4","src/nand2linux/rtl/other/n2l_clint.sv":"e88ea1e572ad69cc9a4cd1bc94b1dc98c587b11ed3860d514bd23d6a3754162d","src/nand2linux/rtl/other/n2l_plic.sv":"bbb1249298d2aa78bc69982009a9fc30c1871aef0deb8cc0aac5af58d3465f01","src/nand2linux/rtl/other/n2l_uart16550.sv":"a5d4a3f2a1de9eba7edfa21c04eef6dbd91d327aee62bce37d9dce39653a49da","src/nand2linux/rtl/other/n2l_vga_ram.sv":"96dde715591726a22f8412c47277b1c671bd645bfea4b4f082dc3f2086c97c74","src/nand2linux/rtl/other/n2l_vga_sync_gen.sv":"6b5eda0073b3011b346ccb308898a3d81394c33a7b49f93d2576ee82b4a53b65","src/nand2linux/rtl/other/n2l_vga_engine.sv":"d6888b59ce3d3662b41e41ad7fcbe5bdbb778018c225d45877f91ac7a0481e44","src/nand2linux/rtl/other/n2l_vga.sv":"a6a76b69baaafb867ddd244380be7af12ce4618483f0aed43288588fd4d75220","src/nand2linux/rtl/other/n2l_ps2.sv":"6127fbe642d7a935a291e0a47e5e21809d27bc878c6b595a71dfe85da8e19848","src/nand2linux/rtl/other/n2l_warm_reset.sv":"0c5327b8d5925dac6adc25ed6db93c636f8da0f654dd113dce08d06423d7fbe4","src/nand2linux/rtl/other/n2l_uart_mux.sv":"d033d524db53603c8f2e66065ed3471c5126d5579730dff7c264f43037547b80","src/nand2linux/rtl/other/n2l_hostbridge.sv":"ecff7232641b0dbef5012c4b1e5ba8282b85513ba612e03f44d30f2c78a9bad7","src/nand2linux/rtl/other/n2l_hostwin.sv":"301e13dbb50c00ee261b419c2df2a08f0d3f6232998c6e926109e157ac6c12eb","src/nand2linux/rtl/other/n2l_soc.sv":"87921e8f1b4eb4f26db19c2ab03803b5c06e9650171c03215f8f250573f5de84","src/common/rtl/n2a_reset_sync.sv":"205ede2e19864809f93f10432635971538ade842805cb5b3755dc9daf46f4160","src/nand2linux/rtl/other/n2l_jtag_keyboard.sv":"d1782aa04998d51d3860beeca4c3ec0c03f2522cb313743fc9566606b2c8b40e","src/nand2linux/dv/memory/n2l_sdram_model.sv":"9a076e9da9908e5aa438709884627c17f455748b58e706e0f03502356c502214","src/nand2linux/dv/platform/n2l_memset_shadow.sv":"45ab7f4bec8b88830ddbad1bf0617f16a8c5197dfebe2962b8862cbee841d762","src/nand2linux/dv/platform/n2l_halt_fixture.sv":"34c1ca0e4ef49b545392d37ec6849b71a09c2f7c9790f3a2e4bb69f2413359b9","src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv":"a7c2c53eecaad51320ae82edb6df176b5f2d07ec2659b33368f9b48fa15ee412","src/common/rtl/macros.vh":"28e04763dc2994cf3f80185251bac85851deeeb221a1efd68687b112c6b75105","src/common/rtl/assertion_macros.vh":"66c8f17b5cfc7868523b03e7da0bf1dc0a82379082830c754433791ee1e2bc81"}''')

# Complete registry configurations at reviewed integration 7633bfd. Canonical
# JSON sorts object keys but preserves source/control list order and duplicates.
# These consumers share TARGET's complete HDL/header closure in PINS.
ADDITIONAL_CONFIG_SHA = {
    'n2l_pipeline_composed': '7d6d1eaa20768abadf054bbb87434657e7c5c0ccd92f2c435b10e0625f1080f4',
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
    assert len(rows) == len(set(rows)) == 410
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
