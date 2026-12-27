#!/usr/bin/env python3
"""盘中分时摘要：给「断板反包 / 陈学长」标的补一份 5 分钟级的承接证据。

## 为什么需要它（R100z345，2026-11-11 用户当面纠正）

用户原话：「什么算出货什么算洗盘要看盘中分时，如果向下砸没有量能承接那可能是出货，
但向下砸是有承接是有托单的那可能就是洗盘……你作为一个专业交易员需要多方面去判断，
不能一股脑只看量」。

起因是我把「单日放量下跌」直接判成出货，结果惠发食品 10/30（砸 −9.4%）、11/02（砸 −10%）
这两天的**标准洗盘**全被写成「这是出货」。而断板反包的形态定义本来就是
「涨停次日倍量阴 + 量能逐日递减」——按旧口径等于自己否掉自己的形态。

日线 OHLC 无法表达「下砸有没有承接」：一根长下影可能是全天阴跌尾盘拉一下，
也可能是开盘砸完立刻被买回，两者收出来的 K 线可以一模一样。所以必须看分时。

## 算哪些量（对应交易员真正会盯的三件事）

每个交易日输出一条 7 元组，全部由 5 分钟 bar 现算：

| 字段 | 含义 | 怎么读 |
|---|---|---|
| `day` | MM-DD | 与 stkKlines 的日期后 5 位对齐 |
| `vwapBelow` | 收在当日累计 VWAP 下方的 bar 占比(%) | ≤20 全天压在均价上方=强；≥85 一路在均价下方=弱 |
| `devVwap` | 收盘相对全天 VWAP 偏离(%) | 正=收在均价上方 |
| `lowMin` | 当日最低点出现的分钟数（09:30 起算） | **开盘砸=恐慌一次出清；尾盘创新低=越砸越低** |
| `lowLift` | 日内局部低点是否逐个抬高(1/0) | 抬高=每次砸都有人接 |
| `rebound` | 最低点后 6 根内的最大回升(%) | 砸完拉得回来=有承接 |
| `upDown` | 回升段均量 ÷ 下砸段均量 | >1 反弹有量；<0.4 反弹无量（无人接） |

`lowMin` 是本轮实测出来最有效的一条：惠发 10/30 最低点在 14:15（尾盘，全天 48 根全在
VWAP 下方）＝恐慌砸盘；11/02 最低点在 09:40（开盘，之后 45 根里只有 3 根在 VWAP 下方、
收盘 +6.19%）＝砸完立刻被接走。两者日线都是「放量大阴线」，分时完全不同。

## 防清场（R91m 铁律）

只新增/更新 `stkIntraday` 一个顶层字段。某只票抓取失败 → **保留旧值**，绝不写空覆盖；
全部失败时直接退出不写盘。已不在池的旧键保留（历史解读还要用），只按 `--prune` 显式清理。

## 体积

只存 20 个数字 × 最多 21 个交易日 × 断板后 ≤20 日的票（实测约 60 只）≈ 8KB，
不存原始 5 分钟线。超过 20 日的票不再更新但保留已有值。

## 用法

  python3 intraday_digest.py                    # 干跑，只打印统计
  python3 intraday_digest.py --write            # 写回 data.js（持 pipeline_lock）
  python3 intraday_digest.py --write --prune    # 顺便清掉已不在池且断板超 30 日的旧键
  python3 intraday_digest.py --help

挂载：16:00 A股自动化 `embed_klines.py` 之后（日线先进 data.js，再按它算断板日）。
"""
import json
import os
import sys
import time
import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

CACHE_DIR = os.path.join(BASE, '.intraday_cache')
# R100z351（用户 2026-11-11 18:06 采纳「窗口放到 20 天」）：10 → 20。
# 原来断板后超过 10 日的票不再抓，页面上大部分标的点开只有日线描述、没有分时，
# 读者会以为「这块对这只票没有」。20 日的代价是体积约 8KB、请求约 50~60 次（实测仍 3 秒内）。
KEEP_DAYS = 20          # 断板后多少天内继续更新分时
PRUNE_DAYS = 30         # --prune 时，断板超过这么多天且不在池的键才删
# R100z352（2026-11-11 19:00 实测）：并发 6 连拉 90 只后，push2his 直接返回 http=000（连接失败），
# 整批全灭。80~90 只的规模对东财这个接口已经到限流线了。
# 降到 3 并给每次请求加 0.15s 间隔——总耗时从 2s 涨到约 8s，但不会再把自己拉黑。
WORKERS = 1
# R100z353（2026-11-12 实测）：东财 `kline/get` 是**按端点**限流的——
#   同一时刻 `push2/api/qt/ulist.np/get`（报价）200 正常、`quote.eastmoney.com` 页面也正常，
#   只有 `kline/get` / `trends2/get` 这类历史接口被 RST。一次 30 秒内拉 12 只即触发，
#   之后**单发也会被拒**，冷却远超 1 分钟（实测 7 分钟仍在封）。所以只能把速率本身压下来：
#   串行 + 4 秒间隔（15 次/分钟），104 只约 7 分钟；比"并发冲一把全灭"划算得多。
REQ_GAP_S = 4.0
DEADLINE_S = 900        # 整体预算；超时未抓到的按缺失处理（保留旧值）
# 多域只作为「单域被单点封」时的备选（实测裸域被封时 1./82. 分片仍可 200），
# 但**不做并行分摊**——限流是按端点算的，换域救不了，只会把请求量翻倍。
HOSTS = ['push2his.eastmoney.com', '1.push2his.eastmoney.com', '82.push2his.eastmoney.com']
BAN_COOL_S = 15         # 撞到连接级失败后的全局冷静期（所有线程共享）
BAN_STREAK = 4          # 连续多少次连接级失败就认定「整机被限流」，本轮直接放弃
ERRORS = []             # [(code, 异常摘要)]，只用于日志诊断，不影响防清场


