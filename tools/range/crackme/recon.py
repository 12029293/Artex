import struct, sys

d = open('crackme.exe','rb').read()
# PE section mapping: RVA -> file offset
import pefile
pe = pefile.PE('crackme.exe')
IB = pe.OPTIONAL_HEADER.ImageBase
secs = []
for s in pe.sections:
    secs.append((s.Name.rstrip(b'\x00').decode(errors='replace'),
                 s.VirtualAddress, s.Misc_VirtualSize, s.PointerToRawData, s.SizeOfRawData))
def rva2off(rva):
    for n,va,vs,pr,sr in secs:
        if va <= rva < va+max(vs,sr):
            return pr + (rva-va)
    return None
def off2rva(off):
    for n,va,vs,pr,sr in secs:
        if pr <= off < pr+sr:
            return va + (off-pr)
    return None

print('SECTIONS')
for x in secs: print('  ', x[0], hex(x[1]), hex(x[2]), 'raw', hex(x[3]), hex(x[4]))
print('imagebase', hex(IB), 'entry RVA', hex(pe.OPTIONAL_HEADER.AddressOfEntryPoint))

# find pclntab magic
magics = {
    0xFFFFFFF1: 'go1.20-1.26 (new)',
    0xFFFFFFF0: 'go1.18-1.19',
    0xFFFFFFFA: 'go1.16-1.17',
    0xFFFFFFFB: 'go1.2-1.15',
}
cands = []
for magic,ver in magics.items():
    pat = struct.pack('<I', magic)
    i = 0
    while True:
        j = d.find(pat, i)
        if j < 0: break
        # pclntab has next byte 0x00 then 0x00, and pad 0x00 0x00 after magic (8 bytes: magic, 0,0 padding)
        if d[j+4:j+8] == b'\x00\x00\x00\x00':
            cands.append((j,magic,ver))
        i = j+1
print('PCLNTAB candidates:', [(hex(o), v) for o,m,v in cands])
