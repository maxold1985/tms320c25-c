"""Run with a GNU m68k cross-toolchain on PATH (Linux or bare-metal ELF)."""
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFIX = os.environ.get("M68K_PREFIX") or next(
    (p for p in ("m68k-elf-", "m68k-linux-gnu-")
     if shutil.which(p+"gcc") and shutil.which(p+"objcopy")), "")

@unittest.skipUnless(PREFIX and shutil.which(PREFIX+"gcc") and shutil.which(PREFIX+"objcopy"),
                     "GNU M68000 cross-toolchain not installed")
class M68KLinkerTests(unittest.TestCase):
    def test_ram_images(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            for role,value in (("master",42),("slave",43)):
                with self.subTest(role=role):
                    elf = path/(role+".elf")
                    binary = path/(role+".bin")
                    subprocess.run([PREFIX+"gcc","-m68000","-Os","-ffreestanding",
                        "-fno-pic","-fno-pie","-fno-stack-protector","-fno-unwind-tables",
                        "-fno-asynchronous-unwind-tables","-nostdlib","-static","-no-pie",
                        "-Wl,--build-id=none","-Wl,--orphan-handling=error",
                        "-T",str(ROOT/"linker"/("m68k_"+role+".ld")),
                        str(ROOT/"libc/m68k_crt0.S"),
                        str(ROOT/"examples"/("system21_m68k_"+role+".c")),
                        "-o",str(elf)],check=True,capture_output=True)
                    subprocess.run([PREFIX+"objcopy","-O","binary",str(elf),str(binary)],check=True)
                    header = elf.read_bytes()
                    self.assertEqual(header[:6],b"\x7fELF\x01\x02")
                    self.assertEqual(struct.unpack_from(">H",header,18)[0],4)
                    self.assertEqual(struct.unpack_from(">I",header,24)[0],0x100000)
                    raw = binary.read_bytes()
                    self.assertEqual(raw[:4],bytes.fromhex("46fc2700"))
                    self.assertEqual(len(raw)%2,0)
                    self.assertIn(value.to_bytes(2,"big"),raw)
                    self.assertLess(len(raw),1024)
