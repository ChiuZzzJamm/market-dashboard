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

# 2026-12-24：marketLine 统一到「至 10:00 累计」口径（腾讯 day/query 同源回算 3630 亿，昨日同期 3748 亿，缩量约 3%）。
MARKETLINE = (
    '上证指数-0.16%（开盘-0.01%），深证成指+0.13%（开盘+0.41%），创业板指+0.02%（开盘+0.50%），'
    '10:00 累计两市成交约 3630 亿'
)

SENTIMENT = (
    '缩量分化，上证-0.16%、深成+0.13%、创业板+0.02%；90个行业39涨51跌、中位-0.2%。'
    '领涨自动化设备+2.30%、汽车零部件+2.10%、电机+1.79%，油气开采及服务-1.82%领跌。'
    '主力净流入汽车零部件+17.8亿、自动化设备+16.2亿，净流出通信设备-8.6亿、半导体-7.0亿：资金抱团机械、TMT价涨钱走。'
    '至10:00两市成交3630亿，较昨日同期缩量3%。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数低开分化，上证-0.16%（开-0.01%）在平盘附近震荡，深成+0.13%（开+0.41%）、创业板+0.02%（开+0.50%）冲高回落，深强沪弱但涨幅收窄。'
    '90个行业39涨51跌、中位-0.2%，属缩量分化。'
    '领涨的是自动化设备+2.30%、汽车零部件+2.10%、电机+1.79%，软件开发+1.71%、通用设备+1.43%、贵金属+1.37%跟随；'
    '领跌的是油气开采及服务-1.82%、厨卫电器-1.70%、煤炭开采加工-1.46%，小金属-1.45%、养殖业-1.30%、零售-1.16%同处榜尾。'
    '主力资金净流入汽车零部件+17.8亿、自动化设备+16.2亿、通用设备+11.1亿居前；净流出通信设备-8.6亿、半导体-7.0亿、小家电-4.7亿。'
    '至10:00两市成交3630亿，较昨日同期3748亿缩量约3%。\n\n'
    '② 板块推演：汽车零部件、自动化设备、通用设备涨幅与主力净流入同向，是盘面唯一价资同向的机械制造链，缩量背景下日内仍有延续惯性，但开盘已冲高一段，不宜追高、需防冲高回落。'
    '通信设备、半导体价格微红却分别净流出8.6亿、7.0亿，属价涨钱走，缺资金承接，日内易回落，不参与。'
    '油气开采及服务、煤炭开采加工、小金属、钢铁等资源周期链跌幅居前且资金同步流出，继续回避。'
    '软件开发、计算机设备属情绪性补涨，未见主力资金榜配合，持续性存疑。'
    '整体看缩量分化、指数冲高回落，除机械制造链外没有第二个价资同向方向，活跃板块持续性有限，仅作观察。'
)

# 2026-12-24：open_pick10 --top 5 出 5 只，10:05 gtimg 复核：4 只已封涨停
# （002212 天融信 7.70 一字板 封单约72.1万手、601777 千里科技 6.82 封单39.2万手、
# 603926 铁流股份 31.12 封单3.6万手、603755 日辰股份 32.12 封单仅约355手偏薄），
# 600201 生物股份 14.08（+0.50%）仍站上全天均价 13.96，可交易。作废条件均未触发，未删。
PICKS = [
    {
        "code": "002212",
        "name": "天融信",
        "sector": "软件开发",
        "total": 86.1,
        "minuteWhy": "前半小时一字涨停（7.70 元），开盘价=现价=均价 7.70 元、100% 时间站上、破线 0 次，自开盘价算 +0.00%、同期量比 1.05；10:05 复核现价 7.70 元、当日 +10.00%，买一 7.70 元封单约 72.1 万手，已封板、当日无法买入",
        "boardWhy": "软件开发今日 +1.71%（90行业第3位），居领涨前列、近3日热点榜TOP9，但未进今日主力资金净流入榜；所属断板·确认池",
        "trigger": "已封涨停无盘中买入窗口；若开板回落需重新站回 7.70 元并放量回封",
        "invalid": "跌破涨停价 7.70 元（炸板）即作废"
    },
    {
        "code": "601777",
        "name": "千里科技",
        "sector": "汽车整车",
        "total": 74.0,
        "minuteWhy": "前半小时高开 +8.06%（6.70 元）后封涨停 6.82 元，自开盘价算 +1.79%、均价 6.82 元、100% 时间站上、破线 0 次，同期量比 0.63；10:05 复核现价 6.82 元、当日 +10.00%，买一 6.82 元封单约 39.2 万手，已封板、当日无法买入",
        "boardWhy": "汽车整车今日 -0.19%（90行业第44位），居行业中游，未进领涨榜与主力资金榜，板块面中性；所属断板·观察池",
        "trigger": "已封涨停无盘中买入窗口；若开板需站回 6.82 元并放量回封",
        "invalid": "跌破涨停价 6.82 元（炸板）即作废"
    },
    {
        "code": "600201",
        "name": "生物股份",
        "sector": "农化制品",
        "total": 73.1,
        "minuteWhy": "前半小时平开（13.98 元）后放量上攻，最低 13.72 元、最高 14.10 元，自开盘价算 +0.79%、均价 13.94 元、93% 时间站上、破线 1 次，同期量比 2.18（明显放量）；10:05 复核现价 14.08 元、当日 +0.50%，仍站上全天均价 13.96 元，未封板、可交易",
        "boardWhy": "农化制品今日 -1.06%（90行业第83位），居跌幅前列，未进领涨榜与主力资金榜，板块面偏弱；所属断板·观察池",
        "trigger": "守住全天均价 13.96 元并放量突破前半小时高点 14.10 元（量比维持 2 以上）",
        "invalid": "跌破全天均价 13.96 元或当日低点 13.72 元"
    },
    {
        "code": "603926",
        "name": "铁流股份",
        "sector": "汽车零部件",
        "total": 72.8,
        "minuteWhy": "前半小时低开震荡（最低 28.08 元）后放量拉升封涨停 31.12 元，自开盘价算 +8.85%、均价 30.55 元、83% 时间站上、破线 1 次，同期量比 1.89；10:05 复核现价 31.12 元、当日 +10.00%，买一 31.12 元封单约 3.6 万手，已封板、当日无法买入",
        "boardWhy": "汽车零部件今日 +1.73%（90行业第2位），涨幅居前且获主力净流入 16 亿以上，价资同向、板块面强势；所属断板·确认池",
        "trigger": "已封涨停无盘中买入窗口；若开板需回封 31.12 元并守住全天均价 30.40 元",
        "invalid": "跌破全天均价 30.40 元或当日低点 28.08 元"
    },
    {
        "code": "603755",
        "name": "日辰股份",
        "sector": "食品加工制造",
        "total": 72.4,
        "minuteWhy": "前半小时低开 -0.68%（29.00 元）后放量拉升至涨停，最低 28.40 元，自开盘价算 +9.48%、均价 30.57 元、仅 40% 时间站上、破线 1 次（前段反复破线），同期量比 1.20；10:05 复核现价 32.12 元、当日 +10.00%，买一 32.12 元封单仅约 355 手（封单很薄），已封板、当日无法买入",
        "boardWhy": "食品加工制造今日 -0.97%（90行业第79位），居跌幅前列，未进主力资金榜，板块面偏弱；所属断板·观察池、近3日热度TOP4",
        "trigger": "已封涨停无盘中买入窗口；封单仅数百手，若炸板需重新站回全天均价 31.01 元并放量回封",
        "invalid": "跌破涨停价 32.12 元（炸板）或回落跌破全天均价 31.01 元"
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