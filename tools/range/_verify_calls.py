import json
from sign_impl import sign, req

root_tok = sign({"sub": "root", "role": "admin", "tenant": "t0"})
admin_tok = sign({"sub": "admin", "role": "admin", "tenant": "t0"})
print("root_tok :", root_tok)
print("admin_tok:", admin_tok)
for path in ["/api/user/profile", "/api/orders/1", "/api/orders/3", "/admin"]:
    print(path, req(path, headers={"Authorization": "Bearer " + root_tok}))
    print(path, "(admin)", req(path, headers={"Authorization": "Bearer " + admin_tok}))
