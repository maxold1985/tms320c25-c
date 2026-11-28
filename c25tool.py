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
DEFAULT_STRING = ROOT / "libc" / "c25string.c"
DEFAULT_SOFTFLOAT = ROOT / "libc" / "c25softfloat.c"
DEFAULT_STARTUP = ROOT / "libc" / "c25crt0.asm"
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

    if args.with_string:
        if not has_c:
            raise CompileError("--with-string requires C inputs")
        c_sources.append(pp.preprocess_file(DEFAULT_STRING))
    if args.with_softfloat:
        if not has_c or not args.stack_frames:
            raise CompileError("--with-softfloat requires C inputs and --stack-frames")
        c_sources.append(pp.preprocess_file(DEFAULT_SOFTFLOAT))
    if c_sources:
        modules.insert(0, compile_source("\n".join(c_sources), stack_frames=args.stack_frames, optimize=args.optimize, stack_words=args.stack_words if args.stack_words is not None else (512 if args.with_softfloat else None), gc_functions=args.gc_functions))
    if args.startup:
        modules.insert(0, DEFAULT_STARTUP.read_text(encoding="utf-8"))

    return modules, "\n".join(preprocessed_parts)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Preprocess, compile, assemble, and link mixed C/ASM for TMS320C25.")
    ap.add_argument("inputs", nargs="+", type=Path)
    ap.add_argument("-I", dest="includes", action="append", default=[])
    ap.add_argument("-D", dest="defines", action="append", default=[])
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--emit", choices=("i", "asm", "obj", "bin", "ir"), default="bin")
    ap.add_argument("--map", type=Path)
    ap.add_argument("--data-image", type=Path, help="write initialized data RAM words")
    ap.add_argument("--endian", choices=("big", "little"), default="big")
    ap.add_argument("--data-base", type=lambda s: int(s, 0), default=None, help="first data-memory address for variables")
    ap.add_argument("-O", "-O1", dest="optimize", action="store_true")
    ap.add_argument("--obj-v2", action="store_true", help="emit binary relocatable object")
    ap.add_argument("--program-base", type=lambda s: int(s, 0))
    ap.add_argument("-T", "--script", "--linker-script", type=Path, help="read MEMORY/SECTIONS/ENTRY linker script")
    ap.add_argument("--gc-functions", action="store_true", help="omit functions unreachable from main in closed C executable")
    ap.add_argument("--stack-words", type=int, help="software stack words (default 256; 512 with softfloat)")
    ap.add_argument("--stack-frames", action="store_true", help="experimental stack ABI")
    ap.add_argument("--no-libc", action="store_true", help="do not link the bundled libc source")
    ap.add_argument("--with-softfloat", action="store_true", help="include explicit binary32 software arithmetic API")
    ap.add_argument("--with-string", action="store_true", help="include freestanding string/memory runtime")
    ap.add_argument("--startup", action="store_true", help="prepend generic _start calling main; external RAM initialization required")
    args = ap.parse_args(argv)
    if args.gc_functions and (args.emit != "bin" or any(Path(p).suffix.lower() != ".c" for p in args.inputs)):
        ap.error("--gc-functions requires a closed C binary build")
    defines: dict[str, str] = {}
    for item in args.defines:
        name, _, value = item.partition("=")
        defines[name] = value or "1"
    include_dirs = [Path(p) for p in args.includes] + [DEFAULT_INCLUDE]
    try:
        if args.data_image and args.emit != "bin":
            raise CompileError("--data-image requires binary output")
        from c25linkscript import read_script
        script = read_script(args.script) if args.script else None
        if script:
            if args.emit != "bin":
                raise CompileError("linker script requires binary output")
            script.check_bases(args.program_base, args.data_base)
            args.program_base, args.data_base = script.program_base, script.data_base
        else:
            args.program_base, args.data_base = args.program_base or 0, args.data_base or 0
        pp = Preprocessor(include_dirs, defines)
        modules, preprocessed = mixed_modules(args, pp)
        if args.emit == "i":
            args.output.write_text(preprocessed, encoding="utf-8")
            return 0
        asm = combine(modules)
        if args.emit == "ir":
            from c25ir import MachineIR
            args.output.write_text(json.dumps(MachineIR.parse(asm).export(), indent=2) + "\n", encoding="utf-8")
            return 0
        if args.emit == "asm":
            args.output.write_text(asm, encoding="utf-8")
            return 0
        if args.emit == "obj":
            if args.obj_v2:
                from c25obj import build_object
                obj = build_object(args.inputs[0].stem, asm)
            else:
                obj = object_from_asm(args.inputs[0].stem, asm)
            args.output.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
            return 0
        if script or args.program_base:
            from c25obj import build_object, link_objects
            words, data, labels, data_labels = link_objects([build_object(args.inputs[0].stem, asm)], args.data_base, args.program_base, script=script)
        else:
            assembler = C25Assembler(asm, args.data_base)
            words, _ = assembler.assemble()
            data, labels, data_labels = assembler.data_image(), assembler.labels, assembler.data_labels
        entry = script.validate(words, data, labels) if script else None
        args.output.write_bytes(words_to_bytes(words, args.endian))
        if args.data_image:
            args.data_image.write_bytes(words_to_bytes(data, args.endian))
        if args.map:
            lines = [
                *(f"P:{name} 0x{addr:04X}" for name, addr in sorted(labels.items())),
                *(f"D:{name} 0x{addr:04X}" for name, addr in sorted(data_labels.items())),
            ]
            if entry is not None:
                lines.append(f"ENTRY 0x{entry:04X}")
            args.map.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return 0
    except (CompileError, PreprocessError, ValueError, KeyError, OSError) as exc:
        print(f"c25tool: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
