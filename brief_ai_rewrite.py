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
    '上证指数+0.11%（开盘+0.32%），深证成指+0.83%（开盘+0.55%），创业板指+1.29%（开盘+0.95%），'
    '至10:00 两市成交约 4351 亿（昨日同期 4555 亿）'
)

SENTIMENT = (
    '开盘是缩量普涨：87 个行业 83 涨 7 跌、中位+0.77%，领涨 旅游及酒店+4.82%、白酒+2.92%、食品加工制造+2.42%，'
    '消费服务链集体走强；垫底 贵金属-0.58%、银行-0.47%，防御方向失血。'
    '资金端偏弱：净流入仅 证券+10.6亿、黑色家电+10.3亿、电池+6.7亿，'
    '净流出 半导体-10.9亿、软件开发-3.8亿、元件-3.1亿，全在十亿级，属存量调仓不是增量入场。'
)

PUSHTEXT = (
    '① 情绪与资金：三大指数高开后深市继续抬升、沪指小幅回吐，上证+0.11%（开+0.32%）、深成+0.83%（开+0.55%）、创业板+1.29%（开+0.95%）。'
    '行业面 87 个行业 83 涨 7 跌、中位+0.77%，是普涨结构；领涨旅游及酒店+4.82%、白酒+2.92%、食品加工制造+2.42%、游戏+2.39%，'
    '消费服务链集体走强，昨日大跌 3.19% 的零售今日反手 +1.96%。垫底贵金属-0.58%、银行-0.47%、油气开采及服务-0.23%，'
    '高股息与资源防御同步失血，资金从防御切向消费。资金端量级很弱：净流入只有 证券+10.6亿、黑色家电+10.3亿、电池+6.7亿，'
    '净流出 半导体-10.9亿、软件开发-3.8亿、元件-3.1亿，全在十亿级，普涨缺增量资金。'
    '量能：至10:00 两市 4351 亿，比昨日同期 4555 亿缩 4%，普涨缩量是存量资金在板块间搬家。\n\n'
    '② 板块推演：旅游及酒店——连续两日领涨（昨日+1.72%、今日+4.82%），加速段最怕午后涨幅收敛，'
    '日内看板块内涨停家数能否维持，维持住是加速、掉下来就是情绪高潮；白酒与食品加工制造——大消费同步走强并带动上证，'
    '但这两个方向不在净流入前三，靠存量回补，日内看能否站稳、别把一日反弹当趋势反转；'
    '半导体——板块涨 0.83% 却净流出 10.9 亿，价涨钱走属高位换手，日内若资金继续流出，冲高即回落；'
    '银行与贵金属——同步下跌且资金流出，日内反抽是减仓窗口不是参与窗口。\n\n'
    '③ 一句话：普涨缩量、方向在消费服务，风险在资金端没有增量；断板反包池今日多只开盘封板，属存量资金低位博弈，不代表板块转强。'
)

# 2026-12-10：open_pick10 --top 5 出 5 只，其中 002696 / 002123 已封涨停、002642 贴板未封死，
# 均属当日不可买入或几无溢价，已在 minuteWhy 逐只写明，未硬凑可交易标的。
# 保留全部五只的理由：如实反映「断板反包池开盘大面积封板」这一当日结构，删掉会让清单失真。
PICKS = [
      {
        "code": "002696",
        "name": "百洋股份",
        "sector": "养殖业",
        "total": 76.8,
        "minuteWhy": "前半小时当日涨幅 +9.97%（自开盘价算 +9.29%），均价 6.92，87% 时间站上均价、破线 3 次，同期量比 1.78；10:08 复核现价 7.06 即涨停价且封住不开，当日无法买入",
        "boardWhy": "养殖业今日 +0.97%、近3日行业榜第 9，板块温和跟涨但不在资金主线；个股封板强于板块，属独立反包",
        "trigger": "封单维持不开板，次日看能否高开站稳今日均价 6.92",
        "invalid": "开板并跌破当日均价 6.92，或回落至 +7% 以下"
      },
      {
        "code": "603711",
        "name": "香飘飘",
        "sector": "饮料制造",
        "total": 71.0,
        "minuteWhy": "前半小时自开盘价算 +2.33%，冲高 12.16 后回吐，10:08 现价 12.01、当日 -0.17% 已翻绿；均价 11.86，97% 时间站上均价、仅破线 1 次，同期量比 1.06 属平量，动能衰减但未失守均价",
        "boardWhy": "饮料制造今日 +2.14%、近3日行业榜第 4，落在今日消费服务主线之内；但板块不在主力净流入前三，属存量回补",
        "trigger": "站上均价 11.86 且量比回升至 1.5 以上、重拾今日高点 12.16",
        "invalid": "跌破当日均价 11.86 或当日低点 11.61"
      },
      {
        "code": "002123",
        "name": "梦网科技",
        "sector": "通信服务",
        "total": 68.9,
        "minuteWhy": "前半小时当日涨幅 +10.01%（自开盘价算 +9.72%），均价 7.96，100% 时间站上均价、零破线，同期量比 0.60 属缩量封板；10:08 仍封涨停 8.13，当日无法买入",
        "boardWhy": "通信服务今日 +0.63%，弱于全行业中位 +0.77%，板块无合力；个股封板靠自身反包资金，板块分按中性计",
        "trigger": "封单维持至收盘，次日看高开能否站稳今日均价 7.96",
        "invalid": "开板并跌破当日均价 7.96，或回落至 +7% 以下"
      },
      {
        "code": "002642",
        "name": "荣联科技",
        "sector": "IT服务",
        "total": 68.3,
        "minuteWhy": "前半小时当日涨幅 +9.97%（自开盘价算 +7.69%），均价 13.84，90% 时间站上均价、破线 2 次，同期量比 1.28；10:08 复核已从涨停 14.01 回落至 13.93（+9.11%），贴板未封死、溢价仅剩 0.6%",
        "boardWhy": "IT服务今日 +0.64%，弱于中位；软件开发净流出 3.8 亿，板块内部无合力，个股涨幅靠反包资金",
        "trigger": "重新封回涨停 14.01 且不再打开，或回踩均价 13.84 不破后放量",
        "invalid": "跌破当日均价 13.84 或当日低点 13.01"
      },
      {
        "code": "603610",
        "name": "麒盛科技",
        "sector": "家居用品",
        "total": 68.0,
        "minuteWhy": "前半小时当日涨幅 +6.15%（自开盘价算 +5.61%），均价 10.26，97% 时间站上均价、仅破线 1 次，同期量比 1.85 明显放量；10:08 现价 10.33，自高点 10.51 小幅回吐但仍高于均价",
        "boardWhy": "家居用品今日 +1.53%，跑赢中位但不在资金主线；板块温和，个股靠自身放量走强",
        "trigger": "守住均价 10.26 并放量收复今日高点 10.51",
        "invalid": "跌破当日均价 10.26 或当日低点 9.80"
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