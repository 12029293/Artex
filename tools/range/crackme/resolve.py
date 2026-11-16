import struct
d=open('crackme.exe','rb').read()
import pefile
pe=pefile.PE('crackme.exe')
secs=[(s.Name.rstrip(b'\x00'),s.VirtualAddress,s.Misc_VirtualSize,s.PointerToRawData,s.SizeOfRawData) for s in pe.sections]
IB=pe.OPTIONAL_HEADER.ImageBase
def rva2off(rva):
    for n,va,vs,pr,sr in secs:
        if va<=rva<va+max(vs,sr): return pr+(rva-va)
def read_rva(rva,n):
    o=rva2off(rva); return d[o:o+n]
# build name map
base=0xec308
o=base
magic,pad,minLC,ptrSize=struct.unpack('<IHBB', d[o:o+8]); p=o+8
nfunc=struct.unpack('<Q',d[p:p+8])[0]; p+=8
nfiles=struct.unpack('<Q',d[p:p+8])[0]; p+=8
textStart,fnOff,cuOff,fileOff,pctabOff,pclnOff=struct.unpack('<6Q',d[p:p+48])
funcnametab=o+fnOff
ftab=o+pclnOff
addr2name={}
for i in range(nfunc):
    eo,fo=struct.unpack('<II',d[ftab+i*8:ftab+i*8+8])
    fptr=ftab+fo
    eOff,nOff=struct.unpack('<Ii',d[fptr:fptr+8])
    e=d.find(b'\x00',funcnametab+nOff)
    nm=d[funcnametab+nOff:e].decode('utf-8','replace') if 0<=nOff<0x20000 else '?'
    addr2name[0x1000+eo]=nm
def name_at(rva):
    return addr2name.get(rva,'?')
# resolve rip targets helper: ins end + disp
def tgt(ins_addr, ins_len, disp):
    return ins_addr+ins_len+disp
print('=== call targets (RVA) ===')
for callrva in [0x60ae0,0x60b80,0x60e20,0x18580,0xa7100,0xa71e0,0xa48c0,0x3340,0x1c280,0xad860]:
    print(hex(callrva),'->',name_at(callrva))
print()
# constants in expectedKey
# src array: lea rdx,[rip+0x28f12] at 0xb2262 len7 -> end 0xb2269
src_rva = 0xb2269+0x28f12
print('src array RVA',hex(src_rva),'bytes',read_rva(src_rva,16).hex())
# const4 in expectedKey checksum call: lea rax,[rip+0x289ad] at 0xb22b5 len7 end 0xb22bc
c4_rva = 0xb22bc+0x289ad
print('const4 RVA',hex(c4_rva),'bytes',read_rva(c4_rva,8))
print('  ascii', read_rva(c4_rva,8))
# also final lea rbx,[rip+0x28985] at 0xb22dd len7 end 0xb22e4
c4b_rva = 0xb22e4+0x28985
print('const4b RVA',hex(c4b_rva), read_rva(c4b_rva,8))
print()
# main messages
for lbl,(addr,ln,disp) in {
 'OKmsg':(0xb238a,7,0xbe0f),
 'DENIED?':(0xb23d2,7,0xbdc7),
 'banner?':(0xb241d,7,0xbd7c),
 'x':(0xb245e,7,0xbd3b),
}.items():
    r=addr+ln+disp
    print(lbl,hex(r), read_rva(r,40))
