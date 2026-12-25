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
# 2026-12-25：002987 京北方 10:06 复核 12.57 < 全天均价 12.76（跌破均价线，作废触发）剔除。
DROP_CODES = {"002987"}

MARKETLINE = (
    '上证指数+0.01%（开盘-0.16%），深证成指-0.35%（开盘-0.29%），创业板指-0.26%（开盘-0.54%），'
    '10:00 累计两市成交约 3852 亿'
)

SENTIMENT = (
    '权重护盘、个股普跌：上证+0.01%、深成-0.35%、创业板-0.26%；89个行业6红83绿、中位-1.29%。'
    '领涨保险+1.80%、小金属+1.09%、证券+1.08%，领跌影视院线-4.68%、消费电子-3.29%。'
    '主力净流入银行+20.3亿、证券+15.0亿，净流出通用设备-23.3亿、消费电子-22.1亿：资金退守大金融。'
    '至10:00两市成交3852亿，较昨日同期3630亿放量约6%。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数低开，上证+0.01%（开-0.16%）回到平盘，深成-0.35%（开-0.29%）、创业板-0.26%（开-0.54%）仍在低位，89个行业6涨83跌、中位-1.29%，属权重护盘、个股普跌的格局。'
    '领涨为大金融与资源：保险+1.80%、小金属+1.09%、证券+1.08%、银行+0.70%，多元金融+0.28%、金属新材料+0.12%；'
    '领跌影视院线-4.68%、消费电子-3.29%、厨卫电器-2.87%、电机-2.77%、小家电-2.70%、文化传媒-2.66%。'
    '主力净流入银行+20.3亿、证券+15.0亿、保险+7.1亿、军工电子+2.9亿、公路铁路运输+1.6亿；'
    '净流出通用设备-23.3亿、汽车零部件-23.1亿、消费电子-22.1亿、文化传媒-17.3亿、半导体-14.0亿。'
    '至10:00两市成交3852亿，较昨日同期3630亿放量约6%。\n\n'
    '② 板块推演：保险、证券、银行是盘面唯一价格与资金同步向好的方向，护盘属性强，日内有承接，但弹性有限、不宜追高。'
    '小金属价涨但资金净流出8.5亿，与金属新材料同属价资背离，追涨需防冲高回落。'
    '军工电子、公路铁路运输虽有资金小幅流入，涨幅仍为负，持续性待观察。'
    '昨日强势的通用设备、汽车零部件、消费电子今日同时出现在跌幅与净流出前列，属资金撤离，日内反抽以修复对待、继续回避；'
    '影视院线、文化传媒连续领跌且资金流出，短线不接。'
    '半导体资金流出收窄、软件开发资金净流入但价格未涨，均只作观察。'
    '整体看，放量6%却有83个行业下跌，是权重护盘下的普跌，不是普涨启动，除大金融外没有第二个价资同向方向，活跃度有限。'
)

# 2026-12-25：open_pick10 --top 5 出 5 只（全为断板·确认池），10:06 gtimg 复核：
# 002987 京北方 12.57 < 全天均价 12.76（跌破均价线）剔除；其余 4 只站上全天 VWAP。
# 600868 梅雁吉祥 2.63 封涨停（买一约60.8万手）、002439 启明星辰 17.41 封涨停（买一约34.7万手）、
# 002248 华东数控 10.44 > 均价 10.32、002530 金财互联 7.49 > 均价 7.46（贴线）。
PICKS = [
    {
        "code": "600868",
        "name": "梅雁吉祥",
        "sector": "电力",
        "total": 80.9,
        "minuteWhy": "前半小时高开 +8.79%（2.60 元）后迅速封涨停 2.63 元，最低 2.59 元，自开盘价算 +1.15%、均价 2.63 元、100% 时间站上、破线 0 次，同期量比 2.63；10:06 复核现价 2.63 元、当日 +10.04%，买一 2.63 元封单约 60.8 万手，已封板、当日无法买入",
        "boardWhy": "电力今日 -0.62%（89行业第18位），居行业中上游，但板块主力净流出约5.3亿、板块面偏弱；所属断板·确认池，本股为电力行业领涨股（+10.04%）",
        "trigger": "已封涨停无盘中买入窗口；若开板需重新回封 2.63 元并守住全天均价 2.63 元",
        "invalid": "跌破涨停价 2.63 元（炸板）即作废"
    },
    {
        "code": "002248",
        "name": "华东数控",
        "sector": "通用设备",
        "total": 78.9,
        "minuteWhy": "前半小时高开 +0.20%（10.12 元）后震荡走高，最低 10.01 元、最高 10.50 元，自开盘价算 +3.06%、均价 10.31 元、80% 时间站上、破线 1 次，同期量比 1.17；10:06 复核现价 10.44 元、当日 +3.37%，仍站上全天均价 10.32 元，未封板、可交易",
        "boardWhy": "通用设备今日 -1.69%（89行业第56位），居跌幅前列且主力净流出约23.3亿、价跌钱走，板块面弱；近3日热度TOP4；所属断板·确认池",
        "trigger": "守住全天均价 10.32 元并放量突破前半小时高点 10.50 元（量比维持 1.2 以上）",
        "invalid": "跌破全天均价 10.32 元或当日低点 10.01 元"
    },
    {
        "code": "002530",
        "name": "金财互联",
        "sector": "通用设备",
        "total": 77.6,
        "minuteWhy": "前半小时微幅高开 +0.13%（7.42 元）后窄幅震荡，最低 7.28 元、最高 7.60 元，自开盘价算 +0.81%、均价 7.45 元、77% 时间站上、破线 1 次，同期量比 1.08；10:06 复核现价 7.49 元、当日 +1.08%，仍站上全天均价 7.46 元（贴线约 0.4%），未封板、可交易",
        "boardWhy": "通用设备今日 -1.69%（89行业第56位），居跌幅前列且主力净流出约23.3亿、价跌钱走，板块面弱；近3日热度TOP4；所属断板·确认池",
        "trigger": "守住全天均价 7.46 元并放量突破前半小时高点 7.60 元",
        "invalid": "跌破全天均价 7.46 元或当日低点 7.28 元"
    },
    {
        "code": "002439",
        "name": "启明星辰",
        "sector": "软件开发",
        "total": 75.1,
        "minuteWhy": "前半小时低开 -0.82%（15.70 元）后放量拉升封涨停 17.41 元，最低 15.58 元，自开盘价算 +10.89%、均价 16.99 元、57% 时间站上、破线 2 次（前段反复破线），同期量比 2.94；10:06 复核现价 17.41 元、当日 +9.98%，买一 17.41 元封单约 34.7 万手，已封板、当日无法买入",
        "boardWhy": "软件开发今日 -0.20%（89行业第11位），为少数资金净流入板块（约+1.5亿），但价格未翻红、价跌钱进；近3日热度TOP5；所属断板·确认池",
        "trigger": "已封涨停无盘中买入窗口；若开板需重新回封 17.41 元并守住全天均价 16.97 元",
        "invalid": "跌破涨停价 17.41 元（炸板）即作废"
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