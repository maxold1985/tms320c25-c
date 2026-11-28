#!/usr/bin/env python3
"""One-command driver for the TMS320C25 C toolchain."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from c25cc import C25Assembler, CompileError, compile_source, object_from_asm, words_to_bytes
from c25cpp import PreprocessError, Preprocessor
from c25ld import combine, namespace_locals


ROOT = Path(__file__).resolve().parent
DEFAULT_INCLUDE = ROOT / "include"
DEFAULT_LIBC = ROOT / "libc" / "c25lib.c"
ASM_SUFFIXES = {".asm", ".s", ".c25asm"}
C_SUFFIXES = {".c"}
OBJ_SUFFIXES = {".obj"}


def compile_text(source: str, stem: str, emit: str) -> str | bytes:
    asm = compile_source(source)
    if emit == "asm":
        return asm
    if emit == "obj":
        import json

        return json.dumps(object_from_asm(stem, asm), indent=2) + "\n"
    assembler = C25Assembler(asm)
    words, _ = assembler.assemble()
    return words_to_bytes(words, "big")


def load_obj_module(path: Path) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != "c25cc-obj-v1":
        raise CompileError(f"{path}: unsupported object format")
    return str(data["asm"])


def mixed_modules(args: argparse.Namespace, pp: Preprocessor) -> tuple[list[str], str]:
    c_sources: list[str] = []
    if args.stack_frames and any(path.suffix.lower() != ".c" for path in args.inputs):
        raise CompileError("--stack-frames currently supports only C inputs")
    modules: list[str] = []
    preprocessed_parts: list[str] = []
    has_c = False

    for path in args.inputs:
        suffix = path.suffix.lower()
        if suffix in C_SUFFIXES:
            has_c = True
            source = pp.preprocess_file(path)
            c_sources.append(source)
            preprocessed_parts.append(f"; begin preprocessed C: {path}\n{source}\n; end preprocessed C: {path}\n")
            continue
        if suffix in ASM_SUFFIXES:
            asm = path.read_text(encoding="utf-8")
            modules.append(namespace_locals(asm, f"asm{len(modules)}"))
            preprocessed_parts.append(f"; begin asm: {path}\n{asm}\n; end asm: {path}\n")
            continue
        if suffix in OBJ_SUFFIXES:
            modules.append(namespace_locals(load_obj_module(path), f"obj{len(modules)}"))
            preprocessed_parts.append(f"; linked object: {path}\n")
            continue
        raise CompileError(f"{path}: unsupported input suffix {suffix}; use .c, .asm, .s, .c25asm, or .obj")

    if has_c and not args.no_libc and args.emit == "bin":
        libc_source = pp.preprocess_file(DEFAULT_LIBC)
        c_sources.append(libc_source)
        preprocessed_parts.append(f"; begin preprocessed C: {DEFAULT_LIBC}\n{libc_source}\n; end preprocessed C: {DEFAULT_LIBC}\n")

    if c_sources:
        modules.insert(0, compile_source("\n".join(c_sources), stack_frames=args.stack_frames))

    return modules, "\n".join(preprocessed_parts)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Preprocess, compile, assemble, and link mixed C/ASM for TMS320C25.")
    ap.add_argument("inputs", nargs="+", type=Path)
    ap.add_argument("-I", dest="includes", action="append", default=[])
    ap.add_argument("-D", dest="defines", action="append", default=[])
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--emit", choices=("i", "asm", "obj", "bin"), default="bin")
    ap.add_argument("--map", type=Path)
    ap.add_argument("--data-image", type=Path, help="write initialized data RAM words")
    ap.add_argument("--endian", choices=("big", "little"), default="big")
    ap.add_argument("--data-base", type=lambda s: int(s, 0), default=0, help="first data-memory address for variables")
    ap.add_argument("--stack-frames", action="store_true", help="experimental stack ABI")
    ap.add_argument("--no-libc", action="store_true", help="do not link the bundled libc source")
    args = ap.parse_args(argv)
    defines: dict[str, str] = {}
    for item in args.defines:
        name, _, value = item.partition("=")
        defines[name] = value or "1"
    include_dirs = [Path(p) for p in args.includes] + [DEFAULT_INCLUDE]
    try:
        if args.data_image and args.emit != "bin":
            raise CompileError("--data-image requires binary output")
        pp = Preprocessor(include_dirs, defines)
        modules, preprocessed = mixed_modules(args, pp)
        if args.emit == "i":
            args.output.write_text(preprocessed, encoding="utf-8")
            return 0
        asm = combine(modules)
        if args.emit == "asm":
            args.output.write_text(asm, encoding="utf-8")
            return 0
        if args.emit == "obj":
            args.output.write_text(json.dumps(object_from_asm(args.inputs[0].stem, asm), indent=2) + "\n", encoding="utf-8")
            return 0
        assembler = C25Assembler(asm, args.data_base)
        words, _ = assembler.assemble()
        args.output.write_bytes(words_to_bytes(words, args.endian))
        if args.data_image:
            args.data_image.write_bytes(words_to_bytes(assembler.data_image(), args.endian))
        if args.map:
            lines = [
                *(f"P:{name} 0x{addr:04X}" for name, addr in sorted(assembler.labels.items())),
                *(f"D:{name} 0x{addr:04X}" for name, addr in sorted(assembler.data_labels.items())),
            ]
            args.map.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return 0
    except (CompileError, PreprocessError) as exc:
        print(f"c25tool: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
