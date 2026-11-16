# Compute expected key for ARTEX crackme v1
src = b"rangeK3y"[:8]  # first 8 bytes of "rangeK3yGoString"
def transform(c):
    return ((c ^ 0x2a) % 94) + 0x21
S8 = bytes(transform(c) for c in src)
print("src8   =", src)
print("S8     =", S8)

CONST = b"ARTX"
data = CONST + S8
# FNV-1a 32-bit
h = 0x811c9dc5
for b in data:
    h ^= b
    h = (h * 0x1000193) & 0xffffffff
low16 = h & 0xffff
hashstr = ("%04X" % low16).encode()
key = CONST + S8 + hashstr
print("hash low16 =", hex(low16), "hashstr=", hashstr)
print("KEY len", len(key), "=>", key)
open("key.txt","wb").write(key)
