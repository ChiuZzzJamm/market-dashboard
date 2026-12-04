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
    '高开回落但全线仍红：上证+0.17%、深成+0.45%、创业板+0.63%，半小时两市 7335 亿，'
    '较昨日同期放量约 5%。板块缩圈——90 个行业 29 涨 61 跌、中位-0.28%，指数红、个股绿。'
    '白酒+3.59% 领涨、半导体+2.09% 紧随，化工链由昨日领涨翻到跌幅榜前四，一日游兑现。'
    '资金只认半导体：净流入 43.5 亿居首，元件、IT服务各 13 亿；流出 5~6 亿级，高低切换。'
)

PUSHTEXT = (
    '① 情绪与资金：三大指数高开回落但仍全线收红，上证+0.17%（开+0.59%）、'
    '深成+0.45%（开+0.50%）、创业板+0.63%（开+0.79%）。至 10:19 两市成交 7335 亿，'
    '较昨日同期 6998 亿放大约 5%。但广度很差：90 个行业 29 涨 61 跌、中位-0.28%，'
    '指数红而个股绿是今天的底色。领涨白酒+3.59%、半导体+2.09%、黑色家电+1.66%、'
    '通信设备+1.05%；垫底化学原料-2.38%、化学制品-2.09%、农化制品-2.09%、电子化学品-1.96%。'
    '主力净流入半导体+43.5 亿、元件+13.6 亿、IT服务+12.6 亿；'
    '净流出光学光电子-6.0 亿、软件开发-5.5 亿，量级都很小，是高低切换不是撤退。\n\n'
    '② 板块推演：白酒昨日还在跌幅榜、今日直接领涨 3.59%，属超跌修复加防御资金回流，'
    '但资金榜前三没有它，无量反弹能维持红盘、上冲容易在午前遇阻，防冲高回落。'
    '半导体是唯一价资同向的方向：涨 2.09%、净流入 43.5 亿全场第一，昨日还是净流出 11 亿，'
    '资金回补明确，日内延续概率最高，观察点是涨幅能否守住 2%，跌破说明回补只有一日。'
    '化工链昨日领涨 3% 到 4.5%、今日包揽跌幅榜前四，是一日游最典型的兑现形态，'
    '日内继续回避、反抽不接。通信设备+1.05% 是昨日 17 亿埋伏在兑现；'
    'IT服务净流入 12.6 亿却只 -0.07%，钱进价不动，同属科技强弱相反，都要等一次放量确认。\n\n'
    '③ 一句话：高开回落、指数红而个股弱，资金只在半导体一条线上做加法；'
    '今天看半导体能否守住 2%，守不住就是缩圈继续，不宜追高。'
)

# 2026-12-04：open_pick10 --top 5 出 5 只，其中 600367 红星发展、600330 天通股份
# 盘中已跌破自身均价线（＝各自写明的作废条件），且分属当日跌幅榜前四的化工链，
# 按「作废条件触发即不列」剔除，剩 3 只（前两只已封板、当日不可买入，已写进 minuteWhy）。
PICKS = [
    {"code": "600410", "name": "华胜天成", "sector": "IT服务", "total": 76.2,
     "minuteWhy": "现价 27.50 一字封板（+10.00%），均价 27.01，前 30 分钟 73% 时间站上均价、破线 4 次，前半小时已 +7.25%，量比 1.65；已涨停，当日无法买入",
     "boardWhy": "IT服务今日 -0.07%、主力净流入 12.6 亿列全场第三，近 3 日热门板块第 7 位——钱在进、价没动",
     "trigger": "封单稳住不开板，次日看高开溢价能否延续",
     "invalid": "开板并跌破均价 27.01，或回落至 +7% 以下"},
    {"code": "002086", "name": "东方海洋", "sector": "农产品加工", "total": 73.4,
     "minuteWhy": "现价 4.91 封板（+10.09%），均价 4.84，87% 时间站上均价、仅破线 1 次，前半小时 +7.25%，量比 1.08（平量拉板）；当日无法买入",
     "boardWhy": "农产品加工 +0.47%，未进近 3 日热点前 10（热度分按中性 55 计），个股显著强于板块，属独立走强",
     "trigger": "封单维持至收盘且次日不低开破 4.84",
     "invalid": "开板跌破均价 4.84 或当日低点 4.55"},
    {"code": "603303", "name": "得邦照明", "sector": "照明设备", "total": 73.2,
     "minuteWhy": "现价 25.32 高于均价 24.81（+5.99%），73% 时间站上均价、破线 1 次，前半小时 +2.83%，量比 1.58（明显放量）",
     "boardWhy": "照明设备不在同花顺 90 个行业榜内，板块涨幅未取到、按中性 55 计，无板块共振，属个股行情",
     "trigger": "站稳均价 24.81 且量比维持 1.5 以上",
     "invalid": "跌破均价 24.81 或当日低点 24.20"},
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