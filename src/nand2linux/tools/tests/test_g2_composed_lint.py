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
EXPECTED = {'kind': 'cocotb', 'description': 'G2 composed cold atomic wait, identical store owners and redirect with real cached CPU; no retained adapter', 'top': 'n2l_g2_composed_fixture', 'sources': ['src/nand2linux/dv/platform/n2l_g2_composed_lint.v', 'src/nand2linux/rtl/other/n2l_reset_sync.sv', 'src/nand2linux/rtl/core/n2l_pkg.sv', 'src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv', 'src/nand2linux/rtl/ls/n2l_cache_pkg.sv', 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv', 'src/common/rtl/n2a_sync_ram.sv', 'src/common/rtl/n2a_sync_ram_held.sv', 'src/common/rtl/n2a_sdp_ram_dc_portable.sv', 'src/common/rtl/n2a_sdp_ram_portable.sv', 'src/common/rtl/n2a_tdp_ram_portable.sv', 'src/common/rtl/n2a_rom_portable.sv', 'src/common/rtl/n2a_cdc_bit_sync.sv', 'src/common/rtl/n2a_types_pkg.sv', 'src/common/rtl/n2a_ps2_rx.sv', 'src/nand2linux/rtl/core/n2l_regfile.sv', 'src/nand2linux/rtl/core/n2l_ctrl.sv', 'src/nand2linux/rtl/core/n2l_if.sv', 'src/nand2linux/rtl/core/n2l_dec.sv', 'src/nand2linux/rtl/core/n2l_exe.sv', 'src/nand2linux/rtl/core/n2l_muldiv.sv', 'src/nand2linux/rtl/ls/n2l_atomic.sv', 'src/nand2linux/rtl/ls/n2l_tlb.sv', 'src/nand2linux/rtl/ls/n2l_mmu.sv', 'src/nand2linux/rtl/core/n2l_csr.sv', 'src/nand2linux/rtl/ls/n2l_ma.sv', 'src/nand2linux/rtl/core/n2l_wb.sv', 'src/nand2linux/rtl/core/n2l_cpu.sv', 'src/nand2linux/rtl/ls/n2l_cache_array.sv', 'src/nand2linux/rtl/ls/n2l_cache_pipe.sv', 'src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv', 'src/nand2linux/rtl/ls/n2l_dcache_tq_entry.sv', 'src/nand2linux/rtl/ls/n2l_dcache_tq.sv', 'src/nand2linux/rtl/ls/n2l_icache_tq.sv', 'src/nand2linux/rtl/ls/n2l_cache_top.sv', 'src/nand2linux/rtl/ls/n2l_icache.sv', 'src/nand2linux/rtl/ls/n2l_dcache.sv', 'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv', 'src/nand2linux/rtl/ls/n2l_mc_types_pkg.sv', 'src/nand2linux/rtl/ls/n2l_mc_read_queue.sv', 'src/nand2linux/rtl/ls/n2l_mem_ctrl.sv', 'src/nand2linux/rtl/other/n2l_boot_rom.sv', 'src/nand2linux/rtl/other/n2l_bus.sv', 'src/nand2linux/rtl/other/n2l_clint.sv', 'src/nand2linux/rtl/other/n2l_plic.sv', 'src/nand2linux/rtl/other/n2l_uart16550.sv', 'src/nand2linux/rtl/other/n2l_vga_ram.sv', 'src/nand2linux/rtl/other/n2l_vga_sync_gen.sv', 'src/nand2linux/rtl/other/n2l_vga_engine.sv', 'src/nand2linux/rtl/other/n2l_vga.sv', 'src/nand2linux/rtl/other/n2l_ps2_pkg.sv', 'src/nand2linux/rtl/other/n2l_ps2.sv', 'src/nand2linux/rtl/other/n2l_warm_reset.sv', 'src/nand2linux/rtl/other/n2l_uart_mux.sv', 'src/nand2linux/rtl/other/n2l_hostbridge.sv', 'src/nand2linux/rtl/other/n2l_hostwin.sv', 'src/nand2linux/dv/platform/n2l_split_dq_lint.v', 'src/common/rtl/n2a_uart_mem_pkg.sv', 'src/common/rtl/n2a_uart_mem.sv', 'src/nand2linux/rtl/other/n2l_uart_mem_hold.sv', 'src/nand2linux/rtl/other/n2l_uart_mem_port.sv', 'src/nand2linux/rtl/other/n2l_uart_mem_epoch.sv', 'src/nand2linux/rtl/other/n2l_uart_mem_link.sv', 'src/nand2linux/rtl/other/n2l_soc.sv', 'src/common/rtl/n2a_reset_sync.sv', 'src/common/rtl/n2a_jtag_keyboard.sv', 'src/nand2linux/dv/input/n2l_jtag_soc_lint.v', 'src/nand2linux/dv/memory/n2l_sdram_model.sv', 'src/nand2linux/dv/platform/n2l_memset_shadow.sv', 'src/nand2linux/dv/platform/n2l_halt_fixture.sv', 'src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv'], 'clock_hz': 25000000, 'timeout_seconds': 120, 'test_module': 'src.nand2linux.dv.platform.test_g2_composed', 'testcase': 'canonical_g2_composed', 'default_seed': 85, 'max_cycles': 26500, 'public_depth': 1, 'timescale': '1ns/1ps'}
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = {'src/nand2linux/rtl/other/n2l_reset_sync.sv': '6d5274ce7ab2eda7ba52125185010ee4d9d38ac63ac5556bf6d66511cab48947', 'src/nand2linux/rtl/core/n2l_pkg.sv': '7370c4e346d7ad14eeaebf302cc177320435f5dc1d7ae202a67f826acae60d1d', 'src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv': 'cd87358289bf5fe2f8ac8ed4a8ff921128f886b5eb54708e4e921a36a493b9c1', 'src/nand2linux/rtl/ls/n2l_cache_pkg.sv': '21560231d886fb8fe857bef05740b50f8dff837c65e2366d8543021d80ab13f4', 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv': '5bb18fa343866421f4a2c1b12938e6c41b043a34f5e577db586d38cf2e5cfcd2', 'src/common/rtl/n2a_sync_ram.sv': '0691c3987a461375028ed3b4286c5929b6042dfa92567a1d85d2eb8535a0628c', 'src/common/rtl/n2a_sync_ram_held.sv': 'e3f26e1023e5d8fe3efb2e206ebcd01864b1fee22ab5a9d7de3666fa0d36750f', 'src/common/rtl/n2a_sdp_ram_dc_portable.sv': 'ce0f5121a4560d4ffc66b7d10b4609d2a377bc013b2a57b0071bb4e16258af36', 'src/common/rtl/n2a_sdp_ram_portable.sv': '554c34d454d09d0a9191e38908ec124222e489f4ace6a74a1e872f44d10db24e', 'src/common/rtl/n2a_tdp_ram_portable.sv': '3555309adfdf2a0c7927cbe7a612f43c164303ce47eb4cc556c8fc2cfe4f796c', 'src/common/rtl/n2a_rom_portable.sv': 'db5deed8c9f82fc0b23d88ea3afdbbf794fb8723f4e9edee914d6f24ff882dda', 'src/common/rtl/n2a_cdc_bit_sync.sv': '52e37f54a3bd9a277720d4a7ac0b1950c5984ca29cfc948c02bb351906b4ced5', 'src/common/rtl/n2a_types_pkg.sv': 'e497df9e5e7273e2527da5608d4928cd136c913b7f9e8b09c9b1bc04a8a4926a', 'src/common/rtl/n2a_ps2_rx.sv': '61b999d8c39bf18b8e0842fe4d62d816cb04c049a03a425b36f0f02a76cd77f4', 'src/nand2linux/rtl/core/n2l_regfile.sv': 'b540776d20a061051414ac55366c16eebdd6a74beb2007d9f387c3757897d3d6', 'src/nand2linux/rtl/core/n2l_ctrl.sv': '36e628dd281b448ec67bbed833950434ca05501f70aa6933020155d08b7ff3b7', 'src/nand2linux/rtl/core/n2l_if.sv': 'f104513029a9a76680f5102f1cf117a3be36a1e3ec8fb8acb49dc60a1d5ea6d6', 'src/nand2linux/rtl/core/n2l_dec.sv': 'eed02fe5ddbaed5fcceda875db2535e6c93ad31b751b2b15aeeb3398705c6cc0', 'src/nand2linux/rtl/core/n2l_exe.sv': '0ebd5b8954e4ecd1e203fceb8c186870647969a32ffc9b6ae42e063a48266d00', 'src/nand2linux/rtl/core/n2l_muldiv.sv': '38153477c29a9d51d396384e19dba55fdad8d1121243553ff20226b454ecb117', 'src/nand2linux/rtl/ls/n2l_atomic.sv': 'f8c94213d5765596a822474254419965bdd3cd98b1dda3a3722c3396e19041b4', 'src/nand2linux/rtl/ls/n2l_tlb.sv': '4ec6f0e8369c554c995e7e6f1816afbb31e479da9a77a4e75ff01e05bf4e91db', 'src/nand2linux/rtl/ls/n2l_mmu.sv': '9a2bc7e5545c3220bd3638340170649792a864c20ec82d42de70bf7904876df4', 'src/nand2linux/rtl/core/n2l_csr.sv': '2aeb3fe41dc99de33e585b1b1f20807b66ecee4e47275ed6440dd532cec09d65', 'src/nand2linux/rtl/ls/n2l_ma.sv': '3aa1639228994a6826fdb86db833b7a23033e1a36278d154995fe1384e6ac06c', 'src/nand2linux/rtl/core/n2l_wb.sv': 'bb895b01bf9e134662443a34bcb0a931dd0956f8dcc2945d22bae15ff976576f', 'src/nand2linux/rtl/core/n2l_cpu.sv': 'de8e744cd46b1f3151e4e95c966e6445773f081e5ecc6d86b649adfc17454717', 'src/nand2linux/rtl/ls/n2l_cache_array.sv': 'af41f29df48412107e5c8feff5a6615b9b4fe1587d9ee5a747e365bf9827ad85', 'src/nand2linux/rtl/ls/n2l_cache_pipe.sv': 'c568fd1d3ba43a95c609a74df1903b59ea1af8e3bbb6e081825091fb69df45cb', 'src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv': 'd6a64b6461f40dda651ade1a9ecc9fff76314b9be0560e00304f3559bb0b6190', 'src/nand2linux/rtl/ls/n2l_dcache_tq_entry.sv': '08577eda316e511efaf70af9a57a193ae338ed67e85d2dfea9c4a2fb11bbebae', 'src/nand2linux/rtl/ls/n2l_dcache_tq.sv': '7ee11b83ad8f48bd8503c04a74cb906bcd851937cab622b5911530b703212361', 'src/nand2linux/rtl/ls/n2l_icache_tq.sv': '0325884949b7ff260347f1cc7cbf80d0bbbae1feb996fb430842d79173db7b15', 'src/nand2linux/rtl/ls/n2l_cache_top.sv': '1ea18d88cf52d915acd0718abb2469ebef26b3b174bea10a9e1160832aa827ae', 'src/nand2linux/rtl/ls/n2l_icache.sv': 'ab49170b37b9b502b02812d1437bb006bfad98a4a0641963e2a92784db76a698', 'src/nand2linux/rtl/ls/n2l_dcache.sv': '6228de22fec4ce5191dc6b77ead8d1ca44f499f6a98861b986e1589a247488c4', 'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv': '4858a68c05c98d66c1b921c2f813d4a0f5532b759bc12b567c84e613819b2610', 'src/nand2linux/rtl/ls/n2l_mc_types_pkg.sv': '34b1882c423185ece748fa52def45de00a261ec684ab530b6528570be0cb3e4c', 'src/nand2linux/rtl/ls/n2l_mc_read_queue.sv': '8dfdb96686829113a69eed487edf7f921d289b52a720db2c188360416936a16f', 'src/nand2linux/rtl/ls/n2l_mem_ctrl.sv': 'f1298edabe5fbb5e3b8d4c29b7e4ad10c1c3c42db41411435722f19de6723e21', 'src/nand2linux/rtl/other/n2l_boot_rom.sv': '99af0254710c5fd6835a5ede81d9e1e28cab9874f935df52397835b32c8176f8', 'src/nand2linux/rtl/other/n2l_bus.sv': '0d3eb340b23a9183f47f3564a58594267847bffb15234b79796e53349f8a6031', 'src/nand2linux/rtl/other/n2l_clint.sv': '1dd986a9d7bb85beddf17dc1667569b8d16fe67fbef0cea46f160f7276bc23bd', 'src/nand2linux/rtl/other/n2l_plic.sv': '7e76f630480733730cfa4adb793113dcf307396ffd66b9f6bd938df28b301d0a', 'src/nand2linux/rtl/other/n2l_uart16550.sv': '385a8f3e7d91749c1a764a51c434ebf55ef37805ecdb8b75370bb43a4d1cf94a', 'src/nand2linux/rtl/other/n2l_vga_ram.sv': 'b30c042a3cd7cc31269d5ac65e5fc2b110e256eb99b890d5ad2717fd176b34a2', 'src/nand2linux/rtl/other/n2l_vga_sync_gen.sv': '557eacf250f7b3ada4441c5292d8d347adbb602dc881377cf54effe2b589bfbd', 'src/nand2linux/rtl/other/n2l_vga_engine.sv': '257f14d025e456fb3b3d5fe150f6c65ff9694bf99666fba1f226b8da549c70eb', 'src/nand2linux/rtl/other/n2l_vga.sv': 'cb1a0e58ee9c757749d1c99af3eca1f4996cdd055ae75cf8cdc3ebfbebc79bcb', 'src/nand2linux/rtl/other/n2l_ps2_pkg.sv': 'd9a6ade22c860489181028f356f08ac891486931ea117589c1f36eb3becaa04e', 'src/nand2linux/rtl/other/n2l_ps2.sv': '662b683d3c97dde8f6e4e2810525e290880e24b00a2f32f44cc673d668e6bcdf', 'src/nand2linux/rtl/other/n2l_warm_reset.sv': 'ed4c86b0d80f3344a494c5c51d0e5446a39b824a6375cae88cd2f9d20d745e7d', 'src/nand2linux/rtl/other/n2l_uart_mux.sv': '2bf89520d13f5cf4e30e2c034e4b01ff244c66b1888d5b0340e8ed8755395534', 'src/nand2linux/rtl/other/n2l_hostbridge.sv': 'f219e503e2f34df6a9050a4f56c080ee54814a3e137e2c1f9f7042117325e77a', 'src/nand2linux/rtl/other/n2l_hostwin.sv': '167e3fec0d54f55dfcf3ce27c8b0512dfe2c7abecdd0dd0debd4b9030205f478', 'src/nand2linux/rtl/other/n2l_soc.sv': 'fee2ae4b51070d8e3d688006e7a3da22e724bda2196312c97767ae0d954903c2', 'src/common/rtl/n2a_reset_sync.sv': '205ede2e19864809f93f10432635971538ade842805cb5b3755dc9daf46f4160', 'src/common/rtl/n2a_jtag_keyboard.sv': '729695429d0635c7016a905f5a71f363b3474c86b1514d7c581c9b8796ec29ff', 'src/nand2linux/dv/memory/n2l_sdram_model.sv': '3a4078bb5841847c3d6b90f60e7f6f2bee0ccdef2a7f9d6aed47037e1156da4b', 'src/nand2linux/dv/platform/n2l_memset_shadow.sv': '21b81ea255cb836ec1e01151183b863d6ed3c4e7457539e1186ec1df6b890cf4', 'src/nand2linux/dv/platform/n2l_halt_fixture.sv': '2c764cc5efaac48c4b59dc808788eeec1d93622b52109944b8a3a3e51fe5dd83', 'src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv': '40b376c41df6222431ef011fcba622fadc97b166278c8724291298602fe1a9c0', 'src/common/rtl/macros.vh': '6012fe80b2e8ad2f2db612481774e28d6583385ece81374b2b491e99aca3bebd', 'src/common/rtl/assertion_macros.vh': 'cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210', 'src/nand2linux/dv/platform/n2l_split_dq_lint.v': 'db20d80d2fe0f2b777dfd18e10cd7ff5ee7d5a64d3c72b5c231d5954ed397542', 'src/common/rtl/n2a_uart_mem_pkg.sv': '4b3dfb03538b02eecca36930a8fe452304a6977c5c1c328f7e0a74601225e063', 'src/common/rtl/n2a_uart_mem.sv': 'f2b89600eb35197930b10bdea38886fb60ced4a6a5a0a5586c87f4d8e6695b21', 'src/nand2linux/rtl/other/n2l_uart_mem_hold.sv': 'a8644ca5b47911665c61a03b70a6bad8b652972208dd5f4ce5e42dfde124b5e6', 'src/nand2linux/rtl/other/n2l_uart_mem_port.sv': '22368ff11d4872944808b2f5470865cb7ec1029a5c99803aac262d05f2e8270c', 'src/nand2linux/rtl/other/n2l_uart_mem_epoch.sv': '3ec9cf8837f4389093833a4fbfdfa5bc2460bea14f20ac18a869f01714b76285', 'src/nand2linux/rtl/other/n2l_uart_mem_link.sv': '2567b302b8758c496d47f7b0635c8b5dd64fcb79f2b1b4210890233ae32d34d0'}

# Complete registry configurations of the consumers. Canonical
# JSON sorts object keys but preserves source/control list order and duplicates.
# These consumers share TARGET's complete HDL/header closure in PINS.
ADDITIONAL_CONFIG_SHA = {'n2l_pipeline_composed': '6ea076d1f6d6739b84f149eb6c37a4d6be40f405d601121a62990755a6213bca', 'n2l_pipeline_trap': '69903a9aaa19443abdd7c571ac810f894ddf187e99cf914829c0d08d4e348db7', 'n2l_pipeline_warm_permission': 'e18ccd4139040252c4ba344e664dd1819d509e59e833e49004c1e1fc3e4d5732', 'n2l_pipeline_sfence_forms': 'c881b0e88f4ff806d3d6c151b62f4441954eddb4d60b239699c17e8ac8be2e8e', 'n2l_pipeline_dirty_fence': 'a807a72ac087739af51e7aa50de0df83b1024ba15a10b8950d6509673ec90922', 'n2l_pending_stores_fault': '7877416578d8204035c93e37eb81e84b41cfb7399e9a36aed3e23bcd8c7b55f6', 'n2l_pending_stores_maint': 'f4469e431f911e3a20a9f3610b13e6ae4f0eb80475be42e934e389b25a1ad6d3'}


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
