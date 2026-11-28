"""C25 binary relocatable JSON objects. Addresses are measured in words."""
from __future__ import annotations
import re
from c25cc import (C25Assembler, CompileError, BRANCH_OPS, DIRECT_OPS,
                   SHIFTED_DIRECT_OPS, LONG_IMM_OPS)

FORMAT = "c25cc-obj-v2"
IDENT = re.compile(r"[A-Za-z_]\w*\Z")
LOCAL_PREFIXES = ("__tmp_", "__abi_", "__strlit_", "__lar_imm_tmp_", "cmp_",
                  "logic_", "else_", "endif_", "while_", "endwhile_", "for_",
                  "endfor_", "do_", "enddo_", "not_", "shift_", "shr_div2_",
                  "word_shift_", "wide_shift_", "wide_cmp_", "div_",
                  "long_div_", "long_abs_")


def build_object(name, asm):
    # Explicit data address initializer syntax: label: .word D:symbol or P:symbol.
    data_refs = {}
    clean = []
    for line in asm.splitlines():
        m = re.fullmatch(r"\s*([A-Za-z_]\w*):\s*\.word\s+([DP]):([A-Za-z_]\w*)\s*(?:;.*)?", line)
        if m:
            label, space, target = m.groups()
            data_refs[label] = (space, target)
            line = f"{label}: .word 0"
        clean.append(line)
    a = C25Assembler("\n".join(clean), 0)
    a.parse()
    text = []
    relocs = []
    for label, parts in a.text:
        if label:
            if label in a.labels:
                raise CompileError(f"duplicate program label {label}")
            a.labels[label] = len(text)
        if not parts:
            continue
        p = list(parts)
        op = p[0].upper()
        base = len(text)

        def record(index, space, kind, word_offset):
            if index < len(p) and IDENT.fullmatch(p[index]) and not a.is_immediate(p[index]):
                relocs.append({"section": "text", "offset": base + word_offset,
                               "space": space, "symbol": p[index], "kind": kind})
                p[index] = "0"

        def direct(index, offset=0):
            record(index, "D", "DP7", offset)

        if op in BRANCH_OPS or op == "CALL":
            record(1, "P", "ABS16", 1)
        elif op == "LRLK":
            record(2, "D", "ABS16", 1)
        elif op in LONG_IMM_OPS:
            record(1, "D", "ABS16", 1)
        elif op in {"LAR", "SAR"}:
            if op == "LAR" and len(p) == 4:
                # Legacy immediate LAR expands through an assembler scratch.
                target = p[3]
                relocs.extend({"section": "text", "offset": base + k, "space": "D",
                               "symbol": target, "kind": "DP7"} for k in (2, 4))
                # encode() expects the scratch to resolve as a data symbol.
            else:
                direct(2)
        elif op in DIRECT_OPS or op in SHIFTED_DIRECT_OPS or op == "BIT":
            direct(1)
        elif op in {"IN", "OUT"} and len(p) >= 3:
            direct(1)
        elif op in {"MAC", "MACD", "BLKP", "BLKD"}:
            record(1, "D" if op == "BLKD" else "P", "ABS16",
                   1 if p[2].startswith("*") else 2)
            direct(2)
        words = a.encode(p)
        if len(words) != a.width(p):
            raise CompileError(f"object instruction size mismatch: {parts}")
        text.extend(words)
    data = a.data_image()
    for label, (space, target) in data_refs.items():
        if label not in a.data_words:
            raise CompileError(f"relocated initializer requires plain data symbol: {label}")
        relocs.append({"section": "data", "offset": a.data_labels[label],
                       "space": space, "symbol": target, "kind": "ABS16"})
    global_names = set(re.findall(r"(?m)^\s*\.global\s+([A-Za-z_]\w*)", asm))
    local_names = set(re.findall(r"(?m)^\s*\.local\s+([A-Za-z_]\w*)", asm))
    symbols = []
    for space, mapping in (("P", a.labels), ("D", a.data_labels)):
        for symbol, offset in mapping.items():
            local = symbol in local_names or (symbol not in global_names and symbol.startswith(LOCAL_PREFIXES))
            symbols.append({"name": symbol, "space": space, "offset": offset,
                            "binding": "local" if local else "global"})
    return {"format": FORMAT, "name": name, "text": text, "data": data,
            "symbols": symbols, "relocations": relocs}


def link_objects(objects, data_base=0, program_base=0, script=None):
    if not 0 <= data_base <= 65535 or not 0 <= program_base <= 65535:
        raise CompileError("base outside 16-bit address space")
    text, data, globals_, locals_, placements = [], [], {}, {}, []
    for i, obj in enumerate(objects):
        if obj.get("format") != FORMAT:
            raise CompileError("unsupported binary object format")
        if any(not isinstance(w, int) or not 0 <= w <= 65535
               for section in ("text", "data") for w in obj[section]):
            raise CompileError("object word outside 16-bit range")
        bases = {"P": program_base + len(text), "D": data_base + len(data)}
        placements.append((len(text), len(data)))
        text.extend(obj["text"])
        data.extend(obj["data"])
        for sym in obj["symbols"]:
            key = (sym["space"], sym["name"])
            section = "text" if sym["space"] == "P" else "data"
            if sym["space"] not in bases or not 0 <= sym["offset"] <= len(obj[section]):
                raise CompileError(f"invalid symbol offset: {sym}")
            address = bases[sym["space"]] + sym["offset"]
            if address > 65535:
                raise CompileError(f"symbol address exceeds 16 bits: {sym['name']}")
            local_key = (i, *key)
            if local_key in locals_:
                raise CompileError(f"duplicate object symbol {key}")
            locals_[local_key] = address
            if sym["binding"] == "global":
                if key in globals_:
                    raise CompileError(f"duplicate global {key[0]}:{key[1]}")
                globals_[key] = address
    if program_base + len(text) > 65536 or data_base + len(data) > 65536:
        raise CompileError("linked image exceeds address space")
    if script is not None:
        globals_.update(script.resolve({".text":len(text), ".data":len(data)}, globals_))
    for i, obj in enumerate(objects):
        for rel in obj["relocations"]:
            key = (rel["space"], rel["symbol"])
            address = locals_.get((i, *key), globals_.get(key))
            if address is None:
                raise CompileError(f"undefined symbol {key[0]}:{key[1]}")
            section = rel["section"]
            if section not in {"text", "data"}:
                raise CompileError("invalid relocation section")
            index = rel["offset"]
            width = 2 if rel["kind"] == "DP7" else 1
            if not 0 <= index <= len(obj[section]) - width:
                raise CompileError("relocation outside object")
            image = text if section == "text" else data
            offset = placements[i][0 if section == "text" else 1] + index
            if rel["kind"] == "ABS16":
                image[offset] = address
            elif rel["kind"] == "DP7":
                if section != "text" or image[offset] & 0xFE00 != 0xC800:
                    raise CompileError("DP7 relocation does not reference LDPK")
                image[offset] = 0xC800 | (address >> 7)
                image[offset+1] = (image[offset+1] & 0xFF80) | (address & 127)
            else:
                raise CompileError(f"unknown relocation {rel['kind']}")
    maps = {space: {name: addr for (s, name), addr in globals_.items() if s == space}
            for space in ("P", "D")}
    for (i, space, name), addr in locals_.items():
        if (space, name) not in globals_ or globals_[space, name] != addr:
            maps[space][f"m{i}_{name}"] = addr
    return text, data, maps["P"], maps["D"]
