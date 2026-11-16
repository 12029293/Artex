import subprocess, sys

# ---- independent reimplementation from binary constants ----
MAGIC = b"ARTX"
MID_PLAIN = b"rangeK3y"     # found at offset 0xD9F7B
XOR = 0x2A

def mid():
    return bytes(0x21 + ((c ^ XOR) % 0x5E) for c in MID_PLAIN)

def checksum(prefix, m):
    h = 0x811C9DC5
    for b in prefix + m:
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return ("%04X" % (h & 0xFFFF)).encode()

key = MAGIC + mid() + checksum(MAGIC, mid())
print("mid  =", mid().decode())
print("key  =", key.decode(), "len =", len(key))

def run(arg):
    p = subprocess.run(["crackme.exe", "-check", arg], capture_output=True)
    return p.stdout.decode(errors="replace").strip(), p.returncode

print("\n-- positive --")
for k in [key]:
    print(repr(k.decode()), run(k.decode()))

print("\n-- negatives --")
neg = ["ARTX00000000ZZZZ",
       key.decode()[:-1] + "7",
       key.decode().lower(),
       key.decode()[:15],
       key.decode() + "X",
       "ARTXylenp$:tA436 "]
for n in neg:
    print(repr(n), run(n))

print("\n-- stdin path (flag) --")
p = subprocess.run(["cmd", "/c", "echo " + key.decode() + "| crackme.exe"], capture_output=True)
print(p.stdout.decode(errors="replace").strip(), "exit=", p.returncode)
