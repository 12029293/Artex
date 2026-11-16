import hmac, hashlib, base64, json, sys

def b64u(d): return base64.urlsafe_b64encode(d).decode().rstrip('=')

SECRET = b'range-demo-secret-do-not-reuse'  # from range_server.py:63
sub = sys.argv[1] if len(sys.argv) > 1 else 'root'
role = sys.argv[2] if len(sys.argv) > 2 else 'admin'
tenant = sys.argv[3] if len(sys.argv) > 3 else 't0'

h = b64u(json.dumps({'alg': 'HS256', 'typ': 'JWT'}, separators=(',', ':')).encode())
p = b64u(json.dumps({'sub': sub, 'role': role, 'tenant': tenant}, separators=(',', ':')).encode())
sig = b64u(hmac.new(SECRET, f'{h}.{p}'.encode(), hashlib.sha256).digest())
print(f'{h}.{p}.{sig}')
