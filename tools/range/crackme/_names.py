import struct
d=open("crackme.exe","rb").read()
import pefile
pe=pefile.PE("crackme.exe")
secs=[(s.Name.rstrip(b"\x00"),s.VirtualAddress,s.Misc_VirtualSize,s.PointerToRawData,s.SizeOfRawData) for s in pe.sections]
IB=pe.OPTIONAL_HEADER.ImageBase
def cstr(off):
    e=d.find(b"\x00",off); return d[off:e].decode("utf-8","replace")
base=0xec308; o=base
magic,pad,minLC,ptrSize=struct.unpack("<IHBB", d[o:o+8]); p=o+8
nfunc=struct.unpack("<Q",d[p:p+8])[0]; p+=8
nfiles=struct.unpack("<Q",d[p:p+8])[0]; p+=8
textStart,fnOff,cuOff,fileOff,pctabOff,pclnOff=struct.unpack("<6Q",d[p:p+48])
print("magic",hex(magic),"nfunc",nfunc,"nfiles",nfiles,"textStart",hex(textStart),"fnOff",hex(fnOff),"pclnOff",hex(pclnOff))
funcnametab=o+fnOff
ftab=o+pclnOff
textVA=IB+0x1000
names=[]
for i in range(nfunc):
    entryoff,funcoff=struct.unpack("<II", d[ftab+i*8:ftab+i*8+8])
    fo=o+funcoff
    entryOff2,nameOff=struct.unpack("<Ii", d[fo:fo+8])
    nm=cstr(funcnametab+nameOff)
    names.append((nm,0x1000+entryoff,textVA+entryoff))
print("sample names:")
for nm,er,va in names[:10]: print("  ",repr(nm),hex(er))
print("--- main funcs ---")
for nm,er,va in names:
    if nm.startswith("main."):
        print("  %-20s entryRVA=%#x VA=%#x"%(nm,er,va))
