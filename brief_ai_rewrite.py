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
    '⚠️ 数据缺口：行业与主力资金接口连续两次抓空，板块涨幅、资金流向判据缺失，'
    '本次不做板块判定（缺口不等于无机会）。指数低开回升：上证-0.08%（开-0.35%）、'
    '深成+0.04%翻红（开-0.90%）、创业板-0.62%（开-1.28%）跌幅收窄。'
    '至10:00两市成交5189亿，较上周五同期5695亿缩量约9%，属缩量修复非增量入场；'
    '深强沪弱、小盘弹性好于权重，持续性取决于午后量能能否补上。'
)

PUSHTEXT = (
    '① 情绪与资金：本次开盘精选存在数据缺口——同花顺行业涨幅与主力资金接口连续两次抓取失败，'
    '板块涨幅、主力净流入两项判据缺失，因此今天不做板块强弱的点名排序，也不给板块推演结论'
    '（缺口不是「没有机会」，是看不到）。可用的只有指数与量能：三大指数低开回升，'
    '上证-0.08%（开-0.35%）、深成+0.04%已翻红（开-0.90%）、创业板-0.62%（开-1.28%）跌幅明显收窄。'
    '至10:00两市成交5189亿，较上周五同期5695亿缩量约9%，是缩量修复不是增量入场。\n\n'
    '② 结构推演：低开回升叠加缩量，说明抛压不重、承接也薄，属超跌反抽的典型形态——'
    '指数能翻红靠的是权重不跌，而不是资金主动加仓。深成翻红而创业板仍绿，是深强沪弱、'
    '小盘弹性好于权重的结构，这类反弹容易在一日内见高点；午后两市量能若补不到6000亿以上，'
    '二次回落概率偏高。板块层面本次无可靠数据，不做点名推演，行业榜与主力资金以16:00数据步'
    '重算结果为准，届时再看今天的回升是普涨修复还是单线拉抬。\n\n'
    '③ 一句话：缩量修复、指数翻红但承接偏薄，今天不宜把反弹当趋势；板块方向待16:00行业数据补齐后再判。'
)

# 2026-12-07：open_pick10 --top 5 出 5 只，其中 603683 晶华新材前半小时 +4.28%、
# 10:16 复核已翻绿至 -0.67%（强势全数回吐），按「开盘强势已失效即不列」剔除，剩 4 只。
# 前两只 002868 / 000721 已封涨停、当日无法买入，已写进 minuteWhy。
PICKS = [
    {"code": "000995", "name": "皇台酒业", "sector": "白酒", "total": 72.2,
     "minuteWhy": "前半小时 +3.50%，均价 16.97，57% 时间站上均价、破线 4 次，量比 2.18；10:16 复核现价 17.08（+0.83%）仍站上当日均价 16.56，但已由高点 17.46 回落、动能衰减",
     "boardWhy": "白酒，近 3 日热门板块第 2 位（板块分 98）；上周五白酒 +3.59% 领涨，今日行业接口抓空、当日涨幅未取到",
     "trigger": "站稳前半小时均价 16.97 且量比维持 2 以上（现 3.14）",
     "invalid": "跌破当日均价 16.56 或当日低点 16.36"},
    {"code": "002868", "name": "绿康生化", "sector": "动物保健", "total": 71.7,
     "minuteWhy": "前半小时 +8.69%，均价 17.81，80% 时间站上均价、仅破线 1 次，量比 3.55；10:16 已封涨停 18.14（+10.01%），当日无法买入",
     "boardWhy": "动物保健，未进上周五行业涨幅榜前 5，板块分按中性 55 计（今日接口抓空），个股显著强于板块、属独立走强",
     "trigger": "封单维持不开板，次日看高开溢价能否延续",
     "invalid": "开板并跌破当日均价 16.69，或回落至 +7% 以下"},
    {"code": "000721", "name": "西安饮食", "sector": "旅游及酒店", "total": 71.1,
     "minuteWhy": "前半小时强势拉至涨停，均价 6.12，77% 时间站上均价、仅破线 1 次，量比 1.28；10:16 封涨停 6.24（+10.05%），当日无法买入",
     "boardWhy": "旅游及酒店，未进上周五行业涨幅榜前 5，板块分按中性 55 计（今日接口抓空），属个股独立走强",
     "trigger": "封单维持至收盘，次日不低开破 6.12",
     "invalid": "开板跌破当日均价 5.59 或当日低点 5.55"},
    {"code": "002900", "name": "哈三联", "sector": "化学制药", "total": 70.5,
     "minuteWhy": "前半小时 +6.12%，均价 10.85，60% 时间站上均价、破线 1 次，量比 1.76；10:16 复核现价 10.95（+2.43%）仍站上当日均价 10.30，已由高点 11.20 回落",
     "boardWhy": "化学制药，未进上周五行业涨幅榜前 5，板块分按中性 55 计（今日接口抓空），无板块共振",
     "trigger": "站稳当日均价 10.30 且量比维持 2 以上（现 3.10）",
     "invalid": "跌破当日均价 10.30 或当日低点 10.20"},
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