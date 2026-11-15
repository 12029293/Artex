"""同尺寸二进制逐字节差分：定位单字节改动（典型：Electron fuse 位翻转）。

用法:
    python exe_byte_diff.py <原版文件> <当前文件> [上下文字节数=24]

输出:
    - 两个文件的 size / sha256
    - fuse sentinel 位置（存在时）与 fuse 串原值
    - 差异总数；每处 offset、前后字节、相对 fuse sentinel 的偏移、hex+ascii 上下文

判读:
    count=1 且差异紧跟 sentinel（off-(sent_i+len(SENT)) 落在 0..12）→ 改的是 fuse 区，
    常见为 '1'->'0'（0x31->0x30）：关 asar 完整性 / OnlyLoadAppFromAsar。
    其它位置的差异 → 按业务含义另查，不要默认是 fuse。
"""

import hashlib
import sys

SENT = b"dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX"


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ctx(data: bytes, off: int, n: int):
    lo = max(0, off - n)
    hi = min(len(data), off + n + 1)
    chunk = data[lo:hi]
    hexs = chunk.hex(" ")
    asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
    return f"    off {lo:#x}..{hi:#x}\n    hex: {hexs}\n    asc: {asc}"


def find_diffs(a: bytes, b: bytes):
    """按 1MB 块先比，只对不等块做逐字节扫描（大文件也快）。"""
    size = min(len(a), len(b))
    step = 1 << 20
    out = []
    for start in range(0, size, step):
        end = min(start + step, size)
        if a[start:end] == b[start:end]:
            continue
        for i in range(start, end):
            if a[i] != b[i]:
                out.append(i)
    return out


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    pa, pb = sys.argv[1], sys.argv[2]
    nctx = int(sys.argv[3]) if len(sys.argv) > 3 else 24

    with open(pa, "rb") as f:
        a = f.read()
    with open(pb, "rb") as f:
        b = f.read()

    print(f"[A] {pa}\n    size={len(a)} sha256={sha256_of(a)}")
    print(f"[B] {pb}\n    size={len(b)} sha256={sha256_of(b)}")
    if len(a) != len(b):
        print(f"[!] size 不同，差值 {len(b) - len(a)} 字节；只比对前 {min(len(a), len(b))} 字节")

    for tag, d in (("A", a), ("B", b)):
        i = d.find(SENT)
        if i < 0:
            print(f"[{tag}] fuse sentinel 未找到（非 Electron 或已加壳）")
            continue
        try:
            cnt = d[i + len(SENT) + 1]
            off = i + len(SENT) + 2
            fuses = d[off:off + cnt]
            print(f"[{tag}] sentinel@{i:#x} fuse_count={cnt} fuses={fuses!r}")
        except IndexError:
            print(f"[{tag}] sentinel@{i:#x}（后续字节不足，可能被截断）")

    diffs = find_diffs(a, b)
    print(f"\n差异总数: {len(diffs)}")
    sent_i = a.find(SENT)
    for off in diffs[:200]:
        rel = ""
        if sent_i >= 0:
            rel = f" rel_to_sentinel={off - (sent_i + len(SENT))}"
        print(f"\n[offset {off:#x}]  A={a[off]:#04x} B={b[off]:#04x}{rel}")
        print("  --- A ---")
        print(ctx(a, off, nctx))
        print("  --- B ---")
        print(ctx(b, off, nctx))
    if len(diffs) > 200:
        print(f"\n（其余 {len(diffs) - 200} 处已省略）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
