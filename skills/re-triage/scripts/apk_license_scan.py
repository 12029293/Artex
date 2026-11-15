#!/usr/bin/env python3
"""APK 授权面扫描：签名证书哈希 + 内嵌 RSA 公钥(SPKI DER / PEM-b64) + 授权关键词。

用法:
    python apk_license_scan.py <app.apk>

说明:
- 只读，不修改 APK。
- DER 与 base64 两种形态都扫（实测存在「DER 0 命中、b64 有命中」的情况）。
- v2/v3 签名证书不在 META-INF，需用 apksigner verify --print-certs 另行获取。
- 公钥也可能在 lib/**/*.so 的 .rodata 里，本脚本只扫 zip 内文件，native 需另跑 radare2/r2。
"""
import sys
import zipfile
import hashlib
import re

DER_SPKI_2048 = bytes.fromhex(
    "30820122300d06092a864886f70d01010105000382010f00")
B64_SPKI_2048 = b"MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8A"

KEYWORDS = (
    "activate", "license", "授权", "激活", "serial", "trial",
    "vip", "member", "craftsign", "coreblob", "verifylicensesign",
)


def main(apk):
    with zipfile.ZipFile(apk) as z:
        names = z.namelist()
        print("# entries: %d" % len(names))

        print("\n== 签名证书 (META-INF) ==")
        found = False
        for n in names:
            if re.search(r"META-INF/.*\.(RSA|DSA|EC)$", n, re.I):
                d = z.read(n)
                found = True
                print("%s\t%d\tsha256=%s" % (n, len(d), hashlib.sha256(d).hexdigest()))
        if not found:
            print("(none; v2/v3 签名证书在 APK Signing Block，用 apksigner verify --print-certs)")

        print("\n== 内嵌 RSA 公钥 ==")
        hits = 0
        for n in names:
            try:
                d = z.read(n)
            except Exception:
                continue
            i = d.find(DER_SPKI_2048)
            if i >= 0:
                hits += 1
                print("%s\tDER-SPKI @ %s" % (n, hex(i)))
            j = d.find(B64_SPKI_2048)
            if j >= 0:
                hits += 1
                print("%s\tB64-SPKI @ %s" % (n, hex(j)))
        if not hits:
            print("(none; 可能在 lib/**/*.so 的 .rodata，需单独扫 native)")

        print("\n== 授权关键词 (zip 内文本类文件) ==")
        for n in names:
            if not re.search(r"\.(json|xml|txt|properties|js|html|smali)$", n, re.I):
                continue
            try:
                t = z.read(n).decode("utf-8", "ignore").lower()
            except Exception:
                continue
            hit = [k for k in KEYWORDS if k in t]
            if hit:
                print("%s\t%s" % (n, ",".join(hit)))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    main(sys.argv[1])
