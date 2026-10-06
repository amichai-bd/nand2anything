"""VM translator: arithmetic, segments, branching, call/return and bootstrap run on the emulator."""
import unittest

from src.nand2tetris.tools.hack_asm import assemble
from src.nand2tetris.tools.hack_emu import HackEmulator
from src.nand2tetris.tools.hack_vm import VmError, translate

STACK = 256


def run(units, bootstrap=False, budget=200_000, setup=None, jit=True):
    """Translate, assemble and run; the emulator stops at the halt loop."""
    if isinstance(units, str):
        units = [("Test", units)]
    emulator = HackEmulator(assemble(translate(units, bootstrap=bootstrap)), jit=jit)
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

    def test_indirect_push_sees_preceding_stack_writes(self):
        # THIS/THAT at 256 reads the word the previous push wrote. Interpreted
        # and JIT emulator paths execute the same assembly independently.
        for pointer, reader in ((0, "this"), (1, "that")):
            prefix = f"""
                push constant 256
                pop pointer {pointer}
                push constant 1
                push {reader} 0
            """
            for jit in (False, True):
                with self.subTest(reader=reader, jit=jit, consumer="add"):
                    self.assertEqual([2], stack(run(prefix + "add\n", jit=jit)))
                with self.subTest(reader=reader, jit=jit, consumer="pop temp 0"):
                    emulator = run(prefix + "pop temp 0\n", jit=jit)
                    self.assertEqual([1], stack(emulator))
                    self.assertEqual(1, emulator.ram[5])

    def test_segment_reads_of_sp_and_stack_words_see_delayed_pushes(self):
        # Outside a function LCL/ARG may point anywhere; THIS = 0 reads SP.
        cases = [("this 0", {3: 0}, 257), ("this 1", {3: 255}, 7),
                 ("local 0", {1: 256}, 7), ("argument 1", {2: 255}, 7),
                 ("local 0", {1: 0}, 257)]
        for read, setup, expected in cases:
            for jit in (False, True):
                with self.subTest(read=read, setup=setup, jit=jit):
                    program = f"push constant 7\npush {read}\npop temp 0\n"
                    emulator = run(program, setup=setup, jit=jit)
                    self.assertEqual(expected, emulator.ram[5])
                    self.assertEqual([7], stack(emulator))

    def test_out_of_frame_words_alias_pointers_and_stack_words(self):
        # Outside a function ARG = 0 makes argument 3 the THIS register. In a
        # function with no locals, local 0 is the first working-stack word.
        top = "push argument 3\npush constant 7\npop pointer 0\n"
        framed = [("Sys", "function Sys.init 0\ncall T.f 0\npop temp 0\nlabel L\ngoto L\n"),
                  ("T", "function T.f 0\npush constant 1\npush constant 2\npop local 0\nreturn\n")]
        for jit in (False, True):
            with self.subTest(jit=jit, case="argument 3 is THIS"):
                self.assertEqual([254], stack(run(top, setup={2: 0, 3: 254}, jit=jit)))
            with self.subTest(jit=jit, case="local 0 is a stack word"):
                emulator = run(framed, bootstrap=True, budget=2000, jit=jit)
                self.assertEqual(2, emulator.ram[5])

    def test_real_stack_top_compares_with_a_constant(self):
        # A label spills the stack; the comparison then pops the real top.
        for op, value, expected in (("eq", 5, 1), ("lt", 32768 - 1, 0), ("gt", 7, 1)):
            program = f"""
                push constant {value}
                label L
                push constant 5
                {op}
                if-goto Y
                push constant 10
                goto E
                label Y
                push constant 1
                label E
            """
            with self.subTest(op=op):
                self.assertEqual([10 if expected == 0 else 1], stack(run(program)))
                self.assertEqual([0xFFFF if expected else 0],
                                 stack(run(f"push constant {value}\nlabel L\npush constant 5\n{op}\n")))

    def test_local_and_argument_words_may_alias(self):
        # A zero-argument call puts ARG + 5 at LCL: argument 5 is local 0.
        # Reads of one stay snapshots across stores to the other, both ways.
        variants = [("", "push constant 9\npop {w}\n", 1),
                    ("push constant 2\nadd\n", "push constant 9\npop {w}\n", 3),
                    ("", "push {w}\npush constant 1\nadd\npop {w}\n", 1)]
        for read, write in (("argument 5", "local 0"), ("local 0", "argument 5")):
            for middle, store, expected in variants:
                body = f"push constant 1\npop local 0\npush {read}\n{middle}" + store.format(w=write)
                program = [("Sys", "function Sys.init 1\n" + body + "pop temp 0\npush constant 0\nreturn\n")]
                for jit in (False, True):
                    with self.subTest(read=read, store=store, middle=middle, jit=jit):
                        emulator = run(program, bootstrap=True, budget=5000, jit=jit)
                        self.assertTrue(emulator.halted)
                        self.assertEqual(expected, emulator.ram[5])

    def test_words_with_one_base_or_fixed_addresses_still_fold(self):
        # Same base with different indices, and distinct fixed words, are
        # disjoint: these sums stay in D with no stack traffic.
        for program, folds in (("push local 0\npush constant 1\nadd\npop local 1\n", "D=D+1"),
                               ("push temp 0\npush temp 1\nadd\npush static 2\nadd\npop temp 3\n", "D=D+M"),
                               ("push this 0\npush constant 1\nadd\npop this 0\n", "M=M+1")):
            with self.subTest(program=program):
                asm = translate([("Test", "function Test.f 2\n" + program)], bootstrap=False)
                self.assertIn(folds, asm)
                self.assertNotIn("AM=M+1", asm.split("(Test.f)")[1].split("($HALT)")[0].replace(
                    "@SP\nAM=M+1\nA=A-1\nM=D\n@SP\nAM=M+1\nA=A-1\nM=D\n", ""))

    def test_long_runtime_expressions_preserve_stack_semantics(self):
        # Both previously valid programs fit in Hack ROM. Expression lowering
        # must not depend on Python's recursion limit.
        for tail, expected in [("push temp 0\nadd\n" * 1100, 1101),
                               ("neg\n" * 1101, 65535)]:
            with self.subTest(expected=expected):
                emulator = run("push temp 0\n" + tail, setup={5: 1})
                self.assertTrue(emulator.halted)
                self.assertEqual([expected], stack(emulator))

    def test_random_programs_match_a_direct_vm_interpreter(self):
        """Seeded random programs with branches, pointer writes and LCL/ARG/
        THIS/THAT aimed at SP, the stack and the heap, at top level and as a
        function body on a frame of 0-3 arguments and 0-3 locals: optimized
        translation on both emulator paths against `interpret`. Programs that
        read an unallocated word (at or above SP) or R13-R15 have no defined
        result and are skipped."""
        import random
        checked = 0
        for seed, framed in ((93, False), (102, False), (93, True), (102, True)):
            rng = random.Random(seed)
            for _ in range(1200 if framed else 800):
                lines, setup = random_program(rng, framed)
                expected = interpret(lines, setup)
                if expected is None:
                    continue
                checked += 1
                text = "\n".join(lines) + "\n"
                rom = assemble(translate([("Test", text)], bootstrap=False))
                for jit in (False, True):
                    emulator = HackEmulator(rom, jit=jit)
                    emulator.ram[0] = STACK
                    for address, value in setup.items():
                        emulator.ram[address] = value
                    emulator.run(200_000)
                    self.assertTrue(emulator.halted)
                    actual = (emulator.ram[0], emulator.ram[1:13], stack(emulator),
                              emulator.ram[3000:3004])
                    self.assertEqual(expected, actual, f"seed {seed} framed {framed} jit {jit}\n{text}")
        self.assertEqual(CHECKED, checked)


