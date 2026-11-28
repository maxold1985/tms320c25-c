import unittest
from c25ssa import build_ssa
from c25cc import compile_source, C25Assembler
from test_abi_execution import execute


class SSATests(unittest.TestCase):
    def diamond(self, second):
        return ["LACK 1","BZ other","LACK 7","SACL __tmp_1","B join",
                "other:",f"LACK {second}","SACL __tmp_1","join:",
                "LACL __tmp_1","RET"]

    def test_phi_constant(self):
        r = build_ssa(self.diamond(7), {"__tmp_1"}, [])
        join = next(b for b in r["blocks"] if b["phis"])
        phi = join["phis"]["__tmp_1"]
        self.assertEqual(len(phi["inputs"]),2)
        self.assertEqual(join["idom"],0)
        self.assertEqual(r["constants"][phi["result"]],7)
        self.assertEqual(r["replacements"][9],"    LACK 7")

    def test_phi_conflict(self):
        r = build_ssa(self.diamond(8), {"__tmp_1"}, [])
        self.assertNotIn(9,r["replacements"])

    def test_loop_carried_value(self):
        lines = ["LACK 0","SACL __tmp_1","loop:","LACL __tmp_1",
                 "ADDK 1","SACL __tmp_1","BNZ loop","RET"]
        r = build_ssa(lines,{"__tmp_1"},[])
        self.assertTrue(any(b["phis"] for b in r["blocks"]))
        self.assertNotIn(3,r["replacements"])

    def test_call_and_address_escape(self):
        lines = ["LACK 7","SACL __tmp_1","LALK __tmp_1","CALL f",
                 "LACL __tmp_1","RET"]
        r = build_ssa(lines,{"__tmp_1"},[])
        self.assertFalse(r["replacements"])

    def test_integration(self):
        src = """
            int f(int a) { return 3+a; }
            int main() {
                int i=0;
                int n=0;
                while(i<5) { n+=f(i); i+=1; }
                return n;
            }
        """
        report = {}
        asm = compile_source(src,stack_frames=True,optimize=True,ssa_report=report)
        self.assertEqual(report["format"],"c25-temporary-ssa-v1")
        self.assertTrue(report["functions"]["f"]["replacements"])
        self.assertEqual(execute(src,optimize=True)[0],25)
        self.assertEqual(execute(src)[0],25)
        C25Assembler(asm,0x1000).assemble()

    def test_natural_loop_report(self):
        lines = ["LACK 0","SACL __tmp_1","loop:","LACL __tmp_1",
                 "ADDK 1","SACL __tmp_1","BNZ loop","RET"]
        r = build_ssa(lines,{"__tmp_1"},[])
        self.assertEqual(len(r["loops"]),1)
        loop = r["loops"][0]
        self.assertEqual(loop["header"],1)
        self.assertEqual(loop["latches"],[1])
        self.assertEqual(loop["members"],[1])
        self.assertEqual(loop["preheader"],0)
        self.assertEqual(loop["exits"],[[1,2]])
