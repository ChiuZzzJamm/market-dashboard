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

# 可选：picks 删减白名单（只删不加）。空集合=保持 open_pick10 原样。
# 2026-12-28：5 只 10:04 gtimg 复核全部站上全天均价线，无作废触发，DROP_CODES 置空。
DROP_CODES = set()

MARKETLINE = (
    '上证指数-0.17%（开盘-0.26%），深证成指-0.58%（开盘-0.46%），创业板指-0.60%（开盘-0.56%），'
    '10:00 累计两市成交约 3734 亿'
)

SENTIMENT = (
    '指数弱、个股暖：上证-0.17%、深成-0.58%、创业板-0.60%，90个行业56涨34跌。'
    '领涨种植业与林业+1.78%、软件开发+1.56%、电力+1.33%，领跌贵金属-2.43%、教育-1.44%。'
    '主力净流入电力+12.4亿、IT服务+9.9亿，净流出消费电子-8.9亿、半导体-7.3亿，'
    '资金向电力与周期链集中、电子链承压。至10:00两市成交3734亿，较昨日同期缩量约3%。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数低开窄幅震荡，上证-0.17%（开-0.26%）、深成-0.58%（开-0.46%）、'
    '创业板-0.60%（开-0.56%），个股结构强于指数，90个行业56涨34跌、中位+0.20%。'
    '领涨种植业与林业+1.78%、软件开发+1.56%、电池+1.47%、化学原料+1.39%、电力+1.33%，'
    '钢铁、建筑材料、电网设备、煤炭开采加工涨幅均在1%上下；'
    '领跌贵金属-2.43%、教育-1.44%、影视院线-1.09%、半导体-1.01%。'
    '主力净流入电力+12.4亿居首、IT服务+9.9亿、证券+5.0亿、建筑材料+4.9亿、房地产+4.6亿，'
    '净流出消费电子-8.9亿、半导体-7.3亿、汽车零部件-6.9亿、贵金属-5.8亿。'
    '至10:00两市成交3734亿，较昨日同期3852亿缩量约3%。\n\n'
    '② 板块推演：电力（+1.33%、净流入12.4亿、97涨11跌）是价格与资金最一致的方向，'
    '叠加建筑材料、煤炭开采加工、电网设备同步走强，公用事业与周期链承接最扎实，'
    '日内有望维持强势，但已连续领涨、短线需防冲高回落。'
    '软件开发（+1.56%、+1.9亿）价资同向，是科技内部唯一亮点，只作跟踪；'
    'IT服务价格未涨却净流入近10亿，属滞涨待确认，不宜抢跑。'
    '电池（+1.47%）价格强、资金净流出2.4亿，属价涨钱走，追高防回落。'
    '贵金属跌幅居首且净流出5.8亿，半导体、消费电子同为跌幅与流出前列，'
    '汽车零部件流出6.9亿，均属资金撤离方向，日内反抽以修复看待、继续回避。'
    '整体看，缩量下指数受权重拖累，机会集中在电力与周期链的价资同向方向，电子链与贵金属仍是资金流出地。'
)

