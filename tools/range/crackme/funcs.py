import struct
d=open('crackme.exe','rb').read()
import pefile
pe=pefile.PE('crackme.exe')
secs=[(s.Name.rstrip(b'\x00'),s.VirtualAddress,s.Misc_VirtualSize,s.PointerToRawData,s.SizeOfRawData) for s in pe.sections]
IB=pe.OPTIONAL_HEADER.ImageBase
def rva2off(rva):
    for n,va,vs,pr,sr in secs:
        if va<=rva<va+max(vs,sr): return pr+(rva-va)
def cstr(off):
    e=d.find(b'\x00',off)
    return d[off:e].decode('utf-8','replace')

base=0xec308
o=base
magic,pad,minLC,ptrSize=struct.unpack('<IHBB', d[o:o+8]); p=o+8
nfunc=struct.unpack('<Q',d[p:p+8])[0]; p+=8
nfiles=struct.unpack('<Q',d[p:p+8])[0]; p+=8
textStart,fnOff,cuOff,fileOff,pctabOff,pclnOff=struct.unpack('<6Q',d[p:p+48])
funcnametab=o+fnOff
textVA = IB + 0x1000   # .text RVA
ftab=o+pclnOff
funcs=[]
for i in range(nfunc):
    entryoff,funcoff=struct.unpack('<II', d[ftab+i*8:ftab+i*8+8])
    fo=o+funcoff
    entryOff2,nameOff=struct.unpack('<Ii', d[fo:fo+8])
    name=cstr(funcnametab+nameOff)
    va=textVA+entryoff
    funcs.append((name,entryoff,va,funcoff))
targets=['main.main','main.checksum','main.expectedKey','main.midBytes','main.func1','main.func2']
for nm,eo,va,fo in funcs:
    if nm in targets or nm.startswith('main.'):
        print('%-24s entryRVA=%#x VA=%#x funcoff=%#x' % (nm, 0x1000+eo, va, fo))
print('TOTAL',nfunc)