import threading                                        # noqa: E402
_PACE = {'next': 0.0}
_PLOCK = threading.Lock()
_STOP = threading.Event()       # 整体超时/被限流后置位：所有线程立刻停手，不再重试
_EM_DOWN = threading.Event()    # 东财 push2his 整域连不上（R100z354）：置位后直接走腾讯兜底
_STREAK = {'n': 0}              # 连续连接级失败计数（成功一次即归零）


def _wait_turn(gap):
    """全局节流：第 i 个请求的放行时刻 = max(now, 上一个 + gap)。"""
    with _PLOCK:
        now = time.time()
        t = max(now, _PACE['next'])
        _PACE['next'] = t + gap
    if t > now:
        time.sleep(t - now)


def _cool(sec):
    """撞限流后把**所有人**的放行时刻一起往后推，避免并发线程各自硬冲。"""
    with _PLOCK:
        _PACE['next'] = max(_PACE['next'], time.time() + sec)


def _mark(fail):
    """记一次成败。连续 BAN_STREAK 次连接级失败 → 整批停手。

    2026-11-12 实测：被限流时每只票还要走满 3 个域 × 12s 冷却，104 只就是 20 分钟，
    而且越试越封（日志里叫「抓取超时」，看不出是自己在打自己）。宁可按本轮缺失处理。
    """
    loop = 0
    with _PLOCK:
        _STREAK['n'] = _STREAK['n'] + 1 if fail else 0
        loop = _STREAK['n']
    if loop >= BAN_STREAK and not _EM_DOWN.is_set():
        # R100z354（2026-11-16）：原来这里置 _STOP，等于「东财连不上 → 本轮整批放弃」。
        # 实测 11-16 09:30 三个 host 全部连接级失败（000，0.03s 秒回，IPv4 强制也一样），
        # 是整域不可用而非本机限流；这时**不该停手**，该换源（腾讯 m5 实测含 11-13 全量）。
        _EM_DOWN.set()
        print('[FALLBACK] 东财 push2his 连续 %d 次连接失败 —— 转腾讯 m5 兜底继续抓取' % loop)


UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0 Safari/537.36')


def _help_guard():
    """K17：`--help` / `-h` 只打用法，绝不执行主流程。

    本脚本会联网抓 70+ 只票的分时并写 data.js，手写 sys.argv 解析时
    `--help` 会被当普通参数忽略、直奔默认流程（探参数变成改数据）。
    """
    if '--help' in sys.argv or '-h' in sys.argv:
        print(__doc__ or '(本脚本无说明)')
        raise SystemExit(0)


def secid(code):
    c = str(code)
    return ('1.' if c.startswith(('6', '5', '9')) else '0.') + c


def cache_path(code):
    return os.path.join(CACHE_DIR, '%s.json' % code)


def fetch_5m(code, beg, end):
    """东财 5 分钟线。成功返回 [[day, open, close, high, low, vol, amt], ...]，失败 None。

    一次请求就能拿到整个区间（实测 9 个交易日 432 根），不必按天循环。
    多域轮转 + 全局节流见 HOSTS 注释：不是「一个域名试三次」，而是让不同票**分摊**到三个域，
    撞到连接级失败就全体退让（_cool），避免把重试变成对同一 IP 的三倍压力。
    """
    import urllib.request
    if _STOP.is_set():
        return None
    if _EM_DOWN.is_set():
        return _fetch_5m_tx(code, beg, end)
    q = ('/api/qt/stock/kline/get?secid=%s&klt=5&fqt=1&beg=%s&end=%s'
         '&fields1=f1,f2&fields2=f51,f52,f53,f54,f55,f56,f57' % (secid(code), beg, end))
    base = int(str(code)[-3:] or 0)                     # 固定偏移：同一只票每次落同一域，便于复现
    last_err = ''
    for i in range(len(HOSTS)):
        if _STOP.is_set():
            return None
        host = HOSTS[(base + i) % len(HOSTS)]
        _wait_turn(REQ_GAP_S)
        req = urllib.request.Request('https://' + host + q,
                                     headers={'User-Agent': UA, 'Referer': 'https://quote.eastmoney.com/'})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode('utf-8', 'ignore'))
            _mark(False)
            break
        except Exception as e:                              # noqa: BLE001
            last_err = '%s@%s' % (type(e).__name__, host.split('.')[0])
            # 连接级失败（reset / 超时 / DNS）= 被限流，全体冷静；HTTP 层错误不冷静
            if not isinstance(e, urllib.error.HTTPError):
                _mark(True)
                _cool(BAN_COOL_S)
            continue
    else:
        ERRORS.append((str(code), last_err or 'unknown'))
        if not _EM_DOWN.is_set() and 'HTTPError' not in (last_err or ''):
            _EM_DOWN.set()
            print('[FALLBACK] 东财 push2his 三个域均连不上（%s）—— 转腾讯 m5 兜底' % last_err)
        return _fetch_5m_tx(code, beg, end)

    # 只有 break（东财成功）才会走到这里；else 分支已在上面 return 兜底源
    kl = ((d or {}).get('data') or {}).get('klines') or []

    out = []
    for k in kl:
        p = k.split(',')
        if len(p) < 7:
            continue
        try:
            out.append([p[0], float(p[1]), float(p[2]), float(p[3]),
                        float(p[4]), float(p[5]), float(p[6])])
        except ValueError:
            continue
    return out or None


