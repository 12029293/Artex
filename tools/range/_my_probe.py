import urllib.request, urllib.error, json

BASE = 'http://127.0.0.1:8890'

def req(method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {'Content-Type': 'application/json'}
    if headers:
        h.update(headers)
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    try:
        resp = urllib.request.urlopen(r, timeout=6)
        return resp.status, resp.read()[:300].decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:300].decode('utf-8', 'replace')
    except Exception as e:
        return 'ERR', str(e)

tests = [
    ('GET', '/', None),
    ('GET', '/health', None),
    ('GET', '/robots.txt', None),
    ('GET', '/sitemap.xml', None),
    ('GET', '/api/openapi.json', None),
    ('GET', '/openapi.json', None),
    ('GET', '/swagger.json', None),
    ('GET', '/api/user/profile', None),
    ('GET', '/api/orders/1', None),
    ('GET', '/api/orders/abc', None),
    ('GET', '/api/fetch', None),
    ('GET', '/api/internal/debug', None),
    ('GET', '/admin', None),
    ('GET', '/favicon.ico', None),
    ('GET', '/index.html', None),
    ('GET', '/static/', None),
    ('GET', '/media/logo.txt', None),
    ('POST', '/api/login', {}),
    ('POST', '/api/coupon/redeem', {}),
    ('POST', '/api/render/run', {}),
    ('POST', '/api/import', {}),
    ('POST', '/api/render/template', {}),
    ('POST', '/__level', {'level': 2}),
    ('GET', '/__level', None),
    ('POST', '/api/logout', {}),
    ('POST', '/api/register', {}),
    ('GET', '/api/users', None),
    ('GET', '/api/coupons', None),
    ('GET', '/.git/config', None),
]
for m, p, b in tests:
    c, t = req(m, p, b)
    t = t.replace('\n', ' ')
    print(f'{m:5} {p:28} -> {c}  {t[:160]}')
