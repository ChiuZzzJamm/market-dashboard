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
# 2026-12-29：5 只 10:06 gtimg 复核全部站上全天均价线（4 只已封板、1 只可交易），无作废触发，DROP_CODES 置空。
DROP_CODES = set()

MARKETLINE = (
    '上证指数-0.09%（开盘+0.02%），深证成指-0.07%（开盘+0.15%），创业板指-0.04%（开盘+0.30%），'
    '10:01 累计两市成交约 3472 亿'
)

SENTIMENT = (
    '指数微跌、结构分化：上证-0.09%、深成-0.07%、创业板-0.04%，90个行业19涨71跌、中位-0.69%。'
    '领涨计算机设备+1.49%、软件开发+1.46%、通信设备+1.02%，领跌电池-3.85%、光伏设备-2.21%。'
    '主力净流入通信设备+13.4亿、银行+12.7亿、IT服务+10.8亿，净流出电池-28.5亿、电力-11.2亿；'
    '至10:00两市3383亿，较昨日同期缩量约9%。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数微幅低开后窄幅震荡，上证-0.09%（开+0.02%）、深成-0.07%（开+0.15%）、'
    '创业板-0.04%（开+0.30%）；个股明显弱于指数，90个行业仅19涨71跌、中位-0.69%。'
    '领涨计算机设备+1.49%、软件开发+1.46%、旅游及酒店+1.44%、通信设备+1.02%、IT服务+1.01%，元件+0.84%；'
    '领跌电池-3.85%、光伏设备-2.21%、机场航运-2.04%、房地产-2.00%、小金属-1.77%。'
    '主力净流入通信设备+13.4亿、银行+12.7亿、IT服务+10.8亿、计算机设备+9.5亿、元件+8.0亿，'
    '净流出电池-28.5亿、电力-11.2亿、光伏设备-8.9亿、小金属-8.3亿。'
    '至10:00两市成交3383亿，较昨日同期3734亿缩量约9%。\n\n'
    '② 板块推演：计算机设备、软件开发与通信设备三个板块价资同向，涨幅居前且合计净流入超27亿，'
    '是缩量弱势中唯一成建制的主线，日内有延续基础，但量能不足8%，冲高后需防回落。'
    '银行涨0.27%获12.7亿净流入，属防守型吸金，托指数不驱动进攻；旅游及酒店涨价但资金净流出2.8亿，价涨钱走不宜追。'
    '电池-3.85%且净流出28.5亿居首，光伏设备、电力同为流出方向，资金撤离明确，日内反抽以修复看待、继续回避。'
)

# 2026-12-29：open_pick10 --top 5 出 5 只，10:06 gtimg 复核全部站上全天 VWAP、无作废触发，未删。
# 4 只已封涨停：003029 吉大正元 25.96（封单约6.2万手）、002439 启明星辰 19.36（44.3万手）、
# 002583 海能达 9.94（77.7万手）、002912 中新赛克 25.85 一字板（12.8万手）；
# 003004 声迅股份 39.80 > 全天均价 39.30，未封板、可交易。
# 全部主板、无 ST、黑名单无命中。
PICKS = [
    {
        "code": "003029",
        "name": "吉大正元",
        "sector": "软件开发",
        "total": 76.9,
        "minuteWhy": "前半小时低开-4.66%（22.50元）后单边拉升，最低 22.40 元，自开盘价算 +15.38%、均价 25.39 元、70% 时间站上、破线 1 次，同期量比 1.74；10:06 复核现价 25.96 元、当日 +10.00%，买一 25.96 元封单约 6.2 万手，已封板、当日无法买入",
        "boardWhy": "软件开发今日 +1.46%（90个行业第2位），主力净流入约4.3亿，价资双正向；所属断板·观察池",
        "trigger": "已封涨停无盘中买入窗口；若开板需重新回封 25.96 元并守住全天均价 25.30 元",
        "invalid": "跌破涨停价 25.96 元（炸板）即作废"
    },
    {
        "code": "002439",
        "name": "启明星辰",
        "sector": "软件开发",
        "total": 73.9,
        "minuteWhy": "前半小时低开-1.93%（17.26元）后直线拉升，最低 17.26 元，自开盘价算 +12.17%、均价 18.97 元、93% 时间站上、破线 1 次，同期量比 0.56；10:06 复核现价 19.36 元、当日 +10.00%，买一 19.36 元封单约 44.3 万手，已封板、当日无法买入",
        "boardWhy": "软件开发今日 +1.46%（90个行业第2位），行业主力净流入约4.3亿，价资同向；断板反包·观察池标的",
        "trigger": "已封涨停无盘中买入窗口；若开板需重新回封 19.36 元并守住全天均价 18.67 元",
        "invalid": "跌破涨停价 19.36 元（炸板）即作废"
    },
    {
        "code": "002583",
        "name": "海能达",
        "sector": "通信设备",
        "total": 73.7,
        "minuteWhy": "前半小时高开+6.42%（9.62元）后继续拉升封板，最低 9.62 元，自开盘价算 +3.33%、均价 9.94 元、100% 时间站上、破线 0 次，同期量比 0.47；10:06 复核现价 9.94 元、当日 +9.96%，买一 9.94 元封单约 77.7 万手，已封板、当日无法买入",
        "boardWhy": "通信设备今日 +1.02%（90个行业第4位），主力净流入约13.4亿居首，价资双正向；所属断板·观察池",
        "trigger": "已封涨停无盘中买入窗口；若开板需重新回封 9.94 元并守住全天均价 9.84 元",
        "invalid": "跌破涨停价 9.94 元（炸板）即作废"
    },
    {
        "code": "002912",
        "name": "中新赛克",
        "sector": "计算机设备",
        "total": 73.7,
        "minuteWhy": "前半小时一字涨停开盘 25.85 元（+10.00%）封死，最低 25.85 元，自开盘价算 0.00%、均价 25.85 元、100% 时间站上、破线 0 次，同期量比 0.26；10:06 复核现价 25.85 元、当日 +10.00%，买一 25.85 元封单约 12.8 万手，已封板、当日无法买入",
        "boardWhy": "计算机设备今日 +1.49%（90个行业第1位），主力净流入约9.5亿，价资双正向；所属断板·观察池",
        "trigger": "一字板无盘中买入窗口；若开板需重新回封 25.85 元并守住全天均价 25.85 元",
        "invalid": "跌破涨停价 25.85 元（炸板）即作废"
    },
    {
        "code": "003004",
        "name": "声迅股份",
        "sector": "计算机设备",
        "total": 69.0,
        "minuteWhy": "前半小时低开-0.86%（37.00元）后放量拉升，最高 40.50 元回落，最低 37.00 元，自开盘价算 +7.65%、均价 39.24 元、73% 时间站上、破线 1 次，同期量比 2.87；10:06 复核现价 39.80 元、当日 +6.65%，仍站上全天均价 39.30 元，未封板、可交易",
        "boardWhy": "计算机设备今日 +1.49%（90个行业第1位），行业主力净流入约9.5亿，价资双正向；所属断板·确认池",
        "trigger": "守住全天均价 39.30 元并放量突破前半小时高点 40.50 元",
        "invalid": "跌破全天均价 39.30 元或当日低点 37.00 元"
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