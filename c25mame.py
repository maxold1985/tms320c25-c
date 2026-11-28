"""Prepare a manual MAME C67 debugger experiment; never launch or patch ROMs."""
import argparse
import json
from pathlib import Path
import re
import sys
from c25system21 import validate_region, PROGRAM_FIRST, PROGRAM_LAST, DATA_FIRST, DATA_LAST
from c25cc import CompileError

DEVICE = ":namcos21dsp_c67:dspmaster"


def read_symbols(path):
    symbols = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([PD]):(\w+)\s+0x([0-9a-fA-F]+)", line.strip())
        if match:
            space, name, addr = match.groups()
            key = (space, name)
            if key in symbols:
                raise CompileError("duplicate map symbol: " + name)
            symbols[key] = int(addr, 16)
    return symbols


def prepare(root, symbol="smoke_result", expected=42):
    root = Path(root)
    m = json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    if (m.get("profile"), m.get("word_bits"), m.get("byte_order")) != (
            "namco-system21-c67-master", 16, "big"):
        raise CompileError("unsupported image profile")
    for name, lo, hi in (("program", PROGRAM_FIRST, PROGRAM_LAST),
                         ("data", DATA_FIRST, DATA_LAST)):
        region = m[name]
        if region["file"] != name + ".bin":
            raise CompileError("unexpected image filename")
        words = validate_region(region["base"], (root/region["file"]).stat().st_size,
                                lo, hi, name)
        if not words or words != region["words"]:
            raise CompileError("manifest image size mismatch")
    symbols = read_symbols(root/"program.map")
    halt = symbols.get(("P", "__crt_halt"))
    if halt is None:
        raise CompileError("startup halt label missing")
    addr = symbols.get(("D", symbol))
    if addr is None:
        raise CompileError("result symbol not found in data memory: " + symbol)
    p, d = m["program"], m["data"]
    if m["entry"] != p["base"] or symbols.get(("P", "_start")) != m["entry"]:
        raise CompileError("entry mismatch")
    if not p["base"] <= halt < p["base"] + p["words"]:
        raise CompileError("halt outside image")
    if not d["base"] <= addr < d["base"] + d["words"]:
        raise CompileError("result outside data image")
    if not 0 <= expected <= 65535:
        raise CompileError("expected result must be one 16-bit word")
    # Run source from the image directory, only after selecting a safe,
    # initialized and runnable C67 machine in the debugger. Do not auto-resume.
    script = [
        f"focus {DEVICE}",
        f"load program.bin,{p['base']:x},{p['words']:x}",
        f"loadd data.bin,{d['base']:x},{d['words']:x}",
        f"do pc={m['entry']:x}",
        f"bpset {halt:x},1,{{saved smoke_result.bin,{addr:x},1}}",
    ]
    # Stale output must never be mistaken for a new test result.
    (root/"smoke_result.bin").unlink(missing_ok=True)
    (root/"smoke.dbg").write_text("\n".join(script)+"\n", encoding="ascii")
    (root/"smoke_expected.json").write_text(json.dumps({
        "symbol": symbol, "address": addr, "expected": expected,
        "halt": halt, "byte_order": "big"
    }, indent=2)+"\n", encoding="ascii")
    return script


def verify(root):
    root = Path(root)
    expectation = json.loads((root/"smoke_expected.json").read_text())
    data = (root/"smoke_result.bin").read_bytes()
    if len(data) != 2:
        raise CompileError("result dump must contain exactly one 16-bit word")
    value = int.from_bytes(data, "big")
    expected = expectation["expected"]
    print(f"Result: 0x{value:04x}; expected 0x{expected:04x}")
    return value == expected


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("directory", type=Path)
    p.add_argument("--symbol", default="smoke_result")
    p.add_argument("--expected", type=lambda v: int(v, 0), default=42)
    v = sub.add_parser("verify")
    v.add_argument("directory", type=Path)
    args = ap.parse_args(argv)
    try:
        if args.command == "prepare":
            prepare(args.directory, args.symbol, args.expected)
            print("Prepared smoke.dbg; use MAME debugger source command, inspect, then g.")
            return 0
        return 0 if verify(args.directory) else 1
    except (CompileError, OSError, ValueError, TypeError, KeyError) as exc:
        print(f"c25mame: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
