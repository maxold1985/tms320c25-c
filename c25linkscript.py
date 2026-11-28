"""Restricted GNU-ld-style scripts for C25 Harvard program/data images.

Addresses and lengths are 16-bit DSP words, not host bytes. The object format
has exactly two sections; scripts place them, not arbitrary input sections.
"""
from dataclasses import dataclass
from pathlib import Path
import re
import json
from c25cc import CompileError

TOKEN = re.compile(r"\s+|/\*[\s\S]*?\*/|//[^\n]*|#[^\n]*|0[xX][0-9a-fA-F]+[kKmM]?|\d+[kKmM]?|[A-Za-z_][A-Za-z_0-9]*|\.[A-Za-z_][A-Za-z_0-9]*(?:\.\*)?|"(?:[^"\\\\]|\\\\.)*"|==|!=|<=|>=|&&|\\|\\||[{}():;,>*=+\\-/<]|.")
NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")
NUMBER = re.compile(r"(0[xX][0-9a-fA-F]+|\d+)([kKmM]?)\Z")


@dataclass(frozen=True)
class Region:
    name: str
    origin: int
    length: int
    attributes: str = ""


@dataclass(frozen=True)
class Section:
    name: str
    region: Region
    base: int


@dataclass(frozen=True)
class LinkScript:
    regions: dict
    sections: dict
    entry: str | None
    provides: tuple = ()
    assertions: tuple = ()

    @property
    def program_base(self):
        return self.sections[".text"].base

    @property
    def data_base(self):
        return self.sections[".data"].base

    def validate(self, words, data, labels):
        for name, size in ((".text", len(words)), (".data", len(data))):
            sec = self.sections[name]
            available = sec.region.origin + sec.region.length - sec.base
            if size > available:
                raise CompileError(f"{name} overflow in {sec.region.name}: {size} words, capacity {available}")
        if self.entry is not None:
            if self.entry not in labels:
                raise CompileError(f"ENTRY symbol not defined in program space: {self.entry}")
            addr = labels[self.entry]
            if not self.program_base <= addr < self.program_base + len(words):
                raise CompileError("ENTRY is outside program image")
            return addr
        return None

    def resolve(self, sizes, globals_):
        """Resolve script symbols after section sizing, before relocation."""
        symbols = dict(globals_)
        region_spaces = {self.sections[".text"].region.name:"P",
                         self.sections[".data"].region.name:"D"}

        def evaluate(node):
            op, *args = node
            if op == "number":
                return args[0], None
            if op == "symbol":
                found = [(v,space) for (space,name),v in symbols.items() if name == args[0]]
                if len(found) != 1:
                    raise CompileError(f"unknown or ambiguous linker symbol {args[0]}")
                return found[0]
            if op in {"ORIGIN","LENGTH"}:
                name = args[0]
                if name not in self.regions:
                    raise CompileError(f"unknown memory region {name}")
                region = self.regions[name]
                return (region.origin, region_spaces.get(name)) if op == "ORIGIN" else (region.length,None)
            if op in {"ADDR","SIZEOF"}:
                name = args[0]
                if name not in self.sections:
                    raise CompileError(f"unknown output section {name}")
                return (self.sections[name].base, "P" if name == ".text" else "D") if op == "ADDR" else (sizes[name],None)
            if op == "ALIGN":
                value,space = evaluate(args[0])
                align,typ = evaluate(args[1])
                if typ or align <= 0 or align & (align-1):
                    raise CompileError("ALIGN requires a positive power of two")
                return (value+align-1)&-align,space
            left,ls = evaluate(args[0])
            right,rs = evaluate(args[1])
            if op in {"+","-"}:
                if op == "+":
                    if ls and rs:
                        raise CompileError("cannot add two linker addresses")
                    return left+right,ls or rs
                if rs and ls != rs:
                    raise CompileError("cannot subtract different address spaces")
                return left-right, None if rs else ls
            if op in {"*","/"}:
                if ls or rs:
                    raise CompileError("cannot multiply or divide linker addresses")
                if op == "/" and right == 0:
                    raise CompileError("division by zero in linker expression")
                return (left*right if op=="*" else left//right),None
            if op in {"==","!=","<","<=",">",">="}:
                if ls and rs and ls != rs:
                    raise CompileError("cannot compare different address spaces")
                return int({"==":left==right,"!=":left!=right,"<":left<right,
                            "<=":left<=right,">":left>right,">=":left>=right}[op]),None
            if op == "&&":
                return int(bool(left) and bool(right)),None
            if op == "||":
                return int(bool(left) or bool(right)),None
            raise CompileError(f"unsupported linker expression {op}")

        added = {}
        for name,expr in self.provides:
            value,space = evaluate(expr)
            if space is None:
                raise CompileError(f"PROVIDE({name}) requires a program or data address expression")
            key = (space,name)
            if key in symbols:
                continue
            if not 0 <= value <= 65535:
                raise CompileError(f"linker symbol {name} outside 16-bit address space")
            symbols[key] = added[key] = value
        for expr,message in self.assertions:
            value,_ = evaluate(expr)
            if not value:
                raise CompileError(f"linker ASSERT: {message}")
        return added

    def check_bases(self, program_base, data_base):
        if program_base is not None and program_base != self.program_base:
            raise CompileError("--program-base conflicts with linker script")
        if data_base is not None and data_base != self.data_base:
            raise CompileError("--data-base conflicts with linker script")


class Parser:
    def __init__(self, source, filename):
        self.filename = filename
        self.tokens = [(m.group(),source.count("\n",0,m.start())+1)
                       for m in TOKEN.finditer(source)
                       if not m.group().isspace() and not m.group().startswith(("/*","//","#"))]
        self.i = 0

    def peek(self):
        return self.tokens[self.i][0] if self.i < len(self.tokens) else ""

    def error(self, msg):
        line = self.tokens[min(self.i,len(self.tokens)-1)][1] if self.tokens else 1
        raise CompileError(f"{self.filename}:{line}: {msg}")

    def take(self):
        t = self.peek()
        if not t:
            self.error("unexpected end of linker script")
        self.i += 1
        return t

    def accept(self, t):
        if self.peek() == t:
            self.i += 1
            return True
        return False

    def expect(self, t):
        if not self.accept(t):
            self.error(f"expected {t!r}, got {self.peek()!r}")

    def name(self):
        if not NAME.fullmatch(self.peek()):
            self.error("expected identifier")
        return self.take()

    def number(self):
        m = NUMBER.fullmatch(self.peek())
        if not m:
            self.error("expected integer word address or length")
        self.take()
        raw,suffix = m.groups()
        return int(raw,16 if raw.lower().startswith("0x") else 10) * {"":1,"k":1024,"m":1048576}[suffix.lower()]

    def expression(self, minimum=0):
        if self.accept("("):
            left = self.expression()
            self.expect(")")
        elif NUMBER.fullmatch(self.peek()):
            left = ("number",self.number())
        else:
            name = self.name()
            if name in {"ORIGIN","LENGTH","ADDR","SIZEOF","ALIGN"}:
                self.expect("(")
                if name == "ALIGN":
                    a = self.expression()
                    self.expect(",")
                    b = self.expression()
                    left = (name,a,b)
                else:
                    left = (name,self.take() if name in {"ADDR","SIZEOF"} else self.name())
                self.expect(")")
            else:
                left = ("symbol",name)
        precedence = {"||":1,"&&":2,"==":3,"!=":3,"<":4,"<=":4,">":4,">=":4,
                      "+":5,"-":5,"*":6,"/":6}
        while self.peek() in precedence and precedence[self.peek()] >= minimum:
            op = self.take()
            right = self.expression(precedence[op]+1)
            left = (op,left,right)
        return left

    def memory(self):
        regions = {}
        self.expect("{")
        while not self.accept("}"):
            name = self.name()
            attrs = ""
            if self.accept("("):
                attrs = self.name()
                if any(c not in "rwx" for c in attrs):
                    self.error("only r/w/x memory attributes are supported")
                self.expect(")")
            self.expect(":")
            self.expect("ORIGIN")
            self.expect("=")
            origin = self.number()
            self.expect(",")
            self.expect("LENGTH")
            self.expect("=")
            length = self.number()
            self.accept(";")
            if name in regions:
                self.error(f"duplicate memory region {name}")
            if not 0 <= origin <= 65535 or not 1 <= length <= 65536-origin:
                self.error(f"region {name} exceeds 16-bit word address space")
            regions[name] = Region(name,origin,length,attrs)
        return regions

    def placements(self):
        specs = {}
        self.expect("{")
        while not self.accept("}"):
            sec = self.take()
            if sec not in {".text",".data"} or sec in specs:
                self.error(f"unsupported or duplicate output section {sec}")
            align = 1
            if self.accept("ALIGN"):
                self.expect("(")
                align = self.number()
                self.expect(")")
                if align <= 0 or align & (align-1):
                    self.error("section ALIGN must be a positive power of two")
                base = None
            else:
                base = None if self.peek()==":" else self.number()
            self.expect(":")
            self.expect("{")
            selectors = []
            while not self.accept("}"):
                self.expect("*")
                self.expect("(")
                while not self.accept(")"):
                    selectors.append(self.take())
                self.accept(";")
            allowed = {sec, sec+".*"}
            if sec == ".data":
                allowed |= {".rodata",".rodata.*",".bss",".bss.*","COMMON"}
            if sec not in selectors or any(x not in allowed for x in selectors):
                self.error(f"{sec} requires its own input selector; unsupported input section")
            self.expect(">")
            specs[sec] = (self.name(),base,align)
            self.accept(";")
        return specs

    def parse(self):
        regions = specs = None
        entry = None
        provides, assertions = [], []
        while self.peek():
            directive = self.take()
            if directive == "MEMORY" and regions is None:
                regions = self.memory()
            elif directive == "SECTIONS" and specs is None:
                specs = self.placements()
            elif directive == "ENTRY" and entry is None:
                self.expect("(")
                entry = self.name()
                self.expect(")")
            elif directive == "PROVIDE":
                self.expect("(")
                name = self.name()
                self.expect("=")
                expr = self.expression()
                self.expect(")")
                if any(n == name for n,_ in provides):
                    self.error(f"duplicate PROVIDE symbol {name}")
                provides.append((name,expr))
            elif directive == "ASSERT":
                self.expect("(")
                expr = self.expression()
                self.expect(",")
                try:
                    message = json.loads(self.take())
                except ValueError:
                    self.error("ASSERT requires a quoted message")
                if not isinstance(message,str):
                    self.error("ASSERT requires a quoted message")
                self.expect(")")
                assertions.append((expr,message))
            else:
                self.error(f"unsupported or duplicate directive {directive}")
            self.accept(";")
        if not regions or specs is None or set(specs) != {".text",".data"}:
            self.error("MEMORY and both .text/.data placements are required")
        sections = {}
        for sec,(name,base,align) in specs.items():
            if name not in regions:
                self.error(f"unknown region {name}")
            region = regions[name]
            base = (region.origin+align-1)&-align if base is None else base
            if not region.origin <= base < region.origin+region.length:
                self.error(f"{sec} base outside {name}")
            sections[sec] = Section(sec,region,base)
        if sections[".text"].region.name == sections[".data"].region.name:
            self.error("use separate program and data regions (Harvard architecture)")
        return LinkScript(regions,sections,entry,tuple(provides),tuple(assertions))


def read_script(path):
    path = Path(path)
    return Parser(path.read_text(encoding="utf-8"),str(path)).parse()
