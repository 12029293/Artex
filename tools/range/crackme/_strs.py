d=open("crackme.exe","rb").read()
pe=__import__("pefile").PE("crackme.exe")
secs=[(s.Name.rstrip(b"\x00"),s.VirtualAddress,s.Misc_VirtualSize,s.PointerToRawData,s.SizeOfRawData) for s in pe.sections]
def rva2off(rva):
    for n,va,vs,pr,sr in secs:
        if va<=rva<va+max(vs,sr): return pr+(rva-va)
    return None
def cstr(rva):
    off=rva2off(rva)
    if off is None: return "<out of range>"
    e=d.find(b"\x00",off); return d[off:e].decode("utf-8","backslashreplace")
for rva in [0xe6a98,0xe6aa8,0xe6ab8,0xe6ac8,0xe6ad8,0x7168,0xbab40,0xe7188]:
    print(hex(rva), ascii(cstr(rva)[:70]))
