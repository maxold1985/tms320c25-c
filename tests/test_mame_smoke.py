import tempfile
import unittest
from pathlib import Path
from c25system21 import main as build
from c25mame import prepare, verify, read_symbols
from c25cc import CompileError

ROOT = Path(__file__).resolve().parents[1]

class MameSmokeTests(unittest.TestCase):
    def test_prepare_and_verify(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            self.assertEqual(build([str(ROOT/"examples"/"system21_c67_smoke.c"),
                                    "--program-base","0x8000","--data-base","0x9000",
                                    "-o",str(out)]),0)
            (out/"smoke_result.bin").write_bytes(b"\x00\x2a")
            script = prepare(out)
            self.assertFalse((out/"smoke_result.bin").exists())
            symbols = read_symbols(out/"program.map")
            self.assertIn("focus :namcos21dsp_c67:dspmaster",script)
            self.assertIn("do pc=8000",script)
            self.assertIn(f"bpset {symbols['P','__crt_halt']:x},1,{{saved smoke_result.bin,{symbols['D','smoke_result']:x},1}}",script)
            self.assertNotIn("g",script)
            with self.assertRaises(FileNotFoundError):
                verify(out)
            (out/"smoke_result.bin").write_bytes(b"\x00\x2a")
            self.assertTrue(verify(out))
            (out/"smoke_result.bin").write_bytes(b"\x00\x29")
            self.assertFalse(verify(out))
            (out/"smoke_result.bin").write_bytes(b"\x2a")
            with self.assertRaises(CompileError):
                verify(out)
            (out/"program.bin").write_bytes(b"\x00")
            with self.assertRaises(CompileError):
                prepare(out)
