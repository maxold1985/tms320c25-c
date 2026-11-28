#!/usr/bin/env python3
"""Small ANSI-C-style preprocessor for the c25cc toolchain."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


class PreprocessError(Exception):
    pass


# Keep quoted tokens intact; whitespace is retained for ordinary output.
PP_TOKEN = re.compile(r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[A-Za-z_]\w*|0[xX][0-9a-fA-F]+[uUlL]*|\d+[uUlL]*|\s+|##|&&|\|\||<<|>>|<=|>=|==|!=|.)''')
IDENT = re.compile(r"[A-Za-z_]\w*\Z")


class Preprocessor:
    def __init__(self, include_dirs: list[Path] | None = None, defines: dict[str, str] | None = None):
        self.include_dirs = include_dirs or []
        self.defines = dict(defines or {})
        self.functions: dict[str, tuple[list[str], str]] = {}
        self.include_stack: list[Path] = []

    def preprocess_file(self, path: Path) -> str:
        path = path.resolve()
        return self._preprocess(path.read_text(encoding="utf-8"), path.parent, path)

    def _preprocess(self, source: str, base: Path, current: Path) -> str:
        if len(self.include_stack) >= 64:
            raise PreprocessError(f"include depth exceeded: {current}")
        self.include_stack.append(current)
        try:
            return self._process(source, base, current)
        finally:
            self.include_stack.pop()

    def _process(self, source, base, current):
        source = re.sub(r"\\\r?\n", "", source)
        source = re.sub(r'''("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|/\*[\s\S]*?\*/|//[^\n]*''',
                        lambda m: m[1] if m[1] is not None else " " + "\n" * m[0].count("\n"), source)
        out = []
        stack = []
        active = True
        for lineno, raw in enumerate(source.splitlines(), 1):
            stripped = raw.strip()
            if not stripped.startswith("#"):
                if active:
                    out.append(self._expand(raw))
                continue
            parts = stripped[1:].strip().split(None, 1)
            directive = parts[0] if parts else ""
            rest = parts[1] if len(parts) > 1 else ""
            if directive in {"if", "ifdef", "ifndef"}:
                cond = active and self._condition(directive, rest)
                stack.append([active, cond, False])
                active = cond
            elif directive in {"elif", "else", "endif"}:
                if not stack:
                    raise PreprocessError(f"{current}:{lineno}: #{directive} without #if")
                parent, taken, had_else = stack[-1]
                if directive == "endif":
                    stack.pop()
                    active = parent
                elif had_else:
                    raise PreprocessError(f"{current}:{lineno}: #{directive} after #else")
                else:
                    active = parent and not taken and (directive == "else" or self._condition("if", rest))
                    stack[-1] = [parent, taken or active, directive == "else"]
            elif not active:
                continue
            elif directive == "include":
                out.append(self._include(self._expand(rest), base))
            elif directive == "define":
                self._parse_define(rest)
            elif directive == "undef":
                self.defines.pop(rest.strip(), None)
                self.functions.pop(rest.strip(), None)
            elif directive == "error":
                raise PreprocessError(f"{current}:{lineno}: {rest}")
            elif directive not in {"", "pragma"}:
                raise PreprocessError(f"{current}:{lineno}: unsupported directive #{directive}")
        if stack:
            raise PreprocessError(f"{current}: unterminated #if block")
        return "\n".join(out) + "\n"

    def _include(self, rest: str, base: Path) -> str:
        match = re.fullmatch(r'[<"]([^>"]+)[>"]', rest.strip())
        if not match:
            raise PreprocessError(f"bad #include syntax: {rest}")
        name = match.group(1)
        for directory in [base, *self.include_dirs]:
            candidate = (directory / name).resolve()
            if candidate.is_file():
                return self._preprocess(candidate.read_text(encoding="utf-8"), candidate.parent, candidate)
        raise PreprocessError(f"include not found: {name}")

    def _parse_define(self, rest):
        m = re.match(r"([A-Za-z_]\w*)(.*)", rest.strip())
        if not m:
            raise PreprocessError("invalid #define")
        name, tail = m.groups()
        self.defines.pop(name, None)
        self.functions.pop(name, None)
        if tail.startswith("("):
            close = tail.find(")")
            if close < 0:
                raise PreprocessError("unterminated macro parameters")
            params = [p.strip() for p in tail[1:close].split(",")] if tail[1:close].strip() else []
            if any(not IDENT.fullmatch(p) for p in params) or len(set(params)) != len(params):
                raise PreprocessError("invalid or unsupported macro parameter")
            body = tail[close + 1:].strip()
            if any(t in {"#", "##"} for t in PP_TOKEN.findall(body)):
                raise PreprocessError("macro stringification and token pasting are not supported")
            self.functions[name] = (params, body)
        else:
            self.defines[name] = tail.strip()

    def _defined(self, name):
        return name in self.defines or name in self.functions

    def _condition(self, directive, rest):
        if directive == "ifdef":
            return self._defined(rest.strip())
        if directive == "ifndef":
            return not self._defined(rest.strip())
        rest = re.sub(r"\bdefined\s*(?:\(\s*([A-Za-z_]\w*)\s*\)|([A-Za-z_]\w*))",
                      lambda m: str(int(self._defined(m[1] or m[2]))), rest)
        return bool(PPExpression(self._expand(rest)).evaluate())

    def _expand(self, line, disabled=frozenset(), depth=0):
        if depth > 64:
            raise PreprocessError("macro expansion depth exceeded")
        tokens = PP_TOKEN.findall(line)
        out = []
        i = 0
        while i < len(tokens):
            t = tokens[i]
            if t not in disabled and t in self.defines:
                out.append(self._expand(self.defines[t], disabled | {t}, depth + 1))
            elif t not in disabled and t in self.functions:
                j = i + 1
                while j < len(tokens) and tokens[j].isspace():
                    j += 1
                if j == len(tokens) or tokens[j] != "(":
                    out.append(t)
                    i += 1
                    continue
                params, body = self.functions[t]
                j += 1
                args = [[]]
                level = 0
                while j < len(tokens):
                    u = tokens[j]
                    if u == ")" and level == 0:
                        break
                    if u == "," and level == 0:
                        args.append([])
                    else:
                        args[-1].append(u)
                        if u == "(":
                            level += 1
                        elif u == ")":
                            level -= 1
                    j += 1
                if j == len(tokens):
                    raise PreprocessError(f"unterminated invocation of {t}")
                if not params and len(args) == 1 and not "".join(args[0]).strip():
                    args = []
                if len(args) != len(params):
                    raise PreprocessError(f"{t}: expected {len(params)} arguments, got {len(args)}")
                values = {p: self._expand("".join(v), disabled, depth + 1) for p, v in zip(params, args)}
                expanded = "".join(values.get(x, x) for x in PP_TOKEN.findall(body))
                out.append(self._expand(expanded, disabled | {t}, depth + 1))
                i = j
            else:
                out.append(t)
            i += 1
        return "".join(out)


class PPExpression:
    precedence = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5,
                  "==": 6, "!=": 6, "<": 7, "<=": 7, ">": 7, ">=": 7,
                  "<<": 8, ">>": 8, "+": 9, "-": 9, "*": 10, "/": 10, "%": 10}

    def __init__(self, text):
        self.tokens = [t for t in PP_TOKEN.findall(text) if not t.isspace()]
        self.i = 0

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else ""

    def take(self):
        t = self.peek()
        self.i += 1
        return t

    def parse(self, minimum=1):
        t = self.take()
        if t in {"+", "-", "!", "~"}:
            node = (t, self.parse(11))
        elif t == "(":
            node = self.parse()
            if self.take() != ")":
                raise PreprocessError("expected ) in #if")
        elif IDENT.fullmatch(t):
            node = 0
        else:
            try:
                raw = t.rstrip("uUlL")
                node = int(raw, 8 if len(raw) > 1 and raw.startswith("0") and not raw.lower().startswith("0x") else 0)
            except ValueError:
                raise PreprocessError(f"invalid #if operand: {t!r}") from None
        while self.precedence.get(self.peek(), 0) >= minimum:
            op = self.take()
            node = (op, node, self.parse(self.precedence[op] + 1))
        return node

    def evaluate(self):
        tree = self.parse()
        if self.peek():
            raise PreprocessError(f"unexpected #if token: {self.peek()}")
        return self.eval(tree)

    def eval(self, n):
        if isinstance(n, int):
            return n
        op, a, *rest = n
        a = self.eval(a)
        if not rest:
            return {"+": lambda: a, "-": lambda: -a, "!": lambda: int(not a), "~": lambda: ~a}[op]()
        if op == "&&":
            return int(bool(a) and bool(self.eval(rest[0])))
        if op == "||":
            return int(bool(a) or bool(self.eval(rest[0])))
        b = self.eval(rest[0])
        if op in {"/", "%"}:
            if not b:
                raise PreprocessError("division by zero in #if")
            q = abs(a) // abs(b)
            q = -q if (a < 0) != (b < 0) else q
            return q if op == "/" else a - q * b
        if op in {"<<", ">>"} and not 0 <= b <= 63:
            raise PreprocessError("invalid shift in #if")
        return {"+": lambda: a+b, "-": lambda: a-b, "*": lambda: a*b,
                "<<": lambda: a<<b, ">>": lambda: a>>b, "&": lambda: a&b,
                "|": lambda: a|b, "^": lambda: a^b, "==": lambda: int(a==b),
                "!=": lambda: int(a!=b), "<": lambda: int(a<b), "<=": lambda: int(a<=b),
                ">": lambda: int(a>b), ">=": lambda: int(a>=b)}[op]()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Preprocess C for the TMS320C25 toolchain.")
    ap.add_argument("input", type=Path)
    ap.add_argument("-I", dest="includes", action="append", default=[], help="include directory")
    ap.add_argument("-D", dest="defines", action="append", default=[], help="NAME or NAME=VALUE")
    ap.add_argument("-o", "--output", type=Path)
    args = ap.parse_args(argv)
    defines: dict[str, str] = {}
    for item in args.defines:
        name, _, value = item.partition("=")
        defines[name] = value or "1"
    try:
        text = Preprocessor([Path(p) for p in args.includes], defines).preprocess_file(args.input)
    except PreprocessError as exc:
        print(f"c25cpp: error: {exc}", file=sys.stderr)
        return 1
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
