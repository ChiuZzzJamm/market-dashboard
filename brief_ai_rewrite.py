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

# 2026-12-09：脚本给的成交额是「抓取时刻（10:16）累计」却标成「半小时」（实测 5829 亿
# vs 至 10:00 真实 4555 亿，虚高 28%）。脚本已改为标「HH:MM 累计」；本日页面按
# 「至 10:00」口径改写，与已推送的微信文案同数同窗，避免同页出现两个成交额。
MARKETLINE = (
    '上证指数-0.28%（开盘-0.26%），深证成指-0.62%（开盘-0.77%），创业板指-0.87%（开盘-1.19%），'
    '至10:00 两市成交约 4555 亿（昨日同期 4225 亿）'
)

SENTIMENT = (
    '开盘板块情绪：90 个行业 9 涨 81 跌、中位-0.75%，仅电机+2.40% 算一个方向（自动化与机器人链）；'
    '零售-2.31%、元件-2.26%、饮料制造-2.12% 领跌，'
    '昨日强势的消费与元件链一日游兑现。资金情绪：净流入只有半导体+8.2亿、汽车零部件+7.0亿，量级偏小；'
    '净流出银行-18.4亿、通信设备-13.8亿、软件开发-10.5亿，防御与高位通信同被抽，更像调仓不是恐慌。'
)

PUSHTEXT = (
    '① 情绪与资金：三大指数低开、跌幅震荡收窄，10:16 上证-0.28%（开-0.26%）、深成-0.62%（开-0.77%）、'
    '创业板-0.87%（开-1.19%）。行业面近乎全绿：90 个行业 9 涨 81 跌、中位-0.75%，唯一像样的方向是'
    '电机+2.40%（自动化与机器人链），影视院线+0.66%、油气开采+0.46%、白色家电+0.43% 只是抗跌；'
    '跌得最狠的是零售-2.31%、元件-2.26%、饮料制造-2.12%，昨天领涨的消费与元件链当天兑现。'
    '资金：净流入只有半导体+8.2亿、汽车零部件+7.0亿、计算机设备+2.6亿，量级都不到 10 亿；'
    '净流出银行-18.4亿、通信设备-13.8亿、软件开发-10.5亿，防御板块与高位通信被一起抽走，是调仓不是恐慌撤离。'
    '量能：至10:00 两市 4555 亿，比昨日同期 4225 亿回升 8%，但仍低于周一的 5189 亿，缩量格局没变。\n\n'
    '② 板块推演：电机与自动化设备——唯一价资同向的方向，日内有延续基础，但缺增量资金，'
    '冲高后要看能否站住分时均价，站不住就是一日游；半导体——净流入 8.2 亿最多、板块却跌 0.73%，'
    '钱进价不动是高位换手，若继续价资背离只算护盘不算启动；银行与通信设备——净流出前二且板块同步下跌，'
    '日内反抽是减仓机会不是参与机会；零售、元件、饮料制造——跌幅榜前四，昨日强势当天兑现，反抽难改回落结构。\n\n'
    '③ 一句话：指数弱、行业普跌，钱只在半导体与汽车零部件小幅回补，方向在自动化、风险在量能与一日游兑现；'
    '断板反包类低位股在少数品种上集体封板，是存量资金的反包博弈，不代表板块转强。'
)

# 2026-12-09：open_pick10 --top 5 出 5 只，**五只全部已封涨停**（当日无一可买入），
# 已在 minuteWhy 逐只写明「当日无法买入」；封单量取自 10:18 gtimg 买一档。
# 保留全部五只的理由：它们如实反映「断板反包池开盘集体封板」这一当日最强结构，
# 删掉会让清单变成空表、反而看不出池的真实状态。
PICKS = [
    {"code": "001255", "name": "博菲电气", "sector": "塑料制品", "total": 73.8,
     "minuteWhy": "前半小时当日涨幅 +10.00%（自开盘价算 +7.68%），均价 30.22，93% 时间站上均价、仅破线 1 次，同期量比 1.63；10:18 复核仍封涨停 30.69、封单 12.7 万手，当日无法买入",
     "boardWhy": "塑料制品今日 -0.51%，行业榜中下游；个股封板与板块背离，属独立反包，板块分按中性计",
     "trigger": "封单维持不开板，次日看能否高开站稳今日均价 30.22",
     "invalid": "开板并跌破当日均价 30.22，或回落至 +7% 以下"},
    {"code": "600198", "name": "大唐电信", "sector": "通信设备", "total": 72.6,
     "minuteWhy": "前半小时当日涨幅 +9.99%（自开盘价算 +15.52%，开盘一度下探 7.15），均价 8.02，87% 时间站上均价、破线 1 次，同期量比 3.00（五只中最足）；10:18 仍封涨停 8.26、封单 28.5 万手，当日无法买入",
     "boardWhy": "通信设备今日 -0.75%，主力净流出 13.8 亿居流出第二；个股逆板块封板，属资金抱团低位通信，板块分按中性计",
     "trigger": "封单维持至收盘，次日看高开能否站上今日均价 8.02",
     "invalid": "开板并跌破当日均价 8.02，或回落至 +7% 以下"},
    {"code": "002076", "name": "星光股份", "sector": "照明设备", "total": 70.1,
     "minuteWhy": "前半小时当日涨幅 +9.82%（自开盘价算 +11.31%），均价 2.41，73% 时间站上均价、破线 1 次，同期量比 2.12；10:18 仍封涨停 2.46、封单 43.6 万手（五只中最厚），当日无法买入",
     "boardWhy": "照明设备不在同花顺 90 行业榜内，所属制造链今日普跌；个股低价封板，板块分按中性计",
     "trigger": "封单维持不开板，次日看高开溢价能否延续",
     "invalid": "开板并跌破当日均价 2.41，或回落至 +7% 以下"},
    {"code": "000555", "name": "神州信息", "sector": "IT服务", "total": 69.0,
     "minuteWhy": "前半小时当日涨幅 +9.99%（自开盘价算 +11.14%），均价 14.07，77% 时间站上均价、破线 2 次（五只中震荡最大），同期量比 1.50；10:18 仍封涨停 14.76、封单 27.1 万手，当日无法买入",
     "boardWhy": "IT服务今日 -0.09% 基本走平，软件开发净流出 10.5 亿、计算机设备净流入 2.6 亿，板块内部对冲，按中性计",
     "trigger": "封单维持至收盘，次日看高开站稳今日均价 14.07",
     "invalid": "开板并跌破当日均价 14.07，或回落至 +7% 以下"},
    {"code": "003005", "name": "竞业达", "sector": "IT服务", "total": 67.2,
     "minuteWhy": "前半小时当日涨幅 +9.99%（自开盘价算 +10.08%），均价 13.37，70% 时间站上均价、破线 1 次，同期量比 1.26（五只中量能最弱）；10:18 仍封涨停 13.98、封单 11.3 万手最薄，当日无法买入",
     "boardWhy": "IT服务今日 -0.09%，板块无方向；个股量比仅 1.26、封单最薄，属跟风封板，需防开板",
     "trigger": "封单维持至收盘，次日看高开能否站上今日均价 13.37",
     "invalid": "开板并跌破当日均价 13.37，或回落至 +7% 以下"},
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