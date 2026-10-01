"""G5 exact source/target admission, no compiler or simulator."""
import ast
import copy
import json
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[4]
CASES={
    "n2l_vga_scanout": "canonical_raster",
    "n2l_vga_palette": "canonical_palette",
    "n2l_vga_runtime_disabled": "canonical_runtime_disabled",
    "n2l_vga_structural_disabled": "canonical_structural_disabled",
    "n2l_vga_color_before7": "canonical_color_before_7",
    "n2l_vga_color_after19": "canonical_color_after_19",
    "n2l_vga_disable_before19": "canonical_disable_before_19",
    "n2l_vga_enable_after7": "canonical_enable_after_7",
    "n2l_vga_reset_reacquire": "canonical_reset_reacquire"
}
SOURCES=[
    "src/nand2linux/dv/other/n2l_unit_lint.v",
    "src/nand2linux/rtl/core/n2l_pkg.sv",
    "src/common/rtl/n2a_sync_ram.sv",
    "src/common/rtl/n2a_sync_ram_held.sv",
    "src/common/rtl/n2a_sdp_ram_dc_portable.sv",
    "src/nand2linux/rtl/other/n2l_vga_ram.sv",
    "src/nand2linux/rtl/other/n2l_vga_sync_gen.sv",
    "src/nand2linux/rtl/other/n2l_vga_engine.sv",
    "src/nand2linux/rtl/other/n2l_vga.sv",
    "src/nand2linux/dv/display/n2l_vga_scanout_fixture.sv"
]


def check(targets):
    for name,case in CASES.items():
        t=targets[name]
        off=name=='n2l_vga_structural_disabled'
        assert t['kind']=='cocotb'
        assert t['top']==('n2l_vga_scanout_disabled_fixture' if off else 'n2l_vga_scanout_fixture')
        disabled=['src/nand2linux/dv/display/n2l_vga_disabled_lint.v']
        expected=(SOURCES[:2]+disabled+SOURCES[2:]+['src/nand2linux/dv/display/n2l_vga_scanout_disabled_fixture.sv'] if off else SOURCES)
        assert t['sources']==expected
        assert t['test_module']=='src.nand2linux.dv.display.test_vga_scanout'
        assert t['testcase']==case
        assert (t['clock_hz'],t['max_cycles'],t['timeout_seconds'],t['default_seed'],t['public_depth'])==(25000000,2000000,120,85,1)


class G5RegistryTests(unittest.TestCase):
    def targets(self):
        return json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']

    def test_exact_nine_cases_and_sources(self):
        targets=self.targets();check(targets)
        tree=ast.parse((ROOT/'src/nand2linux/dv/display/test_vga_scanout.py').read_text())
        tests={n.name for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.decorator_list}
        self.assertEqual(tests,set(CASES.values()))
        for path in SOURCES:self.assertTrue((ROOT/path).is_file())
        wrapper=(ROOT/'src/nand2linux/dv/display/n2l_vga_scanout_disabled_fixture.sv').read_text()
        self.assertIn("n2l_vga_scanout_fixture #(.SCANOUT_ENABLE(1'b0))",wrapper)

    def test_mutants_fail_closed(self):
        original=self.targets()
        for key,value in [('testcase','canonical_palette'),('max_cycles',3000000),
                          ('timeout_seconds',121),('default_seed',86),
                          ('top','n2l_halt_fixture'),('sources',SOURCES[1:]),
                          ('sources',SOURCES+['src/nand2linux/dv/platform/n2l_halt_lint.v'])]:
            with self.subTest(key=key,value=value):
                bad=copy.deepcopy(original);bad['n2l_vga_scanout'][key]=value
                with self.assertRaises(AssertionError):check(bad)
        bad=copy.deepcopy(original);bad['n2l_vga_structural_disabled']['top']='n2l_vga_scanout_fixture'
        with self.assertRaises(AssertionError):check(bad)

    def test_control_rules_not_changed(self):
        from src.nand2linux.tools.tests.test_rtl_paths import check_cached_lint_control,G5_TARGET_NAMES
        check_cached_lint_control((ROOT/SOURCES[0]).read_text())
        self.assertEqual(set(G5_TARGET_NAMES),set(CASES))

    def test_accepted_raster_bus_and_superseded_interfaces_stay_distinct(self):
        mapping=json.loads((ROOT/'src/nand2linux/cfg/consolidation_map.json').read_text())
        rows=mapping['obligations']
        by_name={r['target']:r for r in rows}
        for name in ('n2l_display','n2l_display_disabled_two_frames',
                     'n2l_display_boundaries_7','n2l_display_boundaries_19'):
            row=by_name[name]
            self.assertEqual(row['status'],'covered')
            self.assertIn('bbd94b8',{e['commit'][:7] for e in row['retained_evidence']})
            if 'boundaries' in name:
                self.assertIn('833f859',{e['commit'][:7] for e in row['retained_evidence']})
                self.assertIn('not standalone deletion authority',row['dependency_before_deletion'])
        for name in ('n2l_display_palette_two_frames','n2l_display_counter_events','n2l_display_age'):
            row=by_name[name]
            self.assertEqual(row['status'],'superseded-interface')
            self.assertFalse(row['retained_evidence'])
            self.assertIn('do not exist',row['canonical_successor'])


if __name__=='__main__':unittest.main()
