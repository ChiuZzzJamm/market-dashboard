#!/usr/bin/env python3
"""K 线缓存共享模块（2026-09-26 谐波扩展新增）。
harmonic_detect.py 与 breakout_pool.py 共用，避免同日重复抓取。

- 数据源：腾讯 ifzq fqkline（主源，与 check_duanban.py R81 口径一致），新浪备用。
- 缓存：项目内 .kline_cache/<code>.json，TTL 默认 20h（CACHE_TTL_H 可覆盖）；
  已在 .gitignore 中排除，不进仓库。
- 并行：ThreadPoolExecutor（默认 8 线程），总时间预算 DEADLINE_S（默认 300s，
  可用 KLINE_DEADLINE 环境变量覆盖），超时未抓到的标的按缺失处理。
- 约定（R91m/R91n）：抓取失败一律返回 None，由调用方保留旧值，禁止静默清场。
"""
import json, os, time, datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
sys_path = os.path.dirname(os.path.abspath(__file__))
if sys_path not in __import__('sys').path:
    __import__('sys').path.insert(0, sys_path)
# R100z51：交易日日历（含 2026 节假日区间）以 common.py 为单一来源，
# 禁止在本文件再抄一份 HOLIDAY 表（R100z44 已踩过「两处日历漂移」的坑）。
from common import is_trade_day

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(BASE, '.kline_cache')
try:
    CACHE_TTL_H = float(os.environ.get('CACHE_TTL_H', '20'))
except ValueError:
    CACHE_TTL_H = 20.0
try:
    DEADLINE_S = float(os.environ.get('KLINE_DEADLINE', '300'))
except ValueError:
    DEADLINE_S = 300.0

T_START = time.time()


def _time_left():
    return max(1.0, DEADLINE_S - (time.time() - T_START))


def _curl_text(url, timeout=15, referer=None):
    import subprocess
    cmd = ['curl', '-s', '--max-time', str(timeout),
           '-H', 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)']
    if referer:
        cmd += ['-H', 'Referer: ' + referer]
    try:
        p = subprocess.run(cmd + [url], capture_output=True, timeout=timeout + 5)
    except Exception:
        return None
    if p and p.returncode == 0 and p.stdout.strip():
        return p.stdout.decode('utf-8', errors='replace')
    return None


def _tencent_code(code):
    return ('sh' if code.startswith('6') else 'sz') + code


def fetch_kline_tencent(code, days=320, retries=2):
    """腾讯 ifzq 日 K（前复权），返回 [{day,open,close,high,low,volume}] 或 None。"""
    tcode = _tencent_code(code)
    url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param="
           + tcode + ",day,,," + str(days) + ",qfq")
    for i in range(retries + 1):
        raw = _curl_text(url, timeout=15)
        if raw:
            try:
                j = json.loads(raw)
            except Exception:
                j = None
            if isinstance(j, dict) and str(j.get('code')) == '0' and j.get('data'):
                d = (j.get('data') or {}).get(tcode) or {}
                arr = d.get('qfqday') or d.get('day') or []
                out = []
                for a in arr:
                    if not isinstance(a, list) or len(a) < 6:
                        continue
                    try:
                        # R100z25：腾讯 ifzq 的 volume 单位是「手」，新浪是「股」——两源口径不一
                        # 会让「日均成交额＝volume×close」差 100 倍（手口径全部 <2 亿门禁→285 只全灭）。
                        # 统一归一化为「股」，任何模块拿 volume×close 直接得元。
                        out.append({'day': str(a[0]), 'open': float(a[1]),
                                    'close': float(a[2]), 'high': float(a[3]),
                                    'low': float(a[4]), 'volume': float(a[5]) * 100})
                    except Exception:
                        continue
                if len(out) >= 30:
                    return out
        if i < retries:
            time.sleep(1)
    return None


