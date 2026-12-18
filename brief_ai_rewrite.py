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

# 2026-12-18：marketLine 统一到「至 10:00 累计」口径（腾讯 day/query 同源回算 4288 亿，昨日同期 4356 亿）。
MARKETLINE = (
    '上证指数+0.61%（开盘+0.27%），深证成指+0.67%（开盘+0.89%），创业板指+0.83%（开盘+1.32%），'
    '10:00 累计两市成交约 4288 亿'
)

SENTIMENT = (
    '普涨偏多：上证+0.61%、深成+0.67%、创业板+0.83%，90行业88涨2跌、中位+0.97%。'
    '领涨旅游及酒店+2.85%、环保设备+2.36%、机场航运+1.76%；垫底保险-0.12%、黑色家电-0.27%，银行证券仅微涨。'
    '资金：半导体+19.0亿、零售+4.7亿、机场航运+4.4亿净流入；消费电子-2.3亿、其他电子-1.9亿净流出。'
    '至10:00两市4288亿，较昨日同期基本持平。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数高开后分化，上证+0.61%（开+0.27%）抬升，深成+0.67%（开+0.89%）、创业板+0.83%（开+1.32%）自开盘回落。'
    '90个行业88涨2跌、中位+0.97%，仅保险-0.12%、黑色家电-0.27%翻绿，银行+0.22%、证券+0.19%明显落后。'
    '领涨旅游及酒店+2.85%、环保设备+2.36%、机场航运+1.76%、零售+1.70%、金属新材料+1.65%、半导体+1.59%。'
    '主力净流入半导体+19.0亿一家独大，零售+4.7亿、机场航运+4.4亿次之；净流出消费电子-2.3亿、其他电子-1.9亿、通信服务-1.9亿，量级都小。'
    '至10:00两市成交4288亿，较昨日同期4356亿基本持平，普涨是缩量推进、不是增量资金入场。\n\n'
    '② 板块推演：半导体涨幅与资金同向、单板块吸金近19亿，是日内最强主线，有延续基础；但创业板指较开盘回落近0.5个点，高位品种已在兑现，追高防冲高回落。'
    '旅游及酒店、环保设备涨幅居前却未进主力净流入前三，属情绪与题材驱动、缺资金承接，日内易冲高回落，不追。'
    '消费电子、通信服务涨逾1%却净流出，价涨钱走，是分化最明显的方向。'
    '机场航运、零售价涨且资金同步净流入，持续性相对可靠，但量级仅个位数亿元，需看盘中能否加量。'
    '银行、证券、保险垫底，金融权重没有接力，午后若指数走弱先看这一侧的拖累。'
)

# 2026-12-18：open_pick10 --top 5 出 5 只，10:04 gtimg 复核全部仍站上全天 VWAP（000721 西安饮食 10.43 元已封涨停、写明当日无法买入；
# 002576 通达动力 / 002599 盛通股份 仅略高于均价线，minuteWhy 已注明贴线边缘），无作废触发，未删。
PICKS = [
    {
        "code": "600641",
        "name": "先导基电",
        "sector": "半导体",
        "total": 76.6,
        "minuteWhy": "前半小时自开盘价算 +1.13%，均价 32.89 元、53% 时间站上、破线 2 次，同期量比 1.58；10:04 复核现价 33.56 元、当日 +5.27%，高于全天均价 32.99 元约 1.7%",
        "boardWhy": "半导体今日 +1.59%（10:04 快照），近3日涨幅居行业 TOP4，且主力净流入 19.0 亿元居全场第一，价资同向",
        "trigger": "守住全天均价 32.99 元并放量突破上午高点 34.00 元",
        "invalid": "跌破全天均价 32.99 元或当日低点 32.33 元"
    },
    {
        "code": "000721",
        "name": "西安饮食",
        "sector": "旅游及酒店",
        "total": 72.8,
        "minuteWhy": "前半小时自开盘价算 +15.89%，均价 10.06 元、90% 时间站上、破线 1 次，同期量比 1.27；10:04 复核现价 10.43 元、当日 +10.02% 已封涨停（买一挂单约 15.3 万手），当日无法买入",
        "boardWhy": "旅游及酒店今日 +2.85% 居 90 行业第一，板块领涨但主力资金未进净流入前三，属情绪驱动",
        "trigger": "已封涨停无买入窗口；若开板需守住全天均价 9.97 元并回封 10.43 元",
        "invalid": "跌破全天均价 9.97 元或当日低点 8.88 元"
    },
    {
        "code": "002576",
        "name": "通达动力",
        "sector": "电机",
        "total": 71.5,
        "minuteWhy": "前半小时自开盘价算 +0.64%，均价 14.15 元、63% 时间站上、破线 2 次，同期量比 0.39 明显缩量；10:04 复核现价 14.16 元、当日 +1.21%，仅高于全天均价 14.15 元约 0.05%，贴均价线边缘",
        "boardWhy": "电机今日 +0.53%（10:04 快照），涨幅居中，近3日涨幅居行业 TOP1",
        "trigger": "站稳全天均价 14.15 元并放量突破上午高点 14.29 元",
        "invalid": "跌破全天均价 14.15 元或当日低点 13.93 元"
    },
    {
        "code": "603091",
        "name": "众鑫股份",
        "sector": "家居用品",
        "total": 70.7,
        "minuteWhy": "前半小时自开盘价算 +1.59%，均价 46.24 元、83% 时间站上、破线 1 次，同期量比 1.15；10:04 复核现价 46.63 元、当日 +1.70%，高于全天均价 46.28 元约 0.8%",
        "boardWhy": "家居用品今日 +1.03%（10:04 快照），板块普涨但未进资金榜，个股靠自身量能站上均价",
        "trigger": "守住全天均价 46.28 元并突破上午高点 46.80 元",
        "invalid": "跌破全天均价 46.28 元或当日低点 45.50 元"
    },
    {
        "code": "002599",
        "name": "盛通股份",
        "sector": "包装印刷",
        "total": 70.2,
        "minuteWhy": "前半小时自开盘价算 +1.70%，均价 5.95 元、80% 时间站上、破线 1 次，同期量比 1.45；10:04 复核现价 5.95 元、当日 +1.71%，仅高于全天均价 5.95 元约 0.03%，贴均价线边缘",
        "boardWhy": "包装印刷今日 +0.95%（10:04 快照），板块普涨、未进资金榜",
        "trigger": "站稳全天均价 5.95 元并放量突破上午高点 6.03 元",
        "invalid": "跌破全天均价 5.95 元或当日低点 5.84 元"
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