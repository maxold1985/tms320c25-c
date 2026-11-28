#!/usr/bin/env python3
"""
Tiny C subset compiler for the Texas Instruments TMS320C25.

This is intentionally small and transparent. It accepts a practical 16-bit C
subset and emits readable C25-style assembly that can be adapted to a specific
TI assembler dialect if needed.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import struct
import sys
from pathlib import Path


KEYWORDS = { "int", "return", "if", "else", "while", "for", "do", "break", "continue", "struct", "typedef", "volatile", "const", "void",
            "uint16_t","int16_t", "sizeof", "char", "short", "signed", "unsigned", "long", "enum", "union", "float",}
C25_REGS = {f"AR{i}": i for i in range(8)}
C25_PORTS = {f"PA{digit}": value for value, digit in enumerate("0123456789ABCDEF")}
C25_MMR = {
    "DRR": 0,
    "DXR": 1,
    "TIM": 2,
    "PRD": 3,
    "IMR": 4,
    "GREG": 5,
    "C25_DRR": 0,
    "C25_DXR": 1,
    "C25_TIM": 2,
    "C25_PRD": 3,
    "C25_IMR": 4,
    "C25_GREG": 5,
}
C25_BUILTINS = {
    "c25_lar": ["ar", "value"],
    "c25_sar": ["ar"],
    "c25_larp": ["ar"],
    "c25_mar": ["ar"],
    "c25_mar_inc": ["ar"],
    "c25_mar_dec": ["ar"],
    "c25_io_read": ["port"],
    "c25_io_write": ["port", "value"],
    "c25_mmr_read": ["reg"],
    "c25_mmr_write": ["reg", "value"],
    "read_dspram": ["addr"],
    "write_dspram": ["addr", "value"],
    "render_begin":[],
    "render_word": ["reg"],
    "render_end":[],
}
TOKEN_RE = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<comment>//[^\n]*|/\*.*?\*/)
  | (?P<charlit>'(?:\\.|[^'\\\n])*')
  | (?P<string>"(?:\\.|[^"\\])*")
  | (?P<floatlit>(?:(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)[fF]?)
  | (?P<number>(?:0[xX][0-9a-fA-F]+|\d+)(?:[uU][lL]?|[lL][uU]?)?)
  | (?P<ident>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>\|\||&&|->|==|!=|<=|>=|\+=|-=|\*=|/=|%=|<<|>>|[+\-*/%<>=!;:,.(){}\[\]&|^])
  | (?P<bad>.)
    """,
    re.VERBOSE | re.DOTALL,
)


@dataclasses.dataclass(frozen=True)
class Token:
    kind: str
    value: str
    line: int
    col: int


class CompileError(Exception):
    pass


def tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    line = 1
    col = 1
    for match in TOKEN_RE.finditer(source):
        kind = match.lastgroup or "bad"
        value = match.group()
        if kind in {"space", "comment"}:
            pass
        elif kind == "charlit":
            tokens.append(Token("number", str(decode_char(value)), line, col))
        elif kind == "string":
            tokens.append(Token("string", decode_c_string(value), line, col))
        elif kind == "floatlit":
            tokens.append(Token("floatlit", value, line, col))
        elif kind == "number":
            tokens.append(Token("number", value, line, col))
        elif kind == "ident":
            tokens.append(Token(value if value in KEYWORDS else "ident", value, line, col))
        elif kind == "op":
            tokens.append(Token(value, value, line, col))
        else:
            raise CompileError(f"{line}:{col}: unexpected character {value!r}")
        newlines = value.count("\n")
        if newlines:
            line += newlines
            col = len(value.rsplit("\n", 1)[-1]) + 1
        else:
            col += len(value)
    tokens.append(Token("eof", "", line, col))
    return tokens


def decode_char(value: str) -> int:
    body = value[1:-1]
    escapes = {"\\a": 7, "\\b": 8, "\\f": 12, "\\n": 10, "\\r": 13,
               "\\t": 9, "\\v": 11, "\\\\": 92, "\\'": 39,
               '\\"': 34, "\\?": 63}
    if body in escapes:
        code = escapes[body]
    elif re.fullmatch(r"\\[0-7]{1,3}", body):
        code = int(body[1:], 8)
    elif re.fullmatch(r"\\x[0-9a-fA-F]+", body):
        code = int(body[2:], 16)
    elif len(body) == 1 and body != "\\":
        code = ord(body)
    else:
        raise CompileError(f"unsupported character constant {value}")
    if code > 0xFFFF:
        raise CompileError(f"character constant exceeds target word: {value}")
    return code


def decode_c_string(value: str) -> str:
    result: list[str] = []
    i = 1
    end = len(value) - 1
    escapes = {
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "\\": "\\",
        '"': '"',
        "0": "\0",
    }
    while i < end:
        ch = value[i]
        if ch != "\\":
            result.append(ch)
            i += 1
            continue
        i += 1
        if i >= end:
            raise CompileError("unterminated string escape")
        esc = value[i]
        result.append(escapes.get(esc, esc))
        i += 1
    return "".join(result)


@dataclasses.dataclass
class Program:
    globals: list["Global"]
    functions: list["Function"]
    prototypes: dict[str, list["Param"]] = dataclasses.field(default_factory=dict)
    structs: dict[str, "StructDef"] = dataclasses.field(default_factory=dict)
    typedefs: dict[str, CType] = dataclasses.field(default_factory=dict)
    return_types: dict[str, CType] = dataclasses.field(default_factory=dict)

@dataclasses.dataclass
class CType:
    base: str = "int"
    pointer: int = 0
    is_const: bool = False
    is_volatile: bool = False

    def is_struct(self) -> bool:
        return self.base.startswith(("struct ", "union "))

    def tag(self):
        return self.base.split(" ", 1)[-1]


@dataclasses.dataclass
class StructField:
    name: str
    ctype: CType
    array_size: int = 1



@dataclasses.dataclass
class StructDef:
    name: str
    fields: list[StructField]
    is_union: bool = False

@dataclasses.dataclass
class TypedefDecl:
    name: str
    ctype: CType

@dataclasses.dataclass
class CastExpr:
     ctype:CType
     expr:Expr
@dataclasses.dataclass
class Global:
    name: str
    value: int | list[int]
    size: int
    ctype: CType
    is_array: bool = False


@dataclasses.dataclass
class Param:
    name: str
    ctype: CType


@dataclasses.dataclass
class Function:
    name: str
    params: list[Param]
    body: "Block"


@dataclasses.dataclass
class Block:
    statements: list["Stmt"]


class Stmt:
    pass

@dataclasses.dataclass
class VarDecl(Stmt):
    name: str
    ctype: CType
    init: Expr | None = None

@dataclasses.dataclass
class Decl(Stmt):
    name: str
    init: "Expr | list[Expr] | None"
    ctype: CType = dataclasses.field(default_factory=CType)


@dataclasses.dataclass
class Assign(Stmt):
    target: "Expr"
    expr: "Expr"


@dataclasses.dataclass
class Return(Stmt):
    expr: "Expr"


@dataclasses.dataclass
class If(Stmt):
    cond: "Expr"
    then_branch: Stmt
    else_branch: "Stmt | None"


@dataclasses.dataclass
class While(Stmt):
    cond: "Expr"
    body: Stmt


@dataclasses.dataclass
class For(Stmt):
    init: "Stmt | None"
    cond: "Expr | None"
    post: "Stmt | None"
    body: Stmt


@dataclasses.dataclass
class DoWhile(Stmt):
    body: Stmt
    cond: "Expr"


@dataclasses.dataclass
class Break(Stmt):
    pass


@dataclasses.dataclass
class Continue(Stmt):
    pass


@dataclasses.dataclass
class InlineAsm(Stmt):
    lines: list[str]


@dataclasses.dataclass
class ExprStmt(Stmt):
    expr: "Expr"


class Expr:
    pass


@dataclasses.dataclass
class Num(Expr):
    value: int
    unsigned: bool = False
    wide: bool = False


@dataclasses.dataclass
class FloatLiteral(Expr):
    bits: int


@dataclasses.dataclass
class RawFloatBits(Expr):
    expr: Expr


@dataclasses.dataclass
class StringLiteral(Expr):
    value: str


@dataclasses.dataclass
class Var(Expr):
    name: str


@dataclasses.dataclass
class Unary(Expr):
    op: str
    expr: Expr


@dataclasses.dataclass
class Binary(Expr):
    op: str
    left: Expr
    right: Expr


@dataclasses.dataclass
class Call(Expr):
    name: str
    args: list[Expr]


@dataclasses.dataclass
class Index(Expr):
    name: str
    index: Expr


@dataclasses.dataclass
class Field(Expr):
    base: Expr
    name: str


@dataclasses.dataclass
class AddressOf(Expr):
    expr: Expr


@dataclasses.dataclass
class Deref(Expr):
    expr: Expr


def float_bits(value):
    try:
        return int.from_bytes(struct.pack(">f", value), "big")
    except OverflowError:
        raise CompileError("floating constant outside binary32 range") from None


