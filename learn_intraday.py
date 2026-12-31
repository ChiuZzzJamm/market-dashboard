#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分时事件级学习器（learn_intraday.py，2026-12-31 重写；挂 16:00 自动化每日跑）。

回答一个问题：**洗盘日的分时特征，能不能预测次日反包（≥+5%）**。
旧版（2026-11-28）把「每只票最后一天的分时」对「当日成功池」算成功率，基线只有 1%，无效；
现在改为**事件级**：

  事件 = 主板（60/00）涨停日 Z 之后的洗盘第 k 日（k=2~5，可交易窗口），
         沿路若收盘跌破 Z 日最低价（用户 2026-12-31 口径）或再涨停则序列终止；
  y    = 次日收盘涨幅 ≥5%（反包成功）。

  · 每只票每个洗盘日一条观测（同日横截面，样本量 ~2000）；
  · 每个分时特征分箱报 n / 成功率 / 相对基线的 pp；
  · 关键二分组做**逐日配对 t**（每日先算两组的成功率差，再对日序列做 t）——
    不显著的特征只能展示，不能进权重；
  · 只有「连续 ≥10 个交易日同向（两周）+ |t|≥2 + 两组样本各 ≥30」才标记 ready。
  · --write 把结果并入 learn_state.json 的 intraday 键（不动日线那 4 组）。
