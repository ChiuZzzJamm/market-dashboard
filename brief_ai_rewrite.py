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

# 2026-12-17：marketLine 统一到「至 10:00 累计」口径（腾讯 day/query 同源回算 4356 亿）。
MARKETLINE = (
    '上证指数+0.06%（开盘+0.15%），深证成指+0.58%（开盘+0.44%），创业板指+0.90%（开盘+0.67%），'
    '10:00 累计两市成交约 4356 亿'
)

SENTIMENT = (
    '分化偏强：上证+0.06%、深成+0.58%、创业板+0.90%，90行业50涨39跌、中位+0.04%。'
    '领涨消费电子+1.91%、通信设备+1.74%、软件开发+1.51%；领跌房地产-1.27%、光伏设备-1.19%。'
    '资金流向：软件开发+11.1亿、消费电子+7.6亿；净流出半导体-28.9亿、银行-17.5亿、光伏设备-9.5亿。'
    '至10:00两市4356亿，较昨日同期放量约9%。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数高开偏强，上证+0.06%（开+0.15%）、深成+0.58%（开+0.44%）、创业板+0.90%（开+0.67%）。'
    '90个行业50涨39跌、中位+0.04%，是结构性活跃而非普涨。'
    '领涨消费电子+1.91%、通信设备+1.74%、软件开发+1.51%、元件+1.35%、计算机设备+1.21%；领跌房地产-1.27%、光伏设备-1.19%。'
    '主力净流入软件开发+11.1亿、消费电子+7.6亿、元件+6.8亿、计算机设备+6.2亿；净流出半导体-28.9亿、银行-17.5亿、光伏设备-9.5亿。'
    '至10:00两市成交4356亿，较昨日同期3982亿放量约9%。\n\n'
    '② 板块推演：消费电子、通信设备、元件、计算机设备涨幅与资金同向，外盘半导体走强提供催化，日内有延续基础，'
    '但半小时已快速兑现阶段涨幅，10点后需防冲高回落，不追高。'
    '半导体涨0.82%却净流出近29亿，属价涨钱走、分歧最大的方向，日内波动会放大。软件开发资金流入居首但强度仍需盘中确认。'
    '银行、证券偏弱叠加房地产、光伏设备跌幅居前、资金同步流出，弱势格局未改，继续回避。'
)

# 2026-12-17：open_pick10 --top 5 出 5 只，10:07 gtimg 复核 000030 富奥股份 3.86 元跌破全天均价 3.874 元（作废条件触发）剔除，保留 4 只。
# 002432 九安医疗 62.60 元已封涨停，minuteWhy 写明当日无法买入。
PICKS = [
    {
        "code": "603418",
        "name": "友升股份",
        "sector": "汽车零部件",
        "total": 75.8,
        "minuteWhy": "前半小时自开盘价算 +2.90%，均价 43.80 元、73% 时间站上、破线 2 次，同期量比 1.12；10:07 复核现价 43.96 元、当日 +2.40%，仍高于全天均价 43.76 元约 0.5%",
        "boardWhy": "汽车零部件今日 +0.09%（10:05 快照），近3日涨幅居行业 TOP6，但主力净流出 4.97 亿；个股强于板块，靠自身资金驱动",
        "trigger": "守住全天均价 43.76 元并放量突破上午高点 44.18 元",
        "invalid": "跌破全天均价 43.76 元或当日低点 42.77 元"
    },
    {
        "code": "603025",
        "name": "大豪科技",
        "sector": "自动化设备",
        "total": 71.0,
        "minuteWhy": "前半小时自开盘价算 0.00%，均价 14.53 元、77% 时间站上、破线 3 次，同期量比 0.45 偏缩量；10:07 复核现价 14.77 元、当日 +1.65%，高于全天均价 14.56 元约 1.4%",
        "boardWhy": "自动化设备今日 -0.05%（10:05 快照），近3日涨幅居行业 TOP2，但今日主力净流出 7.55 亿，板块内部分化",
        "trigger": "站稳全天均价 14.56 元并放量突破上午高点 14.84 元",
        "invalid": "跌破全天均价 14.56 元或当日低点 14.36 元"
    },
    {
        "code": "603400",
        "name": "华之杰",
        "sector": "通用设备",
        "total": 69.3,
        "minuteWhy": "前半小时自开盘价算 +9.74%（开盘 34.61 元即当日低点），均价 36.86 元、77% 时间站上、破线 1 次，同期量比 2.89 明显放量；10:07 复核现价 37.50 元、当日 +5.07%，仍高于全天均价 36.69 元约 2.2%",
        "boardWhy": "通用设备今日 +0.18%（10:05 快照），板块微红但主力净流出 2.72 亿，个股放量拉升强于板块",
        "trigger": "守住全天均价 36.69 元并突破上午高点 38.88 元",
        "invalid": "跌破全天均价 36.69 元或当日低点 34.61 元"
    },
    {
        "code": "002432",
        "name": "九安医疗",
        "sector": "医疗器械",
        "total": 67.4,
        "minuteWhy": "前半小时自开盘价算 +9.57%，均价 60.76 元、63% 时间站上、破线 1 次，同期量比 1.05；10:07 复核现价 62.60 元、当日 +10.00% 已封涨停，当日无法买入",
        "boardWhy": "医疗器械今日 +0.64%（10:05 快照）且主力净流入 2.44 亿，价格与资金同向",
        "trigger": "已封涨停无买入窗口；若开板需守住全天均价 60.63 元并回封 62.60 元",
        "invalid": "跌破全天均价 60.63 元或当日低点 57.13 元"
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