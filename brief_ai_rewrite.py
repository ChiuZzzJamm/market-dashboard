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
DROP_CODES = {"603595", "001232", "600475"}

# 2026-12-21：marketLine 统一到「至 10:00 累计」口径（腾讯 day/query 同源回算 4230 亿，昨日同期 4288 亿）。
MARKETLINE = (
    '上证指数-0.05%（开盘-0.11%），深证成指-0.08%（开盘-0.21%），创业板指-0.08%（开盘-0.22%），'
    '10:00 累计两市成交约 4217 亿'
)

SENTIMENT = (
    '开盘偏弱分化：上证-0.05%、深成-0.08%、创业板-0.08%，低开窄幅震荡；90个行业25涨64跌、中位-0.24%。'
    '领涨电池+1.53%、电机+1.00%、汽车零部件+0.96%，汽车零部件主力净流入+12.5亿居首；'
    'IT服务-1.96%、通信服务-1.79%、软件开发-1.62%领跌。'
    '净流出建筑装饰-4.2亿、银行-3.9亿。至10:00两市成交4217亿，与昨日同期基本持平。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数低开后窄幅震荡，上证-0.05%（开-0.11%）、深成-0.08%（开-0.21%）、创业板-0.08%（开-0.22%）。'
    '90个行业25涨64跌、中位-0.24%，普跌格局。领涨集中在制造链：电池+1.53%、电机+1.00%、汽车零部件+0.96%、游戏+0.88%、自动化设备+0.69%、小金属+0.63%；'
    '主力资金净流入汽车零部件+12.5亿、小金属+5.2亿、自动化设备+4.5亿，价资同向。'
    'TMT与传媒链领跌：IT服务-1.96%、通信服务-1.79%、软件开发-1.62%、文化传媒-1.50%、影视院线-1.40%；'
    '净流出建筑装饰-4.2亿、银行-3.9亿、专用设备-3.0亿，量级不大。'
    '至10:00两市成交4217亿，较昨日同期4230亿基本持平，量能没有扩张。\n\n'
    '② 板块推演：电池、电机、汽车零部件涨幅与资金同向，是今日少数有承接的方向，日内有延续惯性，但指数低开、量能未放大，需防冲高回落。'
    'IT服务、通信服务、软件开发领跌且未见资金回流，短线继续回避，反抽以减仓为主。'
    '游戏、文化传媒、影视院线同步走弱，传媒链内部并无明显抗跌分支，不宜逆势参与。'
    '建筑装饰微跌却净流出居首，价跌钱走，不宜抄底。'
    '银行净流出但跌幅仅-0.19%，属防御性缩量回调，对指数有托底作用但缺进攻性。'
    '整体量能持平，方向只做制造链、不做扩散。'
)

# 2026-12-22：open_pick10 --top 5 出 5 只；10:04 gtimg 复核 VWAP，603595 东尼电子 32.33<32.393、
# 001232 嘉立创 203.14<204.469、600475 华光环能 10.95<10.967 跌破全天均价线（作废条件触发）→ DROP_CODES 剔除；
# 保留 002888 惠威科技（16.67>16.507）、002992 宝明科技（31.87>31.794 贴线）。
PICKS = [
    {
        "code": "002888",
        "name": "惠威科技",
        "sector": "消费电子",
        "total": 68.6,
        "minuteWhy": "前半小时自开盘价算 +0.79%，均价 16.51 元、70% 时间站上、破线 3 次，同期量比 0.43；10:04 复核现价 16.67 元、当日 -0.83%，高于全天均价 16.51 元约 1.0%",
        "boardWhy": "消费电子今日 -0.39%（90行业第55位），不在领涨榜、未进主力资金榜，板块面偏弱；所属断板·确认池兼陈学长·放宽池",
        "trigger": "守住全天均价 16.51 元并放量突破上午高点 16.81 元",
        "invalid": "跌破全天均价 16.51 元或当日低点 16.25 元"
    },
    {
        "code": "002992",
        "name": "宝明科技",
        "sector": "光学光电子",
        "total": 66.6,
        "minuteWhy": "前半小时自开盘价算 +2.60%，均价 31.80 元、63% 时间站上、破线 2 次，同期量比 1.59；10:04 复核现价 31.87 元、当日 +1.85%，仅高于全天均价 31.79 元约 0.2%，贴线",
        "boardWhy": "光学光电子今日 -0.49%（90行业第62位），不在领涨榜、未进主力资金榜，板块面偏弱；所属断板·确认池",
        "trigger": "守住全天均价 31.79 元并放量突破上午高点 32.28 元",
        "invalid": "跌破全天均价 31.79 元或当日低点 31.10 元"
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