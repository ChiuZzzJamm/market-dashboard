#!/usr/bin/env python3
"""把 data.js 拆成两个网络文件（只用于前端加载，不改仓库里 data.js 的完整内容）。

背景（2026-12-17 用户：「看板打不开」）：
  data.js 已长到 14.5MB（gzip 4.25MB），其中 stkKlines 占 9.7MB（gzip 3.12MB）。
  慢网/跨境链路下首屏要等这几 MB 才能进页面 —— 实测 GitHub Pages 6~44KB/s，
  等于「打不开」。脚本侧仍读完整 data.js（22 个脚本依赖 stkKlines），不能动它。

本脚本产出：
  data.slim.js  = window.DASHBOARD_DATA = {...}（去掉 stkKlines）
  klines.js     = window.__STK_KLINES__ = {...}（前端异步加载后回填 D.stkKlines）
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    raw = open(os.path.join(HERE, "data.js"), encoding="utf-8").read()
    body = raw.split("=", 1)[1].rstrip().rstrip(";")
    D = json.loads(body)
    kl = D.pop("stkKlines", {}) or {}
    slim = ("window.DASHBOARD_DATA = "
            + json.dumps(D, ensure_ascii=False, separators=(",", ":")) + ";\n")
    klines = ("window.__STK_KLINES__ = "
              + json.dumps(kl, ensure_ascii=False, separators=(",", ":")) + ";\n")
    with open(os.path.join(HERE, "data.slim.js"), "w", encoding="utf-8") as f:
        f.write(slim)
    with open(os.path.join(HERE, "klines.js"), "w", encoding="utf-8") as f:
        f.write(klines)
    print("[split] data.slim.js %.2fMB / klines.js %.2fMB (%d 只)"
          % (len(slim.encode()) / 1e6, len(klines.encode()) / 1e6, len(kl)))


if __name__ == "__main__":
    main()