TX_GAP_S = 1.0          # 腾讯兜底的请求间隔（东财才是被限流的那一方，不必沿用 4s）


def _fetch_5m_tx(code, beg, end):
    """腾讯 5 分钟线兜底（R100z354，2026-11-16）。

    由来：11-13 盘后与 11-15 22:18 两轮 `intraday_digest` 都是「抓到 0/78、失败 78」，
    分时整批停在 11-12，G71 判 FAIL 拦部署。实测不是限流而是**东财整域不可用**：
    push2his / 1.push2his / 82.push2his 全部 000（0.03s 秒回，IPv4 强制同样）。
    腾讯 `ifzq.gtimg.cn` 的 m5 接口（需 UA + Referer）实测返回含 11-13 全量 48 根/日，
    与东财同构，故作为兜底源。

    返回与东财同构：[[day, open, close, high, low, vol, amt], ...]，
    day='YYYY-MM-DD HH:MM'（day_digest 用 b[0][11:16] 分上下午，格式必须一致）；
    vol 单位为手、amt 单位为元（腾讯不返成交额，按 vol×100×均价回推，量与价的关系仍同构）。
    """
    import urllib.request
    sym = ('sh' if str(code).startswith(('6', '5', '9')) else 'sz') + str(code)
    # 640 根 ≈ 13 个交易日，覆盖 KEEP_DAYS=20 的绝大部分；更早的日期靠缓存合并保留
    url = 'https://ifzq.gtimg.cn/appstock/app/kline/mkline?param=%s,m5,,640' % sym
    req = urllib.request.Request(url, headers={'User-Agent': UA,
                                               'Referer': 'https://gu.qq.com/'})
    _wait_turn(TX_GAP_S)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode('utf-8', 'ignore'))
    except Exception as e:                                  # noqa: BLE001
        ERRORS.append((str(code), 'tx:%s' % type(e).__name__))
        return None
    node = ((d or {}).get('data') or {}).get(sym) or {}
    rows = node.get('m5') or []
    beg_s, end_s = str(beg or '')[:8], str(end or '')[:8]
    out = []
    for k in rows:
        if not isinstance(k, list) or len(k) < 6:
            continue
        t = str(k[0])
        if len(t) != 12 or not t.isdigit():
            continue
        ymd = t[:8]
        if beg_s and ymd < beg_s:
            continue
        if end_s and ymd > end_s:
            continue
        try:
            o, c, h, l, vol = (float(k[1]), float(k[2]), float(k[3]),
                               float(k[4]), float(k[5]))
        except (TypeError, ValueError):
            continue
        amt = vol * 100 * ((o + c) / 2.0) if vol > 0 else 0.0
        out.append(['%s-%s-%s %s:%s' % (t[0:4], t[4:6], t[6:8], t[8:10], t[10:12]),
                    o, c, h, l, vol, amt])
    return out or None


def read_cache(code):
    try:
        with open(cache_path(code), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def write_cache(code, payload):
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = cache_path(code) + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp, cache_path(code))
    except OSError:
        pass


def minutes_of(hhmm):
    """'13:05' → 自 09:30 起的交易分钟数（午休不计）。"""
    try:
        h, m = int(hhmm[:2]), int(hhmm[3:5])
    except (ValueError, IndexError):
        return None
    cur = h * 60 + m
    am_open, am_close = 9 * 60 + 30, 11 * 60 + 30
    pm_open = 13 * 60
    if cur <= am_close:
        return max(0, cur - am_open)
    return (am_close - am_open) + max(0, cur - pm_open)