def fetch_kline_sina(code, days=320, retries=1):
    """新浪日 K 备用源（jsonp 回调名固定，defineProperty 拦截无需——python 直接正则取 JSON）。"""
    import re
    tcode = _tencent_code(code)
    scale, dlen = 240, min(320, max(64, days))
    url = (f"https://quotes.sina.cn/cn/api/jsonp_v2.php=/CN_MarketDataService.getKLineData"
           f"?symbol={tcode}&scale={scale}&ma=no&datalen={dlen}")
    for i in range(retries + 1):
        raw = _curl_text(url, timeout=15, referer='https://finance.sina.com.cn')
        if raw:
            m = re.search(r'\[.*\]', raw, re.S)
            if m:
                try:
                    arr = json.loads(m.group(0))
                except Exception:
                    arr = None
                if isinstance(arr, list) and len(arr) >= 30:
                    out = []
                    for a in arr:
                        try:
                            out.append({'day': str(a.get('day')), 'open': float(a.get('open')),
                                        'close': float(a.get('close')), 'high': float(a.get('high')),
                                        'low': float(a.get('low')), 'volume': float(a.get('volume'))})
                        except Exception:
                            continue
                    if out:
                        return out
        if i < retries:
            time.sleep(1)
    return None


def _cache_path(code):
    return os.path.join(CACHE_DIR, code + '.json')


def _cache_last_day(path):
    """读缓存文件末根 K 线的日期（YYYY-MM-DD）；不可读返回 None。"""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            arr = json.load(f)
        if isinstance(arr, list) and arr:
            last = arr[-1]
            if isinstance(last, dict):
                d = str(last.get('day') or '').strip()[:10]
                if d:
                    return d.replace('/', '-')
    except Exception:
        pass
    return None


def _day_window():
    """返回 (expected_day, today)：最近一个「已收盘交易日」与今天，均为 YYYY-MM-DD。

    expected = 昨天往前回溯到的最后一个交易日（收盘后跑时今日 K 线可能也已入库，
    所以允许 last_day 落在 [expected, today] 区间内都算新鲜）。

    R100z240（2026-10-26 实盘发现）：上面这条「允许昨收缓存」在**收盘后**是有害的——
    16:00 数据步实测腾讯 K 线源全线返回空（fetch_kline_tencent 对 600000/002241/603341
    均 None），一份早盘抓的缓存末根停在上一交易日（10-23），`_EXPECTED_DAY <= last` 判它
    「新鲜」直接复用，于是 full_scan 预抓形同虚设、harmonic/breakout_pool 两个模块
    整池用上一交易日的 K 线算指标，只在 tradeDate 上留个「2026-10-23」——读者看不出这是
    滞后一天的结果。故 15:45（收盘 + 数据入库缓冲）之后、且今天是交易日时，expected 收紧为
    今天：缓存末根不是今天就不算新鲜，逼主流程走新浪备源重抓（实测 20 只 2.6s，664 只够快）。
    早盘/盘中（<15:45）与休市日行为不变。
    """
    today = datetime.date.today()
    now = datetime.datetime.now()
    if is_trade_day(today) and (now.hour, now.minute) >= (15, 45):
        return today.strftime('%Y-%m-%d'), today.strftime('%Y-%m-%d')
    d = today - datetime.timedelta(days=1)
    for _ in range(15):
        if is_trade_day(d):
            return d.strftime('%Y-%m-%d'), today.strftime('%Y-%m-%d')
        d -= datetime.timedelta(days=1)
    return today.strftime('%Y-%m-%d'), today.strftime('%Y-%m-%d')


_EXPECTED_DAY, _TODAY_DAY = _day_window()


def _cache_valid(path):
    """缓存可用判定：mtime 在 TTL 内 **且** 末根 K 线已覆盖最近一个交易日。

    R100z51 修复：原实现只看 mtime（TTL 20h），而缓存 key 只有 `<code>.json`、
    不含日期。10-01~10-07 国庆休市期间实测 653 份缓存里 645 份 mtime 仅 14h
    （判「有效」），末根却全是 2026-09-30 —— harmonic_detect / breakout_pool /
    旧脚本就这样把节前最后一根 K 线当成「收盘数据」算指标，
    而 harmonic_detect.py:582 的 `fetch_ok >= 0.8` 还会绕过 R91m
    「抓取不全则保留旧池」闸门，把脏结果写进看板。
    """
    if not os.path.exists(path):
        return False
    try:
        age_h = (time.time() - os.path.getmtime(path)) / 3600.0
        if age_h >= CACHE_TTL_H:
            return False
    except Exception:
        return False
    last = _cache_last_day(path)
    if not last:
        return False
    return _EXPECTED_DAY <= last <= _TODAY_DAY


