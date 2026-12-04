#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收盘速览骨架（update_summary_quote.py，2026-12-04 用户：「怎么每次自动跑都在修复」）。

问题：`ashare.summary` 一直由 19:30 的 AI 撰写。16:00 数据更新后到 19:30 之间，
summary 仍是**昨日**文案（点位、涨跌幅都是旧的）→ 审计 G19 每天必报一次 FAIL →
每轮自动化都得「重写 summary 消掉 FAIL」，于是汇报里天天出现「本轮修 X」。

这里在 16:00 数据落盘后写一段**客观骨架**（点位/涨跌幅/涨跌家数/成交额），
要求：不含AI判断、不含叙事、只用当日事实。19:30 再在骨架上扩写叙事。
判据（幂等）：summary 已含当日 tradeDate 的指数点位 → 不动；否则重写骨架。
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def build(a):
    idx = {i.get("code"): i for i in (a.get("indices") or []) if isinstance(i, dict)}
    sh = idx.get("sh000001") or {}
    sz = idx.get("sz399001") or {}
    cy = idx.get("sz399006") or {}
    kc = idx.get("sh000688") or {}
    b = a.get("breadth") or {}

    def seg(x, label):
        if not x.get("point"):
            return ""
        return "%s收 %.2f 点%s" % (label, float(x["point"]),
                                   "涨 %.2f%%" % float(x["changePct"]) if float(x.get("changePct") or 0) >= 0
                                   else "跌 %.2f%%" % abs(float(x["changePct"])))

    parts = [p for p in (seg(sh, "沪指"), seg(sz, "深成指"), seg(cy, "创业板指"), seg(kc, "科创50")) if p]
    tail = []
    if b.get("up") is not None and b.get("down") is not None:
        tail.append("全市场 %d 家上涨 / %d 家下跌" % (int(b["up"]), int(b["down"])))
    if b.get("limitUp") is not None:
        tail.append("涨停 %d 家、跌停 %d 家" % (int(b["limitUp"]), int(b.get("limitDown") or 0)))
    if b.get("volumeText"):
        tail.append(str(b["volumeText"]))
    body = "，".join(parts)
    if tail:
        body += "；" + "、".join(tail)
    return body + "。（数据速览，叙事见下方推演）" if body else ""


def main():
    ap = argparse.ArgumentParser(description="按当日行情写 ashare.summary 客观骨架（幂等）")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    import common
    D = common.load_dashboard_data(HERE)
    ash = D.get("ashare") or {}
    day = str(ash.get("tradeDate") or "")
    old = str(ash.get("summary") or "")
    new = build(ash)
    if not new:
        print("[summary] 指数/涨跌家数都没取到，保持原样")
        return 0
    # 幂等：summaryDate == 当日 → 认为已是当日版本（19:30 可能扩写过），不动。
    # 不用「文案里是否含点位/月份」判断——那个判据会把「12 月」和任意含 12 的数字搞混。
    if ash.get("summaryDate") == day and old:
        print("[summary] summaryDate=%s，已是当日版本，跳过" % day)
        return 0
    print("[summary] 旧: %s" % old[:60])
    print("[summary] 新: %s" % new[:120])
    if not a.write:
        print("[summary] 未带 --write，未落盘")
        return 0
    ash["summary"] = new
    ash["summaryDate"] = day
    ash["summaryAuto"] = True
    D["ashare"] = ash
    common.write_data_js(HERE, D)
    print("[summary] 已写入 data.js")
    return 0


if __name__ == "__main__":
    sys.exit(main())
