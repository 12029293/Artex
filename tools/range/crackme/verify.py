import subprocess, sys, os
KEY = 'ARTXylenp$:tA436'
EXE = r'D:\Artex\tools\range\crackme\crackme.exe'

def run(args, stdin=None):
    p = subprocess.run([EXE] + args, input=stdin, capture_output=True, timeout=30)
    return p.returncode, p.stdout

# 1) -check 正确 key
rc, out = run(['-check', KEY])
print('[1] -check correct  rc=%d out=%r' % (rc, out))

# 2) -check 错误 key
rc, out = run(['-check', 'ARTX00000000ZZZZ'])
print('[2] -check wrong    rc=%d out=%r' % (rc, out))

# 3) 交互模式，stdin 传 key + 换行
rc, out = run([], stdin=(KEY + '\r\n').encode())
print('[3] interactive     rc=%d out=%r' % (rc, out))

# 4) 交互模式，错误 key
rc, out = run([], stdin=b'WRONGKEYWRONGKEY\r\n')
print('[4] interactive bad rc=%d out=%r' % (rc, out))

# 5) 算法复核：从源码公式重新推导，验证与 KEY 一致
midPlain = 'rangeK3y'; x = 0x2A
mid = ''.join(chr(0x21 + ((ord(c) ^ x) % 0x5E)) for c in midPlain)
h = 0x811C9DC5
for b in ('ARTX' + mid).encode():
    h ^= b
    h = (h * 0x01000193) & 0xFFFFFFFF
derived = 'ARTX' + mid + ('%04X' % (h & 0xFFFF))
print('[5] derived=%r  match=%s' % (derived, derived == KEY))
