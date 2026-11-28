"""SSA analysis for non-address-taken compiler word temporaries.

The accumulator, named C objects, memory, and flags remain in machine form.
SSA is an analysis overlay; Phi nodes are not emitted as target instructions.
"""
import re
from c25alloc import BRANCH, STOP, MEMORY, WRITES, TEMP, analyze


def build_ssa(lines, candidates, frame_calls):
    candidates = set(candidates)
    if not lines:
        return {"blocks": [], "loops": [], "values": {}, "replacements": {}}
    _, pinned, _, _, _ = analyze(lines, candidates, frame_calls)
    variables = candidates - pinned
    parts = [re.split(r"[\s,]+", line.strip().split(";", 1)[0].strip()) for line in lines]
    labels = {p[0][:-1]: i for i,p in enumerate(parts) if p[0].endswith(":")}
    leaders = {0, *labels.values()}
    for i,p in enumerate(parts):
        if p[0] in BRANCH | STOP and i+1 < len(lines):
            leaders.add(i+1)
    starts = sorted(leaders)
    blocks = [list(range(a,b)) for a,b in zip(starts, starts[1:]+[len(lines)])]
    owner = {i:b for b,items in enumerate(blocks) for i in items}
    succ = {}
    for b,items in enumerate(blocks):
        p = parts[items[-1]]
        edges = set()
        if p[0] in BRANCH and len(p)>1 and p[1] in labels:
            edges.add(owner[labels[p[1]]])
        if p[0] not in STOP | {"B"} and b+1 < len(blocks):
            edges.add(b+1)
        succ[b] = edges
    reachable, todo = set(), [0]
    while todo:
        b = todo.pop()
        if b not in reachable:
            reachable.add(b)
            todo.extend(succ[b] - reachable)
    pred = {b:set() for b in reachable}
    for b in reachable:
        for t in succ[b]:
            pred[t].add(b)
    dom = {b:({0} if b == 0 else set(reachable)) for b in reachable}
    changed = True
    while changed:
        changed = False
        for b in sorted(reachable-{0}):
            new = {b} | set.intersection(*(dom[p] for p in pred[b]))
            if new != dom[b]:
                dom[b] = new
                changed = True
    idom = {0:None}
    for b in reachable-{0}:
        idom[b] = max(dom[b]-{b}, key=lambda p:len(dom[p]))
    children = {b:[] for b in reachable}
    for b,p in idom.items():
        if p is not None:
            children[p].append(b)
    frontier = {b:set() for b in reachable}
    for b in reachable:
        for p in pred[b]:
            runner = p
            while runner is not None and runner != idom[b]:
                frontier[runner].add(b)
                runner = idom[runner]

    def access(i):
        p = parts[i]
        op = p[0]
        ix = 2 if op in {"LAR","SAR"} else 1
        marker = re.fullmatch(r"; __abi_call_(\d+)",lines[i].strip())
        if marker:
            return set(frame_calls[int(marker.group(1))][3]) & variables, set()
        if op in MEMORY and len(p)>ix and p[ix] in variables:
            return (set(), {p[ix]}) if op in WRITES else ({p[ix]},set())
        return set(),set()

    definition_blocks = {v:set() for v in variables}
    for b in reachable:
        for i in blocks[b]:
            for v in access(i)[1]:
                definition_blocks[v].add(b)
    phis = {b:{} for b in reachable}
    for v in sorted(variables):
        work = list(definition_blocks[v])
        while work:
            b = work.pop()
            for f in frontier[b]:
                if v not in phis[f]:
                    phis[f][v] = {"inputs":{}}
                    if f not in definition_blocks[v]:
                        work.append(f)
    versions = {v:[v+".0"] for v in variables}
    counts = dict.fromkeys(variables,0)
    values = {v+".0":{"kind":"undef"} for v in variables}
    records = {}
    def define(v, desc):
        counts[v] += 1
        name = v+"."+str(counts[v])
        versions[v].append(name)
        values[name] = desc
        return name
    def walk(b):
        pushed = []
        for v, phi in sorted(phis[b].items()):
            phi["result"] = define(v, {"kind":"phi","inputs":phi["inputs"]})
            pushed.append(v)
        acc = None
        for i in blocks[b]:
            p = parts[i]
            op = p[0]
            use, defs = access(i)
            operands = {v:versions[v][-1] for v in sorted(use)}
            records[i] = {"uses":operands,"defs":{}}
            for v in sorted(defs):
                desc = {"kind":"opaque"}
                if op == "SACL" and len(p)==2 and acc is not None:
                    desc = dict(acc)
                records[i]["defs"][v] = define(v,desc)
                pushed.append(v)
            # Conservative accumulator model. Only known low-word stores and
            # zero-extending or small immediate loads participate.
            if op in {"LACK","LALK"} and len(p)==2:
                try:
                    acc = {"kind":"constant","value":int(p[1],0)&65535}
                except ValueError:
                    acc = None
            elif op in {"LACL","LAC","ZALS"} and len(p)==2 and len(operands)==1:
                acc = {"kind":"copy","source":next(iter(operands.values()))}
            elif op not in {"SACL","SACH","", ".global"} and not op.endswith(":"):
                acc = None
            if re.fullmatch(r"; __abi_call_(\d+)",lines[i].strip()):
                acc = None
        for t in succ[b]:
            for v,phi in phis[t].items():
                phi["inputs"][str(b)] = versions[v][-1]
        for t in sorted(children[b]):
            walk(t)
        for v in reversed(pushed):
            versions[v].pop()
    walk(0)

    # Sparse value lattice: absent=unknown, None=overdefined, int=constant.
    # Undef is treated conservatively as overdefined.
    lattice = {}
    for name,desc in values.items():
        if desc["kind"] in {"opaque","undef"}:
            lattice[name] = None
        elif desc["kind"] == "constant":
            lattice[name] = desc["value"]
    changed = True
    while changed:
        changed = False
        for name,desc in values.items():
            kind = desc["kind"]
            if kind == "copy":
                inputs = [desc["source"]]
            elif kind == "phi":
                inputs = list(desc["inputs"].values())
                if not inputs:
                    continue
            else:
                continue
            known = [lattice[x] for x in inputs if x in lattice]
            if not known:
                continue
            val = known[0] if known[0] is not None and all(x == known[0] for x in known) else None
            if name not in lattice or lattice[name] != val:
                lattice[name] = val
                changed = True
    replacements = {}
    for i,rec in records.items():
        p = parts[i]
        if p[0] in {"LAC","LACL","ZALS"} and len(p)==2 and len(rec["uses"])==1:
            val = lattice.get(next(iter(rec["uses"].values())))
            if val is not None and 0 <= val <= 255:
                replacements[i] = f"    LACK {val}"
    # A natural loop is induced by an edge whose target dominates its source.
    # Multiple latches targeting one header are merged.
    natural = {}
    for latch in sorted(reachable):
        for header in sorted(succ[latch] & dom[latch]):
            members = {header, latch}
            todo = [] if header == latch else [latch]
            while todo:
                node = todo.pop()
                for parent in pred[node]:
                    if parent not in members:
                        members.add(parent)
                        if parent != header:
                            todo.append(parent)
            entry = natural.setdefault(header, {"members":set(), "latches":set()})
            entry["members"].update(members)
            entry["latches"].add(latch)
    loops = []
    for header, loop in sorted(natural.items()):
        members = loop["members"]
        outside = pred[header] - members
        preheader = next(iter(outside)) if len(outside)==1 else None
        if preheader is not None and succ[preheader] != {header}:
            preheader = None
        loops.append({"header":header, "members":sorted(members),
                      "latches":sorted(loop["latches"]),
                      "preheader":preheader,
                      "exits":[[b,t] for b in sorted(members) for t in sorted(succ[b]-members)]})
    return {"loops":loops,"blocks":[{"id":b,"lines":blocks[b],"predecessors":sorted(pred[b]),
                       "successors":sorted(succ[b]),"dominators":sorted(dom[b]),
                       "idom":idom[b],"frontier":sorted(frontier[b]),
                       "phis":phis[b]} for b in sorted(reachable)],
            "values":values,"instructions":records,"constants":{k:v for k,v in lattice.items() if v is not None},
            "replacements":replacements}


def propagate(lines, candidates, frame_calls):
    report = build_ssa(lines,candidates,frame_calls)
    return [report["replacements"].get(i,line) for i,line in enumerate(lines)], report
