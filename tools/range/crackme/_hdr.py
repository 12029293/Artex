import struct
d=open("crackme.exe","rb").read()
for o in [0x5352b,0xec308]:
    print("=== base",hex(o),"===")
    print("raw16",d[o:o+16].hex())
    magic=d[o:o+4]; pad=d[o+4:o+6]; minLC=d[o+6]; ptrSize=d[o+7]
    print("magic",magic.hex(),"pad",pad.hex(),"minLC",minLC,"ptrSize",ptrSize)
    p=o+8
    nfunc,nfiles=struct.unpack("<QQ",d[p:p+16]); p+=16
    fields=struct.unpack("<QQQQQQ",d[p:p+48])
    print("nfunc",nfunc,"nfiles",nfiles)
    for name,val in zip(["textStart","fnOff","cuOff","fileOff","pctabOff","pclnOff"],fields):
        print("  ",name,hex(val))
