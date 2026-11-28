import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from c25cc import C25Assembler, compile_source, words_to_bytes
from c25cpp import Preprocessor
from c25tool import main as c25tool_main


class C25CompilerTests(unittest.TestCase):
    def test_arithmetic_and_return(self):
        asm = compile_source(
            """
            int main() {
                int a = 3;
                int b = 4;
                return a + b * 2;
            }
            """
        )
        self.assertIn(".global main", asm)
        self.assertIn("main_a:", asm)
        self.assertIn("MPY", asm)
        self.assertIn("RET", asm)

    def test_control_flow_and_global(self):
        asm = compile_source(
            """
            int out = 0;
            int main() {
                int i = 0;
                while (i < 3) {
                    i = i + 1;
                }
                if (i == 3) {
                    out = i;
                } else {
                    out = 9;
                }
                return out;
            }
            """
        )
        self.assertIn("out: .word 0", asm)
        self.assertIn("while_", asm)
        self.assertIn("else_", asm)
        self.assertIn("BZ", asm)

    def test_binary_backend_emits_words(self):
        asm = compile_source(
            """
            int out = 0;
            int main() {
                out = 1;
                return out;
            }
            """
        )
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertEqual(words[0], 0xCA01)
        self.assertIn("main", symbols)
        self.assertIn("out", symbols)
        self.assertEqual(len(words_to_bytes(words, "big")), len(words) * 2)

    def test_functions_for_arrays_and_bitwise_binary(self):
        asm = compile_source(
            """
            int table[4];
            int add(int a, int b) {
                return a + b;
            }
            int main() {
                int i = 0;
                table[0] = 1;
                for (i = 0; i < 3; i = i + 1) {
                    table[1] += add(i, 2);
                }
                do {
                    i = i - 1;
                } while (i && table[1]);
                return table[1] | 4;
            }
            """
        )
        self.assertIn("CALL add", asm)
        self.assertIn("table_1", asm)
        self.assertIn("OR", asm)
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 10)
        self.assertIn("table_0", symbols)
        self.assertIn("add", symbols)

    def test_shift_left_and_right_binary(self):
        asm = compile_source(
            """
            int out = 0;
            int main() {
                int a = 3;
                int b = 1;
                out = (a << 4) | (16 >> b);
                return out;
            }
            """
            + "\n"
            + (ROOT / "libc" / "c25lib.c").read_text(encoding="utf-8")
        )
        self.assertIn("shift_loop", asm)
        self.assertIn("MPY", asm)
        self.assertIn("shr_div2_loop", asm)
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertIn("out", symbols)

    def test_preprocessor_headers_and_libc_source(self):
        pp = Preprocessor([ROOT / "include"], {"VALUE": "-7"})
        source = pp.preprocess_file(ROOT / "examples" / "libc_demo.c")
        self.assertIn("int abs(int x);", source)
        self.assertIn("32767", source)
        merged = source + "\n" + pp.preprocess_file(ROOT / "libc" / "c25lib.c")
        asm = compile_source(merged)
        self.assertIn("CALL abs", asm)
        self.assertIn("CALL max", asm)
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertIn("abs", symbols)
        self.assertIn("max", symbols)

    def test_struct_fields_are_flattened(self):
        asm = compile_source(
            """
            struct Vec3 {
                int x;
                int y;
                int z;
            };
            struct Vec3 origin;
            int main() {
                struct Vec3 p;
                p.x = 3;
                p.y = 4;
                p.z = p.x + p.y;
                origin.z = p.z;
                return origin.z;
            }
            """
        )
        self.assertIn("main_p_x", asm)
        self.assertIn("origin_z", asm)
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertIn("origin_z", symbols)
        self.assertIn("main_p_x", symbols)

    def test_static_pointer_alias_for_address_and_deref(self):
        asm = compile_source(
            """
            int value = 0;
            int main() {
                int local = 1;
                int *p;
                p = &local;
                *p = 9;
                value = *p;
                return value;
            }
            """
        )
        self.assertIn("main_local", asm)
        self.assertIn("SACL main_local", asm)
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertIn("main_p", symbols)

    def test_c25_auxiliary_register_intrinsics(self):
        asm = compile_source(
            """
            int saved = 0;
            int main() {
                c25_lar(0, 32);
                c25_larp(0);
                c25_mar_inc(0);
                saved = c25_sar(0);
                return saved;
            }
            """
        )
        self.assertIn("LAR AR0", asm)
        self.assertIn("LARP AR0", asm)
        self.assertIn("MAR *+,AR0", asm)
        self.assertIn("SAR AR0", asm)
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertIn("saved", symbols)

    def test_c25_memory_mapped_register_intrinsics(self):
        asm = compile_source(
            """
            int saved = 0;
            int main() {
                c25_mmr_write(DXR, 0x1234);
                c25_mmr_write(TIM, 7);
                c25_mmr_write(PRD, 9);
                c25_mmr_write(IMR, 3);
                c25_mmr_write(GREG, 1);
                saved = c25_mmr_read(DRR);
                return saved;
            }
            """
        )
        self.assertIn("SACL 1", asm)
        self.assertIn("SACL 2", asm)
        self.assertIn("SACL 3", asm)
        self.assertIn("SACL 4", asm)
        self.assertIn("SACL 5", asm)
        self.assertIn("LAC 0", asm)
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertIn("saved", symbols)

    def test_inline_asm_statement_in_c_source(self):
        asm = compile_source(
            """
            int out = 0;
            int main(void) {
                asm("LACK 7\\nSACL out");
                __asm__ volatile ("LACK 3");
                return out;
            }
            """
        )
        self.assertIn("    LACK 7", asm)
        self.assertIn("    SACL out", asm)
        self.assertIn("    LACK 3", asm)
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertIn("main", symbols)
        self.assertIn("out", symbols)

    def test_read_dspram_builtin_emits_c25_indirect_load(self):
        asm = compile_source(
            """
            int value = 0;
            int main(void) {
                value = read_dspram(0x8002);
                return value;
            }
            """
        )
        self.assertIn("        LAR     AR0, 8002h", asm)
        self.assertIn("        LAC     *", asm)
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertIn("value", symbols)

    def test_read_dspram_builtin_uses_changed_address(self):
        asm = compile_source(
            """
            int value = 0;
            int main(void) {
                value = read_dspram(0x8010);
                return value;
            }
            """
        )
        self.assertIn("        LAR     AR0, 8010h", asm)
        self.assertNotIn("        LAR     AR0, 8002h", asm)

    def test_read_dspram_builtin_accepts_dynamic_address(self):
        asm = compile_source(
            """
            int value = 0;
            int index = 2;
            int main(void) {
                value = read_dspram(0x8010 + index);
                return value;
            }
            """
        )
        self.assertIn("        ADD     __tmp_", asm)
        self.assertIn("        LAR     AR0, __tmp_", asm)
        self.assertIn("        LAC     *", asm)

    def test_write_dspram_builtin_emits_c25_indirect_store(self):
        asm = compile_source(
            """
            int value = 7;
            int main(void) {
                write_dspram(0x8004, value);
                return 0;
            }
            """
        )
        self.assertIn("        LAR     AR0, 8004h", asm)
        self.assertIn("        SACL    *", asm)
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertIn("__tmp_1", symbols)

    def test_assembler_accepts_h_suffix_lar_immediate(self):
        asm = """
        .text
        LAR AR0, 8002h
        LAC *
        RET
        """
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertIn("__lar_imm_tmp_0", symbols)

    def test_assembler_struct_data_labels(self):
        asm = """
        .text
        LAR AR0, packet
        LACL packet_color
        ADD packet_flags
        RET

        .data
        packet: .struct
        zcode_lo: .word 0x03A2
        zcode_hi: .word 0x0001
        color: .word 0xBD00
        flags: .word 0x13A2
        .endstruct
        """
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 0)
        self.assertEqual(symbols["packet"], 0)
        self.assertEqual(symbols["packet_zcode_lo"], 0)
        self.assertEqual(symbols["packet_color"], 2)
        self.assertEqual(symbols["packet_flags"], 3)

    def test_assembler_accepts_core_c25_instruction_set(self):
        asm = """
        .text
        start:
            NOP
            LACK 3
            ADDK 4
            SUBK 1
            LALK 0x1234, 1
            ADLK 0x0020, 2
            SBLK 0x0010, 3
            ANDK 0x00ff
            ORK 0x0100, 1
            XORK 0x000f, 2
            LARK AR2, 7
            LRLK AR3, 0x8002
            ABS
            CMPL
            ROL
            ROR
            SFL
            SFR
            ZAC
            LAC value, 1
            ADD *, 2, AR1
            SUB value, 3
            ADDC value
            ADDH value
            ADDS value
            ADDT value
            LACT value
            SUBB value
            SUBC value
            SUBH value
            SUBS value
            SUBT value
            LDP value
            LPH value
            LST value
            LST1 value
            LT value
            LTA value
            LTD value
            LTP value
            LTS value
            MPYA value
            MPYS value
            POPD value
            PSHD value
            RPT value
            SPH value
            SPL value
            SQRA value
            SQRS value
            SST value
            SST1 value
            TBLR value
            TBLW value
            ZALH value
            ZALR value
            ZALS value
            BANZ done
            BBNZ done
            BBZ done
            BC done
            BIOZ done
            BNC done
            BNV done
            BV done
        done:
            RET

        .data
        value: .word 1
        """
        words, symbols = C25Assembler(asm).assemble()
        self.assertGreater(len(words), 40)
        self.assertEqual(words[0], 0xAA00)
        self.assertIn(0xD004, words)
        self.assertIn("start", symbols)
        self.assertIn("done", symbols)
        self.assertIn("value", symbols)

    def test_c25tool_accepts_mixed_c_and_asm_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            c_path = tmp_path / "main.c"
            asm_path = tmp_path / "helper.asm"
            bin_path = tmp_path / "mixed.bin"
            map_path = tmp_path / "mixed.map"
            c_path.write_text(
                """
                int helper(void);
                int value = 0;
                int main(void) {
                    value = helper();
                    return value;
                }
                """,
                encoding="utf-8",
            )
            asm_path.write_text(
                """
                .text
                .global helper
                helper:
                    LACK 7
                    RET
                """,
                encoding="utf-8",
            )
            rc = c25tool_main([
                str(c_path),
                str(asm_path),
                "--no-libc",
                "-o",
                str(bin_path),
                "--map",
                str(map_path),
            ])
            self.assertEqual(rc, 0)
            self.assertGreater(bin_path.stat().st_size, 0)
            map_text = map_path.read_text(encoding="utf-8")
            self.assertIn("P:main", map_text)
            self.assertIn("P:helper", map_text)


if __name__ == "__main__":
    unittest.main()
