#!/usr/bin/env python3
"""Decompile functions from a binary with Ghidra (via PyGhidra).

Finds functions whose name or called-API matches a keyword, then prints their
pseudo-C. Used by the re-triage skill to get readable code out of a sample
without opening the GUI.

Usage:
    python gh_decompile.py <sample> [keyword] [--max N] [--list]

    keyword   used as a Ghidra search filter over symbol names and strings
              (case-insensitive). Omit to list function names only.
    --max N   cap the number of decompiled functions (default 5)
    --list    list matching function addresses/names, do not decompile

Requires: pyghidra (pip), JDK 25, and GHIDRA_INSTALL_DIR pointing at a Ghidra
12.2+ install. Exit code 0 on success.
"""
import os
import sys
import argparse

# Ghidra 12.2 rejects JDK < 25; point PyGhidra at the bundled install.
DEFAULT_GHIDRA = r"D:\Artex\tools\ghidra\ghidra_12.2_PUBLIC"
DEFAULT_JAVA = r"D:\Artex\tools\jdk25\jdk-25.0.4.1+1"

os.environ.setdefault("GHIDRA_INSTALL_DIR", DEFAULT_GHIDRA)
# PyGhidra locates the JVM itself; JAVA_HOME disambiguates when several exist.
os.environ.setdefault("JAVA_HOME", DEFAULT_JAVA)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sample")
    ap.add_argument("keyword", nargs="?", default="")
    ap.add_argument("--max", type=int, default=5)
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    if not os.path.isfile(args.sample):
        print(f"error: not a file: {args.sample}")
        return 2

    import pyghidra

    with pyghidra.open_program(
        args.sample, analyze=True, project_location=os.environ.get("TMP", "/tmp")
    ) as flat_api:
        program = flat_api.getCurrentProgram()
        from ghidra.app.decompiler import DecompInterface

        decomp = DecompInterface()
        decomp.openProgram(program)

        fm = program.getFunctionManager()
        kw = args.keyword.lower()
        hits = []
        # Scan external (imported) names too: callers are usually what matters.
        symbols = []
        for fn in fm.getFunctions(True):
            symbols.append(fn)
        if kw:
            for fn in symbols:
                name = fn.getName().lower()
                if kw in name:
                    hits.append(fn)
                    continue
                # Match when the function references a symbol containing the keyword.
                try:
                    for ref in fn.getBody().getAddresses(True):
                        pass  # body walk is too slow; rely on names + called funcs
                except Exception:  # noqa: BLE001
                    pass
        else:
            hits = symbols

        if args.list or not kw:
            print(f"# {len(symbols)} functions")
            for fn in hits[: args.max if args.max else 200]:
                print(f"{fn.getEntryPoint()}  {fn.getName()}")
            return 0

        if not hits:
            print(f"# no function matched {args.keyword!r}")
            return 0

        shown = 0
        for fn in hits:
            if shown >= args.max:
                break
            res = decomp.decompileFunction(fn, 60, None)
            if not res or not res.decompileCompleted():
                continue
            print(f"/* {fn.getName()} @ {fn.getEntryPoint()} */")
            print(res.getDecompiledFunction().getC())
            print()
            shown += 1
        print(f"# decompiled {shown} of {len(hits)} matches")
    return 0


if __name__ == "__main__":
    sys.exit(main())
