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
