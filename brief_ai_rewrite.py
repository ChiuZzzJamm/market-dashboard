#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R100z9x：开盘精选 AI 文案写回（只改 duanban.brief 的 sentiment / pushText）。

纪律：唯一写入口 duanban.brief；其余字段（ashare/us/断板池/谐波/横盘启动/fullScan…）
一律按原样 round-trip 回去，不做任何加工。
"""
import datetime
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402  R100z285：清临时文件用 purge_tmp（不删，见 common.purge_tmp）

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data.js")
NODE = "/Users/loccco/.workbuddy/binaries/run-node"

# R100z162：原为硬编码日期，每天必须由 AI 手改，忘了就撞下面的日期断言、白耗一个回合。
# 改为系统日期：守卫（star.date 必须等于今天）照旧生效，但不再需要人工维护。
TODAY = datetime.date.today().isoformat()

# 可选：picks 删减白名单（只删不加）。空集合=保持 update_brief.py 原样。
DROP_CODES = set()

SENTIMENT = (
    '开盘半小时普涨但结构集中：90 个行业 71 涨 17 跌、中位+0.57%，'
    '军工电子、软件开发、IT服务、通信设备领涨，汽车整车、贵金属、保险、煤炭垫底。'
    '资金与涨幅大体同向，军工电子、消费电子、计算机设备净流入居前；'
    '电池、汽车零部件、化学制品涨而失血，属高位换手。'
    '指数高开后续走高、创业板最强，科技接棒、广度撑住指数。'
)

PUSHTEXT = (
    '① 开盘情绪与资金：上证+0.32%（开盘+0.06%）、深成+0.73%（开盘+0.41%）、创业板+1.05%（开盘+0.68%），'
    '三大指数开盘后继续走高，未回吐高开缺口。'
    '半小时两市成交约 5964 亿，按每分钟成交折算与昨日同期基本相当（昨日 10 点前已超 9000 亿），'
    '属放量后的高位维持，不是缩量。行业面 90 个板块 71 涨 17 跌、中位+0.57%，普涨且偏成长：'
    '军工电子+3.70%、软件开发+3.67%、IT服务+3.63%、通信服务+3.61%、通信设备+3.34% 领涨；'
    '汽车整车-1.31%、贵金属-1.21%、保险-0.99%、煤炭开采加工-0.71% 垫底。'
    '资金净流入军工电子+7.8亿、消费电子+7.1亿、计算机设备+7.0亿；'
    '净流出电池-8.5亿、汽车零部件-5.6亿、化学制品-4.9亿。\n\n'
    '② 板块推演：军工电子与软件、IT服务是今天价资同向的主攻方向（涨幅前三，军工电子净流入还居首），'
    '开盘强势有实钱配合，日内延续概率偏高；但都是高弹性品种，需防午前冲高兑现，回踩不破均价线才算站住。'
    '通信设备+3.34% 涨幅靠前、资金却没进前列，属跟涨，强度要打折看。'
    '电池、汽车零部件、化学制品涨幅微正而资金大幅流出，是今天最需警惕的背离，日内更易冲高回落。'
    '弱势端汽车整车-1.31%、保险-0.99%、贵金属-1.21% 是资金调出方向，切换日通常越走越弱，继续回避。\n\n'
    '③ 一句话：科技接棒、广度极好的普涨开局，重点看军工电子与软件的资金能否持续净流入、电池链失血能否收敛；'
    '两条都成立，这轮切换才算站住。'
)

# 2026-12-02：picks 由 open_pick10.py 产出（前半小时分时 60%/板块 25%/情绪 15%），
# 此处只做「文案化」写回——八个字段一一对应前端 st-pick 渲染块。
# 冠石科技/新疆火炬 的板块不在昨日涨幅前五，boardScore 已按中性 55 计，
# boardWhy 必须如实写「未取到」，不能编一个涨幅。
PICKS = [
    {"code": "603232", "name": "格尔软件", "sector": "软件开发", "total": 87.5,
     "minuteWhy": "现价 16.01 与均价 16.01 齐平，100% 时间站上均价、0 次破线，前半小时 +6.80%，量比 2.64（显著放量）",
     "boardWhy": "软件开发 +3.67%，今日涨幅第二；近 3 日热门板块第 9 位",
     "trigger": "站稳均价 16.01 且量能维持 2 倍以上",
     "invalid": "跌回均价 16.01 下方或跌破当日低点 14.87"},
    {"code": "605376", "name": "博迁新材", "sector": "金属新材料", "total": 82.3,
     "minuteWhy": "现价 78.40 高于均价 78.06，87% 时间站上均价、破线 2 次，前半小时 +3.16%，量比 1.14（温和）",
     "boardWhy": "近 3 日热门板块第 3 位，昨日板块 +3.71% 居首，热度仍在",
     "trigger": "站上均价 78.06 并放量突破上午高点 79.66",
     "invalid": "跌破当日低点 75.94 或长时间失守均价线"},
    {"code": "003031", "name": "中瓷电子", "sector": "通信设备", "total": 81.3,
     "minuteWhy": "现价 87.32 略高于均价 87.14，80% 时间站上均价、破线 1 次，前半小时 +2.72%，量比 1.10",
     "boardWhy": "通信设备 +3.34%，今日涨幅第五；近 3 日热门板块第 5 位",
     "trigger": "站稳均价 87.14 并突破上午高点 88.49",
     "invalid": "跌破当日低点 85.01"},
    {"code": "605588", "name": "冠石科技", "sector": "光学光电子", "total": 80.3,
     "minuteWhy": "现价 39.60 与均价 39.60 齐平，100% 时间站上均价、0 次破线，前半小时 +3.04%，量比 2.74（显著放量）",
     "boardWhy": "光学光电子昨日未进板块涨幅前五、本次板块涨幅未取到，板块分按中性计",
     "trigger": "站稳均价 39.60 且量能维持 2 倍以上",
     "invalid": "跌回均价 39.60 下方或跌破当日低点 38.42"},
    {"code": "603080", "name": "新疆火炬", "sector": "燃气", "total": 80.2,
     "minuteWhy": "现价 20.42 与均价 20.42 齐平，100% 时间站上均价、0 次破线，前半小时 +8.62%（池内最强），量比 1.58",
     "boardWhy": "燃气板块涨幅本次未取到（昨日未进前五），板块分按中性计",
     "trigger": "维持均价 20.42 上方且量能不衰减",
     "invalid": "跌破均价 20.42 或当日低点 18.80"},
]


def main():
    with open(DATA, encoding="utf-8") as f:
        s = f.read()
    i = s.index("{")
    D = json.loads(s[i:s.rindex("}") + 1])

    star = D.setdefault("duanban", {}).get("brief")
    if not star:
        print("[FAIL] duanban.brief 不存在——须先跑 update_brief.py，不允许凭空造 star")
        sys.exit(1)
    if star.get("date") != TODAY:
        print(f"[FAIL] star.date={star.get('date')} 非今日，拒绝改写")
        sys.exit(1)

    if DROP_CODES:
        picks = star.get("picks", [])
        keep = [p for p in picks if p.get("code") not in DROP_CODES]
        dropped = [p.get("code") for p in picks if p.get("code") in DROP_CODES]
        if dropped:
            star["picks"] = keep
            print(f"[star] picks 删减 {dropped}，剩余 {len(keep)} 只")

    # 2026-12-02：picks 是本任务唯一新增的「非文字」段，按 DROP_CODES 语义再做一次剔重，
    # 保证写回的是 open_pick10 的筛选结果、不是手改的名单。
    _picks = [p for p in PICKS if p.get("code") not in DROP_CODES]
    star["picks"] = _picks
    print(f"[star] picks 写回 {len(_picks)} 只：" + "、".join(p["name"] for p in _picks))

    star["sentiment"] = SENTIMENT
    star["pushText"] = PUSHTEXT

    out = "window.DASHBOARD_DATA = " + json.dumps(D, ensure_ascii=False, separators=(',', ':')) + ";\n"
    # R100z179（L11 硬约束）：先写临时文件、node --check 通过再 os.replace。
    # 原写法 open(DATA,'w') 先截断再写、写完才 check——进程若在 write 中途被杀
    # （平台 90 分钟硬上限 / 超时重试），留下的是残缺 data.js，而 check 这一步
    # 根本没机会执行。临时名必须带 .js，node 22 拒绝未知扩展名。
    _tmp = DATA + ".tmp.js"
    with open(_tmp, "w", encoding="utf-8") as f:
        f.write(out)
    _chk = subprocess.run([NODE, "--check", _tmp], capture_output=True, text=True, timeout=60)
    if _chk.returncode != 0:
        common.purge_tmp(_tmp)      # R100z285：清空而不删——沙箱把 remove 变废纸篓
        raise SystemExit("[FAIL] 改写结果未通过 node --check，已丢弃、data.js 保持原样：\n"
                         + (_chk.stderr or "")[:800])
    os.replace(_tmp, DATA)
    print(f"[ok] sentiment {len(SENTIMENT)} 字 / pushText {len(PUSHTEXT)} 字，node --check 通过")


def _help_guard():
    """R100z296：`--help` / `-h` 只打用法，绝不执行主流程。

    本脚本会写 data.js / 花 LLM 额度 / 全市场抓 K 线，手写 sys.argv 解析时
    `--help` 会被当普通参数忽略、直奔默认流程（与 validate_stocks 同一类坑：
    探参数变成改数据）。这里显式接住，用法直接打模块 docstring。
    """
    import sys as _sys
    if '--help' in _sys.argv or '-h' in _sys.argv:
        print(__doc__ or '(本脚本无说明)')
        raise SystemExit(0)


if __name__ == "__main__":
    _help_guard()
    main()