"""Hack assembler: symbolic Hack assembly text to 16-bit ROM words.

Written from the public Hack instruction-set definition. The assembler accepts
`@value`, `@symbol`, `(LABEL)` and `dest=comp;jump` lines with `//` comments.
Predefined symbols cover the virtual registers, the VM base pointers and the
n2t memory-mapped I/O words; other symbols become RAM variables from address
16 upward in first-use order. See wiki/tools/n2t-sw/SPEC.md.
"""
from __future__ import annotations


ROM_WORDS = 32768
MAX_LITERAL = 0x7FFF

# comp mnemonic -> (a bit, six ALU control bits zx nx zy ny f no)
COMP = {
    "0": 0b0101010, "1": 0b0111111, "-1": 0b0111010,
    "D": 0b0001100, "A": 0b0110000, "M": 0b1110000,
    "!D": 0b0001101, "!A": 0b0110001, "!M": 0b1110001,
    "-D": 0b0001111, "-A": 0b0110011, "-M": 0b1110011,
    "D+1": 0b0011111, "A+1": 0b0110111, "M+1": 0b1110111,
    "D-1": 0b0001110, "A-1": 0b0110010, "M-1": 0b1110010,
    "D+A": 0b0000010, "D+M": 0b1000010,
    "D-A": 0b0010011, "D-M": 0b1010011,
    "A-D": 0b0000111, "M-D": 0b1000111,
    "D&A": 0b0000000, "D&M": 0b1000000,
    "D|A": 0b0010101, "D|M": 0b1010101,
}
# Commutative spellings the hand-written and generated code may use.
COMP.update({"A+D": COMP["D+A"], "M+D": COMP["D+M"], "A&D": COMP["D&A"],
             "M&D": COMP["D&M"], "A|D": COMP["D|A"], "M|D": COMP["D|M"]})
DEST_BIT = {"A": 0b100, "D": 0b010, "M": 0b001}
JUMP = {"JGT": 1, "JEQ": 2, "JGE": 3, "JLT": 4, "JNE": 5, "JLE": 6, "JMP": 7}

PREDEFINED = {
    "SP": 0, "LCL": 1, "ARG": 2, "THIS": 3, "THAT": 4,
    "SCREEN": 0x4000, "KBD": 0x6000, "UART_TX": 0x6001, "FRAME": 0x6002,
}
PREDEFINED.update({f"R{i}": i for i in range(16)})
FIRST_VARIABLE = 16


class AsmError(ValueError):
    """Assembly failed; the message names the offending line."""


def encode_c(comp: str, dest: str = "", jump: str = "") -> int:
    """Encode one C-instruction from its mnemonics (dest letters in any order)."""
    if comp not in COMP:
        raise AsmError(f"unknown comp '{comp}'")
    bits = 0
    for letter in dest:
        if letter not in DEST_BIT or bits & DEST_BIT[letter]:
            raise AsmError(f"bad dest '{dest}'")
        bits |= DEST_BIT[letter]
    if jump and jump not in JUMP:
        raise AsmError(f"bad jump '{jump}'")
    return 0xE000 | (COMP[comp] << 6) | (bits << 3) | JUMP.get(jump, 0)


def _strip(line: str) -> str:
    return line.split("//", 1)[0].replace(" ", "").replace("\t", "")


def assemble(text: str) -> list[int]:
    """Assemble source text into ROM words; raises AsmError on any defect."""
    symbols = dict(PREDEFINED)
    lines = []  # (line number, stripped text) of instructions only
    for number, raw in enumerate(text.splitlines(), 1):
        line = _strip(raw)
        if not line:
            continue
        if line.startswith("("):
            if not line.endswith(")") or len(line) < 3:
                raise AsmError(f"line {number}: malformed label {raw.strip()!r}")
            name = line[1:-1]
            if name in symbols:
                raise AsmError(f"line {number}: duplicate or reserved label '{name}'")
            symbols[name] = len(lines)
            continue
        lines.append((number, line))
    if len(lines) > ROM_WORDS:
        raise AsmError(f"program has {len(lines)} instructions, ROM holds {ROM_WORDS}")

    words = []
    next_variable = FIRST_VARIABLE
    for number, line in lines:
        if line.startswith("@"):
            target = line[1:]
            if target.isdigit():
                value = int(target)
                if value > MAX_LITERAL:
                    raise AsmError(f"line {number}: literal {value} exceeds {MAX_LITERAL}")
            elif target in symbols:
                value = symbols[target]
            elif target and (target[0].isalpha() or target[0] in "_.$:"):
                if next_variable > 255:
                    raise AsmError(f"line {number}: too many variables (RAM 16..255 full)")
                value = symbols[target] = next_variable
                next_variable += 1
            else:
                raise AsmError(f"line {number}: bad A-instruction '@{target}'")
            words.append(value)
            continue
        dest, _, rest = line.rpartition("=")
        comp, _, jump = rest.partition(";")
        try:
            words.append(encode_c(comp, dest, jump))
        except AsmError as error:
            raise AsmError(f"line {number}: {error}") from None
    return words

