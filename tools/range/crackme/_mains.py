import struct
d=open("crackme.exe","rb").read()
pe=__import__("pefile").PE("crackme.exe")
IB=pe.OPTIONAL_HEADER.ImageBase
secs=[(s.Name.rstrip(b"\x00"),s.VirtualAddress,s.Misc_VirtualSize,s.PointerToRawData,s.SizeOfRawData) for s in pe.sections]
def rva2off(rva):
    for n,va,vs,pr,sr in secs:
        if va<=rva<va+max(vs,sr): return pr+(rva-va)
o=0xec308; nfunc=2068; fnOff=0x48; pclnOff=0x5e750
funcnametab=o+fnOff; ftab=o+pclnOff
def cstr(off):
    e=d.find(b"\x00",off); return d[off:e].decode("utf-8","replace")
funcs=[]
for i in range(nfunc):
    entryoff,funcoff=struct.unpack("<II",d[ftab+i*8:ftab+i*8+8])
    fo=o+pclnOff+funcoff
    e2,nameOff=struct.unpack("<Ii",d[fo:fo+8])
    nm=cstr(funcnametab+nameOff)
    funcs.append((nm,0x1000+entryoff))
mains=[(nm,er) for nm,er in funcs if nm.startswith("main.")]
print("=== main.* functions ===")
for nm,er in mains:
    print("  %-24s entryRVA=%#x VA=%#x"%(nm,er,IB+er))
