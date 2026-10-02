"""Jack compiler: exact VM for each construct, and Jack semantics run on the emulator."""
from pathlib import Path
import unittest

from src.nand2tetris.tools.hack_asm import assemble
from src.nand2tetris.tools.hack_emu import HackEmulator
from src.nand2tetris.tools.hack_vm import translate
from src.nand2tetris.tools.jack_compiler import JackError, compile_jack, tokenize

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def run_jack(main_source, budget=2_000_000):
    """Compile Main plus the test-local OS stub, run until Sys.init returns."""
    units = [("Main", compile_jack(main_source, "Main.jack"))]
    for path in sorted((FIXTURES / "os_stub").glob("*.jack")):
        units.append((path.stem, compile_jack(path.read_text(), path.name)))
    emulator = HackEmulator(assemble(translate(units, bootstrap=True)))
    emulator.run(budget)
    assert emulator.halted, "program did not finish within the budget"
    return emulator


def signed(value):
    return value - 0x10000 if value & 0x8000 else value


class TokenizerTests(unittest.TestCase):
    def test_token_kinds_and_comments(self):
        text = 'class A { // x\n /* multi\n line */ let s = "hi // there"; let c = \'z\'; let n = 12; }'
        tokens = [(kind, value) for kind, value, _ in tokenize(text)]
        self.assertEqual([("keyword", "class"), ("id", "A"), ("sym", "{"), ("keyword", "let"), ("id", "s"),
                          ("sym", "="), ("str", "hi // there"), ("sym", ";"), ("keyword", "let"), ("id", "c"),
                          ("sym", "="), ("int", "122"), ("sym", ";"), ("keyword", "let"), ("id", "n"),
                          ("sym", "="), ("int", "12"), ("sym", ";"), ("sym", "}")], tokens)
        self.assertEqual(3, tokenize(text)[3][2], "line numbers follow newlines inside comments")

    def test_tokenizer_errors(self):
        for text, fragment in [("let x = 40000;", "exceeds 32767"), ("let x = #;", "unexpected character"),
                               ("/* open", "unterminated block comment")]:
            with self.assertRaises(JackError) as raised:
                tokenize(text)
            self.assertIn(fragment, str(raised.exception))


class CodegenTests(unittest.TestCase):
    def test_class_with_every_construct(self):
        source = """
        class Point {
            static int count;
            field int x, y;
            constructor Point new(int ax, int ay) {
                let x = ax; let y = ay;
                let count = count + 1;
                return this;
            }
            method int sum() { return x + y; }
            method void move(int dx) {
                var int i;
                var Array a;
                let i = 0;
                while (i < dx) {
                    let x = x + 1;
                    let i = i + 1;
                }
                let a = Array.new(2);
                let a[1] = -y;
                if (a[1] = 0) { do Output.printInt(sum()); } else { do move(~dx); }
                return;
            }
            function boolean check(Point p, char c) {
                var String s;
                let s = "ab";
                if (p.sum() > (c * 2)) { return true; }
                return false | null;
            }
        }
        """
        vm = compile_jack(source)
        fragments = [
            "function Point.new 0\npush constant 2\ncall Memory.alloc 1\npop pointer 0\n",  # constructor
            "push argument 0\npop this 0\n", "push static 0\npush constant 1\nadd\npop static 0\n",
            "push pointer 0\nreturn\nfunction Point.sum 0\npush argument 0\npop pointer 0\n",  # method prologue
            "function Point.move 2\n", "label WHILE1\npush local 0\npush argument 1\nlt\nnot\nif-goto WHILE_END2\n",
            "goto WHILE1\nlabel WHILE_END2\n",
            "push local 1\npush constant 1\nadd\npush this 1\nneg\npop temp 0\npop pointer 1\npush temp 0\npop that 0\n",
            "push local 1\npush constant 1\nadd\npop pointer 1\npush that 0\npush constant 0\neq\nnot\nif-goto IF_ELSE3\n",
            "push pointer 0\ncall Point.sum 1\ncall Output.printInt 1\npop temp 0\ngoto IF_END4\nlabel IF_ELSE3\n",
            "push pointer 0\npush argument 1\nnot\ncall Point.move 2\npop temp 0\nlabel IF_END4\npush constant 0\nreturn\n",
            "function Point.check 1\npush constant 2\ncall String.new 1\npush constant 97\ncall String.appendChar 2\n",
            "push argument 0\ncall Point.sum 1\npush argument 1\npush constant 2\ncall Math.multiply 2\ngt\nnot\n",
            "push constant 0\nnot\nreturn\n", "push constant 0\npush constant 0\nor\nreturn\n",
        ]
        for fragment in fragments:
            self.assertIn(fragment, vm, fragment)
        self.assertEqual(4, vm.count("function Point."))

    def test_if_else_with_returning_branches_ends_a_subroutine(self):
        source = """
        class Main {
            function int sign(int v) {
                if (v < 0) { return -1; } else { if (v = 0) { return 0; } else { return 1; } }
            }
            function void main() {
                var Array out;
                let out = 1000;
                let out[0] = Main.sign(-7);
                let out[1] = Main.sign(0);
                let out[2] = Main.sign(9);
                return;
            }
        }
        """
        emulator = run_jack(source)
        self.assertEqual([-1, 0, 1], [signed(v) for v in emulator.ram[1000:1003]])
        for bad in ("if (v < 0) { return 1; }", "if (v < 0) { return 1; } else { let v = 0; }",
                    "while (v < 0) { return 1; }"):
            with self.assertRaisesRegex(JackError, "must end with a return statement"):
                compile_jack("class A { function int f(int v) { %s } }" % bad)

    def test_errors_name_file_and_line(self):
        cases = [
            ("class A {\n function void f() {\n let q = 1;\n return; } }", "A.jack: line 3: undefined variable 'q'"),
            ("class A { function void f() { var int x; let x = 1 } }", "expected ';'"),
            ("class A { function int f() { do A.g(); } }", "must end with a return"),
            ("class A { function int f() { return; } }", "returns no value"),
            ("class A { function void f() { return 1; } }", "returns a value"),
            ("class A { field int v; function int f() { return v; } }", "field 'v' used in a function"),
            ("class A { function int f() { return this; } }", "'this' used in a function"),
            ("class A { method int m() { return 1; } function int f() { return m(); } }", "called from a function"),
            ("class A { constructor int new() { return 1; } }", "returns its own class type"),
            ("class A { function void f(int a, int a) { return; } }", "duplicate variable"),
            ("class A { function void f() { return; } } class B {}", "only one class"),
            ("", "empty source"),
        ]
        for source, fragment in cases:
            with self.assertRaises(JackError) as raised:
                compile_jack(source, "A.jack")
            self.assertIn(fragment, str(raised.exception), source)