class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.i = 0
        self.typedefs: dict[str, CType] = {}
        self.structs: dict[str, StructDef] = {}
        self.enum_tags = set()
        self.enumerators = {}

    def current(self) -> Token:
        if self.i >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[self.i]

    def match(self, *kinds: str) -> Token | None:
        if self.current().kind in kinds:
            tok = self.current()
            self.i += 1
            return tok
        return None

    def expect(self, kind: str) -> Token:
        tok = self.match(kind)
        if tok is None:
            cur = self.current()
            raise CompileError(f"{cur.line}:{cur.col}: expected {kind}, got {cur.value or cur.kind}")
        return tok
    def var_decl(self):
        ctype = self.type_spec()
        name = self.expect("ident").value

        init = None
        if self.match("="):
            init = self.expr()

        self.expect(";")
        return VarDecl(name, ctype, init)
    
    def typedef_decl(self):
        self.expect("typedef")

        if self.current().kind == "struct":
            self.expect("struct")

            struct_name = None
            if self.current().kind == "ident":
                struct_name = self.expect("ident").value

            self.expect("{")

            fields: list[Field] = []

            while not self.match("}"):
                field_type = self.type_spec()
                field_name = self.expect("ident").value

                array_size = None

                if self.match("["):
                    size_tok = self.expect("number")
                    array_size = int(size_tok.value)
                    self.expect("]")

                self.expect(";")

                fields.append(Field(
                    name=field_name,
                    ctype=field_type,
                    array_size=array_size
                ))

            typedef_name = self.expect("ident").value
            self.expect(";")

            final_name = struct_name or typedef_name

            self.structs[final_name] = StructDef(final_name, fields)
            self.typedefs[typedef_name] = CType(final_name)

            return

        base_type = self.type_spec()
        alias = self.expect("ident").value
        self.expect(";")

        self.typedefs[alias] = base_type

    def is_const_init(self, expr: Expr) -> bool:
        if isinstance(expr, (Num, FloatLiteral)):
            return True

        if isinstance(expr, Unary) and expr.op in {"+", "-"}:
            return self.is_const_init(expr.expr)
        if isinstance(expr, CastExpr):
            return self.is_const_init(expr.expr)

        raise CompileError("global initializer must be constant")
    def float_initializer(self, expr):
        if isinstance(expr, FloatLiteral):
            return expr.bits
        if isinstance(expr, Unary) and expr.op in {"+", "-"}:
            return self.float_initializer(expr.expr) ^ (0x80000000 if expr.op == "-" else 0)
        return float_bits(self.eval_const(expr))

    def eval_const(self, expr: Expr) -> int:
        if isinstance(expr, Num):
            return expr.value

        if isinstance(expr, Unary) and expr.op in {"+", "-"}:
            value = self.eval_const(expr.expr)
            return -value if expr.op == "-" else value
        if isinstance(expr, CastExpr):
            return self.eval_const(expr.expr)

        raise CompileError("global initializer must be constant")
    def sizeof_type(self, ctype):
        if ctype.pointer:
            return 1

        if ctype.base in ("long", "ulong", "float"):
            return 2
        if ctype.base in ("int", "uint16_t", "int16_t", "char", "short"):
            return 1

        struct_name = ctype.tag()
        if struct_name in self.structs:
            size = 0

            for field in self.structs[struct_name].fields:
                size += self.sizeof_type(field.ctype) * field.array_size

            if self.structs[struct_name].is_union:
                return max(self.sizeof_type(f.ctype) * f.array_size for f in self.structs[struct_name].fields)
            return size
        cur = self.current()
        raise CompileError(f"{cur.line}:{cur.col}: unsupported void declaration")
    
    def parse(self) -> Program:
        globals_: list[Global] = []
        funcs: list[Function] = []
        prototypes: dict[str, list[Param]] = {}
        return_types: dict[str, CType] = {}
        #structs: dict[str, StructDef] = {}

        while self.current().kind != "eof":

            if self.match("typedef"):
                name, ctype = self.typedef_definition_after_keyword()
                self.typedefs[name] = ctype
                continue
            
            if self.current().kind == "enum" and (self.tokens[self.i + 1].kind == "{" or self.tokens[self.i + 2].kind == "{"):
                self.enum_definition()
                continue
            if self.current().kind in {"struct", "union"} and self.tokens[self.i + 2].kind == "{":
                struct_def = self.struct_definition()
                self.structs[struct_def.name] = struct_def
                continue

            ctype = self.type_spec()
            intty = ctype.base
            name = self.expect("ident").value
            #se e const e int16 ponteiro 
            #if ctype.is_const:
            #    self.i +=1
            #    if self.tokens[self.i].kind == "uint16_t":
            #        if self.match("*"):
            #            self.pointer += 1 
            #            if self.expect("ident").value:

            #funcoes com parametros separado por virgula
                    
            if self.match("("):
                params = self.param_list()
                return_types[name] = ctype
                
                if self.match(";"):
                    prototypes[name] = params
                else:
                    funcs.append(Function(name, params, self.block()))
                continue
            else:
              
                size = 1
                is_array = False
                if self.match("["):
                    is_array = True
                    size = self.array_bound()

                value: int | list[int] = 0

                if self.match("="):
                    if self.current().kind == "{":
                        value = self.initializer_list(ctype if ctype.base == "float" and not ctype.pointer else None)
                    elif is_array and self.current().kind == "string":
                        value = self.string_initializer(ctype, size)
                    else:
                        init_expr = self.expr()
                        if not self.is_const_init(init_expr):
                            cur = self.current()
                            raise CompileError(f"{cur.line}:{cur.col}: global initializer must be constant")
                        value = self.float_initializer(init_expr) if ctype.base == "float" and not ctype.pointer else self.eval_const(init_expr)

                self.expect(";")
                if is_array:
                    if size == 0:
                        if not isinstance(value, list) or not value:
                            raise CompileError("array with inferred bound needs a nonempty initializer")
                        size = len(value)
                    if isinstance(value, list) and len(value) > size:
                        raise CompileError("too many array initializers")
                globals_.append(Global(name, value, size, ctype, is_array))


        return Program(globals_, funcs, prototypes, self.structs, dict(self.typedefs), return_types)
        
    def array_bound(self):
        if self.match("]"):
            return 0
        value = self.eval_const(self.expr())
        if value <= 0:
            raise CompileError("array size must be positive")
        self.expect("]")
        return value

    def string_initializer(self, ctype, size):
        if ctype.pointer or ctype.base not in {"char", "uint16_t"}:
            raise CompileError("string initializer requires a character array")
        text = self.string_literal().value
        values = [ord(c) for c in text]
        if any(v > 65535 for v in values):
            raise CompileError("character exceeds target word")
        if not size or len(values) < size:
            values.append(0)
        if size and len(values) > size:
            raise CompileError("string initializer exceeds array")
        return values

    def string_literal(self):
        text = self.expect("string").value
        while tok := self.match("string"):
            text += tok.value
        return StringLiteral(text)

    def initializer_list(self, float_type=None) -> list[int]:
        values: list[int] = []

        self.expect("{")

        while not self.match("}"):
            if self.current().kind == "{":
                values.extend(self.initializer_list(float_type))
            else:
                expr = self.expr()
                values.append(self.float_initializer(expr) if float_type else self.eval_const(expr))

            self.match(",")

        return values
    
   
    
    def enum_definition(self):
        self.expect("enum")
        if self.current().kind == "ident":
            tag = self.expect("ident").value
            if tag in self.enum_tags:
                raise CompileError(f"duplicate enum tag {tag}")
            self.enum_tags.add(tag)
        self.expect("{")
        value = 0
        while not self.match("}"):
            name = self.expect("ident").value
            if name in self.enumerators:
                raise CompileError(f"duplicate enumerator {name}")
            if self.match("="):
                value = self.eval_const(self.expr())
            if not -32768 <= value <= 32767:
                raise CompileError("enumerator outside signed 16-bit range")
            self.enumerators[name] = value
            value += 1
            if self.match("}"):
                break
            self.expect(",")
        self.expect(";")

    def typedef_definition_after_keyword(self):
        # typedef struct { ... } Nome;
        if self.current().kind == "struct" and self.tokens[self.i + 1].kind == "{":
            self.expect("struct")
            self.expect("{")
            fields = self.parse_struct_fields_until_close_brace()

            alias = self.expect("ident").value
            self.expect(";")

            struct_def = StructDef(alias, fields)
            self.structs[alias] = struct_def

            return alias, CType("struct " + alias, 0)

        # typedef int uint16_t;
        # typedef struct Vec3 Vec3;
        # typedef uint16_t word;
        ctype = self.type_spec()
        name = self.expect("ident").value
        self.expect(";")

        return name, ctype
    
    def struct_definition(self) -> StructDef:
        is_union = bool(self.match("union"))
        if not is_union:
            self.expect("struct")

        name = None
        if self.current().kind == "ident":
            name = self.expect("ident").value
        self.expect("{")

        fields: list[StructField] = []

        while not self.match("}"):
            field_type = self.type_spec()
            field_name = self.expect("ident").value
            array_size = None

            if self.match("["):
                size_tok = self.expect("number")
                array_size = int(size_tok.value)
                self.expect("]")
                #cur = self.current()
                #raise CompileError(f"{cur.line}:{cur.col}: struct array fields are not supported")

            self.expect(";")

            # C25: cada campo aceito aqui ocupa 1 word.
            # Aceita:
            #   int x;
            #   int *p;
            #   struct Node *next;
            #
            # Bloqueia:
            #   struct Vec3 v;      // struct dentro de struct ainda não
            #   struct Node **pp;   // ponteiro duplo ainda não
            if field_type.is_struct() and field_type.pointer == 0:
                if field_type.tag() not in self.structs:
                    raise CompileError("nested struct must be defined before use")
                if array_size and array_size > 1:
                    raise CompileError("arrays of nested structs are not supported")

            if field_type.pointer > 1:
                cur = self.current()
                raise CompileError(f"{cur.line}:{cur.col}: pointer-to-pointer fields are not supported")

            if is_union and ((array_size or 1) != 1 or (field_type.is_struct() and not field_type.pointer)):
                raise CompileError("only scalar union members are supported")
            if not is_union and field_type.base.startswith("union ") and not field_type.pointer:
                raise CompileError("nested union values are not yet supported")
            fields.append(StructField(field_name, field_type, array_size or 1))

        self.expect(";")
        if name is None:
            name = "<anonymous>"
        if not fields:
            raise CompileError("empty aggregate")
        return StructDef(name, fields, is_union)

    def parse_struct_fields_until_close_brace(self) -> list[StructField]:
        fields: list[StructField] = []

        while not self.match("}"):
            field_type = self.type_spec()

            while True:
                field_name = self.expect("ident").value
                array_size = 1

                if self.match("["):
                    size_tok = self.expect("number")
                    array_size = int(size_tok.value.rstrip("uU"), 0)
                    if array_size <= 0:
                        raise CompileError(
                            f"{size_tok.line}:{size_tok.col}: array size must be positive"
                        )
                    self.expect("]")

                fields.append(StructField(field_name, field_type, array_size))

                if not self.match(","):
                    break

            self.expect(";")

        return fields
    
    def is_type_start(self) -> bool:
        tok = self.current()

        return (
            tok.kind in {
                "const",
                "volatile",
                "int",
                "char",
                "short",
                "signed",
                "unsigned",
                "long",
                "float",
                "enum",
                "union",
                "uint16_t",
                "int16_t",
                "void",
                "struct",
            }
            or tok.value in {
                "const",
                "volatile",
                "int",
                "char",
                "short",
                "signed",
                "unsigned",
                "long",
                "float",
                "enum",
                "union",
                "uint16_t",
                "int16_t",
                "void",
                "struct",
            }
            or (tok.kind == "ident" and tok.value in self.typedefs)
        )
    
    def type_spec(self) -> CType:
        pointer = 0
        is_const = False
        is_volatile = False

        while self.current().kind in ("const", "volatile"):
            if self.match("const"):
                is_const = True
                continue
            if self.match("volatile"):
                is_volatile = True
                continue
        #self.i += 1    
        tok = self.current()
        if tok.kind == "unsigned":
            self.i += 1
            if self.match("long"):
                self.match("int")
                base = "ulong"
            else:
                if self.match("short"):
                    self.match("int")
                elif not self.match("char"):
                    self.match("int")
                base = "uint16_t"
        elif tok.kind == "signed":
            self.i += 1
            if self.match("long"):
                self.match("int")
                base = "long"
            elif self.match("char"):
                base = "char"
            elif self.match("short"):
                self.match("int")
                base = "short"
            else:
                self.match("int")
                base = "int"
        elif tok.kind == "float":
            self.i += 1
            base = "float"
        elif tok.kind == "long":
            self.i += 1
            self.match("int")
            base = "long"
        elif tok.kind == "char":
            self.i += 1
            base = "char"
        elif tok.kind == "short":
            self.i += 1
            self.match("int")
            base = "short"
        elif tok.kind == "int":
            self.i += 1
            base = "int"
        elif tok.kind == "uint16_t":
            self.i += 1
            base = "uint16_t"

        elif tok.kind == "int16_t":
            self.i += 1
            base = "int16_t"
        elif tok.kind == "void":
            self.i += 1
            base = "void"
     
        elif tok.kind == "enum":
            self.i += 1
            tag = self.expect("ident").value
            if tag not in self.enum_tags:
                raise CompileError(f"unknown enum {tag}")
            base = "int"
        elif tok.kind in {"struct", "union"}:
            self.i += 1
            name = self.expect("ident").value
            base = tok.kind + " " + name
                

        elif tok.kind == "ident" and tok.value in self.typedefs:
            alias = tok.value
            self.i += 1
            aliased = self.typedefs[alias]

            base = aliased.base
            pointer = aliased.pointer
            is_const = is_const or aliased.is_const
            is_volatile = is_volatile or aliased.is_volatile

        else:
            raise CompileError(f"{tok.line}:{tok.col}: expected type")
        
        while self.match("*"):
            pointer += 1

        return CType(
            base=base,
            pointer=pointer,
            is_const=is_const,
            is_volatile=is_volatile,
        )
    
    def function_tail(self, name: str) -> Function:
        return Function(name, self.param_list(), self.block())

    def param_list(self):
        params = []

        if self.match(")"):
            return params

        if self.current().kind == "void" and self.tokens[self.i + 1].kind == ")":
            self.i += 2
            return params

        while True:
            ctype = self.type_spec()
            pname = self.expect("ident").value

            params.append(Param(pname, ctype))

            if self.match(")"):
                break

            self.expect(",")

        return params

    def block(self) -> Block:
        self.expect("{")
        statements: list[Stmt] = []
        while not self.match("}"):
            statements.append(self.statement())
        return Block(statements)

    def statement(self) -> Stmt:
        if self.is_inline_asm_start():
            return self.inline_asm_statement()
        if self.current().kind == "{":
            return self.block()
        if self.is_type_start():
            ctype = self.type_spec()
            name = self.expect("ident").value
            if self.match("["):
                size = self.array_bound()
                init = None
                if self.match("="):
                    if self.current().kind == "string":
                        init = [Num(v) for v in self.string_initializer(ctype, size)]
                    else:
                        self.expect("{")
                        init = []
                        while not self.match("}"):
                            init.append(self.expr())
                            if self.match("}"):
                                break
                            self.expect(",")
                if size == 0:
                    if not init:
                        raise CompileError("array with inferred bound needs initializer")
                    size = len(init)
                if init is not None and len(init) > size:
                    raise CompileError("too many local array initializers")
                self.expect(";")
                return Decl(f"{name}[{size}]", init, ctype)
            init = self.expr() if self.match("=") else None
            self.expect(";")
            return Decl(name, init, ctype)
        if self.match("return"):
            expr = self.expr()
            self.expect(";")
            return Return(expr)
        if self.match("if"):
            self.expect("(")
            cond = self.expr()
            self.expect(")")
            then_branch = self.statement()
            else_branch = self.statement() if self.match("else") else None
            return If(cond, then_branch, else_branch)
        if self.match("while"):
            self.expect("(")
            cond = self.expr()
            self.expect(")")
            return While(cond, self.statement())
        if self.match("do"):
            body = self.statement()
            self.expect("while")
            self.expect("(")
            cond = self.expr()
            self.expect(")")
            self.expect(";")
            return DoWhile(body, cond)
        if self.match("for"):
            self.expect("(")
            init = None if self.match(";") else self.simple_statement(expect_semicolon=True)
            cond = None if self.match(";") else self.expr()
            if cond is not None:
                self.expect(";")
            post = None if self.match(")") else self.simple_statement(expect_semicolon=False)
            self.expect(")")
            return For(init, cond, post, self.statement())
        if self.match("break"):
            self.expect(";")
            return Break()
        if self.match("continue"):
            self.expect(";")
            return Continue()
        simple = self.simple_statement(expect_semicolon=True)
        return simple

    def is_inline_asm_start(self) -> bool:
        tok = self.current()
        return tok.kind == "ident" and tok.value in {"asm", "__asm", "__asm__"}

    def inline_asm_statement(self) -> InlineAsm:
        self.i += 1
        self.match("volatile")
        self.expect("(")
        parts: list[str] = []
        parts.append(self.expect("string").value)
        while self.current().kind == "string":
            parts.append(self.expect("string").value)
        self.expect(")")
        self.expect(";")
        lines: list[str] = []
        for part in parts:
            lines.extend(part.splitlines())
        return InlineAsm(lines)
        
    def simple_statement(self, expect_semicolon: bool) -> Stmt:
        mark = self.i
        target = self.unary()
        if self.current().kind in {"=", "+=", "-=", "*=", "/=", "%="} and isinstance(target, (Var, Index, Field, Deref)):
            op = self.expect(self.current().kind).kind
            expr = self.expr()
            if expect_semicolon:
                self.expect(";")
            if op != "=":
                expr = Binary(op[0], target, expr)
            return Assign(target, expr)
        self.i = mark
        expr = self.expr()
        if expect_semicolon:
            self.expect(";")
        return ExprStmt(expr)

    def expr(self) -> Expr:
        return self.logical_or()

    def logical_or(self) -> Expr:
        node = self.logical_and()
        while tok := self.match("||"):
            node = Binary(tok.kind, node, self.logical_and())
        return node

    def logical_and(self) -> Expr:
        node = self.bit_or()
        while tok := self.match("&&"):
            node = Binary(tok.kind, node, self.bit_or())
        return node

    def bit_or(self) -> Expr:
        node = self.bit_xor()
        while tok := self.match("|"):
            node = self.fold_binary(tok.kind, node, self.bit_xor())
        return node

    def bit_xor(self) -> Expr:
        node = self.bit_and()
        while tok := self.match("^"):
            node = self.fold_binary(tok.kind, node, self.bit_and())
        return node

    def bit_and(self) -> Expr:
        node = self.equality()
        while tok := self.match("&"):
            node = self.fold_binary(tok.kind, node, self.equality())
        return node

    def equality(self) -> Expr:
        node = self.relation()
        while tok := self.match("==", "!="):
            node = Binary(tok.kind, node, self.relation())
        return node

    def relation(self) -> Expr:
        node = self.shift()
        while tok := self.match("<", "<=", ">", ">="):
            node = Binary(tok.kind, node, self.shift())
        return node

    def shift(self) -> Expr:
        node = self.add()
        while tok := self.match("<<", ">>"):
            node = self.fold_binary(tok.kind, node, self.add())
        return node

    def add(self) -> Expr:
        node = self.mul()
        while tok := self.match("+", "-"):
            node = self.fold_binary(tok.kind, node, self.mul())
        return node

    def mul(self) -> Expr:
        node = self.unary()
        while tok := self.match("*", "/", "%"):
            node = self.fold_binary(tok.kind, node, self.unary())
        return node

    def fold_binary(self, op: str, left: Expr, right: Expr) -> Expr:
        if isinstance(left, Num) and isinstance(right, Num):
            if left.wide or right.wide:
                return Binary(op, left, right)
            unsigned = left.unsigned if op in {"<<", ">>"} else left.unsigned or right.unsigned
            a, b = left.value, right.value
            if unsigned:
                a, b = a & 65535, b & 65535
            if op in {"/", "%"} and b:
                q = abs(a) // abs(b)
                if (a < 0) != (b < 0):
                    q = -q
                value = q if op == "/" else a - q * b
            elif op in {"+", "-", "*", "&", "|", "^", "<<", ">>"}:
                if op in {"<<", ">>"} and not 0 <= b < 16:
                    return Binary(op, left, right)
                value = {"+": lambda: a+b, "-": lambda: a-b, "*": lambda: a*b,
                         "&": lambda: a&b, "|": lambda: a|b, "^": lambda: a^b,
                         "<<": lambda: a<<b, ">>": lambda: a>>b}[op]()
            else:
                return Binary(op, left, right)
            return Num(value & 65535 if unsigned else value, unsigned)
        return Binary(op, left, right)

    def unary(self) -> Expr:
        if self.match("sizeof"):
            self.expect("(")

            ctype = self.type_spec()

            self.expect(")")

            return Num(self.sizeof_type(ctype))
        
        if tok := self.match("+", "-", "!"):
            return Unary(tok.kind, self.unary())

        if self.match("&"):
            return AddressOf(self.unary())

        if self.match("*"):
            return Deref(self.unary())

        if self.match("("):
            save = self.i

            if self.is_type_start():
                try:
                    ctype = self.type_spec()
                    self.expect(")")
                    expr = self.unary()
                    return CastExpr(ctype, expr)
                except CompileError:
                    self.i = save

            expr = self.expr()
            self.expect(")")
            return expr

        return self.primary()

    def primary(self) -> Expr:
        if self.current().kind == "string":
            return self.string_literal()
        if tok := self.match("floatlit"):
            return FloatLiteral(float_bits(float(tok.value.rstrip("fF"))))
        if tok := self.match("number"):
            raw = tok.value.rstrip("uUlL")
            suffix = tok.value[len(raw):].lower()
            value = int(raw, 0)
            wide = "l" in suffix or value > 65535
            unsigned = "u" in suffix or (raw.lower().startswith("0x") and (value > 0x7fffffff if wide else value > 32767))
            if value > 0xffffffff or (wide and not unsigned and value > 0x7fffffff):
                raise CompileError("integer constant exceeds supported 32-bit type")
            return Num(value, unsigned, wide)

        if tok := self.match("ident"):
            if self.match("("):
                args: list[Expr] = []
                if not self.match(")"):
                    while True:
                        args.append(self.expr())
                        if self.match(")"):
                            break
                        self.expect(",")
                return Call(tok.value, args)

            if tok.value in self.enumerators:
                return Num(self.enumerators[tok.value])
            node: Expr = Var(tok.value)

            while True:
                if self.match("["):
                    index = self.expr()
                    self.expect("]")
                    node = Index(self.expr_name(node), index)
                    continue

                if self.match("."):
                    node = Field(node, self.expect("ident").value)
                    continue

                if self.match("->"):
                    node = Field(Deref(node), self.expect("ident").value)
                    continue

                break

            return node

        if self.match("("):
            save = self.i
            node = self.expr()
            self.expect(")")
            return node

        cur = self.current()
        raise CompileError(f"{cur.line}:{cur.col}: expected expression")

    def expr_name(self, expr: Expr) -> str:
        if isinstance(expr, Var):
            return expr.name
        cur = self.current()
        raise CompileError(f"{cur.line}:{cur.col}: array indexing is supported only on named arrays")

    def const_index(self, expr: Expr) -> int:
        if not isinstance(expr, Num):
            cur = self.current()
            raise CompileError(f"{cur.line}:{cur.col}: dynamic array index is not supported by this backend")
        return expr.value


