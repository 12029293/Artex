#!/usr/bin/env python3
# keygen for crackme.exe  —  16 位授权码生成器
# 算法: ARTX(4) + XOR变换(midPlain)(8) + FNV-1a32&0xFFFF(4)

MAGIC = "ARTX"
MID_PLAIN = "rangeK3y"
XOR_KEY = 0x2A
MOD = 0x5E
BASE = 0x21
FNV_OFFSET = 0x811C9DC5
FNV_PRIME = 0x01000193
MASK32 = 0xFFFFFFFF


def transform(plain: str) -> str:
    return "".join(chr(BASE + ((ord(c) ^ XOR_KEY) % MOD)) for c in plain)


def fnv1a32(data: bytes) -> int:
    h = FNV_OFFSET
    for b in data:
        h ^= b
        h = (h * FNV_PRIME) & MASK32
    return h


def keygen(mid_plain: str = MID_PLAIN) -> str:
    if len(mid_plain) != 8:
        raise ValueError("midPlain 必须 8 字符，保证总长 16")
    mid = transform(mid_plain)
    body = MAGIC + mid
    chk = fnv1a32(body.encode()) & 0xFFFF
    key = body + ("%04X" % chk)
    assert len(key) == 16
    return key


if __name__ == "__main__":
    k = keygen()
    print(k)
    print("match =", k == "ARTXylenp$:tA436")
