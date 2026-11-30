#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""盘中三判（intraday_mood.py，2026-12-01 用户：「同花顺能直接看红盘率吗」+ T+1 纠正后新增）。

一次输出三个数，09:35 用它定调当天是普涨 / 分歧 / 切换：

  ① 涨跌家数比   = 上涨家数 / 下跌家数        >2 普涨 ｜ 1~2 结构 ｜ <1 分歧
  ② 昨涨停红盘率 = 昨日涨停股今日红盘的占比    >60% 接力在 ｜ 40~60 分化 ｜ <40 退潮
  ③ 炸板率       = 曾涨停但未封住 / 曾涨停      <20% 强 ｜ 20~35 正常 ｜ >35 分歧

为什么自己做而不看同花顺：同花顺「涨停分析」页确实有昨日涨停今日表现，但它藏在二级页、
常改版、盘中刷新有延迟；这三个数用腾讯快照 + 本地日线 30 秒就能算，且口径固定可复盘。
"""
import argparse
import glob
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
QT = "https://qt.gtimg.cn/q="


def codes_all():
    """全市场代码（含创业板/科创/北交），来自本地日线库——情绪指标要看全市场，
    与「选股只许主板」是两件事，不要混。"""
    out = []
    for p in glob.glob(os.path.join(HERE, ".kline_hist", "*.json")):
        c = os.path.basename(p)[:-5]
        if len(c) == 6 and c.isdigit():
            out.append(c)
    return sorted(out)


def _sym(c):
    return ("sh" if c[0] == "6" else "bj" if c[0] in "48" else "sz") + c


def snapshot(codes, size=100):
    """腾讯批量快照：现价、昨收、今开、最高、最低、成交额。"""
    got = {}
    for i in range(0, len(codes), size):
        batch = codes[i:i + size]
        url = QT + ",".join(_sym(c) for c in batch)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                                       "Referer": "https://gu.qq.com/"})
            raw = urllib.request.urlopen(req, timeout=12).read().decode("gbk", "ignore")
        except Exception:                                        # noqa: BLE001
            continue
        for line in raw.split(";"):
            if "~" not in line:
                continue
            p = line.split("~")
            if len(p) < 40:
                continue
            try:
                code = p[2]
                got[code] = {"name": p[1], "price": float(p[3] or 0), "prev": float(p[4] or 0),
                             "open": float(p[5] or 0), "high": float(p[33] or 0),
                             "low": float(p[34] or 0), "vol": float(p[36] or 0),
                             "amt": float(p[37] or 0)}
            except Exception:                                    # noqa: BLE001
                continue
        time.sleep(0.05)
    return got


def limit_pct(code):
    return 19.9 if code.startswith(("30", "68")) else (29.9 if code.startswith(("4", "8", "92")) else 9.8)


def yesterday_limit_up():
    """昨日涨停名单：读本地日线最后一根（= 最近交易日）算涨幅。"""
    # 2026-12-01 实测：.kline_hist 里有大量票只更新到 10-30，直接取「各自最后一根」
    # 会把不同日期的涨停混在一起（红盘率算成 16%，失真）。先取**全库最新日期**，只用这一天。
    rows = []
    newest = ""
    for p in glob.glob(os.path.join(HERE, ".kline_hist", "*.json")):
        c = os.path.basename(p)[:-5]
        if not (len(c) == 6 and c.isdigit()):
            continue
        try:
            k = json.load(open(p, encoding="utf-8")).get("k") or []
        except Exception:                                        # noqa: BLE001
            continue
        if len(k) < 2:
            continue
        rows.append((c, str(k[-1][0]), float(k[-2][2]), float(k[-1][2])))
        if str(k[-1][0]) > newest:
            newest = str(k[-1][0])
    out = [c for c, d, pc, cl in rows
           if d == newest and pc and (cl / pc - 1) * 100 >= limit_pct(c) - 0.3]
    return out, newest


def main():
    ap = argparse.ArgumentParser(description="盘中三判：涨跌家数比 / 昨涨停红盘率 / 炸板率")
    ap.add_argument("--limit", type=int, default=0, help="只扫前 N 只（调试用）")
    a = ap.parse_args()
    codes = codes_all()
    if a.limit:
        codes = codes[:a.limit]
    t0 = time.time()
    snap = snapshot(codes)
    if not snap:
        print("[mood] 快照全空（网络或接口异常），本次不给结论")
        return 1
    up = dn = flat = 0
    lu = zt_open = 0
    for c, q in snap.items():
        if not q["prev"] or not q["price"]:
            continue
        pct = (q["price"] / q["prev"] - 1) * 100
        if pct > 0.01:
            up += 1
        elif pct < -0.01:
            dn += 1
        else:
            flat += 1
        lim = limit_pct(c)
        if pct >= lim - 0.3:
            lu += 1
        elif q["high"] and (q["high"] / q["prev"] - 1) * 100 >= lim - 0.3:
            zt_open += 1
    ratio = (up / dn) if dn else 99.0
    yzt, last_day = yesterday_limit_up()
    red = sum(1 for c in yzt if c in snap and snap[c]["prev"]
              and (snap[c]["price"] / snap[c]["prev"] - 1) * 100 > 0)
    red_rate = (red / len(yzt) * 100) if yzt else None
    ever = lu + zt_open
    boom = (zt_open / ever * 100) if ever else None

    def verdict(r, rr, b):
        if r is None:
            return "数据不足"
        if r > 2 and (rr is None or rr > 60):
            return "普涨"
        if r < 1.0:
            return "分歧"
        if b is not None and b > 35:
            return "分歧（炸板率高）"
        return "结构（有主线但赚钱难）"

    print("=" * 62)
    print("盘中三判｜样本 %d 只（快照 %.0fs）｜最近交易日 %s"
          % (len(snap), time.time() - t0, last_day))
    print("  ① 涨跌家数比  %s  （涨 %d / 跌 %d / 平 %d）"
          % ("%.2f" % ratio if ratio < 90 else "∞", up, dn, flat))
    print("  ② 昨涨停红盘率 %s  （%s/%d）"
          % ("%.0f%%" % red_rate if red_rate is not None else "—", red, len(yzt)))
    print("  ③ 炸板率      %s  （涨停 %d / 曾涨停未封 %d）"
          % ("%.0f%%" % boom if boom is not None else "—", lu, zt_open))
    print("  → 判定：%s" % verdict(ratio, red_rate, boom))
    return 0


if __name__ == "__main__":
    sys.exit(main())
