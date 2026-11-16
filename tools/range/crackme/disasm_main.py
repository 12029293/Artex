import struct
from capstone import *
d=open('crackme.exe','rb').read()
IB=0x140000000
def off(rva): return 0x600+(rva-0x1000)
md=Cs(CS_ARCH_X86,CS_MODE_64); md.detail=True
def disasm(rva,size):
    print('==== %#x .. %#x ====' % (rva,rva+size))
    for ins in md.disasm(d[off(rva):off(rva)+size], IB+rva):
        print('%#x: %-24s %s %s' % (ins.address, ins.bytes.hex(), ins.mnemonic, ins.op_str))
for rva,size in [(0xb2160,0xe0),(0xb2240,0xc0),(0xb2300,0x300)]:
    disasm(rva,size)
    print()
