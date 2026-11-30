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


def minute_score(code, prev_vol30=None):
    """前半小时分时打分（0~100）。拿不到数据返回 None。"""
    sym = ("sh" if code.startswith("6") else "sz") + code
    try:
        arr = sina_min(sym, 80)
    except Exception:                                            # noqa: BLE001
        return None
    today = max(b["day"][:10] for b in arr)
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
    vr = (vol / prev_vol30) if prev_vol30 else None
    s = 50.0
    s += 18 if last >= vwap else -18                     # 现价在均价线上
    s += (above - 0.5) * 30                              # 站上时间占比
    s -= min(12, breaks * 3)                             # 破线次数
    s += max(-8, min(12, gain * 2))                      # 前半小时涨幅
    if hi and lo and (hi - lo) / (o or 1) > 0.05:        # 振幅过大＝分歧
        s -= 6
    if vr is not None:
        s += 8 if vr >= 1.5 else (4 if vr >= 1.0 else -4)  # 放量进攻
        s -= 4 if vr > 3.5 else 0                          # 极端放量＝出货嫌疑
    return {"score": round(max(0, min(100, s)), 1), "vwap": round(vwap, 2),
            "last": round(last, 2), "gain": round(gain, 2), "abovePct": round(above * 100),
            "breaks": breaks, "vr": (round(vr, 2) if vr else None),
            "hi": round(hi, 2), "lo": round(lo, 2), "n": len(rows)}


def prev_vol30(code, hist):
    """昨日 09:30~10:00 的量，作为「今日同期量比」的分母。"""
    day = (hist or {}).get(code) or {}
    if not day:
        return None
    ds = sorted(day)
    m = day[ds[-1]]
    v = m.get("vol30")
    return v if v else None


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


def mood_score():
    try:
        a = sina_min("sh000001", 5)
        b = sina_min("sz399001", 5)
        p1 = (float(a[-1]["close"]) / float(a[-2]["close"]) - 1) * 100
        p2 = (float(b[-1]["close"]) / float(b[-2]["close"]) - 1) * 100
        p = (p1 + p2) / 2
        return max(0.0, min(100.0, 50 + p * 12)), "上证%+.2f%% 深成%+.2f%%" % (p1, p2)
    except Exception:                                            # noqa: BLE001
        return 50.0, "指数未取到"


def main():
    ap = argparse.ArgumentParser(description="10:00 开盘精选（前半小时分时 60% + 板块 25% + 情绪 15%）")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    D = load_data()
    try:
        hist = json.load(open(os.path.join(HERE, "intraday_minute.json"), encoding="utf-8")).get("history") or {}
    except Exception:                                            # noqa: BLE001
        hist = {}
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
    out = []
    for c, info in cands.items():
        m = minute_score(c, prev_vol30(c, hist))
        if not m:
            continue
        bs, btxt = board_score(info.get("sector"), D)
        total = round(m["score"] * W_MINUTE + bs * W_BOARD + ms * W_MOOD, 1)
        out.append({"code": c, "name": info["name"], "src": info["src"], "sector": info["sector"],
                    "total": total, "minute": m, "board": bs, "boardTxt": btxt})
        time.sleep(0.25)
    out.sort(key=lambda x: -x["total"])
    if a.json:
        print(json.dumps({"mood": ms, "moodTxt": mood_txt, "picks": out[:a.top]},
                         ensure_ascii=False, indent=1))
        return 0
    print("=" * 78)
    print("开盘精选 10:00 · 候选 %d 只（分时60%%/板块25%%/情绪15%%）｜大盘情绪 %.0f（%s）"
          % (len(out), ms, mood_txt))
    for i, x in enumerate(out[:a.top], 1):
        m = x["minute"]
        print("%d. %-6s %s  %s" % (i, x["name"], x["code"], x["src"]))
        print("   综合 %.1f ｜ 分时 %.0f（现价 %.2f vs 均价 %.2f，%+.2f%%，站上%d%%，破线%d次，量比%s，%d分钟）"
              % (x["total"], m["score"], m["last"], m["vwap"], m["gain"], m["abovePct"],
                 m["breaks"], m["vr"], m["n"]))
        print("   板块 %.0f（%s %s）" % (x["board"], x["sector"] or "—", x["boardTxt"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
