"""Structured low-level C25 IR, with conservative machine-level optimization."""
from __future__ import annotations
from dataclasses import dataclass, asdict
import re

BRANCH = {"B", "BZ", "BNZ", "BGZ", "BGEZ", "BLZ", "BLEZ", "BV", "BNV",
          "BC", "BNC", "BBZ", "BBNZ", "BIOZ", "BANZ"}
TERMINATORS = BRANCH | {"RET", "BACC", "TRAP", "IDLE"}
LABEL = re.compile(r"^([A-Za-z_]\w*):\s*(.*)$")


@dataclass
class Instruction:
    section: str
    label: str = ""
    op: str = ""
    operands: tuple[str, ...] = ()

    def render(self):
        prefix = self.label + ": " if self.label else ""
        body = self.op + (" " + ", ".join(self.operands) if self.operands else "")
        if not self.label and self.op and not self.op.startswith("."):
            prefix = "    "
        return (prefix + body).rstrip()


class MachineIR:
    def __init__(self, instructions):
        self.instructions = instructions

    @classmethod
    def parse(cls, asm):
        section, records = "text", []
        for raw in asm.splitlines():
            line = raw.split(";", 1)[0].strip()
            if not line:
                continue
            if line in {".text", ".data"}:
                section = line[1:]
            m = LABEL.match(line)
            label, body = m.groups() if m else ("", line)
            op, _, operands = body.partition(" ")
            if "\t" in op:
                op, _, tail = op.partition("\t")
                operands = tail + (" " + operands if operands else "")
            args = tuple(x for x in re.split(r"[\s,]+", operands.strip()) if x)
            records.append(Instruction(section, label, op.upper() if op and not op.startswith(".") else op, args))
        return cls(records)

    def assembly(self):
        return "\n".join(x.render() for x in self.instructions) + "\n"

    def blocks(self):
        blocks, current = [], []
        def flush():
            if current:
                blocks.append(list(current))
                current.clear()
        for idx, r in enumerate(self.instructions):
            if r.section != "text" or r.op.startswith("."):
                flush()
                continue
            if r.label and current and any(self.instructions[k].op for k in current):
                flush()
            current.append(idx)
            if r.op in TERMINATORS or r.op == "CALL":
                flush()
        flush()
        labelmap = {self.instructions[k].label: i for i,b in enumerate(blocks)
                    for k in b if self.instructions[k].label}
        result = []
        for i, b in enumerate(blocks):
            last = self.instructions[b[-1]]
            successors = []
            if last.op in BRANCH and last.operands and last.operands[0] in labelmap:
                successors.append(labelmap[last.operands[0]])
            if last.op not in {"B", "RET", "BACC", "TRAP", "IDLE"} and i + 1 < len(blocks):
                successors.append(i + 1)
            result.append({"id": i, "instructions": b, "successors": sorted(set(successors))})
        return result

    def export(self):
        return {"format": "c25-machine-ir-v1",
                "instructions": [asdict(x) for x in self.instructions],
                "blocks": self.blocks()}

    def optimize(self):
        # Repetition changes the meaning of the following instruction; disable
        # all rewriting in modules containing RPT or RPTK.
        if any(x.op in {"RPT", "RPTK"} for x in self.instructions):
            return self
        records = []
        for i, r in enumerate(self.instructions):
            prev = records[-1] if records else None
            # Redundant ARP selection without address modification.
            if (not r.label and prev and not prev.label and r.section == prev.section == "text"
                and r.op == prev.op == "MAR" and r.operands == prev.operands
                and len(r.operands) == 2 and r.operands[0] == "*"):
                continue
            # B without auxiliary update to the immediately following label.
            if (not r.label and r.op == "B" and len(r.operands) == 1
                and i + 1 < len(self.instructions)
                and self.instructions[i+1].label == r.operands[0]
                and self.instructions[i+1].section == "text"):
                continue
            records.append(r)
        return MachineIR(records)
