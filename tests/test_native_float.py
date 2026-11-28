import tempfile
import unittest
from pathlib import Path

from c25cc import compile_source, CompileError
from c25system21 import main as build
from test_abi_execution import execute


class NativeFloatTests(unittest.TestCase):
    def check(self, source):
        self.assertEqual(execute(source, limit=2000000, stack_words=512, optimize=True)[0], 42)

    def test_arithmetic_and_calls(self):
        self.check("""
            float g = -1.5f;
            float multiply(float x, float y) { return x*y; }
            int main() {
                float a = multiply(1.5f, 2);
                if (a != 3.0f) return 1;
                if (a + g != 1.5f) return 2;
                if (a - 1.25f != 1.75f) return 3;
                if (a / 2 != 1.5f) return 4;
                if (!(a > 2.0f && a >= 3.0f && g < 0)) return 5;
                return 42;
            }
        """)

    def test_arrays_pointers_and_conversion(self):
        self.check("""
            float g[2] = {2, -0.5f};
            int main() {
                float a[3] = {1.25f, -2, 3.5f};
                float *p = a;
                *(p+1) = g[0] + g[1];
                if (a[1] != 1.5f) return 1;
                if (sizeof(float) != 2) return 2;
                int n = a[2];
                if (n != 3) return 3;
                long k = (long)-3.75f;
                if (k != -3L) return 4;
                unsigned long u = 0x80000000UL;
                float f = u;
                if ((unsigned long)f != u) return 5;
                return 42;
            }
        """)

    def test_zero_and_unordered(self):
        self.check("""
            int main() {
                float z = -0.0f;
                if (z || !(!z)) return 1;
                float n = z / z;
                if (n == n || n <= 0 || n >= 0 || n < 0 || n > 0) return 2;
                if (n != n && n) return 42;
                return 3;
            }
        """)

    def test_c67_build(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            src = root / "main.c"
            src.write_text("volatile float result; int main(){result=1.5f*2.0f;return 0;}")
            out = root / "build"
            self.assertEqual(build([str(src),"--program-base","0x8000","--data-base","0x9000","-o",str(out)]),0)
            symbols = (out/"program.map").read_text()
            self.assertIn("P:sf32_mul ",symbols)
            self.assertNotIn("P:sf32_div ",symbols)

    def test_legacy_rejected(self):
        with self.assertRaises(CompileError):
            compile_source("int main(){float x=1.0f;return 0;}")
