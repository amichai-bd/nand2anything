"""Fence must witness an original speculative owner's own full-line effect."""
import unittest
from .test_pipeline_fetch_fence import require_original_prefetch_effect


def effect(line,cycle=102,**changes):
    row=dict(cycle=cycle,ic_terminal=1,ic_terminal_line=line,ic_array_write=1,
             ic_cancel=0,ic_cancel_line=0,ic_hit_terminal=0,ic_hit_line=0)
    row.update(changes)
    return row


class OriginalPrefetchEffect(unittest.TestCase):
    def test_original_owner_and_its_bounded_effect(self):
        owed={10:dict(tag=6,ahead=False,stage='memory')}
        row=effect(10)
        self.assertEqual(require_original_prefetch_effect(owed,[row],100,103),[row])
        for bad in (effect(11),effect(10,99),effect(10,103),effect(10,ic_array_write=0),
                    effect(10,ic_cancel=1,ic_cancel_line=10),effect(10,ic_hit_terminal=1,ic_hit_line=10)):
            with self.subTest(bad=bad),self.assertRaisesRegex(AssertionError,'original speculative owner full-line'):
                require_original_prefetch_effect(owed,[bad],100,103)

    def test_extra_cancel_plus_unrelated_demand_fill_is_rejected(self):
        owed={10:dict(tag=5,ahead=False,stage='memory'),11:dict(tag=6,ahead=True,stage='lookup')}
        with self.assertRaisesRegex(AssertionError,'original speculative memory-prefetch owner'):
            require_original_prefetch_effect(owed,[effect(10)],100,103)
        # Even an original tag6 owner cannot borrow another owner's array effect.
        owed[11]=dict(tag=6,ahead=False,stage='lookup')
        with self.assertRaisesRegex(AssertionError,'original speculative owner full-line'):
            require_original_prefetch_effect(owed,[effect(10)],100,103)
