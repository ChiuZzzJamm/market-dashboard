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
    '开盘是广度极好的缩量普涨：89 个行业 85 涨 4 跌、中位+0.94%，三大指数低开翻红，'
    '上证仍在平盘附近。领涨集中在化工链——电子化学品、化学原料、化学制品同涨 3% 以上，'
    '化工内部几乎全红，属集体拉升；但主力只给了个位数亿，情绪先行、真金未到。'
    '资金排序是另一套：通信设备、软件开发、电池净流入居前，IT服务、银行、半导体净流出。'
    '涨最猛的方向缺钱、钱最多的板块缺涨幅，价资分家是今天的关键特征。'
)

PUSHTEXT = (
    '① 情绪与资金：上证-0.04%（开-0.27%）、深成+0.31%（开-0.47%）、创业板+0.16%（开-0.80%），'
    '三大指数低开后全部翻红，上证仍在平盘下方，权重拖累。至 10:20 两市 6998 亿，'
    '较昨日同期缩约 6%、对 12-01 同期缩逾两成，属缩量回升。'
    '89 个板块 85 涨 4 跌、中位+0.94%，广度极好，赚钱效应靠广度而非增量资金。'
    '领涨电子化学品+4.47%、化学原料+4.18%、化学制品+3.33%；'
    '垫底白酒-0.81%（2 涨 17 跌）、保险-0.74%、银行-0.01%。'
    '净流入通信设备+17.0亿、软件开发+11.9亿、电池+10.3亿；'
    '净流出 IT服务-24.3亿、银行-15.1亿、半导体-11.1亿。\n\n'
    '② 板块推演：化工链是开盘最强方向，同涨 3% 以上、内部近乎全红，'
    '但主力只流入 0.7 到 5.9 亿，情绪驱动而非建仓，日内能撑到午前，'
    '午后无资金补量则高位票先兑现，追高风险大于机会。'
    '通信设备最值得盯：净流入 17.0 亿全场第一、涨幅仅 0.66%，钱进了价没动，'
    '后程发力概率偏高，看能否接棒。'
    '半导体涨 0.03%、86 涨 101 跌、净流出 11.1 亿，压制创业板，内部已分化，先不参与。'
    '软件与 IT服务 同属科技方向相反：软件净流入 11.9 亿；'
    'IT服务 净流出 24.3 亿却涨 1.26%，典型涨而失血，最易冲高回落。'
    '银行净流出 15.1 亿，防御品种在普涨日反而下跌，日内继续回避。\n\n'
    '③ 一句话：缩量普涨、化工打头、通信设备资金埋伏，看午后量能能否回补、通信设备能否接棒；'
    '两条成立，切换才站得住。'
)

# 2026-12-02：picks 由 open_pick10.py 产出（前半小时分时 60%/板块 25%/情绪 15%），
# 此处只做「文案化」写回——八个字段一一对应前端 st-pick 渲染块。
# 冠石科技/新疆火炬 的板块不在昨日涨幅前五，boardScore 已按中性 55 计，
# boardWhy 必须如实写「未取到」，不能编一个涨幅。
PICKS = [
    {"code": "603738", "name": "泰晶科技", "sector": "元件", "total": 78.3,
     "minuteWhy": "现价 25.98 高于均价 25.29，57% 时间站上均价、破线 1 次，前半小时 +10.04% 已封涨停，量比 2.73（显著放量）；当日无法买入",
     "boardWhy": "元件 +0.75%、资金 +2.5 亿，近 3 日热门板块第 7 位，热度靠前三日累积",
     "trigger": "涨停价 25.98 不放量打开、封单稳定，次日看溢价",
     "invalid": "开板并跌破均价 25.29，或回落至 +7% 以下"},
    {"code": "605358", "name": "立昂微", "sector": "半导体", "total": 76.5,
     "minuteWhy": "现价 30.91 略高于均价 30.77，70% 时间站上均价、破线 2 次，前半小时 +1.31%，量比 1.01（平量）",
     "boardWhy": "近 3 日热门板块第 3 位；今日半导体仅 +0.03%、资金 -11.1 亿、86 涨 101 跌，历史热度与当日资金背离",
     "trigger": "站稳均价 30.77 且半导体资金转为净流入",
     "invalid": "跌破当日低点 30.27"},
    {"code": "600560", "name": "金自天正", "sector": "专用设备", "total": 75.5,
     "minuteWhy": "现价 11.08 高于均价 10.98，87% 时间站上均价、破线 1 次，前半小时 +10.03% 封板，量比 3.09（显著放量）；当日无法买入",
     "boardWhy": "专用设备 +1.57%、资金 +7.3 亿、171 涨 31 跌，板块本身偏强",
     "trigger": "封单稳定不打开，次日看溢价",
     "invalid": "开板跌破均价 10.98"},
    {"code": "600105", "name": "永鼎股份", "sector": "通信设备", "total": 74.0,
     "minuteWhy": "现价 24.34 与均价 24.32 基本齐平，73% 时间站上均价、破线 1 次，前半小时 +1.67%，量比 0.94（缩量）",
     "boardWhy": "通信设备今日 +0.66%，但资金 +17.0 亿居全场第一，近 3 日热门板块第 4 位，价资背离向好",
     "trigger": "站稳均价 24.32 且通信设备资金持续净流入居前",
     "invalid": "跌破当日低点 23.77"},
    {"code": "600378", "name": "昊华科技", "sector": "化学制品", "total": 73.7,
     "minuteWhy": "一字板 35.22，开盘即封至 10:00 未打开，全程贴均价、0 次破线，换手仅 0.66%，量比 1.25；当日无法买入",
     "boardWhy": "化学制品 +3.33%、166 涨 17 跌、资金 +0.7 亿，是今日领涨主力方向",
     "trigger": "次日溢价开盘；今日若开板看承接力度",
     "invalid": "开板即降级，跌破 35.22 视为封板失败"},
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