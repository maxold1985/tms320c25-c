"""Focused wordcode interpreter for ABI tests, not a full C25 emulator."""
import unittest
from pathlib import Path
from c25cpp import Preprocessor

from c25cc import C25Assembler, compile_source


def signed(value, bits):
    value &= (1 << bits) - 1
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


def execute(source, limit=100000, optimize=False, io_read=None, io_write=None, stack_words=256, memory_out=None, memory_initial=None):
    assembler = C25Assembler(compile_source(source, stack_frames=True, optimize=optimize, stack_words=stack_words),
                             data_base=0x1000)
    words, _ = assembler.assemble()
    memory = {assembler.data_labels[k]: v for k, v in assembler.data_words.items()}
    if memory_initial is not None:
        memory.update(memory_initial)
    if memory_out is not None:
        memory_out.clear()
        memory_out.update(memory)
        memory = memory_out
    ar = [0] * 8
    arp = dp = acc = t = product = 0
    sxm = False
    pc = assembler.labels["main"]
    hardware_stack = []
    peak = 0
    overflow = assembler.labels["__abi_stack_overflow"]

    def modify(low):
        nonlocal arp
        mode = low & 0x70
        if mode == 0x10:
            ar[arp] = (ar[arp] - 1) & 0xFFFF
        elif mode == 0x20:
            ar[arp] = (ar[arp] + 1) & 0xFFFF
        elif mode:
            raise AssertionError(f"unsupported indirect mode {mode:x}")
        if low & 8:
            arp = low & 7

    def operand(low):
        if low & 0x80:
            addr = ar[arp]
            modify(low)
            return addr
        return dp * 128 + (low & 0x7F)

    def read(addr):
        return memory.get(addr, 0)

    def extension(value):
        return signed(value, 16) if sxm else value

    for _ in range(limit):
        if pc == overflow:
            return ("overflow", peak)
        word = words[pc]
        pc += 1
        hi, lo = word >> 8, word & 255
        if hi in (0xC8, 0xC9):
            dp = word & 511
        elif hi == 0xCA:
            acc = lo
        elif hi == 0xCC:
            acc += lo
        elif hi == 0xCD:
            acc -= lo
        elif hi in (0x7E, 0x7F):
            ar[arp] = (ar[arp] + (lo if hi == 0x7E else -lo)) & 65535
        elif hi == 0x55:
            if lo & 128:
                modify(lo)
        elif 0x80 <= hi <= 0x8F:
            if io_read is None:
                raise AssertionError('unexpected I/O read')
            memory[operand(lo)] = io_read(hi & 15) & 65535
        elif 0xE0 <= hi <= 0xEF:
            if io_write is None:
                raise AssertionError('unexpected I/O write')
            io_write(hi & 15, read(operand(lo)))
        elif hi in range(0x30, 0x38):
            ar[hi & 7] = read(operand(lo))
        elif hi in range(0x70, 0x78):
            memory[operand(lo)] = ar[hi & 7]
        elif hi in range(0x60, 0x68):
            memory[operand(lo)] = (acc << (hi & 7)) & 65535
        elif hi in range(0x68, 0x70):
            memory[operand(lo)] = ((acc << (hi & 7)) >> 16) & 65535
        elif hi in range(0x20, 0x30):
            acc = extension(read(operand(lo))) << (hi & 15)
        elif hi in range(0x00, 0x10):
            acc += extension(read(operand(lo))) << (hi & 15)
        elif hi in range(0x10, 0x20):
            acc -= extension(read(operand(lo))) << (hi & 15)
        elif hi == 0x41:
            acc = read(operand(lo))
        elif hi == 0x45:
            acc -= read(operand(lo))
        elif hi == 0x49:
            acc += read(operand(lo))
        elif hi == 0x4C:
            acc = (acc & ~65535) | ((acc ^ read(operand(lo))) & 65535)
        elif hi == 0x4D:
            acc |= read(operand(lo))
        elif hi == 0x4E:
            acc &= read(operand(lo))
        elif hi == 0x3C:
            t = signed(read(operand(lo)), 16)
        elif hi == 0x38:
            product = t * signed(read(operand(lo)), 16)
        elif hi == 0xCF:
            product = (t & 65535) * read(operand(lo))
        elif word == 0xCE14:
            acc = product
        elif word == 0xCE18:
            acc <<= 1
        elif word == 0xCE19:
            acc = acc >> 1 if sxm else (acc & 0xFFFFFFFF) >> 1
        elif word == 0xCE23:
            acc = -acc
        elif word == 0xCE07:
            sxm = True
        elif word == 0xCE06:
            sxm = False
        elif word == 0xCE02:
            pass
        elif word == 0xCE1D:
            acc = hardware_stack.pop()
        elif word == 0xCE1C:
            hardware_stack.append(acc & 65535)
            peak = max(peak, len(hardware_stack))
        elif word == 0xCE26:
            if not hardware_stack:
                return (signed(acc, 16), peak)
            pc = hardware_stack.pop()
        elif hi in range(0xD0, 0xE0) and lo in (4, 5, 6):
            value = words[pc] << (hi & 15)
            pc += 1
            if lo == 4:
                acc &= value
            elif lo == 5:
                acc |= value
            else:
                acc ^= value
        elif hi in range(0xD0, 0xE0) and lo in (1, 2, 3):
            value = extension(words[pc]) << (hi & 15)
            pc += 1
            if lo == 1:
                acc = value
            elif lo == 2:
                acc += value
            else:
                acc -= value
        elif hi == 0xFE:
            target = words[pc]
            hardware_stack.append(pc + 1)
            peak = max(peak, len(hardware_stack))
            if len(hardware_stack) > 8:
                raise AssertionError("hardware return stack overflow")
            pc = target
            modify(lo)
        elif hi in (0xF1, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xFF):
            target = words[pc]
            pc += 1
            condition = {0xF1: acc > 0, 0xF2: acc <= 0, 0xF3: acc < 0,
                         0xF4: acc >= 0, 0xF5: acc != 0, 0xF6: acc == 0,
                         0xFF: True}[hi]
            if condition:
                pc = target
            modify(lo)
        else:
            raise AssertionError(f"unsupported word {word:04x} at {pc-1:04x}")
        acc = signed(acc, 32)
    raise AssertionError("instruction limit exceeded")


