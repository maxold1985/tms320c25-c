import tempfile
import unittest
from pathlib import Path
from c25cc import C25Assembler, CompileError, main as cc_main
from c25ld import main as ld_main
from c25tool import main as tool_main


class DataImageTests(unittest.TestCase):
    def test_images(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "main.c"
            source.write_text('long n = 0x12345678L; char s[] = "A"; int main() { return 0; }')
            binary, data, obj = root / "p.bin", root / "d.bin", root / "p.obj"
            options = ["--data-base", "0x1000", "--data-image", str(data), "-o", str(binary)]
            self.assertEqual(cc_main([str(source), *options]), 0)
            self.assertEqual(data.read_bytes()[:8], bytes.fromhex("5678123400410000"))
            self.assertEqual(cc_main([str(source), "-o", str(obj)]), 0)
            self.assertEqual(ld_main([str(obj), *options]), 0)
            self.assertEqual(data.read_bytes()[:8], bytes.fromhex("5678123400410000"))
            self.assertEqual(tool_main([str(source), *options, "--no-libc", "--stack-frames"]), 0)
            self.assertEqual(data.read_bytes()[:8], bytes.fromhex("5678123400410000"))

    def test_bounds_and_duplicate_labels(self):
        with self.assertRaises(CompileError):
            C25Assembler(".data\na: .word 0\nb: .word 0", 65535).assemble()
        with self.assertRaises(CompileError):
            C25Assembler(".text\na: NOP\na: RET").assemble()