"""
import argparse
import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "learn_state.json")
SUCCESS_PCT = 5.0
MIN_N = 15
READY_DAYS = 10
READY_T = 2.0


def load_data():
    raw = open(os.path.join(HERE, "data.js"), encoding="utf-8").read()
    return json.loads(raw.split("=", 1)[1].rstrip().rstrip(";"))


def load_hist():
    try:
        J = json.load(open(os.path.join(HERE, "intraday_minute.json"), encoding="utf-8"))
    except Exception:                                            # noqa: BLE001
        return {}
    return J.get("history") or {}


def is_main(code):
    return str(code).startswith("60") or str(code).startswith("00")


def build_events(D, H):
    K = D.get("stkKlines") or {}
    ev = []
    for code, kl in K.items():
        if not is_main(code):
            continue
        h = H.get(code)
        if not h or not isinstance(h, dict) or len(kl) < 25:
            continue
        days = [str(b[0])[:10] for b in kl]
        for i in range(21, len(kl) - 1):
            pc = float(kl[i - 1][2] or 0)
            if pc <= 0 or (float(kl[i][2]) / pc - 1) * 100 < 9.5:
                continue
            zt_low = float(kl[i][4] or 0)
            if zt_low <= 0:
                continue
            k = 0
            for j in range(i + 1, len(kl) - 1):
                c = float(kl[j][2] or 0)
                if kl[j - 1][2] and (c / float(kl[j - 1][2]) - 1) * 100 >= 9.5:
                    break                      # 又涨停 = 序列结束（连板/再启动不算反包）
                if c < zt_low:
                    break                      # 收盘破异动日最低价 → 出局（用户口径）
                k += 1
                if k > 5:
                    break
                d = days[j]
                m = h.get(d)
                if not isinstance(m, dict):
                    continue
                nxt = float(kl[j + 1][2] or 0)
                if c <= 0 or nxt <= 0:
                    continue
                pn = (nxt / c - 1) * 100
                ma5 = sum(float(x[2]) for x in kl[j - 4:j + 1]) / 5.0
                ev.append({
                    "code": code, "d": d, "k": k,
                    "win": pn >= SUCCESS_PCT, "pn": pn,
                    "ret": (c / float(kl[j - 1][2]) - 1) * 100 if kl[j - 1][2] else 0.0,
                    "ma5g": (c / ma5 - 1) * 100 if ma5 else 0.0,
                    "lowDist": (float(kl[j][4] or c) / zt_low - 1) * 100,
                    "m": m,
                })
    return [e for e in ev if 2 <= e["k"] <= 5]


def _bins(v, edges, labels):
    if v is None:
        return None
    try:
        v = float(v)
    except Exception:                                            # noqa: BLE001
        return None
    for i, e in enumerate(edges):
        if v < e:
            return labels[i]
    return labels[-1]


def _verdict_bin(m):
    ab = m.get("absorb") or {}
    return ab.get("verdict")


def _tag_score(m):
    """与 check_duanban.minute_tag 同一套打分（只用来分箱对照）。"""
    if not isinstance(m, dict):
        return None
    sc = 0
    hold, lift, clp = m.get("hold"), m.get("tailLift"), m.get("closeLowPct")
    vw, lb = m.get("aboveVwap"), m.get("lastBurstDir")
    if hold is True:
        sc += 2
    elif hold is False:
        sc -= 1
    if lift is not None:
        sc += 2 if lift >= 1 else (1 if lift >= 0 else -1)
    if clp is not None:
        sc += 2 if clp >= 3 else (1 if clp >= 1.5 else (-1 if clp < 0.8 else 0))
    if vw is True:
        sc += 1
    elif vw is False:
        sc -= 1
    if lb == "红":
        sc += 1
    elif lb == "绿":
        sc -= 1
    return "强承接" if sc >= 4 else ("承接成立" if sc >= 2 else ("未承接" if sc <= -2 else "中性"))


def _first_burst(m):
    b = m.get("bursts") or []
    return b[0] if b else None


def _fb_dir(m):
    b = _first_burst(m)
    return (b or {}).get("dir") or "无"


def _fb_time(m):
    b = _first_burst(m)
    t = (b or {}).get("t")
    if not t:
        return "无"
    return "早盘≤10:00" if t <= "10:00" else ("10:00~13:00" if t <= "13:00" else "午后≥13:00")


def _fc_bin(m):
    fc = m.get("flushCreep")
    if fc is None:
        return "未下杀(<2%)"
    return "早盘下杀小红柱✓" if fc.get("hit") else "早盘下杀未稳"


GROUPS = [
    ("承接判定", lambda e: _verdict_bin(e["m"])),
    ("承接比", lambda e: _bins((e["m"].get("absorb") or {}).get("ratio"),
                             [0.5, 1.0, 1.5, 2.5], ["<0.5", "0.5~1.0", "1.0~1.5", "1.5~2.5", "≥2.5"])),
    ("minute_tag 档", lambda e: _tag_score(e["m"])),
    ("站上均价占比", lambda e: _bins(e["m"].get("abovePct"), [30, 60, 90], ["<30%", "30~60%", "60~90%", "≥90%"])),
    ("破均价线次数", lambda e: _bins(e["m"].get("breakN"), [1, 3, 6], ["0次", "1~2", "3~5", "≥6"])),
    ("尾盘红柱", lambda e: _bins(e["m"].get("tailRedPct"), [35, 50, 65], ["<35%", "35~50%", "50~65%", "≥65%"])),
    ("尾盘30分量占比", lambda e: _bins(e["m"].get("tailVolPct"), [10, 20], ["<10%", "10~20%", "≥20%"])),
    ("首次爆量方向", lambda e: _fb_dir(e["m"])),
    ("首次爆量时段", lambda e: _fb_time(e["m"])),
    ("砸后红绿比", lambda e: _bins(e["m"].get("fallRecover"), [0.6, 1.0, 1.2], ["<0.6", "0.6~1.0", "1.0~1.2", "≥1.2"])),
    ("收盘离低点", lambda e: _bins(e["m"].get("closeLowPct"), [0.8, 1.5, 3.0], ["<0.8%", "0.8~1.5%", "1.5~3%", "≥3%"])),
    ("尾盘30分拉升", lambda e: _bins(e["m"].get("tailLift"), [-0.8, 0.0, 0.8], ["<-0.8%", "-0.8~0", "0~0.8%", "≥0.8%"])),
    ("早盘下杀小红柱", lambda e: _fc_bin(e["m"])),
    ("当日涨跌", lambda e: _bins(e["ret"], [-3, -1, 1], ["<-3%", "-3~-1%", "-1~1%", "≥1%"])),
    ("MA5乖离", lambda e: _bins(e["ma5g"], [-2, 0, 2], ["<-2%", "-2~0%", "0~2%", "≥2%"])),
    ("距异动日最低", lambda e: _bins(e["lowDist"], [2, 5], ["<2%", "2~5%", "≥5%"])),
    ("洗盘第k日", lambda e: str(e["k"])),
]

# 关键二分组：逐日配对 t
SPLITS = [
    ("minute_tag 强承接 vs 未承接", lambda e: _tag_score(e["m"]) == "强承接", lambda e: _tag_score(e["m"]) == "未承接"),
    ("站上均价 ≥60% vs <30%", lambda e: (e["m"].get("abovePct") or 0) >= 60, lambda e: (e["m"].get("abovePct") or 0) < 30),
    ("承接到位 vs 承接不足", lambda e: _verdict_bin(e["m"]) == "承接到位", lambda e: _verdict_bin(e["m"]) == "承接不足"),
    ("砸后红绿比 ≥1.2 vs <1.0", lambda e: (e["m"].get("fallRecover") or 0) >= 1.2, lambda e: (e["m"].get("fallRecover") or 0) < 1.0),
    ("当日跌 ≥3% vs 跌 <1%", lambda e: e["ret"] <= -3, lambda e: e["ret"] > -1),
    ("早盘下杀小红柱✓ vs 未下杀", lambda e: _fc_bin(e["m"]) == "早盘下杀小红柱✓", lambda e: _fc_bin(e["m"]) == "未下杀(<2%)"),
    ("尾盘30分量占比 ≥20% vs <10%", lambda e: (e["m"].get("tailVolPct") or 0) >= 20, lambda e: (e["m"].get("tailVolPct") or 0) < 10),
    ("首次爆量·早盘≤10:00 vs 午后", lambda e: _fb_time(e["m"]) == "早盘≤10:00", lambda e: _fb_time(e["m"]) == "午后≥13:00"),
]


def group_stats(events, keyfn):
    g = defaultdict(lambda: [0, 0])
    for e in events:
        k = keyfn(e)
        if k is None:
            continue
        g[k][0] += 1
        g[k][1] += 1 if e["win"] else 0
    out = {}
    for k, (n, w) in g.items():
        out[str(k)] = {"n": n, "win": w, "rate": round(100.0 * w / n, 1) if n else None}
    return out


def paired_split(events, pos, neg):
    byd = defaultdict(lambda: [[], []])
    ap, an = [], []
    for e in events:
        if pos(e):
            byd[e["d"]][0].append(e["win"]); ap.append(e["win"])
        elif neg(e):
            byd[e["d"]][1].append(e["win"]); an.append(e["win"])
    diffs = []
    for d, (a, b) in sorted(byd.items()):
        if len(a) >= 5 and len(b) >= 5:
            diffs.append((sum(a) / len(a) - sum(b) / len(b)) * 100)
    n = len(diffs)
    if n < 3:
        return {"aN": len(ap), "aRate": None, "bN": len(an), "bRate": None,
                "diff": None, "t": None, "days": n, "posDays": None}
    m = sum(diffs) / n
    var = sum((x - m) ** 2 for x in diffs) / (n - 1)
    t = m / math.sqrt(var / n) if var > 0 else 0.0
    return {
        "aN": len(ap), "aRate": round(100.0 * sum(ap) / len(ap), 1) if ap else None,
        "bN": len(an), "bRate": round(100.0 * sum(an) / len(an), 1) if an else None,
        "diff": round(m, 2), "t": round(t, 2), "days": n,
        "posDays": sum(1 for x in diffs if x > 0),
    }


def main():
    ap = argparse.ArgumentParser(description="洗盘日分时特征 × 次日反包成功率（事件级）")
    ap.add_argument("--write", action="store_true", help="并入 learn_state.json 的 intraday 键")
    ap.add_argument("--min-n", type=int, default=MIN_N)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    D = load_data()
    H = load_hist()
    if not H:
        print("[learn] 没有 intraday_minute.json 的 history")
        return 1
    ev = build_events(D, H)
    if not ev:
        print("[learn] 没有可用事件")
        return 1
    n = len(ev)
    base = 100.0 * sum(1 for e in ev if e["win"]) / n
    today = str((D.get("ashare") or {}).get("tradeDate") or datetime.now().strftime("%Y-%m-%d"))

    if not a.quiet:
        print("=" * 70)
        print("洗盘日分时特征 × 次日反包率（事件级；n=%d，成功 %d，基线 %.1f%%）"
              % (n, sum(1 for e in ev if e["win"]), base))
        print("事件=主板涨停后洗盘第2~5日；y=次日收盘 ≥+%d%%；破异动日最低价/再涨停即离场" % SUCCESS_PCT)
    groups = {}
    for name, fn in GROUPS:
        gs = group_stats(ev, fn)
        groups[name] = gs
        if not a.quiet:
            print("\n[%s]" % name)
            for k in sorted(gs, key=lambda x: (-gs[x]["n"], str(x))):
                b = gs[k]
                flag = "  ← 样本不足" if b["n"] < a.min_n else ""
                print("  %-16s n=%3d 成功率 %5.1f%% (%+5.1fpp)%s"
                      % (k, b["n"], b["rate"], b["rate"] - base, flag))

    splits = {}
    for name, pos, neg in SPLITS:
        sp = paired_split(ev, pos, neg)
        splits[name] = sp
        if not a.quiet:
            print("\n[配对] %-28s A n=%3d %s%% | B n=%3d %s%% | 逐日均差 %s pp | t=%s（%d 天，正 %s）"
                  % (name, sp["aN"], sp["aRate"], sp["bN"], sp["bRate"],
                     sp["diff"], sp["t"], sp["days"], sp["posDays"]))

    # ---- 连续同向天数（每日快照累积，≥10 个交易日才算两周）----
    try:
        prev = (json.load(open(STATE, encoding="utf-8")).get("intraday") or {})
    except Exception:                                            # noqa: BLE001
        prev = {}
    daily = prev.get("daily") or {}
    daily[today] = {k: sp["diff"] for k, sp in splits.items() if sp.get("diff") is not None}
    for d in sorted(daily)[:-30]:        # 只留最近 30 个交易日快照
        daily.pop(d, None)
    for k, sp in splits.items():
        streak = 0
        if sp.get("diff") is not None and sp["diff"] != 0:
            sgn = 1 if sp["diff"] > 0 else -1
            for d in sorted(daily, reverse=True):
                v = (daily.get(d) or {}).get(k)
                if v is None or v == 0 or (1 if v > 0 else -1) != sgn:
                    break
                streak += 1
        sp["streak"] = streak
        sp["ready"] = bool(streak >= READY_DAYS and abs(sp.get("t") or 0) >= READY_T
                           and min(sp.get("aN") or 0, sp.get("bN") or 0) >= 30)
    ready = [k for k, sp in splits.items() if sp.get("ready")]
    if not a.quiet:
        print("\n[连续同向] " + "；".join("%s %d 天" % (k, sp["streak"]) for k, sp in splits.items()
                                       if sp.get("diff") is not None))
        print("[可进权重] " + ("、".join(ready) if ready else "无（需连续 %d 日同向 + |t|≥%.1f）" % (READY_DAYS, READY_T)))

    out = {
        "asOf": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "date": today, "n": n, "base": round(base, 1), "successPct": SUCCESS_PCT,
        "groups": groups, "splits": splits, "daily": daily,
        "ready": ready,
    }
    print("\n[learn-intraday] n=%d base=%.1f%% ready=%s"
          % (n, base, ",".join(ready) if ready else "none"))
    if a.write:
        try:
            st = json.load(open(STATE, encoding="utf-8"))
        except Exception:                                        # noqa: BLE001
            st = {}
        st["intraday"] = out
        tmp = STATE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE)
        print("[learn-intraday] 已并入 learn_state.json（intraday 键）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
