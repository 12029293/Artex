# -*- coding: utf-8 -*-
"""
业务编排层：把飞书表格、剧里剧外 API、二维码处理串起来
=====================================================
三个核心用例：
  1. generate_for_table()  扫表格，为每行生成二维码并上传（主流程）
  2. preview_qrcode()      给定备注，生成二维码但不写表（单条试跑）
  3. sync_dashboard()      拉取收益/订单/分成汇总
"""
from __future__ import annotations

import os
import tempfile
import time
from dataclasses import dataclass, field
from typing import Callable

import cv2
import numpy as np

import table_store as ft
import qr_cache
from jljw_api import JljwClient, Session

# 默认漫剧素材（换剧改这里）
DEFAULT_EPISODE = {
    "id": 3087797,
    "category": "13",
    "title": "抢先观看《9.9起看全集-差三十五厘米拒征，我连夜浇混凝土封地》",
}

CROP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qrcodes")


# ---------------- 二维码处理 ----------------
def _imread_unicode(path: str):
    """OpenCV 的 imread 在 Windows 上不支持非 ASCII 路径，用 numpy 迂回。"""
    try:
        buf = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    if buf.size == 0:
        return None
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def _imwrite_unicode(path: str, img) -> bool:
    ext = os.path.splitext(path)[1] or ".png"
    ok, buf = cv2.imencode(ext, img)
    if not ok:
        return False
    buf.tofile(path)
    return True


