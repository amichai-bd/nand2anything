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


class PeepholeTests(unittest.TestCase):
    def test_constant_fold_and_inplace_increment(self):
        program = """
            push constant 20
            push constant 22
            add
            pop temp 0
            push temp 0
            push constant 1
            add
            pop temp 0
            push temp 0
        """
        asm = translate([("Test", program)], bootstrap=False)
        self.assertIn("@42", asm)
        self.assertNotIn("@20", asm)
        self.assertIn("M=M+1", asm)
        emulator = run(program)
        self.assertEqual([43], stack(emulator))
        self.assertEqual(43, emulator.ram[5])

    def test_constant_zero_stores_directly(self):
        asm = translate([("Test", "push constant 0\npop temp 1\npush temp 1\n")], bootstrap=False)
        self.assertIn("M=0", asm)
        self.assertEqual([0], stack(run("push constant 0\npop temp 1\npush temp 1\n")))

    def test_compare_against_a_constant_jumps_without_the_shared_routine(self):
        program = """
            push constant 0
            pop temp 0
            label LOOP
            push temp 0
            push constant 3
            lt
            not
            if-goto DONE
            push temp 0
            push constant 1
            add
            pop temp 0
            goto LOOP
            label DONE
            push temp 0
        """
        asm = translate([("Test", program)], bootstrap=False)
        self.assertNotIn("@$LT", asm)
        self.assertIn("D;JGE", asm)
        self.assertEqual([3], stack(run(program)))

    def test_two_memory_operands_still_use_the_signed_routine(self):
        """-32768 and -1 differ by a value that overflows a 16-bit subtract."""
        program = """
            push constant 32767
            neg
            push constant 1
            sub
            pop temp 0
            push constant 1
            neg
            pop temp 1
            push temp 0
            push temp 1
            gt
            push temp 1
            push temp 0
            gt
        """
        asm = translate([("Test", program)], bootstrap=False)
        self.assertIn("@$GT", asm)
        self.assertEqual([0, -1], [signed(v) for v in stack(run(program))])

    def test_a_push_is_a_snapshot_across_an_indirect_write(self):
        # temp 0 is RAM 5. The value already pushed must stay 1 after pop that
        # overwrites that same word.
        program = """
            push constant 1
            pop temp 0
            push temp 0
            push constant 5
            pop pointer 1
            push constant 9
            pop that 0
        """
        emulator = run(program + "\npush constant 0\nadd\n")
        self.assertEqual([1], stack(emulator))
        self.assertEqual(9, emulator.ram[5])

    def test_indirect_push_is_a_snapshot_across_direct_segment_writes(self):
        # THIS/THAT may point to any writable segment, including base registers.
        cases = [("temp", 5, {}), ("local", 300, {1: 300}),
                 ("argument", 400, {2: 400}), ("static", 16, {}),
                 ("pointer", 3, {})]
        for reader in ("this", "that"):
            reader_pointer = 0 if reader == "this" else 1
            for destination, address, setup in cases:
                with self.subTest(reader=reader, destination=destination):
                    destination_index = 0
                    program = f"""
                        push constant {address}
                        pop pointer {reader_pointer}
                        push constant 1
                        pop {destination} {destination_index}
                        push {reader} 0
                        push constant 2
                        add
                        push constant 9
                        pop {destination} {destination_index}
                    """
                    # A pointer write may change the reader's own base; choose
                    # the other base for initializing pointer 0's aliased word.
                    if destination == "pointer" and reader == "this":
                        program = program.replace("pop pointer 0\n", "pop pointer 1\n", 1)
                        program = program.replace("push this 0", "push that 0")
                    self.assertEqual([3], stack(run(program, setup=setup)))

    def test_long_runtime_expressions_preserve_stack_semantics(self):
        # Both previously valid programs fit in Hack ROM. Expression lowering
        # must not depend on Python's recursion limit.
        for tail, expected in [("push temp 0\nadd\n" * 1100, 1101),
                               ("neg\n" * 1101, 65535)]:
            with self.subTest(expected=expected):
                emulator = run("push temp 0\n" + tail, setup={5: 1})
                self.assertTrue(emulator.halted)
                self.assertEqual([expected], stack(emulator))

    def test_straight_line_programs_match_a_direct_interpreter(self):
        import random
        segments = ["local", "argument", "this", "that", "temp"]

        class Ref:
            def __init__(self):
                self.ram = [0] * 700
                self.sp = STACK
                self.ram[1], self.ram[2], self.ram[3], self.ram[4] = 300, 400, 500, 600

            def push(self, value):
                self.ram[self.sp] = value & 0xFFFF
                self.sp += 1

            def pop(self):
                self.sp -= 1
                return self.ram[self.sp]

            def address(self, segment, index):
                if segment == "temp":
                    return 5 + index
                return self.ram[{"local": 1, "argument": 2, "this": 3, "that": 4}[segment]] + index

            def step(self, words):
                op = words[0]
                if op == "push" and words[1] == "constant":
                    self.push(int(words[2]))
                elif op == "push":
                    self.push(self.ram[self.address(words[1], int(words[2]))])
                elif op == "pop":
                    self.ram[self.address(words[1], int(words[2]))] = self.pop()
                elif op in ("neg", "not"):
                    value = self.pop()
                    self.push(~value if op == "not" else -value)
                else:
                    right, left = self.pop(), self.pop()
                    signed_left = signed(left)
                    signed_right = signed(right)
                    result = {
                        "add": left + right, "sub": left - right, "and": left & right, "or": left | right,
                        "eq": -(signed_left == signed_right), "gt": -(signed_left > signed_right),
                        "lt": -(signed_left < signed_right),
                    }[op]
                    self.push(result)

        rng = random.Random(93)
        for _ in range(40):
            lines = []
            depth = 0
            for _step in range(40):
                kind = rng.choice(["const", "push", "op", "pop"] if depth else ["const", "push"])
                if kind == "const":
                    lines.append(f"push constant {rng.choice([0, 1, 2, 32767, rng.randrange(30)])}")
                    depth += 1
                elif kind == "push":
                    segment = rng.choice(segments)
                    index = rng.randrange(8 if segment == "temp" else 4)
                    lines.append(f"push {segment} {index}")
                    depth += 1
                elif kind == "pop" and depth:
                    segment = rng.choice(segments)
                    index = rng.randrange(8 if segment == "temp" else 4)
                    lines.append(f"pop {segment} {index}")
                    depth -= 1
                else:
                    op = rng.choice(["neg", "not", "add", "sub", "and", "or", "eq", "gt", "lt"])
                    if op in ("neg", "not"):
                        if depth < 1:
                            lines.append("push constant 0")
                            depth += 1
                        lines.append(op)
                    else:
                        while depth < 2:
                            lines.append(f"push constant {rng.randrange(6)}")
                            depth += 1
                        lines.append(op)
                        depth -= 1
            text = "\n".join(lines) + "\n"
            fresh = Ref()
            for line in lines:
                fresh.step(line.split())
            emulator = run(text, setup={1: 300, 2: 400, 3: 500, 4: 600})
            self.assertTrue(emulator.halted)
            self.assertEqual(list(fresh.ram[STACK:fresh.sp]), stack(emulator))
            self.assertEqual(fresh.ram[5:13], emulator.ram[5:13])
            for base in (300, 400, 500, 600):
                self.assertEqual(fresh.ram[base:base + 4], emulator.ram[base:base + 4], text)
