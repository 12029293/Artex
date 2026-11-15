#!/usr/bin/env python3
"""Artifact triage for reverse-engineering tasks.

Prints a compact, token-cheap profile of one binary so an agent can decide what
to look at next instead of dumping megabytes of strings into its context.

Usage:
    python re_triage.py <sample>

Output sections: format / mitigations / sections / imports (top) / exports /
interesting strings (filtered) / packer hints. Every section is bounded.
"""
import json
import math
import os
import re
import sys

MAX_STRINGS = 40
MIN_LEN = 5
# Terms that hint at licence checks, credentials, crypto, or anti-analysis.
HOT = re.compile(
    r"licen[cs]e|serial|regkey|activation|activ|trial|expir|"
    r"password|passwd|pwd|secret|token|api[_-]?key|apikey|"
    r"decrypt|encrypt|aes|rsa|xor|base64|md5|sha1|sha256|hmac|"
    r"http://|https://|\\\\|\\\\.\\|VirtualAlloc|IsDebuggerPresent|"
    r"VMware|VirtualBox|sandbox|debugger|registry|currentversion",
    re.I,
)
# Strings that are almost always noise in a compiled binary.
NOISE = re.compile(
    r"^[\x00-\x1f\s]*$|"           # whitespace only
    r"^(?:[A-Za-z]\.){2,}|"        # a.b.c.
    r"^__|^\.|^GCC:|^clang|^Microsoft",
)


def human(n):
    if n < 1024:
        return f"{n}B"
    for unit in ("KB", "MB", "GB"):
        n /= 1024.0
        if n < 1024:
            return f"{n:.1f}{unit}"
    return f"{n:.1f}TB"


def entropy(data):
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    total = len(data)
    return -sum(
        (c / total) * math.log2(c / total) for c in counts if c
    )


def triage_pe(path):
    import pefile

    out = {}
    pe = pefile.PE(path, fast_load=True)
    pe.parse_data_directories(
        directories=[
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"],
        ]
    )
    machine = {0x14C: "x86", 0x8664: "x86-64", 0xAA64: "arm64"}.get(
        pe.FILE_HEADER.Machine, hex(pe.FILE_HEADER.Machine)
    )
    chars = pe.FILE_HEADER.Characteristics
    out["format"] = "PE32+" if pe.PE_TYPE == 0x20B else "PE32"
    out["arch"] = machine
    out["subsystem"] = {
        2: "GUI", 3: "console", 1: "native", 9: "windows-ce"
    }.get(pe.OPTIONAL_HEADER.Subsystem, pe.OPTIONAL_HEADER.Subsystem)
    out["dll"] = bool(chars & 0x2000)
    out["compiled"] = str(
        __import__("datetime").datetime.utcfromtimestamp(
            pe.FILE_HEADER.TimeDateStamp
        )
    ) if 0 < pe.FILE_HEADER.TimeDateStamp < 2**32 else "unset"

    dllchar = pe.OPTIONAL_HEADER.DllCharacteristics
    out["mitigations"] = {
        "aslr": bool(dllchar & 0x0040),
        "dep/nx": bool(dllchar & 0x0100),
        "cfg": bool(dllchar & 0x4000),
        "high_entropy_va": bool(dllchar & 0x0020),
        "signed": pe.OPTIONAL_HEADER.DATA_DIRECTORY[4].Size > 0,
    }

    out["sections"] = []
    for s in pe.sections:
        name = s.Name.rstrip(b"\x00").decode("utf-8", "replace")
        data = s.get_data()
        out["sections"].append(
            {
                "name": name,
                "vsize": human(s.Misc_VirtualSize),
                "rawsize": human(s.SizeOfRawData),
                "entropy": round(entropy(data[:65536]), 2),
                "perms": "".join(
                    m
                    for m, ok in (
                        ("r", s.Characteristics & 0x40000000),
                        ("w", s.Characteristics & 0x80000000),
                        ("x", s.Characteristics & 0x20000000),
                    )
                    if ok
                ),
            }
        )

    imports = {}
    if hasattr(pe, "DIRECTORY_ENTRY_IMPORT"):
        for entry in pe.DIRECTORY_ENTRY_IMPORT:
            lib = entry.dll.decode("utf-8", "replace")
            funcs = []
            for imp in entry.imports:
                if imp.name:
                    funcs.append(imp.name.decode("utf-8", "replace"))
            imports[lib] = funcs
    out["imports"] = {k: v[:25] for k, v in list(imports.items())[:15]}
    out["import_libs"] = sorted(imports)

    hot_apis = sorted(
        {
            f
            for funcs in imports.values()
            for f in funcs
            if re.search(
                r"Debug|Virtual|Crypt|Registry|Internet|Http|Socket|"
                r"CreateProcess|ShellExecute|LoadLibrary|GetProcAddress|"
                r"WriteProcessMemory|SetWindowsHook|NtQuery",
                f,
                re.I,
            )
        }
    )
    out["hot_apis"] = hot_apis[:30]

    exports = []
    if hasattr(pe, "DIRECTORY_ENTRY_EXPORT"):
        for exp in pe.DIRECTORY_ENTRY_EXPORT.symbols:
            if exp.name:
                exports.append(exp.name.decode("utf-8", "replace"))
    out["exports"] = exports[:30]
    out["export_count"] = len(exports)
    pe.close()
    return out


