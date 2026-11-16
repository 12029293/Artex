magic = "ARTX"
mid_plain = "rangeK3y"
t = "".join(chr(0x21 + ((ord(c) ^ 0x2A) % 0x5E)) for c in mid_plain)
h = 0x811C9DC5
for b in (magic + t).encode():
    h ^= b
    h = (h * 0x01000193) & 0xFFFFFFFF
key = magic + t + "%04X" % (h & 0xFFFF)
print("mid=%r" % t)
print("checksum=%04X" % (h & 0xFFFF))
print("key=%r len=%d" % (key, len(key)))
