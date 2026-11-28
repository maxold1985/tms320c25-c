import tempfile
import unittest
import json
from pathlib import Path
from c25linkscript import Parser
from c25cc import CompileError
from c25ld import main as link
from c25tool import main as tool
from c25system21 import main as sdk

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = """
ENTRY(main)
MEMORY {
    ROM (rx) : ORIGIN = 0x8000, LENGTH = 16K
    RAM (rw) : ORIGIN = 0x9000, LENGTH = 512
}
SECTIONS {
    .text 0x8100 : { *(.text .text.*) } > ROM
    .data : { *(.data) *(.bss) } > RAM
}
"""

class LinkScriptTests(unittest.TestCase):
    def test_parse_and_validate(self):
        s = Parser(SCRIPT,"test.ld").parse()
        self.assertEqual(s.program_base,0x8100)
        self.assertEqual(s.data_base,0x9000)
        self.assertEqual(s.regions["ROM"].length,16384)
        self.assertEqual(s.validate([0],[0],{"main":0x8100}),0x8100)
        with self.assertRaises(CompileError):
            s.validate([0],[0]*513,{"main":0x8100})
        with self.assertRaises(CompileError):
            s.validate([0],[],{})
        with self.assertRaises(CompileError):
            s.check_bases(0x8000,None)

    def test_invalid_scripts(self):
        for src in (SCRIPT.replace("> ROM","> UNKNOWN"),
                    SCRIPT.replace("16K","64K"),
                    SCRIPT.replace(".text 0x8100",".text 0x7000"),
                    SCRIPT.replace("> RAM","> ROM"),
                    SCRIPT.replace("*(.bss)","*(.unknown)"),
                    SCRIPT+" INCLUDE other.ld",
                    SCRIPT.replace("ENTRY(main)","ENTRY(main) ENTRY(main)")):
            with self.subTest(src=src):
                with self.assertRaises(CompileError):
                    Parser(src,"bad.ld").parse()

    def test_linker_relocates_and_rejects_overflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            script=p/"layout.ld.linker"; script.write_text(SCRIPT)
            src=p/"main.asm"; src.write_text(".text\nmain: CALL helper\n LAC value\n RET\n")
            other=p/"other.asm"; other.write_text(".text\nhelper: RET\n.data\nvalue: .word 42\n")
            out=p/"program.bin"; data=p/"data.bin"; mapping=p/"program.map"
            args=[str(src),str(other),"-T",str(script),"-o",str(out),"--data-image",str(data),"--map",str(mapping)]
            self.assertEqual(link(args),0)
            self.assertEqual(out.read_bytes(),bytes.fromhex("fe808105c9202000ce26ce26"))
            self.assertEqual(data.read_bytes(),bytes.fromhex("002a"))
            self.assertIn("ENTRY 0x8100",mapping.read_text())
            before=out.read_bytes()
            script.write_text(SCRIPT.replace("LENGTH = 16K","LENGTH = 0x101"))
            self.assertEqual(link(args),1)
            self.assertEqual(out.read_bytes(),before)

    def test_driver_and_sdk(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            src=p/"main.c"; src.write_text("volatile int value; int main(){value=42;return 0;}")
            script=p/"layout.ld"; script.write_text(SCRIPT)
            self.assertEqual(tool([str(src),"--stack-frames","--no-libc","-T",str(script),"-o",str(p/"p.bin")]),0)
            for role in ("master","slave"):
                out=p/role
                self.assertEqual(sdk([str(src),"--role",role,"--with-sdk","-T",str(ROOT/"linker"/f"c67_{role}.ld"),"-o",str(out)]),0)
                manifest=json.loads((out/"manifest.json").read_text())
                self.assertEqual(manifest["entry"],0x8000)
                self.assertEqual(manifest["linker_script"],f"c67_{role}.ld")
            self.assertEqual(sdk([str(src),"--role","slave","-T",str(ROOT/"linker"/"c67_master.ld"),"-o",str(p/"bad")]),1)

    def test_alignment_symbols_and_assertions(self):
        src = SCRIPT.replace("ORIGIN = 0x8000", "ORIGIN = 0x8001").replace(".text 0x8100", ".text ALIGN(128)")
        src += """
        PROVIDE(__ram_start = ADDR(.data));
        PROVIDE(__ram_last = ORIGIN(RAM) + LENGTH(RAM) - 1);
        PROVIDE(__text_start = ADDR(.text));
        ASSERT(SIZEOF(.text) <= 8 && SIZEOF(.data) <= LENGTH(RAM), "image too large");
        """
        script = Parser(src,"extended.ld").parse()
        self.assertEqual(script.program_base,0x8080)
        sym = script.resolve({".text":3,".data":2},{})
        self.assertEqual(sym[("D","__ram_start")],0x9000)
        self.assertEqual(sym[("D","__ram_last")],0x91ff)
        self.assertEqual(sym[("P","__text_start")],0x8080)
        self.assertNotIn(("D","__ram_start"),script.resolve({".text":3,".data":2},{("D","__ram_start"):7}))
        with self.assertRaisesRegex(CompileError,"image too large"):
            script.resolve({".text":9,".data":2},{})
        with self.assertRaises(CompileError):
            Parser(src.replace("ALIGN(128)","ALIGN(3)"),"bad.ld").parse()

    def test_linker_provide_relocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            script=p/"layout.ld"; script.write_text(SCRIPT + """
                PROVIDE(__base = ADDR(.data));
                PROVIDE(__entry = ADDR(.text));
                ASSERT(SIZEOF(.data) == 1, "one word required");
            """)
            src=p/"main.asm"; src.write_text(".text\nmain: LALK __base\n B __entry\n.data\nptr: .word P:__entry\n")
            out=p/"program.bin"; data=p/"data.bin"; mapping=p/"program.map"
            self.assertEqual(link([str(src),"-T",str(script),"-o",str(out),"--data-image",str(data),"--map",str(mapping)]),0)
            self.assertEqual(data.read_bytes(),bytes.fromhex("8100"))
            self.assertIn("D:__base 0x9000",mapping.read_text())
            self.assertIn("P:__entry 0x8100",mapping.read_text())
            self.assertEqual(out.read_bytes()[2:4],bytes.fromhex("9000"))
            self.assertEqual(out.read_bytes()[-2:],bytes.fromhex("8100"))

    def test_default_system21_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            src=p/"main.c"; src.write_text("volatile int result; int main(){result=42;return 0;}")
            out=p/"build"
            self.assertEqual(sdk([str(src),"--with-sdk","-o",str(out)]),0)
            manifest=json.loads((out/"manifest.json").read_text())
            self.assertEqual(manifest["linker_script"],"system21.ld")
            self.assertEqual(manifest["program"]["base"],0x8000)
            self.assertEqual(manifest["data"]["base"],0x9000)
            self.assertIn("D:__data_limit 0xEFFF",(out/"program.map").read_text())
