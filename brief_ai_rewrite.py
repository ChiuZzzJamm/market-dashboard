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

# 2026-12-23：marketLine 统一到「至 10:00 累计」口径（腾讯 day/query 同源回算 3748 亿，昨日同期 4217 亿，缩量约 11%）。
MARKETLINE = (
    '上证指数-0.11%（开盘-0.29%），深证成指-0.21%（开盘-0.12%），创业板指-0.38%（开盘+0.07%），'
    '10:00 累计两市成交约 3748 亿'
)

SENTIMENT = (
    '开盘分化偏弱：上证-0.11%、深成-0.21%、创业板-0.38%，90个行业约四成涨、中位-0.2%。'
    '领涨电机+1.54%、电子化学品+1.20%；医疗服务-1.51%、生物制品-1.47%、白酒-1.20%领跌。'
    '净流入银行+48.4亿、白酒+23.2亿，净流出通用设备-31.4亿、电池-18.4亿：银行护盘、成长承压，白酒价跌钱进。'
    '至10:00两市成交3748亿，较昨日同期缩量约11%。'
)

PUSHTEXT = (
    '① 板块情绪与资金：三大指数低开分化，上证-0.11%（开-0.29%）自开盘回升，深成-0.21%（开-0.12%）、创业板-0.38%（开+0.07%）走弱，深成与创业板相对偏空。'
    '90个行业约四成上涨、中位微跌0.2%，属缩量分化。'
    '涨幅居前的是电机+1.54%、电子化学品+1.20%、油气开采及服务+1.13%，燃气+1.10%、金属新材料+0.92%、影视院线+0.72%跟随；'
    '跌幅居前的是医疗服务-1.51%、生物制品-1.47%、白酒-1.20%，房地产-1.07%、软件开发-1.05%、IT服务-1.05%同处榜尾。'
    '主力资金净流入银行+48.4亿居首、白酒+23.2亿、小金属+5.0亿；净流出通用设备-31.4亿、电池-18.4亿、化学制药-13.4亿。'
    '至10:00两市成交3748亿，较昨日同期4217亿缩量约11%。\n\n'
    '② 板块推演：电机、电子化学品、油气开采及服务涨幅领先，但均未进主力净流入榜，靠情绪与轮动驱动，量能又缩了一成，日内需防冲高回落，不宜追高。'
    '银行逆势获48.4亿净流入，是盘面唯一有真金白银支撑的方向，对指数有托底作用，但弹性有限、不是进攻主线。'
    '白酒跌1.20%却净流入23.2亿，价跌钱进，说明有资金在低位承接，属于止跌观察窗口，尚不能当成反转。'
    '医药链全面承压：医疗服务、生物制品领跌且化学制药净流出13.4亿，价格与资金同向走弱，继续回避。'
    '通用设备、电池分别净流出31.4亿、18.4亿，价跌钱走，短线同样不宜逆势参与。'
    '整体看缩量分化格局未变，除银行外没有第二个价资同向的主线，活跃板块的持续性存疑。'
)

