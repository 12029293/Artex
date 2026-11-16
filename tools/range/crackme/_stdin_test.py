import subprocess
key = 'ARTX' + 'ylenp' + chr(0x24) + ':t' + 'A436'
print('key =', key, len(key))
cases = [('LF', (key + '\n').encode()),
         ('CRLF', (key + '\r\n').encode()),
         ('noEOL', key.encode()),
         ('UTF16LE', (key + '\r\n').encode('utf-16-le'))]
for name, raw in cases:
    p = subprocess.run(['crackme.exe'], input=raw, capture_output=True)
    print(name, 'rc=', p.returncode, repr(p.stdout.decode('utf-8', 'replace').strip()))
