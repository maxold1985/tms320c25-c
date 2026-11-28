import unittest
from c25alloc import allocate
from c25cc import compile_source, C25Assembler
from test_abi_execution import execute


class AllocationTests(unittest.TestCase):
    def test_call_live_and_interference(self):
        temps = {"__tmp_1", "__tmp_2", "__tmp_3"}
        calls = [("main","f",["x"],["__tmp_2"])]
        lines = [" SACL __tmp_1", " SACL __tmp_2", "; __abi_call_0",
                 " SACL __tmp_3", " LAC __tmp_1", " ADD __tmp_3", " RET"]
        regs, spills, pinned = allocate(lines, temps, calls)
        self.assertIn("__tmp_1", spills)
        self.assertIn("__tmp_2", regs)
        self.assertIn("__tmp_3", regs)
        self.assertFalse(pinned)

    def test_spill_colors_and_escape(self):
        lines = [" SACL __tmp_1", " LAC __tmp_1",
                 " SACL __tmp_2", " LAC __tmp_2",
                 " LALK __tmp_3", " RET"]
        regs, spills, pinned = allocate(lines, {"__tmp_1","__tmp_2","__tmp_3"}, [], registers=())
        self.assertEqual(spills["__tmp_1"], spills["__tmp_2"])
        self.assertIn("__tmp_3", pinned)

    def test_recursive_and_wide_execution(self):
        source = """
            long f(int n) {
                if (n==0) return 100000L;
                return n + f(n-1);
            }
            int main() {
                long a = f(8);
                if (a != 100036L) return 1;
                int b[3] = {1,2,3};
                int *p = b;
                p[1] = (int)(a-100030L);
                if (p[0]+p[1]+p[2] != 10) return 2;
                return 42;
            }
        """
        self.assertEqual(execute(source, optimize=True)[0],42)
        self.assertEqual(execute(source)[0],42)

    def test_register_allocation_reduces_program(self):
        source = "int main(){int a=7;int b=9;return (a+b)*(a-b)+a*b;}"
        baseline = compile_source(source, stack_frames=True)
        optimized = compile_source(source, stack_frames=True, optimize=True)
        self.assertIn("__abi_reg_word",optimized)
        self.assertLess(len(C25Assembler(optimized,0x1000).assemble()[0]),
                        len(C25Assembler(baseline,0x1000).assemble()[0]))
        self.assertEqual(execute(source),execute(source,optimize=True))

    def test_allocation_report(self):
        report = {}
        source = "int main(){int a=7;int b=9;return (a+b)*(a-b)+a*b;}"
        compile_source(source, stack_frames=True, optimize=True, report=report)
        self.assertEqual(report["format"], "c25-allocation-v1")
        main = report["functions"]["main"]
        self.assertGreater(main["register_temporaries"], 0)
        self.assertLess(main["allocated_frame_words"], main["original_frame_words"])
        for a, neighbors in main["interference"].items():
            for b in neighbors:
                if a in main["registers"] and b in main["registers"]:
                    self.assertNotEqual(main["registers"][a], main["registers"][b])
