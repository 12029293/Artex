import struct
d=open("crackme.exe","rb").read()
pe_ib=0x140000000
o=0xec308
nfunc=2068
fnOff=0x48; pclnOff=0x5e750
funcnametab=o+fnOff
ftab=o+pclnOff
def cstr(off):
    e=d.find(b"\x00",off); return d[off:e].decode("utf-8","replace")
# try fo = o + pclnOff + funcoff
for base_desc, fbase in [("o+pclnOff", o+pclnOff), ("o", o)]:
    print("=== base",base_desc,"===")
    ok=0
    for i in range(6):
        entryoff,funcoff=struct.unpack("<II",d[ftab+i*8:ftab+i*8+8])
        fo=fbase+funcoff
        entryOff2,nameOff=struct.unpack("<Ii",d[fo:fo+8])
        nm=cstr(funcnametab+nameOff) if 0<=nameOff<0x20000 else "?"
        print(" i",i,"entryRVA",hex(0x1000+entryoff),"nameOff",hex(nameOff) if nameOff>=0 else nameOff,"name",repr(nm[:40]))
