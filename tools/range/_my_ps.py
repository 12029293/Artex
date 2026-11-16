import subprocess
cmd = ['wmic', 'process', 'where', "name='python.exe'", 'get', 'ProcessId,CommandLine']
out = subprocess.run(cmd, capture_output=True, text=True)
print(out.stdout[:4000])
print('ERR', out.stderr[:800])