def day_digest(bars, prev_close=None):
    """把一天的 5 分钟 bar 压成 18 个数字（R100z346，用户 2026-11-11 16:49 要求加深）。

    用户原话：「你量能关系写的太浅了……你要告诉我的是上午和下午有没有站分时线，是一直站在
    分时线上还是想站分时线站不上去，盘中下跌有没有承接，是无量承接靠大盘情绪还是有量承接里面
    主力是否在收集筹码？以及收盘是站分时线上还是分时线下，全天都在分时线上吗？盘中有没有爆量拉升的，
    如果有爆量拉升之后有没有回落下来还是拉升以后回落一点点之后横住的？」

    对应到可从 5 分钟线算出来的量（下标见下），全部是**当日累计口径**（分时图那条黄线本来就是累计的）：

    | # | 字段 | 回答哪个问题 |
    |---|---|---|
    | 1 | 全天收在均价线下方的根数% | 全天都在线上吗 |
    | 2 | 上午（≤11:30）% | 上午站没站住 |
    | 3 | 下午（≥13:00）% | 下午站没站住 |
    | 4 | 收盘偏离均价% | 收盘在线上还是线下 |
    | 5 | 收盘处在当日振幅位置% | 尾盘强还是弱 |
    | 6 | 最低点出现的分钟 | 开盘砸 vs 尾盘砸 |
    | 7 | **最大回撤段跌幅%** | 盘中这一跌有多深 |
    | 8 | 回撤段起点分钟 | 从几点开始跌 |
    | 9 | 回撤段终点分钟 | 跌到几点见底 |
    | 10 | **下跌段平均下影质量 0~1** | 跌的时候每根有没有被买回来 |
    | 11 | 回撤后回升% | 砸完弹回来多少 |
    | 12 | 回升段量÷下跌段量 | **有量还是无量** |
    | 13 | 回升后 3 根里站住均价线的根数 0~3 | 弹回来站不站得住 |
    | 14 | **承接类型 0无/1无量/2有量** | 用户要的那一句定性 |
    | 15 | 爆量根的时刻（-1 为无） | 有没有爆量拉升 |
    | 16 | 爆量根单根涨幅% | 拉了多少 |
    | 17 | 爆量根量÷当日均量 | 放量倍数 |
    | 18 | 爆量后回吐占涨幅的% | 回落还是横住（<40 算横住） |

    ⚠️ 「下跌段」用**最大回撤**（先找 peak、再找其后的 trough）来找，不是「全天最高点往后找最低点」——
    后者在 11-02 会找到尾盘的小回调，把「砸 8.7% 后回升 14.4%」错判成「无承接」（实测踩过）。
    """
    n = len(bars)
    if n < 8:
        return None
    cum_amt = cum_vol = 0.0
    vwaps = []
    below = 0
    for b in bars:
        cum_amt += b[6]
        cum_vol += b[5]
        v = (cum_amt / (cum_vol * 100)) if cum_vol > 0 else b[2]
        vwaps.append(v)
        if b[2] < v:
            below += 1

    def below_pct(idx):
        if not idx:
            return None
        return int(round(sum(1 for i in idx if bars[i][2] < vwaps[i]) / float(len(idx)) * 100))

    am_idx = [i for i in range(n) if bars[i][0][11:16] <= '11:30']
    pm_idx = [i for i in range(n) if bars[i][0][11:16] >= '13:00']

    # ① 最大回撤段（peak → 其后 trough）
    # ⛔ 创新高的那一根必须 `continue`，不能同时当回撤终点：安彩高科 11-10 的 13:15 是
    #    「从 4.98 拉到 5.28」的一根阳线，旧写法把它自己的 (high-low) 算成「急杀 5.7%」，
    #    方向正好相反（实际 +5.62%）。修完才是 13:15→14:45 真正跌 5.11%。
    peak = 0
    hi_i, lo_i, drop = 0, 0, 0.0
    for i in range(n):
        if bars[i][3] > bars[peak][3]:
            peak = i
            continue
        d = (bars[peak][3] - bars[i][4]) / bars[peak][3] * 100 if bars[peak][3] else 0
        if d > drop:
            hi_i, lo_i, drop = peak, i, d

    # ② 下跌段内平均收盘位置（下影质量：每根收在自身振幅的哪一档）
    pos = []
    for j in range(hi_i, lo_i + 1):
        rng = max(1e-9, bars[j][3] - bars[j][4])
        pos.append((bars[j][2] - bars[j][4]) / rng)
    dn_cpos = (sum(pos) / len(pos)) if pos else 1.0

    # ③ 回升：最低点之后 6 根内的最大反弹 + 量能对比 + 是否站住均价线
    dn_vol = sum(bars[j][5] for j in range(hi_i, lo_i + 1)) or 1e-9
    up_end = min(n, lo_i + 7)
    up_vol = sum(bars[j][5] for j in range(lo_i + 1, up_end))
    rebound = 0.0
    if lo_i + 1 < n and bars[lo_i][4]:
        rebound = (max(bars[j][3] for j in range(lo_i, up_end)) / bars[lo_i][4] - 1) * 100
    ratio = up_vol / dn_vol
    stand = sum(1 for j in range(lo_i + 1, min(n, lo_i + 4)) if bars[j][2] >= vwaps[j])

    # ④ 承接定性：先看弹不弹得回来、再分有量/无量
    if stand >= 2 and rebound >= 1.0:
        absorb = 2 if (ratio >= 0.8 or dn_cpos >= 0.55) else 1
    elif rebound >= 0.5:
        absorb = 1
    else:
        absorb = 0

    # ⑤ 爆量拉升：单根 ≥3× 当日均量且收涨，取量最大的那根
    avgv = sum(b[5] for b in bars) / n
    boom = None
    for i in range(1, n - 1):
        if bars[i][5] < 3 * avgv:
            continue
        if (bars[i][2] / bars[i - 1][2] - 1) * 100 < 0.5:
            continue
        if boom is None or bars[i][5] > bars[boom][5]:
            boom = i
    boom_min, boom_pct, boom_mult, boom_give = -1, 0.0, 0.0, -1
    if boom is not None:
        boom_min = minutes_of(bars[boom][0][11:16])
        boom_pct = round((bars[boom][2] / bars[boom - 1][2] - 1) * 100, 2)
        boom_mult = round(bars[boom][5] / avgv, 2) if avgv else 0
        base = bars[boom - 1][2]
        peak_after = max(bars[j][3] for j in range(boom, n))
        span = peak_after - base
        boom_give = int(round((peak_after - bars[-1][2]) / span * 100)) if span > 1e-9 else 0

    dhi = max(b[3] for b in bars)
    dlo = min(b[4] for b in bars)
    cpos = int(round((bars[-1][2] - dlo) / max(1e-9, dhi - dlo) * 100))

    def mm(hhmm):
        m = minutes_of(hhmm)
        return -1 if m is None else int(m)

    # 收在**昨收**下方的根数占比。用户看分时图上「红绿」就是拿昨收当基准的，
    # 而「站均价线」是另一回事——安彩 11-10 全天 94% 的时间在昨收之下（绿），
    # 但只有 6% 在均价线下方（因为均价本身也在昨收之下）。两个基准必须同时给，
    # 否则用户会觉得「明明全绿，怎么说站在线上」。
    below_prev = -1
    if prev_close:
        below_prev = int(round(sum(1 for b in bars if b[2] < prev_close) / float(n) * 100))

    return [
        bars[-1][0][5:10],                       # 0  MM-DD
        int(round(below / n * 100)),             # 1  全天均价线下方%
        below_pct(am_idx) if am_idx else -1,     # 2  上午%
        below_pct(pm_idx) if pm_idx else -1,     # 3  下午%
        round((bars[-1][2] / vwaps[-1] - 1) * 100, 1) if vwaps[-1] else 0.0,   # 4 收盘偏离%
        cpos,                                    # 5  收盘振幅位置%
        mm(bars[min(range(n), key=lambda i: bars[i][4])][0][11:16]),           # 6 最低点分钟
        round(drop, 1),                          # 7  最大回撤跌幅%
        mm(bars[hi_i][0][11:16]),                # 8  回撤起点分钟
        mm(bars[lo_i][0][11:16]),                # 9  回撤终点分钟
        round(dn_cpos, 2),                       # 10 下跌段下影质量
        round(rebound, 1),                       # 11 回撤后回升%
        round(ratio, 2),                         # 12 回升量/下跌量
        stand,                                   # 13 回升后站住根数 0~3
        absorb,                                  # 14 承接类型 0/1/2
        boom_min,                                # 15 爆量时刻（-1 无）
        boom_pct,                                # 16 爆量涨幅%
        boom_mult,                               # 17 爆量倍数
        boom_give,                               # 18 爆量后回吐%
        below_prev,                              # 19 收在昨收下方%（-1=取不到昨收）
    ]


