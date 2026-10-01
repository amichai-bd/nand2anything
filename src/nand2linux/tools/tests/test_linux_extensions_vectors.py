"""Drift guard for the extracted Linux extensions oracle (issue #102 C6 port).

The root's source-only extraction comparison at c3eeca5b... showed the shared
coroutine emits exactly the 25 programs of the retained test with identical
assembly bodies, trap tuples and default 20000-cycle bounds. This test pins
that fact offline: `execute` is replaced by a recorder, no compiler, simulator
or product HDL is touched, and the bound threading of the start-up allowance is
checked on every program. It is not HDL evidence.
"""
import asyncio
import hashlib
import json
import unittest
from pathlib import Path

from src.nand2linux.dv.platform import test_linux_extensions as oracle

# sha256 of json.dumps([(body, traps) for each program in order]) at the extraction head
PINNED_PROGRAM_DIGEST = 'f824b372eb1d54d4869a664f0e65abe1e2a1f2dfe577b96770be2f9e74fa8900'


def replay(startup):
    recorded = []
    original = oracle.execute

    async def recorder(dut, body, *, traps=(), bound=oracle.RETIRE_BOUND):
        recorded.append((body, list(traps), bound))
        # the M/S/U program asserts on the privilege set of its events
        return [{'priv': p, 'trap': False, 'trap_cause': 0} for p in (0, 1, 3)]

    oracle.execute = recorder
    try:
        count = asyncio.run(oracle.linux_extensions_vectors(object(), startup=startup))
    finally:
        oracle.execute = original
    return count, recorded


class LinuxExtensionsVectorsTests(unittest.TestCase):
    def test_exactly_25_programs_with_pinned_bodies_and_traps(self):
        count, recorded = replay(0)
        self.assertEqual((count, len(recorded), oracle.PROGRAM_COUNT), (25, 25, 25))
        digest = hashlib.sha256(json.dumps([(b, t) for b, t, _ in recorded]).encode()).hexdigest()
        self.assertEqual(digest, PINNED_PROGRAM_DIGEST)
        self.assertEqual({b for _, _, b in recorded}, {20000})
        # group sizes: AMO bundle, 3 misaligned/illegal, M/S/U, legal WFI, 5 U negatives, 6 S policy, Sv32, 7 PTE
        traps = [tuple(t) for _, t, _ in recorded]
        self.assertEqual(traps[0], ())
        self.assertEqual(traps[1:4], [(4,), (6,), (2,)])
        self.assertEqual(traps[4], (8, 9))
        self.assertEqual(traps[5], ())
        self.assertEqual(traps[6:11], [(2,)] * 5)
        self.assertEqual(traps[11:17], [(2,)] * 6)
        self.assertEqual(traps[17], (13, 9))
        self.assertEqual(traps[18:], [(13,), (13,), (13,), (15,), (13,), (13,), (12,)])

    def test_startup_allowance_extends_every_bound(self):
        count, recorded = replay(6500)
        self.assertEqual(count, 25)
        self.assertEqual({b for _, _, b in recorded}, {20000 + 6500})
        self.assertEqual(hashlib.sha256(json.dumps([(b, t) for b, t, _ in recorded]).encode()).hexdigest(), PINNED_PROGRAM_DIGEST)

    def test_retained_wrapper_is_a_cocotb_test_that_checks_the_count(self):
        source = Path(oracle.__file__).read_text()
        self.assertIn('@cocotb.test()\nasync def linux_extensions(dut):\n    await initialize(dut)\n    count=await linux_extensions_vectors(dut)\n    assert count==PROGRAM_COUNT', source)
        self.assertEqual(source.count('@cocotb.test()'), 1)


if __name__ == '__main__':
    unittest.main()
