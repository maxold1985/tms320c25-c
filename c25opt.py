"""Pre-frame optimizations for compiler-generated temporaries only.

Preserve line positions, labels, call markers and all observable memory/IO
operations. Never remove stores to named or address-taken objects.
"""
import re
from c25alloc import analyze


def tokens(line):
    return line.strip().split(";", 1)[0].replace(",", " ").split()


def eliminate_dead_stores(lines, candidates, frame_calls):
    lines = list(lines)
    removed = []
    while True:
        _, pinned, _, _, live_out = analyze(lines, candidates, frame_calls)
        dead = []
        for i, line in enumerate(lines):
            p = tokens(line)
            if (len(p) == 2 and p[0] in {"SACL", "SACH"}
                    and p[1] in candidates - pinned and p[1] not in live_out[i]):
                dead.append(i)
        if not dead:
            return lines, sorted(removed)
        for i in dead:
            lines[i] = ""
        removed.extend(dead)


def eliminate_redundant_loads(lines, candidates, frame_calls):
    """Local value numbering for repeated identical ACC word loads.

    SACL/SACH with simple direct operands do not change ACC or mode bits.
    Never carry a load identity across labels, calls, other operations, or
    writes to the loaded location. No indirect or volatile object loads.
    """
    _, pinned, _, _, _ = analyze(lines, candidates, frame_calls)
    eligible = candidates - pinned
    result = list(lines)
    last = None
    removed = []
    for i, line in enumerate(lines):
        p = tokens(line)
        if not p:
            if line.strip().startswith("; __abi_"):
                last = None
            continue
        if len(p) == 2 and p[0] in {"LAC", "LACL", "ZALS"} and p[1] in eligible:
            key = tuple(p)
            if last == key:
                result[i] = ""
                removed.append(i)
            else:
                last = key
        elif (last is not None and len(p) == 2 and p[0] in {"SACL","SACH"}
              and p[1] in eligible and p[1] != last[1]):
            continue
        else:
            last = None
    return result, removed


def optimize_temporaries(lines, candidates, frame_calls):
    candidates = set(candidates)
    lines, loads = eliminate_redundant_loads(lines, candidates, frame_calls)
    lines, stores = eliminate_dead_stores(lines, candidates, frame_calls)
    referenced = set()
    for line in lines:
        referenced.update(set(tokens(line)) & candidates)
        marker = re.fullmatch(r"; __abi_call_(\d+)", line.strip())
        if marker:
            referenced.update(set(frame_calls[int(marker.group(1))][3]) & candidates)
    return lines, referenced, {
        "dead_stores_removed": stores,
        "redundant_loads_removed": loads,
        "unused_temporaries": sorted(candidates - referenced)
    }