class CodeGen:
    def __init__(self, stack_frames: bool = False, stack_words: int = 256, optimize: bool = False):
        self.optimize = optimize
        self.allocation_report = {}
        self.ssa_report = {}
        if not 256 <= stack_words <= 32767:
            raise CompileError('software stack must contain 256..32767 words')
        self.stack_frames = stack_frames
        self.stack_words = stack_words
        self.lines: list[str] = []
        self.label_id = 0
        self.temp_id = 0
        self.globals: set[str] = set()
        self.global_types: dict[str, CType] = {}
        self.global_sizes: dict[str, int] = {}
        self.structs: dict[str, StructDef] = {}
        self.locals: dict[str, str] = {}
        self.local_types: dict[str, CType] = {}
        self.local_arrays: dict[str, int] = {}
        self.pointer_aliases: dict[str, str] = {}
        self.data_symbols: set[str] = set()
        self.function_params: dict[str, list[str]] = {}
        self.loop_stack: list[tuple[str, str]] = []
        self.defined_functions = set()
        self.frames = {}
        self.frame_calls = []
        self.string_pool = {}

    def label(self, prefix: str) -> str:
        self.label_id += 1
        return f"{prefix}_{self.label_id}"

    def temp(self) -> str:
        self.temp_id += 1
        name = f"__tmp_{self.temp_id}"
        self.data_symbols.add(name)
        return name

    def emit(self, line: str = "") -> None:
        self.lines.append(line)

    def compile(self, program: Program) -> str:


        self.globals = {g.name for g in program.globals}
        self.global_types = {g.name: g.ctype for g in program.globals}
        self.global_sizes = {g.name: g.size for g in program.globals}
        self.global_arrays = {g.name for g in program.globals if g.is_array or g.size > 1}
        self.structs = program.structs
        self.return_types = program.return_types
        self.param_types = {**program.prototypes, **{f.name: f.params for f in program.functions}}
        if not self.stack_frames:
            if any(self.wide_type(t) for t in self.return_types.values()):
                raise CompileError("32-bit returns require --stack-frames")
            if any(self.wide_type(p.ctype) for ps in self.param_types.values() for p in ps):
                raise CompileError("32-bit parameters require --stack-frames")
        for st in program.structs.values():
            if any(f.ctype.base == "float" and not f.ctype.pointer for f in st.fields):
                raise CompileError("float aggregate members are not yet supported")
            if any(self.wide_type(f.ctype) and f.array_size > 1 for f in st.fields):
                raise CompileError("arrays of wide struct members are not yet supported")
        for g in program.globals:
            if g.ctype.is_struct() and not g.ctype.pointer and g.name in self.global_arrays:
                raise CompileError("arrays of aggregate values are not yet supported")
        self.defined_functions = {fn.name for fn in program.functions}
        if self.stack_frames and 'main' not in self.defined_functions:
            raise CompileError('stack frames require a single translation unit with main')
        self.function_params = {
        **C25_BUILTINS,
        **{name: [slot for p in params for slot in
                  ([p.name, p.name + "__hi"] if self.wide_type(p.ctype) else [p.name])]
           for name, params in self.param_types.items()},
        }
        self.emit("; generated by c25cc.py")
        self.emit("; subset: 16-bit int, structs flattened to fields, limited static pointers, C25 AR intrinsics")
        self.emit("")
        self.emit(".text")
        for fn in program.functions:
            self.function(fn)
        self.emit("")
        if self.stack_frames:
            self.expand_dynamic_frames()
        else:
            self.expand_frame_calls()
        self.emit(".data")
        for g in program.globals:
            values = g.value if isinstance(g.value, list) else [g.value]

            if self.wide_type(g.ctype):
                if g.name in self.global_arrays:
                    for i in range(g.size):
                        v = values[i] if i < len(values) else 0
                        self.emit(f"{g.name}_{2*i}: .word {self.word(v)}")
                        self.emit(f"{g.name}_{2*i+1}: .word {self.word(v >> 16)}")
                else:
                    v = values[0]
                    self.emit(f"{g.name}: .word {self.word(v)}")
                    self.emit(f"{g.name}__hi: .word {self.word(v >> 16)}")
            elif g.ctype.is_struct() and g.ctype.pointer == 0:
                slots = self.aggregate_slots(g.ctype)
                pos = 0
                for field, words in slots:
                    v = values[pos] if pos < len(values) else 0
                    pos += 1
                    self.emit(f"{g.name}_{field}: .word {self.word(v)}")
                    if words == 2:
                        self.emit(f"{g.name}_{field}__hi: .word {self.word(v >> 16)}")

            elif g.name not in self.global_arrays:
                v = values[0] if values else 0
                self.emit(f"{g.name}: .word {self.word(v)}")

            else:
                for i in range(g.size):
                    v = values[i] if i < len(values) else 0
                    self.emit(f"{g.name}_{i}: .word {self.word(v)}")
        for text, name in self.string_pool.items():
            for i, value in enumerate([ord(c) for c in text] + [0]):
                self.emit(f"{name}_{i}: .word {self.word(value)}")
        ordered = sorted(self.data_symbols, key=lambda n: tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"(\d+)", n)))
        for sym in ordered:
            if sym.endswith("__hi") and sym[:-4] in self.data_symbols:
                continue
            self.emit(f"{sym}: .word 0")
            if sym + "__hi" in self.data_symbols:
                self.emit(f"{sym}__hi: .word 0")
        return "\n".join(self.lines) + "\n"

    def expand_dynamic_frames(self):
        """Experimental single-module ABI: AR1=SP, AR2=FP, AR3=address scratch."""
        scratch = "__abi_frame_addr"
        self.data_symbols.update({scratch, "__abi_stack_base", "__abi_return_value", "__abi_return_hi"})
        layouts = {}
        frame_sizes = {}
        registers = {}
        bodies = {}
        if self.optimize:
            from c25alloc import TEMP, allocate, allocation_report
            from c25ssa import propagate
            from c25opt import optimize_temporaries
            current = None
            for line in self.lines:
                if line.startswith('.global '):
                    current = line.split()[1]
                    bodies[current] = []
                if current is not None:
                    bodies[current].append(line)
        for name, frame in self.frames.items():
            params = [f"{name}_{p}" for p in self.function_params[name]]
            rest = sorted(set(frame) - set(params),
                          key=lambda n: tuple((0, int(p)) if p.isdigit() else (1, p)
                                              for p in re.split(r"(\d+)", n)))
            slots = params + [slot for slot in rest if not (slot.endswith("__hi") and slot[:-4] in rest)]
            for slot in list(slots):
                high = slot + "__hi"
                if high in rest and high not in slots:
                    slots.insert(slots.index(slot) + 1, high)
            if self.optimize:
                candidates = {slot for slot in slots if TEMP.fullmatch(slot)}
                original = bodies[name]
                bodies[name], ssa = propagate(original, candidates, self.frame_calls)
                self.ssa_report[name] = ssa
                bodies[name], active, opt_stats = optimize_temporaries(bodies[name], candidates, self.frame_calls)
                unused = candidates - active
                candidates = active
                assigned, spills, pinned = allocate(bodies[name], candidates, self.frame_calls)
                fixed = [slot for slot in slots if slot not in assigned and slot not in spills and slot not in unused]
                layout = {slot: i for i, slot in enumerate(fixed)}
                layout.update({slot: len(fixed) + color for slot, color in spills.items()})
                size = len(fixed) + max(spills.values(), default=-1) + 1
                registers[name] = assigned
                self.allocation_report[name] = {"original_frame_words": len(slots), "allocated_frame_words": size,
                                                **allocation_report(bodies[name], candidates, self.frame_calls, assigned, spills, pinned),
                                                **opt_stats}
                if assigned:
                    self.data_symbols.add("__abi_reg_word")
            else:
                layout = {slot: i for i, slot in enumerate(slots)}
                size = len(slots)
                registers[name] = {}
            if size + (0 if name == "main" else 2) > 256:
                raise CompileError(f"frame for {name} exceeds software stack")
            layouts[name] = layout
            frame_sizes[name] = size
            self.data_symbols.difference_update(slots)

        def address(offset):
            return [f"    SAR AR2, {scratch}", f"    LAR AR3, {scratch}",
                    "    MAR *,AR3"] + ([f"    ADRK {offset}"] if offset else [])

        def rewrite(line, layout, regs):
            parts = re.split(r"[\s,]+", line.strip())
            if not parts or parts[0] not in {"LAC", "LACL", "LALK", "SACL", "SACH",
                                               "ADD", "SUB", "AND", "OR", "XOR",
                                               "MPY", "MPYU", "LT", "LAR", "SAR", "ZALS", "SUBS", "ADDS", "IN", "OUT"}:
                return [line]
            op = parts[0]
            index = 2 if op in {"LAR", "SAR"} else 1
            if len(parts) > index and parts[index] in regs:
                from c25alloc import WRITES
                reg = regs[parts[index]]
                parts[index] = "__abi_reg_word"
                instr = "    " + parts[0] + " " + ", ".join(parts[1:])
                if op in WRITES:
                    return [instr, f"    LAR {reg}, __abi_reg_word"]
                return [f"    SAR {reg}, __abi_reg_word", instr]
            if len(parts) <= index or parts[index] not in layout:
                # Ordinary pointer accesses in the original lowering use AR0.
                if len(parts) > 1 and parts[1] == "*":
                    return ["    MAR *,AR0", line]
                return [line]
            code = address(layout[parts[index]])
            if op == "LALK":
                return code + [f"    SAR AR3, {scratch}", f"    LACL {scratch}"]
            parts[index] = "*"
            return code + ["    " + parts[0] + " " + ", ".join(parts[1:])]

        result = []
        current = None
        line_index = 0
        for line in self.lines:
            if line.startswith(".global "):
                current = line.split()[1]
                line_index = 0
            if self.optimize and current in bodies:
                line = bodies[current][line_index]
                line_index += 1
            layout = layouts.get(current, {})
            regs = registers.get(current, {})
            size = frame_sizes.get(current, 0)
            if line == "; __abi_enter":
                nargs = len(self.function_params[current])
                if current == "main":
                    if nargs:
                        raise CompileError("stack ABI requires main(void)")
                    result.extend(["    LALK __abi_stack_0", f"    SACL {scratch}",
                                   "    SACL __abi_stack_base",
                                   f"    LAR AR1, {scratch}", f"    LAR AR2, {scratch}",
                                   "    SSXM", "    ROVM"])
                else:
                    result.extend([f"    SAR AR1, {scratch}", f"    LAR AR3, {scratch}",
                                   "    MAR *,AR3"] + ["    MAR *-"] * nargs +
                                  [f"    SAR AR3, {scratch}", f"    LAR AR2, {scratch}"])
                result.extend(["    MAR *,AR1"] + ([f"    ADRK {size - nargs}"] if size != nargs and size - nargs < 256 else ["    MAR *+"] * (size - nargs)))
                if current != "main":
                    result.extend(["    POP", "    MAR *,AR1", "    SACL *+"])
                continue
            match = re.fullmatch(r"; __abi_call_(\d+)", line)
            if match:
                caller, callee, params, args = self.frame_calls[int(match.group(1))]
                needed = frame_sizes[callee] + 2
                result.extend([f"    SAR AR1, {scratch}", f"    ZALS {scratch}",
                               "    SUBS __abi_stack_base", "    BLZ __abi_stack_overflow",
                               f"    SBLK {self.stack_words - needed}", "    BGZ __abi_stack_overflow",
                               f"    SAR AR2, {scratch}", f"    LACL {scratch}",
                               "    MAR *,AR1", "    SACL *+"])
                for slot in args:
                    result.extend(rewrite(f"    LACL {slot}", layouts[caller], registers[caller]))
                    result.extend(["    MAR *,AR1", "    SACL *+"])
                result.append(f"    CALL {callee}")
                continue
            if line.strip() == "RET" and current:
                wide_return = self.wide_type(self.return_types.get(current, CType()))
                if current != "main":
                    result.append("    SACL __abi_return_value")
                    if wide_return:
                        result.append("    SACH __abi_return_hi")
                    result.extend(address(size))
                    result.extend(["    LAC *", "    PUSH"])
                result.extend([f"    SAR AR2, {scratch}", f"    LAR AR1, {scratch}"])
                if current != "main":
                    result.extend(["    MAR *,AR1", "    MAR *-", "    LAR AR2, *"])
                    if wide_return:
                        result.extend(["    LAC __abi_return_hi, 15", "    SFL", "    OR __abi_return_value"])
                    else:
                        result.append("    LACL __abi_return_value")
                result.append("    RET")
                continue
            result.extend(rewrite(line, layout, regs))
        result.extend(["__abi_stack_overflow:", "    DINT", "    B __abi_stack_overflow"])
        self.lines = result

    def expand_frame_calls(self):
        result = []
        for line in self.lines:
            match = re.fullmatch(r"; __abi_call_(\d+)", line)
            if not match:
                result.append(line)
                continue
            caller, callee, params, args = self.frame_calls[int(match.group(1))]
            frame = self.frames[caller]
            # Save the previous frame pointer and establish a caller-save frame.
            self.data_symbols.update({"__abi_fp_save", "__abi_sp_save"})
            result.extend(["    SAR AR2, __abi_fp_save", "    LACL __abi_fp_save",
                           "    MAR *,AR1", "    SACL *+",
                           "    SAR AR1, __abi_sp_save", "    LAR AR2, __abi_sp_save"])
            for offset, slot in enumerate(frame):
                result.append(f"    ; frame word {offset}: {slot}")
                result.extend([f"    LACL {slot}", "    MAR *,AR1", "    SACL *+"])
            for slot in args:
                result.extend([f"    LACL {slot}", "    MAR *,AR1", "    SACL *+"])
            self.data_symbols.add("__abi_result")
            result.extend([f"    CALL {callee}", "    SACL __abi_result"])
            for offset, slot in reversed(list(enumerate(frame))):
                # Address the saved word relative to the current frame base.
                # AR1 still tracks the top of the saved context.
                self.data_symbols.update({"__abi_frame_base", "__abi_frame_addr"})
                result.extend(["    SAR AR2, __abi_frame_base",
                               "    LACL __abi_frame_base", f"    ADLK {offset}",
                               "    SACL __abi_frame_addr", "    LAR AR0, __abi_frame_addr",
                               "    MAR *,AR0", "    LAC *", f"    SACL {slot}",
                               "    MAR *,AR1", "    MAR *-"])
            result.extend(["    MAR *,AR1", "    MAR *-", "    LAC *",
                           "    SACL __abi_fp_save", "    LAR AR2, __abi_fp_save",
                           "    LACL __abi_result"])
        self.lines = result

    def word(self, value: int) -> int:
        value &= 0xFFFF
        return value - 0x10000 if value & 0x8000 else value

    def function(self, fn: Function) -> None:
        before = set(self.data_symbols)
        self.locals = {}
        self.local_types = {}
        self.pointer_aliases = {}
        self.local_arrays = {}
        for param in fn.params:
            self.locals[param.name] = f"{fn.name}_{param.name}"
            self.local_types[param.name] = param.ctype
            self.data_symbols.add(self.locals[param.name])
            if self.wide_type(param.ctype):
                self.data_symbols.add(self.locals[param.name] + "__hi")
        self.emit(f".global {fn.name}")
        self.emit(f"{fn.name}:")
        if not self.stack_frames:
            self.emit("    SSXM")
        if self.stack_frames:
            self.emit("; __abi_enter")
            self.data_symbols.update(f"__abi_stack_{i}" for i in range(self.stack_words))
        elif fn.name == "main":
            self.emit("    LALK __abi_stack_0")
            self.data_symbols.add("__abi_sp_init")
            self.emit("    SACL __abi_sp_init")
            self.emit("    LAR AR1, __abi_sp_init")
            self.emit("    LAR AR2, __abi_sp_init")
            self.data_symbols.update(f"__abi_stack_{i}" for i in range(256))
        if fn.params and not self.stack_frames:
            if "main" in self.defined_functions and fn.name != "main":
                self.emit("    ; internal ABI: arguments pushed left to right")
                for param in reversed(fn.params):
                    self.emit("    MAR *,AR1")
                    self.emit("    MAR *-")
                    self.emit("    LAC *")
                    self.emit(f"    SACL {self.locals[param.name]}")
            else:
                self.emit("    ; external memory ABI: parameters loaded by caller/stub")
        self.statement(fn.body, fn)
        self.frames[fn.name] = sorted(((self.data_symbols - before) | set(self.locals.values())) - {s for s in self.data_symbols if s.startswith("__abi_")} - {f"{name}_{p}" for name, params in self.function_params.items() if name != fn.name for p in params})
        if not fn.body.statements or not isinstance(fn.body.statements[-1], Return):
            self.emit("    RET")
        self.emit("")

    def func_name(self, func) -> str:
        return func.name if hasattr(func, "name") else str(func)

    def symbol(self, name: str, func) -> str:
        if name in self.locals:
            return self.locals[name]
        if name in self.globals:
            return name
        local = f"{self.func_name(func)}_{name}"
        self.locals[name] = local
        self.data_symbols.add(local)
        return local

    def aggregate_slots(self, ctype):
        st = self.structs.get(ctype.tag())
        if st is None:
            raise CompileError(f"unknown aggregate {ctype.base}")
        if st.is_union:
            return [("__union", 2 if any(self.wide_type(f.ctype) for f in st.fields) else 1)]
        result = []
        for field in st.fields:
            size = field.array_size or 1
            if field.ctype.is_struct() and not field.ctype.pointer:
                if self.structs[field.ctype.tag()].is_union:
                    raise CompileError("nested union values are not yet supported")
                for child, words in self.aggregate_slots(field.ctype):
                    result.append((field.name + "_" + child, words))
            elif size > 1:
                result.extend((f"{field.name}_{i}", 1) for i in range(size))
            else:
                result.append((field.name, 2 if self.wide_type(field.ctype) else 1))
        return result

    def struct_fields(self, ctype):
        fields = []
        for name, words in self.aggregate_slots(ctype):
            fields.append(name)
            if words == 2:
                fields.append(name + "__hi")
        return fields

    def field_base_name(self, expr: Field) -> str:
        base = expr.base
        while isinstance(base, Field):
            base = base.base
        if not isinstance(base, Var):
            raise CompileError("nested struct field access is not supported")
        return base.name

    def declare_symbol(self, name: str, ctype: CType, func) -> None:
        fn = self.func_name(func)
        if ctype.is_struct() and ctype.pointer == 0:
            self.local_types[name] = ctype
            for field in self.struct_fields(ctype):
                self.data_symbols.add(f"{fn}_{name}_{field}")
            return
        self.local_types[name] = ctype
        sym = self.symbol(name, func)
        if self.wide_type(ctype):
            self.data_symbols.add(sym + "__hi")

    def lvalue_symbol(self, target: Expr, func) -> str:
        if isinstance(target, Var):
            return self.symbol(target.name, func)
        if isinstance(target, Index):
            return self.index_symbol(target, func)
        if isinstance(target, Field):
            return self.field_symbol(target, func)
        if isinstance(target, Deref):
            return self.deref_symbol(target, func)
        raise CompileError(f"expression is not assignable: {target!r}")

    def field_symbol(self, expr: Field, func) -> str:
        fn = self.func_name(func)
        base = self.field_base_name(expr)
        ctype = self.local_types.get(base) or self.global_types.get(base)
        if ctype is None or not ctype.is_struct() or ctype.pointer:
            raise CompileError(f"{base} is not a struct value")
        if self.structs[ctype.tag()].is_union:
            if not isinstance(expr.base, Var) or not any(f.name == expr.name for f in self.structs[ctype.tag()].fields):
                raise CompileError("invalid union member")
            return f"{base}___union" if base in self.globals else f"{fn}_{base}___union"
        member = self.flatten_member(expr)
        prefix = base + "_"
        field_name = member[len(prefix):] if member.startswith(prefix) else expr.name
        if field_name not in self.struct_fields(ctype):
            raise CompileError(f"struct {ctype.base} has no field {field_name}")
        if base in self.globals:
            return member
        return f"{fn}_{member}"

    def is_array(self, name):
        return name in self.local_arrays or (name not in self.local_types and name in self.global_arrays)

    def runtime_index(self, expr):
        ctype = self.local_types.get(expr.name) or self.global_types.get(expr.name)
        return not isinstance(expr.index, Num) or bool(ctype and ctype.pointer)

    def emit_address(self, expr, func):
        if isinstance(expr, Deref):
            self.expr(expr.expr, func)
        elif isinstance(expr, Index):
            if not self.runtime_index(expr):
                self.emit(f"    LALK {self.index_symbol(expr, func)}")
                return
            idx = self.temp()
            self.expr(expr.index, func)
            if self.wide_type(self.expression_type(expr)):
                self.emit("    SFL")
            self.emit(f"    SACL {idx}")
            ctype = self.local_types.get(expr.name) or self.global_types.get(expr.name)
            if ctype and ctype.pointer:
                self.emit(f"    LACL {self.symbol(expr.name, func)}")
            elif self.is_array(expr.name):
                self.emit(f"    LALK {self.index_symbol(Index(expr.name, Num(0)), func)}")
            else:
                raise CompileError("indexing requires an array or pointer")
            self.emit(f"    ADD {idx}")
        elif isinstance(expr, Var) and self.is_array(expr.name):
            self.emit(f"    LALK {self.index_symbol(Index(expr.name, Num(0)), func)}")
        else:
            self.emit(f"    LALK {self.lvalue_symbol(expr, func)}")

    def indirect_load(self, expr, func):
        self.emit_address(expr, func)
        addr = self.temp()
        self.emit(f"    SACL {addr}")
        self.emit(f"    LAR AR0, {addr}")
        self.emit("    MAR *,AR0")
        self.emit("    LAC *")

    def load_wide_indirect(self, expr, func):
        addr, low = self.temp(), self.temp()
        self.emit_address(expr, func)
        self.emit(f"    SACL {addr}")
        self.emit(f"    LAR AR0, {addr}")
        self.emit("    MAR *,AR0")
        self.emit("    LAC *")
        self.emit(f"    SACL {low}")
        self.emit("    MAR *,AR0")
        self.emit("    MAR *+")
        self.emit("    LAC *, 15")
        self.emit("    SFL")
        self.emit(f"    OR {low}")

    def store_wide_indirect(self, target, expr, func):
        low, high = self.temp(), self.temp()
        self.emit_as(expr, self.expression_type(target), func)
        self.emit(f"    SACL {low}")
        self.emit(f"    SACH {high}")
        addr = self.temp()
        self.emit_address(target, func)
        self.emit(f"    SACL {addr}")
        self.emit(f"    LAR AR0, {addr}")
        self.emit(f"    LAC {low}")
        self.emit("    MAR *,AR0")
        self.emit("    SACL *")
        self.emit(f"    LAC {high}")
        self.emit("    MAR *,AR0")
        self.emit("    MAR *+")
        self.emit("    SACL *")

    def address_symbol(self, expr: Expr, func) -> str:
        if isinstance(expr, Var) and expr.name in self.globals and self.global_sizes.get(expr.name, 1) > 1:
            return f"{expr.name}_0"
        return self.lvalue_symbol(expr, func)

    def deref_symbol(self, expr: Deref, func) -> str:
        if isinstance(expr.expr, Var):
            pointer_sym = self.symbol(expr.expr.name, func)
            if pointer_sym in self.pointer_aliases:
                return self.pointer_aliases[pointer_sym]
        #raise CompileError("cannot dereference pointer: only local static aliases from p = &value are supported")
        if isinstance(expr, Deref):
            # ACC = endereço guardado no ponteiro
            self.expr(expr.expr, func)

            # temp guarda o endereço
            self.data_symbols.add("__ptr_tmp")
            self.emit("    SACL __ptr_tmp")

            # carregar memória apontada
            self.emit("    LAR AR0, __ptr_tmp")
            self.emit("    LAC *")
            return
    def statement(self, stmt: Stmt, func: str) -> None:
        if isinstance(stmt, VarDecl):
            if stmt.ctype.is_struct() and stmt.ctype.pointer == 0:
                self.declare_symbol(stmt.name, stmt.ctype, func)
                if stmt.init is not None:
                    raise CompileError("local struct initializers are not supported")
                return

            sym = f"{func.name}_{stmt.name}"
            self.locals[stmt.name] = sym
            self.local_types[stmt.name] = stmt.ctype
            self.data_symbols.add(sym)
            if self.wide_type(stmt.ctype):
                self.data_symbols.add(sym + "__hi")

            if stmt.init is not None:
                self.store_typed(sym, stmt.ctype, stmt.init, func)

            return
        if isinstance(stmt, InlineAsm):
            if self.stack_frames:
                raise CompileError("inline assembly is not supported with stack frames")
            self.inline_asm(stmt)
            return
        if isinstance(stmt, Block):
            for child in stmt.statements:
                self.statement(child, func)
        elif isinstance(stmt, Decl):
            array_match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\[(\d+)\]", stmt.name)
            if array_match:
                base = array_match.group(1)
                size = int(array_match.group(2))
                if stmt.ctype.is_struct() and not stmt.ctype.pointer:
                    raise CompileError("arrays of aggregate values are not yet supported")
                self.local_arrays[base] = size
                self.local_types[base] = stmt.ctype
                for i in range(size * (2 if self.wide_type(stmt.ctype) else 1)):
                    self.data_symbols.add(f"{self.func_name(func)}_{base}_{i}")
                if stmt.init is not None:
                    for i in range(size):
                        expr = stmt.init[i] if i < len(stmt.init) else Num(0)
                        self.statement(Assign(Index(base, Num(i)), expr), func)
                return
            self.declare_symbol(stmt.name, stmt.ctype, func)
            if stmt.init is not None:
                self.store_typed(self.symbol(stmt.name, func), stmt.ctype, stmt.init, func)
        elif isinstance(stmt, Assign):
            if self.wide_type(self.expression_type(stmt.target)):
                if isinstance(stmt.target, (Var, Field)):
                    self.store_typed(self.lvalue_symbol(stmt.target, func), self.expression_type(stmt.target), stmt.expr, func)
                else:
                    self.store_wide_indirect(stmt.target, stmt.expr, func)
                return
            if isinstance(stmt.target, Deref) or (isinstance(stmt.target, Index) and self.runtime_index(stmt.target)):
                value = self.temp()
                self.emit_as(stmt.expr, self.expression_type(stmt.target), func)
                self.emit(f"    SACL {value}")
                self.emit_address(stmt.target, func)
                addr = self.temp()
                self.emit(f"    SACL {addr}")
                self.emit(f"    LAR AR0, {addr}")
                self.emit("    MAR *,AR0")
                self.emit(f"    LACL {value}")
                self.emit("    SACL *")
                return
            self.emit_as(stmt.expr, self.expression_type(stmt.target), func)
            self.emit(f"    SACL {self.lvalue_symbol(stmt.target, func)}")
        elif isinstance(stmt, Return):
            result_type = self.return_types.get(self.func_name(func), CType())
            self.emit_as(stmt.expr, result_type, func)
            if not self.wide_type(result_type) and self.wide_type(self.expression_type(stmt.expr)):
                slot = self.temp()
                self.emit(f"    SACL {slot}")
                self.emit(f"    {'ZALS' if result_type.base == 'uint16_t' else 'LAC'} {slot}")
            self.emit("    RET")
        elif isinstance(stmt, If):
            else_label = self.label("else")
            end_label = self.label("endif")
            self.truth_expr(stmt.cond, func)
            self.emit(f"    BZ {else_label}")
            self.statement(stmt.then_branch, func)
            self.emit(f"    B {end_label}")
            self.emit(f"{else_label}:")
            if stmt.else_branch is not None:
                self.statement(stmt.else_branch, func)
            self.emit(f"{end_label}:")
        elif isinstance(stmt, While):
            start = self.label("while")
            end = self.label("endwhile")
            self.loop_stack.append((start, end))
            self.emit(f"{start}:")
            self.truth_expr(stmt.cond, func)
            self.emit(f"    BZ {end}")
            self.statement(stmt.body, func)
            self.emit(f"    B {start}")
            self.emit(f"{end}:")
            self.loop_stack.pop()
        elif isinstance(stmt, For):
            start = self.label("for")
            post = self.label("for_post")
            end = self.label("endfor")
            if stmt.init is not None:
                self.statement(stmt.init, func)
            self.loop_stack.append((post, end))
            self.emit(f"{start}:")
            if stmt.cond is not None:
                self.truth_expr(stmt.cond, func)
                self.emit(f"    BZ {end}")
            self.statement(stmt.body, func)
            self.emit(f"{post}:")
            if stmt.post is not None:
                self.statement(stmt.post, func)
            self.emit(f"    B {start}")
            self.emit(f"{end}:")
            self.loop_stack.pop()
        elif isinstance(stmt, DoWhile):
            start = self.label("do")
            test = self.label("do_test")
            end = self.label("enddo")
            self.loop_stack.append((test, end))
            self.emit(f"{start}:")
            self.statement(stmt.body, func)
            self.emit(f"{test}:")
            self.truth_expr(stmt.cond, func)
            self.emit(f"    BNZ {start}")
            self.emit(f"{end}:")
            self.loop_stack.pop()
        elif isinstance(stmt, Break):
            if not self.loop_stack:
                raise CompileError("break outside loop")
            self.emit(f"    B {self.loop_stack[-1][1]}")
        elif isinstance(stmt, Continue):
            if not self.loop_stack:
                raise CompileError("continue outside loop")
            self.emit(f"    B {self.loop_stack[-1][0]}")
        elif isinstance(stmt, ExprStmt):
            self.expr(stmt.expr, func)
        else:
            raise CompileError(f"internal error: unknown statement {stmt!r}")

    def inline_asm(self, stmt: InlineAsm) -> None:
        for raw in stmt.lines:
            line = raw.strip()
            if not line:
                continue
            if line.endswith(":") or line.startswith("."):
                self.emit(line)
            else:
                self.emit(f"    {line}")

    def expression_type(self, expr):
        if isinstance(expr, FloatLiteral):
            return CType("float")
        if isinstance(expr, RawFloatBits):
            return CType("ulong")
        if isinstance(expr, StringLiteral):
            return CType("char", 1, is_const=True)
        if isinstance(expr, Num):
            if expr.wide:
                return CType("ulong" if expr.unsigned else "long")
            return CType("uint16_t" if expr.unsigned else "int")
        if isinstance(expr, Var):
            ctype = self.local_types.get(expr.name) or self.global_types.get(expr.name) or CType()
            return dataclasses.replace(ctype, pointer=ctype.pointer + 1) if self.is_array(expr.name) else ctype
        if isinstance(expr, Index):
            ctype = self.expression_type(Var(expr.name))
            return dataclasses.replace(ctype, pointer=max(0, ctype.pointer - 1))
        if isinstance(expr, Deref):
            ctype = self.expression_type(expr.expr)
            return dataclasses.replace(ctype, pointer=max(0, ctype.pointer - 1))
        if isinstance(expr, AddressOf):
            ctype = self.expression_type(expr.expr)
            return dataclasses.replace(ctype, pointer=ctype.pointer + 1)
        if isinstance(expr, CastExpr):
            return expr.ctype
        if isinstance(expr, Call):
            if expr.name in {"c25_io_read", "c25_io_write"}:
                return CType("uint16_t")
            return self.return_types.get(expr.name, CType())
        if isinstance(expr, Field):
            ctype = self.expression_type(expr.base)
            struct = self.structs.get(ctype.tag())
            if struct:
                for field in struct.fields:
                    if field.name == expr.name:
                        return field.ctype
        if isinstance(expr, Unary):
            return CType() if expr.op == "!" else self.expression_type(expr.expr)
        if isinstance(expr, Binary):
            if expr.op in {"==", "!=", "<", "<=", ">", ">=", "&&", "||"}:
                return CType()
            left, right = self.expression_type(expr.left), self.expression_type(expr.right)
            if expr.op in {"<<", ">>"}:
                return left
            if left.pointer or right.pointer:
                if left.pointer and right.pointer and expr.op == "-":
                    return CType()
                return left if left.pointer else right
            if self.is_float_type(left) or self.is_float_type(right):
                return CType("float")
            if self.wide_type(left) or self.wide_type(right):
                return CType("ulong" if "ulong" in (left.base, right.base) else "long")
            if left.base == "uint16_t" or right.base == "uint16_t":
                return CType("uint16_t")
        return CType()

    @staticmethod
    def is_float_type(ctype):
        return not ctype.pointer and ctype.base == "float"

    @staticmethod
    def wide_type(ctype):
        return not ctype.pointer and ctype.base in {"long", "ulong", "float"}

    def is_unsigned(self, expr):
        ctype = self.expression_type(expr)
        return not ctype.pointer and ctype.base in {"uint16_t", "ulong"}

    def float_operand(self, expr):
        t = self.expression_type(expr)
        if self.is_float_type(t):
            return RawFloatBits(expr)
        if t.pointer or t.is_struct() or t.base == "void":
            raise CompileError("invalid float conversion")
        return Call("sf32_from_u32" if t.base == "ulong" else "sf32_from_i32", [expr])

    def emit_as(self, expr, target, func):
        source = self.expression_type(expr)
        if self.is_float_type(target):
            self.expr(self.float_operand(expr), func)
        elif self.is_float_type(source):
            if target.pointer or target.is_struct() or target.base == "void":
                raise CompileError("invalid float conversion")
            self.expr(Call("sf32_to_u32" if target.base in {"ulong", "uint16_t"} else "sf32_to_i32", [RawFloatBits(expr)]), func)
        else:
            self.expr(expr, func)

    def truth_expr(self, expr, func):
        if self.is_float_type(self.expression_type(expr)):
            self.expr(Binary("&", RawFloatBits(expr), Num(0x7fffffff, True, True)), func)
        else:
            self.expr(expr, func)

    def expr(self, expr: Expr, func: str) -> None:
        self.emit_expr(expr, func)
        if self.wide_type(self.expression_type(expr)):
            return
        if self.is_unsigned(expr):
            self.emit("    ANDK 65535")
        elif isinstance(expr, CastExpr) and not expr.ctype.pointer and not expr.ctype.is_struct():
            slot = self.temp()
            self.emit(f"    SACL {slot}")
            self.emit("    SSXM")
            self.emit(f"    LAC {slot}")

    def emit_expr(self, expr: Expr, func: str) -> None:
        if isinstance(expr, FloatLiteral):
            self.emit_expr(Num(expr.bits, True, True), func)
        elif isinstance(expr, RawFloatBits):
            self.expr(expr.expr, func)
        elif isinstance(expr, StringLiteral):
            if any(ord(c) > 65535 for c in expr.value):
                raise CompileError("character exceeds target word")
            name = self.string_pool.setdefault(expr.value, f"__strlit_{len(self.string_pool)}")
            self.emit(f"    LALK {name}_0")
        elif isinstance(expr, Num):
            if expr.wide:
                self.emit(f"    LALK {self.word(expr.value >> 16)}, 15")
                self.emit("    SFL")
                self.emit(f"    ORK {expr.value & 65535}")
                return
            value = self.word(expr.value)
            if 0 <= value <= 255:
                self.emit(f"    LACK {value}")
            else:
                self.emit(f"    LALK {value}")
        elif isinstance(expr, Var):
            if self.is_array(expr.name):
                self.emit_address(expr, func)
            else:
                sym = self.symbol(expr.name, func)
                if self.wide_type(self.expression_type(expr)):
                    self.load_wide(sym, sym + "__hi")
                else:
                    self.emit(f"    LACL {sym}")
        elif isinstance(expr, Index):
            if self.wide_type(self.expression_type(expr)):
                self.load_wide_indirect(expr, func)
            elif self.runtime_index(expr):
                self.indirect_load(expr, func)
            else:
                self.emit(f"    LAC {self.index_symbol(expr, func)}")
        elif isinstance(expr, Field):
            sym = self.field_symbol(expr, func)
            if self.wide_type(self.expression_type(expr)):
                self.load_wide(sym, sym + "__hi")
            else:
                self.emit(f"    LACL {sym}")
        elif isinstance(expr, AddressOf):
            self.emit_address(expr.expr, func)
        elif isinstance(expr, Deref):
            if self.wide_type(self.expression_type(expr)):
                self.load_wide_indirect(expr, func)
            else:
                self.indirect_load(expr, func)
        elif isinstance(expr, Call):
            if self.stack_frames and expr.name not in {"c25_io_read", "c25_io_write"} and (expr.name not in self.defined_functions or expr.name == "main"):
                raise CompileError("stack frames support only calls to internal non-main functions")
            if expr.name in C25_BUILTINS:
                self.builtin_call(expr, func)
                return
            params = self.function_params.get(expr.name)
            if params is None:
                raise CompileError(f"unknown function {expr.name}")
            declared = self.param_types[expr.name]
            if len(declared) != len(expr.args):
                raise CompileError(f"{expr.name} expects {len(declared)} args, got {len(expr.args)}")
            args = []
            for arg, param in zip(expr.args, declared):
                self.emit_as(arg, param.ctype, func)
                slot = self.temp()
                self.emit(f"    SACL {slot}")
                args.append(slot)
                if self.wide_type(param.ctype):
                    high = self.temp()
                    self.emit(f"    SACH {high}")
                    args.append(high)
            if expr.name in self.defined_functions and "main" in self.defined_functions and expr.name != "main":
                marker = len(self.frame_calls)
                self.frame_calls.append((self.func_name(func), expr.name, params, args))
                self.emit(f"; __abi_call_{marker}")
            else:
                for param, slot in zip(params, args):
                    self.emit(f"    LACL {slot}")
                    self.emit(f"    SACL {expr.name}_{param}")
                    self.data_symbols.add(f"{expr.name}_{param}")
                self.emit(f"    CALL {expr.name}")
        elif isinstance(expr, Unary):
            if expr.op == "-" and self.is_float_type(self.expression_type(expr.expr)):
                self.expr(Binary("^", RawFloatBits(expr.expr), Num(0x80000000, True, True)), func)
                return
            if expr.op == "!":
                self.truth_expr(expr.expr, func)
            else:
                self.expr(expr.expr, func)
            if expr.op == "-":
                self.emit("    NEG")
            elif expr.op == "!":
                done = self.label("not_done")
                true = self.label("not_true")
                self.emit(f"    BZ {true}")
                self.emit("    LACK 0")
                self.emit(f"    B {done}")
                self.emit(f"{true}:")
                self.emit("    LACK 1")
                self.emit(f"{done}:")
        elif isinstance(expr, Binary):
            self.binary(expr, func)
        elif isinstance(expr, CastExpr):
            return self.emit_as(expr.expr, expr.ctype, func)
      
           
        else:
            raise CompileError(f"internal error: unknown expression {expr!r}")

    def ar_index(self, expr: Expr) -> int:
        if isinstance(expr, Num):
            value = expr.value
        elif isinstance(expr, Var) and expr.name in C25_REGS:
            value = C25_REGS[expr.name]
        else:
            raise CompileError("C25 auxiliary register argument must be AR0..AR7 or constant 0..7")
        if value < 0 or value > 7:
            raise CompileError("C25 auxiliary register index must be 0..7")
        return value

    def mmr_addr(self, expr: Expr) -> int:
        if isinstance(expr, Num):
            value = expr.value
        elif isinstance(expr, Var) and expr.name in C25_MMR:
            value = C25_MMR[expr.name]
        else:
            raise CompileError("C25 memory-mapped register must be DRR, DXR, TIM, PRD, IMR, GREG, or constant 0..5")
        if value < 0 or value > 5:
            raise CompileError("C25 memory-mapped register address must be 0..5")
        return value
    def emit_render_begin(self):
        self.emit("        LACK    0010h")
        self.emit("        OUT     PA8")
        self.emit("wait_render:")
        self.emit("        IN      PA9")
        self.emit("        ANDK    0001h")
        self.emit("        BNZ     wait_render")
        self.emit("        LACK    0011h")
        self.emit("        OUT     PA8")
        self.emit("        LACK    0010h")
        self.emit("        OUT     PAF")


    def emit_render_end(self):
        self.emit("        LACK    0011h")
        self.emit("        OUT     PAF")
        self.emit("        LACK    0010h")
        self.emit("        OUT     PA9")
        self.emit("        LACK    0011h")
        self.emit("        OUT     PA9")


    def emit_send_poly(self):
        self.emit_render_begin()

        for i in range(28):
            name = f"p{i:02d}"
            self.emit(f"        LAC     {name}")
            self.emit(f"        SACL    __out_tmp")
            self.emit(f"        LAR     AR0, __out_tmp")
            self.emit(f"        OUT     *, PAC")

        self.emit_render_end()
    def emit_render_word(self, expr):
        self.data_symbols.add("__out_tmp")
        self.gen_expr_to_acc(expr)

        self.emit("        SACL    __out_tmp")
        self.emit("        LAR     AR0, __out_tmp")
        self.emit("        OUT     *, PAC")

    def gen_expr_to_acc(self, expr):
        if isinstance(expr, Num):
            self.emit(f"        LACK    {expr.value}")
            return

        if isinstance(expr, Var):
            self.emit(f"        LAC     {expr.name}")
            return

        if isinstance(expr, Field):
            name = self.flatten_member(expr)
            self.emit(f"        LAC     {name}")
            return

        if isinstance(expr, Call):
            self.gen_call_expr_to_acc(expr)
            return
        #if isinstance(expr, Unary):
         #   self.gen_unary_to_acc(expr)
         #   return

        if isinstance(expr, Index):
            name = self.index_symbol(expr)
            self.emit(f"        LAC     {name}")
            return
        if isinstance(expr, Binary):
            self.gen_binop_to_acc(expr)
            return

        raise CompileError(f"expressao nao suportada: {expr}")

    def gen_binop_to_acc(self, expr):
        left = self.temp()
        self.gen_expr_to_acc(expr.left)
        self.emit(f"        SACL    {left}")
        self.gen_expr_to_acc(expr.right)
        if expr.op == "+":
            self.emit(f"        ADD     {left}")
        elif expr.op == "-":
            right = self.temp()
            self.emit(f"        SACL    {right}")
            self.emit(f"        LAC     {left}")
            self.emit(f"        SUB     {right}")
        elif expr.op == "&":
            self.emit(f"        AND     {left}")
        elif expr.op == "|":
            self.emit(f"        OR      {left}")
        elif expr.op == "^":
            self.emit(f"        XOR     {left}")
        elif expr.op == "<<":
            count = self.temp()
            one = self.temp()
            done = self.label("shl_done")
            loop = self.label("shl_loop")
            self.emit(f"        SACL    {count}")
            self.emit(f"        LACK    1")
            self.emit(f"        SACL    {one}")
            self.emit(f"        LAC     {left}")
            self.emit(f"{loop}:")
            self.emit(f"        LACL    {count}")
            self.emit(f"        BZ      {done}")
            self.emit(f"        LACL    {count}")
            self.emit(f"        SUB     {one}")
            self.emit(f"        SACL    {count}")
            self.emit(f"        LAC     {left}")
            self.emit(f"        ADD     {left}")
            self.emit(f"        SACL    {left}")
            self.emit(f"        B       {loop}")
            self.emit(f"{done}:")
            self.emit(f"        LAC     {left}")
        elif expr.op == ">>":
            count = self.temp()
            one = self.temp()
            two = self.temp()
            done = self.label("shr_done")
            loop = self.label("shr_loop")
            self.emit(f"        SACL    {count}")
            self.emit(f"        LACK    1")
            self.emit(f"        SACL    {one}")
            self.emit(f"        LACK    2")
            self.emit(f"        SACL    {two}")
            self.emit(f"        LAC     {left}")
            self.emit(f"{loop}:")
            self.emit(f"        LACL    {count}")
            self.emit(f"        BZ      {done}")
            self.emit(f"        LACL    {count}")
            self.emit(f"        SUB     {one}")
            self.emit(f"        SACL    {count}")
            self.emit(f"        LAC     {left}")
            self.emit(f"        DIV     {two}")
            self.emit(f"        SACL    {left}")
            self.emit(f"        B       {loop}")
            self.emit(f"{done}:")
            self.emit(f"        LAC     {left}")
        else:
            raise CompileError(f"operador nao suportado em builtin: {expr.op}")
        
    def flatten_member(self, expr):
        parts = []

        while isinstance(expr, Field):
            parts.append(expr.name)
            expr = expr.base

        if isinstance(expr, Var):
            parts.append(expr.name)
        else:
            raise CompileError("acesso de struct invalido")

        parts.reverse()
        return "_".join(parts)
    
    def gen_call_expr_to_acc(self, call):
        if call.name == "read_dspram":
            if len(call.args) != 1:
                raise CompileError("read_dspram(addr) espera 1 argumento")

            addr = call.args[0]

            if isinstance(addr, Num):
                self.emit(f"        LAR     AR0, {addr.value:04X}h")
            else:
                addr_tmp = self.temp()
                self.gen_expr_to_acc(addr)
                self.emit(f"        SACL    {addr_tmp}")
                self.emit(f"        LAR     AR0, {addr_tmp}")
            self.emit("        LAC     *")
            return
        raise CompileError(f"funcao nao pode ser usada como expressao: {call.name}")
    
    def lvalue_symbol(self, expr: Expr, func=None) -> str:
        if func is not None:
            if isinstance(expr, Var):
                return self.symbol(expr.name, func)
            if isinstance(expr, Index):
                return self.index_symbol(expr, func)
            if isinstance(expr, Field):
                return self.field_symbol(expr, func)
            if isinstance(expr, Deref):
                return self.deref_symbol(expr, func)
            raise CompileError(f"expression is not assignable: {expr!r}")

        if isinstance(expr, Var):
            return expr.name

        if isinstance(expr, Field):
            return self.flatten_member(expr)

        if isinstance(expr, Index):
            return self.index_symbol(expr)

        raise CompileError("destino de atribuicao invalido")
    def gen_assign(self, target: Expr, value: Expr):
        self.gen_expr_to_acc(value)

        name = self.lvalue_symbol(target)
        self.emit(f"        SACL    {name}")

    def builtin_call(self, expr: Call, func: str) -> None:
        name = expr.name
        expected = len(C25_BUILTINS[name])
        if len(expr.args) != expected:
            raise CompileError(f"{name} expects {expected} args, got {len(expr.args)}")
        if name in {"c25_io_read", "c25_io_write"}:
            port = expr.args[0]
            if not isinstance(port, Num) or not 0 <= port.value <= 15:
                raise CompileError("I/O port must be a constant 0..15")
            slot = self.temp()
            if name == "c25_io_write":
                self.expr(expr.args[1], func)
                self.emit(f"    SACL {slot}")
                self.emit(f"    OUT {slot}, {port.value}")
                self.emit("    LACK 0")
            else:
                self.emit(f"    IN {slot}, {port.value}")
                self.emit(f"    ZALS {slot}")
            return
        if name == "render_begin":
            self.emit_render_begin()
            return
        if name == "render_end":
            self.emit_render_end()
            return
        if name == "render_word":
            if len(expr.args) != 1:
                raise CompileError("render_word expects 1 argument")
            self.emit_render_word(expr.args[0])
            return
        if name == "write_dspram":
                if len(expr.args) != 2:
                    raise CompileError("write_dspram(addr, value) espera 2 argumentos")

                addr = expr.args[0]
                value = expr.args[1]

                self.gen_expr_to_acc(value)
                value_tmp = self.temp()
                self.emit(f"        SACL    {value_tmp}")
                if isinstance(addr, Num):
                    self.emit(f"        LAR     AR0, {addr.value:04X}h")
                else:
                    addr_tmp = self.temp()
                    self.gen_expr_to_acc(addr)
                    self.emit(f"        SACL    {addr_tmp}")
                    self.emit(f"        LAR     AR0, {addr_tmp}")
                self.emit(f"        LAC     {value_tmp}")
                self.emit(f"        SACL    *")
                return
        if name == "read_dspram":
            addr = expr.args[0]
            if isinstance(addr, Num):
                self.emit(f"        LAR     AR0, {addr.value:04X}h")
            else:
                addr_tmp = self.temp()
                self.gen_expr_to_acc(addr)
                self.emit(f"        SACL    {addr_tmp}")
                self.emit(f"        LAR     AR0, {addr_tmp}")
            self.emit("        LAC     *")
            return
        if name == "c25_mmr_read":
            self.emit(f"    LAC {self.mmr_addr(expr.args[0])}")
            return
        if name == "c25_mmr_write":
            temp = self.temp()
            self.expr(expr.args[1], func)
            self.emit(f"    SACL {temp}")
            self.emit(f"    LACL {temp}")
            self.emit(f"    SACL {self.mmr_addr(expr.args[0])}")
            return
        
        ar = self.ar_index(expr.args[0])
        reg = f"AR{ar}"
        
        if name == "c25_lar":
            temp = self.temp()
            self.expr(expr.args[1], func)
            self.emit(f"    SACL {temp}")
            self.emit(f"    LAR {reg}, {temp}")
            self.emit("    LACK 0")
        elif name == "c25_sar":
            temp = self.temp()
            self.emit(f"    SAR {reg}, {temp}")
            self.emit(f"    LACL {temp}")
        elif name == "c25_larp":
            self.emit(f"    LARP {reg}")
            self.emit("    LACK 0")
        elif name == "c25_mar":
            self.emit(f"    MAR *,{reg}")
            self.emit("    LACK 0")
        elif name == "c25_mar_inc":
            self.emit(f"    MAR *+,{reg}")
            self.emit("    LACK 0")
        elif name == "c25_mar_dec":
            self.emit(f"    MAR *-,{reg}")
            self.emit("    LACK 0")

    def shift_binary(self, op: str, left: str, right: str) -> None:
        value = self.temp()
        count = self.temp()
        one = self.temp()
        done = self.label("shift_done")
        loop = self.label("shift_loop")
        self.emit("    LACK 1")
        self.emit(f"    SACL {one}")
        self.emit(f"    LACL {left}")
        self.emit(f"    SACL {value}")
        self.emit(f"    LACL {right}")
        self.emit(f"    SACL {count}")
        self.emit(f"{loop}:")
        self.emit(f"    LACL {count}")
        self.emit(f"    BZ {done}")
        if op == "<<":
            two = self.temp()
            self.emit("    LACK 2")
            self.emit(f"    SACL {two}")
            self.emit(f"    LT {value}")
            self.emit(f"    MPY {two}")
            self.emit("    PAC")
            self.emit(f"    SACL {value}")
        else:
            two = self.temp()
            quotient = self.temp()
            remainder = self.temp()
            div_loop = self.label("shr_div2_loop")
            div_done = self.label("shr_div2_done")
            self.emit("    LACK 2")
            self.emit(f"    SACL {two}")
            self.emit(f"    LACL {value}")
            self.emit(f"    SACL {remainder}")
            self.emit("    LACK 0")
            self.emit(f"    SACL {quotient}")
            self.emit(f"{div_loop}:")
            self.emit(f"    LACL {remainder}")
            self.emit(f"    SUB {two}")
            self.emit(f"    BLZ {div_done}")
            self.emit(f"    SACL {remainder}")
            self.emit(f"    LACL {quotient}")
            self.emit(f"    ADD {one}")
            self.emit(f"    SACL {quotient}")
            self.emit(f"    B {div_loop}")
            self.emit(f"{div_done}:")
            self.emit(f"    LACL {quotient}")
            self.emit(f"    SACL {value}")
        self.emit(f"    LACL {count}")
        self.emit(f"    SUB {one}")
        self.emit(f"    SACL {count}")
        self.emit(f"    B {loop}")
        self.emit(f"{done}:")
        self.emit(f"    LACL {value}")

    def pure_word_expression(self, expr):
        # Local CSE is restricted to direct, nonvolatile word expressions.
        t = self.expression_type(expr)
        if t.pointer or t.is_volatile or t.base not in {"int", "int16_t", "uint16_t", "char", "short"}:
            return False
        if isinstance(expr, Num):
            return True
        if isinstance(expr, Var):
            return expr.name in self.local_types or expr.name in self.global_types
        if isinstance(expr, Binary) and expr.op in {"+", "-", "*", "&", "|", "^"}:
            return self.pure_word_expression(expr.left) and self.pure_word_expression(expr.right)
        return False

    def binary(self, expr: Binary, func: str) -> None:
        if expr.op in {"&&", "||"}:
            selected, done = self.label("logic_short"), self.label("logic_done")
            branch = "BZ" if expr.op == "&&" else "BNZ"
            self.truth_expr(expr.left, func)
            self.emit(f"    {branch} {selected}")
            self.truth_expr(expr.right, func)
            self.emit(f"    {branch} {selected}")
            self.emit("    LACK 1" if expr.op == "&&" else "    LACK 0")
            self.emit(f"    B {done}")
            self.emit(f"{selected}:")
            self.emit("    LACK 0" if expr.op == "&&" else "    LACK 1")
            self.emit(f"{done}:")
            return
        if self.is_float_type(self.expression_type(expr.left)) or self.is_float_type(self.expression_type(expr.right)):
            args = [self.float_operand(expr.left), self.float_operand(expr.right)]
            if expr.op in {"+", "-", "*", "/"}:
                self.expr(Call({"+":"sf32_add", "-":"sf32_sub", "*":"sf32_mul", "/":"sf32_div"}[expr.op], args), func)
            elif expr.op in {"==", "!=", "<", "<=", ">", ">="}:
                args.append(Num(["==", "!=", "<", "<=", ">", ">="].index(expr.op)))
                self.expr(Call("sf32_test", args), func)
            else:
                raise CompileError(f"invalid float operator {expr.op}")
            return
        if self.wide_type(self.expression_type(expr.left)) or self.wide_type(self.expression_type(expr.right)):
            self.wide_binary(expr, func)
            return
        lt, rt = self.expression_type(expr.left), self.expression_type(expr.right)
        if expr.op in {"+", "-"} and any(t.pointer == 1 and t.base in {"long", "ulong", "float"} for t in (lt, rt)):
            self.long_pointer_binary(expr, func, lt, rt)
            return
        unsigned = self.is_unsigned(expr.left) or self.is_unsigned(expr.right)
        left = self.temp()
        self.expr(expr.left, func)
        self.emit(f"    SACL {left}")
        if self.optimize and self.stack_frames and expr.left == expr.right and self.pure_word_expression(expr.left):
            right = left
        else:
            right = self.temp()
            self.expr(expr.right, func)
            self.emit(f"    SACL {right}")
        if expr.op in {"+", "-"}:
            self.emit(f"    LACL {left}")
            self.emit(("    ADD " if expr.op == "+" else "    SUB ") + right)
        elif expr.op == "*":
            self.emit(f"    LT {left}")
            self.emit(f"    MPY {right}")
            self.emit("    PAC")
        elif expr.op in {"/", "%"}:
            if unsigned or self.stack_frames:
                self.word_division(expr.op, left, right, unsigned)
                return
            self.emit(f"    LACL {left}")
            self.emit(f"    SACL __c25_dividend")
            self.emit(f"    LACL {right}")
            self.emit(f"    SACL __c25_divisor")
            self.emit("    CALL __c25_divmod")
            self.emit("    LACL " + ("__c25_quotient" if expr.op == "/" else "__c25_remainder"))
            self.data_symbols.update({"__c25_dividend", "__c25_divisor", "__c25_quotient", "__c25_remainder"})
        elif expr.op in {"&", "|", "^"}:
            self.emit(f"    LACL {left}")
            self.emit({"&": "    AND ", "|": "    OR ", "^": "    XOR "}[expr.op] + right)
        elif expr.op in {"<<", ">>"}:
            if self.is_unsigned(expr.left) or self.stack_frames:
                self.word_shift(expr.op, left, right, self.is_unsigned(expr.left))
            else:
                self.shift_binary(expr.op, left, right)
        elif expr.op in {"==", "!=", "<", "<=", ">", ">="}:
            self.compare(expr.op, left, right, unsigned)
        else:
            raise CompileError(f"unsupported operator {expr.op}")

    def long_pointer_binary(self, expr, func, lt, rt):
        left, right = self.temp(), self.temp()
        self.expr(expr.left, func)
        self.emit(f"    SACL {left}")
        self.expr(expr.right, func)
        self.emit(f"    SACL {right}")
        if lt.pointer and rt.pointer:
            if expr.op != "-":
                raise CompileError("cannot add pointers")
            self.emit(f"    ZALS {left}")
            self.emit(f"    SUBS {right}")
            self.emit("    SFR")
        elif lt.pointer:
            self.emit(f"    LAC {right}")
            self.emit("    SFL")
            self.emit(f"    SACL {right}")
            self.emit(f"    ZALS {left}")
            self.emit(f"    {'ADD' if expr.op == '+' else 'SUB'} {right}")
        else:
            if expr.op != "+":
                raise CompileError("cannot subtract pointer from integer")
            self.emit(f"    LAC {left}")
            self.emit("    SFL")
            self.emit(f"    ADDS {right}")
        self.emit("    ANDK 65535")

    def store_typed(self, sym, ctype, expr, func):
        self.emit_as(expr, ctype, func)
        self.emit(f"    SACL {sym}")
        if self.wide_type(ctype):
            self.emit(f"    SACH {sym}__hi")

    def load_wide(self, low, high):
        self.emit(f"    LAC {high}, 15")
        self.emit("    SFL")
        self.emit(f"    OR {low}")

    def wide_parts(self, expr, func):
        low, high = self.temp(), self.temp()
        self.expr(expr, func)
        self.emit(f"    SACL {low}")
        self.emit(f"    SACH {high}")
        return low, high

    def wide_binary(self, expr, func):
        op = expr.op
        left_type, right_type = self.expression_type(expr.left), self.expression_type(expr.right)
        unsigned = left_type.base == "ulong" or (op not in {"<<", ">>"} and right_type.base == "ulong")
        if op in {"<<", ">>"} and not self.wide_type(left_type):
            raise CompileError("32-bit shift count with 16-bit operand is not supported")
        lo, hi = self.wide_parts(expr.left, func)
        rl, rh = self.wide_parts(expr.right, func)
        if op in {"+", "-"}:
            self.load_wide(lo, hi)
            self.emit(f"    {'ADD' if op == '+' else 'SUB'} {rh}, 15")
            self.emit(f"    {'ADD' if op == '+' else 'SUB'} {rh}, 15")
            self.emit(f"    {'ADDS' if op == '+' else 'SUBS'} {rl}")
        elif op in {"/", "%"}:
            self.wide_division(op, lo, hi, rl, rh, unsigned)
        elif op == "*":
            # Product modulo 2**32: low*low plus the two cross-products.
            out_lo, out_hi = self.temp(), self.temp()
            self.emit(f"    LT {lo}")
            self.emit(f"    MPYU {rl}")
            self.emit("    PAC")
            self.emit(f"    SACL {out_lo}")
            self.emit(f"    SACH {out_hi}")
            for a, b in ((hi, rl), (lo, rh)):
                self.emit(f"    LT {a}")
                self.emit(f"    MPY {b}")
                self.emit("    PAC")
                self.emit(f"    ADD {out_hi}")
                self.emit(f"    SACL {out_hi}")
            self.load_wide(out_lo, out_hi)
        elif op in {"&", "|", "^"}:
            instr = {"&": "AND", "|": "OR", "^": "XOR"}[op]
            for a, b in ((lo, rl), (hi, rh)):
                self.emit(f"    ZALS {a}")
                self.emit(f"    {instr} {b}")
                self.emit(f"    SACL {a}")
            self.load_wide(lo, hi)
        elif op in {"<<", ">>"}:
            count = self.temp()
            loop, done = self.label("wide_shift"), self.label("wide_shift_done")
            self.emit(f"    ZALS {rl}")
            self.emit("    ANDK 31")
            self.emit(f"    SACL {count}")
            self.emit(f"{loop}:")
            self.emit(f"    LAC {count}")
            self.emit(f"    BZ {done}")
            self.emit("    SUBK 1")
            self.emit(f"    SACL {count}")
            self.load_wide(lo, hi)
            if unsigned and op == ">>":
                self.emit("    RSXM")
            self.emit("    SFL" if op == "<<" else "    SFR")
            if unsigned and op == ">>":
                self.emit("    SSXM")
            self.emit(f"    SACL {lo}")
            self.emit(f"    SACH {hi}")
            self.emit(f"    B {loop}")
            self.emit(f"{done}:")
            self.load_wide(lo, hi)
        elif op in {"==", "!=", "<", "<=", ">", ">="}:
            high_diff, decide, yes, end = [self.label("wide_cmp") for _ in range(4)]
            self.emit(f"    {'ZALS' if unsigned else 'LAC'} {hi}")
            self.emit(f"    {'SUBS' if unsigned else 'SUB'} {rh}")
            self.emit(f"    BNZ {high_diff}")
            self.emit(f"    ZALS {lo}")
            self.emit(f"    SUBS {rl}")
            self.emit(f"    B {decide}")
            self.emit(f"{high_diff}:")
            self.emit(f"{decide}:")
            branch = {"==": "BZ", "!=": "BNZ", "<": "BLZ", "<=": "BLEZ",
                      ">": "BGZ", ">=": "BGEZ"}[op]
            self.emit(f"    {branch} {yes}")
            self.emit("    LACK 0")
            self.emit(f"    B {end}")
            self.emit(f"{yes}:")
            self.emit("    LACK 1")
            self.emit(f"{end}:")
        else:
            raise CompileError(f"32-bit operator {op} is not yet supported")

    def wide_division(self, op, nl, nh, dl, dh, unsigned):
        # Restoring division: dividend shifts into remainder; quotient bits
        # fill its vacated low bits. Carry records the 33rd remainder bit.
        rl, rh, carry, bit, count, ns, ds = [self.temp() for _ in range(7)]
        if not unsigned:
            for low, high, sign in ((nl, nh, ns), (dl, dh, ds)):
                positive, ready = self.label("long_abs_positive"), self.label("long_abs_ready")
                self.load_wide(low, high)
                self.emit(f"    BGEZ {positive}")
                self.emit("    NEG")
                self.emit(f"    SACL {low}")
                self.emit(f"    SACH {high}")
                self.emit("    LACK 1")
                self.emit(f"    B {ready}")
                self.emit(f"{positive}:")
                self.emit("    LACK 0")
                self.emit(f"{ready}:")
                self.emit(f"    SACL {sign}")
        self.load_wide(dl, dh)
        nonzero, trap = self.label("long_div_nonzero"), self.label("long_div_zero")
        self.emit(f"    BNZ {nonzero}")
        self.emit(f"{trap}:")
        self.emit("    DINT")
        self.emit(f"    B {trap}")
        self.emit(f"{nonzero}:")
        self.emit("    LACK 0")
        self.emit(f"    SACL {rl}")
        self.emit(f"    SACL {rh}")
        self.emit("    LACK 32")
        self.emit(f"    SACL {count}")
        loop, subtract, advance = [self.label("long_div") for _ in range(3)]
        self.emit(f"{loop}:")
        self.emit(f"    ZALS {rh}")
        self.emit("    ANDK 32768")
        self.emit(f"    SACL {carry}")
        self.emit(f"    ZALS {nh}")
        self.emit("    ANDK 32768")
        self.emit(f"    SACL {bit}")
        self.load_wide(nl, nh)
        self.emit("    SFL")
        self.emit(f"    SACL {nl}")
        self.emit(f"    SACH {nh}")
        self.load_wide(rl, rh)
        self.emit("    SFL")
        self.emit(f"    SACL {rl}")
        self.emit(f"    SACH {rh}")
        no_bit = self.label("long_div_no_bit")
        self.emit(f"    ZALS {bit}")
        self.emit(f"    BZ {no_bit}")
        self.emit(f"    ZALS {rl}")
        self.emit("    ADDK 1")
        self.emit(f"    SACL {rl}")
        self.emit(f"{no_bit}:")
        self.emit(f"    ZALS {carry}")
        self.emit(f"    BNZ {subtract}")
        self.emit(f"    ZALS {rh}")
        self.emit(f"    SUBS {dh}")
        self.emit(f"    BGZ {subtract}")
        self.emit(f"    BLZ {advance}")
        self.emit(f"    ZALS {rl}")
        self.emit(f"    SUBS {dl}")
        self.emit(f"    BLZ {advance}")
        self.emit(f"{subtract}:")
        self.load_wide(rl, rh)
        self.emit(f"    SUB {dh}, 15")
        self.emit(f"    SUB {dh}, 15")
        self.emit(f"    SUBS {dl}")
        self.emit(f"    SACL {rl}")
        self.emit(f"    SACH {rh}")
        self.emit(f"    ZALS {nl}")
        self.emit("    ADDK 1")
        self.emit(f"    SACL {nl}")
        self.emit(f"{advance}:")
        self.emit(f"    LAC {count}")
        self.emit("    SUBK 1")
        self.emit(f"    SACL {count}")
        self.emit(f"    BNZ {loop}")
        low, high = (nl, nh) if op == "/" else (rl, rh)
        if not unsigned:
            positive, done = self.label("long_div_positive"), self.label("long_div_done")
            self.emit(f"    ZALS {ns}")
            if op == "/":
                self.emit(f"    XOR {ds}")
            self.emit(f"    BZ {positive}")
            self.load_wide(low, high)
            self.emit("    NEG")
            self.emit(f"    B {done}")
            self.emit(f"{positive}:")
            self.load_wide(low, high)
            self.emit(f"{done}:")
        else:
            self.load_wide(low, high)

    def word_shift(self, op, left, right, unsigned):
        count = self.temp()
        value = self.temp()
        loop, done = self.label("word_shift"), self.label("word_shift_done")
        self.emit(f"    ZALS {right}")
        self.emit("    ANDK 15")
        self.emit(f"    SACL {count}")
        self.emit(f"    LACL {left}")
        self.emit(f"    SACL {value}")
        self.emit(f"{loop}:")
        self.emit(f"    LACL {count}")
        self.emit(f"    BZ {done}")
        self.emit("    SUBK 1")
        self.emit(f"    SACL {count}")
        self.emit(f"    {'ZALS' if unsigned else 'LAC'} {value}")
        self.emit("    SFL" if op == "<<" else "    SFR")
        self.emit(f"    SACL {value}")
        self.emit(f"    B {loop}")
        self.emit(f"{done}:")
        self.emit(f"    {'ZALS' if unsigned else 'LAC'} {value}")

    def word_division(self, op, left, right, unsigned):
        # Fixed 16-step restoring division; the 32-bit ACC holds the trial remainder.
        numerator, divisor, quotient, remainder, count = [self.temp() for _ in range(5)]
        neg_left, neg_right = self.temp(), self.temp()
        for source, target, sign in ((left, numerator, neg_left), (right, divisor, neg_right)):
            self.emit("    LACK 0")
            self.emit(f"    SACL {sign}")
            self.emit(f"    {'ZALS' if unsigned else 'LAC'} {source}")
            if not unsigned:
                positive = self.label("div_positive")
                self.emit(f"    BGEZ {positive}")
                self.emit("    NEG")
                self.emit(f"    SACL {target}")
                self.emit("    LACK 1")
                self.emit(f"    SACL {sign}")
                self.emit(f"    ZALS {target}")
                self.emit(f"{positive}:")
            self.emit(f"    SACL {target}")
        loop, bit_zero, trial, reject, advance, done, nonzero = [self.label("div") for _ in range(7)]
        self.emit(f"    ZALS {divisor}")
        self.emit(f"    BNZ {nonzero}")
        trap = self.label("div_zero")
        self.emit(f"{trap}:")
        self.emit("    DINT")
        self.emit(f"    B {trap}")
        self.emit(f"{nonzero}:")
        self.emit("    LACK 0")
        self.emit(f"    SACL {quotient}")
        self.emit(f"    SACL {remainder}")
        self.emit("    LACK 16")
        self.emit(f"    SACL {count}")
        self.emit(f"{loop}:")
        self.emit(f"    ZALS {quotient}")
        self.emit("    SFL")
        self.emit(f"    SACL {quotient}")
        self.emit(f"    ZALS {numerator}")
        self.emit("    ANDK 32768")
        self.emit(f"    BZ {bit_zero}")
        self.emit(f"    ZALS {remainder}")
        self.emit("    SFL")
        self.emit("    ADDK 1")
        self.emit(f"    B {trial}")
        self.emit(f"{bit_zero}:")
        self.emit(f"    ZALS {remainder}")
        self.emit("    SFL")
        self.emit(f"{trial}:")
        self.emit(f"    SUBS {divisor}")
        self.emit(f"    BLZ {reject}")
        self.emit(f"    SACL {remainder}")
        self.emit(f"    ZALS {quotient}")
        self.emit("    ADDK 1")
        self.emit(f"    SACL {quotient}")
        self.emit(f"    B {advance}")
        self.emit(f"{reject}:")
        self.emit(f"    ADDS {divisor}")
        self.emit(f"    SACL {remainder}")
        self.emit(f"{advance}:")
        self.emit(f"    ZALS {numerator}")
        self.emit("    SFL")
        self.emit(f"    SACL {numerator}")
        self.emit(f"    LAC {count}")
        self.emit("    SUBK 1")
        self.emit(f"    SACL {count}")
        self.emit(f"    BNZ {loop}")
        target = quotient if op == "/" else remainder
        if not unsigned:
            self.emit(f"    LAC {neg_left}")
            if op == "/":
                self.emit(f"    XOR {neg_right}")
            positive = self.label("div_result_positive")
            self.emit(f"    BZ {positive}")
            self.emit(f"    ZALS {target}")
            self.emit("    NEG")
            self.emit(f"    B {done}")
            self.emit(f"{positive}:")
        self.emit(f"    {'ZALS' if unsigned else 'LAC'} {target}")
        self.emit(f"{done}:")

    def compare(self, op: str, left: str, right: str, unsigned: bool = False) -> None:
        true = self.label("cmp_true")
        done = self.label("cmp_done")
        branch = {
            "==": "BZ",
            "!=": "BNZ",
            "<": "BLZ",
            "<=": "BLEZ",
            ">": "BGZ",
            ">=": "BGEZ",
        }[op]
        self.emit(f"    {'ZALS' if unsigned else 'LACL'} {left}")
        self.emit(f"    {'SUBS' if unsigned else 'SUB'} {right}")
        self.emit(f"    {branch} {true}")
        self.emit("    LACK 0")
        self.emit(f"    B {done}")
        self.emit(f"{true}:")
        self.emit("    LACK 1")
        self.emit(f"{done}:")

    def index_symbol(self, expr: Index, func=None) -> str:
        if not isinstance(expr.index, Num):
            raise CompileError("dynamic array index needs address generation")

        idx = expr.index.value

        if expr.name in self.globals:
            if self.is_array(expr.name):
                ctype = self.global_types[expr.name]
                return f"{expr.name}_{idx * (2 if self.wide_type(ctype) else 1)}"
            return expr.name

        if func is None:
            return f"{expr.name}_{idx}"

        ctype = self.local_types.get(expr.name, CType())
        return f"{self.func_name(func)}_{expr.name}_{idx * (2 if self.wide_type(ctype) else 1)}"

    def logical(self, op: str, left: str, right: str) -> None:
        true = self.label("logic_true")
        false = self.label("logic_false")
        done = self.label("logic_done")
        if op == "&&":
            self.emit(f"    LACL {left}")
            self.emit(f"    BZ {false}")
            self.emit(f"    LACL {right}")
            self.emit(f"    BZ {false}")
            self.emit(f"    B {true}")
        else:
            self.emit(f"    LACL {left}")
            self.emit(f"    BNZ {true}")
            self.emit(f"    LACL {right}")
            self.emit(f"    BNZ {true}")
            self.emit(f"    B {false}")
        self.emit(f"{true}:")
        self.emit("    LACK 1")
        self.emit(f"    B {done}")
        self.emit(f"{false}:")
        self.emit("    LACK 0")
        self.emit(f"{done}:")


