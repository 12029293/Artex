# -*- coding: utf-8 -*-
"""
剧里剧外 API 客户端
==================
封装 api.lebuybuy.com 的调用，处理会话凭证、错误码和本项目的已知限制。

⚠️ 重要的技术约束（2025-11-30 实测，详见 FINDINGS.md）
--------------------------------------------------------
该 API 的鉴权机制是 `sign` + `_at` 双令牌，其中 `_at` 绑定**完整 query 串**：

  · 原样重放抓包 URL          → 成功
  · 改动任何**非空**参数值     → 50001 签名错误
  · 追加**空值**参数           → 成功（白名单放过空串）
  · 分页参数传任何非空值       → 50001

结果：**无法翻页**，所有列表接口只能拿服务端默认的第一页（10 条）。
这是服务端设计决定的硬限制，不是代码缺陷。

可用的能力：
  ✅ episode/trans  生成推广二维码（参数走 body，不受 query 签名约束）
  ✅ profit/user    收益汇总
  ✅ profit/sourceList  平台列表
  ✅ 各列表接口的第一页数据
  ❌ 翻页/全量/按条件筛选
"""
from __future__ import annotations

import json
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import requests

API_BASE = "https://api.lebuybuy.com"

# 固定的公共参数（参与签名，不可改）
_PUBLIC = {
    "_platform": "android",
    "_atype": "Android",
    "_av": "177",
    "is64": "1",
    "versionName": "1.7.7",
    "_app": "julijuwai",
    "_channel": "oppo",
}

# 白名单参数：空值时不影响签名，传非空值会导致 50001
# ⚠️ 因此本客户端**绝不**向这些参数传非空值
_WHITELIST_HINT = {
    "keyword", "remark", "page", "limit", "pageSize", "wp", "status",
    "type", "platform", "startTime", "endTime", "orderNo", "userId",
    "nickname", "category", "source", "identity", "title", "videoId",
    "belong", "platformStatus", "orderSort", "syncStartTime",
    "syncEndTime", "publishStartTime", "publishEndTime", "douyinId",
    "searchId", "_did", "_st",
}


class JljwError(Exception):
    """API 返回非 10000 时抛出。"""

    def __init__(self, code: Any, msg: str, endpoint: str = ""):
        self.code = code
        self.msg = msg
        self.endpoint = endpoint
        super().__init__(f"[{code}] {msg}" + (f" ({endpoint})" if endpoint else ""))

    @property
    def is_sign_error(self) -> bool:
        return str(self.code) == "50001"

    @property
    def is_rate_limited(self) -> bool:
        """50000 + 「操作频繁」= 服务端限流。"""
        return (str(self.code) == "50000"
                and ("频繁" in self.msg or "限流" in self.msg))


@dataclass
class Session:
    """一套会话凭证。"""
    uid: int
    sign: str
    at: str
    risk_token: str = "720f873a7a78eea0d59c9cca0be692b3"

    @classmethod
    def from_dict(cls, d: dict) -> "Session":
        return cls(uid=int(d["uid"]), sign=d["sign"], at=d["_at"],
                   risk_token=d.get("risk_token",
                                    "720f873a7a78eea0d59c9cca0be692b3"))

    def to_dict(self) -> dict:
        return {"uid": self.uid, "sign": self.sign, "_at": self.at,
                "risk_token": self.risk_token}


@dataclass
class Result:
    """统一返回包装，带分页限制说明。"""
    ok: bool
    data: Any = None
    error: str = ""
    total: int = 0
    truncated: bool = False       # 是否因分页限制被截断
    meta: dict = field(default_factory=dict)


