import hashlib,re,subprocess,os
p="crackme.exe"
d=open(p,"rb").read()
print("size",len(d))
print("sha256",hashlib.sha256(d).hexdigest().upper())
print("MZ",d[:2], "PE@0x%X"%d.find(b"PE\0\0"))
for s in [b"ARTX",b"rangeK3y",b"OK: license accepted",b"DENIED: invalid license key",b"FLAG{",b"-check",b"=== ARTEX crackme"]:
    offs=[m.start() for m in re.finditer(re.escape(s),d)]
    print(s, "->", ["0x%X"%o for o in offs][:8], "count",len(offs))
# go build info / func names
for s in [b"main.main",b"main.checksum",b"main.midBytes",b"main.expectedKey",b"main.checkKey"]:
    offs=[m.start() for m in re.finditer(re.escape(s),d)]
    print(s,"->",["0x%X"%o for o in offs][:5],"count",len(offs))
