import urllib.request, urllib.error, json

BASE = 'http://127.0.0.1:8890'

def g(path, headers=None):
    h = dict(headers or {})
    r = urllib.request.Request(BASE + path, headers=h, method='GET')
    try:
        resp = urllib.request.urlopen(r, timeout=6)
        return resp.status, resp.read(600).decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read(600).decode('utf-8', 'replace')
    except Exception as e:
        return 'ERR', str(e)

print('A. /admin anon         ', g('/admin'))
print('B. /admin XFF 127.0.0.1', g('/admin', {'X-Forwarded-For': '127.0.0.1'}))
print('C. /admin XFF 10.0.0.1 ', g('/admin', {'X-Forwarded-For': '10.0.0.1'}))
print('D. /admin XFF+Host     ', g('/admin', {'X-Forwarded-For': '127.0.0.1', 'X-Forwarded-Host': 'x'}))
print('E. internal anon       ', g('/api/internal/debug'))
print('F. internal w/ token   ', g('/api/internal/debug', {'X-Internal-Token': 'internal-service-token-7f2a'}))
