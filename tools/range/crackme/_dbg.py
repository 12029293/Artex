import struct
d=open("crackme.exe","rb").read()
o=0xec308
nfunc=2068
fnOff=0x48; pclnOff=0x5e750
funcnametab=o+fnOff
ftab=o+pclnOff
print("funcnametab[:32]",d[funcnametab:funcnametab+32].hex())
print("funcnametab ascii",d[funcnametab:funcnametab+60])
for i in range(5):
    entryoff,funcoff=struct.unpack("<II",d[ftab+i*8:ftab+i*8+8])
    fo=o+funcoff
    print("i",i,"entryoff",hex(entryoff),"funcoff",hex(funcoff),"fo",hex(fo),"raw",d[fo:fo+16].hex())
    entryOff2,nameOff=struct.unpack("<Ii",d[fo:fo+8])
    print("   entryOff2",hex(entryOff2),"nameOff",hex(nameOff) if nameOff>=0 else nameOff,"->",d[funcnametab+nameOff:funcnametab+nameOff+40] if nameOff>=0 else b"")
