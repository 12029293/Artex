# -*- coding: utf-8 -*-
# =====================================================================
# 剧里剧外 · 钉钉 AI 表格自动化：二维码自动分发（海报整图版）
# =====================================================================
# 工作流：记录满足条件（处理状态为空 且 剧1..剧5 至少一个非空）时触发
#
# 本脚本完成（无需桌面软件）：
#   1. 用入参 recordId 调开放 API 自己读记录（微信名/查收益备注/剧1..剧5/码1..码5）
#   2. 每个已填剧名的剧位：匹配内置剧库（100 部）→ 调剧里剧外接口生成海报
#      （备注为空时用微信名兜底；码位已有附件的跳过不重做）
#   3. 海报原图三步上传到对应「码N」附件字段
#   4. 写「处理状态」= 已处理（防止自动化重复触发死循环）
#
# 入参只需要一个：recordId（映射触发记录的「记录ID」）
# =====================================================================

# ==================== CONFIG ====================
APP_KEY = "ding0ma3v1ljuwuitw0x"
APP_SECRET = "OWDsDKl-7g_D6Ah1fAlKPpQ4D6mCrjREsII2mlcD9UI0blCznjXG_8hCYkjt3fJD"
OPERATOR_ID = "WBFAYtK9HfoPz2QJMw4O1QiEiE"      # 路凡 的 unionId
# ==================== 以下一般不用改 ====================
BASE_ID = "1OQX0akWmxB6AwaBfNqNkKYZ8GlDd3mE"      # 表格文档节点 ID
SHEET_ID = "LJnXNz4"                                # 数据表 ID
F_WEIXIN = "微信名"
F_REMARK = "查收益备注"
F_STATUS = "处理状态"
N_SLOTS = 5                                          # 剧1..剧5 / 码1..码5
STATUS_DONE = "已处理"
RETRY_WAITS = [20, 50]                               # 撞限流后的重试等待（秒）

# ---- 剧里剧外会话凭证（来自 App 抓包，过期需更新） ----
UID = 6483483
SIGN = "Bt6NVcxOe_1Mc7xASXGJ6cUBSzfW-drKba4="
AT = "49e762f41cc0934a86d5f2e1bafd2839"
RISK = "720f873a7a78eea0d59c9cca0be692b3"

import json
import re
import time
import urllib.parse
from difflib import SequenceMatcher

# ---- HTTP 客户端：优先 requests，没有就用标准库 urllib ----
try:
    import requests
    _HAS_REQUESTS = True
except ImportError:
    import urllib.request
    import urllib.error
    _HAS_REQUESTS = False


