import subprocess
# independent recompute from recovered algorithm (no reads of key.txt / source)
midPlain=b"rangeK3y"
mid=bytes(0x21+((c^0x2A)%0x5E) for c in midPlain)
print("mid =",mid)
s=0x811C9DC5
for b in b"ARTX"+mid:
    s=((s^b)*0x01000193)&0xFFFFFFFF
key=(b"ARTX"+mid+("%04X"%(s&0xFFFF)).encode()).decode()
print("recomputed key =",key,"len",len(key),"fnv32=0x%08X"%s)
def run(k):
    r=subprocess.run(["crackme.exe","-check",k],capture_output=True)
    return r.returncode, r.stdout.decode("utf-8","replace").strip()
print("POS rec:", run(key))
print("NEG random:", run("ARTX00000000ZZZZ"))
print("NEG flip checksum last char:", run(key[:-1]+("5" if key[-1]!="5" else "6")))
print("NEG lowercase:", run(key.lower()))
print("NEG len15:", run(key[:-1]))
# stdin path (real flag)
r=subprocess.run(["cmd","/c","echo "+key.replace("$","^$")+" | crackme.exe"],capture_output=True,shell=False)
print("stdin rc",r.returncode, r.stdout.decode("utf-8","replace").strip())
