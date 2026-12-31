#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""开盘精选 AI 文案写回（只改 duanban.brief 的 marketLine / sentiment / pushText）。

2026-12-29 用户口径：10:00 只写开盘后半小时的情绪/资金/板块分析，**不产出精选清单**。
故本脚本写回时不再写 picks，并把历史残留的 picks 键清掉（旧版会硬编码一份个股名单塞回去，
既违反口径、又会让前一天的名单天天重推）。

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

MARKETLINE = (
    '上证指数-0.06%（开盘-0.15%），深证成指+0.36%（开盘-0.22%），创业板指-0.16%（开盘-0.32%），'
    '10:00 累计两市成交约 3537 亿'
)

SENTIMENT = (
    '开盘半小时情绪指数弱、个股暖、分化：88个行业51涨36跌、中位+0.34%，软件开发+4.34%、IT服务+3.20%、'
    '计算机设备+2.74%领涨，造纸-2.63%、厨卫电器-1.89%、贸易-1.26%垫底；资金高低切换明确，主力净流入'
    '软件开发+28.6亿、IT服务+24.3亿、汽车零部件+14.3亿，净流出银行-20.6亿、环境治理-3.0亿、半导体-2.7亿，'
    '昨日护盘的银行今日价跌钱走。'
)

PUSHTEXT = (
    '【开盘情绪】指数低开分化：上证-0.06%（开-0.15%）、深成+0.36%（开-0.22%）、'
    '创业板-0.16%（开-0.32%）；涨3124跌1808，88个行业51涨36跌、中位+0.34%，涨停27家、连板9只最高3板，'
    '炸板率36%。\n\n'
    '【资金状况】至10:00两市成交3537亿，较昨日同期3794亿缩量约7%；主力净流入 软件开发+28.6亿（信创·数据安全）、'
    'IT服务+24.3亿（算力租赁）、汽车零部件+14.3亿（新能源汽车）；净流出 银行-20.6亿（高股息精选·国有大行）、'
    '环境治理-3.0亿（环保·水务）、半导体-2.7亿（存储芯片）。\n\n'
    '【板块轮动】软件开发+4.34%、IT服务+3.20%（信创·DeepSeek概念·数据安全）——原因：无新增行业利好，'
    '属昨日软件净流出后的季末调仓回补，两板块主力净流入28.6亿、24.3亿，价资同向，看能否延续；'
    '银行-1.02%（高股息精选·城商行）——原因：昨日创历史新高后节前兑现，主力净流出20.6亿居首、41只尽墨，'
    '价跌钱走，短期回避；造纸-2.63%、厨卫电器-1.89%（造纸·包装印刷）——原因：无新消息、低位补跌，'
    '资金流出均不足1亿。\n\n'
    '【涨停分布】前半小时涨停 27 家（含创业板、科创板，剔ST与新股）：板块最多 软件开发 8 家、'
    'IT服务 3 家、军工电子 2 家；题材最多 DeepSeek概念 15 家、数据安全 15 家、信创 14 家。\n\n'
    '【外围冲击】外围冲击小：今晨韩股存储走弱（三星电子-2.65%、SK海力士-3.80%），'
    '仅压制A股半导体（净流出2.7亿、板块仍微涨0.46%）；日经225前收+0.50%、KOSPI前收-1.16%，'
    'A股由内资软件题材主导，走独立行情。'
)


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

    # 2026-12-29 口径：不产出个股名单——历史残留的 picks 键一并清掉，不再写回。
    if "picks" in star:
        star.pop("picks", None)
        print("[star] 已清除历史残留 picks（2026-12-29 口径不产出个股名单）")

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
