import json
import tempfile
import unittest
from pathlib import Path
from c25cc import CompileError
from c25system21 import main, validate_region


class System21ProfileTests(unittest.TestCase):
    def test_region_bounds(self):
        self.assertEqual(validate_region(0xbfff, 2, 0x8000, 0xbfff, "program"), 1)
        for base, size in [(0x7fff,2), (0xc000,2), (0xbfff,4), (0x8000,3)]:
            with self.subTest(base=base,size=size):
                with self.assertRaises(CompileError):
                    validate_region(base,size,0x8000,0xbfff,"program")

    def test_build_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "main.c"
            source.write_text('#include <system21_c67.h>\nint main(){ s21_shared_write(0xf000U,42); return s21_shared_read(0xf000U); }')
            out = root / "build"
            self.assertEqual(main([str(source),"--program-base","0x8000","--data-base","0x9000","--with-sdk","-o",str(out)]),0)
            m = json.loads((out/"manifest.json").read_text())
            self.assertEqual(m["entry"],0x8000)
            self.assertEqual(m["data"]["base"],0x9000)
            self.assertEqual(m["program"]["words"]*2,(out/"program.bin").stat().st_size)
            self.assertEqual(m["data"]["words"]*2,(out/"data.bin").stat().st_size)
            self.assertFalse(m["mame_execution_validated"])
            self.assertIn("P:_start 0x8000",(out/"program.map").read_text())

    def test_slave_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "main.c"
            src.write_text('#include <system21_c67_slave.h>\nvolatile unsigned smoke_result;\nint main(){smoke_result=s21_slave_input_count();return 0;}')
            out = root/"slave"
            cmd = [str(src),"--role","slave","--program-base","0x8000","--data-base","0x200","-o",str(out)]
            self.assertEqual(main(cmd),0)
            m=json.loads((out/"manifest.json").read_text())
            self.assertEqual(m["profile"],"namco-system21-c67-slave")
            self.assertTrue(m["requires_b0_data_mapping"])
            self.assertLessEqual(m["program"]["words"],4096)
            self.assertLessEqual(m["data"]["words"],512)
            self.assertEqual(main(cmd+["--with-sdk"]),0)
            self.assertEqual(main(cmd+["--data-base","0x9000"]),1)
            self.assertEqual(main(cmd+["--stack-words","1024"]),1)
