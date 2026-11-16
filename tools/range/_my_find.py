import os, glob
roots = [r'D:\\Artex']
hits = []
for root in roots:
    for dirpath, dirnames, filenames in os.walk(root):
        # prune noisy
        low = dirpath.lower()
        if any(x in low for x in ['\\node_modules', '\\__pycache__', '\\.git']):
            continue
        for fn in filenames:
            if fn.endswith('.py') and ('range_server' in fn or 'range' in fn.lower()):
                p = os.path.join(dirpath, fn)
                try:
                    sz = os.path.getsize(p)
                except Exception:
                    sz = -1
                hits.append((p, sz))
for p, sz in sorted(hits):
    print(sz, p)
