import urllib.request, urllib.error, json

def post(url, data, headers):
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=10)
        return r.status, r.read().decode('utf-8','replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8','replace')

print("== T1 benign JSON {xml:<x>1</x>} ==")
print(post("http://127.0.0.1:8890/api/import",
           json.dumps({"xml":"<x>1</x>"}).encode(),
           {"Content-Type":"application/json"}))

print("== T2 raw application/xml body <x>1</x> ==")
print(post("http://127.0.0.1:8890/api/import",
           b"<x>1</x>",
           {"Content-Type":"application/xml"}))

print("== T3 text/xml with json xml key ==")
print(post("http://127.0.0.1:8890/api/import",
           json.dumps({"xml":"<x>1</x>"}).encode(),
           {"Content-Type":"text/xml"}))

print("== T4 multipart form field xml ==")
boundary = "----xxe7159"
mp = ("--"+boundary+"\r\nContent-Disposition: form-data; name=\"xml\"\r\n\r\n<x>1</x>\r\n--"+boundary+"--\r\n").encode()
print(post("http://127.0.0.1:8890/api/import", mp,
           {"Content-Type":"multipart/form-data; boundary="+boundary}))
