import re
s = open(r'D:\Artex\tools\range\range_server.py', encoding='utf-8').read()
lines = s.split('\n')
print('total lines', len(lines))
pat = re.compile(r'def do_|self\.path|startswith\(|_session\(|path ==|route|self\._send|def handle')
for i, l in enumerate(lines, 1):
    if pat.search(l):
        print(i, l[:170])
