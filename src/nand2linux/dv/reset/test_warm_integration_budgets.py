"""Catch stale composed-test watchdogs before paying for a SoC compilation."""
import json
from pathlib import Path
import unittest

from .warm_reset_block_model import SIM_PROFILE, FAST_PROFILE, derive_bounds
from .warm_consumers_oracle import CASE_BUDGET
from . import test_warm_reset_soc as idle
from . import test_warm_reset_soc_stalls as stalls
from src.nand2linux.dv.platform.test_platform_registers import sdram_powerup_cycles


class IntegrationBudgets(unittest.TestCase):
    def test_registered_limits_match_owned_composed_bounds(self):
        root = Path(__file__).resolve().parents[4]
        targets = json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']
        for name,module in [('n2l_warm_reset_soc',idle),('n2l_warm_reset_soc_stalls',stalls),
                            ('n2l_warm_reset_soc_fast',idle),('n2l_warm_reset_soc_stalls_fast',stalls)]:
            startup = sdram_powerup_cycles()+module.STARTUP_MARGIN_CYCLES
            profile = FAST_PROFILE if name.endswith('_fast') else SIM_PROFILE
            expected = module.cycle_budget(startup,derive_bounds(profile))
            with self.subTest(target=name):
                self.assertEqual(targets[name]['max_cycles'],expected)
        for name in ('n2l_warm_consumers_response','n2l_warm_consumers_refresh'):
            with self.subTest(target=name):
                self.assertEqual(targets[name]['max_cycles'],CASE_BUDGET)


if __name__ == '__main__':
    unittest.main()
