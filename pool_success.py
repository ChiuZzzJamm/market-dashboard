#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""反包成功池（pool_success.py）。

用户 2026-11-26：断板反包与陈学长都要多一个「成功池」——
「虽然没涨停但也是反包成功的（如超声电子 +7.51%、奥士康 +9.91%），
  反包成功的就不要放在确认池了」。

口径：候选池（断板 confirmed/watching、陈学长 strict/loose/watching）里，
**当日涨幅 ≥ +7%** 的票 = 已经反包成功 → 移到 success 池，并从原池移除。
涨停是 +10/20%，但很多反包以 +7~9.5% 收，形态上已经兑现，不该再挂「待启动」。

幂等：同一只票同一天重复跑不会重复入池；历史 success 条目保留（带 successDate）。
"""
import argparse
import os
import subprocess
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data.js")
SUCCESS_PCT = 5.0          # 当日涨幅达到这里即视为「反包成功」（2026-12-31 用户：涨幅≥5% 算反包成功）


def acquire(task):
    r = subprocess.run([sys.executable, os.path.join(HERE, "pipeline_lock.py"),
                        "acquire", "--task", task, "--wait", "120"],
                       capture_output=True, text=True, cwd=HERE)
    # R100z3xx（2026-11-29）：deploy.sh 会导出 PIPELINE_LOCK_TASK，父任务持锁时本脚本拿到的是
    # `[LOCK][REENTRANT] …子步骤放行、不改锁`。原判据只认 [LOCK][OK]/STOLEN，于是**在 deploy 里
    # 恒判失败**（"拿不到 data 锁"），成功池整轮不更新 —— 这正是 G66「今日已兑现里有 40 只
    # 不在池内或涨幅不足 +7%」连续几天拦部署的根因。REENTRANT 就是成功拿到锁，必须放行。
    return any(k in r.stdout for k in
               ("[LOCK][OK]", "STOLEN", "[LOCK][REENTRANT]", "[LOCK][CHAIN]"))


def release(task):
    subprocess.run([sys.executable, os.path.join(HERE, "pipeline_lock.py"),
                    "release", "--task", task], check=False, cwd=HERE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    if not a.write:
        print(__doc__)
        return 0
    sys.path.insert(0, HERE)
    import common
    if not acquire("pool-success"):
        print("[FAIL] 拿不到 data 锁")
        return 3
    try:
        D = common.load_dashboard_data(HERE)
        today = datetime.now().strftime("%Y-%m-%d")
        moved = []
        for node, keys in (("duanban", ("confirmed", "watching")),
                           ("chenPool", ("strict", "loose", "watching"))):
            box = D.setdefault(node, {})
            succ = box.get("success")
            if not isinstance(succ, list):
                succ = []
            have = {str(x.get("code")) for x in succ if isinstance(x, dict)}
            keep = {}
            for k in keys:
                arr = box.get(k) or []
                rest = []
                for e in arr:
                    if not isinstance(e, dict):
                        continue
                    pct = e.get("pct")
                    # 2026-12-03 实测：check_duanban 当天新扫进池的条目**没有 pct 字段**，
                    # 于是当天涨停的票（金牛化工/泰晶科技/昊华科技）明明 ≥7% 也进不了成功池，
                    # 池里留着 pct=None 的“涨停票”。这里缺 pct 就从 stkKlines 末两根自己算。
                    if not isinstance(pct, (int, float)):
                        _b = (D.get("stkKlines") or {}).get(str(e.get("code"))) or []
                        if len(_b) >= 2:
                            try:
                                if str(_b[-1][0])[:10] == today:
                                    pct = (float(_b[-1][2]) / float(_b[-2][2]) - 1) * 100
                            except Exception:                    # noqa: BLE001
                                pass
                    if isinstance(pct, (int, float)) and pct >= SUCCESS_PCT:
                        # 2026-12-01 用户口径：只有「涨停→断板→洗盘→再涨停」算反包成功；
                        # 连板晋级（中间没断板）不进成功池——风险大于收益，他也不会买。
                        # 判定用日线，不靠条目里的字段（历史条目没有 pattern）。
                        _pat, _pd = None, {}
                        try:
                            import pattern_lib
                            _bars = (D.get("stkKlines") or {}).get(str(e.get("code"))) or []
                            if len(_bars) >= 4:
                                _pat, _pd = pattern_lib.pattern_of(
                                    e.get("code"), _bars, upto=today)
                        except Exception:                    # noqa: BLE001
                            _pat = None
                        if _pat == "连板晋级":
                            continue
                        c = str(e.get("code"))
                        if c and c not in have:
                            e2 = dict(e)
                            e2["successDate"] = today
                            e2["stage"] = "已反包成功"
                            e2["poolFrom"] = k
                            if isinstance(pct, (int, float)):
                                e2["pct"] = round(pct, 2)      # 补算来的涨幅要写回，否则成功池显示 None
                            e2["pattern"] = _pat or "未判定"
                            if _pd:
                                e2["patternDetail"] = _pd
                            succ.insert(0, e2)
                            have.add(c)
                            moved.append((node, c, e.get("name"), pct))
                        continue          # 从原池移除
                    rest.append(e)
                keep[k] = rest
            for k, v in keep.items():
                box[k] = v
            box["success"] = succ[:80]    # 只留最近 80 条，防止无限增长
        # ③ 失效池反包（2026-12-01 用户：000993 闽东电力、002900 哈三联 在失效池却涨停，
        #    成功池完全没捕捉到）。这里单独扫 failPool：当日涨幅 ≥7% 的票记进
        #    `fromFailSuccess`（**不进 success、不进 compare.done**，否则 G66 的「池内 pct≥7%」
        #    口径会被这批池外票打破），并从 failPool 摘掉——它是「已反包」，不是「失效」。
        _kl_all = D.get("stkKlines") or {}
        for node in ("duanban", "chenPool"):
            box = D.get(node) or {}
            fp = box.get("failPool")
            if not isinstance(fp, list) or not fp:
                continue
            ff = box.get("fromFailSuccess")
            if not isinstance(ff, list):
                ff = []
            have2 = {str(x.get("code")) for x in ff if isinstance(x, dict)}
            rest2 = []
            for f in fp:
                if not isinstance(f, dict):
                    continue
                c = str(f.get("code") or "")
                bars = _kl_all.get(c) or []
                pct = None
                if len(bars) >= 2:
                    try:
                        d1 = str(bars[-1][0])[:10]
                        if d1 == today:                      # 只用当日那根，避免把历史涨幅当今天
                            pct = (float(bars[-1][2]) / float(bars[-2][2]) - 1) * 100
                    except Exception:                        # noqa: BLE001
                        pct = None
                if pct is not None and pct >= SUCCESS_PCT:
                    # 同上：连板晋级不是反包，别记进「失效池反包」
                    try:
                        import pattern_lib
                        _p2, _ = pattern_lib.pattern_of(c, _kl_all.get(c) or [], upto=today)
                        if _p2 == "连板晋级":
                            rest2.append(f)
                            continue
                    except Exception:                            # noqa: BLE001
                        pass
                    if c and c not in have2:
                        ff.insert(0, {"code": c, "name": f.get("name") or "", "sector": f.get("sector") or "",
                                      "pct": round(pct, 2), "successDate": today,
                                      "poolFrom": "failPool", "fromFail": True,
                                      "form": f.get("form") or "", "archivedDate": f.get("archivedDate")})
                        have2.add(c)
                        moved.append((node, c, f.get("name"), pct))
                    continue                                 # 从失效池摘掉
                rest2.append(f)
            box["failPool"] = rest2
            if ff:
                box["fromFailSuccess"] = ff[:30]
        # G66 契约（2026-11-29 修）：compare.today.done **必须严格等于**「池内所有 pct≥7% 的票」，
        # 一个不能少、也一个不能多。原来这里是「只增不删」的 append：换个交易日、池一重算，
        # done 里就留下一堆已经不在池内的旧票 —— 2026-11-29 实测 G66 报
        # 「今日已兑现里有 40 只不在池内或涨幅不足 +7%」直接拦部署。
        # 改为每次运行按池重建（与 audit_pipeline.g66 的 want 同一口径：chenPool 四池 + duanban 三池）。
        cp = D.get("chenPool") or {}
        cmp_ = cp.setdefault("compare", {})
        tdy = cmp_.setdefault("today", {})
        old_done = tdy.get("done") if isinstance(tdy.get("done"), list) else []
        old_nm = {str(x.get("code")): str(x.get("name") or "")
                  for x in old_done if isinstance(x, dict)}
        # 名称兜底：录入口只有代码时（用户从 🔍 面板复制，历史上只有代码），
        # 用全库名称表补，别让兑现列表出现「601086 601086」。
        _nm = {}
        for _node in ("duanban", "chenPool", "breakoutPool", "harmonic"):
            _b = D.get(_node) or {}
            for _k, _v in _b.items():
                if isinstance(_v, list):
                    for _e in _v:
                        if isinstance(_e, dict) and _e.get("code") and _e.get("name"):
                            _nm.setdefault(str(_e["code"]), str(_e["name"]))
        for _c, _v in ((D.get("stockConcepts") or {}).get("items") or {}).items():
            if isinstance(_v, dict) and _v.get("name"):
                _nm.setdefault(str(_c), str(_v["name"]))
        want = {}
        _bad_pct = 0
        for _pool, _keys in ((cp, ("strict", "loose", "watching", "success")),
                             (D.get("duanban") or {}, ("confirmed", "watching", "success"))):
            for _k in _keys:
                for _e in (_pool.get(_k) or []):
                    if not isinstance(_e, dict):
                        continue
                    try:
                        _v = float(_e.get("pct"))
                    except (TypeError, ValueError):
                        _bad_pct += 1          # 2026-12-11：不再静默——末尾汇总一条，避免刷屏
                        continue
                    if _v >= SUCCESS_PCT:
                        _c = str(_e.get("code") or "")
                        if _c:
                            want[_c] = (round(_v, 2), _e.get("name") or "")
        if _bad_pct:
            print("[warn] %d 只条目 pct 缺失/非数值，未参与「反包成功」判定（多为抓取缺列）"
                  % _bad_pct, file=sys.stderr)
        done = []
        dropped = 0
        for _c, (_pct, _n) in sorted(want.items()):
            done.append({"code": _c,
                         "name": _n or _nm.get(_c) or old_nm.get(_c) or "",
                         "pct": _pct})
        for _x in old_done:
            if isinstance(_x, dict) and str(_x.get("code")) not in want:
                dropped += 1
        tdy["done"] = done
        print("[pool-success] 重建 compare.today.done %d 只（剔除过期 %d 只）" % (len(done), dropped))

        common.write_data_js(DATA, D, label="[pool-success]")
        print("[pool-success] 移入成功池 %d 只（≥ +%.0f%%）" % (len(moved), SUCCESS_PCT))
        for m in moved[:10]:
            print("   %s %s %s +%.1f%%" % (m[0], m[1], m[2], m[3]))
    finally:
        release("pool-success")
    return 0


if __name__ == "__main__":
    sys.exit(main())
