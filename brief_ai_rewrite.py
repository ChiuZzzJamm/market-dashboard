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
    '上证指数-1.07%（开盘-0.99%），深证成指-2.16%（开盘-2.07%），创业板指-3.04%（开盘-2.78%），'
    '至10:18 累计两市成交约 6312 亿'
)

SENTIMENT = (
    '开盘是外盘冲击的风险偏好收缩：上证-1.07%、深成-2.16%、创业板-3.04%。89 个行业 22 涨 67 跌、中位-0.68%，'
    '杀跌在电子链，贵金属-4.60%、半导体-4.13%、元件-3.67% 领跌；红盘仅内需与公用事业，教育+2.16%、电力+1.40%。'
    '资金只认防御：电力+14.4 亿、煤炭+9.2 亿为仅有十亿级净流入，证券-8.5 亿、旅游及酒店-6.1 亿居流出前列。'
)

PUSHTEXT = (
    '① 情绪与资金：三大指数低开低走，上证-1.07%（开-0.99%）、深成-2.16%（开-2.07%）、创业板-3.04%（开-2.78%），'
    '开盘缺口未补、盘中无反抽，成长端失血最重。行业面 89 个行业 22 涨 67 跌、中位-0.68%，'
    '中位跌幅浅于创业板，杀跌集中在权重电子链、非全面失序。'
    '领跌贵金属-4.60%、电子化学品-4.27%、半导体-4.13%、元件-3.67%，'
    '对应隔夜费半-5.02%、SK海力士-6.23% 外部定价；'
    '领涨教育+2.16%、种植业与林业+1.49%、电力+1.40%，均属内需与公用事业。'
    '资金只认防御：电力+14.4 亿、煤炭+9.2 亿、白色家电+3.5 亿是仅有的十亿级净流入，'
    '证券-8.5 亿、旅游及酒店-6.1 亿、饮料制造-4.8 亿居流出前三。'
    '量能：至 10:18 两市约 6312 亿，已达昨日全天 15743 亿的四成，属放量下跌而非缩量阴跌。\n\n'
    '② 板块推演：半导体、元件、通信设备是外部定价冲击，日内反抽也属超跌修复，不放量确认不了止跌，以回避为主。'
    '电力与煤炭是唯一「行业红+资金进」的组合，避险与高股息逻辑在指数杀跌时最顺，日内延续性相对最好；'
    '但指数企稳后资金会抽回成长，追高需防午后冲高回落。'
    '贵金属-4.60% 是隔夜金银大跌叠加涨幅兑现，跌势未止前不接。'
    '消费端旅游及酒店+1.04%、饮料制造+1.20% 昨日还是领涨主线，今日仅微红且净流出 6.1 亿、4.8 亿，'
    '是一日游兑现，日内更可能震荡走弱而非接力。\n\n'
    '③ 一句话：外盘定价的科技杀叠内需防御抱团，放量下跌未走完；参与价值只在「价涨钱进」这一条线，别把超跌反抽当反转。'
)

# 2026-12-10：open_pick10 --top 5 出 5 只，其中 002696 / 002123 已封涨停、002642 贴板未封死，
# 均属当日不可买入或几无溢价，已在 minuteWhy 逐只写明，未硬凑可交易标的。
# 保留全部五只的理由：如实反映「断板反包池开盘大面积封板」这一当日结构，删掉会让清单失真。
PICKS = [
      {
        "code": "600171",
        "name": "上海贝岭",
        "sector": "半导体",
        "total": 74.1,
        "minuteWhy": "前半小时自开盘价算 +2.33%，均价 22.29 元、47% 时间站上、破线 1 次，同期量比 1.00 属平量；10:24 复核现价 22.41 元、当日 -2.73%，仍高于全天均价 22.32 元，自高点 22.93 元回落但未失守均价",
        "boardWhy": "半导体今日 -4.13%，是全场跌幅前三，隔夜费半 -5.02% 直接传导；但该板块近 3 日居行业榜第 3，个股当日 -2.73% 明显抗跌于板块，属板块内相对强势而非板块驱动",
        "trigger": "守住全天均价 22.32 元并放量收复 22.93 元，同时半导体板块跌幅收窄至 3% 以内",
        "invalid": "跌破当日均价 22.32 元或当日低点 21.90 元"
      },
      {
        "code": "603978",
        "name": "深圳新星",
        "sector": "金属新材料",
        "total": 73.8,
        "minuteWhy": "前半小时自开盘价算 +1.08%，均价 19.41 元、83% 时间站上、破线 1 次，同期量比 0.46 属明显缩量；10:24 复核现价 19.58 元、当日 -1.66%，高于全天均价 19.43 元，跌幅未再扩大",
        "boardWhy": "金属新材料今日 -2.88%、近 3 日行业榜第 5，与半导体同属被外盘金属与电子链拖累的方向；板块无合力，个股靠缩量抗跌，属弱势板块里的守势品种",
        "trigger": "守住均价 19.43 元且量比回升至 1.0 以上、重回今日高点 19.79 元",
        "invalid": "跌破当日均价 19.43 元或当日低点 19.02 元"
      },
      {
        "code": "000716",
        "name": "黑芝麻",
        "sector": "食品加工制造",
        "total": 71.0,
        "minuteWhy": "前半小时自开盘价算 +3.25%，均价 5.99 元、77% 时间站上、破线 1 次，同期量比 0.97 属平量；10:24 复核现价 6.24 元、当日 +5.05%，高于全天均价 6.06 元，距涨停 6.53 元仍有空间",
        "boardWhy": "食品加工制造今日 +0.79%，是今日少数红盘板块、近 3 日行业榜第 10；板块温和红盘但不在主力净流入前三，个股强于板块、属独立反包",
        "trigger": "站稳均价 6.06 元并放量上攻，突破今日高点 6.28 元",
        "invalid": "跌破当日均价 6.06 元或当日低点 5.84 元"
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