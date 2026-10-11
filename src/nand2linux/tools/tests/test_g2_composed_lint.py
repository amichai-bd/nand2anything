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
# The JTAG keyboard sources (n2a_reset_sync.sv, n2a_jtag_keyboard.sv, n2l_jtag_soc_lint.v) follow
# n2l_soc.sv in the closure; the two .sv sources are pinned, the .v lint config is not (as in
# test_reset_reservation_lint).
CONTROL_SHA = 'fbc8e5fb4c044c1d7e837a2845c9ee79441b9a66946cbe925e155ba2a4479e02'
TARGET = 'n2l_g2_composed'
EXPECTED = json.loads(r'''{"kind":"cocotb","description":"G2 composed cold atomic wait, identical store owners and redirect with real cached CPU; no retained adapter","top":"n2l_g2_composed_fixture","sources":["src/nand2linux/dv/platform/n2l_g2_composed_lint.v","src/nand2linux/rtl/other/n2l_reset_sync.sv","src/nand2linux/rtl/core/n2l_pkg.sv","src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv","src/nand2linux/rtl/ls/n2l_cache_pkg.sv","src/nand2linux/rtl/ls/n2l_sdram_pkg.sv","src/common/rtl/n2a_sync_ram.sv","src/common/rtl/n2a_sync_ram_held.sv","src/common/rtl/n2a_sdp_ram_dc_portable.sv","src/common/rtl/n2a_sdp_ram_portable.sv","src/common/rtl/n2a_tdp_ram_portable.sv","src/common/rtl/n2a_rom_portable.sv","src/common/rtl/n2a_cdc_bit_sync.sv","src/common/rtl/n2a_types_pkg.sv","src/common/rtl/n2a_ps2_rx.sv","src/nand2linux/rtl/core/n2l_regfile.sv","src/nand2linux/rtl/core/n2l_ctrl.sv","src/nand2linux/rtl/core/n2l_if.sv","src/nand2linux/rtl/core/n2l_dec.sv","src/nand2linux/rtl/core/n2l_exe.sv","src/nand2linux/rtl/core/n2l_muldiv.sv","src/nand2linux/rtl/ls/n2l_atomic.sv","src/nand2linux/rtl/ls/n2l_tlb.sv","src/nand2linux/rtl/ls/n2l_mmu.sv","src/nand2linux/rtl/core/n2l_csr.sv","src/nand2linux/rtl/ls/n2l_ma.sv","src/nand2linux/rtl/core/n2l_wb.sv","src/nand2linux/rtl/core/n2l_cpu.sv","src/nand2linux/rtl/ls/n2l_cache_array.sv","src/nand2linux/rtl/ls/n2l_cache_pipe.sv","src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv","src/nand2linux/rtl/ls/n2l_dcache_tq_entry.sv","src/nand2linux/rtl/ls/n2l_dcache_tq.sv","src/nand2linux/rtl/ls/n2l_icache_tq.sv","src/nand2linux/rtl/ls/n2l_cache_top.sv","src/nand2linux/rtl/ls/n2l_icache.sv","src/nand2linux/rtl/ls/n2l_dcache.sv","src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv","src/nand2linux/rtl/ls/n2l_mc_types_pkg.sv","src/nand2linux/rtl/ls/n2l_mc_read_queue.sv","src/nand2linux/rtl/ls/n2l_mem_ctrl.sv","src/nand2linux/rtl/other/n2l_boot_rom.sv","src/nand2linux/rtl/other/n2l_bus.sv","src/nand2linux/rtl/other/n2l_clint.sv","src/nand2linux/rtl/other/n2l_plic.sv","src/nand2linux/rtl/other/n2l_uart16550.sv","src/nand2linux/rtl/other/n2l_vga_ram.sv","src/nand2linux/rtl/other/n2l_vga_sync_gen.sv","src/nand2linux/rtl/other/n2l_vga_engine.sv","src/nand2linux/rtl/other/n2l_vga.sv","src/nand2linux/rtl/other/n2l_ps2_pkg.sv","src/nand2linux/rtl/other/n2l_ps2.sv","src/nand2linux/rtl/other/n2l_warm_reset.sv","src/nand2linux/rtl/other/n2l_uart_mux.sv","src/nand2linux/rtl/other/n2l_hostbridge.sv","src/nand2linux/rtl/other/n2l_hostwin.sv","src/nand2linux/rtl/other/n2l_soc.sv","src/common/rtl/n2a_reset_sync.sv","src/common/rtl/n2a_jtag_keyboard.sv","src/nand2linux/dv/input/n2l_jtag_soc_lint.v","src/nand2linux/dv/memory/n2l_sdram_model.sv","src/nand2linux/dv/platform/n2l_memset_shadow.sv","src/nand2linux/dv/platform/n2l_halt_fixture.sv","src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv"],"clock_hz":25000000,"timeout_seconds":120,"test_module":"src.nand2linux.dv.platform.test_g2_composed","testcase":"canonical_g2_composed","default_seed":85,"max_cycles":26500,"public_depth":1,"timescale":"1ns/1ps"}''')
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = json.loads(r'''{"src/nand2linux/rtl/other/n2l_reset_sync.sv": "6d5274ce7ab2eda7ba52125185010ee4d9d38ac63ac5556bf6d66511cab48947","src/nand2linux/rtl/core/n2l_pkg.sv": "111c6c22fb31527d305b407ee9ec79219476eb6d6656ede7d6d8c0597f340053","src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv": "cd87358289bf5fe2f8ac8ed4a8ff921128f886b5eb54708e4e921a36a493b9c1","src/nand2linux/rtl/ls/n2l_cache_pkg.sv": "21560231d886fb8fe857bef05740b50f8dff837c65e2366d8543021d80ab13f4","src/nand2linux/rtl/ls/n2l_sdram_pkg.sv": "5bb18fa343866421f4a2c1b12938e6c41b043a34f5e577db586d38cf2e5cfcd2","src/common/rtl/n2a_sync_ram.sv": "0691c3987a461375028ed3b4286c5929b6042dfa92567a1d85d2eb8535a0628c","src/common/rtl/n2a_sync_ram_held.sv": "8ba716b909452fbd65307471dd1e6593080d47ef5ce3e9a357ceb68215c4142b","src/common/rtl/n2a_sdp_ram_dc_portable.sv": "3708c9a17f0f9766b1ce7ed8ffaa943d1e76a10ffde0c5e63f61572258043dca","src/common/rtl/n2a_sdp_ram_portable.sv": "39ab3f0679fe27b40d2e9ca66505ad4ea6f57309ca2d8a4d0c488f8499db4d5e","src/common/rtl/n2a_tdp_ram_portable.sv": "5fb53314e49275f26adccfbf06dc5540192d7eedd340edb53b09b5c5deeca1f4","src/common/rtl/n2a_rom_portable.sv": "44097894f8af227e14998b03e2a1f091e990874a84f128e9cf64ca06f511fa5d","src/common/rtl/n2a_cdc_bit_sync.sv": "52e37f54a3bd9a277720d4a7ac0b1950c5984ca29cfc948c02bb351906b4ced5","src/common/rtl/n2a_types_pkg.sv": "e497df9e5e7273e2527da5608d4928cd136c913b7f9e8b09c9b1bc04a8a4926a","src/common/rtl/n2a_ps2_rx.sv": "e5223947178480d49cdc9cf68e7833f7084c5c65ba96eaea0a3eb9487346979e","src/nand2linux/rtl/core/n2l_regfile.sv": "b540776d20a061051414ac55366c16eebdd6a74beb2007d9f387c3757897d3d6","src/nand2linux/rtl/core/n2l_ctrl.sv": "36e628dd281b448ec67bbed833950434ca05501f70aa6933020155d08b7ff3b7","src/nand2linux/rtl/core/n2l_if.sv": "f104513029a9a76680f5102f1cf117a3be36a1e3ec8fb8acb49dc60a1d5ea6d6","src/nand2linux/rtl/core/n2l_dec.sv": "eed02fe5ddbaed5fcceda875db2535e6c93ad31b751b2b15aeeb3398705c6cc0","src/nand2linux/rtl/core/n2l_exe.sv": "0ebd5b8954e4ecd1e203fceb8c186870647969a32ffc9b6ae42e063a48266d00","src/nand2linux/rtl/core/n2l_muldiv.sv": "517d380b84d56778c3590175125657e6843c92a26cabedd0005f8da0c435ddec","src/nand2linux/rtl/ls/n2l_atomic.sv": "f8c94213d5765596a822474254419965bdd3cd98b1dda3a3722c3396e19041b4","src/nand2linux/rtl/ls/n2l_tlb.sv": "4ec6f0e8369c554c995e7e6f1816afbb31e479da9a77a4e75ff01e05bf4e91db","src/nand2linux/rtl/ls/n2l_mmu.sv": "9a2bc7e5545c3220bd3638340170649792a864c20ec82d42de70bf7904876df4","src/nand2linux/rtl/core/n2l_csr.sv": "2aeb3fe41dc99de33e585b1b1f20807b66ecee4e47275ed6440dd532cec09d65","src/nand2linux/rtl/ls/n2l_ma.sv": "f6280961f8f6ae4c4ae821aacbfa8e5048f7191287f609dbe772f3bc97d830db","src/nand2linux/rtl/core/n2l_wb.sv": "bb895b01bf9e134662443a34bcb0a931dd0956f8dcc2945d22bae15ff976576f","src/nand2linux/rtl/core/n2l_cpu.sv": "805b46824b284f91a6d0adde92ba814b42dbcf3d79c3cf451c17d1fa6834c45e","src/nand2linux/rtl/ls/n2l_cache_array.sv": "af41f29df48412107e5c8feff5a6615b9b4fe1587d9ee5a747e365bf9827ad85","src/nand2linux/rtl/ls/n2l_cache_pipe.sv": "c568fd1d3ba43a95c609a74df1903b59ea1af8e3bbb6e081825091fb69df45cb","src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv": "d6a64b6461f40dda651ade1a9ecc9fff76314b9be0560e00304f3559bb0b6190","src/nand2linux/rtl/ls/n2l_dcache_tq_entry.sv": "08577eda316e511efaf70af9a57a193ae338ed67e85d2dfea9c4a2fb11bbebae","src/nand2linux/rtl/ls/n2l_dcache_tq.sv": "7ee11b83ad8f48bd8503c04a74cb906bcd851937cab622b5911530b703212361","src/nand2linux/rtl/ls/n2l_icache_tq.sv": "0325884949b7ff260347f1cc7cbf80d0bbbae1feb996fb430842d79173db7b15","src/nand2linux/rtl/ls/n2l_cache_top.sv": "1ea18d88cf52d915acd0718abb2469ebef26b3b174bea10a9e1160832aa827ae","src/nand2linux/rtl/ls/n2l_icache.sv": "ab49170b37b9b502b02812d1437bb006bfad98a4a0641963e2a92784db76a698","src/nand2linux/rtl/ls/n2l_dcache.sv": "6228de22fec4ce5191dc6b77ead8d1ca44f499f6a98861b986e1589a247488c4","src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv": "d7006eb1890875bb0ac95e9298b7b9274a0ad4bb85bdc105590ee913a306cde9","src/nand2linux/rtl/ls/n2l_mc_types_pkg.sv": "34b1882c423185ece748fa52def45de00a261ec684ab530b6528570be0cb3e4c", "src/nand2linux/rtl/ls/n2l_mc_read_queue.sv": "8dfdb96686829113a69eed487edf7f921d289b52a720db2c188360416936a16f","src/nand2linux/rtl/ls/n2l_mem_ctrl.sv": "f1298edabe5fbb5e3b8d4c29b7e4ad10c1c3c42db41411435722f19de6723e21","src/nand2linux/rtl/other/n2l_boot_rom.sv": "3ca0a4ffc12873bc657a7f0df02403d1838075870c1ddf61718a892491dacac5","src/nand2linux/rtl/other/n2l_bus.sv": "0d0afda866c615e668d391ac0729854429ade7909af95d123d27bbc842fd1150","src/nand2linux/rtl/other/n2l_clint.sv": "c000e907c72575c34471760be1957d70f72442ff57dc653b4360995fcb220757","src/nand2linux/rtl/other/n2l_plic.sv": "904bc5a6913c8c0b77af8e54515fe1c212f6cc9cf003b2c36eb0edee54242ccb","src/nand2linux/rtl/other/n2l_uart16550.sv": "0573e768ae5689866c328e5b9d7ab08a34ed2a4638db67097647fb11769fae3c","src/nand2linux/rtl/other/n2l_vga_ram.sv": "b30c042a3cd7cc31269d5ac65e5fc2b110e256eb99b890d5ad2717fd176b34a2","src/nand2linux/rtl/other/n2l_vga_sync_gen.sv": "557eacf250f7b3ada4441c5292d8d347adbb602dc881377cf54effe2b589bfbd","src/nand2linux/rtl/other/n2l_vga_engine.sv": "257f14d025e456fb3b3d5fe150f6c65ff9694bf99666fba1f226b8da549c70eb","src/nand2linux/rtl/other/n2l_vga.sv": "af465c8178f7a5aa255ed9b14ce4a331cbf531ad09f174512ab85eea51ab231d","src/nand2linux/rtl/other/n2l_ps2_pkg.sv": "d9a6ade22c860489181028f356f08ac891486931ea117589c1f36eb3becaa04e","src/nand2linux/rtl/other/n2l_ps2.sv": "662b683d3c97dde8f6e4e2810525e290880e24b00a2f32f44cc673d668e6bcdf","src/nand2linux/rtl/other/n2l_warm_reset.sv": "ed4c86b0d80f3344a494c5c51d0e5446a39b824a6375cae88cd2f9d20d745e7d","src/nand2linux/rtl/other/n2l_uart_mux.sv": "028cba7c3e1699aa71f9f973445d059a120870c41c5bb56e91f620949f81696f","src/nand2linux/rtl/other/n2l_hostbridge.sv": "f219e503e2f34df6a9050a4f56c080ee54814a3e137e2c1f9f7042117325e77a","src/nand2linux/rtl/other/n2l_hostwin.sv": "167e3fec0d54f55dfcf3ce27c8b0512dfe2c7abecdd0dd0debd4b9030205f478","src/nand2linux/rtl/other/n2l_soc.sv": "57ab227303c7a088ccef2a2d741a982e346f2a904101e7020546a3159c04aaaf","src/common/rtl/n2a_reset_sync.sv": "205ede2e19864809f93f10432635971538ade842805cb5b3755dc9daf46f4160","src/common/rtl/n2a_jtag_keyboard.sv": "729695429d0635c7016a905f5a71f363b3474c86b1514d7c581c9b8796ec29ff","src/nand2linux/dv/memory/n2l_sdram_model.sv": "3a4078bb5841847c3d6b90f60e7f6f2bee0ccdef2a7f9d6aed47037e1156da4b","src/nand2linux/dv/platform/n2l_memset_shadow.sv": "21b81ea255cb836ec1e01151183b863d6ed3c4e7457539e1186ec1df6b890cf4","src/nand2linux/dv/platform/n2l_halt_fixture.sv": "c4f5d2e72b68e47734008abf1e075b31424476266fdea7a4b0d93515b3d4c059","src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv": "40b376c41df6222431ef011fcba622fadc97b166278c8724291298602fe1a9c0","src/common/rtl/macros.vh":"6012fe80b2e8ad2f2db612481774e28d6583385ece81374b2b491e99aca3bebd","src/common/rtl/assertion_macros.vh":"cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210"}''')

