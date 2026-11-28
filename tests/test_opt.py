import unittest
from c25opt import optimize_temporaries
from c25cc import compile_source, C25Assembler
from test_abi_execution import execute


class OptimizerTests(unittest.TestCase):
    def test_dead_stores_and_call_arguments(self):
        temps = {"__tmp_1", "__tmp_2", "__tmp_3"}
        calls = [("main", "f", ["x"], ["__tmp_2"])]
        lines = ["LACK 5", "SACL __tmp_1", "SACL __tmp_2",
                 "SACL global", "; __abi_call_0", "IN __tmp_3, 0", "RET"]
        out, active, report = optimize_temporaries(lines, temps, calls)
        self.assertEqual(out[1], "")
        self.assertEqual(out[2], "SACL __tmp_2")
        self.assertEqual(out[3], "SACL global")
        self.assertEqual(out[5], "IN __tmp_3, 0")
        self.assertEqual(active, {"__tmp_2", "__tmp_3"})
        self.assertEqual(report["dead_stores_removed"], [1])

    def test_load_reuse_and_control_flow(self):
        temps = {"__tmp_1","__tmp_2"}
        lines = ["LACK 9","SACL __tmp_1","LAC __tmp_1","SACL __tmp_2",
                 "LAC __tmp_1","ADD __tmp_2","SACL __tmp_1",
                 "loop:","LAC __tmp_1","BNZ loop","RET"]
        out, _, report = optimize_temporaries(lines, temps, [])
        self.assertEqual(out[4],"")
        self.assertEqual(out[8],"LAC __tmp_1")
        self.assertEqual(report["redundant_loads_removed"], [4])

    def test_address_taken_and_loop(self):
        lines = ["SACL __tmp_1","LALK __tmp_1","SACL global","RET"]
        out, _, report = optimize_temporaries(lines, {"__tmp_1"}, [])
        self.assertEqual(out,lines)
        self.assertFalse(report["dead_stores_removed"])

    def test_cse_and_code_size(self):
        source = "int main(){int a=7; int b=3; return (a+b)*(a+b);}"
        report = {}
        asm = compile_source(source, stack_frames=True, optimize=True, report=report)
        original = compile_source(source, stack_frames=True)
        self.assertEqual(execute(source)[0],100)
        self.assertEqual(execute(source,optimize=True)[0],100)
        self.assertLess(len(C25Assembler(asm,0x1000).assemble()[0]),
                        len(C25Assembler(original,0x1000).assemble()[0]))
        self.assertIn("dead_stores_removed", report["functions"]["main"])

    def test_side_effects_and_volatile(self):
        source = """
            int counter = 0;
            int f(){counter+=1;return counter;}
            int main(){
                int a = f()+f();
                if (counter != 2 || a != 3) return 1;
                volatile int b=4;
                if (b*b != 16) return 2;
                return 42;
            }
        """
        self.assertEqual(execute(source,optimize=True)[0],42)
        asm = compile_source("int main(){volatile int b=4;return b*b;}", stack_frames=True, optimize=True)
        # Both volatile reads must survive lowering; two LT/MPY operands are not a substitute.
        self.assertGreaterEqual(sum(1 for line in asm.splitlines() if line.strip()=="LACL *"),2)
