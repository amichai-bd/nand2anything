"""C6 exact-subject admission: never a whole-project or class waiver."""
import copy
import hashlib
import json
from pathlib import Path
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/display/n2l_vga_bus_lint.v'
# #167 (shared host window): the control gains UNUSEDPARAM pairs for the ten N2L_MAILBOX_* package
# parameters the fixture never decodes and UNOPTFLAT pairs for the four hostwin/mailbox decode
# sentinels (580 -> 608 rows); the fixture ties off the eight new n2l_bus arms.
CONTROL_SHA = '89518e8382710cd9524c38cc16585ff3ca176130925e3003e33cf06cc8cc8136'
# VGA-01 re-pins bus admission arbitration and the VGA ownership comment;
# control rules and the memory primitive sources are unchanged.
# DMA-04 map provenance changed n2l_pkg header text; behavioral constants remain pinned.
PINS = {
    "src/nand2linux/rtl/core/n2l_pkg.sv": "15d64af2f2161569bbf1f818299996e105efe5ef3a9ecb5f4dccef95ed36f0ac",
    "src/common/rtl/n2a_sync_ram.sv": "0691c3987a461375028ed3b4286c5929b6042dfa92567a1d85d2eb8535a0628c",
    "src/common/rtl/n2a_sync_ram_held.sv": "8ba716b909452fbd65307471dd1e6593080d47ef5ce3e9a357ceb68215c4142b",
    "src/common/rtl/n2a_sdp_ram_dc_portable.sv": "3708c9a17f0f9766b1ce7ed8ffaa943d1e76a10ffde0c5e63f61572258043dca",
    "src/nand2linux/rtl/other/n2l_vga_ram.sv": "96dde715591726a22f8412c47277b1c671bd645bfea4b4f082dc3f2086c97c74",
    "src/nand2linux/rtl/other/n2l_vga_sync_gen.sv": "6b5eda0073b3011b346ccb308898a3d81394c33a7b49f93d2576ee82b4a53b65",
    "src/nand2linux/rtl/other/n2l_vga_engine.sv": "d6888b59ce3d3662b41e41ad7fcbe5bdbb778018c225d45877f91ac7a0481e44",
    "src/nand2linux/rtl/other/n2l_vga.sv": "a6a76b69baaafb867ddd244380be7af12ce4618483f0aed43288588fd4d75220",
    "src/nand2linux/rtl/other/n2l_bus.sv": "a3213559167f80de5fb73766d5cea86d9a3fd5326dc4b4b02de930bdf22b84b4",
    "src/nand2linux/dv/display/n2l_vga_bus_fixture.sv": "bf10f5c3d812784b593db534dfd0ca6c8b605a1b64ffa318ea85a3d3dafeff9a",
    "src/common/rtl/macros.vh": "28e04763dc2994cf3f80185251bac85851deeeb221a1efd68687b112c6b75105",
    "src/common/rtl/assertion_macros.vh": "66c8f17b5cfc7868523b03e7da0bf1dc0a82379082830c754433791ee1e2bc81"
}
ALIASES = ('vga_req','warm_req','plic_req','clint_req','host_warm',
           'host_plic','host_clint','host_vga',
           # #167 hostwin/mailbox decode sentinels (same struct-witness false loop)
           'hostwin_req','mailbox_req','host_hostwin','host_mailbox')
FIXTURE = 'src/nand2linux/dv/display/n2l_vga_bus_fixture.sv'

def rules(text):
    rows=[]
    for line in text.splitlines():
        if line.startswith('//') or line=='`verilator_config': continue
        t=shlex.split(line)
        assert len(t)==7 and t[0]=='lint_off' and t[1::2]==['-rule','-file','-match']
        rows.append((t[2],t[4],t[6]))
    return rows

def check_control(text):
    assert hashlib.sha256(text.encode()).hexdigest()==CONTROL_SHA
    rows=rules(text)
    assert len(rows)==len(set(rows))==612
    aliases=set()
    for a,b in zip(rows[::2],rows[1::2]):
        assert b==(a[0],'*/'+a[1],a[2])
        assert a[1] in PINS
        if a[0]=='UNOPTFLAT':
            assert a[1]==FIXTURE
            aliases.add(a[2])
        else:
            assert a[0] in ('UNUSEDPARAM','UNUSEDSIGNAL')
            assert a[2].startswith('*') and a[2].endswith('*')
            assert '*' not in a[2][1:-1] and '?' not in a[2]
    assert aliases=={f"Signal unoptimizable: Circular combinational logic: 'n2l_vga_bus_fixture.{name}'" for name in ALIASES}
    return rows