class SemanticsTests(unittest.TestCase):
    """Programs poke results into RAM[1000..]; the stub OS supplies Memory/Math/String."""

    def results(self, body, count):
        source = """
        class Main {
            function int fib(int n) {
                if (n < 2) { return n; }
                return Main.fib(n - 1) + Main.fib(n - 2);
            }
            function void main() { var Array out; %s return; }
        }
        """ % body
        emulator = run_jack(source)
        return [signed(v) for v in emulator.ram[1000:1000 + count]], emulator


    def test_operators_evaluate_left_to_right_without_precedence(self):
        values, _ = self.results("""
            let out = 1000;
            let out[0] = 2 + 3 * 4;          // (2+3)*4
            let out[1] = 2 + (3 * 4);
            let out[2] = 100 / 7 - 1;
            let out[3] = -(5 - 8);
            let out[4] = ~0;
            let out[5] = (6 & 3) | 8;
            let out[6] = 'A' + 1;
            let out[7] = (3 < 4) + (4 < 3) + (3 = 3) + (3 > 1);
        """, 8)
        self.assertEqual([20, 14, 13, 3, -1, 10, 66, -3], values)

    def test_control_flow_and_locals(self):
        values, _ = self.results("""
            var int i, sum, evens;
            let out = 1000;
            let i = 1; let sum = 0; let evens = 0;
            while (i < 11) {
                let sum = sum + i;
                if ((i & 1) = 0) { let evens = evens + 1; } else { let evens = evens; }
                let i = i + 1;
            }
            if (sum > 100) { let out[0] = 1; } else { let out[0] = sum; }
            let out[1] = evens;
            if (false) { let out[2] = 1; }
            let out[3] = Main.fib(10);
        """, 4)
        self.assertEqual([55, 5, 0, 55], values)

    def test_objects_methods_fields_and_statics(self):
        source = """
        class Main {
            function void main() {
                var Vec a, b;
                var Array out;
                let out = 1000;
                let a = Vec.new(1, 2);
                let b = Vec.new(10, 20);
                do a.add(b);
                do a.add(b);
                let out[0] = a.getX();
                let out[1] = a.getY();
                let out[2] = Vec.made();
                let out[3] = a.dot(b);
                let out[4] = b.getX();
                return;
            }
        }
        """
        vec = """
        class Vec {
            field int x, y;
            static int made;
            constructor Vec new(int ax, int ay) { let x = ax; let y = ay; let made = made + 1; return this; }
            method int getX() { return x; }
            method int getY() { return y; }
            method void add(Vec other) { let x = x + other.getX(); let y = y + other.getY(); return; }
            method int dot(Vec o) { return (x * o.getX()) + (y * o.getY()); }
            function int made() { return made; }
        }
        """
        units = [("Main", compile_jack(source)), ("Vec", compile_jack(vec))]
        for path in sorted((FIXTURES / "os_stub").glob("*.jack")):
            units.append((path.stem, compile_jack(path.read_text(), path.name)))
        emulator = HackEmulator(assemble(translate(units)))
        emulator.run(500_000)
        self.assertTrue(emulator.halted)
        self.assertEqual([21, 42, 2, 21 * 10 + 42 * 20, 10], emulator.ram[1000:1005])

    def test_arrays_and_strings(self):
        values, emulator = self.results("""
            var Array a, b;
            var String s;
            var int i;
            let out = 1000;
            let a = Array.new(5);
            let b = Array.new(3);
            let i = 0;
            while (i < 5) { let a[i] = i * i; let i = i + 1; }
            let b[0] = 2; let b[1] = 4; let b[2] = a[b[0]];
            let out[0] = a[4];
            let out[1] = b[2];
            let out[2] = a[b[1]] + a[b[0] + 1];
            let s = "Hi!";
            let out[3] = s.length();
            let out[4] = s.charAt(1);
            do s.appendChar('?');
            do Sys.print(s);
            do Sys.putc(10);
            let out[5] = s.length();
        """, 6)
        self.assertEqual([16, 4, 25, 3, 105, 4], values)
        self.assertEqual(b"Hi!?\n", bytes(emulator.uart))

    def test_recursion_and_function_calls_across_classes(self):
        values, emulator = self.results("""
            let out = 1000;
            let out[0] = Main.fib(15);
            let out[1] = Math.multiply(-3, 7);
            let out[2] = Memory.peek(1000);
            do Sys.printInt(Main.fib(15));
        """, 3)
        self.assertEqual([610, -21, 610], values)
        self.assertEqual(b"610", bytes(emulator.uart))


if __name__ == "__main__":
    unittest.main()
