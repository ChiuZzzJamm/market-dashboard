#!/usr/bin/env python3
"""N 字形态研究：全市场日 K 抓取器（2026-10-26 新建）。

为什么另起一份缓存而不是复用 .kline_cache：
  看板用的 .kline_cache 只有 320 根（2025-06-30 起），且被 harmonic/breakout_pool
  等线上模块共用；本次研究要 2024-01-01 至今日 + 前置窗口算 MA250，
  不能动线上缓存的 TTL / 条数语义。故独立目录 .kline_hist/。

数据源：东财 push2his（klt=101 日线，fqt=1 前复权），一次请求给全区间，
  比腾讯 ifzq 的 320 根上限省 3 倍请求；且带成交额与换手率（判断「倍量」「放量」
  用成交额比用成交量更抗送转）。
字段：f51 日期, f52 开, f53 收, f54 高, f55 低, f56 成交量(手), f57 成交额(元), f58 换手率

约定：
- 存储 [date, open, close, high, low, volume(股), amount(元), turnover(%)]
- 只保留 <= LAST_DAY（默认最近一个已收盘交易日）的 K 线，盘中未收盘的那根剔除。
- 抓取失败按缺失处理，不写空文件（沿用 kline_cache R91m 约定）。
"""
import json
import os
import sys
import time
import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, '.kline_hist')
LIST_PATH = os.path.join(BASE, '.kline_hist_list.json')

# 2026-12-11 除虫：常量 BEG 已无任何引用（vulture 确认），删除避免"以为阈值还在生效"
# 2026-12-11 除虫：常量 END 已无引用，删除
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'
# 东财单节点会限流（2026-10-26 实测：连续约 1300 只后返回空串）。
# 已实测：7./23./45.push2his 与主域 DNS 解析到**同一个 IP**，所谓「数字子域轮换」
# 摊不平限流，纯粹是幻觉优化，故不做。真实对策是调用点重试（见 kline 抓取的 for 循环）
# 加上分片跑；抓不到的按缺失处理、不写空文件。


def _curl(url, timeout=20):
    import subprocess
    cmd = ['curl', '-s', '--max-time', str(timeout),
           '-H', 'User-Agent: ' + UA,
           '-H', 'Referer: https://quote.eastmoney.com/']
    try:
        p = subprocess.run(cmd + [url], capture_output=True, timeout=timeout + 6)
    except Exception:
        return None
    if p and p.returncode == 0 and p.stdout.strip():
        return p.stdout.decode('utf-8', errors='replace')
    return None


def fetch_list():
    """全市场股票列表（沪深主板/创业板/科创板），分页抓。"""
    out, pn, total = [], 1, None
    while True:
        url = ('https://push2.eastmoney.com/api/qt/clist/get?pn=%d&pz=100&po=0&np=1'
               '&fltt=2&invt=2&fid=f12&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23'
               '&fields=f12,f14,f2,f20' % pn)
        raw = _curl(url)
        if not raw:
            break
        try:
            d = (json.loads(raw) or {}).get('data') or {}
        except Exception:
            break
        if total is None:
            total = int(d.get('total') or 0)
        diff = d.get('diff') or []
        if not diff:
            break
        for r in diff:
            code = str(r.get('f12') or '')
            name = str(r.get('f14') or '').strip()
            if not code or len(code) != 6:
                continue
            out.append({'code': code, 'name': name,
                        'mcap': r.get('f20') if isinstance(r.get('f20'), (int, float)) else None})
        pn += 1
        if len(out) >= total or pn > 80:
            break
    # 去重
    seen, uniq = set(), []
    for r in out:
        if r['code'] in seen:
            continue
        seen.add(r['code'])
        uniq.append(r)
    return uniq


def _tencent_seg(code, beg, end, last_day):
    """腾讯 ifzq 单段日 K（前复权）。返回 [(day,o,c,h,l,vol_hands)]。"""
    tcode = ('sh' if code.startswith('6') else 'sz') + code
    url = ('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param='
           + tcode + ',day,' + beg + ',' + end + ',640,qfq')
    for _ in range(3):
        raw = _curl(url, timeout=15)
        if raw:
            try:
                j = json.loads(raw)
                d = (j.get('data') or {}).get(tcode) or {}
                arr = d.get('qfqday') or d.get('day') or []
            except Exception:
                arr = []
            out = []
            for x in arr:
                try:
                    if x[0] > last_day:
                        continue
                    out.append((str(x[0]), float(x[1]), float(x[2]),
                                float(x[3]), float(x[4]), float(x[5])))
                except Exception:
                    continue
            if out:
                return out
        time.sleep(0.3)
    return []


def fetch_kline(code, last_day):
    """腾讯分两段拼接（单次上限 640 根）：2023-01 ~ 2024-02 + 2024-03 ~ 今。

    2026-10-26 实测：东财 push2his 抓满 ~1500 只后整段限流（全节点返回空串），
    腾讯 web.ifzq 不受影响，代价是单次只给 640 根、且无成交额字段
    （成交额在 load 时用 volume×close 统一重算，两源口径对齐）。
    """
    seg1 = _tencent_seg(code, '2023-01-01', '2024-02-29', last_day)
    seg2 = _tencent_seg(code, '2024-03-01', '2026-12-31', last_day)
    merged = {}
    for row in seg1 + seg2:
        merged[row[0]] = row
    rows = []
    for day in sorted(merged):
        d, o, c, h, l, v = merged[day]
        if min(o, c, h, l) <= 0:
            continue
        vol = v * 100.0                 # 手 -> 股
        rows.append([d, o, c, h, l, vol, vol * c, 0.0])
    return rows if len(rows) >= 60 else None


