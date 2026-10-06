"""VM-to-Hack translator: stack VM text (one unit per source file) to assembly.

Written from the public Hack VM semantics: push/pop over the constant, local,
argument, this, that, temp, pointer and static segments; add, sub, neg, eq,
gt, lt, and, or, not; label, goto, if-goto; function, call, return. Calls and
returns share one `$CALL` and one `$RETURN` routine so each call site costs
16 ROM words. The optional bootstrap sets SP=256 and calls `Sys.init`.

Straight-line code is lowered with local peepholes (constant folding, direct
push/pop, in-place add/sub, compare-and-branch). They do not change results.
See wiki/tools/n2t-sw/SPEC.md.
"""
from __future__ import annotations


SEGMENT_BASE = {"local": "LCL", "argument": "ARG", "this": "THIS", "that": "THAT"}
BINARY = {"add": "M=D+M", "sub": "M=M-D", "and": "M=D&M", "or": "M=D|M"}
UNARY = {"neg": "M=-M", "not": "M=!M"}
ORDER = {"gt": "JGT", "lt": "JLT"}  # signed, via the shared $GT/$LT routines
OPS = set(BINARY) | set(UNARY) | set(ORDER) | {"eq"}
PUSH_D = ["@SP", "AM=M+1", "A=A-1", "M=D"]
POP_D = ["@SP", "AM=M-1", "D=M"]
_ALU = {"add": "D=D+M", "sub": "D=M-D", "and": "D=D&M", "or": "D=D|M"}


class VmError(ValueError):
    """Translation failed; the message names the unit and line."""