def _cache_stale(path):
    """旧口径（只看 mtime）——仅用于「抓取失败时的兜底回退」，不得当新鲜数据用。

    原 _cache_valid 就是这个语义；R100z51 之后它降级为兜底，新鲜度由 _cache_valid 把关。
    """
    if not os.path.exists(path):
        return False
    try:
        age_h = (time.time() - os.path.getmtime(path)) / 3600.0
        return age_h < CACHE_TTL_H
    except Exception:
        return False


def _read_cache(path, min_len=30):
    """读缓存文件；条数不足或不可读返回 None。"""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            arr = json.load(f)
        if isinstance(arr, list) and len(arr) >= min_len:
            return arr
    except Exception:
        pass
    return None


def get_kline(code, days=320):
    """带缓存取单只 K 线；先腾讯后新浪；失败 None。"""
    cp = _cache_path(code)
    if _cache_valid(cp):
        arr = _read_cache(cp)
        if arr:
            return arr
    if _time_left() <= 2:
        # R100z51：时间预算耗尽时返回缓存（可能是旧的），也不要直接给 None
        # 把下游统计打空——宁可吃旧值，也别在源挂掉那天让模块空池。
        return _read_cache(cp)
    arr = fetch_kline_tencent(code, days=days)
    if not arr:
        arr = fetch_kline_sina(code, days=days)
    if arr:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = cp + '.tmp'
        try:
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(arr, f, ensure_ascii=False)
            os.replace(tmp, cp)
        except Exception:
            pass
        return arr
    # 主备源全挂：沿用旧缓存兜底（R91m「抓取失败不外泄成 None 打碎统计」）
    return _read_cache(cp)


def _purge_cache_file(path):
    """把一份过期缓存**原地清空**，而不是删文件（R100z285）。

    为什么不删（2026-10-30 用户「不要归档，直接清理」）：
    自动化沙箱把 `os.remove` / `os.unlink` 接管成「移到废纸篓」——不报错、也不真删。
    每次 prune 淘汰 6-7 份 → 废纸篓里一叠 `<code>.json`（全量会话统计各 6-7 次）。
    归档槽位方案被否（用户：不要归档）。

    所以：truncate 到 0 字节 + mtime 打成 1970。
      · **空间立即还回来**——这是淘汰的全部目的（1070 份 36M → 过期的那部分归零）；
      · mtime=0 → `_cache_valid` / `_cache_stale` 都判过期，绝不会被当成缓存读；
      · 0 字节 → `json.load` 失败，`_read_cache` 返回 None，语义等价于「没有这份缓存」；
      · 下次真抓到数据时同名文件 `os.replace` 覆盖，目录项自动复用，不会增长
        （滚动池淘汰掉的 code 很少回头，囤着的只是 0 字节空壳）。
    任何异常只吞不抛——保洁逻辑严禁影响取数主流程。
    """
    try:
        os.truncate(path, 0)
    except OSError:
        return
    try:
        os.utime(path, (0, 0))
    except OSError:
        pass


