#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""政策信号台账（policy_ledger.py，2026-11-28 用户提：政策信号解码是否也需要台账）。

做什么：
  ① 每天把 data.js 的 `policySignals` 里没登记过的信号记进 `policy_ledger.json`
     （带日期 / 层级 / 分数 / 信号分类 / 涉及板块）；
  ② 同时记下当日 «板块涨幅» 快照（name → pct），这是事后结算的唯一依据；
  ③ 结算：信号发布后的**下一个有快照的交易日**，看它点名的板块平均涨幅 →
     平均 >0 记「命中」，≤0 记「落空」；
  ④ 汇总：按层级（S/A/B/C）、按信号分类（货币/财政/产业/其他）算命中率，写回台账。

为什么这么设计：
  政策信号的价值不在「写得多漂亮」，而在「点名的方向第二天有没有资金认」。
  没有事后结算，评分再细也只是自说自话（这正是用户问「要不要台账」的原因）。
"""
import argparse
import json
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(HERE, "policy_ledger.json")


# 2026-12-31 台账：产业类政策信号 1/6 命中（16.7%，n=6）远低于货币/财政（8/16、1/2），
# 把它们留在 A/B 层会拉高读者对「政策点名」的预期 → 台账层封顶 C（只记录，不当 A/B 信号）。
INDUSTRY_CLS = "产业"


def norm_tier(cls, tier):
    """产业类政策一律封顶 C（原层级记在 tierRaw 里，不删信息）。"""
    if str(cls or "") == INDUSTRY_CLS and str(tier or "") in ("A", "B", "S"):
        return "C"
    return tier


def load_data():
    raw = open(os.path.join(HERE, "data.js"), encoding="utf-8").read()
    return json.loads(raw.split("=", 1)[1].rstrip().rstrip(";"))


# 2026-12-06 用户截图「那么久还是待结算」：
# 根因是 board_pcts 只收「涨幅榜/跌幅榜」共 16 个板块，而信号点名的「非银金融/券商/银行」
# 不在榜内 → vals 恒空 → 永远不结算。改为**优先收全行业 allBoards（90 个）**，
# 再叠加涨跌榜兜底。另加别名：券商→证券、非银金融→证券（代理，结果里标注）。
SECTOR_ALIAS = {"券商": "证券", "非银金融": "证券", "芯片": "半导体",
                "通信": "通信设备", "计算机": "软件开发", "算力": "软件开发",
                "新能源": "电力设备", "医药": "化学制药"}


def board_pcts(D):
    """当日板块涨幅表：allBoards（全行业）优先，再叠 sectorsUp/sectorsDown/topBoards。"""
    out = {}
    a = D.get("ashare") or {}
    for b in (a.get("allBoards") or []):
        n, p = b.get("name"), b.get("pct")
        if n and p is not None and n not in out:
            out[n] = round(float(p), 2)
    for k in ("sectorsUp", "sectorsDown"):
        for s in a.get(k) or []:
            n, p = s.get("name"), s.get("pct")
            if n and p is not None and n not in out:
                out[n] = round(float(p), 2)
    for b in (D.get("duanban") or {}).get("topBoards") or []:
        n, p = b.get("name"), b.get("pctToday")
        if n and p is not None and n not in out:
            out[n] = round(float(p), 2)
    return out


def market_pct_map():
    """上证指数历史日涨幅（date → pct）。用于「点名板块不在行业表」时的兜底结算。"""
    import json as _json
    import urllib.request as _ur
    u = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
         "?symbol=sh000001&scale=240&ma=no&datalen=60")
    try:
        r = _ur.Request(u, headers={"Referer": "https://finance.sina.com.cn/",
                                    "User-Agent": "Mozilla/5.0"})
        arr = _json.loads(_ur.urlopen(r, timeout=20).read()) or []
    except Exception:                                            # noqa: BLE001
        return {}
    out = {}
    for i in range(1, len(arr)):
        try:
            out[str(arr[i]["day"])[:10]] = round(
                (float(arr[i]["close"]) / float(arr[i - 1]["close"]) - 1) * 100, 2)
        except Exception:                                        # noqa: BLE001
            continue
    return out


def main():
    ap = argparse.ArgumentParser(description="政策信号台账（记录 + 次日结算 + 命中率）")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    D = load_data()
    today = (D.get("ashare") or {}).get("tradeDate") or datetime.now().strftime("%Y-%m-%d")
    try:
        led = json.load(open(LEDGER, encoding="utf-8"))
    except Exception:                                            # noqa: BLE001
        led = {"marks": {}, "items": []}
    marks, items = led.setdefault("marks", {}), led.setdefault("items", [])

    # 既有条目一次性归一（幂等）：产业类 A/B → C，原层级存 tierRaw
    for it in items:
        if str(it.get("cls") or "") == INDUSTRY_CLS and str(it.get("tier") or "") in ("A", "B", "S"):
            it.setdefault("tierRaw", it.get("tier"))
            it["tier"] = "C"
    marks[today] = board_pcts(D)
    have = {(it.get("date"), it.get("title")) for it in items}
    added = 0
    for s in D.get("policySignals") or []:
        key = (s.get("date") or today, s.get("title") or "")
        if not key[1] or key in have:
            continue
        _cls = s.get("signalClass")
        _tier = norm_tier(_cls, s.get("tier"))
        _raw = s.get("tier") if _tier != s.get("tier") else None
        items.append({"date": key[0], "title": key[1], "tier": _tier,
                      "tierRaw": _raw,
                      "score": s.get("score"), "cls": _cls,
                      "issuer": s.get("issuer"), "sectors": s.get("sectors") or [],
                      "settle": None})
        have.add(key)
        added += 1

    # 2026-12-06：大盘代理表（板块名对不上时兜底，避免「永远待结算」）
    _MKT = market_pct_map()

    # 结算：找信号日之后第一个有快照的交易日
    dates = sorted(marks)
    hit = miss = 0
    for it in items:
        _st0 = it.get("settle") or {}
        # settle 有值但不是「无法结算」才跳过；unmatched 的每轮重试（回填后可结算）
        if _st0 and not _st0.get("unmatched"):
            continue
        later = [d for d in dates if d > str(it["date"]) and marks.get(d)]
        if not later:
            continue
        m = marks[later[0]]
        vals, used = [], []
        for name in it.get("sectors") or []:
            match = None
            if name in m:
                match = name
            elif SECTOR_ALIAS.get(name) in m:
                match = SECTOR_ALIAS[name]
            else:
                for k in m:                       # 包含匹配（「通信设备」 vs 「通信」）
                    if name and (name in k or k in name):
                        match = k
                        break
            if match:
                vals.append(m[match])
                used.append(match if match == name else "%s→%s" % (name, match))
        if not vals:
            # 2026-12-06 用户：「那么久还是待结算？」——板块名对不上行业表时不再沉默，
            # 改用**上证指数当日涨幅**做兜底并明确标注 proxy，读者一眼知道这不是板块口径。
            mp = _MKT.get(later[0])
            if mp is None:
                it["settle"] = {"date": later[0], "avgPct": None, "n": 0, "hit": None,
                                "unmatched": list(it.get("sectors") or [])}
            else:
                it["settle"] = {"date": later[0], "avgPct": mp, "n": 0,
                                "hit": mp > 0, "proxy": "上证指数",
                                "note": "点名板块不在当日行业表，按大盘代理结算",
                                "unmatched": list(it.get("sectors") or [])}
            continue
        avg = round(sum(vals) / len(vals), 2)
        it["settle"] = {"date": later[0], "avgPct": avg, "n": len(vals),
                        "hit": avg > 0, "used": used}
        hit += 1 if avg > 0 else 0
        miss += 0 if avg > 0 else 1

    settled = [it for it in items if it.get("settle")]
    print("[policy] 信号 %d 条，已结算 %d 条（本次新增 %d / 新结算 %d）"
          % (len(items), len(settled), added, hit + miss))
    if settled:
        ok = sum(1 for it in settled if it["settle"]["hit"])
        print("  总命中率 %.0f%%（%d/%d）" % (ok / len(settled) * 100, ok, len(settled)))
        for key in ("tier", "cls"):
            g = {}
            for it in settled:
                k = it.get(key) or "未标"
                v = g.setdefault(k, [0, 0])
                v[0] += 1
                v[1] += 1 if it["settle"]["hit"] else 0
            print("  按%s：%s" % ("层级" if key == "tier" else "分类",
                                 " ｜ ".join("%s %d/%d" % (k, v[1], v[0]) for k, v in sorted(g.items()))))
    else:
        print("  还没有可结算样本（需要至少两个交易日的板块涨幅快照，次日自动补）")

    if a.write:
        led["updatedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        json.dump(led, open(LEDGER, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("[policy] 已写入 %s" % os.path.basename(LEDGER))
    return 0


if __name__ == "__main__":
    sys.exit(main())
