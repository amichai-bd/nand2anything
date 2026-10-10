"""Unit tests for the frozen-suite overlay registry (#407)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import n2l_perf_suite as suite  # noqa: E402


class RegistryTest(unittest.TestCase):
    def test_soc_targets_reuse_tree_sources_and_drop_unknown_parameters(self):
        root = Path(tempfile.mkdtemp())
        ovl, tree = root / 'ovl', root / 'tree'
        main = {name: dict(kind='cocotb', top='t', sources=['main.sv'], parameters=dict(ICACHE_WAY_WIDTH=2))
                for name in ('n2l_cpu_profile', 'n2l_donut_cpu', 'n2l_vipt_ipc', 'n2l_store_miss_soc')}
        old = dict(n2l_donut_cpu=dict(top='f', sources=['old.sv']),
                   n2l_vipt_ipc=dict(top='n2l_halt_fixture', sources=['soc.sv']))
        for base, targets in ((ovl, main), (tree, old)):
            (base / 'src/nand2linux/cfg').mkdir(parents=True)
            (base / 'src/nand2linux/cfg/targets.json').write_text(json.dumps(dict(targets=targets)))
        suite.OVL = ovl
        path, names = suite.registry(tree)
        reg = json.loads(path.read_text())['targets']
        self.assertEqual(names, ['n2l_donut_cpu', 'n2l_donut_soc', 'n2l_store_miss_soc', 'n2l_vipt_ipc'])
        self.assertEqual(reg['n2l_donut_cpu']['sources'], ['old.sv'])
        self.assertEqual(reg['n2l_store_miss_soc']['sources'], ['soc.sv'])
        self.assertNotIn('parameters', reg['n2l_store_miss_soc'])
        self.assertEqual(reg['n2l_donut_soc']['testcase'], 'donut_soc')


if __name__ == '__main__':
    unittest.main()
