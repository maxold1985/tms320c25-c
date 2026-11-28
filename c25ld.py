#!/usr/bin/env python3
"""Link c25cc assembly/object modules into a raw TMS320C25 binary."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from c25cc import C25Assembler, CompileError, words_to_bytes


LOCAL_PREFIXES = (
    "__tmp_",
    "cmp_",
    "logic_",
    "else_",
    "endif_",
    "while_",
    "endwhile_",
    "for_",
    "endfor_",
    "do_",
    "enddo_",
    "not_",
    "__strlit_",
    "word_shift_",
    "wide_shift_",
    "wide_cmp_",
    "div_",
    "long_div_",
    "long_abs_",
    "shift_",
    "shr_div2_",
    "for_post_",
)


def load_module(path: Path, index: int) -> str:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".obj":
        data = json.loads(text)
        if data.get("format") != "c25cc-obj-v1":
            raise CompileError(f"{path}: unsupported object format")
        text = str(data["asm"])
    return namespace_locals(text, f"m{index}")


def namespace_locals(asm: str, prefix: str) -> str:
    names: set[str] = set()
    for line in asm.splitlines():
        match = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*):", line)
        if match and match.group(1).startswith(LOCAL_PREFIXES):
            names.add(match.group(1))
    for line in asm.splitlines():
        for name in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", line):
            if name.startswith(LOCAL_PREFIXES):
                names.add(name)
    result = asm
    for name in sorted(names, key=len, reverse=True):
        result = re.sub(rf"\b{re.escape(name)}\b", f"{prefix}_{name}", result)
    return result


def combine(modules: list[str]) -> str:
    text_parts: list[str] = [".text"]
    data_parts: list[str] = [".data"]
    for module in modules:
        section = "text"
        for raw in module.splitlines():
            line = raw.rstrip()
            stripped = line.strip()
            if not stripped or stripped.startswith(";"):
                continue
            if stripped == ".text":
                section = "text"
                continue
            if stripped == ".data":
                section = "data"
                continue
            (text_parts if section == "text" else data_parts).append(line)
    return "\n".join([*text_parts, "", *data_parts, ""]) + "\n"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Link c25cc .asm/.obj modules into a raw TMS320C25 binary.")
    ap.add_argument("inputs", nargs="+", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--map", type=Path)
    ap.add_argument("--data-image", type=Path, help="write initialized data RAM words")
    ap.add_argument("--endian", choices=("big", "little"), default="big")
    ap.add_argument("--data-base", type=lambda s: int(s, 0), default=None)
    ap.add_argument("--program-base", type=lambda s: int(s, 0))
    ap.add_argument("-T", "--script", "--linker-script", type=Path, help="read MEMORY/SECTIONS/ENTRY linker script")
    ap.add_argument("--relocatable", action="store_true", help="use binary relocation linker even for v1 and ASM inputs")
    args = ap.parse_args(argv)
    try:
        from c25obj import FORMAT, build_object, link_objects
        from c25linkscript import read_script
        script = read_script(args.script) if args.script else None
        if script:
            script.check_bases(args.program_base, args.data_base)
            args.program_base, args.data_base = script.program_base, script.data_base
        else:
            args.program_base, args.data_base = args.program_base or 0, args.data_base or 0
        inputs = [json.loads(p.read_text(encoding="utf-8")) if p.suffix.lower() == ".obj" else None
                  for p in args.inputs]
        if script or args.relocatable or args.program_base or any(o and o.get("format") == FORMAT for o in inputs):
            objects = []
            for path, obj in zip(args.inputs, inputs):
                if obj is None:
                    objects.append(build_object(path.stem, path.read_text(encoding="utf-8")))
                elif obj.get("format") == FORMAT:
                    objects.append(obj)
                elif obj.get("format") == "c25cc-obj-v1":
                    objects.append(build_object(path.stem, obj["asm"]))
                else:
                    raise CompileError(f"{path}: unsupported object format")
            words, data, labels, data_labels = link_objects(objects, args.data_base, args.program_base, script=script)
        else:
            asm = combine([load_module(path, i) for i, path in enumerate(args.inputs)])
            assembler = C25Assembler(asm, args.data_base)
            words, _ = assembler.assemble()
            data, labels, data_labels = assembler.data_image(), assembler.labels, assembler.data_labels
        entry = script.validate(words, data, labels) if script else None
    except (CompileError, ValueError, KeyError, TypeError, OSError) as exc:
        print(f"c25ld: error: {exc}", file=sys.stderr)
        return 1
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


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