class JljwClient:
    def __init__(self, session: Session, timeout: float = 30.0):
        self.s = session
        self.timeout = timeout
        self._http = requests.Session()

    # ---------- 底层 ----------
    def _url(self, endpoint: str, extra: dict | None = None) -> str:
        """拼装带签名的 URL。extra 只允许空值参数。"""
        parts = [
            ("_at", self.s.at),
            ("_platform", _PUBLIC["_platform"]),
            ("uid", str(self.s.uid)),
            ("risk_token", self.s.risk_token),
            ("_atype", _PUBLIC["_atype"]),
            ("_av", _PUBLIC["_av"]),
            ("sign", self.s.sign),
            ("is64", _PUBLIC["is64"]),
            ("versionName", _PUBLIC["versionName"]),
            ("_app", _PUBLIC["_app"]),
            ("_channel", _PUBLIC["_channel"]),
        ]
        if extra:
            for k, v in extra.items():
                if v not in ("", None):
                    raise ValueError(
                        f"参数 {k}={v!r} 非空会破坏签名 -> 50001。"
                        f"该 API 只接受白名单参数的空值。")
                parts.append((k, ""))
        qs = "&".join(
            f"{k}={urllib.parse.quote(str(v), safe='')}" for k, v in parts)
        return f"{API_BASE}{endpoint}?{qs}"

    def _headers(self) -> dict:
        return {
            "User-Agent": "jljw4Android",
            "android_versionName": _PUBLIC["versionName"],
            "android_sign": self.s.sign,
            "android_model": "23117RK66C",
            "android_osver": "15",
            "Content-Type": "application/json; charset=UTF-8",
        }

    def _get(self, endpoint: str, extra: dict | None = None) -> Any:
        url = self._url(endpoint, extra)
        try:
            r = self._http.get(url, headers=self._headers(), timeout=self.timeout)
        except requests.RequestException as exc:
            raise JljwError(-1, f"网络错误: {exc}", endpoint) from exc
        return self._unwrap(r, endpoint)

    def _post(self, endpoint: str, body: dict, retries: int = 3) -> Any:
        """POST。遇到限流自动指数退避重试。"""
        url = self._url(endpoint)
        last_exc: JljwError | None = None
        for attempt in range(retries):
            try:
                r = self._http.post(
                    url, headers=self._headers(),
                    data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                    timeout=self.timeout)
            except requests.RequestException as exc:
                raise JljwError(-1, f"网络错误: {exc}", endpoint) from exc

            try:
                return self._unwrap(r, endpoint)
            except JljwError as exc:
                if exc.is_rate_limited and attempt < retries - 1:
                    # 3s -> 8s -> 20s，给服务端冷却时间
                    wait = (3, 8, 20)[attempt]
                    time.sleep(wait)
                    last_exc = exc
                    continue
                raise
        raise last_exc or JljwError(-1, "重试耗尽", endpoint)

    @staticmethod
    def _unwrap(resp: requests.Response, endpoint: str) -> Any:
        if resp.status_code == 404:
            raise JljwError(404, "端点不存在或 HTTP 方法用错", endpoint)
        try:
            j = resp.json()
        except ValueError as exc:
            raise JljwError(-1, f"响应非 JSON: {resp.text[:120]}", endpoint) from exc
        if j.get("code") != 10000:
            raise JljwError(j.get("code"), j.get("msg", ""), endpoint)
        return j.get("data")

    # ---------- 校验 ----------
    def check_session(self) -> Result:
        """验证会话是否有效。返回用户信息。"""
        try:
            d = self._get("/api/v1/user/info")
            u = (d or {}).get("userInfo") or {}
            return Result(True, {"uid": u.get("id"), "name": u.get("name"),
                                 "phone": _mask(u.get("phone", "")),
                                 "vip": u.get("vipLevel"),
                                 "code": u.get("code")})
        except JljwError as exc:
            hint = ""
            if exc.is_sign_error:
                hint = ("会话已失效：sign/_at 过期或参数被改动。"
                        "请重新登录 App 抓包更新凭证。")
            return Result(False, error=f"{exc.msg} {hint}".strip())

    # ---------- 业务 ----------
    def generate_qrcode(self, remark: str, episode: dict) -> Result:
        """生成推广二维码海报。remark 会印在水印上。

        episode: {id, category, title}
        """
        body = {
            "category": str(episode["category"]),
            "episodeNum": 1,
            "id": int(episode["id"]),
            "isDirectMount": 0,
            "jumpMode": 2,
            "remark": remark,
            "searchId": "",
            "source": 1,
            "title": episode["title"],
        }
        try:
            d = self._post("/api/v1/episode/trans", body)
        except JljwError as exc:
            return Result(False, error=str(exc))
        d = d or {}
        info = d.get("transInfo") or {}
        return Result(True, {
            "qrCodeUrl": d.get("qrCodeUrl", ""),
            "demandId": info.get("demandId"),
            "appUrl": info.get("appUrl", ""),
            "platformName": d.get("platformName", ""),
        })

    def profit_summary(self) -> Result:
        """收益汇总：今日/本月/上月/累计。"""
        try:
            d = self._get("/api/v2/profit/user")
        except JljwError as exc:
            return Result(False, error=str(exc))
        items = (d or {}).get("items") or []
        return Result(True, {i.get("key"): i.get("value") for i in items},
                      meta={"raw": items})

    def platforms(self) -> Result:
        """可选平台/剧场列表。"""
        try:
            d = self._get("/api/v1/profit/sourceList")
        except JljwError as exc:
            return Result(False, error=str(exc))
        return Result(True, (d or {}).get("source") or [])

    def orders(self) -> Result:
        """订单列表（仅第一页，服务端固定 10 条）。"""
        try:
            d = self._get("/api/v1/order/list")
        except JljwError as exc:
            return Result(False, error=str(exc))
        d = d or {}
        items = d.get("items") or []
        return Result(
            True, [_norm_order(x) for x in items], total=len(items),
            truncated=bool(d.get("isEnd") is False),
            meta={"isEnd": d.get("isEnd"), "wp": d.get("wp")})

    def shares(self) -> Result:
        """分成列表（仅第一页）。"""
        try:
            d = self._get("/api/v1/share/list")
        except JljwError as exc:
            return Result(False, error=str(exc))
        d = d or {}
        items = d.get("list") or []
        return Result(
            True, [_norm_share(x) for x in items], total=len(items),
            truncated=bool(d.get("isEnd") is False),
            meta={"isEnd": d.get("isEnd")})

    def fans(self) -> Result:
        """粉丝列表（仅第一页）。"""
        try:
            d = self._get("/api/v1/fans/list")
        except JljwError as exc:
            return Result(False, error=str(exc))
        d = d or {}
        items = d.get("items") or []
        return Result(True, [_norm_fan(x) for x in items], total=len(items),
                      truncated=bool(d.get("isEnd") is False))

    def episodes(self, category: str = "14") -> Result:
        """漫剧列表（固定一页）。

        category 是白名单参数，传非空值会 50001。这里只取服务端默认列表。
        真正的多分类覆盖靠 build_catalog.py 用多把「抓包钥匙」实现。
        """
        try:
            d = self._get("/api/v1/episode/list")
        except JljwError as exc:
            return Result(False, error=str(exc))
        d = d or {}
        items = d.get("list") or []
        return Result(True, [_norm_episode(x) for x in items],
                      total=len(items),
                      truncated=bool(d.get("isEnd") is False))

    def generate_qrcode_for(self, remark: str, episode_id: int,
                           title: str) -> Result:
        """为指定剧生成二维码。

        ⚠️ category 必须是 "13"（转链模式），不能用剧集列表里的分类值。
        实测：category=13 时任意剧 id 都能成功；其他值一律 50000。
        title 建议用「抢先观看《剧名》」格式，与 App 行为一致。
        """
        body = {
            "category": "13",
            "episodeNum": 1,
            "id": int(episode_id),
            "isDirectMount": 0,
            "jumpMode": 2,
            "remark": remark,
            "searchId": "",
            "source": 1,
            "title": title,
        }
        try:
            d = self._post("/api/v1/episode/trans", body)
        except JljwError as exc:
            return Result(False, error=str(exc))
        d = d or {}
        info = d.get("transInfo") or {}
        return Result(True, {
            "qrCodeUrl": d.get("qrCodeUrl", ""),
            "demandId": info.get("demandId"),
            "appUrl": info.get("appUrl", ""),
            "platformName": d.get("platformName", ""),
        })