def http_request(method, url, headers=None, data=None, timeout=20):
    """统一 HTTP 入口，返回 (status_code, bytes)。"""
    if _HAS_REQUESTS:
        r = requests.request(method, url, headers=headers, data=data,
                             timeout=timeout)
        return r.status_code, r.content
    req = urllib.request.Request(url, data=data, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def http_json(method, url, headers=None, body=None, timeout=20):
    """JSON 请求/响应封装，返回解析后的 dict。"""
    h = dict(headers or {})
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        h.setdefault("Content-Type", "application/json; charset=UTF-8")
    code, raw = http_request(method, url, h, payload, timeout)
    try:
        return code, json.loads(raw.decode("utf-8"))
    except Exception:
        return code, {"_raw": raw.decode("utf-8", "replace")[:200]}


# ---- 剧里剧外：签名 URL（与 App 抓包行为完全一致，不可改动参数顺序） ----
_JLJW_BASE = "https://api.lebuybuy.com"


def jljw_url(endpoint):
    parts = [
        ("_at", AT), ("_platform", "android"), ("uid", str(UID)),
        ("risk_token", RISK), ("_atype", "Android"), ("_av", "177"),
        ("sign", SIGN), ("is64", "1"), ("versionName", "1.7.7"),
        ("_app", "julijuwai"), ("_channel", "oppo"),
    ]
    qs = "&".join(
        "%s=%s" % (k, urllib.parse.quote(str(v), safe=""))
        for k, v in parts)
    return _JLJW_BASE + endpoint + "?" + qs


def jljw_headers():
    return {
        "User-Agent": "jljw4Android",
        "android_versionName": "1.7.7",
        "android_sign": SIGN,
        "android_model": "23117RK66C",
        "android_osver": "15",
        "Content-Type": "application/json; charset=UTF-8",
    }


def generate_poster_bytes(remark, episode_id, title):
    """调 episode/trans 生成推广海报，返回图片字节。

    撞 50000 限流时按 RETRY_WAITS 自动等待重试；全部失败才抛错
    （抛错后 main 不写任何字段，记录保持未处理状态，可稍后重试）。
    """
    body = {
        "category": "13",        # 转链模式，实测只有 13 能成功
        "episodeNum": 1,
        "id": int(episode_id),
        "isDirectMount": 0,
        "jumpMode": 2,
        "remark": remark,
        "searchId": "",
        "source": 1,
        "title": title,
    }
    attempts = [0] + RETRY_WAITS
    last_err = ""
    for i, wait in enumerate(attempts):
        if wait:
            time.sleep(wait)
        code, data = http_json("POST", jljw_url("/api/v1/episode/trans"),
                               jljw_headers(), body, timeout=30)
        if data.get("code") == 10000:
            break
        last_err = "[%s]: %s" % (data.get("code"), data.get("msg", ""))
        msg = str(data.get("msg", ""))
        rate_limited = ("频繁" in msg or str(data.get("code")) == "50000")
        if not rate_limited or i == len(attempts) - 1:
            raise RuntimeError("生成失败" + last_err)
    d = data.get("data") or {}
    url = d.get("qrCodeUrl", "")
    if not url:
        raise RuntimeError("接口未返回海报地址")
    c2, img = http_request("GET", url, timeout=30)
    if c2 != 200 or not img:
        raise RuntimeError("海报下载失败 HTTP %d" % c2)
    return img


# ---- 内置剧库（100 部，[剧名, 剧id, 平台]） ----
CATALOG = json.loads(r'''[["9.9起看全集-差三十五厘米拒征，我连夜浇混凝土封地",3087797,"抖音"],["9.9起看全集-离婚别挽留，我携幼子赴新生",3167901,"抖音"],["9.9起看全集-一场酒席，映出全村人的心意",3148590,"抖音"],["9.9起看全集-失控的大车",3226663,"抖音"],["9.9起看全集-寒雪照见亲情",3157586,"抖音"],["9.9起看全集-莞城人生",3172909,"抖音"],["9.9起看全集-小安寻亲：萌崽的幸福攻略",3053579,"抖音"],["9.9起看全集-一张罚单断十年情",3118571,"抖音"],["9.9起看全集-减肥系男神，减一斤一个亿",3214124,"抖音"],["9.9起看全集-两世红妆一梦休",3214032,"抖音"],["9.9起看全集-谁才是真正的小偷",3075225,"抖音"],["9.9起看全集-一罐陈茶赴三十年旧约",3069085,"抖音"],["9.9起看全集-黄金神瞳：从百元废石到翡翠之王",3226598,"抖音"],["9.9起看全集-给我抵押车，我反手换牦牛",3214029,"抖音"],["9.9起看全集-妹妹心疼我穷，可她婚礼酒店是我的",3110288,"抖音"],["9.9起看全集-八零恋歌：冷面丈夫的心尖宠",3093093,"抖音"],["9.9起看全集-我在哪，哪才是全省最好的胸外科",3226687,"抖音"],["9.9起看全集-北凉憨世子！他可是三朝帝师",3139442,"抖音"],["9.9起看全集-隐忍十二：病床摊牌全追回",3075116,"抖音"],["9.9起看全集-失序之年：沉默者的胜局",3172801,"抖音"],["四季合合",1267891,"抖音"],["我合枪特牛",2376021,"抖音"],["【直播】吃碰大消除",2895429,"抖音"],["王牌射手",2844022,"抖音"],["你快说句话",1981419,"抖音"],["开局托儿所",1065103,"抖音"],["【直播】我要闯个关",2982837,"抖音"],["【直播】全民拼成语",1304378,"抖音"],["羊了个羊星球发行人视频",1847940,"抖音"],["巨人大脚模拟器",2422545,"抖音"],["涡轮螺旋桨飞行模拟",3241125,"抖音"],["找茬当家",1258162,"抖音"],["【直播】救救我鸭",2210039,"抖音"],["【直播】趣玩消消",2690643,"抖音"],["【直播】我农场好大",2613135,"抖音"],["【直播】开心麻将连连消",2081983,"抖音"],["多乐升级",2376735,"抖音"],["开运麻将",1294596,"抖音"],["象棋达人",2562078,"抖音"],["赵云与阿斗",2509197,"抖音"],["妻子端午陪助理划龙舟，我让她身败名裂",1536903,"快手"],["老公为护女学生将我送进精神病院，我失忆后他却后悔了",2951276,"快手"],["妹夫太大了",1549304,"快手"],["与小姨母女同居的日子",1458870,"快手"],["校花妈妈的白人男友",1548885,"快手"],["岳母的秘密",1548106,"快手"],["黑人驴友",1549303,"快手"],["我和继父同居的日子",1549340,"快手"],["一叶知秋",1658710,"快手"],["爱意燃尽时，我归于人海",3109576,"视频号"],["公公的遗憾",1936941,"快手"],["黑人驴友",1393338,"快手"],["此去经年风起时",3170666,"快手"],["公公的秘密",984260,"快手"],["好女婿，求求了",1548878,"快手"],["校花的顺产教练",1549459,"快手"],["我给富豪做奶妈的日子",1533119,"快手"],["妈妈的外国男友",1543122,"快手"],["校花的猎物游戏",1549209,"快手"],["妙手回春",1549319,"快手"],["谁敢欺负她，我绝不原谅",2583186,"视频号"],["中秋月她只谋局不谋圆",1883642,"视频号"],["月落顾川",2687659,"视频号"],["心许于顾，时光不负",1080102,"视频号"],["我妹的升学宴，成了我婚姻的散伙饭",2924046,"视频号"],["真假替身，全员都来抱我大腿",2959176,"视频号"],["婚礼当天，我妈突然让我赶紧跑",3126066,"抖音"],["妖血尽时恩情断",2849345,"视频号"],["老机床有大用",3119185,"抖音"],["薄情郎负我，惹怒灵兽",2919800,"视频号"],["八零替嫁：我携聘礼遇良人",3029862,"抖音"],["宿舍求生：抢男女主机缘会上瘾第3季",2933627,"视频号"],["失控的大车",3213551,"抖音"],["同学会反转：角落里的继承人",3029587,"抖音"],["不周城",2983654,"视频号"],["拒绝替班后我成了总监",3037743,"抖音"],["差三十五厘米拒征，我连夜浇混凝土封地",3093967,"抖音"],["惹她夫人的马甲层出不穷",3221386,"抖音"],["谁才是真正的小偷",3074434,"抖音"],["楚小姐今天也很耀眼第二季",2955823,"视频号"],["A Vow to the Wrong Man",2201511,"海外"],["嫡女重生：我把廢爹養成皇上了",1422142,"海外"],["Prince's Imperial Prenup",2478302,"海外"],["Forced to His Side",2244794,"海外"],["The Wedding Day Do-Over",2240481,"海外"],["Heiress Revived: Father to Emperor",1422144,"海外"],["Charles Young's City Adventure",2376135,"海外"],["Pay to Rewrite Your Doom",2209108,"海外"],["The Salvation of Marriage",2214356,"海外"],["For the Throne, For Myself",2195820,"海外"],["Shadows of the Heart",1394003,"海外"],["Bloodline Betrayal",1432390,"海外"],["Messages from the Future",1495005,"海外"],["Brother, Do You Know The Remains In Your Hands Are Mine?",1164636,"海外"],["My Billionaire Father",1321727,"海外"],["At the wedding, the groom cheated, and the bride decisively exposed it",1175915,"海外"],["From Lost Heiress to Royal Highness",1161078,"海外"],["長年密かに恋をしていた叔父が、結婚記念日に出席させるためだけに私を迎えに来て中国に戻った",1165368,"海外"],["At Dad’s Wedding, I Was Mistaken for His Mistress",3108796,"海外"],["Mark Beni, Alfa Kralım",3100201,"海外"]]''')


def match_drama(text):
    """模糊匹配剧名，返回 [title, id, platform] 或 None。

    评分：完全相等 > 前缀 > 包含 > 分词全命中 > 相似度。
    同分时「抖音」平台的优先。
    """
    kw = (text or "").strip().lower()
    if not kw:
        return None
    tokens = [t for t in re.split(r"[\s，,、;；|]+", kw) if t]
    best, best_score = None, 0.0
    for title, eid, plat in CATALOG:
        t_low = title.lower()
        score = 0.0
        if t_low == kw:
            score = 100.0
        elif t_low.startswith(kw):
            score = 85.0 - len(t_low) * 0.01
        elif kw in t_low:
            score = 70.0 - t_low.index(kw) * 0.5 - len(t_low) * 0.02
        elif tokens and all(t in t_low for t in tokens):
            score = 55.0 - len(t_low) * 0.02
        else:
            ratio = SequenceMatcher(None, kw, t_low).ratio()
            if ratio >= 0.45:
                score = ratio * 40.0
        if score <= 0:
            continue
        if plat == "抖音":
            score += 2.0
        if score > best_score:
            best, best_score = [title, eid, plat], score
    return best if best_score >= 45 else None


# ---- 钉钉开放平台：token / 读记录 / 上传附件 / 更新记录 ----
def dt_access_token():
    code, d = http_json("POST", "https://api.dingtalk.com/v1.0/oauth2/accessToken",
                        body={"appKey": APP_KEY, "appSecret": APP_SECRET},
                        timeout=15)
    tok = None
    if isinstance(d, dict):
        tok = d.get("accessToken") or (d.get("result") or {}).get("accessToken")
    if not tok:
        raise RuntimeError("获取 accessToken 失败: %s" % json.dumps(d)[:200])
    return tok


def _op():
    return urllib.parse.quote(OPERATOR_ID, safe="")


def dt_read_record(tok, record_id):
    """读单条记录，返回 fields dict。"""
    url = ("https://api.dingtalk.com/v1.0/notable/bases/" + BASE_ID
           + "/sheets/" + SHEET_ID + "/records/"
           + urllib.parse.quote(str(record_id), safe="")
           + "?operatorId=" + _op())
    code, d = http_json("GET", url,
                        {"x-acs-dingtalk-access-token": tok}, timeout=15)
    if code != 200 or not isinstance(d, dict) or not d.get("fields"):
        raise RuntimeError("读记录失败: %s" % json.dumps(d, ensure_ascii=False)[:200])
    return d.get("fields") or {}


def dt_upload_image(tok, img_bytes, name):
    """三步上传：取上传信息 → PUT 文件 → 返回附件字段值。"""
    media = "image/png" if img_bytes[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
    # 1. 获取资源上传信息
    url = ("https://api.dingtalk.com/v1.0/doc/docs/resources/"
           + BASE_ID + "/uploadInfos/query?operatorId=" + _op())
    code, d = http_json("POST", url,
                        {"x-acs-dingtalk-access-token": tok},
                        {"size": len(img_bytes), "mediaType": media,
                         "resourceName": name}, timeout=15)
    result = d.get("result") or {}
    up, rid, rurl = (result.get("uploadUrl"), result.get("resourceId"),
                     result.get("resourceUrl"))
    if not up:
        raise RuntimeError("获取上传信息失败: %s" % json.dumps(d)[:200])
    # 2. PUT 文件到 uploadUrl
    c2, _ = http_request("PUT", up,
                         {"Content-Type": media}, img_bytes, timeout=30)
    if c2 not in (200, 204):
        raise RuntimeError("文件上传失败 HTTP %d" % c2)
    # 3. 组装附件字段值
    return {"filename": name, "size": len(img_bytes), "type": media,
            "url": rurl, "resourceId": rid}


def dt_update_record(tok, record_id, fields):
    url = ("https://api.dingtalk.com/v1.0/notable/bases/" + BASE_ID
           + "/sheets/" + SHEET_ID + "/records?operatorId=" + _op())
    body = {"records": [{"id": record_id, "fields": fields}]}
    code, d = http_json("PUT", url,
                        {"x-acs-dingtalk-access-token": tok}, body, timeout=20)
    if code not in (200, 204):
        raise RuntimeError("更新记录失败: %s" % json.dumps(d, ensure_ascii=False)[:200])


# ---- 读入参（兼容中文/英文字段名） ----
def pick(d, *names):
    for n in names:
        if n in d:
            v = d.get(n)
            return str(v or "").strip()
        # 宽松匹配：key 里含关键词
        for k in d:
            if n in str(k):
                v = d.get(k)
                return str(v or "").strip()
    return ""


# ---------------- main：整个脚本的入口 ----------------
def main(params):
    lines = []
    try:
        record_id = pick(params, "record_id", "recordId", "记录ID")
        if not record_id:
            return "错误：入参缺少记录ID，请在节点入参里映射触发记录的「记录ID」"

        # 读记录（拿不到就用入参兜底）
        tok0 = None
        read_err = ""
        try:
            tok0 = dt_access_token()
            fields = dt_read_record(tok0, record_id)
        except Exception as e:
            read_err = str(e)[:80]
            lines.append("读记录失败，改用入参: %s" % read_err)
            fields = {}

        def fv(*names):
            for n in names:
                v = fields.get(n)
                if v not in (None, ""):
                    return str(v).strip()
            return pick(params, *names)

        weixin = fv(F_WEIXIN, "weixin", "账号")
        remark = fv(F_REMARK, "remark", "备注")
        lines.append("记录=%s 账号=%s 备注=%s" % (record_id, weixin or "?", remark or "-"))
        if not (weixin or remark):
            if read_err:
                # 读记录失败且入参里也没有账号信息：把原因写进状态，方便排查
                try:
                    tok = tok0 or dt_access_token()
                    dt_update_record(tok, record_id,
                                     {F_STATUS: "失败: 读记录 %s" % read_err})
                except Exception:
                    pass
                return "\n".join(lines) + "\n失败: 读记录 %s" % read_err
            return "\n".join(lines) + "\n跳过：微信名和备注都为空"

        eff_remark = remark or weixin          # 备注兜底：用微信名

        # 逐剧位：已填剧名 且 码位还没有附件 的才处理
        slots = []                             # [(码字段名, 剧名, bytes, 文件名)]
        tok = None
        for n in range(1, N_SLOTS + 1):
            drama_field = "剧%d" % n
            code_field = "码%d" % n
            title_text = fv(drama_field)
            if not title_text:
                continue
            has_code = bool(fields.get(code_field))
            if has_code:
                lines.append(code_field + ": 已有附件，跳过")
                continue
            hit = match_drama(title_text)
            if not hit:
                lines.append(code_field + ": 「%s」未匹配到剧库，跳过" % title_text)
                continue
            if tok is None:
                tok = tok0 if tok0 else dt_access_token()
            ep_title = "抢先观看《%s》" % hit[0]
            img = generate_poster_bytes(eff_remark, hit[1], ep_title)
            safe = re.sub(r"[^0-9A-Za-z_-]", "_", record_id)
            slots.append((code_field, hit[0], img,
                          "qr_%s_%d.png" % (safe, n)))
            lines.append(code_field + ": 《%s》海报已生成 (%d 字节)"
                         % (hit[0], len(img)))
            time.sleep(2.5)                    # 服务端限流保护

        if not slots:
            has_drama = any(fv("剧%d" % n) for n in range(1, N_SLOTS + 1))
            if has_drama:
                # 所有剧位都已有码：不调剧里剧外接口，只标记已处理，
                # 避免之后每次编辑该行都空跑一次自动化
                tok = tok or tok0 or dt_access_token()
                dt_update_record(tok, record_id, {F_STATUS: STATUS_DONE})
                lines.append("所有剧位都已有码，已标记「已处理」（未调生成接口）")
            else:
                # 一个剧名都没有：什么都不写，用户之后填了剧名会再次触发
                lines.append("没有需要处理的剧位（未填剧名，已跳过，不写状态）")
            return "\n".join(lines)

        # 上传附件 + 写回记录
        write = {}
        for field_name, _t, img, name in slots:
            write[field_name] = [dt_upload_image(tok, img, name)]
        write[F_STATUS] = STATUS_DONE
        dt_update_record(tok, record_id, write)
        lines.append("已写入 %d 个码位并标记「已处理」" % len(slots))
        return "\n".join(lines)
    except Exception as e:
        # 失败时把原因写进「处理状态」（状态非空不满足触发条件，不会死循环；
        # 用户看到原因处理后清空状态即可重试）
        msg = str(e)[:80]
        lines.append("失败: %s" % msg)
        try:
            tok = tok0 or dt_access_token()
            dt_update_record(tok, record_id,
                             {F_STATUS: "失败: %s" % msg})
        except Exception:
            pass
        return "\n".join(lines)


# 独立试跑（本地 python qr_automation.py 时使用，沙箱内不执行）
if __name__ == "__main__":
    import sys
    print(main({"record_id": sys.argv[1] if len(sys.argv) > 1 else ""}))
