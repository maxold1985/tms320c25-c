import json
import tempfile
import unittest
from pathlib import Path

from c25cc import C25Assembler, CompileError, compile_source, main as cc_main
from c25ir import MachineIR
from c25obj import build_object, link_objects
from c25ld import main as ld_main
from c25tool import main as tool_main


class IRObjectTests(unittest.TestCase):
    def test_machine_ir_cfg_and_optimization(self):
        source = ".text\nmain:\n MAR *,AR0\n MAR *,AR0\n B end\nend:\n LACK 7\n RET\n"
        ir = MachineIR.parse(source)
        self.assertEqual(len(ir.blocks()), 2)
        self.assertEqual(ir.blocks()[0]["successors"], [1])
        optimized = ir.optimize()
        self.assertLess(len(optimized.instructions), len(ir.instructions))
        words, labels = C25Assembler(optimized.assembly()).assemble()
        self.assertEqual(words, [0x5588, 0xCA07, 0xCE26])
        self.assertEqual(labels["end"], 1)
        self.assertEqual(ir.export()["format"], "c25-machine-ir-v1")
        repeated = MachineIR.parse(".text\n RPTK 2\n MAR *,AR0\n MAR *,AR0\n")
        self.assertEqual(repeated.optimize().assembly(), repeated.assembly())

    def test_relocate_cross_module_and_page(self):
        a = build_object("a", ".text\n.global main\nmain: CALL helper\n LAC value\n RET\n.data\nptr: .word D:value\nfn: .word P:helper\n")
        b = build_object("b", ".text\n.global helper\nhelper: LACK 7\n RET\n.data\nvalue: .word 42\n")
        self.assertEqual(len(a["relocations"]), 4)
        words, data, p, d = link_objects([a,b], 0x1ff, 0x800)
        self.assertEqual(p["helper"], 0x805)
        self.assertEqual(d["value"], 0x201)
        self.assertEqual(words, [0xFE80, 0x805, 0xC804, 0x2001, 0xCE26, 0xCA07, 0xCE26])
        self.assertEqual(data, [0x201, 0x805, 42])

    def test_local_symbols_and_unresolved(self):
        a = build_object("a", ".text\na: B tmp\ntmp: RET\n.local tmp\n")
        b = build_object("b", ".text\nb: B tmp\ntmp: RET\n.local tmp\n")
        words, _, p, _ = link_objects([a,b], program_base=0x100)
        self.assertEqual(words, [0xff80,0x102,0xce26,0xff80,0x105,0xce26])
        self.assertEqual(p["m0_tmp"], 0x102)
        with self.assertRaises(CompileError):
            link_objects([build_object("bad", ".text\n CALL missing\n")])
        with self.assertRaises(CompileError):
            link_objects([a,a])

    def test_object_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            c = root / "main.c"
            c.write_text("int main() { int x = 7; return x; }")
            obj, binary, data = root/"m.obj", root/"m.bin", root/"d.bin"
            self.assertEqual(cc_main([str(c), "--stack-frames", "-O", "--obj-v2", "-o", str(obj)]), 0)
            self.assertEqual(json.loads(obj.read_text())["format"], "c25cc-obj-v2")
            self.assertEqual(ld_main([str(obj), "-o", str(binary), "--data-base", "0x1000", "--data-image", str(data)]), 0)
            self.assertTrue(binary.stat().st_size)
            self.assertTrue(data.stat().st_size)

    def test_driver_startup_and_string_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "main.c"
            source.write_text('#include <string.h>\nint main(){ return strlen("abc"); }')
            program, data, symbols = root/"p.bin", root/"d.bin", root/"p.map"
            self.assertEqual(tool_main([str(source), "--startup", "--with-string", "--stack-frames", "--no-libc", "-O", "--data-base", "0x1000", "--program-base", "0x800", "-o", str(program), "--data-image", str(data), "--map", str(symbols)]), 0)
            self.assertIn("P:_start 0x0800", symbols.read_text())
            self.assertEqual(program.read_bytes()[:8], bytes.fromhex("ce01ce07ce02ce08"))

    def test_direct_symbolic_data_initializer(self):
        a = C25Assembler(".text\nstart: RET\n.data\np: .word P:start\nq: .word D:p\n", 0x100)
        a.assemble()
        self.assertEqual(a.data_image(), [0, 0x100])

    def test_extended_native_encodings(self):
        asm = """.text
start:
 SPM 0
 FORT 1
 CMPR 2
 MPYK -1
 BIT *, 3
 IN *, PA2
 OUT *, PA3
 BLKP start, *
 BLKD 0x1234, *
 MAC start, *
 MACD start, *
 RET
"""
        words, _ = C25Assembler(asm).assemble()
        self.assertEqual(words, [0xce08,0xce0f,0xce52,0xbfff,0x9380,0x8280,0xe380,
                                 0xfc80,0,0xfd80,0x1234,0x5d80,0,0x5c80,0,0xce26])

    def test_v2_matches_assembler_for_generated_code(self):
        asm = compile_source("int main(){ int a=3; return a+4; }", stack_frames=True, optimize=True)
        a = C25Assembler(asm, 0x1000)
        direct, _ = a.assemble()
        linked, data, _, _ = link_objects([build_object("main", asm)], 0x1000)
        self.assertEqual(direct, linked)
        self.assertEqual(a.data_image(), data)
