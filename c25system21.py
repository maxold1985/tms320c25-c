"""Build a freestanding master-C67 homebrew image for Namco System 21.
No ROM injection, reset-vector patch, or original firmware loader is provided.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import tempfile
from c25cc import CompileError
from c25tool import main as tool_main

ROOT = Path(__file__).resolve().parent
PROGRAM_FIRST, PROGRAM_LAST = 0x8000, 0xbfff
DATA_FIRST, DATA_LAST = 0x8000, 0xffff
SLAVE_PROGRAM_FIRST, SLAVE_PROGRAM_LAST = 0x8000, 0x8fff
SLAVE_DATA_FIRST, SLAVE_DATA_LAST = 0x0200, 0x03ff


def validate_region(base, size_bytes, first, last, name):
    if size_bytes % 2:
        raise CompileError(f"{name} must contain whole 16-bit words")
    words = size_bytes // 2
    if not first <= base <= last or words > last - base + 1:
        raise CompileError(f"{name} does not fit mapped C67 range")
    return words


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inputs", nargs="+", type=Path)
    ap.add_argument("--role", choices=("master", "slave"), default="master")
    ap.add_argument("--program-base", type=lambda x: int(x, 0))
    ap.add_argument("--data-base", type=lambda x: int(x, 0))
    ap.add_argument("-T", "--script", "--linker-script", type=Path)
    ap.add_argument("-o", "--output-dir", required=True, type=Path)
    ap.add_argument("-I", action="append", default=[])
    ap.add_argument("--with-sdk", action="store_true")
    ap.add_argument("--with-string", action="store_true")
    ap.add_argument("--with-fixed", action="store_true")
    ap.add_argument("--with-softfloat", action="store_true")
    ap.add_argument("--stack-words", type=int)
    ap.add_argument("--no-opt", action="store_true")
    args = ap.parse_args(argv)
    try:
        slave = args.role == "slave"
        pfirst, plast = (SLAVE_PROGRAM_FIRST, SLAVE_PROGRAM_LAST) if slave else (PROGRAM_FIRST, PROGRAM_LAST)
        dfirst, dlast = (SLAVE_DATA_FIRST, SLAVE_DATA_LAST) if slave else (DATA_FIRST, DATA_LAST)

        if args.script is None and args.program_base is None and args.data_base is None:
            args.script = ROOT / ("linker/c67_slave.ld" if slave else "system21.ld")
        if args.script:
            from c25linkscript import read_script
            script = read_script(args.script)
            script.check_bases(args.program_base, args.data_base)
            if script.entry not in (None, "_start"):
                raise CompileError("C67 startup requires ENTRY(_start)")
            args.program_base, args.data_base = script.program_base, script.data_base
            for name, first, last in ((".text",pfirst,plast),(".data",dfirst,dlast)):
                region = script.sections[name].region
                validate_region(region.origin, region.length*2, first, last, name)
        elif args.program_base is None or args.data_base is None:
            raise CompileError("provide -T or both --program-base and --data-base")
        validate_region(args.program_base, 0, pfirst, plast, "program")
        validate_region(args.data_base, 0, dfirst, dlast, "data")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            program, data, mapping = root/"program.bin", root/"data.bin", root/"program.map"
            cmd = [str(p.resolve()) for p in args.inputs]
            if args.with_sdk:
                if slave:
                    cmd.append(str(ROOT/"libc"/"system21_c67_slave.c"))
                else:
                    cmd += [str(ROOT/"libc"/name) for name in ("system21_c67.c", "system21_math3d.c", "system21_mesh.c")]
            if args.with_fixed:
                cmd.append(str(ROOT/"libc"/"c25fixed.c"))
            cmd += ["--stack-frames", "--startup", "--no-libc", "--program-base",
                    hex(args.program_base), "--data-base", hex(args.data_base),
                    "-o", str(program), "--data-image", str(data), "--map", str(mapping)]
            if args.script:
                cmd += ["-T", str(args.script.resolve())]
            if args.with_string:
                cmd.append("--with-string")
            if args.with_softfloat:
                cmd.append("--with-softfloat")
            if args.stack_words is not None:
                cmd += ["--stack-words", str(args.stack_words)]
            if not args.no_opt:
                cmd += ["-O", "--gc-functions"]
            for directory in args.I:
                cmd += ["-I", directory]
            if tool_main(cmd):
                return 1
            pwords = validate_region(args.program_base, program.stat().st_size,
                                     pfirst, plast, "program")
            dwords = validate_region(args.data_base, data.stat().st_size,
                                     dfirst, dlast, "data")
            if f"P:_start 0x{args.program_base:04X}" not in mapping.read_text():
                raise CompileError("startup entry is not at program base")
            manifest = {"profile": "namco-system21-c67-" + args.role, "word_bits": 16,
                        "byte_order": "big", "entry": args.program_base,
                        "program": {"file": "program.bin", "base": args.program_base, "words": pwords},
                        "data": {"file": "data.bin", "base": args.data_base, "words": dwords},
                        "requires_external_loader": True, "mame_execution_validated": False,
                        "requires_b0_data_mapping": slave and args.data_base < 0x0300}
            if args.script:
                manifest["linker_script"] = args.script.name
            args.output_dir.mkdir(parents=True, exist_ok=True)
            for f in (program, data, mapping):
                (args.output_dir/f.name).write_bytes(f.read_bytes())
            (args.output_dir/"manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
        return 0
    except (CompileError, OSError, ValueError) as exc:
        print(f"c25system21: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