# 2026-12-23：open_pick10 --top 5 出 5 只，10:03 gtimg 复核全部封涨停（买一价=现价、封单 0.5~81.4 万手）：
# 002005 德豪润达（2.18 一字板 30.2 万手）、002969 嘉美包装（9.54 一字板 81.4 万手）、
# 603307 扬州金泉（34.43 封板 0.5 万手，封单薄）、002197 证通电子（低开-3.2% 后反包封板 31.3 万手）、
# 603221 爱丽家居（15.51 封板 4.1 万手）。作废条件均未触发，未删；全量保留并在 minuteWhy 写明当日无法买入。
PICKS = [
    {
        "code": "002005",
        "name": "德豪润达",
        "sector": "小家电",
        "total": 78.6,
        "minuteWhy": "前半小时开盘即封涨停（2.18 元，一字板），自开盘价算 +0.00%、均价 2.18 元、100% 时间站上、破线 0 次，同期量比 1.34；10:03 复核现价 2.18 元、当日 +10.10%，买一 2.18 元封单约 30.2 万手，已封板、当日无法买入",
        "boardWhy": "小家电今日 -0.46%（89行业第63位），居行业中下游，不在领涨榜、未进主力资金榜，板块面偏弱；所属断板·观察池",
        "trigger": "已封涨停无盘中买入窗口；若炸板回落，需重新站回 2.18 元并放量回封",
        "invalid": "跌破涨停价 2.18 元（炸板）即作废"
    },
    {
        "code": "002969",
        "name": "嘉美包装",
        "sector": "包装印刷",
        "total": 73.8,
        "minuteWhy": "前半小时开盘即封涨停（9.54 元，一字板），自开盘价算 +0.00%、均价 9.54 元、100% 时间站上、破线 0 次，同期量比 0.27（缩量一字）；10:03 复核现价 9.54 元、当日 +10.03%，买一 9.54 元封单约 81.4 万手，已封板、当日无法买入",
        "boardWhy": "包装印刷今日 +0.64%（89行业第10位），居涨幅榜前十，但未进主力资金净流入榜；所属断板·确认池兼陈学长·放宽池",
        "trigger": "已封涨停无盘中买入窗口；若开板，需回封 9.54 元且伴随放量",
        "invalid": "跌破涨停价 9.54 元（炸板）即作废"
    },
    {
        "code": "603307",
        "name": "扬州金泉",
        "sector": "服装家纺",
        "total": 71.4,
        "minuteWhy": "前半小时高开 +1.9%（31.89 元）后放量上攻至涨停 34.43 元，自开盘价算 +7.96%、均价 33.54 元、77% 时间站上、破线 1 次，同期量比 1.51；10:03 复核现价 34.43 元、当日 +10.00%，买一 34.43 元封单约 0.5 万手（封单偏薄），已封板、当日无法买入",
        "boardWhy": "服装家纺今日 +0.25%（89行业第30位），未进领涨榜与主力资金榜，板块面中性；所属断板·观察池",
        "trigger": "已封涨停无盘中买入窗口；封单仅约 5 千手，若炸板跌破全天均价 33.58 元则形态转弱",
        "invalid": "跌破全天均价 33.58 元或当日低点 31.86 元"
    },
    {
        "code": "002197",
        "name": "证通电子",
        "sector": "IT服务",
        "total": 70.8,
        "minuteWhy": "前半小时低开 -3.2%（8.56 元）后放量反包，最低 8.38 元，随后拉至涨停 9.72 元，自开盘价算 +13.55%、均价 9.46 元、73% 时间站上、破线 1 次，同期量比 1.53；10:03 复核现价 9.72 元、当日 +9.95%，买一 9.72 元封单约 31.3 万手，已封板、当日无法买入",
        "boardWhy": "IT服务今日 -1.05%（89行业第84位），居跌幅榜前列，板块面偏弱；所属断板·观察池",
        "trigger": "已封涨停无盘中买入窗口；若开板需重新站回全天均价 9.47 元并放量回封 9.72 元",
        "invalid": "跌破全天均价 9.47 元或当日低点 8.38 元"
    },
    {
        "code": "603221",
        "name": "爱丽家居",
        "sector": "家居用品",
        "total": 70.2,
        "minuteWhy": "前半小时高开 +3.3%（14.56 元）后震荡走高封涨停 15.51 元，自开盘价算 +6.52%、均价 15.51 元、100% 时间站上、破线 0 次，同期量比 0.78；10:03 复核现价 15.51 元、当日 +10.00%，买一 15.51 元封单约 4.1 万手，已封板、当日无法买入",
        "boardWhy": "家居用品今日 +0.46%（89行业第16位），不在领涨榜、未进主力资金榜，板块面中性偏好；所属断板·观察池兼陈学长·观察池",
        "trigger": "已封涨停无盘中买入窗口；若开板需回封 15.51 元并守住全天均价 15.30 元",
        "invalid": "跌破全天均价 15.30 元或当日低点 14.55 元"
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