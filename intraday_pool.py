#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""池内标的·分钟线承接体检（intraday_pool.py）。

用户 2026-11-26 20:5x：
「不要拿量比看得很重……要多个方面一起判断；加强关注分时线上的爆量异动，
  以及如果尾盘分时线有很多红柱可以加强观察。也有标的全天绿色异动多过红色，
  第二天也反包成功——需要以交易员身份判断卖盘是否有承接、或反包日题材情绪是不是很好。」

库里原来只有 `stkIntraday` 的**日级摘要**（20 个数），没有分钟价量，算不出红柱/绿柱。
本脚本按池内标的抓东财 1 分钟线（约 240 点/只），算出四件事，落 `intraday_minute.json`：

  red / green         分钟涨跌家数（红柱 = 分钟收涨）
  bursts[]            爆量分钟（量 ≥ 当日分钟中位数 × 3），带时间/方向/价格反应
  tailRedPct          14:30–15:00 红柱占比（用户点名「尾盘红柱多 → 加强观察」）
  hold                首个爆量后 15 分钟内是否再创新低（承接是否成立）

只覆盖池内 + 近 30 天反包登记的票（几十只），不对全市场跑。
"""
import argparse
import statistics
import json
import os
import sys
import time
import subprocess
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "intraday_minute.json")
# 2026-12-11 除虫：常量 BURST_K 已无任何引用（vulture 确认），删除避免"以为阈值还在生效"
EARLY = ("09:30", "10:00")
TAIL = ("14:30", "15:00")


def secid(code):
    return ("1." if code.startswith(("5", "6", "9")) else "0.") + code


def _curl(url, referer):
    return subprocess.run(["curl", "-s", "--max-time", "12",
                           "-H", "Referer: " + referer,
                           "-H", "User-Agent: Mozilla/5.0", url],
                          capture_output=True, text=True).stdout


def _tx_prefix(code):
    return ("sh" if code.startswith(("5", "6", "9")) else "sz") + code


def _sina_rows(code, scale=1, datalen=300):
    """新浪分时（2026-11-28 新增备源）：scale=1 为 1 分钟、5 为 5 分钟，均带 amount。

    为什么加它：腾讯 `minute/query` 抓 180+ 只后开始返回 JS 挑战页，本机 IP 被挡，
    50 只票只能标「无分时」。新浪是不同机房、不同限流，实测在腾讯被挡时仍可取。
    """
    sym = ("sh" if code.startswith("6") else "sz") + code
    url = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
           "?symbol=%s&scale=%d&ma=no&datalen=%d" % (sym, scale, datalen))
    txt = _curl(url, "https://finance.sina.com.cn/")
    arr = json.loads(txt)
    rows = []
    for b in arr or []:
        day = str(b.get("day") or "")
        if " " not in day:
            continue
        t = day.split(" ")[1][:5]
        rows.append({"d": day.split(" ")[0], "t": t, "c": float(b["close"]),
                     "v": float(b.get("volume") or 0), "a": float(b.get("amount") or 0)})
    if rows:
        rows[0]["res"] = scale
    return rows


_MIN_CACHE = {}


def fetch_minutes(code, retries=2):
    """分时抓取（带进程内缓存）。

    2026-12-11 性能：同一轮里 intraday_pool / rebound_quality / open_pick10 对同一只票
    会各抓一次，3 次 HTTP。这里加**进程内**缓存（键=代码，进程结束即失效），
    不跨日复用 —— 避免把昨日分时当今日（12-04 踩过日期坑）。
    """
    if code in _MIN_CACHE:
        return _MIN_CACHE[code]
    rows = _fetch_minutes_raw(code, retries)
    _MIN_CACHE[code] = rows
    return rows


def _fetch_minutes_raw(code, retries=2):
    """腾讯分钟线为主（cum 量 → 差分），东财为备。两家都限流：失败就退避，不硬打。"""
    for attempt in range(retries):
        # ① 腾讯：data.data.data = ["0930 price cumVol cumAmt", ...]
        try:
            txt = _curl("https://web.ifzq.gtimg.cn/appstock/app/minute/query?code=%s"
                        % _tx_prefix(code), "https://gu.qq.com/")
            j = json.loads(txt)
            node = ((j.get("data") or {}).get(_tx_prefix(code)) or {}).get("data") or {}
            raw = node.get("data") or []
            rows, prev = [], 0.0
            for line in raw:
                p = line.split()
                if len(p) < 3:
                    continue
                hhmm, price = p[0], float(p[1])
                cum = float(p[2])
                v = max(0.0, cum - prev)
                prev = cum
                rows.append({"t": hhmm[:2] + ":" + hhmm[2:], "c": price, "v": v})
            for r in rows:
                _d = str(node.get("date") or "")
                if len(_d) == 8 and _d.isdigit():
                    _d = "%s-%s-%s" % (_d[:4], _d[4:6], _d[6:])
                r["d"] = _d[:10]
            if len(rows) >= 60:
                return rows
        except Exception:                                       # noqa: BLE001
            pass
        # ② 新浪 1 分钟兜底（与腾讯不同机房，腾讯反爬时常仍可用）
        try:
            rows = _sina_rows(code, 1, 300)
            if len(rows) >= 60:
                return rows
        except Exception:                                       # noqa: BLE001
            pass
        # ②b 新浪 5 分钟（再被挡时的最后可用粒度；analyse 会按 res=5 放宽行数门槛）
        try:
            rows = _sina_rows(code, 5, 120)
            if len(rows) >= 30:
                return rows
        except Exception:                                       # noqa: BLE001
            pass
        # ③ 东财兜底
        try:
            txt = _curl("https://push2his.eastmoney.com/api/qt/stock/trends2/get"
                        "?secid=%s&fields1=f1,f2,f3,f4,f5&fields2=f51,f52,f53,f54,f55,f56,f57"
                        "&ndays=1&iscr=0" % secid(code), "https://quote.eastmoney.com/")
            j = json.loads(txt)
            rows = []
            for t in ((j.get("data") or {}).get("trends") or []):
                p = t.split(",")
                if len(p) >= 7:
                    rows.append({"t": p[0][-5:], "c": float(p[2]), "v": float(p[5])})
            if len(rows) >= 60:
                return rows
        except Exception:                                       # noqa: BLE001
            pass
        time.sleep(2.0 * (attempt + 1))
    return []


def _fetch_day_minutes(code):
    """腾讯 5 日 1 分钟（day/query）→ {date: rows}；只用于历史回填新指标，失败返回 {}。"""
    try:
        txt = _curl("https://web.ifzq.gtimg.cn/appstock/app/day/query?code=%s" % _tx_prefix(code),
                    "https://gu.qq.com/")
        j = json.loads(txt)
        node = ((j.get("data") or {}).get(_tx_prefix(code)) or {}).get("data") or []
        out = {}
        for day in node:
            ds = str(day.get("date") or "")
            if len(ds) != 8 or not ds.isdigit():
                continue
            d = "%s-%s-%s" % (ds[:4], ds[4:6], ds[6:])
            rows, prev = [], 0.0
            for line in day.get("data") or []:
                p = line.split()
                if len(p) < 3:
                    continue
                cum = float(p[2])
                rows.append({"t": p[0][:2] + ":" + p[0][2:], "c": float(p[1]),
                             "v": max(0.0, cum - prev), "d": d})
                prev = cum
            if rows:
                out[d] = rows
        return out
    except Exception:                                            # noqa: BLE001
        return {}


def flush_creep(rows):
    """早盘放量下杀 → 短小红柱爬升/横盘、不破下杀低点（用户 2026-12-31 口径）。

    判据（全部可复算）：
      ① 早盘 09:30~11:00 内出现低点，自第一分钟的跌幅 ≥2%（放量杀下去）；
      ② 下杀段（第一分钟→低点）向下分钟成交额占比 ≥55%（绿柱多），
         且下杀段每分钟均量 ≥ 全天均量×1.2（绿柱长）；
      ③ 低点之后不再跌破低点（容差 0.1%）；
      ④ 低点之后上涨分钟数 ≥ 下跌分钟数（小红柱一根根冒出来，≥5 根），
         且红柱均量 ≤ 下杀段均量×0.6（短/小）；
      ⑤ 收盘回到低点之上。
    返回 {"hit","t","drop","volX","gSh","rSh","creepX","hold","end"}；早盘没有 ≥2% 下杀回落 None。
    """
    rows = [r for r in rows if "09:30" <= str(r.get("t") or "") <= "15:00"]
    if len(rows) < 30:
        return None
    cl = [float(r["c"]) for r in rows]
    vv = [float(r.get("v") or 0) for r in rows]
    n = len(rows)
    mean_v = sum(vv) / n
    if mean_v <= 0:
        return None
    iw = [i for i, r in enumerate(rows) if "09:30" <= r["t"] <= "11:00"]
    if len(iw) < 10:
        return None
    il = min(iw, key=lambda i: cl[i])
    if il < 3:
        return None
    drop = (cl[il] / cl[0] - 1) * 100 if cl[0] else 0.0
    if drop > -2.0:
        return None
    leg = vv[1:il + 1]
    leg_avg = sum(leg) / len(leg) if leg else 0.0
    vol_x = leg_avg / mean_v
    gvol = sum(vv[i] for i in range(1, il + 1) if cl[i] < cl[i - 1])
    gsh = gvol / max(1e-9, sum(leg)) * 100
    up = [i for i in range(il + 1, n) if cl[i] > cl[i - 1]]
    dn = [i for i in range(il + 1, n) if cl[i] < cl[i - 1]]
    rsh = len(up) / max(1, len(up) + len(dn)) * 100
    up_avg = (sum(vv[i] for i in up) / len(up)) if up else 0.0
    creep_x = up_avg / leg_avg if leg_avg else 0.0
    low = cl[il]
    hold = min(cl[il:]) >= low * 0.999
    end = (cl[-1] / low - 1) * 100 if low else 0.0
    hit = bool(drop <= -2.0 and vol_x >= 1.2 and gsh >= 55 and hold
               and len(up) >= 5 and rsh >= 50 and creep_x <= 0.6 and end >= 0.0)
    return {"hit": hit, "t": rows[il]["t"], "drop": round(drop, 1),
            "volX": round(vol_x, 2), "gSh": round(gsh), "rSh": round(rsh),
            "creepX": round(creep_x, 2), "hold": hold, "end": round(end, 1)}


def analyse(rows):
    # 腾讯会给到 15:00 之后（15:00–15:30 收盘竞价区，量=0、价不动）——不裁掉会把
    # 「尾盘红柱占比」算成 0%、「尾盘量占比」算成 1%（2026-11-26 实测）。
    coarse = bool(rows and rows[0].get("res") == 5)
    # 2026-11-29 用户：「破 6 次我怎么看只有 1 次」——根因：新浪一次取 300 根 = **两天**，
    # 旧代码只按时间 HH:MM 裁剪、不按日期，前一天与当天的分钟被混成一天：
    # 均价线被前一日成交额拉偏（26.207 → 25.998）、破线次数凭 250 分钟变 300 分钟虚增。
    # 现在先取最新那一天的日期，再按日期过滤。
    _ds = [r.get("d") for r in rows if r.get("d")]
    if _ds:
        _last = max(_ds)
        rows = [r for r in rows if r.get("d") == _last]
    rows = [r for r in rows if "09:30" <= r["t"] <= "15:00"]
    if len(rows) < (30 if coarse else 60):
        return None
    # 基线取 09:40–14:30：开盘 5 分钟与尾盘 30 分钟的量天然偏大，
    # 放进基线会把它们自己标成「爆量」（实测虚高到 35 次）。
    base = [r["v"] for r in rows if "09:40" <= r["t"] <= "14:30" and r["v"] > 0]
    vols = base or [r["v"] for r in rows if r["v"] > 0]
    if not vols:
        return None
    # 爆量判定看「全天最大 5 分钟且 ≥ 日均 2 倍」（见下），不再算基线中位数
    red = green = flat = 0
    for i in range(1, len(rows)):
        if rows[i]["v"] <= 0:      # 无成交分钟不算红绿（价格只是没动）
            continue
        d = rows[i]["c"] - rows[i - 1]["c"]
        if d > 0:
            red += 1
        elif d < 0:
            green += 1
        else:
            flat += 1
    # 「爆量异动」取全天成交最大的 5 分钟（且 ≥ 当日均量 2 倍），而不是「超过某阈值就算」——
    # 后者在封板股身上会产出 40+ 个「爆量」（封板后量近乎为 0，基线被拉平），没有解释力。
    day_mean = statistics.mean([r["v"] for r in rows if r["v"] > 0]) if rows else 0
    top = sorted([r for r in rows if r["v"] > 0], key=lambda r: r["v"], reverse=True)[:5]
    bursts = []
    for r in sorted(top, key=lambda r: r["t"]):
        if day_mean and r["v"] < day_mean * 2:
            continue
        k = rows.index(r)
        nxt = rows[k + 1]["c"] - r["c"] if k + 1 < len(rows) else 0
        bursts.append({"t": r["t"], "x": round(r["v"] / max(1e-9, day_mean), 1),
                       "dir": "红" if nxt > 0 else ("绿" if nxt < 0 else "平")})
    # ---- 承接 vs 出货：看「砸盘绿柱」与「承接红柱」的量能对比（2026-11-28 用户）----
    # 用户举的两种典型：① 开盘一堆长绿柱往下砸，后面一堆小红柱承接；
    #                  ② 开盘 1 根长绿 → 几根中长绿 → 出现等量红柱。
    # 判的不是「红多绿多」，而是**接盘量能不能对上砸盘量、低位有没有大单接、低点还下不下移**。
    def _runs(seq, pred):
        out, cur = [], []
        for i, x in enumerate(seq):
            if pred(i):
                cur.append(i)
            elif cur:
                out.append(cur); cur = []
        if cur:
            out.append(cur)
        return out
    dirs = [0] * len(rows)
    for i in range(1, len(rows)):
        d = rows[i]["c"] - rows[i - 1]["c"]
        dirs[i] = 1 if d > 0 else (-1 if d < 0 else 0)
    g_runs = _runs(rows, lambda i: dirs[i] < 0 and rows[i]["v"] > 0)
    r_runs = _runs(rows, lambda i: dirs[i] > 0 and rows[i]["v"] > 0)
    absorb = None
    if not g_runs:
        absorb = {"verdict": "无砸盘", "ratio": None, "redN": 0, "greenN": 0}
    if g_runs:
        g_best = max(g_runs, key=lambda g: sum(rows[i]["v"] for i in g))
        g_sum = sum(rows[i]["v"] for i in g_best)
        g_max = max(rows[i]["v"] for i in g_best)
        g_end = g_best[-1]
        # 承接窗口：砸盘结束后 60 分钟内
        win_r = [r for r in r_runs if g_end < r[0] <= g_end + 60]
        r_sum = sum(rows[i]["v"] for r in win_r for i in r)
        r_max = max((rows[i]["v"] for r in win_r for i in r), default=0)
        low_after = min(rows[i]["c"] for i in range(g_end, len(rows)))
        low_at = min(rows[i]["c"] for i in g_best)
        new_low = low_after < low_at * 0.995
        r_n = sum(1 for r in win_r for i in r)          # 承接窗口里红柱根数
        ratio = round(r_sum / g_sum, 2) if g_sum else None
        # 用户 2026-11-28 的两种典型：①一堆长绿后「一堆小红」也能接住 → 红柱根数是证据；
        # ②1 根长绿 + 几根中绿后「等量红柱」→ 量比是证据。两者都要认，不能只看量比。
        if ratio is None:
            verdict = "无砸盘"
        elif new_low and ratio < 0.6:
            verdict = "出货嫌疑"                            # 砸完还创新低、买盘接不住
        elif ratio < 0.30:
            verdict = "出货嫌疑"                            # 接盘量不到砸盘量 3 成
        elif (ratio >= 0.5 or r_n >= 5) and not new_low:
            verdict = "承接到位"                            # 量能对得上，或小红柱持续接
        else:
            verdict = "承接不足"
        absorb = {"verdict": verdict, "ratio": ratio, "greenSum": round(g_sum),
                  "redSum": round(r_sum), "greenMax": round(g_max), "redMax": round(r_max),
                  "greenN": len(g_best), "redN": r_n, "newLow": bool(new_low),
                  "greenStart": rows[g_best[0]]["t"], "greenEnd": rows[g_end]["t"]}

    # 尾盘红柱占比
    tail = [r for r in rows if TAIL[0] <= r["t"] <= TAIL[1] and r["v"] > 0]
    tail_red = sum(1 for i in range(1, len(tail)) if tail[i]["c"] > tail[i - 1]["c"])
    tail_green = sum(1 for i in range(1, len(tail)) if tail[i]["c"] < tail[i - 1]["c"])
    tail_pct = round(tail_red / max(1, tail_red + tail_green) * 100)
    tail_vol = round(sum(r["v"] for r in tail) / max(1e-9, sum(r["v"] for r in rows)) * 100)
    # 承接：首个爆量后 15 分钟是否再创新低
    hold = None
    if bursts:
        i0 = next((i for i, r in enumerate(rows) if r["t"] == bursts[0]["t"]), 0)
        base = min(r["c"] for r in rows[:i0 + 1])
        win = rows[i0 + 1:i0 + 16]
        hold = bool(win) and min(r["c"] for r in win) >= base * 0.995
    limit_up = bool(tail) and len({round(r["c"], 2) for r in tail}) == 1 and tail[-1]["c"] >= max(r["c"] for r in rows)
    # 2026-11-26 21:xx 用户：「也有标的全天绿多红少，第二天照样反包成功，不要一杆子打死」。
    # 红绿数量只作辅助；真正看三件事：收盘离最低多远（托住没有）、尾盘 30 分钟拉起还是砸下、
    # 最后一次爆量谁在进场。三者合起来才叫承接。
    day_low = min(r["c"] for r in rows)
    close_low_pct = round((rows[-1]["c"] / day_low - 1) * 100, 2) if day_low else None
    tail_lift = (round((tail[-1]["c"] / tail[0]["c"] - 1) * 100, 2) if len(tail) >= 2 else None)
    _vn = sum(r["c"] * r["v"] for r in rows); _vd = sum(r["v"] for r in rows)
    vwap = round(_vn / _vd, 3) if _vd else None
    above_vwap = (rows[-1]["c"] >= vwap) if vwap else None
    # 2026-11-28 用户：不要只写「收盘站上均价线」——要说明**盘中**站上没站上、
    # 破了几次、跌破多久才收回、收盘没站上但盘中站上过、还是全天被压制只触碰过几次。
    # 这里按「运行均价线」（每分钟累计成交额/累计量，与行情软件一致）逐分钟判位置。
    run_v, amt, vol = [], 0.0, 0.0
    _has_amt = any(r.get("a") for r in rows)
    for r in rows:
        amt += (r["a"] if _has_amt and r.get("a") else r["c"] * r["v"]); vol += r["v"]
        run_v.append(amt / vol if vol else r["c"])
    # 破线要「真跌破」：收盘价低于均价线 0.1% 以上才算，否则贴着线抖一下就记一次（用户看到就是虚增）
    above = [rows[i]["c"] >= run_v[i] * (1 - 0.001) for i in range(len(rows))]
    above_pct = round(sum(1 for x in above if x) / len(above) * 100)
    # 跌破区间（由上→下，到回线为止）
    segs, inb, st = [], False, 0
    for i, a in enumerate(above):
        if not a and not inb:
            inb, st = True, i
        elif a and inb:
            inb = False; segs.append((st, i))
    if inb:
        segs.append((st, len(above)))
    break_n = len(segs)
    # 最后一次跌破的时间（说「尾盘跌破」必须有依据，不能凭收盘价在下方就下这个结论）
    last_break_t = rows[segs[-1][0]]["t"] if segs else None
    below_max = max((b - a for a, b in segs), default=0)
    first_rec = (segs[0][1] - segs[0][0]) if segs else None
    # 触碰：在下方但距线 ≤0.3%（含刚突破一点又被打回），按连续段计数
    touch_n, prev_t = 0, False
    for i in range(1, len(rows)):
        if not above[i]:
            gap = (run_v[i] - rows[i]["c"]) / max(1e-9, run_v[i]) * 100
            t = gap <= 0.3
            if t and not prev_t:
                touch_n += 1
            prev_t = t
        else:
            prev_t = False
    last_burst_dir = bursts[-1]["dir"] if bursts else None
    early = [b for b in bursts if EARLY[0] <= b["t"] <= EARLY[1]]
    # 2026-12-01 用户：「今天有拉升但卖盘太多」要单独成一类 —— 拉升成功与失败的区别，
    # 不在拉升那一刻的量，而在**拉升总量 vs 随后回落总量**。桂发祥：拉 29,421 手、回落 43,651 手
    # （卖多 48%），且跌破拉升起点 8.60 → 拉升失败。
    _hi_i = max(range(len(rows)), key=lambda i: float(rows[i]["c"]))
    _pre = rows[:_hi_i + 1] or rows
    _lo_i = min(range(len(_pre)), key=lambda i: float(_pre[i]["c"]))
    _rise_vol = sum(float(rows[i]["v"]) for i in range(_lo_i, _hi_i + 1))
    _fall_vol = sum(float(rows[i]["v"]) for i in range(_hi_i, len(rows)))
    _rise_pct = (float(rows[_hi_i]["c"]) / float(rows[_lo_i]["c"]) - 1) * 100 if float(rows[_lo_i]["c"]) else 0
    # 2026-12-07 用户：「虽然绿柱很多但跌的百分比不高，也是承接强的体现」。
    # 量化：① 最长「连续下跌段」的每 1% 跌幅消耗量（越大＝越砸不动）；② 该段后 60 分钟红/绿量比。
    # 口径注意：腾讯分钟线的 o 与 c 常相等（只有最后价），**红绿必须按「与上一分钟收盘比」判**，
    # 不能按 c<o —— 否则永远找不到绿段（这里踩过一次，返回 None）。
    _cl = [float(r.get("c") if r.get("c") is not None else (r.get("close") or 0)) for r in rows]

    def _amt(r):
        if r.get("a"):
            return float(r["a"]) / 1e8
        return float(r.get("v") or r.get("volume") or 0) / 1e4

    _best = (0.0, 0, 0)
    _i = 1
    while _i < len(_cl):
        if _cl[_i] < _cl[_i - 1]:
            _j, _acc = _i, 0.0
            while _j < len(_cl) and _cl[_j] < _cl[_j - 1]:
                _acc += _amt(rows[_j])
                _j += 1
            if _acc > _best[0]:
                _best = (_acc, _i, _j)
            _i = _j
        else:
            _i += 1
    fall_cost = fall_recover = None
    if _best[0] > 0 and _best[1] > 0:
        try:
            _p0, _p1 = _cl[_best[1] - 1], _cl[min(_best[2], len(_cl)) - 1]
            _fall = (_p1 / _p0 - 1) * 100
            if _fall < -0.05:
                fall_cost = round(_best[0] / abs(_fall), 3)
        except Exception:                                        # noqa: BLE001
            pass
        _after = list(range(_best[2], min(_best[2] + 60, len(_cl))))
        _r = sum(_amt(rows[k]) for k in _after if _cl[k] >= _cl[k - 1])
        _g2 = sum(_amt(rows[k]) for k in _after if _cl[k] < _cl[k - 1])
        fall_recover = round(_r / _g2, 2) if _g2 else None

    verdict = None
    if _rise_pct >= 1.5 and _rise_vol > 0 and _fall_vol > _rise_vol * 1.5:
        verdict = "拉升失败（卖压 %.1f 倍于买盘）" % (_fall_vol / _rise_vol)
    elif break_n >= 3 and above_pct < 40:
        verdict = "弱势震荡（破线 %d 次、仅 %d%% 时间在均价上）" % (break_n, above_pct)
    return {
        # 2026-12-02 00:2x 实测：原来取 datetime.now() 的日期，**凌晨跑会把 12-01 的分时标成 12-02**，
        # 历史缓存里同一天出现两个 date、复盘对照全错。改为取数据里最后一根分钟线的日期。
        "date": str(rows[-1].get("d") or "")[:10] or datetime.now().strftime("%Y-%m-%d"),
        "n": len(rows), "red": red, "green": green, "flat": flat,
        "burstN": len(bursts), "bursts": bursts[:6],
        "earlyBurst": len(early),
        "tailRedPct": (None if limit_up else tail_pct),
        "tailVolPct": tail_vol, "limitUp": limit_up,
        "closeLowPct": close_low_pct, "tailLift": tail_lift,
        "vwap": vwap, "aboveVwap": above_vwap, "lastBurstDir": last_burst_dir,
        "abovePct": above_pct, "breakN": break_n, "belowMaxMin": below_max,
        "firstRecoverMin": first_rec, "touchN": touch_n,
        "endAbove": bool(above[-1]), "wasAbove": any(above),
        "lastBreakT": last_break_t,
        "pullVerdict": verdict, "fallCost": fall_cost, "fallRecover": fall_recover, "riseVol": round(_rise_vol), "fallVol": round(_fall_vol),
        "risePct": round(_rise_pct, 2),
        "hold": hold, "absorb": absorb,
        "flushCreep": (None if coarse else flush_creep(rows)),
        "verdict": ("红多且尾盘强" if red > green and tail_pct >= 55 else
                    "红绿相当" if abs(red - green) <= 0.2 * max(1, red + green) else
                    "绿多" if green > red else "红多"),
    }


def collect_codes(D):
    codes, names = [], {}
    db = D.get("duanban") or {}
    cp = D.get("chenPool") or {}
    for key in ("confirmed", "watching"):
        for e in db.get(key) or []:
            c = str(e.get("code") or "")
            if c:
                codes.append(c)
                names[c] = e.get("name") or ""
    for key in ("strict", "loose", "watching"):
        for e in cp.get(key) or []:
            c = str(e.get("code") or "")
            if c:
                codes.append(c)
                names[c] = e.get("name") or ""
    # 2026-11-28 用户「很多标的都没分时」真正的根因：成功池的票当天已从确认/观察池移出，
    # 这里从来没采过它们 → 弹窗「量能解读」只能显示「无分时数据」。成功池也要抓（判定主动/情绪要用）。
    for key in ("success",):
        for e in db.get(key) or []:
            c = str(e.get("code") or "")
            if c:
                codes.append(c)
                names[c] = e.get("name") or ""
        for e in cp.get(key) or []:
            c = str(e.get("code") or "")
            if c:
                codes.append(c)
                names[c] = e.get("name") or ""
    try:
        log = json.load(open(os.path.join(HERE, "rebound_log.json"), encoding="utf-8"))
        for it in log.get("items") or []:
            c = str(it.get("code") or "")
            if c:
                codes.append(c)
                names.setdefault(c, it.get("name") or "")
    except Exception:                                            # noqa: BLE001
        pass
    # 2026-11-30 用户：「失效池也抓分时」——要能对比「前一天什么样、今天什么样」，
    # 复盘为什么反包失效。只抓**最近 5 个交易日内归档**的（全量 200 只会撞反爬），
    # 并按归档日倒序，保证最新的先抓到。
    try:
        from common import trading_days_between
    except Exception:                                            # noqa: BLE001
        trading_days_between = None
    today_iso = str((D.get("ashare") or {}).get("tradeDate") or "")[:10]
    fails = []
    for src, arr in (("duanban", (D.get("duanban") or {}).get("failPool") or []),
                     ("chen", (cp or {}).get("failPool") or [])):
        for e in arr:
            c = str(e.get("code") or "")
            if not c:
                continue
            d = str(e.get("archivedDate") or e.get("failedDate") or e.get("entryDate") or "")[:10]
            age = 99
            if d and today_iso:
                try:
                    age = trading_days_between(d, today_iso) if trading_days_between else 0
                except Exception:                                # noqa: BLE001
                    age = 0
            fails.append((age, d, c, e.get("name") or ""))
    fails.sort(key=lambda x: x[1], reverse=True)
    for age, d, c, n in fails:
        if age is not None and age <= 5:
            codes.append(c)
            names.setdefault(c, n)
    return list(dict.fromkeys(codes)), names


def main():
    ap = argparse.ArgumentParser(description="池内标的分时承接体检")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--limit", type=int, default=400)
    ap.add_argument("--if-fresh", action="store_true", help="当日已抓够就跳过，防止低上限的短跑覆盖长跑成果")
    ap.add_argument("--force", action="store_true",
                    help="口径修正后用：允许在非交易日按最后一场数据重算（只配 --recompute）")
    ap.add_argument("--recompute", action="store_true",
                    help="按当前算法重算所有已存条目（口径修正后用，避免旧值留在库里）")
    ap.add_argument("--fill-fields", action="store_true",
                    help="只重算缺新字段（abovePct 等均价线明细）的旧条目，不重抓全量")
    ap.add_argument("--fill-miss", action="store_true", help="只补上次 miss 的少数标的（被反爬挡掉的），不重抓全部")
    ap.add_argument("--backfill-flush", action="store_true",
                    help="只用腾讯 5 日 1 分钟回填历史缺失的 flushCreep（不重抓当日、不改其他字段）")
    a = ap.parse_args()
    if not (a.write or a.backfill_flush):
        print(__doc__)
        return 0
    if a.backfill_flush:
        # 2026-12-31：flushCreep（早盘放量下杀→小红柱爬升）是新增字段，旧 history 没有 →
        # 用腾讯 day/query（一只一次给近 5 个交易日 1 分钟）逐只补齐，只写缺字段的旧日。
        cur = json.load(open(OUT, encoding="utf-8"))
        hist = cur.get("history") or {}
        _today = datetime.now().strftime("%Y-%m-%d")
        todo = []
        for c, hd in hist.items():
            if any(d < _today and isinstance(v, dict) and "flushCreep" not in v for d, v in hd.items()):
                todo.append(c)
        print("[backfill-flush] %d 只需补" % len(todo))
        filled = fail = 0
        for k, c in enumerate(todo, 1):
            dm = _fetch_day_minutes(c)
            if not dm:
                fail += 1
                time.sleep(2.0)          # 失败退避，不硬打
            else:
                for d, v in hist[c].items():
                    if d >= _today or not isinstance(v, dict) or "flushCreep" in v:
                        continue
                    rows = dm.get(d)
                    if rows:
                        v["flushCreep"] = flush_creep(rows)
                        filled += 1
                time.sleep(0.45)
            if k % 25 == 0:
                print("  ... %d/%d filled=%d fail=%d" % (k, len(todo), filled, fail))
        tmp = OUT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, OUT)
        print("[backfill-flush] 完成：%d 只、补 %d 条、失败 %d 只" % (len(todo), filled, fail))
        return 0
    D = json.loads(open(os.path.join(HERE, "data.js"), encoding="utf-8").read()
                   .split("=", 1)[1].rstrip().rstrip(";"))
    codes, names = collect_codes(D)
    codes = codes[:a.limit]
    today = datetime.now().strftime("%Y-%m-%d")
    # R100z3xx（2026-11-29 实测）：非交易日（周末/节假日）一律不重抓分时。
    # 事故形态：11-29（周日）deploy 链跑了一次，把「最后一个交易日 11-27」的分时重标成
    # date=2026-11-29、n 只有 242 根，上一份完整记录（n=300）被挤成 prev。于是页面
    # 「量能解读」按新记录算 爆量 2 次 / 尾盘红柱 62%，而 check_energy_read 按 prev 重算
    # 得 3 次 / 58% —— G69「量能解读数字对不上」直接 FAIL 拦部署。
    # 周末根本没有新分时，跳过才是正确行为（页面继续显示上周五那场）。
    _td = str((D.get("ashare") or {}).get("tradeDate") or "")[:10]
    if _td and _td != today and not (a.force and a.recompute):
        print("[skip] 非交易日（ashare.tradeDate=%s，今天 %s）：分时不重抓，保留最后一场记录" % (_td, today))
        return 0
    # 2026-11-28 用户「很多标的都没分时」根因：deploy 链用 --limit 120 覆盖了 16:00 抓到的 260 份，
    # 池子却有两百多只。① 上限提到 300；② 当日已抓够（≥80% 池内标的）就不重抓，避免覆盖。
    try:
        _old = json.load(open(OUT, encoding="utf-8"))
        _od = (_old.get("asOf") or "")[:10]
        _oc = set((_old.get("stocks") or {}).keys())
        if a.if_fresh and _od == datetime.now().strftime("%Y-%m-%d") and len(_oc & set(codes)) >= int(len(codes) * 0.8):
            print("[skip] 当日分时已覆盖 %d/%d，跳过重抓（--if-fresh）" % (len(_oc & set(codes)), len(codes)))
            return 0
    except Exception:
        pass
    if a.recompute:
        cur = json.load(open(OUT, encoding="utf-8"))
        codes0 = list((cur.get("stocks") or {}).keys())
        print("[recompute] 重算 %d 只" % len(codes0))
        got = 0
        for c in codes0:
            r = analyse(fetch_minutes(c))
            if not r:
                time.sleep(0.8); continue
            r["name"] = cur["stocks"][c].get("name", "")
            r["date"] = _td or today          # 重算的是「最后一场」的数据，不能标成今天
            cur["stocks"][c] = r
            cur.setdefault("history", {}).setdefault(c, {})[today] = {k: v for k, v in r.items() if k != "name"}
            got += 1
            time.sleep(0.5)
        json.dump(cur, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
        print("[recompute] 完成 %d 只" % got)
        return 0
    if a.fill_fields:
        # 2026-11-28：均价线明细（abovePct/breakN/…）是新增字段，老条目没有 → 只重抓这批。
        cur = json.load(open(OUT, encoding="utf-8"))
        todo = [c for c, v in (cur.get("stocks") or {}).items() if "abovePct" not in v or not v.get("absorb")]
        print("[fields] 需补 %d 只" % len(todo))
        got = 0
        for c in todo:
            r = analyse(fetch_minutes(c))
            if not r:
                time.sleep(1.0)
                continue
            r["name"] = names.get(c, cur["stocks"][c].get("name", ""))
            r["date"] = today
            cur["stocks"][c] = r
            cur.setdefault("history", {}).setdefault(c, {})[today] = {k: v for k, v in r.items() if k != "name"}
            got += 1
            time.sleep(0.5)
        json.dump(cur, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
        print("[fields] 补到 %d 只" % got)
        return 0
    if a.fill_miss:
        # 反爬场景：168/188 已拿到，只剩少数被挡。这里只补 miss，每只间隔 2.5s，
        # 不去碰已抓到的（避免又一次把文件整体重写、也避免继续加剧限流）。
        cur = json.load(open(OUT, encoding="utf-8"))
        miss = list(cur.get("miss") or [])
        if not miss:
            print("[fill] 没有待补项")
            return 0
        got = 0
        for c in miss[:]:
            r = analyse(fetch_minutes(c, retries=2))
            if not r:
                time.sleep(1.0)
                continue
            r["name"] = names.get(c, "")
            r["date"] = today
            cur["stocks"][c] = r
            cur.setdefault("history", {}).setdefault(c, {})[today] = {k: v for k, v in r.items() if k != "name"}
            cur["miss"].remove(c)
            got += 1
            time.sleep(2.5)
        json.dump(cur, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
        print("[fill] 补到 %d 只，仍缺 %d 只" % (got, len(cur.get("miss") or [])))
        return 0
    try:
        old = json.load(open(OUT, encoding="utf-8"))
    except Exception:                                            # noqa: BLE001
        old = {}
    hist = old.get("history") or {}
    out = {"asOf": datetime.now().strftime("%Y-%m-%d %H:%M"), "stocks": {}, "miss": [],
           "history": hist}
    def _store(c, r):
        r["name"] = names.get(c, "")
        r["date"] = today
        out["stocks"][c] = r
        # 按日归档：明天再跑一次，这只票就有了「今天」这一条，
        # 后天复盘时「洗盘日 T-1」就是它（用户 2026-11-26：要看的是洗盘那天）。
        hist.setdefault(c, {})[today] = {k: v for k, v in r.items() if k != "name"}
        if len(hist[c]) > 10:
            for d in sorted(hist[c])[:-10]:
                hist[c].pop(d, None)

    for i, c in enumerate(codes, 1):
        r = analyse(fetch_minutes(c))
        if not r:
            out["miss"].append(c)
            continue
        _store(c, r)
        if i % 20 == 0:
            print("  ... %d/%d" % (i, len(codes)))
        time.sleep(0.6)           # 两家都限流：0.6s/只，120 只约 75 秒
    # 2026-11-28：一次跑 188 只必被腾讯限流（实测缺 50 只，冷却后再抓就正常）。
    # 冷却 25s 对缺失名单补抓一轮，仍失败才记 miss。
    if out["miss"]:
        print("[retry] 第一轮缺 %d 只，冷却 25s 后补抓" % len(out["miss"]))
        time.sleep(25)
        still = []
        for c in list(out["miss"]):
            r = analyse(fetch_minutes(c, retries=3))
            if not r:
                still.append(c)
                time.sleep(1.0)
                continue
            _store(c, r)
            time.sleep(0.8)
        out["miss"] = still

    for c, days in hist.items():
        ds = sorted(days)
        prev = [d for d in ds if d != today]
        if prev and c in out["stocks"]:
            out["stocks"][c]["prevDate"] = prev[-1]
            out["stocks"][c]["prev"] = days[prev[-1]]
    # 失败保护：抓取被限流时绝不能用空结果覆盖上一次的成果（2026-11-26 实测：
    # 腾讯连抓 120 只后限流，一次失败就把 108 条记录写成 0 条）。失败的多就整体放弃写盘。
    got = len(out["stocks"])
    if codes and got < max(3, int(len(codes) * 0.3)):
        print("[abort] 只抓到 %d/%d 只（疑似限流），保留上一次的 %s 不覆盖"
              % (got, len(codes), OUT))
        return 2
    # 抓失败的票沿用旧值，并打 stale 标记，不静默丢
    for c in out["miss"]:
        if c in (old.get("stocks") or {}):
            out["stocks"][c] = dict(old["stocks"][c], stale=True)
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("[write] 分时承接 %d 只（缺 %d）→ intraday_minute.json"
          % (len(out["stocks"]), len(out["miss"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