def check(targets,reader):
    check_control(reader(CONTROL).decode())
    assert {n for n,t in targets.items() if CONTROL in t['sources']} == {
        'n2l_vga_bus_contract', 'n2l_vga_host_arbitration', 'n2l_hostbridge_contention'}
    t=targets['n2l_vga_bus_contract']
    assert t['sources']==[CONTROL]+list(PINS)[:10]
    assert (t['kind'],t['top'],t['test_module'],t['testcase'],t['clock_hz'],
            t['max_cycles'],t['timeout_seconds'],t['default_seed'],t['public_depth'])==(
        'cocotb','n2l_vga_bus_fixture','src.nand2linux.dv.display.test_vga_bus',
        'canonical_vga_bus',25000000,2000,60,85,1)
    assert set(t)=={'kind','description','top','sources','test_module','testcase',
                   'clock_hz','max_cycles','timeout_seconds','default_seed','public_depth'}
    arbitration = targets['n2l_vga_host_arbitration']
    assert arbitration['sources'] == t['sources']
    assert (arbitration['top'], arbitration['max_cycles'], arbitration['clock_hz']) == (t['top'], 2000, 25000000)
    stream = targets['n2l_hostbridge_contention']
    assert stream['sources'] == [
        'src/nand2linux/dv/hostbridge/n2l_hostbridge_lint.v',
        'src/nand2linux/rtl/core/n2l_pkg.sv',
        'src/nand2linux/rtl/other/n2l_hostbridge_pkg.sv',
        'src/nand2linux/rtl/other/n2l_uart_mux.sv',
        'src/nand2linux/rtl/other/n2l_hostbridge.sv',
        CONTROL] + list(PINS)[1:10] + [
        'src/nand2linux/dv/hostbridge/n2l_hostbridge_contention_fixture.sv']
    assert (stream['top'], stream['max_cycles'], stream['clock_hz']) == (
        'n2l_hostbridge_contention_fixture', 30000, 12500000)
    for path,digest in PINS.items():
        assert hashlib.sha256(reader(path)).hexdigest()==digest,path

class VgaBusLint(unittest.TestCase):
    def setUp(self):
        self.targets=json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.reader=lambda p:(ROOT/p).read_bytes()
    def test_exact_closure_and_control(self):
        check(self.targets,self.reader)
    def test_changed_missing_duplicate_widened_rules(self):
        text=self.reader(CONTROL).decode();lines=text.splitlines(keepends=True)
        for bad in (text.replace('UNUSEDPARAM','WIDTH',1),''.join(lines[:-1]),
                    text+lines[-1],text.replace('*/src/','*src/',1),
                    text.replace("'RV_REG_ZERO'","'*'",1),
                    text.replace('n2l_vga_bus_fixture.vga_req','*',1)):
            with self.assertRaises(AssertionError):check_control(bad)
    def test_each_of_twelve_source_header_drifts(self):
        self.assertEqual(len(PINS),12)
        for path in PINS:
            with self.subTest(path=path),self.assertRaises(AssertionError):
                check(self.targets,lambda p:self.reader(p)+(b'\n' if p==path else b''))
    def test_target_order_membership_budget_and_suppression(self):
        for field,value in [('top','other'),('max_cycles',2001),('timeout_seconds',61),
                            ('clock_hz',12500000),('default_seed',86),('public_depth',2),
                            ('build_args',['-Wno-fatal'])]:
            bad=copy.deepcopy(self.targets);bad['n2l_vga_bus_contract'][field]=value
            with self.subTest(field=field),self.assertRaises(AssertionError):check(bad,self.reader)
        bad=copy.deepcopy(self.targets);bad['n2l_mmu_epoch']['sources'].insert(0,CONTROL)
        with self.assertRaises(AssertionError):check(bad,self.reader)
        bad=copy.deepcopy(self.targets);bad['n2l_vga_bus_contract']['sources'].reverse()
        with self.assertRaises(AssertionError):check(bad,self.reader)
    def test_existing_disabled_scanout_subjects_exact(self):
        current=set(check_control(self.reader(CONTROL).decode())[::2])
        old=set(rules(self.reader('src/nand2linux/dv/display/n2l_vga_disabled_lint.v').decode())[::2])
        actual={row for row in current if row[1].endswith('/n2l_vga.sv')}
        self.assertEqual(len(actual),9)
        self.assertTrue(actual<=old)
    def test_field_feedback_or_changed_scanout_rejected(self):
        # These negative product/fixture mutations cannot retain admission:
        # the bit-DAG proof and structural-disable premise are source-bound.
        bus='src/nand2linux/rtl/other/n2l_bus.sv'
        fixture=self.reader(FIXTURE)
        changes={FIXTURE:fixture.replace(b"SCANOUT_ENABLE(1'b0)",b"SCANOUT_ENABLE(1'b1)"),
                 bus:self.reader(bus).replace(
                     b'core_vga_Q103H && core_write_Q103H',
                     b'|vga_req_Q103H.lane_wr_en',1)}
        for path,data in changes.items():
            self.assertNotEqual(data,self.reader(path))
            with self.assertRaises(AssertionError):
                check(self.targets,lambda p:data if p==path else self.reader(p))

if __name__=='__main__':unittest.main()
