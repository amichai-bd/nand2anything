"""Jack-to-VM compiler: one Jack class per source file to standard VM text.

Written from the public Jack language definition: classes with static and
field variables, constructors, functions and methods, local variables,
arrays, strings, all statements (let/if/else/while/do/return), binary
operators (+ - * / & | < > =) evaluated left to right without precedence,
unary - and ~, and the constants true/false/null/this. One extension: a
character constant `'x'` is the integer code of that character. See
wiki/tools/n2t-sw/SPEC.md.
"""
from __future__ import annotations

import re

KEYWORDS = {
    "class", "constructor", "function", "method", "field", "static", "var", "int",
    "char", "boolean", "void", "true", "false", "null", "this", "let", "do", "if",
    "else", "while", "return",
}
SYMBOLS = set("{}()[].,;+-*/&|<>=~")
BINARY_OPS = {"+": "add", "-": "sub", "&": "and", "|": "or", "<": "lt", ">": "gt", "=": "eq",
              "*": "call Math.multiply 2", "/": "call Math.divide 2"}
UNARY_OPS = {"-": "neg", "~": "not"}
SEGMENT = {"static": "static", "field": "this", "argument": "argument", "var": "local"}

_TOKEN = re.compile(r"""
    (?P<space>\s+|//[^\n]*|/\*.*?\*/)
  | (?P<int>\d+)
  | "(?P<str>[^"\n]*)"
  | '(?P<char>[^'\n])'
  | (?P<id>[A-Za-z_]\w*)
  | (?P<sym>[{}()\[\].,;+\-*/&|<>=~])
  | (?P<bad>.)
""", re.VERBOSE | re.DOTALL)


class JackError(ValueError):
    """Compilation failed; the message names the file and line."""


def tokenize(text: str) -> list[tuple[str, str, int]]:
    """Return (kind, value, line) tokens; kinds: int, str, id, sym, keyword."""
    tokens = []
    for match in _TOKEN.finditer(text):
        kind = match.lastgroup
        line = text.count("\n", 0, match.start()) + 1
        if kind == "space":
            continue
        value = match.group(kind)
        if kind == "bad":
            raise JackError(f"line {line}: unexpected character {value!r}")
        if kind == "int":
            if int(value) > 32767:
                raise JackError(f"line {line}: integer constant {value} exceeds 32767")
        elif kind == "char":
            kind, value = "int", str(ord(value))
        elif kind == "id" and value in KEYWORDS:
            kind = "keyword"
        tokens.append((kind, value, line))
    if "/*" in re.sub(r"/\*.*?\*/|\"[^\"\n]*\"|//[^\n]*", "", text, flags=re.DOTALL):
        raise JackError("unterminated block comment")
    return tokens


