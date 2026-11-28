import unittest
import tempfile
import json
from c25system21 import main as system21_main
from c25cc import compile_source, CompileError
from pathlib import Path
from c25cpp import Preprocessor
from test_abi_execution import execute

ROOT = Path(__file__).resolve().parents[1]


class SoftFloatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = Preprocessor([ROOT / "include"]).preprocess_file(ROOT / "libc" / "c25softfloat.c")

    def check_cases(self, cases):
        for fn, args, expected in cases:
            with self.subTest(fn=fn, args=args):
                source = self.library + "int main() { return " + fn + "(" + args + ") == " + expected + "; }"
                self.assertEqual(execute(source, limit=1000000, optimize=True, stack_words=512)[0], 1)

    def test_c67_build_softfloat(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            src = root / "main.c"
            src.write_text('#include <c25softfloat.h>\nvolatile sf32_t result;\nint main(){ result = sf32_mul(0x3fc00000UL,0x40000000UL); return 0; }')
            out = root / "build"
            self.assertEqual(system21_main([str(src), "--program-base", "0x8000", "--data-base", "0x9000", "--with-softfloat", "-o", str(out)]), 0)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertLessEqual(manifest["program"]["words"], 0x4000)
            self.assertGreaterEqual(manifest["data"]["words"], 512)

    def test_prune_unreachable_functions(self):
        source = """
            int dead() { return 99; }
            int f(int x) { if (x == 0) return 1; return f(x-1); }
            int main() { return f(2); }
        """
        asm = compile_source(source, stack_frames=True, gc_functions=True)
        self.assertNotIn(".global dead", asm)
        self.assertIn(".global f", asm)
        self.assertIn("CALL f", asm)
        with self.assertRaises(CompileError):
            compile_source("int f(){return 0;}", stack_frames=True, gc_functions=True)

    def test_add_sub(self):
        self.check_cases([
            ("sf32_add", "0x3fc00000UL,0x40100000UL", "0x40700000UL"),
            ("sf32_sub", "0x3fc00000UL,0x40100000UL", "0xbf400000UL"),
            ("sf32_add", "0x3f800000UL,0x33800000UL", "0x3f800000UL"),
            ("sf32_add", "0x3f800001UL,0x33800000UL", "0x3f800002UL"),
            ("sf32_add", "0x007fffffUL,1UL", "0x00800000UL"),
            ("sf32_sub", "0x00800000UL,1UL", "0x007fffffUL"),
            ("sf32_add", "0x7f800000UL,0xff800000UL", "0x7fc00000UL"),
            ("sf32_add", "0x80000000UL,0x80000000UL", "0x80000000UL"),
        ])

    def test_multiply_divide(self):
        self.check_cases([
            ("sf32_mul", "0x3fc00000UL,0x40000000UL", "0x40400000UL"),
            ("sf32_mul", "0x3f800001UL,0x3f800001UL", "0x3f800002UL"),
            ("sf32_mul", "0x00800000UL,0x3f000000UL", "0x00400000UL"),
            ("sf32_mul", "0x7f7fffffUL,0x40000000UL", "0x7f800000UL"),
            ("sf32_mul", "0UL,0x7f800000UL", "0x7fc00000UL"),
            ("sf32_div", "0x3f800000UL,0x40400000UL", "0x3eaaaaabUL"),
            ("sf32_div", "0xbf800000UL,0UL", "0xff800000UL"),
            ("sf32_div", "1UL,0x40000000UL", "0UL"),
            ("sf32_div", "3UL,0x40000000UL", "2UL"),
        ])

    def test_conversions_and_compare(self):
        self.check_cases([
            ("sf32_from_i32", "1L", "0x3f800000UL"),
            ("sf32_from_i32", "-123L", "0xc2f60000UL"),
            ("sf32_from_i32", "2147483647L", "0x4f000000UL"),
            ("sf32_from_i32", "(-2147483647L-1L)", "0xcf000000UL"),
            ("sf32_to_i32", "0xc2f70000UL", "-123L"),
            ("sf32_to_i32", "0x7f800000UL", "2147483647L"),
            ("sf32_compare", "0x80000000UL,0UL", "0"),
            ("sf32_compare", "0x7fc00001UL,0UL", "2"),
            ("sf32_compare", "0xc0000000UL,0xbf800000UL", "-1"),
        ])