def _eastmoney_seg(code, last_day):
    """东财 push2his 单段日K（前复权，一次给全区间，带成交额）。返回 [(day,o,c,h,l,vol_hands,amt)]。

    R100z294（2026-11-02）：腾讯 ifzq 当日开始返回反爬 HTML（`<!DOCTYPE html>…window.btoa`），
    `_tencent_seg` 全线拿空串 → 抓 5563 只写了 0 个文件、还白跑了两轮（每轮 3 次重试 × 0.3s）。
    东财 push2his 实测 925 根 / 0.1s 且带成交额（比 volume×close 估算更准）。
    两个源都保留：东财优先，失败再退腾讯 —— 单源被封是常态，不是意外。
    """
    secid = ('1.' if code.startswith(('6', '5')) else '0.') + code
    url = ('https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=' + secid
           + '&fields1=f1,f2,f3,f4,f5,f6'
             '&fields2=f51,f52,f53,f54,f55,f56,f57,f58'
             '&klt=101&fqt=1&beg=20230101&end=' + last_day.replace('-', ''))
    for _ in range(3):
        raw = _curl(url, timeout=15)
        if raw:
            try:
                d = (json.loads(raw) or {}).get('data') or {}
                kl = d.get('klines') or []
            except Exception:
                kl = []
            out = []
            for line in kl:
                x = line.split(',')
                try:
                    if x[0] > last_day:
                        continue
                    out.append((x[0], float(x[1]), float(x[2]), float(x[3]),
                                float(x[4]), float(x[5]), float(x[6]) if len(x) > 6 else 0.0))
                except Exception:
                    continue
            if out:
                return out
        time.sleep(0.5)
    return []


def fetch_kline_em(code, last_day):
    """东财源（优先）：成交额用源给的 f57，比 volume×close 估算更准。"""
    arr = _eastmoney_seg(code, last_day)
    rows = []
    for d, o, c, h, l, v, amt in arr:
        if min(o, c, h, l) <= 0:
            continue
        vol = v * 100.0                 # 手 -> 股
        rows.append([d, o, c, h, l, vol, amt if amt > 0 else vol * c, 0.0])
    return rows if len(rows) >= 60 else None


def fetch_kline_any(code, last_day):
    """东财优先 → 腾讯兜底（R100z294）。两个源都拿空才算缺失。"""
    rows = fetch_kline_em(code, last_day)
    if rows:
        return rows
    return fetch_kline(code, last_day)


def last_trade_day():
    """最近一个已收盘交易日：今天 15:05 前则取前一交易日。直接按 K 线末根对齐。"""
    today = datetime.date.today()
    _now = datetime.datetime.now()
    if _now.hour * 60 + _now.minute >= 15 * 60 + 5:
        return today.strftime('%Y-%m-%d')
    d = today - datetime.timedelta(days=1)
    for _ in range(10):
        if d.weekday() < 5:
            return d.strftime('%Y-%m-%d')
        d -= datetime.timedelta(days=1)
    return d.strftime('%Y-%m-%d')


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    last_day = last_trade_day()
    print('[fetch] last_day =', last_day)

    if os.path.exists(LIST_PATH) and '--refresh-list' not in sys.argv:
        lst = json.load(open(LIST_PATH, encoding='utf-8'))
        print('[fetch] 复用列表 %d 只' % len(lst))
    else:
        lst = fetch_list()
        json.dump(lst, open(LIST_PATH, 'w', encoding='utf-8'), ensure_ascii=False)
        print('[fetch] 列表 %d 只' % len(lst))

    # 需要剔除的：退市/PT/长期停牌（K 线抓不到自然被过滤），名字含 PT 的跳过
    lst = [r for r in lst if 'PT' not in r['name'].upper()]
    todo = [r for r in lst if not os.path.exists(os.path.join(OUT_DIR, r['code'] + '.json'))]
    todo.sort(key=lambda r: (0 if (r['code'].startswith('60') or r['code'].startswith('00')) else 1, r['code']))
    if '--all' in sys.argv:
        todo = lst
    print('[fetch] 待抓 %d 只' % len(todo))

    ok, miss = 0, []
    t0 = time.time()
    # 并发降到 4：东财对高频请求敏感（R100z294 实测 10 线程跑约 1300 只后整段限流）。
    # 4 线程 × 0.1s/只 ≈ 40 只/秒，全市场 ~2.5 分钟，且不会触发限流。
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(fetch_kline_any, r['code'], last_day): r for r in todo}
        for i, f in enumerate(as_completed(futs), 1):
            r = futs[f]
            try:
                rows = f.result()
            except Exception:
                rows = None
            if rows:
                tmp = os.path.join(OUT_DIR, r['code'] + '.json.tmp')
                with open(tmp, 'w', encoding='utf-8') as fp:
                    json.dump({'code': r['code'], 'name': r['name'],
                               'mcap': r.get('mcap'), 'k': rows}, fp,
                              ensure_ascii=False, separators=(',', ':'))
                os.replace(tmp, os.path.join(OUT_DIR, r['code'] + '.json'))
                ok += 1
            else:
                miss.append(r['code'])
            if i % 300 == 0:
                print('[fetch] %d/%d ok=%d miss=%d %.0fs' %
                      (i, len(todo), ok, len(miss), time.time() - t0))

    print('[fetch] 完成 ok=%d miss=%d 用时 %.1fs' % (ok, len(miss), time.time() - t0))
    if miss:
        print('[fetch] 缺失样例:', miss[:20])
        json.dump(miss, open(os.path.join(BASE, '.kline_hist_miss.json'), 'w'))


if __name__ == '__main__':
    main()
