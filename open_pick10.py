#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""开盘精选 10:00（open_pick10.py，2026-11-30 用户定：9:45 → 10:00，改为「前半小时分时」选股）。

用户口径（权重照抄，不自己改）：
    · 池内标的前半小时分时线 —— **权重高（60%）**
    · 板块共振 —— 权重中（25%）
    · 大盘情绪 —— 权重偏低（15%）
候选范围**只允许**：断板反包池（确认/观察）+ 陈学长池（严格/放宽/观察）。

为什么改成 30 分钟而不是 15 分钟：
  9:45 时点只有 15 分钟，均价线还没走稳、承接真假分不出（11-28 实测：15 分钟数据判「承接到位」的票，
  到 30 分钟有 4 成翻成「承接不足」）。10:00 才够判断「砸盘 → 承接 → 站上均价」这条链。
"""
import argparse
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
W_MINUTE, W_BOARD, W_MOOD = 0.60, 0.25, 0.15


def load_data():
    raw = open(os.path.join(HERE, "data.js"), encoding="utf-8").read()
    return json.loads(raw.split("=", 1)[1].rstrip().rstrip(";"))


def sina_min(sym, datalen=60):
    u = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
         "?symbol=%s&scale=1&ma=no&datalen=%d" % (sym, datalen))
    r = urllib.request.Request(u, headers={"Referer": "https://finance.sina.com.cn/",
                                           "User-Agent": "Mozilla/5.0"})
    return json.loads(urllib.request.urlopen(r, timeout=15).read())


def minute_score(code):
    """前半小时分时打分（0~100）。拿不到数据返回 None。"""
    sym = ("sh" if code.startswith("6") else "sz") + code
    try:
        # R100z300：取 600 根 1 分钟线（约 2.4 个交易日），昨日 09:30~10:00 的量
        # 从同一份响应里算——原来读 intraday_minute.json 的 vol30，而那个字段
        # 只在 rebound_quality.py 的内部统计里出现过、从没写进该文件，
        # 于是「同期量比」这一项（60% 权重里的显式子项）天天判 None，静默失效。
        arr = sina_min(sym, 600)
    except Exception:                                            # noqa: BLE001
        return None
    days = sorted({b["day"][:10] for b in arr})
    if not days:
        return None
    today = days[-1]
    rows = [b for b in arr if b["day"][:10] == today and b["day"][11:16] <= "10:00"]
    if len(rows) < 20:
        return None
    o = float(rows[0]["open"])
    last = float(rows[-1]["close"])
    amt = sum(float(b["close"]) * float(b["volume"]) for b in rows)
    vol = sum(float(b["volume"]) for b in rows)
    vwap = amt / vol if vol else last
    above = sum(1 for b in rows if float(b["close"]) >= vwap * 0.999) / len(rows)
    breaks, prev = 0, True
    for b in rows:
        ok = float(b["close"]) >= vwap * 0.999
        if not ok and prev:
            breaks += 1
        prev = ok
    hi = max(float(b["high"]) for b in rows)
    lo = min(float(b["low"]) for b in rows)
    gain = (last / o - 1) * 100
    # R100z301（2026-12-08）：`gain` 是「相对开盘价」的涨幅，遇到一字板就失效——
    # 002767 先锋电子当日 **一字跌停 -9.99%**，open==last → gain 0.00%、振幅 0、
    # 全程「站上均价」，分时拿 79 分、综合 69.0 挤进前 5。反过来一字涨停也被记 0%。
    # 改为再取一次 gtimg 的当日涨跌幅（相对**昨收**，与 12-01 mood 修法同口径），
    # 用它替换「前半小时涨幅」这一子项，并对当日跌幅≥5% 的直接判不入选。
    try:
        day_pct = gt_pct(sym)
    except Exception:                                        # noqa: BLE001
        day_pct = None
    if day_pct is not None and day_pct <= -5:
        return None
    prev_vol30 = None
    if len(days) >= 2:
        prows = [b for b in arr if b["day"][:10] == days[-2] and b["day"][11:16] <= "10:00"]
        if len(prows) >= 20:
            pv = sum(float(b["volume"]) for b in prows)
            prev_vol30 = pv or None
    vr = (vol / prev_vol30) if prev_vol30 else None
    s = 50.0
    s += 18 if last >= vwap else -18                     # 现价在均价线上
    s += (above - 0.5) * 30                              # 站上时间占比
    s -= min(12, breaks * 3)                             # 破线次数
    s += max(-8, min(12, (day_pct if day_pct is not None else gain) * 0.9))  # 当日涨幅（对昨收）
    if hi and lo and (hi - lo) / (o or 1) > 0.05:        # 振幅过大＝分歧
        s -= 6
    if vr is not None:
        s += 8 if vr >= 1.5 else (4 if vr >= 1.0 else -4)  # 放量进攻
        s -= 4 if vr > 3.5 else 0                          # 极端放量＝出货嫌疑
    return {"score": round(max(0, min(100, s)), 1), "vwap": round(vwap, 2),
            "last": round(last, 2), "gain": round(gain, 2), "abovePct": round(above * 100),
            "breaks": breaks, "vr": (round(vr, 2) if vr else None),
            "dayPct": (round(day_pct, 2) if day_pct is not None else None),
            "hi": round(hi, 2), "lo": round(lo, 2), "n": len(rows)}


def board_score(sector, D):
    if not sector:
        return 50.0, "无板块"
    tb = {b.get("name"): i for i, b in enumerate((D.get("duanban") or {}).get("topBoards") or [])}
    a = D.get("ashare") or {}
    pct = None
    for k in ("sectorsUp", "sectorsDown"):
        for s in a.get(k) or []:
            if s.get("name") == sector:
                pct = s.get("pct")
    if sector in tb:
        return min(100.0, 80 + (10 - tb[sector]) * 2), "近3日TOP%d" % (tb[sector] + 1)
    if pct is None:
        return 55.0, "板块涨幅未取到"
    return max(0.0, min(100.0, 50 + float(pct) * 4)), "昨收%+.2f%%" % float(pct)


def gt_pct(sym):
    """腾讯 gtimg 当日涨跌幅（相对**昨收**）。R100z300：原来拿 sina 5 根分钟线算，
    a[-2] 是「上一分钟」不是昨收 → 算出来的是分钟级变动（实测 10:18 上证真实 -0.38%，
    脚本报 +0.01%），情绪分恒在 50 附近。改读 gtimg 字段 32（官方涨跌幅）。"""
    u = "https://qt.gtimg.cn/q=" + sym
    r = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0",
                                           "Referer": "https://gu.qq.com/"})
    txt = urllib.request.urlopen(r, timeout=10).read().decode("gbk", "ignore")
    f = txt.split('~')
    cur, prev = float(f[3]), float(f[4])
    if not prev:
        raise ValueError("昨收为 0")
    return (cur / prev - 1) * 100


def mood_score():
    try:
        p1 = gt_pct("sh000001")
        p2 = gt_pct("sz399001")
        p = (p1 + p2) / 2
        return max(0.0, min(100.0, 50 + p * 12)), "上证%+.2f%% 深成%+.2f%%（相对昨收）" % (p1, p2)
    except Exception:                                            # noqa: BLE001
        return 50.0, "指数未取到"


def main():
    ap = argparse.ArgumentParser(description="10:00 开盘精选（前半小时分时 60% + 板块 25% + 情绪 15%）")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    D = load_data()
    cands = {}
    db = D.get("duanban") or {}
    for k, tag in (("confirmed", "断板·确认"), ("watching", "断板·观察")):
        for e in db.get(k) or []:
            cands.setdefault(str(e.get("code")), {"name": e.get("name"), "sector": e.get("sector"),
                                                  "src": tag, "form": e.get("form")})
    cp = D.get("chenPool") or {}
    for k, tag in (("strict", "陈学长·严格"), ("loose", "陈学长·放宽"), ("watching", "陈学长·观察")):
        for e in cp.get(k) or []:
            c = str(e.get("code"))
            if c in cands:
                cands[c]["src"] += "｜" + tag
            else:
                cands[c] = {"name": e.get("name"), "sector": e.get("sector"), "src": tag,
                            "form": e.get("form")}
    if not cands:
        print("[pick] 池内没有候选（断板/陈学长池为空）")
        return 0
    ms, mood_txt = mood_score()
    # 2026-12-01 用户①：弱市反包不能用「开盘强不强」当门槛。情绪分 <40 时把分时权重从 60% 降到 40%，
    # 腾出的 20% 给板块（弱市里板块/位置比开盘强弱更决定谁封板）。
    w_min, w_board, w_mood = W_MINUTE, W_BOARD, W_MOOD
    weak = ms < 40
    if weak:
        w_min, w_board = 0.40, 0.45
    out = []
    for c, info in cands.items():
        m = minute_score(c)
        if not m:
            continue
        bs, btxt = board_score(info.get("sector"), D)
        total = round(m["score"] * w_min + bs * w_board + ms * w_mood, 1)
        # ② 待二次爆发：开盘平淡（分时 <55）但站上均价、板块不弱 → 单列，不埋在末尾。
        #    实证 12-01 六只反包成功里 5 只 10:00 后才封板（红宝丽开盘 −2.95% 也板了）。
        watch = (m["score"] < 55 and m["last"] >= m["vwap"] and bs >= 55)
        out.append({"code": c, "name": info["name"], "src": info["src"], "sector": info["sector"],
                    "total": total, "minute": m, "board": bs, "boardTxt": btxt,
                    "watch": watch})
        time.sleep(0.25)
    out.sort(key=lambda x: -x["total"])
    if a.json:
        print(json.dumps({"mood": ms, "moodTxt": mood_txt, "picks": out[:a.top]},
                         ensure_ascii=False, indent=1))
        return 0
    print("=" * 78)
    print("开盘精选 10:00 · 候选 %d 只（分时%.0f%%/板块%.0f%%/情绪%.0f%%%s）｜大盘情绪 %.0f（%s）"
          % (len(out), w_min * 100, w_board * 100, w_mood * 100,
             "·弱市降开盘权重" if weak else "", ms, mood_txt))
    for i, x in enumerate(out[:a.top], 1):
        m = x["minute"]
        print("%d. %-6s %s  %s" % (i, x["name"], x["code"], x["src"]))
        print("   综合 %.1f ｜ 分时 %.0f（现价 %.2f vs 均价 %.2f，当日 %s，开盘起 %+.2f%%，站上%d%%，破线%d次，量比%s，%d分钟）"
              % (x["total"], m["score"], m["last"], m["vwap"],
                 ("%+.2f%%" % m["dayPct"]) if m.get("dayPct") is not None else "—", m["gain"],
                 m["abovePct"], m["breaks"], m["vr"], m["n"]))
        print("   板块 %.0f（%s %s）" % (x["board"], x["sector"] or "—", x["boardTxt"]))
    _w = [x for x in out if x.get("watch") and x not in out[:a.top]]
    if _w:
        print("\n待二次爆发（开盘平淡但站上均价、板块不弱 — 12-01 实测 5/6 反包票属此列）")
        for x in _w[:5]:
            m = x["minute"]
            print("   %-6s %s  现价 %.2f / 均价 %.2f（%+.2f%%）｜板块 %s"
                  % (x["name"], x["code"], m["last"], m["vwap"], m["gain"], x["boardTxt"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