# 2026-12-28：open_pick10 --top 5 出 5 只，10:04 gtimg 复核全部站上全天 VWAP、无作废触发，未删。
# 000908 石药景峰 5.19 封涨停（买一约18.4万手）、002045 国光电器 12.83 封涨停（买一约18.0万手）；
# 002320 海峡股份 5.10 > 均价 5.064、601360 三六零 9.38 > 均价 9.24、002506 协鑫集成 1.42 > 均价 1.385。
# 全部主板、无 ST、黑名单无命中。
PICKS = [
    {
        "code": "000908",
        "name": "石药景峰",
        "sector": "化学制药",
        "total": 72.7,
        "minuteWhy": "前半小时低开-0.20%（4.74元）后单边拉升封涨停 5.19 元，最低 4.72 元，自开盘价算 +9.49%、均价 5.13 元、87% 时间站上、破线 1 次，同期量比 2.01；10:04 复核现价 5.19 元、当日 +9.96%，买一 5.19 元封单约 18.4 万手，已封板、当日无法买入",
        "boardWhy": "化学制药今日 -0.42%（90个行业约第73位），主力净流出约3.7亿，处中下游、价跌钱走，板块面偏弱；所属断板·观察池，兼入陈学长·放宽池",
        "trigger": "已封涨停无盘中买入窗口；若开板需重新回封 5.19 元并守住全天均价 5.11 元",
        "invalid": "跌破涨停价 5.19 元（炸板）即作废"
    },
    {
        "code": "002320",
        "name": "海峡股份",
        "sector": "港口航运",
        "total": 69.1,
        "minuteWhy": "前半小时低开-1.18%（5.04元）后震荡回升，最低 5.01 元、最高 5.11 元，自开盘价算 +0.60%、均价 5.06 元、80% 时间站上、破线 3 次，同期量比 0.43；10:04 复核现价 5.10 元、当日 0.00%，仍站上全天均价 5.06 元，未封板、可交易",
        "boardWhy": "港口航运今日 +0.83%（90个行业约第14位），主力净流入约3.8亿、26涨5跌，价资双正向；近3日热度TOP3；所属断板·观察池",
        "trigger": "守住全天均价 5.06 元并放量突破前半小时高点 5.11 元",
        "invalid": "跌破全天均价 5.06 元或当日低点 5.01 元"
    },
    {
        "code": "601360",
        "name": "三六零",
        "sector": "软件开发",
        "total": 68.5,
        "minuteWhy": "前半小时高开+2.42%（9.30元）后冲高震荡，最低 9.04 元、最高 9.35 元，自开盘价算 -0.22%、均价 9.18 元、77% 时间站上、破线 1 次，同期量比 1.24；10:04 复核现价 9.38 元、当日 +3.30%，仍站上全天均价 9.24 元，未封板、可交易",
        "boardWhy": "软件开发今日 +1.56%（90个行业第2位），主力净流入约1.9亿、102涨32跌，价资双正向；所属陈学长·放宽池",
        "trigger": "守住全天均价 9.24 元并放量突破当日高点 9.44 元",
        "invalid": "跌破全天均价 9.24 元或当日低点 9.04 元"
    },
    {
        "code": "002045",
        "name": "国光电器",
        "sector": "消费电子",
        "total": 67.5,
        "minuteWhy": "前半小时高开+4.89%（12.23元）后封涨停 12.83 元，最低 12.22 元，自开盘价算 +4.91%、均价 12.66 元、83% 时间站上、破线 2 次，同期量比 2.15；10:04 复核现价 12.83 元、当日 +10.03%，买一 12.83 元封单约 18.0 万手，已封板、当日无法买入",
        "boardWhy": "消费电子今日 -0.34%（90个行业约第76位），主力净流出约8.9亿居首、价跌钱走，板块面弱；所属断板·观察池",
        "trigger": "已封涨停无盘中买入窗口；若开板需重新回封 12.83 元并守住全天均价 12.64 元",
        "invalid": "跌破涨停价 12.83 元（炸板）即作废"
    },
    {
        "code": "002506",
        "name": "协鑫集成",
        "sector": "光伏设备",
        "total": 66.6,
        "minuteWhy": "前半小时平开（1.33元）后震荡走高，最低 1.33 元、最高 1.41 元，自开盘价算 +5.26%、均价 1.38 元、70% 时间站上、破线 2 次，同期量比 1.64；10:04 复核现价 1.42 元、当日 +6.77%，仍站上全天均价 1.39 元，未封板、可交易",
        "boardWhy": "光伏设备今日 +0.70%（90个行业约第18位），主力净流入约3.1亿、61涨11跌，价资双正向；所属断板·观察池",
        "trigger": "守住全天均价 1.39 元并放量突破当日高点 1.44 元",
        "invalid": "跌破全天均价 1.39 元或当日低点 1.33 元"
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