SEGMENT_POINTER = {"local": 1, "argument": 2, "this": 3, "that": 4}
CHECKED = 1605  # programs with a defined result across the four seeded runs


def random_program(rng, framed=False):
    """Random VM text plus initial RAM. A framed program starts with
    `function T.f k` on a frame built in RAM: n arguments, five saved words,
    LCL = SP. Its local and argument indices reach one word past the frame."""
    lines, depth, setup = [], 0, {}
    sp, pointers, locals_count, arguments = STACK, [0, 250, 255, 256, 257, 258, 3000], 4, 4
    if framed:
        arguments, locals_count = rng.randrange(4), rng.randrange(4)
        sp = STACK + arguments + 5
        setup = {0: sp, 1: sp, 2: STACK}
        setup.update({address: 1000 + address for address in range(STACK, sp)})
        pointers = [0, 1, 2, STACK, sp - 1, sp, sp + 1, 3000]
        lines.append(f"function T.f {locals_count}")
    frame_local = arguments + 5  # argument index of local 0 (ARG + n + 5 = LCL)
    if framed:
        locals_count += 1
        arguments += 5 + locals_count
    limits = {"local": locals_count, "argument": arguments, "this": 4, "that": 4, "temp": 4, "pointer": 2}
    segments = list(limits) + (["local", "argument"] * 6 if framed else [])
    for _ in range(rng.randrange(5, 30)):
        if framed:  # no labels: they would spill the reads that may alias
            kind = rng.choice(["const", "push", "push", "op", "pop"] if depth else ["const", "push"])
        else:
            kind = rng.choice(["const", "push", "push", "op", "pop", "label", "branch"] if depth
                              else ["const", "push", "label"])
        if kind == "label":
            lines.append(f"label B{len(lines)}")
        elif kind == "branch":
            n = len(lines)
            lines.append(rng.choice(["push constant 3", "push constant 256", "push this 0",
                                     "push that 1", "push local 0", "push temp 0"]))
            lines += [rng.choice(["eq", "lt", "gt"])] + ["not"] * rng.randrange(3)
            lines += [f"if-goto T{n}", "push constant 100", f"goto J{n}",
                      f"label T{n}", "push constant 200", f"label J{n}"]
        elif kind == "const":
            lines.append(f"push constant {rng.choice([0, 1, 2, 255, 256, 257, 258, 3000, 32767, rng.randrange(20)])}")
            depth += 1
        elif kind in ("push", "pop"):
            segment = rng.choice(segments)
            index = rng.randrange(limits[segment])
            if framed and segment == "argument" and rng.random() < 0.5:
                index = frame_local + rng.randrange(locals_count)  # also a local word
            lines.append(f"{kind} {segment} {index}")
            depth += 1 if kind == "push" else -1
        else:
            op = rng.choice(["neg", "not", "add", "sub", "and", "or", "eq", "gt", "lt"])
            if op not in ("neg", "not"):
                if depth < 2:
                    lines.append("push constant 3")
                    depth += 1
                depth -= 1
            lines.append(op)
    setup.update({r: rng.choice(pointers) for r in (3, 4)})
    if not framed:
        setup.update({r: rng.choice(pointers) for r in (1, 2)})
    setup.update({address: address for address in range(3000, 3004)})
    return lines, setup