class ABIExecutionTests(unittest.TestCase):
    def test_deep_recursion(self):
        result, peak = execute("""
            int down(int n) {
                if (n == 0) return 0;
                return down(n - 1) + 1;
            }
            int main() { return down(12); }
        """)
        self.assertEqual(result, 12)
        self.assertLessEqual(peak, 1)

    def test_nested_arguments_and_multiply(self):
        result, _ = execute("""
            int twice(int x) { return x * 2; }
            int add(int a, int b) { return a + b; }
            int main() { return add(twice(4), twice(5)); }
        """)
        self.assertEqual(result, 18)

    def test_pointer_to_caller_local(self):
        result, _ = execute("""
            int set(int *p) { *p = 42; return 0; }
            int main() { int x = 1; set(&x); return x; }
        """)
        self.assertEqual(result, 42)

    def test_overflow(self):
        result, _ = execute("""
            int down(int n) {
                if (n == 0) return 0;
                return down(n - 1) + 1;
            }
            int main() { return down(500); }
        """)
        self.assertEqual(result, "overflow")

    def test_signed_word_types_and_character_constants(self):
        result, _ = execute(r"""
            signed short twice(signed char x) { return x * 2; }
            int main() {
                char c = 'A';
                short int n = '\x02';
                signed z = '\n';
                return twice(c) + n + z + sizeof(char) + sizeof(short);
            }
        """)
        self.assertEqual(result, 144)

    def test_void_pointer_parameter_parses(self):
        asm = compile_source("int f(void *p) { return 1; } int main() { return f(0); }",
                             stack_frames=True)
        C25Assembler(asm).assemble()

    def test_unsigned_arithmetic_and_comparisons(self):
        result, _ = execute("""
            unsigned short high = 65535U;
            unsigned int f(unsigned char x) { return x + 1U; }
            int main() {
                unsigned a = 32768u;
                if (high < a) return 1;
                if (a <= 32767) return 2;
                if (f(high) != 0) return 3;
                if (a >> 15 != 1) return 4;
                if ((unsigned)-1 != 65535U) return 5;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_unsigned_division(self):
        for a, b in [(65535, 1), (65535, 257), (32768, 3),
                     (2, 5), (65535, 65534), (0, 1)]:
            with self.subTest(a=a, b=b):
                result, _ = execute(f"""
                    int main() {{
                        unsigned a = {a}U;
                        unsigned b = {b}U;
                        if (a / b != {a // b}U) return 1;
                        if (a % b != {a % b}U) return 2;
                        return 42;
                    }}
                """)
                self.assertEqual(result, 42)

    def test_signed_division_truncates_toward_zero(self):
        result, _ = execute("""
            int main() {
                int a = -17;
                int b = 5;
                if (a / b != -3) return 1;
                if (a % b != -2) return 2;
                if (17 / -5 != -3) return 3;
                if (a >> 2 != -5) return 4;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_short_circuit_skips_side_effects(self):
        result, _ = execute("""
            int calls = 0;
            int bump() { calls += 1; return 1; }
            int main() {
                if (0 && bump()) return 1;
                if (1 || bump()) { calls += 2; }
                if (1 && bump()) { calls += 4; }
                return calls;
            }
        """)
        self.assertEqual(result, 7)

    def test_long_scalar_arithmetic(self):
        result, _ = execute("""
            long global = 100000L;
            int main() {
                long a = global;
                long b = -70000L;
                a += b;
                if (a != 30000L) return 1;
                a -= 100000L;
                if (a != -70000L) return 2;
                if (a >= -65536L) return 3;
                if (sizeof(long) != 2) return 4;
                if ((int)a != -4464) return 5;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_unsigned_long_wrap_and_shift(self):
        result, _ = execute("""
            unsigned long a = 0xffffffffUL;
            int main() {
                unsigned long b = a + 1UL;
                if (b != 0UL) return 1;
                b = a >> 31;
                if (b != 1UL) return 2;
                b = 1UL << 31;
                if (b != 0x80000000UL) return 3;
                if (b <= 0x7fffffffUL) return 4;
                if ((b | 0x1234UL) != 0x80001234UL) return 5;
                if ((a & b) != b) return 6;
                if ((a ^ b) != 0x7fffffffUL) return 7;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_long_sign_and_zero_extension(self):
        result, _ = execute("""
            int main() {
                int s = -2;
                unsigned u = 65535U;
                long a = s;
                long b = u;
                if (a != -2L) return 1;
                if (b != 65535L) return 2;
                if ((a >> 1) != -1L) return 3;
                if (a + u != 65533L) return 4;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_long_arguments_and_return(self):
        result, _ = execute("""
            long sum(long a, long b, int c) { return a + b + c; }
            unsigned long down(unsigned long n) {
                if (n == 0UL) return 0x80000000UL;
                return down(n - 1UL) + 1UL;
            }
            int main() {
                if (sum(100000L, -200000L, 3) != -99997L) return 1;
                if (down(10UL) != 0x8000000aUL) return 2;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_long_multiply_cross_products(self):
        result, _ = execute("""
            long g = -100000L;
            int main() {
                long a = g;
                long b = 300L;
                if (a * b != -30000000L) return 1;
                unsigned long x = 0xffffUL;
                if (x * x != 0xfffe0001UL) return 2;
                x = 0x10001UL;
                if (x * x != 0x20001UL) return 3;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_unsigned_long_division_and_remainder(self):
        for a, b in [(4294967295, 1), (4294967295, 65537),
                     (4294967295, 4294967294), (2147483648, 3),
                     (123, 456789), (0, 1)]:
            with self.subTest(a=a, b=b):
                result, _ = execute(f"""
                    int main() {{
                        unsigned long a = {a}UL;
                        unsigned long b = {b}UL;
                        if (a / b != {a // b}UL) return 1;
                        if (a % b != {a % b}UL) return 2;
                        return 42;
                    }}
                """)
                self.assertEqual(result, 42)

    def test_signed_long_division_and_remainder(self):
        result, _ = execute("""
            int main() {
                long a = -100003L;
                long b = 100L;
                if (a / b != -1000L) return 1;
                if (a % b != -3L) return 2;
                if (a / -b != 1000L) return 3;
                if (a % -b != -3L) return 4;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_long_arrays_and_pointer_arithmetic(self):
        result, _ = execute("""
            long global[2] = {100000L, 200000L};
            long read(long *p, int i) { return p[i]; }
            int main() {
                long a[3];
                long *p = a;
                int i = 1;
                a[0] = global[1];
                p[i] = 300000L;
                *(p + 2) = -70000L;
                if (read(a, 1) != 300000L) return 1;
                if (a[0] != 200000L) return 2;
                if (a[2] != -70000L) return 3;
                if ((p+2)-p != 2) return 4;
                long x = 123456L;
                long *q = &x;
                *q = -123456L;
                if (x != -123456L) return 5;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_enums_and_nested_structs(self):
        result, _ = execute("""
            enum State { START = -1, WAIT, RUN = 8, END };
            struct Vec { int x; int y; };
            struct Entity { struct Vec p; enum State state; };
            int main() {
                struct Entity e;
                e.p.x = END;
                e.p.y = WAIT;
                e.state = RUN;
                return e.p.x + e.p.y + e.state + sizeof(struct Entity);
            }
        """)
        self.assertEqual(result, 20)

    def test_strings_and_array_initializers(self):
        result, _ = execute("""
            char global[] = "AB";
            int sum(int *p) { return p[0] + p[1]; }
            int main() {
                char s[5] = "CD";
                char *p = "E" "F";
                int n[] = {3, 4};
                long a[2] = {123456L, -5L};
                if (global[1] != 'B' || global[2] != 0) return 1;
                if (s[1] != 'D' || s[4] != 0) return 2;
                if (p[1] != 'F' || p[2] != 0) return 3;
                if (sum(n) != 7) return 4;
                if (a[0] != 123456L || a[1] != -5L) return 5;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_union_overlap_and_wide_struct_fields(self):
        result, _ = execute("""
            union Bits { unsigned long full; unsigned low; };
            struct Inner { long x; int y; };
            struct Outer { struct Inner p; unsigned long z; };
            union Bits g = {0x12345678UL};
            struct Inner global = {100000L, 7};
            int main() {
                union Bits u;
                struct Outer v;
                u.full = g.full;
                if (u.low != 0x5678U) return 1;
                u.low = 0xabcdU;
                if (u.full != 0x1234abcdUL) return 2;
                if (sizeof(union Bits) != 2) return 3;
                v.p.x = global.x;
                v.p.y = global.y;
                v.z = 0x80000000UL;
                if (v.p.x != 100000L || v.p.y != 7) return 4;
                if (v.z != 0x80000000UL) return 5;
                if (sizeof(struct Outer) != 5) return 6;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_q30_mul_div(self):
        root = Path(__file__).resolve().parents[1]
        library = Preprocessor([root / "include"]).preprocess_file(root / "libc" / "c25fixed.c")
        cases = [
            ("mul", 536870912, 536870912, 268435456),
            ("mul", -536870912, 536870912, -268435456),
            ("mul", 2147483647, 2147483647, 2147483647),
            ("mul", -2147483648, 1073741824, -2147483648),
            ("mul", -1, 536870912, 0),
            ("div", 536870912, 1073741824, 536870912),
            ("div", -536870912, 1073741824, -536870912),
            ("div", 1073741824, 536870912, 2147483647),
            ("div", -1073741824, 536870912, -2147483648),
            ("div", 1, 3, 357913941),
            ("div", 0, 0, 0),
            ("div", -1, 0, -2147483648),
        ]
        def literal(x):
            return "(-2147483647L-1L)" if x == -2147483648 else str(x) + "L"
        for op, a, b, expected in cases:
            with self.subTest(op=op,a=a,b=b):
                source = library + f"int main() {{ return q30_{op}({literal(a)}, {literal(b)}) == {literal(expected)}; }}"
                self.assertEqual(execute(source, limit=1000000)[0], 1)

    def test_fixed_point_library(self):
        root = Path(__file__).resolve().parents[1]
        pp = Preprocessor([root / "include"])
        library = pp.preprocess_file(root / "libc" / "c25fixed.c")
        result, _ = execute(library + """
            int main() {
                if (q15_mul(16384, 16384) != 8192) return 1;
                if (q15_mul(-32768, -32768) != 32767) return 2;
                if (q15_add(30000, 30000) != 32767) return 3;
                if (q15_sub(-30000, 30000) != -32768) return 4;
                if (q15_div(8192, 16384) != 16384) return 5;
                if (q15_from_q30(q30_from_q15(-8192)) != -8192) return 6;
                if (q30_add(2147483647L, 1L) != 2147483647L) return 7;
                if (q30_sub(-2147483647L-1L, 1L) != -2147483647L-1L) return 8;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_string_runtime(self):
        root = Path(__file__).resolve().parents[1]
        library = Preprocessor([root / "include"]).preprocess_file(root / "libc" / "c25string.c")
        result, _ = execute(library + """
            int main() {
                char s[8] = "abc";
                char t[8];
                if (strlen(s) != 3) return 1;
                strcpy(t, s);
                strcat(t, "de");
                if (strcmp(t, "abcde") != 0) return 2;
                memmove(t + 1, t, 4);
                if (memcmp(t, "aabcd", 5) != 0) return 3;
                memset(t, 'X', 2);
                if (t[0] != 'X' || t[1] != 'X') return 4;
                strncpy(s, "a", 4);
                if (s[3] != 0 || strlen(s) != 1) return 5;
                if (strchr(t, 'b') != t + 2) return 6;
                return 42;
            }
        """)
        self.assertEqual(result, 42)

    def test_optimized_execution_matches_unoptimized(self):
        source = """
            int add(int a, int b) { return a+b; }
            int main() {
                int x = 0;
                int i = 0;
                while (i < 5) {
                    if (i != 3) x += add(i, 1);
                    i += 1;
                }
                return x;
            }
        """
        self.assertEqual(execute(source), execute(source, optimize=True))
        self.assertEqual(execute(source, optimize=True)[0], 11)

    def test_c67_sdk_mocked_ports(self):
        root = Path(__file__).resolve().parents[1]
        pp = Preprocessor([root / "include"])
        lib = pp.preprocess_file(root / "libc" / "system21_c67.c")
        writes = []
        reads = []
        def rd(port):
            reads.append(port)
            return {0: 0x5678, 1: 0x12, 9: 0}[port]
        source = lib + """
            int main() {
                int xyz[12] = {1,2,3,4,5,6,7,8,9,10,11,12};
                if (s21_point_read(0x00012345UL) != 0x00125678UL) return 1;
                if (!s21_draw_quad(0x8001U, xyz)) return 2;
                return 42;
            }
        """
        self.assertEqual(execute(source, io_read=rd, io_write=lambda p,v: writes.append((p,v)))[0], 42)
        self.assertEqual(reads, [0,1,9])
        self.assertEqual(writes, [(3,1),(3,0x2345),(11,0),(12,0x8001)] + [(12,i) for i in range(1,13)] + [(11,1)])

    def test_opcode_reference(self):
        asm = """.text
main:
    NOP
    ZAC
    LARK AR2, 7
    ADRK 4
    SBRK 3
    RPTK 2
    LDPK 511
    CALL target
target:
    RET
"""
        words, _ = C25Assembler(asm).assemble()
        self.assertEqual(words, [0x5500, 0xCA00, 0xC207, 0x7E04,
                                 0x7F03, 0xCB02, 0xC9FF, 0xFE80, 9, 0xCE26])


if __name__ == "__main__":
    unittest.main()