def reachable_program(program: Program, extra_edges=()) -> Program:
    """Prune uncalled functions for closed-world C executables only."""
    functions = {f.name: f for f in program.functions}
    if "main" not in functions:
        raise CompileError("function pruning requires main")
    def calls(node):
        if isinstance(node, Call):
            yield node.name
        if isinstance(node, InlineAsm):
            raise CompileError("function pruning does not support inline assembly")
        if dataclasses.is_dataclass(node):
            for field in dataclasses.fields(node):
                yield from calls(getattr(node, field.name))
        elif isinstance(node, (tuple, list)):
            for item in node:
                yield from calls(item)
        elif isinstance(node, dict):
            for item in node.values():
                yield from calls(item)
    # Reject opaque assembly even in a function that would otherwise be removed.
    edges = {name: set(calls(fn)) for name, fn in functions.items()}
    for caller, callee in extra_edges:
        edges.setdefault(caller, set()).add(callee)
    live = set()
    pending = ["main"]
    while pending:
        name = pending.pop()
        if name in live or name not in functions:
            continue
        live.add(name)
        pending.extend(edges[name] - live)
    return dataclasses.replace(program, functions=[f for f in program.functions if f.name in live])


def compile_source(source: str, stack_frames: bool = False, optimize: bool = False, stack_words: int | None = None, gc_functions: bool = False, report: dict | None = None, ssa_report: dict | None = None) -> str:
    if (report is not None or ssa_report is not None) and not (stack_frames and optimize):
        raise CompileError("allocation report requires --stack-frames and -O")
    tokens = tokenize(source)
    native_float = any(t.kind in {"float", "floatlit"} for t in tokens)
    if native_float and not stack_frames:
        raise CompileError("native float requires --stack-frames")
    if stack_words is None:
        stack_words = 512 if native_float else 256
    program = Parser(tokens).parse()
    if native_float and not any(f.name == "sf32_add" for f in program.functions):
        from c25cpp import Preprocessor
        root = Path(__file__).resolve().parent
        lib = Parser(tokenize(Preprocessor([root / "include"]).preprocess_file(root / "libc" / "c25softfloat.c"))).parse()
        existing = {f.name for f in program.functions}
        if existing.intersection(f.name for f in lib.functions):
            raise CompileError("native float runtime symbol collision")
        program.functions.extend(lib.functions)
        program.prototypes.update(lib.prototypes)
        program.return_types.update(lib.return_types)
    if gc_functions:
        if not stack_frames:
            raise CompileError("function pruning requires --stack-frames")
        edges = []
        if native_float:
            probe = CodeGen(stack_frames=True, stack_words=stack_words, optimize=optimize)
            probe.compile(program)
            edges = [(caller, callee) for caller, callee, _, _ in probe.frame_calls]
        program = reachable_program(program, edges)
    generator = CodeGen(stack_frames=stack_frames, stack_words=stack_words, optimize=optimize)
    asm = generator.compile(program)
    if report is not None:
        report.update({"format": "c25-allocation-v1", "functions": generator.allocation_report})
    if ssa_report is not None:
        ssa_report.update({"format": "c25-temporary-ssa-v1", "functions": generator.ssa_report})
    if optimize:
        from c25ir import MachineIR
        asm = MachineIR.parse(asm).optimize().assembly()
    return asm


