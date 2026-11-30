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
    '开盘半小时偏强但结构极端：90 个行业 71 涨 19 跌、中位+0.69%，'
    'IT服务、半导体、电子化学品、通信设备领涨，证券、贵金属、公路铁路、银行垫底，'
    '资金由权重防御切向科技。半导体净流入 22.2 亿与涨幅同向，'
    '通信设备、消费电子、元件涨而失血（各 -19.6/-9.5/-9.0 亿），属高位换手。'
    '指数仅微涨、全靠广度撑。'
)

PUSHTEXT = (
    '① 开盘情绪与资金：上证+0.15%（开盘-0.16%）、深成+0.43%、创业板+0.21%，低开的沪指翻红、深创维持红盘；'
    '半小时两市成交约 9218 亿，较上周五同期 4204 亿放大约一倍以上，量能是最硬的证据。'
    '行业面 90 个板块 71 涨 19 跌、中位+0.69%，普涨但极度偏科：'
    'IT服务+3.46%、半导体+3.40%、电子化学品+2.95%、通信设备+2.52% 领涨；'
    '证券-1.09%、贵金属-1.06%、公路铁路-0.96%、银行-0.85% 垫底。'
    '资金净流入半导体+22.2亿、保险+6.7亿、自动化设备+5.2亿；'
    '净流出通信设备-19.6亿、消费电子-9.5亿、元件-9.0亿。'
    '权重被抽血、成长接棒，指数涨幅远小于行业中位数，说明拉指数的大票没动。\n\n'
    '② 板块推演：半导体是唯一涨幅与资金同向的主攻方向（+3.40%、净流入 22.2 亿），'
    '开盘强势有实钱配合，日内延续概率偏高，但半导体振幅大，追高要防午前兑现，回踩能否守住均价线是分水岭。'
    '通信设备+2.52% 却净流出 19.6 亿，是今天最需警惕的背离：涨靠情绪、钱在走，日内更容易冲高回落，涨幅不能当强度用。'
    '元件+1.90%、消费电子+1.72% 同属涨而失血，跟涨可以、独立走强难。'
    '弱势端证券-1.09%、银行-0.85%、贵金属-1.06% 是资金调出方向，切换日通常越走越弱，日内继续回避；'
    '白酒-0.70%、煤炭-0.63% 属资金搬走后的惯性调整，不抢反弹。\n\n'
    '③ 一句话：放量切换日，广度极好而指数温和，重点看半导体资金能否持续净流入、通信设备能否由流出转流入；两条都成立，这轮切换才算站住。'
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

    if DROP_CODES:
        picks = star.get("picks", [])
        keep = [p for p in picks if p.get("code") not in DROP_CODES]
        dropped = [p.get("code") for p in picks if p.get("code") in DROP_CODES]
        if dropped:
            star["picks"] = keep
            print(f"[star] picks 删减 {dropped}，剩余 {len(keep)} 只")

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