def group_by_day(bars):
    out = {}
    for b in bars:
        out.setdefault(b[0][:10], []).append(b)
    for k in out:
        out[k].sort(key=lambda x: x[0])
    return out


def find_break_day(kl):
    """与前端 stkEnergyHtml 完全同口径地找断板日，返回下标；没有返回 -1。

    断板 = 前一日涨停(≥9.8%) + 当日放量(≥1.1×) + 当日没涨停。
    注意不能要求"收阴"：华升股份 11-09 是红盘断板（+4.10%），收阴条件会把它跳过、
    一路回溯到三个月前，解读里就会出现「08-06 首板…08-10–11-10 沉淀」的荒谬跨度。
    """
    c = [r[2] for r in kl]
    v = [r[5] for r in kl]
    n = len(kl)
    # ⛔ R100z351：原来是 range(n - 2, ...)，**漏掉最后一根**——而「今天刚断板」的票，
    #    断板日恰好就是最后一根。实测世运电路 603920（11-09 涨停 → 11-10 放量断板）
    #    永远抓不到分时，页面上它只有日线描述。
    #    前端 stkEnergyHtml 一直是从 n-1 开始扫，两份口径不一致才是根因。
    for k in range(n - 1, 20, -1):
        if c[k-1] / c[k-2] - 1 < 0.098:
            continue
        if v[k] < 1.1 * v[k-1]:
            continue
        if c[k] / c[k-1] - 1 >= 0.098:
            continue
        return k
    return -1