def object_from_asm(name: str, asm: str) -> dict[str, object]:
    return {"format": "c25cc-obj-v1", "name": name, "asm": asm}


ASM_RE = re.compile(r"^\s*(?:(?P<label>[A-Za-z_][A-Za-z0-9_]*):)?\s*(?P<body>.*)$")


SINGLE_WORD_OPS = {
    "ABS": 0xCE1B,
    "APAC": 0xCE15,
    "BACC": 0xCE25,
    "CALA": 0xCE24,
    "CMPL": 0xCE27,
    "CNFD": 0xCE04,
    "CNFP": 0xCE05,
    "DINT": 0xCE01,
    "EINT": 0xCE00,
    "IDLE": 0xCE1F,
    "NEG": 0xCE23,
    "NOP": 0x5500,
    "PAC": 0xCE14,
    "POP": 0xCE1D,
    "PUSH": 0xCE1C,
    "RC": 0xCE30,
    "RET": 0xCE26,
    "RFSM": 0xCE36,
    "RHM": 0xCE38,
    "ROL": 0xCE34,
    "ROR": 0xCE35,
    "ROVM": 0xCE02,
    "RSXM": 0xCE06,
    "RTC": 0xCE32,
    "RTXM": 0xCE20,
    "RXF": 0xCE0C,
    "SC": 0xCE31,
    "SFL": 0xCE18,
    "SFR": 0xCE19,
    "SFSM": 0xCE37,
    "SHM": 0xCE39,
    "SOVM": 0xCE03,
    "SPAC": 0xCE16,
    "SSXM": 0xCE07,
    "STC": 0xCE33,
    "STXM": 0xCE21,
    "SXF": 0xCE0D,
    "TRAP": 0xCE1E,
    "ZAC": 0xCA00,
}