def _detect_qr(img, want_points: bool = True):
    """多级检测二维码，返回 (内容, 四角点)。

    OpenCV 的两个检测器各有失灵场景，必须组合使用：
      · QRCodeDetector      —— 常规首选
      · QRCodeDetectorAruco —— 对某些海报（图案干扰、对比度异常）更稳
    实测 post_张三.png 用前者检不出、后者能检出，所以不能只用其中一个。
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img

    attempts = []
    for name, detector in (("detector", cv2.QRCodeDetector()),
                           ("aruco", cv2.QRCodeDetectorAruco())):
        attempts.append((name, detector, img))
        if img.ndim == 3:
            attempts.append((name + "/gray", detector, gray))

    for name, detector, im in attempts:
        try:
            res = detector.detectAndDecode(im)
        except Exception:
            continue
        data = res[0] if len(res) > 0 else ""
        pts = res[1] if len(res) > 1 else None
        if pts is not None and len(pts) > 0:
            pts = np.asarray(pts).reshape(-1, 2)
            return (data or ""), pts

    # 兜底：放大后再试（小尺寸二维码容易漏检）
    for scale in (2.0, 3.0):
        big = cv2.resize(gray, None, fx=scale, fy=scale,
                         interpolation=cv2.INTER_CUBIC)
        for name, detector in (("aruco", cv2.QRCodeDetectorAruco()),
                               ("detector", cv2.QRCodeDetector())):
            try:
                res = detector.detectAndDecode(big)
            except Exception:
                continue
            data = res[0] if len(res) > 0 else ""
            pts = res[1] if len(res) > 1 else None
            if pts is not None and len(pts) > 0:
                return (data or ""), np.asarray(pts).reshape(-1, 2) / scale

    return "", None


def crop_qrcode(poster_path: str, out_path: str) -> str:
    """从海报裁出二维码，带解码校验。

    用两个检测器组合定位四角坐标；裁完立刻再解码一次，
    解不出就抛错，避免上传扫不了的图。
    """
    img = _imread_unicode(poster_path)
    if img is None:
        raise ValueError(f"读不到海报: {poster_path}")

    data, pts = _detect_qr(img)
    if pts is None or len(pts) == 0:
        raise ValueError("海报里没检测到二维码（两个检测器均失败）")

    x0, y0 = pts.min(axis=0).astype(int)
    x1, y1 = pts.max(axis=0).astype(int)
    pad = int(max(x1 - x0, y1 - y0) * 0.10)
    h, w = img.shape[:2]
    crop = img[max(0, y0 - pad):min(h, y1 + pad),
               max(0, x0 - pad):min(w, x1 + pad)]

    ch, cw = crop.shape[:2]
    side = max(ch, cw)
    canvas = np.full((side, side, 3), 255, dtype=np.uint8)
    canvas[(side - ch) // 2:(side - ch) // 2 + ch,
           (side - cw) // 2:(side - cw) // 2 + cw] = crop

    if not _imwrite_unicode(out_path, canvas):
        raise ValueError(f"写不了图片: {out_path}")

    # 校验：裁切结果必须还能解出内容
    verify, _ = _detect_qr(canvas)
    if not verify:
        raise ValueError("裁切后二维码无法解码，可能被切断")
    return out_path


def decode_qrcode(path: str) -> str:
    """解出二维码内容（用于校验）。"""
    img = _imread_unicode(path)
    if img is None:
        return ""
    data, _ = _detect_qr(img)
    return data or ""


def make_title_matcher(allow_auto: bool = True,
                       on_unmatched: Callable[[ft.Row, str, str], None] | None = None,
                       ) -> Callable[[str], dict | None]:
    """构造剧名匹配器：输入剧名文本，搜索剧库索引，返回剧集信息。

    allow_auto     : 搜不到/为空时是否退回默认剧（False 则返回 None 跳过该剧位）
    on_unmatched   : (row, 剧名, 原因) 回调，用于日志
    """
    from episodes import get_catalog

    def match(row: ft.Row, title_text: str) -> dict | None:
        if not title_text:
            if on_unmatched:
                on_unmatched(row, "", "剧名为空")
            return DEFAULT_EPISODE if allow_auto else None

        cat = get_catalog()
        hit = cat.best(title_text)
        if hit:
            return {"id": hit.id, "title": hit.trans_title,
                    "category": "13", "matched_title": hit.title}
        if on_unmatched:
            on_unmatched(row, title_text, f"未匹配到「{title_text}」")
        return DEFAULT_EPISODE if allow_auto else None

    return match


# ---------------- 结果 ----------------
@dataclass
class RowResult:
    record_id: str
    account: str
    remark: str
    status: str            # done / skipped / failed
    message: str = ""
    qr_path: str = ""
    demand_id: int | None = None
    qr_content: str = ""
    episode_title: str = ""
    pair_no: int = 0       # 剧位序号（剧名1→1，剧名2→2…）
    drama: str = ""        # 该剧位填写的剧名原文


@dataclass
class BatchResult:
    results: list[RowResult] = field(default_factory=list)

    @property
    def done(self) -> int:
        return sum(1 for r in self.results if r.status == "done")

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.status == "skipped")

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == "failed")


# ---------------- 主流程 ----------------
def effective_remark(row: ft.Row, fallback_account: bool = True) -> str:
    """该行实际使用的推广备注。

    备注为空时用「微信名」兜底——用户只填账号和剧名、不填备注时
    也能自动分发（二维码水印上印账号名）。fallback_account=False
    则恢复严格行为：备注为空就跳过。
    """
    if row.remark:
        return row.remark
    if fallback_account:
        return (row.account or "").strip()
    return ""


def generate_for_table(client: JljwClient,
                       episode: dict | None = None,
                       force: bool = False,
                       dry_run: bool = False,
                       only_record: str | None = None,
                       matcher: Callable[[ft.Row, str], dict | None] | None = None,
                       on_progress: Callable[[str], None] | None = None,
                       remark_fallback_account: bool = True,
                       slot_filter: Callable[[int, str], bool] | None = None,
                       ) -> BatchResult:
    """扫表格，逐行 × 逐剧位生成并上传二维码。

    一行可以填多个剧（剧名1/剧名2…），每个剧位独立匹配、独立生成，
    二维码回传到与剧名成对的附件列（剧名1→二维码1，剧名2→二维码2）。

    episode : 全局固定用哪部剧（matcher 为 None 时生效）
    matcher : 按剧名文本决定用哪部剧。签名 matcher(row, title) -> dict，
              需返回 {id, title, category?}；返回 None 表示该剧位跳过
    force   : 已有二维码的剧位也重做
    dry_run : 只生成不写表
    remark_fallback_account : 备注为空时用微信名兜底（默认开）
    slot_filter : 只处理部分剧位。签名 (剧位序号, 剧名) -> bool，
              返回 False 的剧位完全不碰（新增或修改后只补对应剧位时用）
    """
    ep = episode or DEFAULT_EPISODE
    log = on_progress or (lambda _m: None)
    result = BatchResult()

    os.makedirs(CROP_DIR, exist_ok=True)
    rows = ft.rows()
    log(f"读到 {len(rows)} 行")

    if only_record:
        rows = [r for r in rows if r.record_id == only_record]
        log(f"只处理 {only_record}")

    for row in rows:
        remark = effective_remark(row, remark_fallback_account)
        if not remark:
            result.results.append(RowResult(
                row.record_id, row.account, remark, "skipped",
                "备注为空且账号也为空，跳过"))
            log(f"跳过 {row.account or row.record_id}：备注为空")
            continue

        all_pairs = ft.row_pairs(row)          # [(no, 剧名, 是否已有码)]
        if not all_pairs:
            result.results.append(RowResult(
                row.record_id, row.account, remark, "skipped",
                "没有填写剧名，跳过"))
            log(f"跳过 {row.account or row.record_id}：没有填写剧名")
            continue

        todo = [(no, title) for no, title, has in all_pairs
                if (force or not has)
                and (slot_filter is None or slot_filter(no, title))]
        if not todo:
            result.results.append(RowResult(
                row.record_id, row.account, remark, "skipped",
                "所有剧位已有二维码"))
            log(f"跳过 {row.account}：所有剧位已有二维码")
            continue

        for no, raw_title in todo:
            # 决定该剧位用哪部剧
            chosen = ep
            if matcher is not None:
                try:
                    chosen = matcher(row, raw_title)
                except Exception as exc:
                    result.results.append(RowResult(
                        row.record_id, row.account, remark, "failed",
                        f"匹配剧名出错: {exc}", pair_no=no, drama=raw_title))
                    log(f"  {row.account or row.record_id}[剧{no}] "
                        f"匹配剧名出错: {exc}")
                    continue
                if not chosen:
                    result.results.append(RowResult(
                        row.record_id, row.account, remark, "skipped",
                        f"剧名「{raw_title}」未匹配到", pair_no=no,
                        drama=raw_title))
                    continue

            ep_title = chosen.get("title", "")
            ep_id = int(chosen["id"])
            tag = f"{row.account or row.record_id}[剧{no}:{raw_title[:12]}]"
            log(f"处理 {tag}（备注={remark}，剧={ep_title[:18]}）…")
            try:
                # 0. 先查缓存：同剧同备注的二维码可复用，不必再调接口
                #    注意 force 只表示「表格里已有二维码也重做」，不代表要重新调接口——
                #    同一个（剧+备注）的码是等价的，重做也只需重新上传缓存里的图。
                cached = qr_cache.get_cache().get(ep_id, ep_title, remark)
                if cached:
                    crop = cached["path"]
                    content = cached.get("qr_content", "")
                    demand = cached.get("demand_id")
                    log(f"  命中缓存（demandId={demand}），跳过接口调用")
                    if not dry_run:
                        ft.upload_qr(row.record_id, crop, pair=no)
                        log(f"  已上传到二维码{no}（来自缓存）")
                    result.results.append(RowResult(
                        row.record_id, row.account, remark, "done",
                        f"剧{no} 命中缓存已上传" if not dry_run
                        else f"剧{no} 命中缓存（dry-run）",
                        crop, demand, content, ep_title,
                        pair_no=no, drama=raw_title))
                    time.sleep(0.3)      # 缓存路径不调生成接口，只需轻量限速上传
                    continue

                # 1. 生成海报
                gen = client.generate_qrcode_for(
                    remark, ep_id, ep_title)
                if not gen.ok:
                    err = gen.error
                    # 限流时说人话，别只丢一个错误码
                    if "操作频繁" in err or "50000" in err:
                        err = ("服务端限流。已自动重试仍失败，"
                               "请等 2-3 分钟再试，或减少批量行数。")
                    result.results.append(RowResult(
                        row.record_id, row.account, remark, "failed",
                        f"剧{no} 生成失败: {err}", pair_no=no,
                        drama=raw_title))
                    log(f"  生成失败: {err}")
                    continue

                url = gen.data["qrCodeUrl"]
                safe = "".join(c for c in row.account or row.record_id
                               if c.isalnum() or c in "-_") or row.record_id
                # 文件名必须带剧位序号：同一账号多个剧不能互相覆盖
                poster = os.path.join(CROP_DIR, f"poster_{safe}_p{no}.png")
                crop = os.path.join(CROP_DIR, f"qr_{safe}_p{no}.png")

                # 2. 下载 + 裁切
                r = client._http.get(url, timeout=60)
                r.raise_for_status()
                with open(poster, "wb") as fh:
                    fh.write(r.content)
                crop_qrcode(poster, crop)
                content = decode_qrcode(crop)

                # 存入缓存：同剧同备注下次直接复用，不再消耗接口配额
                qr_cache.get_cache().put(
                    ep_id, ep_title, remark, crop,
                    gen.data.get("demandId"), content)

                if dry_run:
                    result.results.append(RowResult(
                        row.record_id, row.account, remark, "done",
                        f"剧{no} dry-run 已生成（未上传）", crop,
                        gen.data.get("demandId"), content, ep_title,
                        pair_no=no, drama=raw_title))
                    log(f"  dry-run 完成，二维码 {os.path.getsize(crop)} 字节")
                    continue

                # 3. 上传到该剧位对应的二维码列
                ft.upload_qr(row.record_id, crop, pair=no)
                result.results.append(RowResult(
                    row.record_id, row.account, remark, "done",
                    f"剧{no} 已上传", crop, gen.data.get("demandId"),
                    content, ep_title, pair_no=no, drama=raw_title))
                log(f"  已上传到二维码{no}（demandId={gen.data.get('demandId')}）")

                # 清掉 app 目录里的上传副本，避免堆积
                p = os.path.join(os.path.dirname(ft.__file__),
                                 f"qr_{row.record_id}_p{no}.png")
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except OSError:
                    pass

                time.sleep(2.5)      # 限速：服务端对 episode/trans 有频率限制，
                                     # 1 秒会触发 50000 操作频繁
            except Exception as exc:
                result.results.append(RowResult(
                    row.record_id, row.account, remark, "failed", str(exc),
                    pair_no=no, drama=raw_title))
                log(f"  失败: {exc}")

    log(f"完成：成功 {result.done}，跳过 {result.skipped}，失败 {result.failed}")
    return result


def preview_qrcode(client: JljwClient, remark: str,
                   episode: dict | None = None,
                   episode_id: int | None = None,
                   episode_title: str | None = None) -> RowResult:
    """给定备注生成一张二维码，不写表。

    可指定具体剧：episode_id + episode_title；都用默认值时用 DEFAULT_EPISODE。
    """
    if episode_id is not None:
        eid = int(episode_id)
        title = episode_title or ""
    else:
        ep = episode or DEFAULT_EPISODE
        eid = int(ep["id"])
        title = ep["title"]

    os.makedirs(CROP_DIR, exist_ok=True)
    gen = client.generate_qrcode_for(remark, eid, title)
    if not gen.ok:
        return RowResult("", "", remark, "failed", gen.error)

    safe = "".join(c for c in remark if c.isalnum()) or "preview"
    poster = os.path.join(CROP_DIR, f"poster_{safe}.png")
    crop = os.path.join(CROP_DIR, f"qr_{safe}.png")
    r = client._http.get(gen.data["qrCodeUrl"], timeout=60)
    r.raise_for_status()
    with open(poster, "wb") as fh:
        fh.write(r.content)
    crop_qrcode(poster, crop)
    return RowResult("", "", remark, "done", "已生成", crop,
                     gen.data.get("demandId"), decode_qrcode(crop), title)


@dataclass
class Dashboard:
    user: dict = field(default_factory=dict)
    profit: dict = field(default_factory=dict)
    orders: list = field(default_factory=list)
    orders_truncated: bool = False
    shares: list = field(default_factory=list)
    shares_truncated: bool = False
    platforms: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    @property
    def total_share(self) -> float:
        return round(sum(s.get("total", 0) for s in self.shares), 2)

    @property
    def total_orders(self) -> int:
        return sum(s.get("orders", 0) for s in self.shares)


def sync_dashboard(client: JljwClient) -> Dashboard:
    """拉取仪表盘数据。各接口独立容错，单个失败不影响整体。"""
    d = Dashboard()

    r = client.check_session()
    if r.ok:
        d.user = r.data
    else:
        d.errors.append(f"会话: {r.error}")

    r = client.profit_summary()
    if r.ok:
        d.profit = r.data
    else:
        d.errors.append(f"收益: {r.error}")

    r = client.orders()
    if r.ok:
        d.orders = r.data
        d.orders_truncated = r.truncated
    else:
        d.errors.append(f"订单: {r.error}")

    r = client.shares()
    if r.ok:
        d.shares = r.data
        d.shares_truncated = r.truncated
    else:
        d.errors.append(f"分成: {r.error}")

    r = client.platforms()
    if r.ok:
        d.platforms = r.data
    else:
        d.errors.append(f"平台: {r.error}")

    return d
