#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R100z9x：开盘精选 AI 文案写回（只改 duanban.brief 的 marketLine / sentiment / pushText / picks）。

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

# 2026-12-16：脚本 MARKETLINE 即「至 10:00 累计」口径，原样沿用（同一时刻、同一源）。
MARKETLINE = (
    '上证指数-0.37%（开盘-0.53%），深证成指-0.49%（开盘-0.72%），创业板指-0.53%（开盘-0.86%），'
    '10:00 累计两市成交约 4059 亿'
)

SENTIMENT = (
    '偏弱：上证-0.37%、深成-0.49%、创业板-0.53%，88行业仅11红盘、中位-0.95%。'
    '领涨能源金属+1.26%、电机+0.94%、消费电子+0.84%；领跌影视院线-2.86%、零售-2.87%、旅游及酒店-3.53%。'
    '资金高低切换：净流入IT服务+12.2亿、消费电子+6.2亿、自动化设备+5.5亿，净流出元件-13.7亿、通信设备-11.4亿；'
    '两市4059亿，较昨日同期缩量5%。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数低开后小幅回补，上证-0.37%（开-0.53%）、深成-0.49%（开-0.72%）、创业板-0.53%（开-0.86%），仍全线下跌。'
    '88 个行业 11 涨 77 跌、中位-0.95%，领涨 能源金属+1.26%、电机+0.94%、消费电子+0.84%，领跌 旅游及酒店-3.53%、零售-2.87%、影视院线-2.86%。'
    '主力净流入前三 IT服务+12.2亿、消费电子+6.2亿、自动化设备+5.5亿；净流出前三 元件-13.7亿、通信设备-11.4亿、化学制药-6.3亿。'
    '至 10:00 两市成交约 4059 亿，较昨日同期 4259 亿缩量约 5%。\n\n'
    '② 板块推演：消费电子涨 0.84% 且净流入 6.2 亿，是少数价格与资金同向的板块，叠加自动化设备涨 0.51% 且净流入 5.5 亿，日内具备延续基础，'
    '但指数走弱、量能收缩下更像结构性活跃，追高需防冲高回落。能源金属、电机领涨但主力资金未进前列，上涨缺少资金背书，只当轮动不追。'
    'IT服务净流入 12.2 亿却下跌近 1%，属钱进价不涨，价格未转强前观望。'
    '元件、通信设备、化学制药居净流出前三且价格同步走弱，继续回避；旅游及酒店、零售、影视院线跌幅居前，昨日领涨的燃气今日反手跌超 2%，说明热点持续性差，反弹只当修复。'
)

# 2026-12-16：open_pick10 --top 5 出 5 只，10:05 gtimg 复核现价均仍站上全天 VWAP，无作废条件触发，保留 5 只。
# 002045 国光电器 11.13 元、002692 远程股份 4.17 元已封涨停，minuteWhy 写明当日无法买入（未硬凑可交易标的）。
PICKS = [
    {
        "code": "002045",
        "name": "国光电器",
        "sector": "消费电子",
        "total": 78.0,
        "minuteWhy": "前半小时自开盘价算 0.00%（开盘 11.13 元即涨停价），均价 11.13 元、100% 时间站上、破线 0 次，同期量比 1.05；10:05 复核现价 11.13 元、当日 +9.98% 仍封涨停，盘中最低下探 11.10 元后回封，当日无法买入",
        "boardWhy": "消费电子今日 +0.42%（10:00 快照 +0.84%），是 88 个行业中仅 11 个红盘之一，且主力净流入 6.2 亿居前三，价格与资金同向；个股涨停属板块内强势品种",
        "trigger": "已封涨停无买入窗口；若开板，需守住全天均价 11.13 元并回封 11.13 元",
        "invalid": "跌破当日均价 11.13 元或当日低点 11.10 元"
    },
    {
        "code": "603025",
        "name": "大豪科技",
        "sector": "自动化设备",
        "total": 66.8,
        "minuteWhy": "前半小时自开盘价算 +4.36%，均价 14.50 元、77% 时间站上、破线 2 次，同期量比 2.15 属明显放量；10:05 复核现价 14.55 元、当日 +4.08%，仍高于全天均价 14.49 元约 0.4%",
        "boardWhy": "自动化设备今日 +0.28%（10:00 快照 +0.51%），主力净流入 5.5 亿居前三，价格与资金同向，是少数逆势收红且有资金流入的板块",
        "trigger": "守住全天均价 14.49 元并放量突破上午高点 14.72 元",
        "invalid": "跌破全天均价 14.49 元或当日低点 13.97 元"
    },
    {
        "code": "600475",
        "name": "华光环能",
        "sector": "电力",
        "total": 65.7,
        "minuteWhy": "前半小时自开盘价算 -1.51%，均价 10.97 元、67% 时间站上、破线 1 次，同期量比 0.47 属缩量；10:05 复核现价 11.03 元、当日 -3.33%，仅高于全天均价 11.00 元约 0.3%，动能偏弱",
        "boardWhy": "电力今日 -1.92%，板块整体走弱；该板块近 3 日仍在行业榜前九，个股属前期强势板块回调中的缩量整理，缺少今日板块合力",
        "trigger": "放量重新站上上午高点 11.25 元并守住全天均价 11.00 元",
        "invalid": "跌破全天均价 11.00 元或当日低点 10.82 元"
    },
    {
        "code": "002692",
        "name": "远程股份",
        "sector": "电网设备",
        "total": 65.4,
        "minuteWhy": "前半小时自开盘价算 +10.32%，均价 4.11 元、70% 时间站上、破线 2 次，同期量比 4.74 属大幅放量；10:05 复核现价 4.17 元、当日 +10.03% 封涨停，当日无法买入",
        "boardWhy": "电网设备今日 -1.50%，板块整体走弱；个股逆板块放量涨停，属独立行情，缺少板块资金合力",
        "trigger": "已封涨停无买入窗口；若开板，需守住全天均价 4.11 元并回封 4.17 元",
        "invalid": "跌破全天均价 4.11 元或当日低点 3.75 元"
    },
    {
        "code": "002838",
        "name": "道恩股份",
        "sector": "塑料制品",
        "total": 63.9,
        "minuteWhy": "前半小时自开盘价算 +2.35%，均价 23.45 元、73% 时间站上、破线 1 次，同期量比 1.34 属温和放量；10:05 复核现价 23.50 元、当日 +2.84%，略高于全天均价 23.44 元",
        "boardWhy": "塑料制品今日 -0.99%，板块整体走弱且无资金流入；个股逆板块收红属独立强势，缺少板块背书",
        "trigger": "守住全天均价 23.44 元并放量突破上午高点 23.94 元",
        "invalid": "跌破全天均价 23.44 元或当日低点 22.62 元"
    }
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
    star["marketLine"] = MARKETLINE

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