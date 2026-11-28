#!/usr/bin/env python3
"""Small ANSI-C-style preprocessor for the c25cc toolchain."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


class PreprocessError(Exception):
    pass


class Preprocessor:
    def __init__(self, include_dirs: list[Path] | None = None, defines: dict[str, str] | None = None):
        self.include_dirs = include_dirs or []
        self.defines = defines or {}
        self.include_stack: list[Path] = []

    def preprocess_file(self, path: Path) -> str:
        path = path.resolve()
        return self._preprocess(path.read_text(encoding="utf-8"), path.parent, path)

    def _preprocess(self, source: str, base: Path, current: Path) -> str:
        if current in self.include_stack:
            chain = " -> ".join(str(p) for p in [*self.include_stack, current])
            raise PreprocessError(f"recursive include: {chain}")
        self.include_stack.append(current)
        out: list[str] = []
        active_stack: list[tuple[bool, bool]] = []
        active = True
        for lineno, raw in enumerate(source.splitlines(), 1):
            stripped = raw.strip()
            if stripped.startswith("#"):
                parts = stripped[1:].strip().split(None, 1)
                directive = parts[0] if parts else ""
                rest = parts[1] if len(parts) > 1 else ""
                if directive == "include" and active:
                    out.append(self._include(rest, base))
                elif directive == "define" and active:
                    name, value = self._parse_define(rest)
                    self.defines[name] = value
                elif directive == "undef" and active:
                    self.defines.pop(rest.strip(), None)
                elif directive in {"ifdef", "ifndef", "if"}:
                    parent = active
                    cond = self._condition(directive, rest)
                    active_stack.append((parent, cond))
                    active = parent and cond
                elif directive == "else":
                    if not active_stack:
                        raise PreprocessError(f"{current}:{lineno}: #else without #if")
                    parent, was_true = active_stack[-1]
                    active_stack[-1] = (parent, not was_true)
                    active = parent and not was_true
                elif directive == "endif":
                    if not active_stack:
                        raise PreprocessError(f"{current}:{lineno}: #endif without #if")
                    active_stack.pop()
                    active = active_stack[-1][0] and active_stack[-1][1] if active_stack else True
                elif directive in {"error", "pragma"}:
                    if directive == "error" and active:
                        raise PreprocessError(f"{current}:{lineno}: {rest}")
                elif active:
                    raise PreprocessError(f"{current}:{lineno}: unsupported directive #{directive}")
            elif active:
                out.append(self._expand(raw))
        if active_stack:
            raise PreprocessError(f"{current}: unterminated #if block")
        self.include_stack.pop()
        return "\n".join(out) + "\n"

    def _include(self, rest: str, base: Path) -> str:
        match = re.fullmatch(r'[<"]([^>"]+)[>"]', rest.strip())
        if not match:
            raise PreprocessError(f"bad #include syntax: {rest}")
        name = match.group(1)
        dirs = [base, *self.include_dirs]
        for directory in dirs:
            candidate = (directory / name).resolve()
            if candidate.exists():
                return self._preprocess(candidate.read_text(encoding="utf-8"), candidate.parent, candidate)
        raise PreprocessError(f"include not found: {name}")

    def _parse_define(self, rest: str) -> tuple[str, str]:
        if not rest.strip():
            raise PreprocessError("empty #define")
        parts = rest.split(None, 1)
        name = parts[0]
        value = parts[1] if len(parts) > 1 else "1"
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise PreprocessError(f"function-like macros are not supported: {name}")
        return name, value

    def _condition(self, directive: str, rest: str) -> bool:
        name = rest.strip()
        if directive == "ifdef":
            return name in self.defines
        if directive == "ifndef":
            return name not in self.defines
        expr = self._expand(rest).strip()
        try:
            return int(expr, 0) != 0
        except ValueError:
            return bool(expr and expr != "0")

    def _expand(self, line: str) -> str:
        for _ in range(20):
            changed = False
            for name, value in sorted(self.defines.items(), key=lambda item: -len(item[0])):
                line2 = re.sub(rf"\b{re.escape(name)}\b", value, line)
                changed = changed or line2 != line
                line = line2
            if not changed:
                break
        return line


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