class Compiler:
    def __init__(self, text: str) -> None:
        self.tokens = tokenize(text)
        self.pos = 0
        self.out: list[str] = []
        self.class_name = ""
        self.class_scope: dict[str, tuple[str, str, int]] = {}  # name -> (type, kind, index)
        self.sub_scope: dict[str, tuple[str, str, int]] = {}
        self.counts: dict[str, int] = {}
        self.labels = 0
        self.sub_name = ""
        self.sub_kind = ""
        self.return_type = ""

    # -- token helpers -------------------------------------------------------
    def peek(self, offset: int = 0) -> tuple[str, str, int]:
        index = self.pos + offset
        return self.tokens[index] if index < len(self.tokens) else ("eof", "", self.tokens[-1][2] if self.tokens else 0)

    def error(self, message: str) -> JackError:
        return JackError(f"line {self.peek()[2]}: {message}")

    def take(self, value: str | None = None, kind: str | None = None) -> str:
        actual_kind, actual, _ = self.peek()
        if actual_kind == "eof":
            raise self.error("unexpected end of file")
        if value is not None and actual != value:
            raise self.error(f"expected '{value}', found '{actual}'")
        if kind is not None and actual_kind != kind:
            raise self.error(f"expected {kind}, found '{actual}'")
        self.pos += 1
        return actual

    def at(self, value: str) -> bool:
        return self.peek()[1] == value and self.peek()[0] in ("sym", "keyword")

    def take_type(self, allow_void: bool = False) -> str:
        kind, value, _ = self.peek()
        if (kind == "keyword" and value in ("int", "char", "boolean")) or kind == "id" \
                or (allow_void and value == "void"):
            return self.take()
        raise self.error(f"expected a type, found '{value}'")

    def emit(self, line: str) -> None:
        self.out.append(line)

    def label(self, prefix: str) -> str:
        self.labels += 1
        return f"{prefix}{self.labels}"

    # -- symbols -------------------------------------------------------------
    def define(self, scope: dict, name: str, type_: str, kind: str) -> None:
        if name in scope:
            raise self.error(f"duplicate variable '{name}'")
        scope[name] = (type_, kind, self.counts.get(kind, 0))
        self.counts[kind] = self.counts.get(kind, 0) + 1

    def lookup(self, name: str) -> tuple[str, str, int] | None:
        return self.sub_scope.get(name) or self.class_scope.get(name)

    def variable(self, name: str) -> tuple[str, str]:
        """(segment index text, declared type) for a variable in scope."""
        entry = self.lookup(name)
        if entry is None:
            raise self.error(f"undefined variable '{name}'")
        type_, kind, index = entry
        if kind == "field" and self.sub_kind == "function":
            raise self.error(f"field '{name}' used in a function")
        return f"{SEGMENT[kind]} {index}", type_

    # -- declarations --------------------------------------------------------
    def compile_class(self) -> str:
        self.take("class")
        self.class_name = self.take(kind="id")
        self.take("{")
        while self.at("static") or self.at("field"):
            kind = self.take()
            type_ = self.take_type()
            self.define(self.class_scope, self.take(kind="id"), type_, kind)
            while self.at(","):
                self.take()
                self.define(self.class_scope, self.take(kind="id"), type_, kind)
            self.take(";")
        while self.at("constructor") or self.at("function") or self.at("method"):
            self.compile_subroutine()
        self.take("}")
        if self.peek()[0] != "eof":
            raise self.error("only one class per file")
        return "\n".join(self.out) + "\n"

    def compile_subroutine(self) -> None:
        self.sub_kind = self.take()
        return_type = self.take_type(allow_void=True)
        self.sub_name = self.take(kind="id")
        self.sub_scope = {}
        self.counts["argument"] = self.counts["var"] = 0
        if self.sub_kind == "method":
            self.define(self.sub_scope, "this", self.class_name, "argument")
        self.take("(")
        if not self.at(")"):
            self.define(self.sub_scope, *self.parameter())
            while self.at(","):
                self.take()
                self.define(self.sub_scope, *self.parameter())
        self.take(")")
        self.take("{")
        while self.at("var"):
            self.take()
            type_ = self.take_type()
            self.define(self.sub_scope, self.take(kind="id"), type_, "var")
            while self.at(","):
                self.take()
                self.define(self.sub_scope, self.take(kind="id"), type_, "var")
            self.take(";")
        self.emit(f"function {self.class_name}.{self.sub_name} {self.counts['var']}")
        if self.sub_kind == "constructor":
            if return_type != self.class_name:
                raise self.error("a constructor returns its own class type")
            self.emit(f"push constant {self.counts.get('field', 0)}")
            self.emit("call Memory.alloc 1")
            self.emit("pop pointer 0")
        elif self.sub_kind == "method":
            self.emit("push argument 0")
            self.emit("pop pointer 0")
        self.return_type = return_type
        if not self.compile_statements():
            raise self.error(f"subroutine {self.sub_name} must end with a return statement "
                             "(or an if/else whose branches both do)")
        self.take("}")

    def parameter(self) -> tuple[str, str, str]:
        type_ = self.take_type()
        return self.take(kind="id"), type_, "argument"

    # -- statements ----------------------------------------------------------
    def compile_statements(self) -> bool:
        """Compile a statement sequence; True when its last statement returns
        on every path (a `return`, or an if/else whose branches both do)."""
        returns = False
        while True:
            kind, value, _ = self.peek()
            if kind != "keyword" or value not in ("let", "if", "while", "do", "return"):
                return returns
            returns = getattr(self, f"compile_{value}")() is True

    def compile_let(self) -> None:
        self.take("let")
        name = self.take(kind="id")
        target, _ = self.variable(name)
        if self.at("["):
            self.take()
            self.emit(f"push {target}")
            self.compile_expression()
            self.take("]")
            self.emit("add")
            self.take("=")
            self.compile_expression()
            self.take(";")
            self.emit("pop temp 0")
            self.emit("pop pointer 1")
            self.emit("push temp 0")
            self.emit("pop that 0")
            return
        self.take("=")
        self.compile_expression()
        self.take(";")
        self.emit(f"pop {target}")

    def compile_if(self) -> None:
        self.take("if")
        self.take("(")
        self.compile_expression()
        self.take(")")
        else_label, end_label = self.label("IF_ELSE"), self.label("IF_END")
        self.emit("not")
        self.emit(f"if-goto {else_label}")
        self.take("{")
        then_returns = self.compile_statements()
        self.take("}")
        self.emit(f"goto {end_label}")
        self.emit(f"label {else_label}")
        else_returns = False
        if self.at("else"):
            self.take()
            self.take("{")
            else_returns = self.compile_statements()
            self.take("}")
        self.emit(f"label {end_label}")
        return then_returns and else_returns

    def compile_while(self) -> None:
        self.take("while")
        top, end = self.label("WHILE"), self.label("WHILE_END")
        self.emit(f"label {top}")
        self.take("(")
        self.compile_expression()
        self.take(")")
        self.emit("not")
        self.emit(f"if-goto {end}")
        self.take("{")
        self.compile_statements()
        self.take("}")
        self.emit(f"goto {top}")
        self.emit(f"label {end}")

    def compile_do(self) -> None:
        self.take("do")
        self.compile_call(self.take(kind="id"))
        self.take(";")
        self.emit("pop temp 0")

    def compile_return(self) -> None:
        self.take("return")
        if self.at(";"):
            if self.return_type != "void":
                raise self.error("non-void subroutine returns no value")
            self.emit("push constant 0")
        else:
            if self.return_type == "void":
                raise self.error("void subroutine returns a value")
            self.compile_expression()
        self.take(";")
        self.emit("return")
        return True

    # -- expressions ---------------------------------------------------------
    def compile_expression(self) -> None:
        self.compile_term()
        while self.peek()[0] == "sym" and self.peek()[1] in BINARY_OPS:
            op = self.take()
            self.compile_term()
            self.emit(BINARY_OPS[op])

    def compile_term(self) -> None:
        kind, value, _ = self.peek()
        if kind == "int":
            self.take()
            self.emit(f"push constant {value}")
        elif kind == "str":
            self.take()
            self.emit(f"push constant {len(value)}")
            self.emit("call String.new 1")
            for char in value:
                self.emit(f"push constant {ord(char)}")
                self.emit("call String.appendChar 2")
        elif kind == "keyword" and value in ("true", "false", "null", "this"):
            self.take()
            if value == "true":
                self.emit("push constant 0")
                self.emit("not")
            elif value == "this":
                if self.sub_kind == "function":
                    raise self.error("'this' used in a function")
                self.emit("push pointer 0")
            else:
                self.emit("push constant 0")
        elif kind == "sym" and value == "(":
            self.take()
            self.compile_expression()
            self.take(")")
        elif kind == "sym" and value in UNARY_OPS:
            self.take()
            self.compile_term()
            self.emit(UNARY_OPS[value])
        elif kind == "id":
            self.take()
            following = self.peek()[1] if self.peek()[0] == "sym" else ""
            if following in ("(", "."):
                self.compile_call(value)
            elif following == "[":
                self.take()
                self.emit(f"push {self.variable(value)[0]}")
                self.compile_expression()
                self.take("]")
                self.emit("add")
                self.emit("pop pointer 1")
                self.emit("push that 0")
            else:
                self.emit(f"push {self.variable(value)[0]}")
        else:
            raise self.error(f"unexpected '{value}' in expression")

    def compile_call(self, first: str) -> None:
        """Subroutine call after its first identifier has been consumed."""
        extra = 0
        if self.at("."):
            self.take()
            member = self.take(kind="id")
            entry = self.lookup(first)
            if entry is None:  # Class.function(...)
                target = f"{first}.{member}"
            else:               # object.method(...): the object is argument 0
                self.emit(f"push {self.variable(first)[0]}")
                target = f"{entry[0]}.{member}"
                extra = 1
        else:                   # method(...) on this
            if self.sub_kind == "function":
                raise self.error(f"method '{first}' called from a function")
            self.emit("push pointer 0")
            target = f"{self.class_name}.{first}"
            extra = 1
        self.take("(")
        count = 0
        if not self.at(")"):
            self.compile_expression()
            count = 1
            while self.at(","):
                self.take()
                self.compile_expression()
                count += 1
        self.take(")")
        self.emit(f"call {target} {count + extra}")


def compile_jack(text: str, name: str = "<jack>") -> str:
    """Compile one Jack class to VM text; raises JackError naming `name`."""
    try:
        compiler = Compiler(text)
        if not compiler.tokens:
            raise JackError("empty source")
        vm = compiler.compile_class()
    except JackError as error:
        raise JackError(f"{name}: {error}") from None
    return vm