# ---------------- 归一化 ----------------
def _mask(phone: str) -> str:
    if len(phone) >= 7:
        return phone[:3] + "****" + phone[-4:]
    return phone


def _fees(raw: list) -> dict:
    """把 [{title, value, valuePre}] 转成 {title: 数值}。"""
    out = {}
    for f in raw or []:
        try:
            out[f.get("title", "")] = float(f.get("value") or 0)
        except (TypeError, ValueError):
            out[f.get("title", "")] = 0.0
    return out


def _norm_order(x: dict) -> dict:
    return {
        "id": x.get("id"),
        "orderNo": x.get("orderNo", ""),
        "title": x.get("title", ""),
        "amount": float(x.get("payAmount") or 0),
        # userTotalFee 实测与分成列表里的「充值分成」口径一致，
        # 作为这笔订单给推广人带来的收益
        "fee": float(x.get("userTotalFee") or 0),
        "status": x.get("statusName", ""),
        "time": x.get("timeStr", ""),
        "source": x.get("sourceName") or x.get("source", ""),
        "platform": x.get("platformName", ""),
        # 推广备注（生成二维码时印的水印），账户筛选就靠它反查
        "remark": x.get("remark", "") or "",
    }


def _norm_share(x: dict) -> dict:
    fees = _fees(x.get("fees"))
    items = x.get("items") or []
    drama = ""
    for it in items:
        if isinstance(it, str) and it.startswith("剧名"):
            drama = it.split("：", 1)[-1] if "：" in it else ""
    return {
        "id": x.get("id"),
        "title": x.get("title") or drama or "(未命名)",
        "category": x.get("categoryName", ""),
        "orders": int(fees.get("订单数", 0)),
        "recharge": fees.get("充值金额", 0.0),
        "rechargeShare": fees.get("充值分成", 0.0),
        "adShare": fees.get("广告分成", 0.0),
        "total": round(fees.get("充值分成", 0.0) + fees.get("广告分成", 0.0), 2),
        "settleTitle": x.get("settleTitle", ""),
        "settleTip": x.get("settleTip", ""),
    }


def _norm_fan(x: dict) -> dict:
    return {
        "userId": x.get("userId"),
        "name": x.get("name", ""),
        "remark": x.get("remarkName", ""),
        "phone": _mask(x.get("phone", "") or ""),
        "identity": x.get("identity"),
        "applyTime": x.get("applyTime", ""),
    }


def _norm_episode(x: dict) -> dict:
    return {
        "id": x.get("id"),
        "title": x.get("title", ""),
        "cover": x.get("coverImage", ""),
        "category": x.get("categoryName") or x.get("category", ""),
        "platform": x.get("platformName", ""),
    }
