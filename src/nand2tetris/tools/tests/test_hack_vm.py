"""VM translator: arithmetic, segments, branching, call/return and bootstrap run on the emulator."""
import unittest

from src.nand2tetris.tools.hack_asm import assemble
from src.nand2tetris.tools.hack_emu import HackEmulator
from src.nand2tetris.tools.hack_vm import VmError, translate

STACK = 256


def run(units, bootstrap=False, budget=200_000, setup=None):
    """Translate, assemble and run; the emulator stops at the halt loop."""
    if isinstance(units, str):
        units = [("Test", units)]
    emulator = HackEmulator(assemble(translate(units, bootstrap=bootstrap)))
    if not bootstrap:
        emulator.ram[0] = STACK
    for address, value in (setup or {}).items():
        emulator.ram[address] = value
    emulator.run(budget)
    return emulator


def stack(emulator):
    return [emulator.ram[address] for address in range(STACK, emulator.ram[0])]


def signed(value):
    return value - 0x10000 if value & 0x8000 else value


class ArithmeticTests(unittest.TestCase):
    def test_binary_and_unary_operators(self):
        emulator = run("""
            push constant 7
            push constant 3
            sub          // 4
            push constant 5
            add          // 9
            push constant 2
            neg          // 9 -2
            push constant 12
            push constant 10
            and          // 9 -2 8
            push constant 1
            or           // 9 -2 9
            not          // 9 -2 -10
            push constant 3
            push constant 32767
            add          // ... -32766 (wraps)
        """)
        self.assertEqual([9, -2, -10, -32766], [signed(v) for v in stack(emulator)])

    def test_comparisons_yield_true_as_minus_one(self):
        program = "\n".join(f"push constant {x}\npush constant {y}\n{op}" for x, y, op in [
            (5, 5, "eq"), (5, 6, "eq"), (6, 5, "gt"), (5, 5, "gt"), (5, 6, "lt"), (6, 5, "lt")])
        emulator = run(program + "\npush constant 0\nnot\npush constant 1\nneg\nlt\n")
        self.assertEqual([-1, 0, -1, 0, -1, 0, 0], [signed(v) for v in stack(emulator)])

    def test_signed_comparison_over_the_full_range(self):
        """gt/lt are exact for every sign combination, including extremes
        whose difference overflows 16 bits; eq is exact by modular subtraction."""
        cases = [(32767, -1), (-32768, 1), (-32768, 32767), (32767, -32768), (-1, -2), (-2, -1),
                 (0, -32768), (-32768, -32768), (5, 5), (-1, 1), (1, -1), (32767, 32767), (-32767, -32768)]
        program = []
        for x, y in cases:
            for op in ("gt", "lt", "eq"):
                for value in (x, y):  # -32768 = -32767 - 1
                    program += ([f"push constant {abs(value)}"] + (["neg"] if value < 0 else [])
                                if value > -32768 else ["push constant 32767", "neg", "push constant 1", "sub"])
                program.append(op)
        expected = [-int(r) for x, y in cases for r in (x > y, x < y, x == y)]
        emulator = run("\n".join(program) + "\n", budget=50_000)
        self.assertTrue(emulator.halted)
        self.assertEqual(expected, [signed(v) for v in stack(emulator)])


class SegmentTests(unittest.TestCase):
    def test_pointer_and_indexed_segments(self):
        setup = {1: 300, 2: 400, 3: 3000, 4: 3010, 300: 11, 302: 13, 401: 21, 3000: 31, 3011: 41}
        emulator = run("""
            push local 0      // 11
            push local 2      // 13
            push argument 1   // 21
            push this 0       // 31
            push that 1       // 41
            add
            add
            add
            add               // 117
            pop temp 3
            push constant 9
            pop local 1
            push constant 8
            pop argument 5
            push constant 7
            pop this 2
            push constant 6
            pop that 0
            push temp 3
            push constant 5000
            pop pointer 0
            push constant 5001
            pop pointer 1
            push pointer 0
            push pointer 1
        """, setup=setup)
        self.assertEqual([117, 5000, 5001], stack(emulator))
        self.assertEqual(117, emulator.ram[8])
        self.assertEqual((9, 8, 7, 6), (emulator.ram[301], emulator.ram[405], emulator.ram[3002], emulator.ram[3010]))
        self.assertEqual((5000, 5001), (emulator.ram[3], emulator.ram[4]))

    def test_static_segments_are_per_unit(self):
        units = [("A", "push constant 1\npop static 0\npush constant 2\npop static 1\n"),
                 ("B", "push constant 3\npop static 0\npush static 0\n")]
        emulator = run(units)
        self.assertEqual([3], stack(emulator))
        emulator2 = run(units + [("C", "push static 0\n")])
        self.assertEqual([3, 0], stack(emulator2), "C.0 is a distinct, untouched static")
        self.assertEqual({1, 2, 3} | {0}, set(emulator.ram[16:20]))


