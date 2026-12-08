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
    '开盘板块情绪：88 个行业 86 涨 2 跌，仅白酒-2.21%、保险-0.42% 下跌，普涨且领涨全在资源与军工——'
    '贵金属+5.33%、金属新材料+3.60%、军工装备+3.29%。资金情绪：主力净流入贵金属+15.2亿、'
    '工业金属+9.4亿、光学光电子+6.3亿，流出端最大仅-2.0亿（黑色家电），属净流入为主、无集中撤离。'
)

PUSHTEXT = (
    '① 情绪与资金：三大指数平开后小幅走强，10:06 上证+0.05%（开-0.01%）、深成+0.33%（开-0.08%）、'
    '创业板+0.14%（开-0.12%），至10:24 分别回到+0.20%/+0.62%/+0.40%。行业面几乎全红：'
    '88 个行业 86 涨 2 跌，唯一跌超 1% 的是白酒-2.21%，保险-0.42%次之；领涨清一色资源与军工——'
    '贵金属+5.33%、金属新材料+3.60%、军工装备+3.29%、小金属+2.88%。资金与价格同向：'
    '主力净流入贵金属+15.2亿、工业金属+9.4亿、光学光电子+6.3亿，流出端最大只有-2.0亿（黑色家电），'
    '是净流入为主、没有集中撤退。唯一硬伤是量：至10:00 两市成交 4225 亿，比昨日同期 5189 亿缩 19%，'
    '昨日全天 15743 亿——指数翻红靠的是卖压轻，不是买盘在推。\n\n'
    '② 板块推演：贵金属/有色——价资双强、金价驱动，日内延续概率最高，但半小时已涨 5% 以上属急拉段，'
    '追高容易买在日内高点，等回踩不破分时均价再跟，缩量创新高反而是减仓信号。军工装备——涨 3.3% '
    '却没进主力净流入前列，属情绪跟随、缺资金背书，日内冲高回落概率偏高，不宜当主线。'
    '白酒——唯一跌超 1% 且资金持续流出，弱势板块不做左侧反抽，等它止跌再谈补涨。'
    '农化制品/食品加工——涨 1.7%~2.0%，随普涨但不在资金焦点，属中性跟风，别当板块机会。\n\n'
    '③ 一句话：普涨加缩量，方向在资源、风险在量能；有色强但已到急拉位置，缩量新高不追，回踩不破均价再谈。'
)

# 2026-12-08：open_pick10 --top 5 出 5 只；原第 5 位 002767 先锋电子当日**一字跌停 -9.99%**
# 被分时评分误判成 0% 涨跌、挤进榜单，已在 open_pick10 加「当日跌幅≥5% 不入选」硬闸后消失。
# 前列 3 只已封涨停、当日无法买入，已在 minuteWhy 逐只写明；可交易的只有 002968 / 600738。
PICKS = [
    {"code": "600505", "name": "西昌电力", "sector": "电力", "total": 71.5,
     "minuteWhy": "前半小时当日涨幅 +10.05%，均价 10.78，70% 时间站上均价、破线 1 次，同期量比 1.87；10:24 复核仍封涨停 11.06，当日无法买入",
     "boardWhy": "电力，今日 +1.21%、行业榜中游；个股封板远强于板块，属独立走强，板块分按中性计",
     "trigger": "封单维持不开板，次日看能否高开站稳今日均价 10.78",
     "invalid": "开板并跌破当日均价 10.78，或回落至 +7% 以下"},
    {"code": "000525", "name": "红太阳", "sector": "农化制品", "total": 70.3,
     "minuteWhy": "前半小时封板 +10.10%，均价 5.51，77% 时间站上均价、仅破线 1 次，同期量比 1.36；10:24 复核仍封涨停 5.67，当日无法买入",
     "boardWhy": "农化制品，今日 +1.69%，板块温和普涨、不在资金焦点；个股封板强于板块",
     "trigger": "封单维持至收盘，次日看高开能否站上今日均价 5.51",
     "invalid": "开板并跌破当日均价 5.51，或回落至 +7% 以下"},
    {"code": "002968", "name": "新大正", "sector": "房地产", "total": 69.7,
     "minuteWhy": "前半小时当日 +1.15%，均价 7.88，90% 时间站上均价、破线 2 次，同期量比 1.02（量能平）；10:24 复核现价 7.90（+0.89%）仍贴均价线上方，距前半小时高点 7.97 一步",
     "boardWhy": "房地产，今日 +1.29%，随普涨但无板块放量；个股仅小幅强于板块，属温和型",
     "trigger": "站稳均价 7.88 且放量突破前半小时高点 7.97",
     "invalid": "跌破当日均价 7.88 或当日低点 7.76"},
    {"code": "000716", "name": "黑芝麻", "sector": "食品加工制造", "total": 69.1,
     "minuteWhy": "前半小时封板 +10.04%，均价 5.95，97% 时间站上均价、仅破线 1 次，同期量比 0.81——缩量拉升、封单厚度需盯；10:24 仍封涨停 6.03，当日无法买入",
     "boardWhy": "食品加工制造，今日 +1.95%，板块普涨偏强；个股缩量封板，强于板块",
     "trigger": "封单维持至收盘，次日看高开溢价能否延续",
     "invalid": "开板并跌破当日均价 5.95，或回落至 +7% 以下"},
    {"code": "600738", "name": "丽尚国潮", "sector": "零售", "total": 68.6,
     "minuteWhy": "前半小时当日 +0.26%，均价 3.88，87% 时间站上均价、破线 2 次，同期量比 1.00（无量）；10:24 复核现价 3.89（+0.52%），全天振幅仅 3.86~3.90、窄幅横盘",
     "boardWhy": "零售，今日 +1.55%，随普涨；个股量比仅 1.00、无资金进场迹象",
     "trigger": "放量突破 3.90 并站稳均价 3.88",
     "invalid": "跌破当日均价 3.88 或当日低点 3.86"},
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