# -*- coding: utf-8 -*-
# =====================================================================
# 钉钉自动化 · Python 3.10 节点「探针脚本」
# ============================================================
# 用途：贴进钉钉 AI 表格自动化的 Python 3.10 节点里跑一次，
#       用输出确认沙箱能力边界，为正式脚本做准备。
#
# 使用方法：
#   1. 自动化流程：新增或修改的记录满足条件时 → Python 3.10
#   2. 本脚本不需要入参（没配入参 params 也能跑）
#   3. 跑完后点节点看「输出」，把输出发回来
# =====================================================================

result = {}

# ---- 1. 沙箱里能用哪些库 ----
for mod in ("requests", "urllib", "PIL", "cv2", "qrcode", "numpy",
            "http.client"):
    try:
        __import__(mod)
        result["库_" + mod] = "OK"
    except Exception as e:
        result["库_" + mod] = "不可用: " + str(e)[:60]

# ---- 2. 能不能访问外网（先测钉钉自家域名，再测剧里剧外域名） ----
try:
    import urllib.request
    ctx_timeout = 10
    try:
        r = urllib.request.urlopen("https://www.dingtalk.com",
                                   timeout=ctx_timeout)
        result["外网_钉钉官网"] = "HTTP %d" % r.status
    except Exception as e:
        result["外网_钉钉官网"] = "失败: " + str(e)[:80]
    try:
        req = urllib.request.Request(
            "https://api.lebuybuy.com/", method="GET")
        r2 = urllib.request.urlopen(req, timeout=ctx_timeout)
        result["外网_剧里剧外"] = "HTTP %d" % r2.status
    except Exception as e:
        # 有响应但状态码非 200 也算「能连通」
        msg = str(e)[:80]
        result["外网_剧里剧外"] = "失败: " + msg
except Exception as e:
    result["外网"] = "urllib 不可用: " + str(e)[:80]

# ---- 3. params 到底长什么样（拿到记录字段的结构） ----
try:
    p = dict(params) if params else {}
    result["params_顶层键"] = ", ".join(list(p.keys())[:20]) or "(空)"
    # 只打印值的类型和前 40 字符，避免输出爆炸
    detail = {}
    for k, v in list(p.items())[:20]:
        detail[k] = type(v).__name__ + ":" + str(v)[:40]
    result["params_内容"] = detail
except NameError:
    result["params"] = "未定义（没配入参，正式脚本需要配）"
except Exception as e:
    result["params"] = "读取失败: " + str(e)[:80]

# ---- 4. Python 版本 / 执行环境 ----
import sys
result["python版本"] = sys.version

# ---- 输出：Text 格式直接 print；同时 output 带一份 ----
for k, v in result.items():
    print(k, "=", v)

try:
    output.update({"probe": result})
except Exception:
    pass