class BranchingTests(unittest.TestCase):
    def test_loop_sums_one_to_ten(self):
        emulator = run("""
            push constant 0
            pop temp 0        // sum
            push constant 10
            pop temp 1        // i
            label LOOP
            push temp 1
            push constant 0
            eq
            if-goto DONE
            push temp 0
            push temp 1
            add
            pop temp 0
            push temp 1
            push constant 1
            sub
            pop temp 1
            goto LOOP
            label DONE
            push temp 0
        """)
        self.assertEqual([55], stack(emulator))
        self.assertTrue(emulator.halted)


class FunctionTests(unittest.TestCase):
    FACTORIAL = """
        function Fact.fact 1
        push argument 0
        push constant 2
        lt
        if-goto BASE
        push argument 0
        push argument 0
        push constant 1
        sub
        call Fact.fact 1
        call Fact.mul 2
        return
        label BASE
        push constant 1
        return
        function Fact.mul 1
        push constant 0
        pop local 0
        label LOOP
        push argument 1
        push constant 0
        eq
        if-goto DONE
        push local 0
        push argument 0
        add
        pop local 0
        push argument 1
        push constant 1
        sub
        pop argument 1
        goto LOOP
        label DONE
        push local 0
        return
    """

    def test_recursive_call_restores_the_frame(self):
        caller = "function Sys.init 0\npush constant 6\ncall Fact.fact 1\nreturn\n"
        setup = {1: 1000, 2: 1001, 3: 1002, 4: 1003}
        emulator = run([("Sys", caller), ("Fact", self.FACTORIAL)], bootstrap=True, setup=setup)
        self.assertEqual(720, emulator.ram[STACK], "Sys.init returned fact(6)")
        self.assertEqual(STACK + 1, emulator.ram[0])
        self.assertEqual([1000, 1001, 1002, 1003], emulator.ram[1:5], "bases restored on return")
        self.assertTrue(emulator.halted)

    def test_locals_start_at_zero_and_args_bind_in_order(self):
        program = """
            function Sys.init 0
            push constant 100
            call T.f 1
            return
            function T.f 2
            push local 0
            push local 1
            add
            push argument 0
            push constant 10
            call T.g 1
            sub
            add
            return
            function T.g 0
            push argument 0
            push constant 1
            add
            return
        """
        # T.f's locals live at 267 and 268: bootstrap frame 256..260, the
        # argument at 261, T.f's saved frame 262..266.
        emulator = run(program, bootstrap=True, setup={267: 777, 268: 777})
        self.assertEqual(100 - 11, emulator.ram[STACK])
        self.assertTrue(emulator.halted)

    def test_bootstrap_sets_sp_and_calls_sys_init(self):
        units = [("Sys", "function Sys.init 0\ncall Main.main 0\nreturn\n"),
                 ("Main", "function Main.main 0\npush constant 42\npop static 0\npush constant 0\nreturn\n")]
        emulator = run(units, bootstrap=True)
        self.assertTrue(emulator.halted, "Sys.init returned into the halt loop")
        self.assertEqual(42, emulator.ram[16])
        self.assertEqual(STACK + 1, emulator.ram[0], "Sys.init's return value stays on the stack")
        asm = translate(units, bootstrap=False)
        self.assertNotIn("Sys.init", asm.split("(Sys.init)")[0])


class ErrorTests(unittest.TestCase):
    def check(self, text, fragment):
        with self.assertRaises(VmError) as raised:
            translate([("Unit", text)])
        self.assertIn(fragment, str(raised.exception))

    def test_messages_name_unit_and_line(self):
        self.check("push constant 1\nfrob\n", "Unit.vm line 2: unknown command 'frob'")
        self.check("push bogus 1\n", "unknown segment")
        self.check("push constant 32768\n", "out of range")
        self.check("pop constant 1\n", "cannot pop")
        self.check("push temp 8\n", "temp index 8")
        self.check("pop pointer 2\n", "pointer index")
        self.check("push constant\n", "malformed")
        self.check("push constant x\n", "malformed")
        self.check("function F.a 0\nreturn\nfunction F.a 0\nreturn\n", "defined twice")

    def test_undefined_functions_are_rejected(self):
        with self.assertRaisesRegex(VmError, "undefined function\\(s\\): Sys.init"):
            translate([("Main", "function Main.main 0\nreturn\n")], bootstrap=True)
        with self.assertRaisesRegex(VmError, "undefined function\\(s\\): Lib.f, Lib.g"):
            translate([("Main", "call Lib.g 0\ncall Lib.f 1\n")], bootstrap=False)


if __name__ == "__main__":
    unittest.main()
