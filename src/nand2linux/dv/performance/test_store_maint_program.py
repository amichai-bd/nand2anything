"""Host checks for the pending-store maintenance program and its oracle."""
import unittest

from .store_maint_program import BASE, LEAF_PTE, PATCH, Oracle, build


def run(program, limit=400):
    model, seen = Oracle(program), {}
    for _ in range(limit):
        pc = model.pc
        observation = model.step()
        assert not observation.trap, (hex(pc), observation)
        seen.setdefault(pc, []).append(observation)
        if pc == program['marks']['stop']:
            return model, seen
    raise AssertionError('program did not reach its stop loop')


class MaintenanceProgram(unittest.TestCase):
    def test_each_phase_shares_one_instruction_line_with_its_stores(self):
        p = build()
        stores = [(p['marks'][f'store_{i}'], address) for i, (address, _) in enumerate(p['stores'])]
        for phase, (operation, lines) in p['phases'].items():
            op = p['marks'][operation]
            with self.subTest(phase=phase):
                self.assertEqual(sorted(a >> 4 for pc, a in stores if pc >> 4 == op >> 4), sorted(lines))
        stop = p['marks']['stop']
        self.assertEqual([a >> 4 for pc, a in stores if pc >> 4 == stop >> 4], p['halt_lines'])
        self.assertLess(stop, PATCH)

    def test_oracle_results_and_final_memory(self):
        p = build()
        model, seen = run(p)
        for mark, occurrence, register, value in p['results']:
            got = seen[p['marks'][mark]][occurrence]
            self.assertEqual((got.rd_address, got.rd_write_data), (register, value), mark)
        for address, value in p['expected'].items():
            self.assertEqual(model.memory[address // 4], value, hex(address))

    def test_oracle_sees_remap_and_patch(self):
        # Without the PTE store the translated load would return old data;
        # without the patch store the called routine would return 1.
        for victim, mark, occurrence in ((LEAF_PTE, 'load_new', 0), (PATCH, 'patch', 1)):
            p = build()
            index = [a for a, _ in p['stores']].index(victim)
            p['words'][(p['marks'][f'store_{index}'] - BASE) // 4] = 0x13
            _, seen = run(p)
            expected = [v for m, o, _, v in p['results'] if (m, o) == (mark, occurrence)][0]
            with self.subTest(mark=mark):
                self.assertNotEqual(seen[p['marks'][mark]][occurrence].rd_write_data, expected)


if __name__ == '__main__':
    unittest.main()
