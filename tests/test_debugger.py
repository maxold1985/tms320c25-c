import json
import tempfile
import unittest
from pathlib import Path
from c25cc import CompileError
from c25debug import prepare

class DebuggerTests(unittest.TestCase):
    def test_prepare(self):
        with tempfile.TemporaryDirectory(prefix="s21 test ") as tmp:
            root=Path(tmp)
            (root/"m68k").mkdir()
            for role,base in (("master",0x9000),("slave",0x0200)):
                (root/"m68k"/(role+".bin")).write_bytes(bytes.fromhex("46fc270060fe"))
                d=root/"build"/role
                d.mkdir(parents=True)
                (d/"program.bin").write_bytes(bytes.fromhex("1234abcd"))
                (d/"data.bin").write_bytes(bytes.fromhex("5678"))
                (d/"program.map").write_text(f"P:_start 0x8000\nD:smoke_result 0x{base:04X}\n")
                (d/"manifest.json").write_text(json.dumps({
                    "profile":"namco-system21-c67-"+role,"word_bits":16,"byte_order":"big","entry":0x8000,
                    "program":{"file":"program.bin","base":0x8000,"words":2},
                    "data":{"file":"data.bin","base":base,"words":1}}))
            out=prepare(root,root/"debug","little")
            self.assertEqual((out/"master_program.native.bin").read_bytes(),bytes.fromhex("3412cdab"))
            self.assertEqual((out/"slave_data.native.bin").read_bytes(),bytes.fromhex("7856"))
            script=(out/"system21_load.dbg").read_text()
            self.assertIn("100000:maincpu,6",script)
            self.assertIn("8000:namcos21dsp_c67:dspmaster,2",script)
            self.assertIn("200:namcos21dsp_c67:dspslave0,1",script)
            self.assertNotIn("focus ",script)
            self.assertNotIn("\ng\n",script)
            self.assertIn("expected=0037",(out/"system21_status.dbg").read_text())
            self.assertIn('slave.state["PC"].value=0x8000',(out/"system21_entry.lua").read_text())
            out=prepare(root,root/"big","big")
            self.assertEqual((out/"master_program.native.bin").read_bytes(),bytes.fromhex("1234abcd"))
            (root/"build/slave/data.bin").write_bytes(b"")
            with self.assertRaises(CompileError):
                prepare(root,root/"invalid")
            self.assertFalse((root/"invalid/system21_load.dbg").exists())