IMM8_OPS = {
    "ADDK": 0xCC00,
    "LACK": 0xCA00,
    "LDPK": 0xC800,
    "RPTK": 0xCB00,
    "ADRK": 0x7E00,
    "SBRK": 0x7F00,
    "SUBK": 0xCD00,
}

LONG_IMM_OPS = {
    "LRLK": 0xD000,
    "LALK": 0xD001,
    "ADLK": 0xD002,
    "SBLK": 0xD003,
    "ANDK": 0xD004,
    "ORK": 0xD005,
    "XORK": 0xD006,
}

SHIFTED_DIRECT_OPS = {
    "ADD": 0x0000,
    "SUB": 0x1000,
    "LAC": 0x2000,
    "LACL": 0x2000,
}

DIRECT_OPS = {
    "ADDC": 0x4300,
    "ADDH": 0x4800,
    "ADDS": 0x4900,
    "ADDT": 0x4A00,
    "AND": 0x4E00,
    "BITT": 0x5700,
    "DMOV": 0x5600,
    "LACT": 0x4200,
    "LDP": 0x5200,
    "LPH": 0x5300,
    "LST": 0x5000,
    "LST1": 0x5100,
    "LT": 0x3C00,
    "LTA": 0x3D00,
    "LTD": 0x3F00,
    "LTP": 0x3E00,
    "LTS": 0x5B00,
    "MPY": 0x3800,
    "MPYU": 0xCF00,
    "MPYA": 0x3A00,
    "MPYS": 0x3B00,
    "OR": 0x4D00,
    "POPD": 0x7A00,
    "PSHD": 0x5400,
    "RPT": 0x4B00,
    "SACL": 0x6000,
    "SACH": 0x6800,
    "SPH": 0x7D00,
    "SPL": 0x7C00,
    "SQRA": 0x3900,
    "SQRS": 0x5A00,
    "SST": 0x7800,
    "SST1": 0x7900,
    "SUBB": 0x4F00,
    "SUBC": 0x4700,
    "SUBH": 0x4400,
    "SUBS": 0x4500,
    "SUBT": 0x4600,
    "TBLR": 0x5800,
    "TBLW": 0x5900,
    "XOR": 0x4C00,
    "ZALH": 0x4000,
    "ZALR": 0x7B00,
    "ZALS": 0x4100,
}


