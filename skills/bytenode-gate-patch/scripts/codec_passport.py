#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""字节 passport SDK 的表单字段编码（Part D 步骤 D4，实测样本 Douyin AR 9.8.2）。

两套编码：
  C(x)    : 每个字符 hex(ord(c) ^ 5)，普通 form 字段
            C('13800138000') == '34363d353534363d353535'
  e_phone : base64( UTF-16BE(ord(c) ^ KEY) )，phone 专用
            13800138000 -> 1bLVsNW71bPVs9Wy1bDVu9Wz1bPVsw==
            KEY 随 SDK build 变（本 build 0xd583），换版本先用一个样本反推。

用法:
  python codec_passport.py c 13800138000
  python codec_passport.py cdec 34363d353534363d353535
  python codec_passport.py phone 13800138000
  python codec_passport.py phdec 1bLVsNW71bPVs9Wy1bDVu9Wz1bPVsw==
  python codec_passport.py phdec <b64> --key 0xd583

反推 key 的方法: 取一个已知明文 phone 与样本 base64，解 base64 后每 2 字节
(big-endian) ^ 对应字符的 ord 值，结果应全部相同，即为 KEY。
"""
import argparse
import base64

C_KEY = 5
PHONE_KEY = 0xD583


def c_enc(s: str) -> str:
    return "".join(format(ord(ch) ^ C_KEY, "x") for ch in s)


def c_dec(h: str) -> str:
    h = h.strip()
    return "".join(chr(int(h[i:i + 2], 16) ^ C_KEY) for i in range(0, len(h), 2))


def phone_enc(s: str, key: int = PHONE_KEY) -> str:
    out = bytearray()
    for ch in s:
        out += ((ord(ch) ^ key) & 0xFFFF).to_bytes(2, "big")
    return base64.b64encode(bytes(out)).decode()


def phone_dec(b64: str, key: int = PHONE_KEY) -> str:
    raw = base64.b64decode(b64.strip())
    if len(raw) % 2:
        raise ValueError("密文长度不是偶数，不是 16-bit 编码")
    return "".join(
        chr((int.from_bytes(raw[i:i + 2], "big") ^ key) & 0xFFFF)
        for i in range(0, len(raw), 2)
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["c", "cdec", "phone", "phdec"])
    ap.add_argument("value")
    ap.add_argument("--key", default=None, help="phone 编码的 16-bit key，如 0xd583")
    a = ap.parse_args()

    key = int(a.key, 0) if a.key else PHONE_KEY
    if a.mode == "c":
        print(c_enc(a.value))
    elif a.mode == "cdec":
        print(c_dec(a.value))
    elif a.mode == "phone":
        print(phone_enc(a.value, key))
    else:
        print(phone_dec(a.value, key))


if __name__ == "__main__":
    main()
