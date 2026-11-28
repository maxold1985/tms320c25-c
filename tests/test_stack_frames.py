import unittest

from c25cc import C25Assembler, CompileError, compile_source


class DynamicStackFramesTests(unittest.TestCase):
    def test_local_addresses_are_not_static_data_symbols(self):
        asm = compile_source("""
            int main() {
                int x = 7;
                int *p = &x;
                *p = 9;
                return x;
            }
        """, stack_frames=True)
        self.assertIn("LAR AR2", asm)
        self.assertIn("MAR *,AR3", asm)
        self.assertNotIn("main_x: .word", asm)
        self.assertNotIn("main_p: .word", asm)
        C25Assembler(asm).assemble()

    def test_recursive_call_and_local_array_assemble(self):
        asm = compile_source("""
            int sum(int n) {
                int a[2];
                a[0] = n;
                if (n == 0) return 0;
                return a[0] + sum(n - 1);
            }
            int main() {
                return sum(3);
            }
        """, stack_frames=True)
        self.assertIn("CALL sum", asm)
        self.assertIn("LAR AR2, *", asm)
        self.assertNotIn("sum_a_0: .word", asm)
        C25Assembler(asm).assemble()

    def test_legacy_default_keeps_static_local(self):
        asm = compile_source("int main() { int x = 1; return x; }")
        self.assertIn("main_x: .word", asm)

    def test_external_calls_rejected(self):
        with self.assertRaises(CompileError):
            compile_source("int f(int n); int main() { return f(1); }",
                           stack_frames=True)


if __name__ == "__main__":
    unittest.main()
