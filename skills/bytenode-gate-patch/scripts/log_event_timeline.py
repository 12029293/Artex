"""按日期/小时统计日志中某类事件的出现次数，用于把异常与「某次改动的时间点」对齐。

用法:
    python log_event_timeline.py <日志文件> [--pattern REGEX] [--since YYYY-MM-DD] [--top N]

示例:
    python log_event_timeline.py app.log --pattern "render-process-gone|exception"
    python log_event_timeline.py vip.log --pattern "not vip|not_vip" --since 2026-11-06

用途:
    - 异常在补丁/改配置之前就存在 → 环境性或历史问题，不要归因给改动；
    - 改动之后才突然出现 → 才值得做「是不是改动导致」的验证。

说明:
    - 每行取第一个形如 2026-11-11T14:08:11 或 2026-11-11 14:08:11 的时间戳；
      没有时间戳的匹配行单独计数，不丢。
    - 编码依次尝试 utf-8 / utf-8-sig / gb18030，失败用 replace。
"""

import argparse
import collections
import io
import re
import sys

TS_RE = re.compile(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2}):(\d{2})")


def read_text(path: str) -> str:
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            with io.open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    with io.open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("logfile")
    ap.add_argument("--pattern", default="", help="正则；留空=统计所有行")
    ap.add_argument("--since", default="", help="只统计该日期及之后 YYYY-MM-DD")
    ap.add_argument("--top", type=int, default=20)
    args = ap.parse_args()

    pat = re.compile(args.pattern, re.IGNORECASE) if args.pattern else None
    text = read_text(args.logfile)

    by_date = collections.Counter()
    by_hour = collections.Counter()
    no_ts = 0
    first = last = None
    total_lines = total_hits = 0

    for line in text.splitlines():
        total_lines += 1
        if pat is not None and not pat.search(line):
            continue
        total_hits += 1
        m = TS_RE.search(line)
        if not m:
            no_ts += 1
            continue
        day, hh, mm, ss = m.group(1), m.group(2), m.group(3), m.group(4)
        if args.since and day < args.since:
            continue
        by_date[day] += 1
        by_hour[f"{day} {hh}"] += 1
        stamp = f"{day}T{hh}:{mm}:{ss}"
        first = stamp if first is None or stamp < first else first
        last = stamp if last is None or stamp > last else last

    print(f"file={args.logfile}")
    print(f"pattern={args.pattern or '(all)'}  lines={total_lines}  hits={total_hits}  no_timestamp={no_ts}")
    print(f"first={first}  last={last}")
    print("\n[按日期]")
    for d, n in sorted(by_date.items()):
        print(f"  {d}  {n}  {'#' * min(60, n)}")
    print(f"\n[按小时 top {args.top}]")
    for k, n in by_hour.most_common(args.top):
        print(f"  {k}  {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