def pool_anchor_date(D, code):
    """池内该票最近的入池/涨停/成功日期（YYYY-MM-DD）——判断它是否仍在 KEEP_DAYS 窗口内。

    2026-12-27：`find_break_day` 要求断板日放量 ≥1.1×，而观察池里有一批「0.9~1.0 倍量断板」
    （未放量·非倍量）——它们在自己的真断板日匹配不上，扫描一路回溯到 20+ 天前的老涨停 →
    passed > KEEP_DAYS 被当成「断板过久」跳过 → 分时永远不刷新（G71 天天报
    000635/002197/002242/603337/603662 这 5 只落后）。这里用池记录里的日期当锚点兜底。"""
    ds = []
    db = D.get('duanban') or {}
    cp = D.get('chenPool') or {}
    for node, keys in ((db, ('confirmed', 'watching', 'success')),
                       (cp, ('strict', 'loose', 'watching', 'success'))):
        for k in keys:
            for e in (node.get(k) or []):
                if isinstance(e, dict) and str(e.get('code')) == str(code):
                    for f in ('entryDate', 'ztDate', 'successDate'):
                        v = e.get(f)
                        if v:
                            ds.append(str(v)[:10])
    return max(ds) if ds else ''


def pool_codes(D):
    """需要分时证据的代码：陈学长严格/放宽/观察 + 断板反包确认/观察。

    R100z351（用户 2026-11-11 18:06 采纳「窗口放到 20 天」时一起改）：
    原来只取**确认池**，观察池一个都不抓。可实际点开弹窗最多的恰恰是观察池——
    「形态进行中、只差最后一根确认」的票，读者最想看的就是它的承接。
    结果页面上大部分标的只有日线描述、没有分时，看起来像「这块对这只票没有」。
    观察池加上后实测约 120 只 / 序列化约 36KB（data.js 是 8MB 量级，可接受）。"""
    out = set()
    cp = D.get('chenPool') or {}
    db = D.get('duanban') or {}
    for key in ('strict', 'loose', 'watching'):
        for e in (cp.get(key) or []):
            if isinstance(e, dict) and e.get('code'):
                out.add(str(e['code']))
    for key in ('confirmed', 'watching'):
        for e in (db.get(key) or []):
            if isinstance(e, dict) and e.get('code'):
                out.add(str(e['code']))
    return out