def triage_elf(path):
    from elftools.elf.elffile import ELFFile

    out = {}
    with open(path, "rb") as fh:
        elf = ELFFile(fh)
        out["format"] = "ELF"
        out["arch"] = elf.get_machine_arch()
        out["bits"] = elf.elfclass
        out["type"] = elf.header.e_type
        out["entry"] = hex(elf.header.e_entry)
        secs = []
        for sec in elf.iter_sections():
            if sec.name.startswith(".rela"):
                continue
            secs.append(
                {
                    "name": sec.name,
                    "size": human(sec.data_size),
                    "entropy": round(entropy(sec.data()[:65536]), 2)
                    if sec.data_size and sec.name in (".text", ".data", ".rodata")
                    else None,
                }
            )
        out["sections"] = secs[:20]
        imports = []
        for secname in (".dynsym", ".symtab"):
            sec = elf.get_section_by_name(secname)
            if not sec:
                continue
            for sym in sec.iter_symbols():
                if sym.name and sym["st_info"]["type"] == "STT_FUNC":
                    imports.append(sym.name)
            if imports:
                break
        out["functions"] = sorted(set(imports))[:40]
        out["function_count"] = len(set(imports))
    return out


def collect_strings(path, limit=200000):
    """Cheap printable-run scanner; avoids loading huge files into python str."""
    found = []
    buf = bytearray()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            for byte in chunk:
                if 32 <= byte < 127:
                    buf.append(byte)
                    if len(buf) > 4096:
                        found.append(buf[:4096].decode("latin-1"))
                        buf.clear()
                else:
                    if len(buf) >= MIN_LEN:
                        found.append(buf.decode("latin-1"))
                    buf.clear()
                if len(found) >= limit:
                    break
            if len(found) >= limit:
                break
    if len(buf) >= MIN_LEN:
        found.append(buf.decode("latin-1"))
    return found


def pick_strings(strings):
    hot, seen = [], set()
    for s in strings:
        if NOISE.search(s) or len(s) > 300:
            continue
        if not HOT.search(s):
            continue
        key = s.strip()
        if key in seen:
            continue
        seen.add(key)
        hot.append(key)
        if len(hot) >= MAX_STRINGS:
            break
    return hot


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"error": "usage: re_triage.py <sample>"}))
        return 2
    path = sys.argv[1]
    if not os.path.isfile(path):
        print(json.dumps({"error": f"not a file: {path}"}, ensure_ascii=False))
        return 2

    out = {"file": os.path.basename(path), "size": human(os.path.getsize(path))}
    try:
        with open(path, "rb") as fh:
            head = fh.read(4)
        if head[:2] == b"MZ":
            out.update(triage_pe(path))
        elif head[:4] == b"\x7fELF":
            out.update(triage_elf(path))
        else:
            out["format"] = "unknown"
            out["magic"] = head.hex()
    except Exception as exc:  # noqa: BLE001 - report, never crash the agent
        out["parse_error"] = f"{type(exc).__name__}: {exc}"

    try:
        strings = collect_strings(path)
        out["string_count"] = len(strings)
        out["hot_strings"] = pick_strings(strings)
    except Exception as exc:  # noqa: BLE001
        out["strings_error"] = f"{type(exc).__name__}: {exc}"

    # Packer heuristics: high-entropy executable/packed sections, tiny import set.
    hints = []
    for sec in out.get("sections") or []:
        ent = sec.get("entropy")
        if ent and ent > 7.2 and sec.get("name") not in (".rsrc",):
            hints.append(f"section {sec['name']} entropy {ent} (packed or compressed?)")
    if out.get("format") in ("PE32", "PE32+") and len(out.get("import_libs") or []) <= 3:
        hints.append("very few imported DLLs (possible packer stub)")
    out["packer_hints"] = hints

    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