class C25Assembler:
    def __init__(self, asm: str, data_base: int = 0):
        self.asm = asm
        self.data_base = data_base
        self.text: list[tuple[str, list[str]]] = []
        self.data_words: dict[str, int] = {}
        self.labels: dict[str, int] = {}
        self.data_labels: dict[str, int] = {}
        self.auto_data_words: list[str] = []
        self.data_relocs: dict[str, tuple[str, str]] = {}

    def data_image(self):
        """Words for contiguous data RAM beginning at data_base, after assemble()."""
        return [self.data_words[name] for name in sorted(self.data_words, key=self.data_labels.get)]

    def assemble(self) -> tuple[list[int], dict[str, int]]:
        if not 0 <= self.data_base <= 65535:
            raise CompileError("data base outside 16-bit address space")
        self.parse()
        if self.data_base + len(self.data_words) > 65536:
            raise CompileError("data image exceeds 16-bit address space")
        pc = 0
        for label, parts in self.text:
            if label:
                if label in self.labels:
                    raise CompileError(f"duplicate program label {label}")
                self.labels[label] = pc
            pc += self.width(parts)
            if pc > 65536:
                raise CompileError("program exceeds 16-bit address space")
        for label, (space, target) in self.data_relocs.items():
            self.data_words[label] = self.program_addr(target) if space == "P" else self.data_addr(target)
        words: list[int] = []
        for _, parts in self.text:
            encoded = self.encode(parts)
            if len(encoded) != self.width(parts):
                raise CompileError(f"instruction size mismatch: {parts}")
            words.extend(encoded)
        symbols = dict(self.data_labels)
        symbols.update(self.labels)
        return words, symbols

    def parse(self) -> None:
        section = "text"
        struct_prefix: str | None = None
        data_addr = self.data_base
        for raw in self.asm.splitlines():
            line = raw.split(";", 1)[0].strip()
            if not line:
                continue
            if line.startswith("."):
                directive = line.lower()
                if directive == ".endstruct":
                    if struct_prefix is None:
                        raise CompileError(f".endstruct without .struct: {raw}")
                    struct_prefix = None
                    continue
                if struct_prefix is not None:
                    raise CompileError(f"unsupported struct data directive: {raw}")
                section = "data" if directive == ".data" else "text" if directive == ".text" else section
                continue
            match = ASM_RE.match(line)
            if not match:
                raise CompileError(f"cannot parse assembly line: {raw}")
            label = match.group("label") or ""
            body = match.group("body").strip()
            if section == "data":
                body_l = body.lower()
                if body_l == ".struct":
                    if struct_prefix is not None:
                        raise CompileError(f"nested struct data is not supported: {raw}")
                    if not label:
                        raise CompileError(f"struct data needs a label: {raw}")
                    self.data_labels[label] = data_addr
                    struct_prefix = label
                    continue
                if not label or not body_l.startswith(".word"):
                    raise CompileError(f"unsupported data line: {raw}")
                operand = body.split(None, 1)[1].strip()
                data_label = f"{struct_prefix}_{label}" if struct_prefix else label
                reloc = re.fullmatch(r"([DP]):([A-Za-z_]\w*)", operand)
                if reloc:
                    self.data_relocs[data_label] = reloc.groups()
                    value = 0
                else:
                    value = self.imm(operand) & 0xFFFF
                if data_label in self.data_labels:
                    raise CompileError(f"duplicate data symbol {data_label}")
                self.data_labels[data_label] = data_addr
                self.data_words[data_label] = value
                data_addr += 1
            elif body:
                parts = self.parts(body)
                if len(parts) >= 3 and parts[0].upper() == "LAR" and self.is_immediate(parts[2]):
                    scratch = f"__lar_imm_tmp_{len(self.auto_data_words)}"
                    self.auto_data_words.append(scratch)
                    parts.append(scratch)
                self.text.append((label, parts))
            elif label:
                self.text.append((label, []))
        for name in self.auto_data_words:
            if name in self.data_labels:
                raise CompileError(f"auto data symbol collision: {name}")
            self.data_labels[name] = data_addr
            self.data_words[name] = 0
            data_addr += 1
        if struct_prefix is not None:
            raise CompileError(f".struct {struct_prefix} missing .endstruct")

    def parts(self, body: str) -> list[str]:
        return [part.strip() for part in re.split(r"[\s,]+", body) if part.strip()]

    def width(self, parts: list[str]) -> int:
        if not parts:
            return 0
        op = parts[0].upper()
        if op in BRANCH_OPS or op == "CALL":
            return 2
        if op in LONG_IMM_OPS:
            return 2
        if op in SINGLE_WORD_OPS or op in IMM8_OPS or op in {"SPM", "FORT", "CMPR", "MPYK"}:
            return 1
        if op in {"IN", "OUT", "BIT", "MAC", "MACD", "BLKP", "BLKD"}:
            if len(parts) < 3:
                return 1
            idx = 2 if op in {"MAC", "MACD", "BLKP", "BLKD"} else 1
            return (1 if parts[idx].startswith("*") else 2) + (1 if idx == 2 else 0)
        if op in SHIFTED_DIRECT_OPS or op in DIRECT_OPS:
            if parts[1].startswith("*"):
                return 1
            return 2
        if op in {"LAR", "SAR"}:
            if parts[2].startswith("*"):
                return 1
            if op == "LAR" and len(parts) >= 4:
                return len([0xD001, self.value(parts[2]) & 0xFFFF]) + len(self.direct(0x6000, parts[3])) + len(self.direct(0x3000 | (self.ar(parts[1]) << 8), parts[3]))
            return 2
        if op == "LARK":
            return 1
        return 1

    def encode(self, parts: list[str]) -> list[int]:
        if not parts:
            return []
        op = parts[0].upper()
        if op in SINGLE_WORD_OPS:
            return [SINGLE_WORD_OPS[op]]
        if op in IMM8_OPS:
            value = self.imm(parts[1])
            if op == "LDPK":
                if not 0 <= value <= 511:
                    raise CompileError("LDPK page out of range")
                return [0xC800 | value]
            if op in {"ADRK", "SBRK"} and not 0 <= value <= 255:
                raise CompileError(f"{op} immediate out of range")
            return [IMM8_OPS[op] | (value & 0xFF)]
        if op in LONG_IMM_OPS:
            if op == "LRLK":
                if len(parts) < 3:
                    raise CompileError("LRLK syntax: LRLK ARn, value")
                return [LONG_IMM_OPS[op] | (self.ar(parts[1]) << 8), self.value(parts[2]) & 0xFFFF]
            shift = self.imm(parts[2]) & 0xF if len(parts) >= 3 else 0
            return [LONG_IMM_OPS[op] | (shift << 8), self.value(parts[1]) & 0xFFFF]
        if op in {"SPM", "FORT", "CMPR", "MPYK"}:
            value = self.imm(parts[1])
            ranges = {"SPM": (0, 3, 0xCE08), "FORT": (0, 1, 0xCE0E),
                      "CMPR": (0, 3, 0xCE50), "MPYK": (-4096, 4095, 0xA000)}
            lo, hi, base = ranges[op]
            if not lo <= value <= hi:
                raise CompileError(f"{op} immediate out of range")
            return [base | (value & (0x1FFF if op == "MPYK" else 3))]
        if op in {"IN", "OUT"}:
            base = 0x8000 if op == "IN" else 0xE000
            if len(parts) == 2:
                return [base | (self.port(parts[1]) << 8)]
            if len(parts) in (3, 4):
                return self.direct(base | (self.port(parts[2]) << 8), parts[1],
                                   parts[3] if len(parts) == 4 else None)
            raise CompileError(f"{op} syntax: {op} data, port[, ARn]")
        if op == "BIT":
            bit = self.imm(parts[2])
            if not 0 <= bit <= 15:
                raise CompileError("BIT index out of range")
            return self.direct(0x9000 | (bit << 8), parts[1],
                               parts[3] if len(parts) > 3 else None)
        if op in {"MAC", "MACD", "BLKP", "BLKD"}:
            base = {"MAC": 0x5D00, "MACD": 0x5C00, "BLKP": 0xFC00, "BLKD": 0xFD00}[op]
            source = self.value(parts[1]) if op == "BLKD" else self.program_addr(parts[1])
            return self.direct(base, parts[2], parts[3] if len(parts) > 3 else None) + [source & 65535]
        if op in SHIFTED_DIRECT_OPS:
            shift = 0
            next_ar = None
            if len(parts) >= 3:
                if parts[2].upper() in C25_REGS:
                    next_ar = parts[2]
                else:
                    shift = self.imm(parts[2]) & 0xF
                    next_ar = parts[3] if len(parts) >= 4 else None
            return self.direct(SHIFTED_DIRECT_OPS[op] | (shift << 8), parts[1], next_ar)
        if op in DIRECT_OPS and op not in {"SACL", "SACH"}:
            next_ar = parts[2] if len(parts) >= 3 else None
            return self.direct(DIRECT_OPS[op], parts[1], next_ar)
        if op == "LARK":
            if len(parts) != 3:
                raise CompileError("LARK syntax: LARK ARn, value")
            return [0xC000 | (self.ar(parts[1]) << 8) | (self.imm(parts[2]) & 0xFF)]
        if op == "LAR":
            if len(parts) >= 4:
                scratch = parts[3]
                return [
                    0xD001,
                    self.value(parts[2]) & 0xFFFF,
                    *self.direct(0x6000, scratch),
                    *self.direct(0x3000 | (self.ar(parts[1]) << 8), scratch),
                ]
            return self.direct(0x3000 | (self.ar(parts[1]) << 8), parts[2])
        if op == "SAR":
            return self.direct(0x7000 | (self.ar(parts[1]) << 8), parts[2])
        if op == "SACH":
            if len(parts) == 2:
                return self.direct(0x6800, parts[1])
            if len(parts) == 3:
                s = self.imm(parts[2]) & 0x7
                return self.direct(0x6800 | (s << 8), parts[1])
            raise ValueError("SACH syntax: SACH addr or SACH addr, shift")
        if op == "SACL":
            if len(parts) == 2:
                return self.direct(0x6000, parts[1])
            if len(parts) == 3:
                s = self.imm(parts[2]) & 0x7
                return self.direct(0x6000 | (s << 8), parts[1])
            raise ValueError("SACL syntax: SACL addr or SACL addr, shift")
        if op == "LARP":
            return [0x5588 | self.ar(parts[1])]
        if op == "MAR":
            mode = parts[1].upper()
            next_ar = self.ar(parts[2]) if len(parts) >= 3 else None
            return [0x5500 | self.indirect_mode(mode, next_ar)]
        if op in BRANCH_OPS:
            return [BRANCH_OPS[op], self.program_addr(parts[1])]
        if op == "CALL":
            return [0xFE80, self.program_addr(parts[1])]
        raise CompileError(f"binary backend does not support instruction {op}")

    def indirect_mode(self, mode: str, next_ar: int | None = None) -> int:
        modes = {
            "*":     0x80,
            "*-":    0x90,
            "*+":    0xA0,
            "*BR0-": 0xC0,
            "*0-":   0xD0,
            "*0+":   0xE0,
            "*BR0+": 0xF0,
        }

        if mode not in modes:
            raise CompileError(f"unsupported indirect mode {mode}")

        value = modes[mode]

        if next_ar is not None:
            value |= 0x08 | (next_ar & 0x7)

        return value
    
    def direct(self, base: int, sym: str, next_ar: str | None = None) -> list[int]:
        if sym.startswith("*"):
            next_ar_num = self.ar(next_ar) if next_ar is not None else None
            return [base | self.indirect_mode(sym.upper(), next_ar_num)]
        addr = self.value(sym)
        words: list[int] = []
        if not 0 <= addr <= 0xFFFF:
            raise CompileError(f"data address out of range: {sym}")
        page = addr >> 7
        words.append(0xC800 | page)
        words.append(base | (addr & 0x7F))
        return words

    def data_page(self, sym: str) -> int:
        return self.value(sym) >> 7

    def data_addr(self, sym: str) -> int:
        if sym not in self.data_labels:
            raise CompileError(f"unknown data symbol {sym}")
        return self.data_labels[sym]

    def program_addr(self, sym: str) -> int:
        if self.is_immediate(sym):
            value = self.imm(sym)
            if not 0 <= value <= 65535:
                raise CompileError("program address out of range")
            return value
        if sym not in self.labels:
            raise CompileError(f"unknown program label {sym}")
        return self.labels[sym] & 0xFFFF

    def imm(self, value: str) -> int:
        text = value.strip()
        if re.fullmatch(r"[0-9A-Fa-f]+[Hh]", text):
            return int(text[:-1], 16)
        return int(text, 0)

    def is_immediate(self, value: str) -> bool:
        try:
            self.imm(value)
            return True
        except ValueError:
            return False

    def value(self, value: str) -> int:
        if value in self.data_labels:
            return self.data_addr(value)
        try:
            return self.imm(value)
        except ValueError:
            raise CompileError(f"unknown data symbol {value}") from None

    def ar(self, value: str) -> int:
        reg = value.upper()
        if reg not in C25_REGS:
            raise CompileError(f"expected AR0..AR7, got {value}")
        return C25_REGS[reg]

    def port(self, value: str) -> int:
        port = value.upper()
        if port in C25_PORTS:
            return C25_PORTS[port]
        return self.imm(value) & 0xF