# Complete registry configurations of the consumers. Canonical
# JSON sorts object keys but preserves source/control list order and duplicates.
# These consumers share TARGET's complete HDL/header closure in PINS.
ADDITIONAL_CONFIG_SHA = {
    'n2l_pipeline_composed': 'e92bb69f49655f7ac91a2e92ee87ea7e5ee7e30cbb3c2cb431fbf7e6444c1a89',
    'n2l_pipeline_trap': 'c00b16305bedd41fce6df79fb2bb3400dae2ec414dd88808489982844376ead0',
    'n2l_pipeline_warm_permission': 'ceebbf8d8ec96277130d121e4dc29ba318a3756c0d359eac01c7b37f82de7fd1',
    # Every sfence.vma form (#323)
    'n2l_pipeline_sfence_forms': 'eb1b09ec162f6d44bac64e4cc59b71624879a472440751e7e0fc7805482800f7',
    'n2l_pipeline_dirty_fence': '450d0a000d962fa65079a1a84911bca1e5c2284d6194f6bb75e7dd92673341ce',
    'n2l_pending_stores_fault': 'a64229e4641a5e4969bea2e0d13980d0d5d25589ec11f8cd8f7c67df92fd4b35',
    'n2l_pending_stores_maint': '2b533162e7c28c8e459aab5cc7f022460dbc29e8546c6afda2381a65eef9049d',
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
    assert len(rows) == len(set(rows)) == 286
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
