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

# 2026-12-15：脚本 MARKETLINE 即「至 10:00 累计」口径，原样沿用（同一时刻、同一源）。
MARKETLINE = (
    '上证指数-0.31%（开盘-0.47%），深证成指-0.94%（开盘-0.54%），创业板指-1.31%（开盘-0.64%），'
    '10:00 累计两市成交约 4310 亿'
)

SENTIMENT = (
    '缩量普跌：上证-0.31%、深成-0.94%、创业板-1.31%，90 个行业仅 6 个红盘、中位-1.23%，'
    '领跌元件-2.74%、通信设备-2.68%、IT服务-2.68% 的科技成长链。'
    '资金退守防御：煤炭开采加工+4.4亿、银行+4.3亿、白酒+3.9亿净流入前三，'
    '零售-6.0亿、电力-4.4亿、电池-3.9亿流出；至 10:00 两市约 4310 亿，较昨日同期 5419 亿缩量两成。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数低开，上证-0.31%（开-0.47%）、深成-0.94%（开-0.54%）、创业板-1.31%（开-0.64%），'
    '开盘未见回补，成长端最弱。90 个行业仅 6 个上涨、83 个下跌，中位-1.23%，'
    '红盘仅燃气+1.46%、煤炭开采加工+1.40%、汽车整车+1.14%、电机+0.50%、公路铁路运输+0.33%、电池+0.27%；'
    '领跌元件-2.74%、通信设备-2.68%、IT服务-2.68%、影视院线-2.67%、游戏-2.55%、软件开发-2.39%。'
    '资金只认防御：煤炭开采加工+4.4亿、银行+4.3亿、白酒+3.9亿为净流入前三，'
    '零售-6.0亿、电力-4.4亿、电池-3.9亿居流出前列。'
    '量能至 10:00 两市约 4310 亿，较昨日同期 5419 亿缩量约两成，属买盘缺席的缩量阴跌，而非放量恐慌。\n\n'
    '② 板块推演：煤炭开采加工+1.40% 且净流入 4.4 亿，是红盘板块中唯一现身净流入前三的方向，'
    '叠加燃气、公路铁路运输同属红利防御，指数走弱时相对抗跌；'
    '但涨幅不到 1.5%、资金量级仅 4 亿出头，属抱团避险而非增量进攻，追高需防午后冲高回落。'
    '元件、通信设备、IT服务、软件开发同属科技成长链集体领跌且无资金承接，日内反抽只当超跌修复、不做反转，继续回避。'
    '银行近乎平盘却净流入 4.3 亿，是护盘属性而非弹性来源，指数企稳前只承担避风港角色。'
    '汽车整车+1.14% 红盘但资金未进前列，属孤立上涨，看能否向零部件扩散，未扩散前不追。'
)

# 2026-12-15：open_pick10 --top 5 出 5 只，10:02 gtimg 复核全部仍站上全天 VWAP，无作废条件触发，保留 5 只。
# 000888 峨眉山Ａ 10:02 现价 16.54 = 涨停价，已封板，minuteWhy 写明当日无法买入（未硬凑可交易标的）。
PICKS = [
    {
        "code": "000888",
        "name": "峨眉山A",
        "sector": "旅游及酒店",
        "total": 80.6,
        "minuteWhy": "前半小时自开盘价算 +3.27%，均价 16.31 元、70% 时间站上、破线 3 次，同期量比 1.57 属明显放量；10:02 复核现价 16.54 元、当日 +9.97% 已封涨停（涨停价 16.54 元），当日无法买入",
        "boardWhy": "旅游及酒店今日 -2.05%，板块随大盘走弱，但该板块近 3 日居行业榜第 1；个股涨停属板块退潮中的独立强势，靠的是前期龙头惯性而非今日板块合力",
        "trigger": "已封涨停无买入窗口；若开板，需守住全天均价 16.35 元并回封 16.54 元",
        "invalid": "跌破当日均价 16.35 元或当日低点 15.90 元"
    },
    {
        "code": "605338",
        "name": "巴比食品",
        "sector": "食品加工制造",
        "total": 66.9,
        "minuteWhy": "前半小时自开盘价算 +2.46%，均价 23.74 元、仅 50% 时间站上、破线 1 次，同期量比 0.68 属缩量；10:02 复核现价 24.27 元、当日 +1.97%，高于全天均价 23.78 元约 2%",
        "boardWhy": "食品加工制造今日 -1.02%，板块整体跟跌；该板块近 3 日居行业榜第 5，个股在板块走弱中保持红盘属相对强势，但板块内无资金合力",
        "trigger": "站稳全天均价 23.78 元并放量突破今日高点 24.43 元",
        "invalid": "跌破当日均价 23.78 元或当日低点 23.35 元"
    },
    {
        "code": "000759",
        "name": "中百集团",
        "sector": "零售",
        "total": 65.9,
        "minuteWhy": "前半小时自开盘价算 +4.89%，均价 5.97 元、83% 时间站上、破线 2 次，同期量比 1.44 属放量；10:02 复核现价 6.00 元、当日 +7.33%，仅高于全天均价 5.97 元约 0.5%，盘中曾触涨停 6.15 元未封住",
        "boardWhy": "零售今日 -0.13%，是普跌中接近平盘的抗跌板块；但零售居主力净流出第一 -6.0 亿，属价稳钱走，个股放量走强是独立行情而非板块驱动",
        "trigger": "守住全天均价 5.97 元并放量回封 6.15 元",
        "invalid": "跌破当日均价 5.97 元或当日低点 5.69 元"
    },
    {
        "code": "603027",
        "name": "千禾味业",
        "sector": "食品加工制造",
        "total": 65.1,
        "minuteWhy": "前半小时自开盘价算 +0.77%，均价 7.75 元、53% 时间站上、破线 2 次，同期量比 0.50 属明显缩量；10:02 复核现价 7.82 元、当日 +0.90%，略高于全天均价 7.75 元，上攻动能不足",
        "boardWhy": "食品加工制造今日 -1.02%、近 3 日行业榜第 5；板块无资金合力，个股缩量微红属守势，弱于板块内放量品种",
        "trigger": "放量站上今日高点 7.84 元，量比回升至 1.0 以上",
        "invalid": "跌破当日均价 7.75 元或当日低点 7.65 元"
    },
    {
        "code": "002372",
        "name": "伟星新材",
        "sector": "建筑材料",
        "total": 64.5,
        "minuteWhy": "前半小时自开盘价算 +3.27%，均价 9.06 元、仅 47% 时间站上、破线 1 次，同期量比 1.54 属放量；10:02 复核现价 9.18 元、当日 +2.91%，创当日新高并高于全天均价 9.07 元",
        "boardWhy": "建筑材料今日 -1.40%，板块随大盘走弱且无资金流入；个股放量创当日新高属逆板块的独立强势，缺少板块背书",
        "trigger": "站稳全天均价 9.07 元并放量突破今日高点 9.18 元",
        "invalid": "跌破当日均价 9.07 元或当日低点 8.81 元"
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