def _signed(value: int) -> int:
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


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
        self.cmds: list[tuple] = []
        self.vstack: list[tuple] = []
        self.expr_ops = 0
        # world / loc_ver / base_gen stamp every segment read. A write bumps
        # the stamp so a delayed read cannot see memory from before the write.
        self.world = 0
        self.loc_ver: dict[tuple, int] = {}
        self.base_gen = {"this": 0, "that": 0}
        self.frame_locals: int | None = None  # locals of the current function

    def emit(self, *lines: str) -> None:
        self.out.extend(lines)

    def unique(self, prefix: str) -> str:
        self.labels += 1
        return f"${prefix}.{self.labels}"

    # -- segments ------------------------------------------------------------
    def address(self, segment: str, index: int) -> list[str]:
        """Leave the target address in A."""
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

    def addr_clobbers_d(self, segment: str, index: int) -> bool:
        return segment in SEGMENT_BASE and index > 1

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
    def label(self, name: str) -> None:
        self.emit(f"({self.function}${name})")

    def goto(self, name: str) -> None:
        self.emit(f"@{self.function}${name}", "0;JMP")

    def if_goto(self, name: str) -> None:
        self.emit(*POP_D, f"@{self.function}${name}", "D;JNE")

    # -- functions -----------------------------------------------------------
    def emit_function(self, name: str, locals_count: int) -> None:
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

    # -- peephole lowering ---------------------------------------------------
    def loc_key(self, seg: str, idx: int, unit: str | None = None) -> tuple:
        if seg != "static":
            return (seg, idx, "")
        return (seg, idx, self.unit if unit is None else unit)

    def mem_node(self, seg: str, idx: int) -> tuple:
        key = self.loc_key(seg, idx)
        base = 0
        if seg in ("this", "that"):
            base = self.base_gen[seg]
        elif seg == "pointer":
            base = self.base_gen["this" if idx == 0 else "that"]
        return ("m", seg, idx, self.world, self.loc_ver.get(key, 0), base, self.unit)

    def epoch_ok(self, node: tuple) -> bool:
        _, seg, idx, world, ver, base, unit = node
        if world != self.world or self.loc_ver.get(self.loc_key(seg, idx, unit), 0) != ver:
            return False
        if seg in ("this", "that"):
            return self.base_gen[seg] == base
        if seg == "pointer":
            return self.base_gen["this" if idx == 0 else "that"] == base
        return True

    def note_write(self, seg: str, idx: int) -> None:
        """A write invalidates delayed reads of that word. A write to a word
        that may be anywhere (`may_alias`) invalidates every delayed read.
        Distinct frame, temp and static words do not alias each other. Reads
        that may be anywhere are spilled before every write."""
        if self.may_alias(seg, idx):
            self.world += 1
            return
        if seg == "pointer":
            which = "this" if idx == 0 else "that"
            self.base_gen[which] += 1
        key = self.loc_key(seg, idx)
        self.loc_ver[key] = self.loc_ver.get(key, 0) + 1

    def may_alias(self, seg: str, idx: int) -> bool:
        """True when the word may be any RAM word: SP, a pointer, another
        segment or the operand stack. THIS/THAT can point anywhere. In a
        function frame, local i below the local count and argument i below
        5 + local count (arguments, saved frame, locals) lie under the working
        stack; outside a function, or past those words, LCL/ARG words are
        treated like THIS/THAT."""
        if seg in ("this", "that"):
            return True
        if seg not in ("local", "argument"):
            return False
        if self.frame_locals is None:
            return True
        limit = self.frame_locals + (5 if seg == "argument" else 0)
        return idx >= limit

    def contains_loc(self, node: tuple, seg: str, idx: int) -> bool:
        kind = node[0]
        if kind == "m":
            return node[1] == seg and node[2] == idx and (seg != "static" or node[6] == self.unit)
        if kind == "uop":
            return self.contains_loc(node[2], seg, idx)
        if kind == "bop":
            return self.contains_loc(node[2], seg, idx) or self.contains_loc(node[3], seg, idx)
        return False

    def contains_anywhere(self, node: tuple) -> bool:
        """True when `node` reads a word that may be anywhere (`may_alias`)."""
        kind = node[0]
        if kind == "m":
            return self.may_alias(node[1], node[2])
        if kind == "uop":
            return self.contains_anywhere(node[2])
        if kind == "bop":
            return self.contains_anywhere(node[2]) or self.contains_anywhere(node[3])
        return False

    def contains_indirect(self, node: tuple, base: str) -> bool:
        """True when `node` reads `this`/`that` or the pointer that selects it.
        Changing that pointer changes what a delayed read would see."""
        kind = node[0]
        if kind == "m":
            if node[1] == base:
                return True
            return node[1] == "pointer" and node[2] == (0 if base == "this" else 1)
        if kind == "uop":
            return self.contains_indirect(node[2], base)
        if kind == "bop":
            return self.contains_indirect(node[2], base) or self.contains_indirect(node[3], base)
        return False

    def flush(self) -> None:
        """Spill delayed values to the real stack, oldest first."""
        pending = self.vstack
        self.vstack = []
        self.expr_ops = 0
        for node in pending:
            self.emit_push_value(node)

    def emit_const_d(self, value: int) -> None:
        value &= 0xFFFF
        if value == 0:
            self.emit("D=0")
        elif value == 1:
            self.emit("D=1")
        elif value == 0xFFFF:
            self.emit("D=-1")
        elif value <= 0x7FFF:
            self.emit(f"@{value}", "D=A")
        elif value == 0x8000:
            self.emit("@32767", "D=!A")  # -32768
        else:
            self.emit(f"@{0x10000 - value}", "D=-A")

    def emit_d_op_const(self, op: str, const: int) -> None:
        """D = D <op> const. D holds the left operand."""
        const &= 0xFFFF
        if op == "add":
            if const == 0:
                return
            if const == 1:
                self.emit("D=D+1")
                return
            if const == 0xFFFF:
                self.emit("D=D-1")
                return
            if const == 0x8000:  # + (-32768); 32768 is not an A-instruction
                self.emit("@32767", "D=D+A", "D=D+1")
            elif const <= 0x7FFF:
                self.emit(f"@{const}", "D=D+A")
            else:
                self.emit(f"@{0x10000 - const}", "D=D-A")
            return
        if op == "sub":
            self.emit_d_minus_const(const)
            return
        if op == "and" and const == 0:
            self.emit("D=0")
            return
        if op == "or" and const == 0xFFFF:
            self.emit("D=-1")
            return
        if (op == "and" and const == 0xFFFF) or (op == "or" and const == 0):
            return
        comp = "D=D&A" if op == "and" else "D=D|A"
        if const <= 0x7FFF:
            self.emit(f"@{const}", comp)
            return
        self.emit("@R14", "M=D")
        self.emit_const_d(const)
        self.emit("@R14", "D=D&M" if op == "and" else "D=D|M")

    def emit_d_minus_const(self, const: int) -> None:
        """D = D - const, exact modulo 2^16."""
        const &= 0xFFFF
        if const == 0:
            return
        if const == 1:
            self.emit("D=D-1")
        elif const == 0xFFFF:
            self.emit("D=D+1")
        elif const == 0x8000:
            self.emit("@32767", "D=D+A", "D=D+1")  # D - (-32768)
        elif const <= 0x7FFF:
            self.emit(f"@{const}", "D=D-A")
        else:
            self.emit(f"@{0x10000 - const}", "D=D+A")

    def emit_mem_d(self, node: tuple) -> None:
        if not self.epoch_ok(node):
            raise VmError("internal: stale segment read")
        saved = self.unit
        if node[1] == "static":
            self.unit = node[6]
        self.emit(*self.address(node[1], node[2]), "D=M")
        self.unit = saved

    def emit_add_mem(self, node: tuple) -> None:
        """D = D + segment word. The word's address may use R13."""
        if not self.epoch_ok(node):
            raise VmError("internal: stale segment read")
        saved = self.unit
        if node[1] == "static":
            self.unit = node[6]
        seg, idx = node[1], node[2]
        if self.addr_clobbers_d(seg, idx):
            self.emit("@R13", "M=D", *self.address(seg, idx), "D=M", "@R13", "D=D+M")
        else:
            self.emit(*self.address(seg, idx), "D=D+M")
        self.unit = saved

    def as_sum(self, node: tuple):
        """(const, [mem nodes]) when `node` is a sum of those, else None."""
        if node[0] == "k":
            return node[1] & 0xFFFF, []
        if node[0] == "m":
            return (0, [node]) if self.epoch_ok(node) else None
        if node[0] == "bop" and node[1] == "add":
            left, right = self.as_sum(node[2]), self.as_sum(node[3])
            if left is None or right is None:
                return None
            return (left[0] + right[0]) & 0xFFFF, left[1] + right[1]
        return None

    def emit_sum(self, const: int, mems: list[tuple]) -> None:
        if not mems:
            self.emit_const_d(const)
            return
        ordered = sorted(mems, key=lambda m: 0 if self.addr_clobbers_d(m[1], m[2]) else 1)
        self.emit_mem_d(ordered[0])
        for mem in ordered[1:]:
            self.emit_add_mem(mem)
        if const:
            self.emit_d_op_const("add", const)

    def emit_value_in_d(self, node: tuple) -> None:
        if node[0] == "real":
            self.emit(*POP_D)
            return
        if node[0] == "k":
            self.emit_const_d(node[1])
            return
        if node[0] == "m":
            self.emit_mem_d(node)
            return
        if node[0] == "uop":
            self.emit_value_in_d(node[2])
            self.emit("D=-D" if node[1] == "neg" else "D=!D")
            return
        if node[0] == "bop" and node[1] == "add":
            summed = self.as_sum(node)
            if summed is not None:
                self.emit_sum(*summed)
                return
        if node[0] != "bop":
            raise VmError("internal: bad value")
        op, left, right = node[1], node[2], node[3]
        if right[0] == "k" and op in ("add", "sub", "and", "or"):
            self.emit_value_in_d(left)
            self.emit_d_op_const(op, right[1])
            return
        if left[0] == "k" and op in ("add", "and", "or"):
            self.emit_value_in_d(right)
            self.emit_d_op_const(op, left[1])
            return
        self.emit_push_value(left)
        self.emit_value_in_d(right)
        self.emit("@SP", "AM=M-1", _ALU[op])

    def emit_push_value(self, node: tuple) -> None:
        self.emit_value_in_d(node)
        self.emit(*PUSH_D)

    def emit_addr_in_d(self, seg: str, idx: int) -> None:
        if seg in SEGMENT_BASE:
            base = SEGMENT_BASE[seg]
            if idx == 0:
                self.emit(f"@{base}", "D=M")
            elif idx == 1:
                self.emit(f"@{base}", "D=M+1")
            else:
                self.emit(f"@{idx}", "D=A", f"@{base}", "D=D+M")
            return
        if seg == "temp":
            self.emit(f"@R{5 + idx}", "D=A")
            return
        if seg == "pointer":
            self.emit("@THIS" if idx == 0 else "@THAT", "D=A")
            return
        if seg == "static":
            self.emit(f"@{self.unit}.{idx}", "D=A")
            return
        raise VmError(f"unknown segment '{seg}'")

    def emit_store_value(self, node: tuple, seg: str, idx: int) -> None:
        if node[0] == "k" and not self.addr_clobbers_d(seg, idx):
            imm = {0: "0", 1: "1", 0xFFFF: "-1"}.get(node[1] & 0xFFFF)
            if imm is not None:
                self.emit(*self.address(seg, idx), f"M={imm}")
                return
        if not self.addr_clobbers_d(seg, idx):
            self.emit_value_in_d(node)
            self.emit(*self.address(seg, idx), "M=D")
            return
        # Address computation needs D, and the value may need R13. Park the
        # value in R14, then the address in R13.
        self.emit_value_in_d(node)
        self.emit("@R14", "M=D")
        self.emit_addr_in_d(seg, idx)
        self.emit("@R13", "M=D", "@R14", "D=M", "@R13", "A=M", "M=D")

    def emit_inplace_add(self, seg: str, idx: int, const: int) -> None:
        """Add `const` (mod 2^16) to the segment word."""
        const &= 0xFFFF
        if const == 0:
            return
        if const == 1:
            self.emit(*self.address(seg, idx), "M=M+1")
            return
        if const == 0xFFFF:
            self.emit(*self.address(seg, idx), "M=M-1")
            return
        if not self.addr_clobbers_d(seg, idx):
            self.emit(*self.address(seg, idx), "D=M")
            self.emit_d_op_const("add", const)
            self.emit(*self.address(seg, idx), "M=D")
            return
        self.emit_addr_in_d(seg, idx)
        self.emit("@R13", "M=D", "A=M", "D=M")
        self.emit_d_op_const("add", const)
        self.emit("@R13", "A=M", "M=D")

    def try_inplace(self, node: tuple, seg: str, idx: int) -> bool:
        """pop of (same word + const) or (same word - const) updates in place."""
        if node[0] != "bop":
            return False
        op, left, right = node[1], node[2], node[3]
        if op == "add" and left[0] == "k" and right[0] == "m":
            left, right = right, left
        mem = const = None
        if op == "add" and left[0] == "m" and right[0] == "k":
            mem, const = left, right[1]
        elif op == "sub" and left[0] == "m" and right[0] == "k":
            mem, const = left, (-right[1]) & 0xFFFF
        if mem is None or (mem[1], mem[2]) != (seg, idx) or not self.epoch_ok(mem):
            return False
        if seg == "static" and mem[6] != self.unit:
            return False
        self.emit_inplace_add(seg, idx, const)
        return True

    def pop_to(self, seg: str, idx: int) -> None:
        if not self.vstack:
            self.pop(seg, idx)
            self.note_write(seg, idx)
            return
        value = self.vstack.pop()
        # Snapshot delayed reads the write would change. A store that may land
        # anywhere, including a stack word under a delayed push, writes the
        # delayed pushes first; writing a pointer changes every later
        # this/that read.
        if seg == "pointer":
            base = "this" if idx == 0 else "that"
            sensitive = any(self.contains_indirect(v, base) for v in self.vstack)
        elif self.may_alias(seg, idx):
            sensitive = bool(self.vstack)
        else:
            sensitive = any(self.contains_loc(v, seg, idx) for v in self.vstack)
        sensitive |= any(self.contains_anywhere(v) for v in self.vstack)
        if sensitive:
            self.flush()
        if self.try_inplace(value, seg, idx):
            self.note_write(seg, idx)
            return
        self.emit_store_value(value, seg, idx)
        self.note_write(seg, idx)

    def fold_bop(self, op: str, left: tuple, right: tuple) -> tuple:
        if left[0] == "k" and right[0] == "k":
            x, y = left[1] & 0xFFFF, right[1] & 0xFFFF
            if op == "add":
                return ("k", (x + y) & 0xFFFF)
            if op == "sub":
                return ("k", (x - y) & 0xFFFF)
            if op == "and":
                return ("k", x & y)
            return ("k", x | y)
        if op == "add" and right[0] == "k" and right[1] == 0:
            return left
        if op == "add" and left[0] == "k" and left[1] == 0:
            return right
        if op == "sub" and right[0] == "k" and right[1] == 0:
            return left
        if op == "and" and ((left[0] == "k" and left[1] == 0) or (right[0] == "k" and right[1] == 0)):
            return ("k", 0)
        if op == "or" and ((left[0] == "k" and (left[1] & 0xFFFF) == 0xFFFF)
                           or (right[0] == "k" and (right[1] & 0xFFFF) == 0xFFFF)):
            return ("k", 0xFFFF)
        if op == "and" and right[0] == "k" and (right[1] & 0xFFFF) == 0xFFFF:
            return left
        if op == "and" and left[0] == "k" and (left[1] & 0xFFFF) == 0xFFFF:
            return right
        if op == "or" and right[0] == "k" and right[1] == 0:
            return left
        if op == "or" and left[0] == "k" and left[1] == 0:
            return right
        if op in ("add", "and", "or") and left[0] == "k" and right[0] != "k":
            left, right = right, left
        return ("bop", op, left, right)

    def pop_val(self) -> tuple:
        if self.vstack:
            return self.vstack.pop()
        return ("real",)

    def do_bop(self, op: str) -> None:
        right = self.pop_val()
        left = self.pop_val()
        if left[0] == "real" and right[0] != "real":
            # The left operand is the real stack top: update it in place.
            self.emit_value_in_d(right)
            self.emit("@SP", "A=M-1", BINARY[op])
            return
        if left[0] == "real" or right[0] == "real":
            if left[0] != "real":
                self.emit_push_value(left)
            self.arithmetic(op)
            return
        self.vstack.append(self.fold_bop(op, left, right))

    def lookahead_if(self, index: int):
        """A run of `not` then `if-goto` consumes the comparison as a branch.
        Even number of `not`s jumps when the comparison is true."""
        cursor = index + 1
        negs = 0
        while cursor < len(self.cmds) and self.cmds[cursor] == ("op", "not"):
            negs += 1
            cursor += 1
        if cursor < len(self.cmds) and self.cmds[cursor][0] == "if-goto":
            return cursor + 1, negs % 2 == 0, self.cmds[cursor][1]
        return None

    def can_inline(self, op: str, left: tuple, right: tuple) -> bool:
        if left[0] == "real" and right[0] == "k":
            return True  # pop the real top into D, compare with the constant
        if left[0] == "real" or right[0] == "real":
            return False
        if op == "eq":
            return True
        return left[0] == "k" or right[0] == "k"

    def emit_inline_cmp_branch(self, op: str, left: tuple, right: tuple, label: str, when_true: bool) -> None:
        if op != "eq" and left[0] == "k" and right[0] != "k":
            op = {"lt": "gt", "gt": "lt"}[op]
            left, right = right, left
        if op == "eq":
            self.emit_eq_branch(left, right, label, when_true)
            return
        if right[0] != "k":
            raise VmError("internal: unordered compare")
        self.emit_value_in_d(left)
        self.emit_ordered_branch(op, right[1], label, when_true)

    def emit_eq_branch(self, left: tuple, right: tuple, label: str, when_true: bool) -> None:
        if right[0] == "k" and left[0] != "k":
            self.emit_value_in_d(left)
            self.emit_d_minus_const(right[1])
        elif left[0] == "k" and right[0] != "k":
            self.emit_value_in_d(right)
            self.emit_d_minus_const(left[1])
        else:
            self.emit_push_value(left)
            self.emit_value_in_d(right)
            self.emit("@SP", "AM=M-1", "D=M-D")
        self.emit(f"@{label}", "D;JEQ" if when_true else "D;JNE")

    def emit_ordered_branch(self, op: str, const: int, label: str, when_true: bool) -> None:
        """D holds x. Branch on the signed comparison x < const or x > const.
        A negative x against a non-negative constant (and the reverse) is
        decided by the sign, so the subtraction never overflows."""
        const &= 0xFFFF
        if const == 0:
            jump = {("lt", True): "JLT", ("lt", False): "JGE",
                    ("gt", True): "JGT", ("gt", False): "JLE"}[(op, when_true)]
            self.emit(f"@{label}", f"D;{jump}")
            return
        negative = const >= 0x8000
        if not negative and op == "lt" and when_true:
            self.emit(f"@{label}", "D;JLT")
            self.emit_d_minus_const(const)
            self.emit(f"@{label}", "D;JLT")
            return
        if not negative and op == "lt" and not when_true:
            skip = self.unique("GE")
            self.emit(f"@{skip}", "D;JLT")
            self.emit_d_minus_const(const)
            self.emit(f"@{label}", "D;JGE", f"({skip})")
            return
        if not negative and op == "gt" and when_true:
            skip = self.unique("GT")
            self.emit(f"@{skip}", "D;JLT")
            self.emit_d_minus_const(const)
            self.emit(f"@{label}", "D;JGT", f"({skip})")
            return
        if not negative and op == "gt" and not when_true:
            self.emit(f"@{label}", "D;JLT")
            self.emit_d_minus_const(const)
            self.emit(f"@{label}", "D;JLE")
            return
        if negative and op == "gt" and when_true:
            self.emit(f"@{label}", "D;JGE")
            self.emit_d_minus_const(const)
            self.emit(f"@{label}", "D;JGT")
            return
        if negative and op == "gt" and not when_true:
            skip = self.unique("LE")
            self.emit(f"@{skip}", "D;JGE")
            self.emit_d_minus_const(const)
            self.emit(f"@{label}", "D;JLE", f"({skip})")
            return
        if negative and op == "lt" and when_true:
            skip = self.unique("LT")
            self.emit(f"@{skip}", "D;JGE")
            self.emit_d_minus_const(const)
            self.emit(f"@{label}", "D;JLT", f"({skip})")
            return
        # negative const, x >= const
        self.emit(f"@{label}", "D;JGE")
        self.emit_d_minus_const(const)
        self.emit(f"@{label}", "D;JGE")

    def emit_cmp_boolean(self, op: str, left: tuple, right: tuple) -> None:
        """Leave -1 or 0 in D for a comparison that is not consumed by a branch."""
        true_l, done_l = self.unique("TRUE"), self.unique("TF")
        self.emit_inline_cmp_branch(op, left, right, true_l, True)
        self.emit("D=0", f"@{done_l}", "0;JMP", f"({true_l})", "D=-1", f"({done_l})")

    def do_cmp(self, op: str, index: int) -> int:
        right = self.pop_val()
        left = self.pop_val()
        fuse = self.lookahead_if(index)
        if left[0] == "k" and right[0] == "k":
            sa, sb = _signed(left[1]), _signed(right[1])
            truth = sa > sb if op == "gt" else sa < sb if op == "lt" else sa == sb
            node = ("k", 0xFFFF if truth else 0)
            if fuse is None:
                self.vstack.append(node)
                return index + 1
            nxt, when_true, label = fuse
            self.flush()
            if (node[1] != 0) == when_true:
                self.emit(f"@{label}", "0;JMP")
            return nxt
        # Operands were taken off the delayed stack. Spill what sits under
        # them before emitting, so the result lands on top.
        if fuse is not None and self.can_inline(op, left, right):
            nxt, when_true, label = fuse
            self.flush()
            self.emit_inline_cmp_branch(op, left, right, label, when_true)
            return nxt
        if self.can_inline(op, left, right):
            self.flush()
            self.emit_cmp_boolean(op, left, right)
            self.emit(*PUSH_D)
            return index + 1
        self.flush()
        if left[0] != "real":
            self.emit_push_value(left)
        if right[0] != "real":
            self.emit_push_value(right)
        self.arithmetic(op)
        return index + 1

    def do_op(self, op: str, index: int) -> int:
        # Bound recursive expression lowering, independently of input length.
        # Spill before the next operator so its operands become real stack words.
        self.expr_ops += 1
        if self.expr_ops >= 32:
            self.flush()
        if op in ("neg", "not"):
            if not self.vstack:
                self.arithmetic(op)
                return index + 1
            value = self.vstack.pop()
            if value[0] == "k":
                result = (~value[1] if op == "not" else -value[1]) & 0xFFFF
                self.vstack.append(("k", result))
            elif value[0] == "uop" and value[1] == op:
                self.vstack.append(value[2])  # not/not and neg/neg cancel
            else:
                self.vstack.append(("uop", op, value))
            return index + 1
        if op in ("add", "sub", "and", "or"):
            self.do_bop(op)
            return index + 1
        if op in ("eq", "gt", "lt"):
            return self.do_cmp(op, index)
        raise VmError(f"unknown command '{op}'")

    def do_ifgoto(self, label: str) -> None:
        if self.vstack:
            cond = self.vstack.pop()
            self.flush()
            if cond[0] == "k":
                if cond[1] & 0xFFFF:
                    self.emit(f"@{label}", "0;JMP")
                return
            self.emit_value_in_d(cond)
            self.emit(f"@{label}", "D;JNE")
            return
        self.emit(*POP_D, f"@{label}", "D;JNE")

    def barrier(self) -> None:
        """Control joins here: spill the stack and forget delayed reads."""
        self.flush()
        self.world += 1

    def lower(self, cmds: list[tuple]) -> None:
        self.cmds = cmds
        index = 0
        while index < len(cmds):
            cmd = cmds[index]
            kind = cmd[0]
            if kind == "unit":
                self.barrier()
                self.unit = cmd[1]
                self.frame_locals = None
                index += 1
            elif kind == "push":
                if cmd[1] == "constant":
                    self.vstack.append(("k", cmd[2]))
                else:
                    # Delayed pushes are not in RAM yet. A read that may land
                    # on the stack (or SP) must see them, so write them first.
                    # The read then sits at the bottom of the delayed stack and
                    # is evaluated before anything above it is written.
                    if self.vstack and self.may_alias(cmd[1], cmd[2]):
                        self.flush()
                    self.vstack.append(self.mem_node(cmd[1], cmd[2]))
                index += 1
            elif kind == "pop":
                self.pop_to(cmd[1], cmd[2])
                index += 1
            elif kind == "op":
                index = self.do_op(cmd[1], index)
            elif kind == "label":
                self.barrier()
                self.emit(f"({cmd[1]})")
                index += 1
            elif kind == "goto":
                self.flush()
                self.emit(f"@{cmd[1]}", "0;JMP")
                self.world += 1
                index += 1
            elif kind == "if-goto":
                self.do_ifgoto(cmd[1])
                index += 1
            elif kind == "function":
                self.barrier()
                self.emit_function(cmd[1], cmd[2])
                self.frame_locals = cmd[2]
                index += 1
            elif kind == "call":
                self.flush()
                self.call(cmd[1], cmd[2])
                self.world += 1
                index += 1
            elif kind == "return":
                self.flush()
                self.return_()
                self.world += 1
                index += 1
            else:
                raise VmError(f"internal: {kind}")
        self.flush()

    # -- driver --------------------------------------------------------------
    def bootstrap(self) -> None:
        self.emit("@256", "D=A", "@SP", "M=D")
        self.call("Sys.init", 0)
        self.emit("@$HALT", "0;JMP")

    def unit_text(self, unit: str, text: str) -> None:
        self.unit = unit
        self.function = unit
        self.cmds.append(("unit", unit))
        for number, raw in enumerate(text.splitlines(), 1):
            parts = raw.split("//", 1)[0].split()
            if not parts:
                continue
            try:
                self.cmds.append(self.parse_command(parts))
            except (VmError, ValueError, IndexError) as error:
                message = error if isinstance(error, VmError) else f"malformed '{raw.strip()}'"
                raise VmError(f"{unit}.vm line {number}: {message}") from None

    def parse_command(self, parts: list[str]) -> tuple:
        op = parts[0]
        if op in ("push", "pop") and len(parts) == 3:
            segment, index = parts[1], int(parts[2])
            if op == "push" and segment == "constant":
                if not 0 <= index <= 0x7FFF:
                    raise VmError(f"constant {index} out of range 0..32767")
            elif segment == "constant":
                raise VmError("cannot pop to constant")
            else:
                self.address(segment, index)  # validates the segment
            return (op, segment, index)
        if op in ("label", "goto", "if-goto") and len(parts) == 2:
            return (op, f"{self.function}${parts[1]}")
        if op == "function" and len(parts) == 3:
            name, locals_count = parts[1], int(parts[2])
            if name in self.defined:
                raise VmError(f"function '{name}' defined twice")
            self.defined.add(name)
            self.function = name
            return ("function", name, locals_count)
        if op == "call" and len(parts) == 3:
            self.uses_calls = True
            self.called.add(parts[1])
            return ("call", parts[1], int(parts[2]))
        if op == "return" and len(parts) == 1:
            self.uses_calls = True
            return ("return",)
        if len(parts) == 1:
            if op in OPS:
                return ("op", op)
            raise VmError(f"unknown command '{op}'")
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
    translator.lower(translator.cmds)
    translator.runtime()
    return "\n".join(translator.out) + "\n"
