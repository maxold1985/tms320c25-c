"""Allocate compiler-generated word temporaries before frame lowering.

Named objects and address-taken temporaries retain distinct storage.
AR4..AR7 are caller-clobbered; only temporaries dead across all calls
can be assigned to them. Frame colors share slots, never object addresses.
"""
import re
from itertools import combinations

TEMP = re.compile(r"__tmp_\d+\Z")
BRANCH = {"B", "BZ", "BNZ", "BGZ", "BGEZ", "BLZ", "BLEZ", "BV", "BNV",
          "BC", "BNC", "BBZ", "BBNZ", "BIOZ", "BANZ"}
STOP = {"RET", "BACC", "TRAP", "IDLE"}
MEMORY = {"LAC", "LACL", "LALK", "SACL", "SACH", "ADD", "SUB", "AND", "OR",
          "XOR", "MPY", "MPYU", "LT", "LAR", "SAR", "ZALS", "SUBS", "ADDS",
          "IN", "OUT"}
WRITES = {"SACL", "SACH", "SAR", "IN"}


def analyze(lines, candidates, frame_calls):
    candidates = set(candidates)
    uses, defs, succ = [], [], []
    labels = {}
    calls = set()
    pinned = set()
    for i, line in enumerate(lines):
        line = line.strip()
        if line.endswith(":"):
            labels[line[:-1]] = i
        match = re.fullmatch(r"; __abi_call_(\d+)", line)
        use, define = set(), set()
        if match:
            calls.add(i)
            use.update(frame_calls[int(match.group(1))][3])
        else:
            parts = re.split(r"[\s,]+", line.split(";", 1)[0].strip())
            op = parts[0]
            index = 2 if op in {"LAR", "SAR"} else 1
            refs = set(parts) & candidates
            if refs:
                if op not in MEMORY or len(parts) <= index or refs != {parts[index]} or op == "LALK":
                    pinned.update(refs)
                    use.update(refs)
                elif op in WRITES:
                    define.update(refs)
                else:
                    use.update(refs)
            if op in {"CALL", "CALA"}:
                calls.add(i)
        uses.append(use & candidates)
        defs.append(define & candidates)
    for i, line in enumerate(lines):
        parts = re.split(r"[\s,]+", line.strip().split(";", 1)[0].strip())
        op = parts[0]
        targets = []
        if op in BRANCH:
            if len(parts) < 2 or parts[1] not in labels:
                # Unknown control flow: do not coalesce any temporary.
                pinned.update(candidates)
            else:
                targets.append(labels[parts[1]])
        if op not in STOP | {"B"} and i+1 < len(lines):
            targets.append(i+1)
        succ.append(targets)
    live_in = [set() for _ in lines]
    live_out = [set() for _ in lines]
    changed = True
    while changed:
        changed = False
        for i in reversed(range(len(lines))):
            out = set().union(*(live_in[j] for j in succ[i]))
            inc = uses[i] | (out - defs[i])
            if out != live_out[i] or inc != live_in[i]:
                live_out[i], live_in[i] = out, inc
                changed = True
    graph = {t: set() for t in candidates-pinned}
    for i in range(len(lines)):
        for group in (live_in[i], live_out[i], live_out[i] | defs[i]):
            for a,b in combinations(sorted(group & graph.keys()), 2):
                graph[a].add(b)
                graph[b].add(a)
    across_calls = set().union(*(live_out[i] for i in calls))
    return graph, pinned, across_calls, live_in, live_out


def allocate(lines, candidates, frame_calls, registers=("AR4","AR5","AR6","AR7")):
    graph, pinned, across_calls, _, _ = analyze(lines, candidates, frame_calls)
    assigned = {}
    spills = {}
    # High-degree values first, stable ordering.
    order = sorted(graph, key=lambda n: (-len(graph[n]), int(n.split("_")[-1])))
    for name in order:
        used = {assigned[n] for n in graph[name] if n in assigned}
        if name not in across_calls:
            for reg in registers:
                if reg not in used:
                    assigned[name] = reg
                    break
        if name not in assigned:
            used_colors = {spills[n] for n in graph[name] if n in spills}
            color = 0
            while color in used_colors:
                color += 1
            spills[name] = color
    return assigned, spills, pinned

def allocation_report(lines, candidates, frame_calls, assigned, spills, pinned):
    graph, _, across_calls, live_in, live_out = analyze(lines, candidates, frame_calls)
    return {
        "temporaries": len(candidates),
        "register_temporaries": len(assigned),
        "spill_temporaries": len(spills),
        "spill_words": max(spills.values(), default=-1) + 1,
        "pinned_temporaries": sorted(pinned),
        "live_across_calls": sorted(across_calls),
        "registers": dict(sorted(assigned.items())),
        "spill_colors": dict(sorted(spills.items())),
        "interference": {name: sorted(neighbors) for name, neighbors in sorted(graph.items())},
        "peak_live_words": max((len(live) for live in live_in+live_out), default=0)
    }