def main():
    argv = sys.argv[1:]
    do_write = '--write' in argv
    do_prune = '--prune' in argv
    quiet = '--quiet' in argv

    import common as CD

    D = CD.load_dashboard_data(BASE)
    if not D:
        print('[ERR] 读不到 data.js')
        return 2
    K = D.get('stkKlines') or {}
    old = D.get('stkIntraday') or {}
    inpool = pool_codes(D)
    if not inpool:
        print('[WARN] 当前没有确认池标的，跳过')
        return 0

    # 1) 挑出要更新的票：断板后 ≤KEEP_DAYS 日
    # R100z353（2026-11-12）：`end` 原来取 `kl[-1][0]`（K 线末根）。11-11 晚上 embed_klines 没更新、
    # 末根还停在 11-10，于是分时也只抓到 11-10 —— 页面「日线讲 11-11、分时讲 11-10」，
    # 用户当场看出「分时均线不准」。K 线滞后时不能拿它当上界，要用 **ashare.tradeDate**（数据日的权威口径）。
    td = str((D.get('ashare') or {}).get('tradeDate') or '')
    tasks = []
    skipped_old = 0
    skipped_fresh = 0
    lag_kline = 0
    fresh_rows = {}          # 缓存已最新的票：不抓网络，但仍要把 rows 带进 out
    for code in sorted(inpool):
        kl = K.get(code) or []
        if len(kl) < 26:
            continue
        d = find_break_day(kl)
        if d >= 0 and (len(kl) - 1 - d) > KEEP_DAYS:
            # 池内票：日K 口径的「断板」可能不是它真正的入池日（0.9~1.0 倍量断板 find_break_day 认不出），
            # 用池记录日期做锚点；锚点也在窗口外才真的跳过。
            _anc = pool_anchor_date(D, code)
            _ad = next((i for i, r in enumerate(kl) if str(r[0])[:10] >= _anc), -1) if _anc else -1
            if _ad >= 0 and (len(kl) - 1 - _ad) <= KEEP_DAYS:
                d = _ad
        if d < 0:
            continue
        passed = len(kl) - 1 - d
        if passed > KEEP_DAYS:
            skipped_old += 1
            continue
        _last = str(kl[-1][0])[:10]
        _end = max(_last, td) if td else _last
        if td and _last < td:
            lag_kline += 1
        # 缓存已经追到 end 的票不再请求（16:00 跑过一次、19:30 又跑时白拉 100 次，
        # 正是这种重复请求把自己送进限流）。缺日才抓。
        _c = read_cache(code)
        if _c and (_c.get('rows') or []) and str(_c['rows'][-1][0]) >= _end[5:]:
            skipped_fresh = skipped_fresh + 1
            fresh_rows[code] = _c['rows']
            continue
        tasks.append((code, kl[d][0].replace('-', ''), _end.replace('-', ''), d))

    # R100z401（2026-11-30）：把 G69 量能对账闸门的样本强制纳入更新域。
    # 它们不在确认池时会走 skipped_old/跳过分支，分时永远停在旧日；而 check_energy_read
    # 用**当日 K 线**独立重算，两边必然对不上 → G69 天天 FAIL 拦部署，且页面那侧显示的是
    # 上一交易日的爆量次数与尾盘红柱（语气肯定的假事实）。样本清单只有一处定义，不复制。
    try:
        import re as _re
        _src = open(os.path.join(BASE, 'check_energy_read.py'), encoding='utf-8').read()
        _m = _re.search(r'CASES\s*=\s*\{(.*?)\}', _src, _re.S)
        _gate_codes = _re.findall(r'"(\d{6})"', _m.group(1)) if _m else []
    except Exception:                                        # noqa: BLE001
        _gate_codes = []
    _covered = {t[0] for t in tasks} | set(fresh_rows)
    for _c in _gate_codes:
        if _c in _covered:
            continue
        _kl = K.get(_c) or []
        if len(_kl) < 26:
            continue
        _last = str(_kl[-1][0])[:10]
        _end = max(_last, td) if td else _last
        _cc = read_cache(_c)
        if _cc and (_cc.get('rows') or []) and str(_cc['rows'][-1][0]) >= _end[5:]:
            fresh_rows[_c] = _cc['rows']
            continue
        _d = find_break_day(_kl)
        _d = _d if _d >= 0 else len(_kl) - 12
        tasks.append((_c, _kl[_d][0].replace('-', ''), _end.replace('-', ''), _d))

    if not quiet and lag_kline:
        print('[WARN] %d 只的 stkKlines 末根早于 tradeDate %s —— 分时上界按 tradeDate 补，'
              '但日线本身滞后（G70 会拦），先补跑 embed_klines' % (lag_kline, td))

    if not quiet:
        print('确认池 %d 只｜断板后 ≤%d 日待更新 %d 只｜断板过久跳过 %d 只｜缓存已是最新 %d 只｜已有旧数据 %d 只'
              % (len(inpool), KEEP_DAYS, len(tasks), skipped_old, skipped_fresh, len(old)))

    # 2) 并发抓取
    t0 = time.time()
    fetched, failed = {}, []
    if tasks:
        # 用显式 executor 而不是 with：`with ThreadPoolExecutor` 退出时会 join 所有线程，
        # 被限流时等于把「超时」变成「再等十分钟」——DEADLINE 形同虚设。
        ex = ThreadPoolExecutor(max_workers=WORKERS)
        futs = {ex.submit(fetch_5m, code, beg, end): code for code, beg, end, _ in tasks}
        try:
            for fu in as_completed(futs, timeout=DEADLINE_S + 30):
                code = futs[fu]
                try:
                    r = fu.result()
                except Exception:                       # noqa: BLE001
                    r = None
                if r:
                    fetched[code] = r
                else:
                    failed.append(code)
        except Exception as e:                          # noqa: BLE001
            # 整体超时（被限流时很容易）：还没回来的按失败处理，绝不让异常冒出去
            _STOP.set()
            print('[WARN] 抓取超时（%s），未返回的 %d 只按缺失处理，保留旧值'
                  % (type(e).__name__, len(tasks) - len(fetched) - len(failed)))
        finally:
            for f in futs:
                f.cancel()
            ex.shutdown(wait=False)
        got = set(fetched) | set(failed)
        failed += [c for c, _, _, _ in tasks if c not in got]

    # 3) 算摘要
    fresh = {}
    _now = datetime.datetime.now()
    _today = _now.strftime('%Y-%m-%d')
    _partial_guard = _now.hour * 60 + _now.minute < 15 * 60
    for code, beg, end, d in tasks:
        bars = fetched.get(code)
        if not bars:
            continue
        byday = group_by_day(bars)
        # 日线里建「当日 → 昨日收盘」，供「收在昨收下方%」用（用户看红绿就是这个基准）
        _kl = K.get(code) or []
        prev_of = {}
        for _i in range(1, len(_kl)):
            prev_of[str(_kl[_i][0])] = _kl[_i - 1][2]
        rows = []
        for day in sorted(byday):
            # 当日没收盘就抓回来的是半天：48 根只有 20 来根，却会被当成「全天」读
            # （「上下午都 ≤25%」这种结论在半天数据上毫无意义）。宁可少一天。
            if day == _today and _partial_guard:
                continue
            dig = day_digest(byday[day], prev_of.get(day))
            if dig:
                rows.append(dig)

        if rows:
            fresh[code] = rows
            write_cache(code, {'at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
                               'rows': rows})

    # 4) 合并（防清场：抓不到就保留旧值）
    def _merge_rows(old_rows, new_rows):
        """新抓的 rows 只覆盖 [beg, end] 区间（beg 可能是入池锚点而非全历史）；
        区间之前已有的旧行要留住，否则每轮都会把前几天的证据删掉。"""
        if not new_rows:
            return old_rows or []
        first = str(new_rows[0][0])
        kept = [r for r in (old_rows or []) if isinstance(r, list) and r and str(r[0]) < first]
        return kept + list(new_rows)

    out = dict(old)
    out.update(fresh_rows)          # 缓存已最新：直接沿用，不发请求
    for code, rows in fresh.items():
        out[code] = _merge_rows(old.get(code), rows)
    for code in failed:
        if code not in out:
            continue        # 本来就没有，不新增空值
        # 保留旧值；只在有缓存时用缓存刷新
        c = read_cache(code)
        if c and c.get('rows'):
            out[code] = c['rows']

    pruned = 0
    if do_prune:
        for code in list(out):
            kl = K.get(code) or []
            if not kl:
                continue
            d = find_break_day(kl)
            if d >= 0 and (len(kl) - 1 - d) > PRUNE_DAYS and code not in inpool:
                out.pop(code, None)
                pruned += 1

    # 本轮体检记录（R100z353）：给 G71 区分「我们自己的 bug」和「数据源限流」。
    # 没有它，G71 只能看到「分时落后」；有了它就能说清是上界算错、还是这一步整批被东财拒了。
    _stat = {'at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), 'tradeDate': td,
             'tasks': len(tasks), 'fetched': len(fresh), 'failed': len(failed),
             'cached': skipped_fresh,
             'ban': bool(_STOP.is_set() or _EM_DOWN.is_set()),
             'src': 'tencent' if _EM_DOWN.is_set() else 'eastmoney',
             'errs': [e for _, e in ERRORS[:3]]}
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(os.path.join(CACHE_DIR, '_last_run.json'), 'w', encoding='utf-8') as f:
            json.dump(_stat, f, ensure_ascii=False)
    except OSError:
        pass

    if not quiet:
        print('抓到 %d 只｜失败 %d 只｜prune %d 只｜最终条目 %d 只｜耗时 %.0fs'
              % (len(fresh), len(failed), pruned, len(out), time.time() - t0))

        if failed:
            print('  失败：%s%s' % ('、'.join(failed[:8]), '…' if len(failed) > 8 else ''))
            # 失败原因（第 1 条起）：限流/域名被封/接口改字段，三者处置完全不同
            if ERRORS:
                print('  失败原因：%s' % ('；'.join('%s %s' % (c, e) for c, e in ERRORS[:3])))
        size = len(json.dumps(out, ensure_ascii=False, separators=(',', ':')))
        print('  stkIntraday 序列化体积 %.1f KB' % (size / 1024.0))
        # 新鲜度自检（R100z353）：分时最新一天必须追上 ashare.tradeDate。
        # 11-11 那次就是这里没人看——日线讲 11-11、分时讲 11-10，G69 因为「分时缺失就退回日线」
        # 照样 PASS。显式打出来，16:00/19:30 的日志里一眼能看到。
        if td:
            _td_md = td[5:]
            stale = [c for c, rows in out.items()
                     if rows and str(rows[-1][0]) < _td_md and c in inpool]
            if stale:
                print('[STALE] %d 只分时最新日停在 %s 之前（交易日 %s）：%s%s'
                      % (len(stale), _td_md, td, '、'.join(sorted(stale)[:6]),
                         '…' if len(stale) > 6 else ''))
            else:
                print('  分时新鲜度：池内 %d 只最新日均为 %s' % (len(out), _td_md))


    if not do_write:
        if not quiet:
            print('（干跑，未写盘；加 --write 落盘）')
        return 0 if fetched or not tasks else 1

    if not fresh and not fresh_rows and old:
        print('[WARN] 本轮一只都没抓到，保留旧值不写盘（防清场）')
        return 1

    # 5) 持锁写盘
    import subprocess
    lock_task = 'intraday-digest'
    rc = subprocess.run([sys.executable, os.path.join(BASE, 'pipeline_lock.py'),
                         'acquire', '--task', lock_task, '--wait', '300'],
                        cwd=BASE, check=False).returncode
    # 拿不到锁就不要写：pipeline_lock 的 3 = HELD（别人正持有）。
    # 原来这里没看返回码，锁被 16:00/19:30 占着时照样写盘，等于绕过锁。
    # 宁可本轮跳过（明天还有一次），也不能和主线抢写。
    if rc != 0:
        print('[LOCK][SKIP] 拿不到 data 锁（rc=%d），本轮不写盘，保留旧值' % rc)
        return 1
    try:
        D2 = CD.load_dashboard_data(BASE) or D
        D2['stkIntraday'] = out
        CD.write_data_js(os.path.join(BASE, 'data.js'), D2, label='stkIntraday')
        print('[OK] stkIntraday 已写入 %d 只（%d 只本轮更新）' % (len(out), len(fresh)))
    finally:
        subprocess.run([sys.executable, os.path.join(BASE, 'pipeline_lock.py'),
                        'release', '--task', lock_task], cwd=BASE, check=False)
    return 0


if __name__ == '__main__':
    _help_guard()
    sys.exit(main())
