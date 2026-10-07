"""Exact-subject admission: never a whole-project or class waiver."""
import copy
import hashlib
import json
from pathlib import Path
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/display/n2l_vga_bus_lint.v'
# The control has UNUSEDPARAM pairs for the ten N2L_MAILBOX_* package parameters the fixture never
# decodes and UNOPTFLAT pairs for the four hostwin/mailbox decode sentinels (608 rows); the fixture
# ties off the eight hostwin/mailbox n2l_bus arms.
CONTROL_SHA = '978fef4205afc6db373248ddb664920a3ed29aa95a5191316d18716457e88d03'
# PINS bind the bus admission arbitration, the VGA sources and the memory primitives.
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = {
    "src/nand2linux/rtl/core/n2l_pkg.sv": "c9ff509da065ffc8c37ce08b438c364e3a3d00b9b975dde773140a3eee3755fd",
    "src/common/rtl/n2a_sync_ram.sv": "0691c3987a461375028ed3b4286c5929b6042dfa92567a1d85d2eb8535a0628c",
    "src/common/rtl/n2a_sync_ram_held.sv": "8ba716b909452fbd65307471dd1e6593080d47ef5ce3e9a357ceb68215c4142b",
    "src/common/rtl/n2a_sdp_ram_dc_portable.sv": "3708c9a17f0f9766b1ce7ed8ffaa943d1e76a10ffde0c5e63f61572258043dca",
    "src/nand2linux/rtl/other/n2l_vga_ram.sv": "b30c042a3cd7cc31269d5ac65e5fc2b110e256eb99b890d5ad2717fd176b34a2",
    "src/nand2linux/rtl/other/n2l_vga_sync_gen.sv": "557eacf250f7b3ada4441c5292d8d347adbb602dc881377cf54effe2b589bfbd",
    "src/nand2linux/rtl/other/n2l_vga_engine.sv": "257f14d025e456fb3b3d5fe150f6c65ff9694bf99666fba1f226b8da549c70eb",
    "src/nand2linux/rtl/other/n2l_vga.sv": "af465c8178f7a5aa255ed9b14ce4a331cbf531ad09f174512ab85eea51ab231d",
    "src/nand2linux/rtl/other/n2l_bus.sv": "0d0afda866c615e668d391ac0729854429ade7909af95d123d27bbc842fd1150",
    "src/nand2linux/dv/display/n2l_vga_bus_fixture.sv": "4f97584c1bd0c81a651194f44e8fe01d49fb7268681e30102257b00a96255ff3",
    "src/common/rtl/macros.vh": "28e04763dc2994cf3f80185251bac85851deeeb221a1efd68687b112c6b75105",
    "src/common/rtl/assertion_macros.vh": "cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210"
}
ALIASES = ('vga_req','warm_req','plic_req','clint_req','host_warm',
           'host_plic','host_clint','host_vga',
           # hostwin/mailbox decode sentinels (same struct-witness false loop)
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
    assert len(rows)==len(set(rows))==614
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
        'n2l_vga_bus_contract', 'n2l_vga_host_arbitration', 'n2l_hostbridge_contention',
        'n2l_load_byte_mask'}
    t=targets['n2l_vga_bus_contract']
    assert t['sources']==[CONTROL]+list(PINS)[:10]
    assert (t['kind'],t['top'],t['test_module'],t['testcase'],t['clock_hz'],
            t['max_cycles'],t['timeout_seconds'],t['default_seed'],t['public_depth'])==(
        'cocotb','n2l_vga_bus_fixture','src.nand2linux.dv.display.test_vga_bus',
        'canonical_vga_bus',25000000,2000,60,85,1)
    assert set(t)=={'kind','description','top','sources','test_module','testcase',
                   'clock_hz','max_cycles','timeout_seconds','default_seed','public_depth'}
    # The load byte-mask check (#176) drives the same fixture and closure
    mask = targets['n2l_load_byte_mask']
    assert (mask['sources'], mask['top'], mask['test_module'], mask['testcase']) == (
        t['sources'], t['top'], 'src.nand2linux.dv.cache.test_load_byte_mask', 'load_byte_mask')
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