def interpret(lines, setup):
    """Direct VM semantics. Returns (SP, RAM[1:13], stack, RAM[3000:3004]),
    or None when the program reads an unallocated word or R13-R15, or writes
    SP or a word at or above SP."""
    ram = [0] * 32768
    ram[0] = STACK
    for address, value in setup.items():
        ram[address] = value

    def address(segment, index):
        if segment == "temp":
            return 5 + index
        if segment == "pointer":
            return 3 + index
        return (ram[SEGMENT_POINTER[segment]] + index) & 0x7FFF

    labels = {line.split()[1]: n for n, line in enumerate(lines) if line.startswith("label ")}
    pc = 0
    while pc < len(lines):
        words = lines[pc].split()
        pc += 1
        if words[0] == "label":
            continue
        if words[0] == "function":
            for _ in range(int(words[2])):
                ram[ram[0]] = 0
                ram[0] += 1
            continue
        if words[0] == "goto":
            pc = labels[words[1]]
            continue
        if words[0] == "if-goto":
            ram[0] -= 1
            if ram[ram[0]]:
                pc = labels[words[1]]
            continue
        if words[0] == "push":
            if words[1] == "constant":
                value = int(words[2])
            else:
                where = address(words[1], int(words[2]))
                if where >= ram[0] or 13 <= where <= 15:
                    return None
                value = ram[where]
            ram[ram[0]] = value & 0xFFFF
            ram[0] += 1
            continue
        if words[0] == "pop":
            ram[0] -= 1
            where = address(words[1], int(words[2]))
            if where == 0 or where >= ram[0]:
                return None
            ram[where] = ram[ram[0]]
            continue
        if words[0] in ("neg", "not"):
            value = ram[ram[0] - 1]
            ram[ram[0] - 1] = (~value if words[0] == "not" else -value) & 0xFFFF
            continue
        ram[0] -= 1
        right, left = ram[ram[0]], ram[ram[0] - 1]
        result = {"add": left + right, "sub": left - right, "and": left & right, "or": left | right,
                  "eq": -(left == right), "gt": -(signed(left) > signed(right)),
                  "lt": -(signed(left) < signed(right))}[words[0]]
        ram[ram[0] - 1] = result & 0xFFFF
    return ram[0], ram[1:13], ram[STACK:ram[0]], ram[3000:3004]
