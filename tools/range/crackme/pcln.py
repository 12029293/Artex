import struct
d=open('crackme.exe','rb').read()
import pefile
pe=pefile.PE('crackme.exe')
secs=[(s.Name.rstrip(b'\x00'),s.VirtualAddress,s.Misc_VirtualSize,s.PointerToRawData,s.SizeOfRawData) for s in pe.sections]
IB=pe.OPTIONAL_HEADER.ImageBase
def off2rva(off):
    for n,va,vs,pr,sr in secs:
        if pr<=off<pr+sr: return va+(off-pr)
def rva2off(rva):
    for n,va,vs,pr,sr in secs:
        if va<=rva<va+max(vs,sr): return pr+(rva-va)
base=0xec308
o=base
magic,pad,minLC,ptrSize=struct.unpack('<IHBB', d[o:o+8])
print('magic',hex(magic),'pad',pad,'minLC',minLC,'ptrSize',ptrSize)
p=o+8
nfunc=struct.unpack('<Q',d[p:p+8])[0]; p+=8
nfiles=struct.unpack('<Q',d[p:p+8])[0]; p+=8
print('nfunc',nfunc,'nfiles',nfiles)
textStart,fnOff,cuOff,fileOff,pctabOff,pclnOff=struct.unpack('<6Q',d[p:p+48])
print('textStart',hex(textStart))
print('fnOff',hex(fnOff),'cuOff',hex(cuOff),'fileOff',hex(fileOff),'pctab',hex(pctabOff),'pcln',hex(pclnOff))
funcnametab = o + fnOff
print('name[0] @fnOff:', d[funcnametab:funcnametab+40])
# functab at pclnOff: entries of (uint32 offset, uint32 funcdataoff?) Actually new format: functab entries: {entryoff uint32, funcoff uint32}
ftab = o + pclnOff
print('first functab bytes', d[ftab:ftab+40].hex())
