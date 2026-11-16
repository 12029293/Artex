data = open('crackme.exe', 'rb').read()
for s in [b'ARTX', b'rangeK3y', b'OK: license accepted', b'DENIED: invalid license key',
          b'FLAG{crackme_recovered_7d21}', b'main.main', b'expectedKey', b'midBytes', b'checksum']:
    i = data.find(s)
    print('%-34s off=%s count=%d' % (s.decode(errors='replace'), (hex(i) if i >= 0 else 'NOTFOUND'), data.count(s)))