def prune_cache(verbose=False):
    """清理超过 TTL 的缓存文件（R100z141 新增）。

    背景：缓存目录只写不删——`_cache_valid` 判过期后下次抓取会覆盖同名文件，
    但**换成新 code 池后旧 code 的缓存永远留在盘中**（full_scan 每轮几百只滚动），
    2026-10-16 实测 1246 份里 140 份已超 20h TTL，任其增长会无限堆积。
    口径：把 mtime 超过 CACHE_TTL_H 的 `*.json` **原地清空成 0 字节**（R100z285，
    见 `_purge_cache_file`）；`industry_map.json` 有自己的日期级新鲜度逻辑
    （sina_industry_map 内），跳过不动。
    任何异常只吞不抛——清理是保洁逻辑，严禁影响取数主流程。
    """
    try:
        if not os.path.isdir(CACHE_DIR):
            return 0
        cutoff = time.time() - CACHE_TTL_H * 3600.0
        n = 0
        with os.scandir(CACHE_DIR) as it:
            for entry in it:
                try:
                    if not entry.name.endswith('.json') or entry.name == 'industry_map.json':
                        continue
                    if entry.is_file(follow_symlinks=False) and entry.stat().st_mtime < cutoff:
                        _purge_cache_file(entry.path)
                        n += 1
                except Exception:
                    continue
        if verbose and n:
            print(f"[kline_cache] 清理过期缓存 {n} 份（TTL {CACHE_TTL_H:g}h）")
        return n
    except Exception:
        return 0


def get_klines_bulk(codes, days=320, workers=8):
    """并行批量取 K 线，返回 {code: bars 或 None}。遵守总时间预算。"""
    prune_cache(verbose=True)
    out = {c: None for c in codes}
    todo = [c for c in codes if not _cache_valid(_cache_path(c))]
    if todo:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(get_kline, c, days): c for c in todo}
            for fut in as_completed(futs):
                c = futs[fut]
                try:
                    out[c] = fut.result()
                except Exception:
                    out[c] = None
    for c in codes:
        # R100z51：抓取空手而归时退回旧缓存（_cache_stale=旧 mtime 口径），
        # 新鲜度已由前面 _cache_valid 把关，这里只做「宁可旧也别 None」的兜底。
        if out.get(c) is None and _cache_stale(_cache_path(c)):
            out[c] = _read_cache(_cache_path(c))
    return out


def collect_pool_codes(D):
    """从 data.js 收集 A 股标的池 code 集合（主板 60/00 过滤）。"""
    codes = set()

    def walk(o):
        if not o or isinstance(o, (str, int, float, bool)):
            return
        if isinstance(o, dict):
            c = o.get('code')
            if isinstance(c, str) and len(c) == 6 and c.isdigit():
                codes.add(c)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for k in ('ashare', 'aiPrediction', 'duanban'):
        walk(D.get(k))
    return sorted(c for c in codes if c.startswith('60') or c.startswith('00'))


def collect_pool_names(D):
    """从 data.js 收集 code→name 映射（R100g：与 collect_pool_codes 同 walk 域，
    供 harmonic/breakout_pool 脚本补简称——stkKlineNames 缺名时不再渲染成
    「600613600613」双重代码）。"""
    names = {}

    def walk(o):
        if not o or isinstance(o, (str, int, float, bool)):
            return
        if isinstance(o, dict):
            c = o.get('code')
            if isinstance(c, str) and len(c) == 6 and c.isdigit():
                nm = o.get('name')
                if isinstance(nm, str) and nm and nm != c:
                    names.setdefault(c, nm)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for k in ('ashare', 'aiPrediction', 'duanban'):
        walk(D.get(k))
    return names


def get_bars(code, days=320):
    """取单只 K 线（dict 列表）。默认**只走网络全量**（get_kline，days=320），
    不走 data.js 内嵌 stkKlines。

    为什么默认不再用内嵌：内嵌 stkKlines 按 R100z21 前端定稿只保留 90 根（弹窗
    优化），而扫描脚本要靠 250 根算回撤/涨停史/长周期形态——拿 90 根算出来的是
    另一套结果（实测：同一只票内嵌 90 根 → 流动性不足判 0 分；网络 320 根 →
    76 分，打分口径随「内嵌里恰好有没有这只票」漂移）。网页缓存有 20h TTL，
    命中缓存基本是零成本，未命中才真去抓，代价可控。

    前端弹窗仍读内嵌 stkKlines（离线秒开），本函数只服务扫描侧，两者各取所需。

    R100z51：`D`（data.js 容器）形参从未被使用（本函数只走网络/缓存），
    已从签名移除，调用方同步改为 `get_bars(code)`。
    """
    return get_kline(code, days=days)