BRANCH_OPS = {
    "B": 0xFF80,
    "BANZ": 0xFB80,
    "BBNZ": 0xF980,
    "BBZ": 0xF880,
    "BC": 0x5E80,
    "BGEZ": 0xF480,
    "BGZ": 0xF180,
    "BIOZ": 0xFA80,
    "BLEZ": 0xF280,
    "BLZ": 0xF380,
    "BNC": 0x5F80,
    "BNV": 0xF780,
    "BNZ": 0xF580,
    "BV": 0xF080,
    "BZ": 0xF680,
}


def words_to_bytes(words: list[int], endian: str) -> bytes:
    byteorder = "little" if endian == "little" else "big"
    return b"".join((word & 0xFFFF).to_bytes(2, byteorder) for word in words)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Compile a practical C subset to TMS320C25 assembly, object, or binary.")
    ap.add_argument("input", type=Path, help="input .c file")
    ap.add_argument("-o", "--output", type=Path, help="output assembly file")
    ap.add_argument("--emit", choices=("asm", "obj", "bin", "ir"), help="output kind; defaults from extension")
    ap.add_argument("--endian", choices=("big", "little"), default="big", help="16-bit word byte order for --emit bin")
    ap.add_argument("--data-base", type=lambda s: int(s, 0), default=0, help="first data-memory address for variables")
    ap.add_argument("--map", type=Path, help="write symbol map for binary output")
    ap.add_argument("--data-image", type=Path, help="write initialized data-memory words separately")
    ap.add_argument("--stack-frames", action="store_true", help="experimental AR2-relative software stack ABI")
    ap.add_argument("--stack-words", type=int, default=None, help="software stack capacity in target words")
    ap.add_argument("-O", "-O1", dest="optimize", action="store_true", help="conservative machine IR optimization")
    ap.add_argument("--ssa-report", type=Path, help="write per-function temporary SSA JSON")
    ap.add_argument("--allocation-report", type=Path, help="write register allocation diagnostics JSON")
    ap.add_argument("--obj-v2", action="store_true", help="emit binary relocatable JSON object")
    args = ap.parse_args(argv)
    try:
        report = {} if args.allocation_report else None
        ssa_report = {} if args.ssa_report else None
        asm = compile_source(args.input.read_text(encoding="utf-8"), stack_frames=args.stack_frames, optimize=args.optimize, stack_words=args.stack_words, report=report, ssa_report=ssa_report)
        if args.ssa_report:
            args.ssa_report.write_text(json.dumps(ssa_report, indent=2) + "\n", encoding="utf-8")
        if args.allocation_report:
            args.allocation_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if args.emit:
            emit = args.emit
        elif args.output and args.output.suffix.lower() == ".bin":
            emit = "bin"
        elif args.output and args.output.suffix.lower() == ".obj":
            emit = "obj"
        else:
            emit = "asm"
        if args.data_image and emit != "bin":
            raise CompileError("--data-image requires binary output")
        if emit == "ir":
            from c25ir import MachineIR
            obj = json.dumps(MachineIR.parse(asm).export(), indent=2)
            if args.output:
                args.output.write_text(obj + "\n", encoding="utf-8")
            else:
                print(obj)
            return 0
        if emit == "obj":
            if args.obj_v2:
                from c25obj import build_object
                obj = json.dumps(build_object(args.input.stem, asm), indent=2)
            else:
                obj = json.dumps(object_from_asm(args.input.stem, asm), indent=2)
            if args.output:
                args.output.write_text(obj + "\n", encoding="utf-8")
            else:
                print(obj)
            return 0
        if emit == "bin":
            assembler = C25Assembler(asm, args.data_base)
            words, symbols = assembler.assemble()
            output = words_to_bytes(words, args.endian)
            if args.data_image:
                args.data_image.write_bytes(words_to_bytes(assembler.data_image(), args.endian))
            if args.map:
                map_lines = [
                    *(f"P:{name} 0x{addr:04X}" for name, addr in sorted(assembler.labels.items())),
                    *(f"D:{name} 0x{addr:04X}" for name, addr in sorted(assembler.data_labels.items())),
                ]
                args.map.write_text(
                    "\n".join(map_lines) + "\n",
                    encoding="utf-8",
                )
            if args.output:
                args.output.write_bytes(output)
            else:
                sys.stdout.buffer.write(output)
            return 0
    except (CompileError, ValueError, OSError) as exc:
        print(f"c25cc: error: {exc}", file=sys.stderr)
        return 1
    if args.output:
        args.output.write_text(asm, encoding="utf-8")
    else:
        print(asm, end="")
    return 0


if __name__ == "__main__":
    # Avoid importing a second copy of CompileError when loading c25obj.
    sys.modules.setdefault("c25cc", sys.modules[__name__])
    raise SystemExit(main(sys.argv[1:]))
