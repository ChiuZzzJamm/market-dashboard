#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""反包质量判定（rebound_quality.py）——把「成功池」拆成主动反包 / 情绪反包。

用户 2026-11-28 的要求（原话）：
  「大盘情绪不好的时候也会出现一种全天基本横盘的（±1~3 个点），但在下午 13:30 或 14:30
   突然一个直线拉升涨停导致反包成功的。所以你不能光看封板时间，还是要看分时量能关系和拉升斜率。」

判据不看「封板几点」，只看三件事：
  ① 拉升斜率 slope（%/小时）：从 +3% 到 +9.5% 的速度，≥8 才算直线
  ② 量能集中度：拉升段每分钟量 / 拉升前每分钟量（burst），或拉升段占全天量比（runShare）
  ③ 拉升前结构：横盘振幅 preRange、砸坑深度 preDip —— 区分「砸盘承接」与「横盘突袭」

按「起拉时间」只做命名，不做门槛：
  早盘砸坑后直线 → 砸盘承接｜早盘横盘后直线 → 横盘直线｜午后/尾盘直线 → 午后突袭
全天慢慢爬、7~9% 长时徘徊、或从未封板 → 情绪反包（弱市里最先失效的一类）。
"""
import argparse
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
# 2026-12-11 除虫：常量 MIN_API 已无任何引用（vulture 确认），删除避免"以为阈值还在生效"

VERT_SLOPE = 8.0      # %/小时：6.5% 在 30 分钟内走完 ≈ 13%/小时；8 是底线
# 2026-12-11 除虫：常量 VERT_MIN 已无任何引用（vulture 确认），删除避免"以为阈值还在生效"
BURST_MIN = 2.5       # 拉升段每分钟量 / 拉升前每分钟量
SHARE_MIN = 35        # 拉升段成交量占全天比例（%）
BAND_MAX = 20         # 7~9% 徘徊分钟数上限


def fetch_minutes_sina(code):
    """腾讯 ifzq 失败时的兜底：新浪 1 分钟线，转成同样的 "HHMM price cumvol amt" 文本。"""
    sym = ("sh" if code.startswith("6") else "sz") + code
    u = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
         "?symbol=%s&scale=1&ma=no&datalen=300" % sym)
    req = urllib.request.Request(u, headers={"Referer": "https://finance.sina.com.cn/",
                                             "User-Agent": "Mozilla/5.0"})
    arr = json.load(urllib.request.urlopen(req, timeout=15))
    if not arr:
        return [], None
    today = max(str(b["day"])[:10] for b in arr)
    rows, cum = [], 0.0
    for b in arr:
        if str(b["day"])[:10] != today:
            continue
        cum += float(b["volume"])
        rows.append("%s %s %d 0" % (str(b["day"])[11:16].replace(":", ""), b["close"], cum))
    # 昨收：从日线取
    u2 = u.replace("scale=1", "scale=240").replace("datalen=300", "datalen=3")
    req2 = urllib.request.Request(u2, headers={"Referer": "https://finance.sina.com.cn/",
                                               "User-Agent": "Mozilla/5.0"})
    k = json.load(urllib.request.urlopen(req2, timeout=15))
    prev = float(k[-2]["close"]) if len(k) >= 2 else None
    return rows, prev


_MIN_CACHE = {}


def fetch_minutes(code, tries=3):
    """分时抓取（带进程内缓存，键=代码；进程结束即失效）。

    2026-12-11 性能：与 intraday_pool 之间会对同一只票重复抓 2~3 次，这里做单进程复用。
    保留原返回值结构 (rows, prev)。
    """
    if code in _MIN_CACHE:
        return _MIN_CACHE[code]
    rows, prev = _fetch_minutes_raw(code, tries)
    _MIN_CACHE[code] = (rows, prev)
    return rows, prev


def _fetch_minutes_raw(code, tries=3):
    try:
        return fetch_minutes_sina(code)          # 2026-12-02：腾讯挂了不能直接判「无分时」
    except Exception:                                            # noqa: BLE001
        return [], None


def metrics(rows, prev):
    pts, last = [], 0.0
    for r in rows:
        t, px, cv, _amt = r.split(" ")
        t, px, cv = int(t), float(px), float(cv)
        pts.append((t, px, cv - last))
        last = cv
    pts = [p for p in pts if 930 <= p[0] <= 1500]
    if not pts or not prev:
        return None
    lim = round(prev * 1.10, 2)
    dayv = sum(p[2] for p in pts) or 1
    seal = next((t for t, px, _ in pts if px >= lim - 0.005), None)
    t3 = next((t for t, px, _ in pts if (px / prev - 1) * 100 >= 3), None)
    t95 = next((t for t, px, _ in pts if (px / prev - 1) * 100 >= 9.5), None)
    win = [p for p in pts if t3 and t95 and t3 <= p[0] <= t95]
    runmin = (t95 - t3) if (t3 and t95 and t95 >= t3) else None
    pre = [p for p in pts if p[0] < (t3 or 1000)]
    run_vol = sum(p[2] for p in win)
    pre_vol = sum(p[2] for p in pre)
    # 2026-12-01 用户驳回「闽东/京蓝/超声斜率不行」：原 slope 用「首次到 +3% → 首次到 +9.5%」
    # 的总耗时算（闽东 09:35 就到 +3%、14:31 才封板 → 482 分钟 → 斜率 0.8），
    # 但真实爆发是 14:15~14:31 那 16 分钟直线。**总耗时 ≠ 斜率**。
    # 改为滑窗取**最陡一段**：3/5/10/15/20 分钟窗口里涨幅/时长最大的那个。
    best = (0.0, None, None, None)          # (slope, start_idx, win, gain_pct)
    for w in (3, 5, 10, 15, 20):
        for i in range(0, max(0, len(pts) - w)):
            p0, p1 = pts[i][1], pts[i + w][1]
            if not p0:
                continue
            gain = (p1 / p0 - 1) * 100
            if gain <= 0:
                continue
            sl = gain / (w / 60.0)
            if sl > best[0]:
                best = (sl, i, w, gain)
    steep = None
    if best[1] is not None:
        i0, w = best[1], best[2]
        seg = pts[i0:i0 + w + 1]
        segv = sum(p[2] for p in seg)
        prev_seg = pts[max(0, i0 - w):i0]
        pv = sum(p[2] for p in prev_seg)
        steep = {"slope": round(best[0], 1), "win": w, "gain": round(best[3], 2),
                 "start": seg[0][0], "segShare": round(segv / dayv * 100),
                 "burst": round((segv / max(1, len(seg))) / (pv / max(1, len(prev_seg))), 2) if pv else None}
    return {
        "steep": steep,
        "gap": round((pts[0][1] / prev - 1) * 100, 2),
        "seal": seal, "start": t3, "runMin": runmin,
        "slope": round(6.5 / (runmin / 60), 2) if runmin else None,
        "burst": round((run_vol / max(1, len(win))) / (pre_vol / max(1, len(pre))), 2) if win and pre_vol else None,
        "runShare": round(run_vol / dayv * 100) if win else None,
        "preRange": round((max(p[1] for p in pre) - min(p[1] for p in pre)) / prev * 100, 2) if pre else None,
        "preDip": round((min(p[1] for p in pre) / prev - 1) * 100, 2) if pre else None,
        "band": sum(1 for t, px, _ in pts if 7 <= (px / prev - 1) * 100 < 9.8),
        "closePct": round((pts[-1][1] / prev - 1) * 100, 2),
        "vol30": round(sum(p[2] for p in pts if p[0] <= 1000) / dayv * 100),
    }


def classify(m):
    """返回 (类型, 主动?, 一句话依据)。时间只用于命名，不参与门槛。"""
    if not m:
        return "无分时", None, "没抓到分钟线"
    if m["gap"] >= 9.5:
        return "一字/秒板", None, f"开盘 {m['gap']:+.1f}%，分时无承接段可学"
    # 斜率一律看「最陡窗口」，不再看从 +3% 到封板的总耗时（用户 2026-12-01 驳回）
    st = m.get("steep") or {}
    sl, rm = st.get("slope"), st.get("win")
    br, rs = st.get("burst") or 0, st.get("segShare") or 0
    vertical = (sl or 0) >= VERT_SLOPE
    ignite = (br >= BURST_MIN) or (rs >= SHARE_MIN)
    if vertical and not ignite:
        # 斜率合格但量能分散：烂板 / 换手板（超声电子 12-01：5 分钟直线拉板、爆量仅 1.3×、
        # 封单反复打开）。它不是“斜率不行”，是“封不住”。
        return "换手板（斜率合格·量能分散）", True, "最陡 %d 分/斜率 %.1f/爆量 %.1fx/段量 %d%%" % (
            rm or 0, sl or 0, br, rs)
    if vertical and ignite and m["band"] <= BAND_MAX:
        if (m["start"] or 0) >= 1300:
            kind = "午后突袭"
        elif (m["preDip"] or 0) <= -1.0:
            kind = "砸盘承接"
        else:
            kind = "横盘直线"
        return kind, True, "拉升 %d 分/斜率 %.1f/爆量 %.1fx/段量 %d%%" % (rm, sl or 0, br, rs)
    if m["seal"] is None:
        return "情绪反包·未封板", False, "全天未触板，收 %+.1f%%" % m["closePct"]
    return "情绪反包·拖沓", False, "拉升 %s 分/斜率 %.1f/7-9%% %d 分" % (rm, sl or 0, m["band"])


WASH_MIN_JSON = os.path.join(HERE, "intraday_minute.json")


def wash_behavior(code, rebound_date):
    """洗盘日（反包日前一有数据的交易日）的量价行为推断。

    用户 2026-11-28 ③：反包成功不能只入成功池就完事，尤其**大盘情绪差仍反包**的样本，
    要回头研究前一日洗盘的量价关系，反推主力是「承接」还是「派发」。
    数据来自 intraday_minute.json 的 history（每日 16:00 抓洗盘日分时，按键为交易日）。
    """
    try:
        j = json.load(open(WASH_MIN_JSON, encoding="utf-8"))
    except Exception:                                            # noqa: BLE001
        return None
    hist = (j.get("history") or {}).get(str(code)) or {}
    days = sorted(d for d in hist if str(d) < str(rebound_date))
    if not days:
        return None
    d = days[-1]
    m = hist[d] or {}
    hold, tail = m.get("hold"), m.get("tailRedPct")
    clp, lift = m.get("closeLowPct"), m.get("tailLift")
    sc = 0
    sc += 2 if hold is True else (-1 if hold is False else 0)
    sc += 2 if (lift or 0) >= 1 else (1 if (lift or 0) >= 0 else -1)
    sc += 2 if (clp or 0) >= 3 else (1 if (clp or 0) >= 1.5 else (-1 if (clp or 0) < 0.8 else 0))
    # 2026-11-28 实测：原始三档把 38/44 全打成「中性」，命中率只有 14%——
    # 那不是判据错，是档位太粗（没爆量的票一律归中性）。按分数细成五档。
    if sc >= 5:
        tag = "强承接"
    elif sc >= 3:
        tag = "承接"
    elif sc >= 1:
        tag = "偏承接"
    elif sc >= -1:
        tag = "中性"
    else:
        tag = "派发"
    return {"date": d, "tag": tag, "hold": hold, "tailRedPct": tail,
            "closeLowPct": clp, "tailLift": lift, "burstN": m.get("burstN")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--limit", type=int, default=90)
    ap.add_argument("--verify-only", action="store_true",
                    help="只补「洗盘日判断 vs 次日结果」的一致性，不抓分钟线（反爬时也能跑）")
    a = ap.parse_args()
    sys.path.insert(0, HERE)
    import common
    import subprocess
    if a.write:
        subprocess.run([sys.executable, os.path.join(HERE, "pipeline_lock.py"), "acquire",
                        "--task", "rebound-quality", "--wait", "120"], cwd=HERE)
    try:
        D = common.load_dashboard_data(HERE)
        n = 0
        stat = {}
        for node in ("duanban", "chenPool"):
            for e in (D.get(node) or {}).get("success") or []:
                # 2026-12-02 用户：「斜率和复盘我天天说，你怎么会忘」——查出来根因在这里：
                # 原来只要 quality 里有 wash+verify 就整条跳过，而 first-run 抓分时失败时
                # 写入的 type 是「无分时」→ 这条**永远不再重试**，斜率判据事实上从未在生产生效。
                # 现在只有 type 有效时才跳过；「无分时/空」一律重算。
                _q0 = e.get("quality") or {}
                _type_ok = _q0.get("type") and _q0.get("type") != "无分时"
                if not isinstance(e, dict) or (_type_ok and _q0.get("wash") and _q0.get("verify")):
                    continue
                if a.verify_only and (e.get("quality") or {}).get("type"):
                    kind, active, why = (e["quality"]["type"], e["quality"].get("active"),
                                         e["quality"].get("why") or "")
                    m = None
                else:
                    rows, prev = fetch_minutes(str(e["code"]))
                    m = metrics(rows, prev) if rows else None
                    kind, active, why = classify(m)
                _w = wash_behavior(str(e["code"]), e.get("successDate") or (D.get("ashare") or {}).get("tradeDate") or "9999-12-31")
                # 2026-11-28 用户③：反包成功要回头验**前一天的分时判断准不准**，
                # 判错要写原因，而不是只记一句「成功」。
                _vf = None
                if _w:
                    _hit = (_w["tag"] in ("强承接", "承接", "偏承接"))
                    _note = ("洗盘日判%s → 次日反包，判断成立" % _w["tag"] if _hit else
                             ("洗盘日判派发 → 次日反包，说明那天的「派发」其实是洗盘尾段，判据要回看"
                              if _w["tag"] == "派发" else
                              "洗盘日判中性 → 次日反包，承接证据不足但结果成立（分时不是唯一变量）"))
                    _vf = {"prev": _w["tag"], "hit": _hit, "note": _note, "prevDate": _w["date"]}
                # 2026-12-27：classify 判的是「最陡窗口斜率」（m.steep.slope，12-01 用户驳回总耗时口径后改的），
                # 但这里落库仍写旧的 m.slope（+3%→+9.5% 总耗时那套）——分时没走到 +9.5%（或 t3/t95 缺）时
                # m.slope=None，于是 002482 广田集团 type=「斜率合格·102.6」却 slope=None，K21 报缺斜率。
                # 改为：优先写 steep 的三个判据字段，缺失才退回旧字段。
                _mm = m or {}
                _st = _mm.get("steep") or {}
                def _pick(k_st, k_old):
                    v = _st.get(k_st)
                    return v if v is not None else _mm.get(k_old)
                e["quality"] = {"type": kind, "active": active, "why": why, "wash": _w, "verify": _vf,
                                "slope": _pick("slope", "slope"), "burst": _pick("burst", "burst"),
                                "runShare": _pick("segShare", "runShare"), "seal": _mm.get("seal"),
                                "band": _mm.get("band")}
                stat[kind] = stat.get(kind, 0) + 1
                n += 1
                time.sleep(0.2)
                if n >= a.limit:
                    break
        if a.write:
            common.write_data_js(os.path.join(HERE, "data.js"), D, label="[rebound-quality]")
        # 一致性统计：洗盘日判断 vs 次日反包结果
        vf = [e["quality"]["verify"] for node in ("duanban", "chenPool")
              for e in (D.get(node) or {}).get("success") or []
              if isinstance(e, dict) and (e.get("quality") or {}).get("verify")]
        if vf:
            hit = sum(1 for v in vf if v["hit"])
            print("[verify] 昨日分时判断 vs 今日反包：命中 %d / %d（%.0f%%）"
                  % (hit, len(vf), hit / len(vf) * 100))
            for v in vf:
                if not v["hit"]:
                    print("   落空：%s → %s" % (v["prevDate"], v["note"]))
            json.dump({"asOf": time.strftime("%Y-%m-%d %H:%M"), "n": len(vf), "hit": hit,
                       "rows": vf},
                      open(os.path.join(HERE, "rebound_verify.json"), "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
        print("[quality] 判定 %d 只：%s" % (n, json.dumps(stat, ensure_ascii=False)))
    finally:
        if a.write:
            subprocess.run([sys.executable, os.path.join(HERE, "pipeline_lock.py"), "release",
                            "--task", "rebound-quality"], cwd=HERE, check=False)


if __name__ == "__main__":
    main()
