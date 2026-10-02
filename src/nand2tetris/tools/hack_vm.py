"""VM-to-Hack translator: stack VM text (one unit per source file) to assembly.

Written from the public Hack VM semantics: push/pop over the constant, local,
argument, this, that, temp, pointer and static segments; add, sub, neg, eq,
gt, lt, and, or, not; label, goto, if-goto; function, call, return. Calls and
returns share one `$CALL` and one `$RETURN` routine so each call site costs
16 ROM words. The optional bootstrap sets SP=256 and calls `Sys.init`.
See wiki/tools/n2t-sw/SPEC.md.
"""
from __future__ import annotations


SEGMENT_BASE = {"local": "LCL", "argument": "ARG", "this": "THIS", "that": "THAT"}
BINARY = {"add": "M=D+M", "sub": "M=M-D", "and": "M=D&M", "or": "M=D|M"}
UNARY = {"neg": "M=-M", "not": "M=!M"}
ORDER = {"gt": "JGT", "lt": "JLT"}  # signed, via the shared $GT/$LT routines
PUSH_D = ["@SP", "AM=M+1", "A=A-1", "M=D"]
POP_D = ["@SP", "AM=M-1", "D=M"]


class VmError(ValueError):
    """Translation failed; the message names the unit and line."""


class Translator:
    def __init__(self) -> None:
        self.out: list[str] = []
        self.labels = 0
        self.function = ""
        self.unit = ""
        self.uses_calls = False
        self.uses_order: set[str] = set()
        self.defined: set[str] = set()
        self.called: set[str] = set()

    def emit(self, *lines: str) -> None:
        self.out.extend(lines)

    def unique(self, prefix: str) -> str:
        self.labels += 1
        return f"${prefix}.{self.labels}"

    # -- segments ------------------------------------------------------------
    def address(self, segment: str, index: int) -> list[str]:
        """Leave the target address in A (and, for D-free forms, nothing else)."""
        if segment in SEGMENT_BASE:
            base = SEGMENT_BASE[segment]
            if index == 0:
                return [f"@{base}", "A=M"]
            if index == 1:
                return [f"@{base}", "A=M+1"]
            return [f"@{index}", "D=A", f"@{base}", "A=D+M"]
        if segment == "temp":
            if not 0 <= index <= 7:
                raise VmError(f"temp index {index} out of range 0..7")
            return [f"@R{5 + index}"]
        if segment == "pointer":
            if index not in (0, 1):
                raise VmError(f"pointer index {index} must be 0 or 1")
            return ["@THIS" if index == 0 else "@THAT"]
        if segment == "static":
            return [f"@{self.unit}.{index}"]
        raise VmError(f"unknown segment '{segment}'")

    def push(self, segment: str, index: int) -> None:
        if segment == "constant":
            if not 0 <= index <= 0x7FFF:
                raise VmError(f"constant {index} out of range 0..32767")
            self.emit(f"@{index}", "D=A", *PUSH_D)
            return
        self.emit(*self.address(segment, index), "D=M", *PUSH_D)

    def pop(self, segment: str, index: int) -> None:
        if segment == "constant":
            raise VmError("cannot pop to constant")
        target = self.address(segment, index)
        if len(target) <= 2:
            self.emit(*POP_D, *target, "M=D")
        else:  # address needs D: compute it first, park in R13
            self.emit(*target[:-1], "D=D+M", "@R13", "M=D", *POP_D, "@R13", "A=M", "M=D")

    # -- arithmetic ----------------------------------------------------------
    def arithmetic(self, op: str) -> None:
        if op in BINARY:
            self.emit(*POP_D, "A=A-1", BINARY[op])
        elif op in UNARY:
            self.emit("@SP", "A=M-1", UNARY[op])
        elif op == "eq":  # modular subtraction is exact for equality
            label = self.unique("CMP")
            self.emit(*POP_D, "A=A-1", "D=M-D", "M=-1", f"@{label}", "D;JEQ",
                      "@SP", "A=M-1", "M=0", f"({label})")
        elif op in ORDER:
            self.uses_order.add(op)
            ret = self.unique("RET")
            self.emit(f"@{ret}", "D=A", f"@${op.upper()}", "0;JMP", f"({ret})")
        else:
            raise VmError(f"unknown command '{op}'")

    # -- flow ----------------------------------------------------------------
    def scoped(self, label: str) -> str:
        return f"{self.function}${label}"

    def label(self, name: str) -> None:
        self.emit(f"({self.scoped(name)})")

    def goto(self, name: str) -> None:
        self.emit(f"@{self.scoped(name)}", "0;JMP")

    def if_goto(self, name: str) -> None:
        self.emit(*POP_D, f"@{self.scoped(name)}", "D;JNE")

    # -- functions -----------------------------------------------------------
    def function_decl(self, name: str, locals_count: int) -> None:
        if name in self.defined:
            raise VmError(f"function '{name}' defined twice")
        self.defined.add(name)
        self.function = name
        self.emit(f"({name})")
        if locals_count:
            self.emit("D=0")
            for _ in range(locals_count):
                self.emit(*PUSH_D)

    def call(self, name: str, args: int) -> None:
        self.uses_calls = True
        self.called.add(name)
        ret = self.unique("RET")
        self.emit(f"@{ret}", "D=A", *PUSH_D,          # push return address
                  f"@{args}", "D=A", "@R13", "M=D",   # R13 = argument count
                  f"@{name}", "D=A", "@R14", "M=D",   # R14 = callee
                  "@$CALL", "0;JMP", f"({ret})")

    def return_(self) -> None:
        self.uses_calls = True
        self.emit("@$RETURN", "0;JMP")

    def runtime(self) -> None:
        """Shared call/return routines plus the halt loop (emitted once)."""
        self.emit("($HALT)", "@$HALT", "0;JMP")
        for op in sorted(self.uses_order):
            self.order_routine(op)
        if not self.uses_calls:
            return
        self.emit("($CALL)")
        for base in ("LCL", "ARG", "THIS", "THAT"):
            self.emit(f"@{base}", "D=M", *PUSH_D)
        self.emit("@SP", "D=M", "@5", "D=D-A", "@R13", "D=D-M", "@ARG", "M=D",  # ARG = SP-5-n
                  "@SP", "D=M", "@LCL", "M=D",                                   # LCL = SP
                  "@R14", "A=M", "0;JMP")
        self.emit("($RETURN)",
                  "@LCL", "D=M", "@R13", "M=D",                 # R13 = frame
                  "@5", "A=D-A", "D=M", "@R14", "M=D",          # R14 = return address
                  *POP_D, "@ARG", "A=M", "M=D",                 # *ARG = result
                  "@ARG", "D=M+1", "@SP", "M=D")                # SP = ARG+1
        for base in ("THAT", "THIS", "ARG", "LCL"):
            self.emit("@R13", "AM=M-1", "D=M", f"@{base}", "M=D")
        self.emit("@R14", "A=M", "0;JMP")

    def order_routine(self, op: str) -> None:
        """Signed x > y (gt) or x < y (lt) over the top two stack words, with
        the return address in D. Operands of different sign decide by the sign
        of x; equal signs cannot overflow the subtraction."""
        name = f"${op.upper()}"
        x_neg_y_pos, x_pos_y_neg = ("FALSE", "TRUE") if op == "gt" else ("TRUE", "FALSE")
        self.emit(f"({name})", "@R15", "M=D",            # R15 = return address
                  *POP_D, "@R13", "M=D",                 # R13 = y; x stays at SP-1
                  f"@{name}.YNEG", "D;JLT",
                  "@SP", "A=M-1", "D=M", f"@{name}.SAME", "D;JGE",   # y >= 0, x >= 0
                  f"@{name}.{x_neg_y_pos}", "0;JMP",                   # y >= 0, x < 0
                  f"({name}.YNEG)",
                  "@SP", "A=M-1", "D=M", f"@{name}.SAME", "D;JLT",   # y < 0, x < 0
                  f"@{name}.{x_pos_y_neg}", "0;JMP",                   # y < 0, x >= 0
                  f"({name}.SAME)", "@R13", "D=D-M", f"@{name}.TRUE", f"D;{ORDER[op]}",
                  f"({name}.FALSE)", "@SP", "A=M-1", "M=0", "@R15", "A=M", "0;JMP",
                  f"({name}.TRUE)", "@SP", "A=M-1", "M=-1", "@R15", "A=M", "0;JMP")

    # -- driver --------------------------------------------------------------
    def bootstrap(self) -> None:
        self.emit("@256", "D=A", "@SP", "M=D")
        self.call("Sys.init", 0)
        self.emit("@$HALT", "0;JMP")

    def unit_text(self, unit: str, text: str) -> None:
        self.unit = unit
        self.function = unit
        for number, raw in enumerate(text.splitlines(), 1):
            parts = raw.split("//", 1)[0].split()
            if not parts:
                continue
            try:
                self.command(parts)
            except (VmError, ValueError, IndexError) as error:
                message = error if isinstance(error, VmError) else f"malformed '{raw.strip()}'"
                raise VmError(f"{unit}.vm line {number}: {message}") from None

    def command(self, parts: list[str]) -> None:
        op = parts[0]
        if op in ("push", "pop") and len(parts) == 3:
            (self.push if op == "push" else self.pop)(parts[1], int(parts[2]))
        elif op in ("label", "goto", "if-goto") and len(parts) == 2:
            {"label": self.label, "goto": self.goto, "if-goto": self.if_goto}[op](parts[1])
        elif op == "function" and len(parts) == 3:
            self.function_decl(parts[1], int(parts[2]))
        elif op == "call" and len(parts) == 3:
            self.call(parts[1], int(parts[2]))
        elif op == "return" and len(parts) == 1:
            self.return_()
        elif len(parts) == 1:
            self.arithmetic(op)
        else:
            raise ValueError(op)


def translate(units: list[tuple[str, str]], bootstrap: bool = True) -> str:
    """Translate (unit name, VM text) pairs into one Hack assembly program."""
    translator = Translator()
    if bootstrap:
        translator.bootstrap()
    for unit, text in units:
        translator.unit_text(unit, text)
    missing = sorted(translator.called - translator.defined)
    if missing:
        raise VmError(f"call to undefined function(s): {', '.join(missing)}")
    translator.runtime()
    return "\n".join(translator.out) + "\n"
