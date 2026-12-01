#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分时段切分（swing.py，2026-12-01 用户：分时量很关键，你为什么看错）。

为什么要有这个文件：
  2026-12-01 分析桂发祥时，我把「09:31–09:33」当成下跌段，但那三分钟是 8.65→8.68→8.73 **在涨**。
  原因是我按「紧邻 3 分钟」硬切，且被 09:31 那根 787,600 的巨量误导成砸盘 —— **用量的绝对值代替了方向**。
  结论就反了：我说「缩量上翘」，实际拉升段每分钟量是回落段的 2.4 倍。

铁律（写进 24.215）：
  · 段必须按**价格极值点**切（局部低点 → 局部高点 = 拉升；高点 → 低点 = 回落），不许按时间窗口硬切；
  · 每次给段贴标签前先断言方向（rise 必须 p_end > p_start），方向不符就重切；
  · 输出一律带「首末价 + 涨跌幅 + 总量 + 每分钟量」，只给一个比值不算数。

用法：
  python3 swing.py 002820 --date 2026-12-01
"""
import argparse
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def fetch_minutes(code, datalen=320):
    sym = ("sh" if code.startswith("6") else "sz") + code
    u = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
         "?symbol=%s&scale=1&ma=no&datalen=%d" % (sym, datalen))
    r = urllib.request.Request(u, headers={"Referer": "https://finance.sina.com.cn/",
                                           "User-Agent": "Mozilla/5.0"})
    return json.loads(urllib.request.urlopen(r, timeout=20).read())


def rows_of(arr, date):
    return [{"t": b["day"][11:16], "o": float(b["open"]), "c": float(b["close"]),
             "h": float(b["high"]), "l": float(b["low"]), "v": float(b["volume"])}
            for b in arr if str(b["day"])[:10] == date]


def swings(rows, min_move=0.004):
    """按价格极值切段。min_move = 0.4%，比这更小的抖动不算一段（否则段碎成几十个）。"""
    if len(rows) < 3:
        return []
    segs = []
    i = 0
    while i < len(rows) - 1:
        j = i
        # 找一段同向走势：直到反向幅度超过 min_move
        last_ext = i
        dirn = 0
        while j < len(rows) - 1:
            j += 1
            chg = (rows[j]["c"] / rows[last_ext]["c"] - 1)
            if dirn == 0:
                if abs(chg) >= min_move:
                    dirn = 1 if chg > 0 else -1
                    last_ext = j
            elif dirn == 1:
                if rows[j]["c"] > rows[last_ext]["c"]:
                    last_ext = j
                elif (rows[j]["c"] / rows[last_ext]["c"] - 1) <= -min_move:
                    break
            else:
                if rows[j]["c"] < rows[last_ext]["c"]:
                    last_ext = j
                elif (rows[j]["c"] / rows[last_ext]["c"] - 1) >= min_move:
                    break
        if dirn == 0:
            break
        a, b = rows[i], rows[last_ext]
        vol = sum(r["v"] for r in rows[i:last_ext + 1])
        pct = (b["c"] / a["c"] - 1) * 100
        # 方向断言：标签与价格必须一致，不一致就是切错了
        assert (dirn > 0) == (pct > 0), "切段方向与价格矛盾：%s→%s %+.2f%%" % (a["t"], b["t"], pct)
        segs.append({"dir": "拉升" if dirn > 0 else "回落", "from": a["t"], "to": b["t"],
                     "p0": a["c"], "p1": b["c"], "pct": round(pct, 2),
                     "min": last_ext - i + 1,
                     "vol": round(vol / 100),                       # 新浪 volume 单位是股 → 换手
                     "volPerMin": round(vol / 100 / max(1, last_ext - i + 1))})
        i = last_ext
        if i >= len(rows) - 1:
            break
    return segs


def main():
    ap = argparse.ArgumentParser(description="按价格极值切分时段，输出每段量价（禁止目测）")
    ap.add_argument("code")
    ap.add_argument("--date", default="")
    ap.add_argument("--min-move", type=float, default=0.004)
    a = ap.parse_args()
    arr = fetch_minutes(a.code)
    date = a.date or max(str(b["day"])[:10] for b in arr)
    rows = rows_of(arr, date)
    if len(rows) < 10:
        print("[swing] %s 无 %s 的分钟数据" % (a.code, date))
        return 1
    segs = swings(rows, a.min_move)
    print("=" * 74)
    print("%s %s ｜ %d 分钟｜开 %.2f 收 %.2f" % (a.code, date, len(rows), rows[0]["o"], rows[-1]["c"]))
    for s in segs:
        print("  %s %s→%s  %.2f→%.2f (%+.2f%%)  %2d 分钟  量 %s 手  每分钟 %s 手"
              % (s["dir"], s["from"], s["to"], s["p0"], s["p1"], s["pct"], s["min"],
                 format(s["vol"], ","), format(s["volPerMin"], ",")))
    rises = [s for s in segs if s["dir"] == "拉升"]
    falls = [s for s in segs if s["dir"] == "回落"]
    if rises and falls:
        big_r = max(rises, key=lambda x: x["pct"])
        # 必须取**紧随其后**的那一段回落（原来按“之后所有回落里最猛的一段”取，会跳到半小时后，
        # 判定直接反过来 —— 2026-12-01 就是这么错的）
        _i = segs.index(big_r)
        big_f = segs[_i + 1] if _i + 1 < len(segs) and segs[_i + 1]["dir"] == "回落" else None
        if big_f is not None:
            # 总量口径才算得准：拉升 3 分钟 vs 回落 33 分钟，按「每分钟量」会得出 0.28 这种反直觉值。
            total_ratio = big_f["vol"] / max(1, big_r["vol"])
            print("  最大拉升 %s→%s（%s 手）→ 紧随回落 %s→%s（%s 手）｜总量比 %.2f×"
                  % (big_r["from"], big_r["to"], format(big_r["vol"], ","),
                     big_f["from"], big_f["to"], format(big_f["vol"], ","), total_ratio))
            print("  判定：%s（阈值 1.5×）" % ("拉升失败——卖压吞掉买盘" if total_ratio >= 1.5
                                            else "拉升未被卖压吞掉"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
