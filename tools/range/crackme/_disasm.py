import struct
from capstone import *
d=open("crackme.exe","rb").read()
pe=__import__("pefile").PE("crackme.exe")
IB=pe.OPTIONAL_HEADER.ImageBase
secs=[(s.Name.rstrip(b"\x00"),s.VirtualAddress,s.Misc_VirtualSize,s.PointerToRawData,s.SizeOfRawData) for s in pe.sections]
def rva2off(rva):
    for n,va,vs,pr,sr in secs:
        if va<=rva<va+max(vs,sr): return pr+(rva-va)
def rd(rva,n): 
    off=rva2off(rva); return d[off:off+n]
md=Cs(CS_ARCH_X86,CS_MODE_64); md.detail=True
def dis(start,end,title):
    print("==== %s  [%#x..%#x) VA %#x ===="%(title,start,end,IB+start))
    code=rd(start,end-start)
    for ins in md.disasm(code,IB+start):
        rs=""
        # annotate rip-relative targets
        if "rip" in ins.op_str:
            try:
                disp=ins.operands[-1].mem.disp
                tgt=(ins.address+ins.size+disp)
                trva=tgt-IB
                s=rd(trva,32)
                z=s.find(b"\x00")
                txt=s[:z].decode("latin1") if z>=0 else s.decode("latin1")
                if all(32<=ord(c)<127 for c in txt) and len(txt)>=3:
                    rs="   ; -> %r"%txt
                else:
                    rs="   ; -> rva %#x"%trva
            except Exception as e: pass
        print("  %#x: %-20s %-8s %s%s"%(ins.address, ins.bytes.hex(), ins.mnemonic, ins.op_str, rs))
dis(0xb2160,0xb2240,"main.checksum")
print()
dis(0xb2240,0xb2300,"main.expectedKey (midBytes inlined)")
print()
dis(0xb2300,0xb2500,"main.main (-check branch)")
