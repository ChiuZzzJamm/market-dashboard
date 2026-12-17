#!/usr/bin/env python3
"""把 data.js 拆成「首屏极小集合 + 按需分片」（只用于前端加载，不改 data.js 完整内容）。

2026-12-17 用户：「电脑看板目前打开还是有点慢，手机则打不开，继续瘦身优化」。
实测原因（线上 curl 实测 ≈18KB/s）：
  · 首屏 index.html 248KB(gz) + data.slim.js 567KB(gz) ≈ 815KB(gz)，慢网 40s+；
  · 页面 load 后还自动拉 news.js(2.7MB) → klines.js(9.7MB) 与 intraday_minute.json(4.9MB)，
    合计 17MB 原始 / 4.7MB(gz)；手机端不是「打开慢」，是根本等不到首屏完成。
本次做法：
  1. data.slim.js 只保留首屏需要的字段：去掉 stkKlines / stockNews / stkIntraday；
     断板池条目内嵌的 kline 数组（约 467KB 原始）挪进 K 线分片，
     退出纪律所需的涨停日低点/MA5/最近两根收盘/入场质量统计预计算进 slim（很小）。
  2. stockNews → news_shards/n00..n47.js（按代码分片），只在打开个股弹窗时按需加载；
     卡片情绪徽章改为读预计算的 stockSenti（与 stockNewsItems 同口径，保证徽章不变）。
  3. stkKlines → kline_shards/k00..k47.js，只在打开个股/断板弹窗时加载对应分片。
  4. intraday_minute.json 4.9MB → intraday_web.json（只留前端用到的 stocks），
     且前端改为打开弹窗时才 fetch。
  5. 分片映射 klShard / newsShard 写进 slim（约 10KB gz），前端无需猜文件名。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
N_SHARD = 48
CORE_KEYS = ("ashare", "panorama", "us", "sectorMap", "trendState", "updatedAt")


def parse_kl_rows(bars):
    """kline 是 [day, open, close, high, low, vol] 数组（按时间升序）。"""
    out = []
    for b in bars or []:
        if isinstance(b, dict):
            if b.get("day"):
                out.append([str(b.get("day"))[:10], b.get("open"), b.get("close"),
                            b.get("high"), b.get("low"), b.get("vol") or b.get("volume") or 0])
        elif isinstance(b, (list, tuple)) and len(b) >= 5:
            out.append([str(b[0])[:10], b[1], b[2], b[3], b[4], b[5] if len(b) > 5 else 0])
    return out


def main():
    raw = open(os.path.join(HERE, "data.js"), encoding="utf-8").read()
    D = json.loads(raw.split("=", 1)[1].rstrip().rstrip(";"))
    full_kl = D.pop("stkKlines", {}) or {}
    full_news = D.pop("stockNews", {}) or {}
    D.pop("stkIntraday", None)          # 前端从未读取（分时走 intraday_web.json）

    # ---- 预计算 1：K 线派生小表（替代前端首屏读 stkKlines）----
    kl_edge, kl_last2, kl_ma5 = {}, {}, {}
    for code, bars in full_kl.items():
        rows = parse_kl_rows(bars)
        if len(rows) >= 2:
            try:
                a, b = float(rows[-2][2]), float(rows[-1][2])
                if a > 0 and b > 0:
                    kl_last2[code] = [round(a, 3), round(b, 3)]
            except (TypeError, ValueError):  # noqa: BLE001 —— 单条脏数据跳过，不影响其余条目
                pass
        if len(rows) >= 5:
            try:
                cl = [float(r[2]) for r in rows[-5:]]
                if all(0 < x < 10000 for x in cl):
                    kl_ma5[code] = round(sum(cl) / 5.0, 3)
            except (TypeError, ValueError):  # noqa: BLE001 —— 单条脏数据跳过，不影响其余条目
                pass
        if len(rows) >= 8:
            try:
                n = len(rows)
                px = float(rows[-1][2])
                c6 = float(rows[max(0, n - 6)][2])
                ret5 = round((float(rows[-2][2]) / c6 - 1) * 100, 2) if c6 > 0 else 0.0
                ma5 = sum(float(rows[i][2]) for i in range(n - 5, n)) / 5.0
                ma5dev = round((px / ma5 - 1) * 100, 2) if ma5 > 0 else 0.0
                kl_edge[code] = [ret5, ma5dev, round(px, 3)]
            except (TypeError, ValueError):  # noqa: BLE001 —— 单条脏数据跳过，不影响其余条目
                pass

    # ---- 预计算 2：断板池条目的退出纪律止损锚（原 exitForCode 从条目 kline 里找涨停日最低价）----
    db_stop = {}
    duanban = D.get("duanban") or {}
    for e in (duanban.get("confirmed") or []) + (duanban.get("watching") or []):
        if not isinstance(e, dict) or e.get("kline") is None:
            continue
        code = str(e.get("code") or "")
        rows = parse_kl_rows(e.get("kline"))
        if not rows or not code:
            continue
        try:
            last_c = float(rows[-1][2])
        except (TypeError, ValueError):
            continue
        if not (0 < last_c < 10000):
            continue
        zt = str(e.get("ztDate") or "")
        stop = None
        for r in rows:
            if r[0] == zt:
                try:
                    stop = float(r[4])
                except (TypeError, ValueError):
                    stop = None
                break
        if stop is not None and 0 < stop:
            db_stop[code] = {"zt": zt, "stop": round(stop, 3), "lastC": round(last_c, 3)}
        else:
            db_stop[code] = {"zt": zt, "stop": None, "lastC": round(last_c, 3)}
    # 去掉条目内嵌 kline（467KB 原始 / 151KB gz），弹窗图表改走 K 线分片（90 根更长）
    for e in (duanban.get("confirmed") or []) + (duanban.get("watching") or []):
        if isinstance(e, dict) and "kline" in e:
            e.pop("kline", None)

    # ---- 预计算 3：情绪徽章（stkSentiment 同口径：公告/新闻方向计数 + AI tieBreak）----
    stock_senti = {}
    ai_by_code = {}
    for e in (duanban.get("confirmed") or []) + (duanban.get("watching") or []):
        if isinstance(e, dict) and e.get("code") and e.get("sentiment"):
            ai_by_code.setdefault(str(e.get("code")), e.get("sentiment"))
    for code, sn in full_news.items():
        n_b = n_e = 0
        for n in (sn or {}).get("notices") or []:
            if n.get("dir") == "bull":
                n_b += 1
            elif n.get("dir") == "bear":
                n_e += 1
        for n in (sn or {}).get("news") or []:
            if n.get("dir") == "bull":
                n_b += 1
            elif n.get("dir") == "bear":
                n_e += 1
        stock_senti[code] = [n_b, n_e, str(ai_by_code.get(code) or "")]
    for code, ai in ai_by_code.items():
        if code not in stock_senti:
            stock_senti[code] = [0, 0, str(ai or "")]

    # ---- 分片：用确定性哈希（与前端 _shardOf 同算法），省掉分片映射表 ----
    def _shard_of(k, n=N_SHARD):
        h = 0
        for ch in str(k):
            h = (h * 31 + ord(ch)) % n
        return h

    kl_dir = os.path.join(HERE, "kline_shards")
    news_dir = os.path.join(HERE, "news_shards")
    os.makedirs(kl_dir, exist_ok=True)
    os.makedirs(news_dir, exist_ok=True)
    for i in range(N_SHARD):
        part = {k: full_kl[k] for k in full_kl if _shard_of(k) == i}
        body = ("(function(){var S=window.__STK_KLINES__||{};var X="
                + json.dumps(part, ensure_ascii=False, separators=(",", ":"))
                + ";for(var k in X)S[k]=X[k];window.__STK_KLINES__=S;"
                  "var D=window.DASHBOARD_DATA||{};D.stkKlines=S;})();\n")
        with open(os.path.join(kl_dir, "k%02d.js" % i), "w", encoding="utf-8") as f:
            f.write(body)
        partn = {k: full_news[k] for k in full_news if _shard_of(k) == i}
        bodyn = ("(function(){var S=window.__STOCK_NEWS__||{};var X="
                 + json.dumps(partn, ensure_ascii=False, separators=(",", ":"))
                 + ";for(var k in X)S[k]=X[k];window.__STOCK_NEWS__=S;"
                   "var D=window.DASHBOARD_DATA||{};D.stockNews=S;})();\n")
        with open(os.path.join(news_dir, "n%02d.js" % i), "w", encoding="utf-8") as f:
            f.write(bodyn)

    # ---- 分时瘦身（前端只读 stocks；history 留给脚本本地读 intraday_minute.json）----
    im_path = os.path.join(HERE, "intraday_minute.json")
    if os.path.exists(im_path):
        im = json.load(open(im_path, encoding="utf-8"))
        slim_im = {"asOf": im.get("asOf") or "", "stocks": im.get("stocks") or {}}
        with open(os.path.join(HERE, "intraday_web.json"), "w", encoding="utf-8") as f:
            json.dump(slim_im, f, ensure_ascii=False, separators=(",", ":"))
        print("[split] intraday_web.json %.0fKB (%d 只)" % (
            os.path.getsize(os.path.join(HERE, "intraday_web.json")) / 1024.0, len(slim_im["stocks"])))

    # ---- 首屏 core / 子页 pages 分层 ----
    # 主页面只渲染 D.ashare（+ 全景 pano / 美股 us 切换），技术看板/复盘台账/AI 预测都是隐藏子页：
    # core 仅留这些键，其余进 data.pages.js 在首屏渲染后异步合并、再重绘各子页。
    core = {k: D.get(k) for k in CORE_KEYS if k in D}
    pages = {k: v for k, v in D.items() if k not in core}
    for k, v in {
        "klEdge": kl_edge, "klLast2": kl_last2, "klMa5": kl_ma5,
        "dbStop": db_stop, "stockSenti": stock_senti,
    }.items():
        pages[k] = v
    slim = ("window.DASHBOARD_DATA = "
            + json.dumps(core, ensure_ascii=False, separators=(",", ":")) + ";\n")
    with open(os.path.join(HERE, "data.slim.js"), "w", encoding="utf-8") as f:
        f.write(slim)
    pg = ("(function(){var D=window.DASHBOARD_DATA||{};var P="
          + json.dumps(pages, ensure_ascii=False, separators=(",", ":"))
          + ";for(var k in P)D[k]=P[k];window.__PAGES_READY__=true;"
            "if(typeof window.__renderPagesAfterLoad==='function')window.__renderPagesAfterLoad();})();\n")
    with open(os.path.join(HERE, "data.pages.js"), "w", encoding="utf-8") as f:
        f.write(pg)
    import gzip
    gz = len(gzip.compress(slim.encode(), 6))
    gzp = len(gzip.compress(pg.encode(), 6))
    print("[split] data.slim.js %.2fMB (gz %.0fKB) + data.pages.js %.2fMB (gz %.0fKB) / K线 %d 片 %.2fMB / 消息 %d 片 %.2fMB"
          % (len(slim.encode()) / 1e6, gz / 1024.0, len(pg.encode()) / 1e6, gzp / 1024.0, N_SHARD,
             sum(os.path.getsize(os.path.join(kl_dir, "k%02d.js" % i)) for i in range(N_SHARD)) / 1e6,
             N_SHARD,
             sum(os.path.getsize(os.path.join(news_dir, "n%02d.js" % i)) for i in range(N_SHARD)) / 1e6))


if __name__ == "__main__":
    main()
