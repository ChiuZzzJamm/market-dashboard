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

# 2026-12-21：marketLine 统一到「至 10:00 累计」口径（腾讯 day/query 同源回算 4230 亿，昨日同期 4288 亿）。
MARKETLINE = (
    '上证指数+0.32%（开盘-0.17%），深证成指+0.91%（开盘+0.16%），创业板指+1.07%（开盘+0.24%），'
    '10:00 累计两市成交约 4230 亿'
)

SENTIMENT = (
    '开盘偏多但价资背离：上证+0.32%、深成+0.91%、创业板+1.07%低开翻红，90行业82涨8跌、中位+0.95%。'
    '科技传媒链领涨，软件开发+5.58%、IT服务+3.59%、影视院线+3.54%；贵金属-1.80%、养殖业-0.82%垫底。'
    '净流入银行+17.9亿、白酒+5.5亿、港口航运+3.1亿，净流出化学制品-10.1亿、汽车整车-8.0亿。'
    '至10:00两市4230亿，较昨日微缩。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数低开后翻红，上证+0.32%（开-0.17%）、深成+0.91%（开+0.16%）、创业板+1.07%（开+0.24%）。'
    '90个行业82涨8跌、中位+0.95%，普涨面很广。领涨集中在科技与传媒链：软件开发+5.58%、IT服务+3.59%、影视院线+3.54%、计算机设备+3.40%、文化传媒+3.12%、医疗服务+3.09%、军工电子+2.73%。'
    '垫底是贵金属-1.80%、养殖业-0.82%、白酒-0.47%，下跌板块跌幅均在2%以内。'
    '主力资金流向与涨幅榜背离：净流入银行+17.9亿、白酒+5.5亿、港口航运+3.1亿，净流出化学制品-10.1亿、汽车整车-8.0亿、军工装备-8.0亿。'
    '至10:00两市成交4230亿，较昨日同期4288亿基本持平略缩。\n\n'
    '② 板块推演：软件开发和计算机设备领涨却未进主力净流入榜，属情绪与题材驱动的普涨，日内有惯性但缺资金承接，追高要防冲高回落。'
    '银行、白酒涨幅不大（白酒还翻绿）却有十亿级资金承接，是防守方的低吸方向，弹性有限但回落风险小。'
    '化学制品本身仅涨约1.5%却净流出10.1亿居首，价涨钱走，日内不宜追；军工装备涨约2.7%同样净流出8.0亿，内部分化会更明显。'
    '贵金属-1.80%领跌且无资金支撑，继续回避。'
)

# 2026-12-21：open_pick10 --top 5 出 5 只，10:06 gtimg 复核全部仍站上全天 VWAP（600571 信雅达 11.14 元已封涨停、写明当日无法买入；
# 600854 春兰股份当日翻绿、仅高于均价约0.6%，minuteWhy 已注明贴线边缘），无作废触发，未删。
PICKS = [
    {
        "code": "600571",
        "name": "信雅达",
        "sector": "软件开发",
        "total": 80.3,
        "minuteWhy": "前半小时自开盘价算 +6.81%，均价 10.88 元、83% 时间站上、破线 1 次，同期量比 1.39；10:06 复核现价 11.14 元、当日 +9.97% 已封涨停，当日无法买入",
        "boardWhy": "软件开发今日 +5.58% 居 90 行业第一（10:05 快照），近3日涨幅居行业 TOP6；板块领涨但未进主力净流入榜，属情绪驱动",
        "trigger": "已封涨停无买入窗口；若开板需守住全天均价 10.83 元并回封 11.14 元",
        "invalid": "跌破全天均价 10.83 元或当日低点 10.20 元"
    },
    {
        "code": "002212",
        "name": "天融信",
        "sector": "软件开发",
        "total": 76.3,
        "minuteWhy": "前半小时自开盘价算 +2.51%，均价 7.29 元、80% 时间站上、破线 2 次，同期量比 1.23；10:06 复核现价 7.37 元、当日 +7.43%，高于全天均价 7.28 元约 1.2%",
        "boardWhy": "软件开发今日 +5.58% 居 90 行业第一（10:05 快照），近3日涨幅居行业 TOP6；板块领涨但未进主力净流入榜，属情绪驱动",
        "trigger": "守住全天均价 7.28 元并放量突破上午高点 7.44 元",
        "invalid": "跌破全天均价 7.28 元或当日低点 6.98 元"
    },
    {
        "code": "002268",
        "name": "电科网安",
        "sector": "计算机设备",
        "total": 74.8,
        "minuteWhy": "前半小时自开盘价算 +5.70%，均价 28.70 元、73% 时间站上、破线 3 次，同期量比 1.29；10:06 复核现价 29.61 元、当日 +7.40%，高于全天均价 28.69 元约 3.2%",
        "boardWhy": "计算机设备今日 +3.40% 居 90 行业第四（10:05 快照），近3日涨幅居行业 TOP3；板块大涨但未进主力净流入榜",
        "trigger": "守住全天均价 28.69 元并放量突破上午高点 29.96 元",
        "invalid": "跌破全天均价 28.69 元或当日低点 27.15 元"
    },
    {
        "code": "603051",
        "name": "鹿山新材",
        "sector": "化学制品",
        "total": 69.1,
        "minuteWhy": "前半小时自开盘价算 +10.98%，均价 34.83 元、97% 时间站上、破线 1 次，同期量比 0.85；10:06 复核现价 35.39 元、当日 +10.01% 已封涨停，当日无法买入",
        "boardWhy": "化学制品今日 +1.48%（10:05 快照），但主力净流出 10.1 亿元居全场第一，板块价涨钱走",
        "trigger": "已封涨停无买入窗口；若开板需守住全天均价 34.32 元并回封 35.39 元",
        "invalid": "跌破全天均价 34.32 元或当日低点 31.89 元"
    },
    {
        "code": "600854",
        "name": "春兰股份",
        "sector": "白色家电",
        "total": 69.0,
        "minuteWhy": "前半小时自开盘价算 +0.71%，均价 4.24 元、80% 时间站上、破线 1 次，同期量比 1.04；10:06 复核现价 4.27 元、当日 -0.47% 翻绿，仅高于全天均价 4.24 元约 0.6%，贴均价线边缘",
        "boardWhy": "白色家电今日 +1.04%（10:05 快照），板块温和普涨、未进主力资金榜",
        "trigger": "站稳全天均价 4.24 元并放量突破上午高点 4.28 元",
        "invalid": "跌破全天均价 4.24 元或当日低点 4.21 元"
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