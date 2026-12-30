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
    '上证指数-0.10%（开盘-0.26%），深证成指-0.65%（开盘-0.42%），创业板指-0.81%（开盘-0.43%），'
    '10:01 累计两市成交约 3940 亿'
)

SENTIMENT = (
    '90个行业6涨84跌、中位-1.48%，涨停31家、炸板率37%，情绪偏冷；保险+1.41%、港口航运+0.88%、银行+0.47%领涨，'
    '电机-3.96%、自动化设备-2.72%领跌，机器人链与电子链退潮。主力净流入建筑装饰+12.0亿、银行+11.9亿、证券+11.3亿，'
    '净流出通用设备-23.5亿、汽车零部件-20.8亿、元件-13.6亿，节前高低切换、弃成长守权重。'
)

PUSHTEXT = (
    '【开盘情绪】三大指数低开分化：上证-0.10%（开-0.26%）回升，深成-0.65%（开-0.42%）、'
    '创业板-0.81%（开-0.43%）续弱；涨867跌4198，90个行业6涨84跌、中位-1.48%，涨停31家、炸板率37%，'
    '昨日涨停60家、连板7只最高4板。\n\n'
    '【资金状况】至10:00两市成交3794亿，较昨日同期3383亿放量约12%；主力净流入 建筑装饰+12.0亿（建筑节能）、'
    '银行+11.9亿（高股息精选）、证券+11.3亿（期货概念）；净流出 通用设备-23.5亿（机器人概念·减速器）、'
    '汽车零部件-20.8亿（新能源汽车）、元件-13.6亿（PCB概念·CPO）。\n\n'
    '【板块轮动】保险+1.41%、银行+0.47%（高股息精选）——原因：昨日ETF入市超万亿、银行创新高消息延续，'
    '叠加节前大金融防守轮动（净流入7.3/11.9亿）；港口航运+0.88%（航运概念·一带一路）——原因：油运领涨、'
    '油价高位外溢，无新消息；通用设备-2.70%、自动化设备-2.72%（机器人概念·减速器）——原因：昨日机器人链冲高后兑现、'
    '通用设备净流出23.5亿居首，回避；元件-2.61%（PCB概念·CPO）——原因：今晨韩股存储走弱映射。\n\n'
    '【外围冲击】外围冲击中等：今晨KOSPI-1.66%、日经225-0.27%，韩股存储半导体领跌拖累A股电子链；'
    '上证仅微跌、金融护盘，走独立行情。'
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
