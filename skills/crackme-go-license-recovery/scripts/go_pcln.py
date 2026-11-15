"""Go 编译 PE 的函数定位 + 反汇编（无源码时的静态路线，已实测走通）。

用法：
  python go_pcln.py <exe> [函数名前缀 ...]
例：
  python go_pcln.py D:\\Artex\\tools\\range\\crackme\\crackme.exe main.

输出：pclntab 位置、目标函数的 entryOff/RVA/fileoff、指令流、RIP 相对引用到的字符串常量。
依赖：pefile, capstone（本机 workbuddy python 与 AppData Python313 均已有）
"""
import struct
import sys

import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64
from capstone.x86_const import X86_REG_RIP

MAGICS = (0xFFFFFFF1, 0xFFFFFFF0, 0xFFFFFFFA)  # Go 1.20 / 1.18 / 1.19
CS_OP_MEM = 3


def find_pclntab(d):
    """扫 magic + 头部自校验。裸扫假阳性极多（实测 .text 里有 0x5352B 假命中）。"""
    best = None
    for magic in MAGICS:
        pat = struct.pack("<I", magic)
        i = 0
        while True:
            i = d.find(pat, i)
            if i < 0:
                break
            try:
                nfunc, nfiles, _ts, fn_off, _cu, _ft, _pc, pcln = struct.unpack_from("<QQQQQQQQ", d, i + 8)
                if 1000 < nfunc < 20000 and nfiles < 5000 and fn_off < 0x1000 and pcln < len(d):
                    if best is None or nfunc > best[1]:
                        best = (i, nfunc, magic)
            except Exception:
                pass
            i += 4
    return best


def main():
    exe = sys.argv[1]
    prefixes = tuple(sys.argv[2:]) or ("main.",)
    d = open(exe, "rb").read()
    pe = pefile.PE(exe, fast_load=True)
    ib = pe.OPTIONAL_HEADER.ImageBase
    text = next(s for s in pe.sections if s.Name.rstrip(b"\x00") == b".text")
    secs = [(s.VirtualAddress, max(s.Misc_VirtualSize, s.SizeOfRawData), s.PointerToRawData)
            for s in pe.sections]

    def rva2fo(rva):
        for va, sz, raw in secs:
            if va <= rva < va + sz:
                return raw + (rva - va)
        return None

    hit = find_pclntab(d)
    if not hit:
        print("pclntab NOT FOUND (garble / 非 Go 二进制?)")
        return
    base, nfunc, magic = hit
    _nf, _nfiles, _ts, fn_off, _cu, _ft, _pc, pcln_off = struct.unpack_from("<QQQQQQQQ", d, base + 8)
    nametab = base + fn_off
    functab = base + pcln_off
    print("pclntab %#x magic %#x nfunc %d funcnameOffset %#x pclnOffset %#x" %
          (base, magic, nfunc, fn_off, pcln_off))

    # 自检：第 0 项 funcOff == (nfunc+1)*8 => funcOff 相对 functab 起点
    _e0, f0 = struct.unpack_from("<II", d, functab)
    print("selfcheck: first funcOff %#x == (nfunc+1)*8 %#x -> %s" %
          (f0, (nfunc + 1) * 8, f0 == (nfunc + 1) * 8))

    def name_at(off):
        end = d.find(b"\x00", nametab + off)
        return d[nametab + off:end].decode("utf-8", "replace")

    md = Cs(CS_ARCH_X86, CS_MODE_64)
    md.detail = True
    for k in range(nfunc):
        entry_off, func_off = struct.unpack_from("<II", d, functab + k * 8)
        name_off = struct.unpack_from("<i", d, functab + func_off + 4)[0]
        name = name_at(name_off)
        if not name.startswith(prefixes):
            continue
        # 关键：fileoff = .text raw + entryOff ；RVA = .text VA + entryOff
        rva = text.VirtualAddress + entry_off
        fo = text.PointerToRawData + entry_off
        print("\n=== %s entryOff=%#x rva=%#x fileoff=%#x" % (name, entry_off, rva, fo))
        for i in list(md.disasm(d[fo:fo + 400], ib + rva))[:40]:
            note = ""
            for op in i.operands:
                if op.type == CS_OP_MEM and op.mem.base == X86_REG_RIP:
                    a = i.address + i.size + op.mem.disp
                    f2 = rva2fo(a - ib)
                    if f2:
                        note = "   ; -> %r" % d[f2:f2 + 24]
            print("  %#x  %-7s %-36s%s" % (i.address, i.mnemonic, i.op_str, note))


if __name__ == "__main__":
    main()
