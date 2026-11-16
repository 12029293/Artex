import hashlib, subprocess
d=open('crackme.exe','rb').read()
print('sha256', hashlib.sha256(d).hexdigest())
print('size', len(d))
key=open('key.txt','rb').read().decode()
p=subprocess.run(['crackme.exe','-check',key], capture_output=True)
print('KEY', key, 'rc', p.returncode, 'out', p.stdout.decode().strip(), 'err', p.stderr.decode().strip())
p2=subprocess.run(['crackme.exe','-check','WRONGCODE123456'], capture_output=True)
print('BAD rc', p2.returncode, 'out', p2.stdout.decode().strip())