# ---------------- R100q：code→行业板块 共享映射（弹窗板块徽章全覆盖） ----------------

INDUSTRY_CACHE = os.path.join(CACHE_DIR, 'industry_map.json')


def sina_industry_map(max_nodes=999, node_deadline=None):
    """R100q：新浪行业分类全量 code→行业名 映射。

    源：newSinaHy.php（节点列表，GBK）+ Market_Center.getHQNodeData（成分，JSON/ASCII）。
    本机沙箱封锁东财 push2，新浪行业快照是唯一可全量覆盖任意 A 股代码的行业源。
    缓存 .kline_cache/industry_map.json（当日有效）；任一环节失败返回 {}（调用方
    退回站内字段映射，不清场）。"""
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        today = time.strftime('%Y-%m-%d')
        if os.path.exists(INDUSTRY_CACHE):
            try:
                with open(INDUSTRY_CACHE, encoding='utf-8') as f:
                    cj = json.load(f)
                if cj.get('date') == today and isinstance(cj.get('map'), dict) and cj['map']:
                    return cj['map']
            except Exception:
                pass

        import subprocess
        def _gbk_curl(url, timeout=15):
            cmd = ['curl', '-s', '--max-time', str(timeout),
                   '-H', 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', url]
            p = subprocess.run(cmd, capture_output=True, timeout=timeout + 5)
            if not p or p.returncode != 0 or not p.stdout.strip():
                return None
            return p.stdout.decode('gbk', errors='replace')

        raw = _gbk_curl('http://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php')
        if not raw or 'sinaindustry' not in raw:
            return {}
        import re as _re
        nodes = _re.findall(r'"(new_[A-Za-z0-9]+)"\s*:', raw)
        nodes = sorted(set(nodes))[:max_nodes]
        if not nodes:
            return {}
        t0 = time.time()
        out = {}
        completed = True
        for node in nodes:
            if node_deadline is not None and time.time() - t0 > node_deadline:
                completed = False  # R100q：超时截断 → 部分结果只本次可用，不写当日缓存
                break
            page = 1
            while True:
                url = ('http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/'
                       'Market_Center.getHQNodeData?page=%d&num=100&node=%s&sort=amount&asc=0'
                       % (page, node))
                txt = _gbk_curl(url)
                arr = None
                if txt:
                    try:
                        arr = json.loads(txt)
                    except Exception:
                        arr = None
                if not isinstance(arr, list) or not arr:
                    break
                for r in arr:
                    c = str((r or {}).get('code') or '')
                    if len(c) == 6 and c.isdigit():
                        out.setdefault(c, node)
                if len(arr) < 100 or page >= 30:
                    break
                page += 1
                time.sleep(0.12)
        if not out:
            return {}
        # 节点 id → 行业名（从 newSinaHy.php 原文解析，GBK 已解码）
        nm = {}
        for m in _re.finditer(r'"(new_[A-Za-z0-9]+)"\s*:\s*"\1,([^,]+),', raw):
            nm[m.group(1)] = m.group(2).strip()
        code_map = {c: nm.get(nd, nd) for c, nd in out.items()}
        if completed:  # 只有完整跑完全部节点才写当日缓存（部分结果不缓存，避免覆盖残缺）
            try:
                with open(INDUSTRY_CACHE, 'w', encoding='utf-8') as f:
                    json.dump({'date': today, 'count': len(code_map), 'map': code_map},
                              f, ensure_ascii=False)
            except Exception:
                pass
        return code_map
    except Exception:
        return {}


def fetch_sector_single(code, timeout=10):
    """R100z4y：单票行业兜底——新浪行业全量映射存在缺口（分页静默失败，~3000/5000 只），
    对缺口代码逐只抓「所属行业板块」页（vCI_CorpOtherInfo menu_num/2）提取行业名。
    返回行业名或 ''。任一环节失败返回 ''（调用方保留原值不清场）。"""
    code = str(code or '')
    if not (len(code) == 6 and code.isdigit()):
        return ''
    url = ('https://vip.stock.finance.sina.com.cn/corp/go.php/vCI_CorpOtherInfo/'
           'stockid/%s/menu_num/2.phtml' % code)
    try:
        import subprocess
        p = subprocess.run(['curl', '-s', '--max-time', str(timeout),
                            '-H', 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', url],
                           capture_output=True, timeout=timeout + 5)
        if not p or p.returncode != 0 or not p.stdout.strip():
            return ''
        txt = p.stdout.decode('gbk', errors='replace')
    except Exception:
        return ''
    import re
    for m in re.finditer(r'所属行业板块[\s\S]*?<td[^>]*>\s*([^<]+?)\s*</td>', txt):
        val = (m.group(1) or '').strip()
        if not val or val in ('所属行业板块', '同行业个股', '点击查看'):
            continue
        # R100z379：该表底部有「备注：此为申万行业分类」这类说明行，正则跨行会把说明文字
        # 当成行业名（次新股无行业表时必踩），实测 601133/603285/603172 等 6 只被污染。
        if '备注' in val or '分类' in val or '说明' in val or len(val) > 12:
            continue
        return val
    return ''


def collect_sectors(D, use_sina=True, node_deadline=180):
    """R100q：code→行业 映射（供 harmonic/breakout_pool 脚本写 sector 字段，
    与前端 stkSecOf 同口径）。优先级：站内真实字段（断板池/精选/谐波池/连板 hybk/
    板块TOP成分/AI预测成分/已有池 sector）→ 新浪行业全量兜底。失败只降级不清场。"""
    sec = {}
    wanted = []  # R100z4y：站内池内代码清单（供单票行业兜底定位缺口）

    def put(c, s):
        c, s = str(c or ''), str(s or '').strip()
        if len(c) == 6 and c.isdigit():
            if c not in wanted:
                wanted.append(c)
            # R100z379：行业名必须是「行业名」，表头/说明文字一律丢弃（否则前端 pill 与
            # 板块集中度统计里会出现「备注：此为申万行业分类」这种伪板块）
            if '备注' in s or '分类' in s or '说明' in s or len(s) > 12:
                return
            if s and s != c:
                sec.setdefault(c, s)

    db = (D or {}).get('duanban') or {}
    for key in ('confirmed', 'watching'):
        for e in db.get(key) or []:
            put(e.get('code'), e.get('sector'))
    hz = (D or {}).get('harmonic') or {}
    for e in (hz.get('confirmPool') or []) + (hz.get('watchPool') or []):
        put(e.get('code'), e.get('sector'))
    A = (D or {}).get('ashare') or {}
    for e in A.get('lianban') or []:
        put(e.get('code'), e.get('hybk'))
    for s in (A.get('sectorsUp') or []) + (A.get('sectorsDown') or []):
        for t in s.get('tops') or []:
            put(t.get('code'), s.get('name'))
    for sct in ((D or {}).get('aiPrediction') or {}).get('sectors') or []:
        for st in sct.get('stocks') or []:
            put(st.get('code'), sct.get('sector'))
    for key, field in (('breakoutPool', 'passed'),):
        for e in ((D or {}).get(key) or {}).get(field) or []:
            put(e.get('code'), e.get('sector'))

    if use_sina:
        sm = sina_industry_map(node_deadline=node_deadline)
        for c, s in sm.items():
            put(c, s)
    # R100z4y：单票行业兜底——池内仍缺行业的（新浪全量映射有缺口）逐只抓所属行业页。
    # 上限 40 只 + 总预算 45s 防拖垮 16:00/19:30 流水线；失败保留缺省（前端另有 stkSectorOf 兜底）。
    missing = [c for c in wanted if c not in sec][:40]
    t_single = time.time()
    for c in missing:
        if node_deadline is not None and time.time() - t_single > 45:
            break
        s = fetch_sector_single(c)
        if s:
            sec.setdefault(c, s)
        time.sleep(0.25)
    return sec
