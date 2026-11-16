d=open("crackme.exe","rb").read()
for m,label in [(b"\xf1\xff\xff\xff","F1 go1.20+"),(b"\xf0\xff\xff\xff","F0 go1.18-19"),(b"\xfa\xff\xff\xff","FA go1.16-17"),(b"\xfb\xff\xff\xff","FB go1.2-15")]:
    i=0; hits=[]
    while True:
        j=d.find(m,i)
        if j<0: break
        hits.append(j); i=j+1
        if len(hits)>6: break
    print(label, [hex(h) for h in hits])
