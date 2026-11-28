import tempfile
import unittest
from pathlib import Path
from c25cpp import Preprocessor, PreprocessError


class ExtendedPreprocessorTests(unittest.TestCase):
    def preprocess(self, source):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "main.c"
            path.write_text(source)
            return Preprocessor().preprocess_file(path)

    def test_macro_arguments_and_literals(self):
        out = self.preprocess("""
#define ADD(a,b) ((a)+(b))
#define TWICE(x) ADD(x,x)
#define A 7
int n = TWICE(ADD(A,2));
char *s = "A ADD(1,2)";
""")
        self.assertIn("((((7)+(2)))+(((7)+(2))))", out)
        self.assertIn('"A ADD(1,2)"', out)

    def test_conditional_chain(self):
        out = self.preprocess("""
#define N 4
#if defined(N) && N * 2 == 8 && (1 || 1/0)
yes
#elif 1
bad1
#else
bad2
#endif
#if UNKNOWN
bad3
#elif (8 >> 2) == 2
yes2
#endif
""")
        self.assertEqual(out.strip(), "yes\nyes2")

    def test_guarded_recursive_include(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "guard.h"
            path.write_text('#ifndef GUARD\n#define GUARD\n#include "guard.h"\nint x;\n#endif\n')
            self.assertEqual(Preprocessor().preprocess_file(path).count("int x;"), 1)

    def test_invalid_macro_arity(self):
        with self.assertRaises(PreprocessError):
            self.preprocess("#define F(a,b) a+b\nF(1)\n")
