import re
s = open(r'D:\Artex\tools\range\range_server.py', encoding='utf-8', errors='replace').read()
print('LEN', len(s))
pat = re.compile(r'(def do_|fullmatch|re\.match|startswith|endswith|path ==|re\.compile)')
for i, l in enumerate(s.splitlines(), 1):
    if pat.search(l):
        print(i, l.rstrip())
