#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股板块/指数/涨跌家数抓取（零 MCP 依赖，全部 HTTP 直连）：
  - 指数+成交额：腾讯 gtimg（sh000001/sz399001/sz399006/sh000688/sh000016，另取 sz399106 算两市成交额）
  - 涨跌家数：R97g 起主源=同花顺行业一览表（q.10jqka.com.cn/thshy，行业 up/down 家数求和，含 ST 口径）；
    涨停数=同花顺涨停池 total；跌停数=同花顺无公开源，沿用上一轮（东财 push2delay 快照作兜底）。
    兜底：同花顺不可达时回退东财 push2ex getTopicZDFenBu + 风险警示板(b:BK0511) 补充 ST。
  - 行业板块涨跌 TOP5/BOTTOM5 + 全景：R97f 起主源=同花顺行业一览表（q.10jqka.com.cn/thshy，数字准+字段全：涨跌幅/净流入/涨跌家数/领涨股），
    R98d 起领涨/领跌板块的 tops=同花顺行业详情页成分股 TOP5（desc/asc 各取 5 只，替代一览表单条领涨股），
    R98h 起一览表分页抓全（90 个行业，原只取第 1 页 50 个）且 allBoards/行业全景富化字段：
    主力净流入(netInflow)/涨停数(ztCount,详情页降序首页涨幅>=阈值计数)/领涨股(lead,leadPct)/
    涨跌家数(upCount,downCount)/近5日涨幅(pct5,板块日K close[-1]/close[-6]-1)，
    备源=东财 push2delay clist（fs=m:90+t:2 行业板块，注意 + 必须写成 %2B）/ 新浪行业，全失败保留上一轮(R91m)；
    sectorSource 字段记录实际命中源（ths/em/prev）供前端标注口径。断板池/个股 hybk 仍用申万，不在本脚本改动范围。
  - 主力资金流入/流出 TOP3：R97g 起主源=同花顺行业资金流页（data.10jqka.com.cn/funds/hyzjl，净额(亿)排序）；
    兜底：同花顺不可达时回退东财 push2 clist 按 f62 排序（f62 单位=元，换算亿元）。
写入 data.js 的 ashare 字段：tradeDate/status/indices/breadth/sectorsUp/sectorsDown/fundIn/fundOut。
不触碰 summary/outlook/bullNews/bearNews/fundNote（由自动化 AI 步骤撰写/保留）。
失败策略：单个数据源失败保留原值（并在 updatedAt 诚实注明保留项）；全部主源(同花顺)+兜底(东财)
  数据源（涨跌家数/行业板块/主力资金/连板梯队）均失败时以退出码 1 退出且不写 data.js（防旧数据
  伪装当日收盘），并输出 [EM_FAIL] 标记行供自动化 AI 走 WebFetch 云端兜底回填（R91n/R97g）。
"""
import json, re, subprocess, os, sys, time, argparse, random
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FutTimeout
from datetime import datetime, timezone, timedelta
from common import (find_node, ths_get, ths_json, fetch_ths_industries,
                    THS_REFERER, THS_DATACENTER_REFERER,
                    board_life)  # R100z6：THS 抓取收口到 common；R100z310：板块生命周期

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)

TZ8 = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
DELAY = "https://push2delay.eastmoney.com/api/qt/clist/get"
EX = "https://push2ex.eastmoney.com"
UT = "fa5fd1943c7b386f172d6893dbfba10b"
UT_ZT = "7eea3edcaed734bea9cbfc24409ed989"

def curl(url, timeout=20):
    # gtimg 返回 GBK、东财返回 UTF-8，这里统一按字节取回再容错解码
    # -H 放在 URL 之前；subprocess 额外加 timeout 兜底，杜绝 curl 异常挂死
    r = subprocess.run(["curl", "-s", "--max-time", str(timeout), "-H", "User-Agent: " + UA, url],
                       capture_output=True, timeout=timeout + 10)
    return (r.stdout or b"").decode("utf-8", errors="replace")

def get_json(url, retries=2, gap=3):
    for i in range(retries + 1):
        s = curl(url)
        if s.strip():
            try:
                return json.loads(s)
            except Exception:
                pass
        if i < retries:
            time.sleep(gap)
    return None

# ---------- 1) 指数 + 两市成交额（腾讯 gtimg） ----------
INDEX_CODES = [("sh000001", "上证指数"), ("sz399001", "深证成指"), ("sz399006", "创业板指"),
               ("sh000688", "科创50"), ("sh000016", "上证50")]
VOL_CODE = "sz399106"  # 深证综指，仅用于成交额（代表全深市）

def fetch_indices():
    codes = ",".join(c for c, _ in INDEX_CODES) + "," + VOL_CODE
    s = curl(f"http://qt.gtimg.cn/q={codes}")
    if "v_sh000001" not in s:
        return None, None
    out, vol = [], 0.0
    for m in re.finditer(r'v_(\w+)="([^"]+)"', s):
        p = m.group(2).split("~")
        if len(p) < 38:
            continue
        try:
            point, pct = float(p[3]), float(p[32])
        except Exception:
            continue
        # 成交额（万元）：只取 上证指数（全沪市）+ 深证综指（全深市），
        # 创业板/科创50/上证50 等子指数不参与求和（避免重复计算）
        if m.group(1) in ("sh000001", VOL_CODE):
            try:
                vol += float(p[37])
            except Exception:
                pass
        if m.group(1) == VOL_CODE:
            continue
        name = dict(INDEX_CODES).get(m.group(1), p[1])
        # R98j：code=腾讯 sym（sh000001 等），供 embed_klines 收集指数K线/前端点击弹窗
        it = {"name": name, "code": m.group(1), "point": point, "changePct": pct}
        try:
            # 开盘涨跌幅：今开(p[5])/昨收(p[4])-1，供盘面叙事区分高开/低开与高走/低走
            _prev, _open = float(p[4]), float(p[5])
            if _prev > 0 and _open > 0:
                it["openPct"] = round((_open / _prev - 1) * 100, 2)
        except Exception:
            pass
        out.append(it)
    if len(out) < 5:
        return None, None
    return out, (vol or None)

# ---------- 2) 涨跌家数 + 涨跌停（东财 push2ex） ----------
def fetch_st_breadth():
    """风险警示板（东财 b:BK0511，ST/*ST）补充统计。
    getTopicZDFenBu 属涨停板专题，剔除全部 ST 股（比主流 App 少约 200 家）；
    把 ST 板块内当日正常交易（有成交量）的涨/跌/平家数补回，使 breadth 与
    主流行情 App 的全市场口径一致（2026-09-15 实测：fenbu 1090/4209/49
    + ST 30/167/3 = 1120/4376/52，与东财/同花顺 App 完全一致）。
    当日停牌（vol='-' 或 0）不计——App 同样不计（停牌股平盘不进统计）。
    长期停牌/已退市残留行 f2='-' 自动跳过。失败返回 None。"""
    rows, pn, empty = [], 1, 0
    while pn <= 10:  # ST 板块约 200+ 行，硬上限防异常循环
        d = get_json(f"{DELAY}?pn={pn}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f12&fs=b%3ABK0511"
                     f"&fields=f2,f5,f12,f18&ut={UT}")
        diff = (d.get("data") or {}).get("diff") if d else None
        if not diff:
            empty += 1
            if empty >= 3:
                break
            time.sleep(2)
            continue
        empty = 0
        rows += diff
        if len(diff) < 100:
            break
        pn += 1
        time.sleep(0.1)
    if not rows:
        return None
    up = down = flat = 0
    for r in rows:
        price, prev, vol = r.get("f2"), r.get("f18"), r.get("f5")
        if not isinstance(price, (int, float)) or not isinstance(prev, (int, float)) or prev <= 0:
            continue  # 已退市/长期停牌残留行
        if vol in (0, "0", "-"):
            continue  # 当日停牌不计（与 App 口径一致）
        if price > prev:
            up += 1
        elif price < prev:
            down += 1
        else:
            flat += 1
    return up, down, flat


def fetch_breadth(prev_breadth=None):
    today = datetime.now(TZ8).strftime("%Y%m%d")
    d = get_json(f"{EX}/getTopicZDFenBu?ut={UT_ZT}&dpt=wz.ztzt")
    if not d or not (d.get("data") or {}).get("fenbu"):
        return None
    up = down = flat = 0
    for item in d["data"]["fenbu"]:
        for k, v in item.items():
            k = int(k)
            if k > 0:
                up += v
            elif k < 0:
                down += v
            else:
                flat += v
    # ST 补充：fenbu 剔除 ST，补回风险警示板正常交易家数（与主流 App 全市场口径对齐）
    st = fetch_st_breadth()
    if st:
        up += st[0]
        down += st[1]
        flat += st[2]
    lu_codes = fetch_zt_codes(today)
    comp_zt, comp_ld = fetch_full_market_limits()
    # 涨停：东财涨停池口径准确（tc 与三大 App 一致=32），优先用；全市场计算次之；分布近似兜底
    if lu_codes:
        lu = len(lu_codes)
    elif comp_zt:
        lu = len(comp_zt)
    else:
        lu = approx_bucket(d, lambda k: k >= 10)
    # 跌停：东财跌停池剔除 ST/*ST（tc≈27）不作数据源；App 显示的跌停数还包含
    # 盘中触及跌停后打开的股票（无公开接口可复现该口径，如 2026-09-15 App=33 vs
    # 收盘封板=31，差 2 只为正和生态/杭州热电盘中开板）。这里采用「全市场快照收盘
    # 封板（含 ST）」口径。若快照失败，保留上一轮跌停数（绝不回退到27）。
    if comp_ld:
        ld = len(comp_ld)
    else:
        ld = (prev_breadth or {}).get("limitDown")
    return {"up": up, "down": down, "flat": flat, "limitUp": lu, "limitDown": ld}

# 涨停池缓存：同一交易日内多次调用只请求一次东财（push2ex 限频 rc:102，避免重复打）。
_zt_pool_cache = {}

def fetch_zt_pool_raw(date):
    """返回东财涨停池原始记录列表；失败(get_json 返回 None)返回 None。
    跌停池(getTopicDTPool)剔除 ST 股，不作数据源。"""
    if date in _zt_pool_cache:
        return _zt_pool_cache[date]
    d = get_json(f"{EX}/getTopicZTPool?ut={UT_ZT}&dpt=wz.ztzt&Pageindex=0&pagesize=600&sort=fbt%3Aasc&date={date}")
    try:
        pool = (d.get("data") or {}).get("pool") or []
    except Exception:
        pool = None
    _zt_pool_cache[date] = pool
    return pool

def fetch_zt_codes(date):
    """返回东财涨停池代码集（tc 与三大 App 一致）；失败返回 None。"""
    pool = fetch_zt_pool_raw(date)
    if pool is None:
        return None
    try:
        return {p["c"] for p in pool}
    except Exception:
        return None

def fetch_zt_ladder(date):
    """连板梯队：从东财涨停池提取 {code,name,pct,lbc,reason,hybk,fund}，按 lbc 降序、pct 降序。
    失败返回 None（调用方保留原值）；成功但空池返回 []。
    连板数字段为东财标准 lbc；涨停原因字段为 reason（东财整理的涨停揭秘）。二者均防御式读取，
    字段缺失不崩（lbc 缺省按 1 计，reason 缺省空串）。"""
    pool = fetch_zt_pool_raw(date)
    if pool is None:
        return None
    try:
        out = []
        for p in pool:
            raw_lbc = p.get("lbc")
            try:
                lbc = int(raw_lbc) if raw_lbc not in (None, "") else 1
            except Exception:
                lbc = 1
            pct = p.get("zdp")
            out.append({
                "code": str(p.get("c") or ""),
                "name": str(p.get("n") or ""),
                "pct": pct,
                "lbc": lbc,
                "reason": str(p.get("reason") or "").strip(),
                "hybk": str(p.get("hybk") or "").strip(),
                "fund": p.get("fund"),
            })
        out.sort(key=lambda x: (-(x["lbc"] or 1), -fpct_of(x)))
        # 调试输出实际字段，便于核对 lbc/reason 是否存在（生产日志可见）
        keys = set()
        for p in pool:
            keys.update(p.keys())
        print("[info] 涨停池字段: " + ",".join(sorted(keys)))
        return out
    except Exception as e:
        print("[warn] 连板梯队解析失败：" + str(e))
        return None

def fpct_of(x):
    try:
        return float(x["pct"]) if x.get("pct") not in (None, "") else 0
    except Exception:
        return 0

def fetch_full_market_limits():
    """全市场快照（东财 push2delay 分板块翻页），按交易所规则计算收盘涨跌停代码集。
    用于修正东财涨跌停池剔除 ST 股的口径缺陷。失败返回 (None, None)。"""
    from decimal import Decimal, ROUND_HALF_UP
    SEGS = ["m:0%2Bt:6", "m:0%2Bt:80", "m:0%2Bt:3", "m:1%2Bt:2", "m:1%2Bt:23", "m:1%2Bt:3",
            "m:0%2Bt:81%2Bs:20480"]
    rows = []
    for seg in SEGS:
        pn = 1
        empty_retry = 0
        while pn <= 200:  # 翻页硬上限，防止异常时无限循环
            d = get_json(f"{DELAY}?pn={pn}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f12&fs={seg}"
                         f"&fields=f2,f12,f14,f18&ut={UT}")
            diff = (d.get("data") or {}).get("diff") if d else None
            if not diff:
                # 东财偶发限流会返回空页，此时若直接 break 会丢失后续分页的股票（含跌停股）。
                # 改为退避重试，连续 4 次空页才放弃该板块。
                empty_retry += 1
                if empty_retry >= 4:
                    break
                time.sleep(2)  # 限流时加长退避，提高恢复概率
                continue
            empty_retry = 0
            rows += diff
            if len(diff) < 100:
                break
            pn += 1
            time.sleep(0.1)  # 降低限流概率
    if len(rows) < 4000:  # 快照不完整则放弃（全市场约 5600 只，分页偶发截断时保守放弃）
        return None, None
    seen, uniq = set(), []
    for r in rows:
        if r.get("f12") and r["f12"] not in seen:
            seen.add(r["f12"]); uniq.append(r)

    def ratio_of(code, name):
        # 2026-07-06 新规：沪深主板 ST/*ST 涨跌幅 5%→10%，与主板普通股并轨；
        # 创业板/科创板 ST 仍 ±20%、北交所 ±30%。全市场已无 ±5% 档，按板块判定即可。
        if code.startswith(("30", "68")): return Decimal("0.20")   # 创业板/科创板 ±20%（含 ST）
        if code.startswith(("4", "8", "92")): return Decimal("0.30")  # 北交所 ±30%
        return Decimal("0.10")                                     # 沪深主板 ±10%（含 ST/*ST）

    zt, ld = set(), set()
    for r in uniq:
        code, name = r["f12"], (r.get("f14") or "").replace(" ", "")
        price, prev = r.get("f2"), r.get("f18")
        if not isinstance(price, (int, float)) or not isinstance(prev, (int, float)) or prev <= 0:
            continue
        if name.startswith(("N", "C")) and len(name) <= 3:  # 新股上市初期无涨跌幅限制
            continue
        ratio = ratio_of(code, name)
        q = Decimal("0.01")
        lim_u = float((Decimal(str(prev)) * (1 + ratio)).quantize(q, rounding=ROUND_HALF_UP))
        lim_d = float((Decimal(str(prev)) * (1 - ratio)).quantize(q, rounding=ROUND_HALF_UP))
        # 浮点精确比较可能漏掉边界股（lim 经 Decimal 量化后转 float 与原始 float 有 1e-9 级差异），
        # 用半分钱容差兜底
        if abs(price - lim_u) < 0.005:
            zt.add(code)
        elif abs(price - lim_d) < 0.005:
            ld.add(code)
    return zt, ld

def approx_bucket(fenbu_resp, cond):
    n = 0
    for item in fenbu_resp["data"]["fenbu"]:
        for k, v in item.items():
            if cond(int(k)):
                n += v
    return n

# ---------- 3) 行业板块（东财 push2delay，fs=m:90%2Bt:2） ----------
BOARD_FIELDS = "f3,f12,f14,f62,f128,f136"

def fetch_boards(fid, po):
    url = (f"{DELAY}?pn=1&pz=100&po={po}&np=1&fltt=2&invt=2&fid={fid}"
           f"&fs=m:90%2Bt:2&fields={BOARD_FIELDS}&ut={UT}")
    d = get_json(url)
    if not d:
        return None
    rows = (d.get("data") or {}).get("diff") or []
    return rows or None

def to_f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

def fetch_top5(board_code, po):
    """板块成分股 TOP5：po=1 涨幅前5（领涨）；po=0 跌幅前5（领跌）。过滤退市残留/停牌/无成交量行。"""
    url = (f"{DELAY}?pn=1&pz=6&po={po}&np=1&fltt=2&invt=2&fid=f3"
           f"&fs=b%3A{board_code}&fields=f2,f3,f5,f14,f17,f18&ut={UT}")
    d = get_json(url)
    if not d:
        return []
    rows = (d.get("data") or {}).get("diff") or []
    out = []
    for r in rows:
        pct, vol, name = to_f(r.get("f3")), to_f(r.get("f5")), r.get("f14")
        if pct is None or vol is None or vol <= 0 or not name:
            continue
        # 同向过滤：领涨板块(po=1)只取涨幅>=0、领跌板块(po=0)只取跌幅<=0，避免混入反向股
        if po == 1 and pct < 0:
            continue
        if po == 0 and pct > 0:
            continue
        op = None
        _prev, _open = to_f(r.get("f18")), to_f(r.get("f17"))
        if _prev and _open and _prev > 0 and _open > 0:
            op = round((_open / _prev - 1) * 100, 2)  # 个股开盘涨跌幅
        entry = {"name": name, "changePct": round(pct, 2)}
        if op is not None:
            entry["openPct"] = op
        out.append(entry)
        if len(out) >= 5:
            break
    return out

def _build_sectors_em(up_rows, down_rows):
    def mk(r, po):
        pct = to_f(r.get("f3"))
        if pct is None:
            return None
        item = {"name": r.get("f14"), "pct": round(pct, 2)}
        # tops = 该板块成分股 TOP5（涨板块取涨幅前5，跌板块取跌幅前5）
        if r.get("f12"):
            item["tops"] = fetch_top5(r["f12"], po)
        # 板块开盘涨跌近似 = 成分股今开涨跌幅均值（东财板块级无今开字段），供盘面叙事用
        _ops = [t["openPct"] for t in item.get("tops", []) if isinstance(t, dict) and "openPct" in t]
        if len(_ops) >= 2:
            item["openPct"] = round(sum(_ops) / len(_ops), 2)
        return item
    ups = [x for x in (mk(r, 1) for r in up_rows) if x][:5]
    downs = []
    for r in down_rows:
        if len(downs) >= 5:
            break
        x = mk(r, 0)
        if x:
            downs.append(x)
            time.sleep(1)  # 成分股请求间隔，防限流
    if len(ups) < 3 or len(downs) < 3:
        return None, None
    return ups, downs

# ---------- R93: 新浪行业板块备用源（东财 push2 被 WAF 封锁时兜底） ----------
SINA_BOARD_LIST = "https://vip.stock.finance.sina.com.cn/q/view/newFLJK.php?param=hangye"
SINA_NODE = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.getHQNodeData?page=1&num=40&sort=changepercent&asc={asc}&node={node}")
SINA_REFERER = "https://finance.sina.com.cn"

def curl_referer(url, timeout=15):
    r = subprocess.run(["curl", "-s", "--max-time", str(timeout),
                        "-H", "User-Agent: " + UA, "-H", "Referer: " + SINA_REFERER, url],
                       capture_output=True, timeout=timeout + 10)
    return r.stdout or b""

def fetch_sina_boards():
    """新浪行业板块列表（GBK），返回 {name: {"code": node, "pct": 涨跌幅}}；失败返回 {}。
    字段: code,name,家数,均价,涨跌额,涨跌幅%,总成交量,总成交额,领涨股code,领涨股pct,..."""
    raw = curl_referer(SINA_BOARD_LIST).decode("gbk", errors="replace")
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        return {}
    try:
        obj = json.loads(m.group(0))
    except Exception:
        return {}
    out = {}
    for v in obj.values():
        parts = str(v).split(",")
        if len(parts) < 6:
            continue
        name = parts[1].strip()
        try:
            pct = float(parts[5])
        except (ValueError, IndexError):
            continue
        if name:
            out[name] = {"code": parts[0].strip(), "pct": pct}
    return out

def fetch_sina_node_tops(node, po):
    """新浪板块成分股 TOP5（po=1 涨幅前5 / po=0 跌幅前5），口径同 fetch_top5。失败返回 []。"""
    txt = curl_referer(SINA_NODE.format(asc=0 if po == 1 else 1, node=node))
    txt = txt.decode("utf-8", errors="replace").strip()
    try:
        rows = json.loads(txt)
    except Exception:
        return []
    out = []
    for r in rows if isinstance(rows, list) else []:
        try:
            pct = float(r.get("changepercent"))
            vol = float(r.get("volume") or 0)
        except (TypeError, ValueError):
            continue
        if vol <= 0 or not r.get("name"):
            continue
        if po == 1 and pct < 0:
            continue
        if po == 0 and pct > 0:
            continue
        entry = {"name": r["name"], "changePct": round(pct, 2)}
        try:
            _o, _p = float(r.get("open") or 0), float(r.get("settlement") or 0)
            if _o > 0 and _p > 0:
                entry["openPct"] = round((_o / _p - 1) * 100, 2)
        except Exception:
            pass
        out.append(entry)
        if len(out) >= 5:
            break
    return out

def build_sectors_sina():
    """新浪行业板块口径的领涨/领跌 TOP5（含 tops/openPct）。失败返回 (None, None)。"""
    boards = fetch_sina_boards()
    if len(boards) < 10:
        return None, None
    ranked = sorted(boards.items(), key=lambda kv: -kv[1]["pct"])
    sel = [(n, b, 1) for n, b in ranked[:5]] + [(n, b, 0) for n, b in ranked[-5:]]
    ups, downs = [], []
    for name, b, po in sel:
        item = {"name": name, "pct": round(b["pct"], 2)}
        tops = fetch_sina_node_tops(b["code"], po)
        if tops:
            item["tops"] = tops
            _ops = [t["openPct"] for t in tops if isinstance(t, dict) and "openPct" in t]
            if len(_ops) >= 2:
                item["openPct"] = round(sum(_ops) / len(_ops), 2)
        (ups if po == 1 else downs).append(item)
        time.sleep(0.3)  # 新浪限频保护
    if len(ups) < 3 or len(downs) < 3:
        return None, None
    return ups, downs

# ---------- R97f 方案A：同花顺行业板块（主源，数字准+字段全；云端可达，HTML 解析） ----------
# 用户选定方案 A：全景/异动/TOP 用同花顺行业口径（涨跌幅+净流入+涨跌家数+领涨股），
# 断板池/个股保持申万。多源兜底：同花顺(主) → 东财 push2delay(备) → 新浪(备) → 保留上一轮(R91m)。
# 注意：沙箱出口 IP 被同花顺 Nginx forbidden，故本地跑会落备源；云端自动化 IP 通常可达。
# R100z6：curl_ths_url/curl_ths/parse_ths_industries/fetch_ths_industries 收口到 common（单一来源）。
curl_ths_url = ths_get

def fetch_ths_tops(ths_code, po, timeout=15):
    """同花顺行业详情页成分股 TOP5（R98d）：po=1 领涨（详情页默认按涨跌幅 desc）、
    po=0 领跌（/order/asc/）。解析 m-pager-table 行（列：0序号 1代码 2名称 3现价 4涨跌幅）。
    反爬跳转页约 412 字节，用长度阈值过滤。失败返回 []（调用方回退单条领涨股）。
    注意：成分股含创业板/北交所（如实展示板块构成，非四类标的池，不受 60/00 硬约束）。"""
    if not ths_code:
        return []
    url = (f"https://q.10jqka.com.cn/thshy/detail/order/asc/page/1/code/{ths_code}/"
           if po == 0 else
           f"https://q.10jqka.com.cn/thshy/detail/code/{ths_code}/")
    try:
        r = subprocess.run(["curl", "-s", "--max-time", str(timeout),
                            "-H", "User-Agent: " + UA,
                            "-H", "Referer: " + THS_REFERER,
                            "-H", "Accept-Language: zh-CN,zh;q=0.9",
                            url], capture_output=True, timeout=timeout + 10)
        raw = r.stdout or b""
    except Exception:
        return []
    if len(raw) < 5000:
        return []
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("gbk", errors="replace")
    i = text.find("m-pager-table")
    if i < 0:
        return []
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", text[i:i + 12000], re.S)
    out = []
    for row in rows:
        tds = [re.sub(r"<[^>]+>", "", t).strip()
               for t in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(tds) < 5 or not re.fullmatch(r"\d{6}", tds[1] or ""):
            continue
        try:
            pct = float(tds[4].replace("%", ""))
        except Exception:
            continue
        if not tds[2]:
            continue
        # 同向过滤：领涨页只取涨幅>=0、领跌页只取跌幅<=0，避免混入反向股
        if po == 1 and pct < 0:
            continue
        if po == 0 and pct > 0:
            continue
        # R98i：带 code——前端 tops 芯片点击直接拿代码取K线，免 smartbox 反查（峆一药业等冷门名反查会失败）
        out.append({"name": tds[2], "code": tds[1], "changePct": round(pct, 2)})
        if len(out) >= 5:
            break
    return out

def enrich_ths_tops(ups, downs, gap=0.8):
    """为同花顺口径的领涨/领跌板块逐个拉取成分股 TOP5（R98d）。
    成功则覆盖单条领涨股 tops；失败保留原 tops（单条领涨股），不阻塞。"""
    jobs = [(u, 1) for u in (ups or [])] + [(d, 0) for d in (downs or [])]
    ok = 0
    for idx, (it, po) in enumerate(jobs):
        t5 = fetch_ths_tops(it.get("thsCode"), po)
        if t5:
            it["tops"] = t5
            ok += 1
        if idx < len(jobs) - 1:
            time.sleep(gap)
    print(f"[info] 同花顺成分股 TOP5 拉取：{ok}/{len(jobs)} 个板块成功")

def _zt_threshold(code):
    """按代码前缀取涨停幅度阈值：主板 10%、创业/科创 20%、北交 30%（R98h）。
    用于从涨幅近似判定涨停（>=阈值即视为涨停，误差 <=0.1 个百分点）。"""
    c = str(code or "")
    if c.startswith(("300", "301", "688", "689")):
        return 19.9
    if c.startswith(("43", "82", "83", "87", "88", "92")):
        return 29.9
    return 9.9

def fetch_ths_board_stats(ths_code, timeout=15):
    """R98h：单板块富化 {ztCount, pct5}。
    ztCount=板块详情页涨跌幅降序首页中涨停家数（涨幅>=该股阈值即计入，降序遇首个低于阈值即停；
    首页 21 行，涨停股必然在列；极端日单板块 >21 只涨停会低估，属可接受近似）。
    pct5=近5个交易日累计涨幅（板块日K close[-1]/close[-6]-1；K线不足6根时用首根兜底）。
    任一失败字段留 None（前端显示 --），绝不抛错。"""
    res = {"ztCount": None, "pct5": None}
    if not ths_code:
        return res
    # 1) 涨停数：详情页降序首页
    try:
        raw = curl_ths_url(
            f"https://q.10jqka.com.cn/thshy/detail/order/desc/page/1/code/{ths_code}/",
            timeout=timeout)
        if len(raw) >= 5000:
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("gbk", errors="replace")
            i = text.find("m-pager-table")
            if i >= 0:
                zt = 0
                for row in re.findall(r"<tr[^>]*>(.*?)</tr>", text[i:i + 12000], re.S):
                    tds = [re.sub(r"<[^>]+>", "", t).strip()
                           for t in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
                    if len(tds) < 5 or not re.fullmatch(r"\d{6}", tds[1] or ""):
                        continue
                    try:
                        pct = float(tds[4].replace("%", ""))
                    except Exception:
                        continue
                    if pct >= _zt_threshold(tds[1]):
                        zt += 1
                    else:
                        break  # 降序排列，低于阈值即可停止
                res["ztCount"] = zt
    except Exception:
        pass
    # 2) 近5日涨幅：板块日K线（d.10jqka CDN，与 check_duanban 板块K线同源）
    try:
        r = subprocess.run(["curl", "-s", "--max-time", str(timeout),
                            "-H", "User-Agent: " + UA,
                            f"https://d.10jqka.com.cn/v4/line/bk_{ths_code}/01/last.js"],
                           capture_output=True, timeout=timeout + 10)
        m = re.search(r"\((\{.*\})\)", (r.stdout or b"").decode("utf-8", errors="replace"))
        if m:
            d = json.loads(m.group(1))
            closes = []
            for bar in (d.get("data") or "").split(";"):
                p = bar.split(",")
                if len(p) >= 5:
                    try:
                        closes.append(float(p[4]))
                    except Exception:
                        pass
            if len(closes) >= 6 and closes[-6] > 0:
                res["pct5"] = round((closes[-1] / closes[-6] - 1) * 100, 2)
            elif len(closes) >= 2 and closes[0] > 0:
                res["pct5"] = round((closes[-1] / closes[0] - 1) * 100, 2)
    except Exception:
        pass
    return res

def enrich_boards_full(all_b, deadline=None):
    """R98h：为 allBoards 全部板块并行补 ztCount/pct5（3 线程 + 全局时间预算）。
    预算默认 240s（环境变量 THS_ENRICH_DEADLINE 可覆盖），超时未完成板块字段留空。
    单板块失败留 None 不影响整体；本函数自身不抛错（调用方再兜一层）。"""
    if not all_b:
        return
    if deadline is None:
        deadline = float(os.environ.get("THS_ENRICH_DEADLINE") or 240)
    t0 = time.time()
    targets = [b for b in all_b if b.get("code")]
    def _job(b):
        time.sleep(random.uniform(0.1, 0.4))  # 轻微抖动降反爬风险
        st = fetch_ths_board_stats(b["code"])
        b["ztCount"] = st["ztCount"]
        b["pct5"] = st["pct5"]
    done = 0
    try:
        with ThreadPoolExecutor(max_workers=3) as exe:
            futs = [exe.submit(_job, b) for b in targets]
            for fut in as_completed(futs, timeout=deadline):
                try:
                    fut.result()
                    done += 1
                except Exception:
                    pass
    except FutTimeout:
        print(f"[warn] allBoards 富化超时（预算 {deadline}s），未完成板块涨停数/近5日留空")
    print(f"[info] allBoards 富化（涨停数/近5日）：{done}/{len(targets)} 个板块成功，"
          f"耗时 {round(time.time() - t0, 1)}s")

def _ths_to_item(x):
    it = {"name": x["name"], "pct": x["pct"], "thsCode": x["code"]}
    if x.get("lead"):
        it["tops"] = [{"name": x["lead"], "changePct": x["leadPct"] if x["leadPct"] is not None else 0}]
    if x.get("netInflow") is not None:
        it["netInflow"] = x["netInflow"]
    if x.get("up") is not None:
        it["upCount"] = x["up"]
    if x.get("down") is not None:
        it["downCount"] = x["down"]
    return it

def _pick6(rows):
    """从原始排行行里取第 6 名（前 5 已展示，第 6 名即「被截断的第一名」），
    供前端标注「第 6 名被谁顶掉」。rows 元素支持 dict(f14/f3) 或 (name,pct)。"""
    if not rows or len(rows) < 6:
        return None
    r = rows[5]
    if isinstance(r, dict):
        nm, pct = r.get("f14") or r.get("name"), (to_f(r.get("f3")) if "f3" in r else r.get("pct"))
    elif isinstance(r, (list, tuple)) and len(r) >= 2:
        nm, pct = r[0], r[1]
    else:
        return None
    if not nm or pct is None:
        return None
    return {"name": nm, "pct": round(float(pct), 2)}


def _annotate_ranks(ups, downs):
    """给 TOP5 条目打 rank（1..5），供前端标「第 N 名」。"""
    for i, s in enumerate(ups or [], 1):
        if isinstance(s, dict):
            s["rank"] = i
    for i, s in enumerate(downs or [], 1):
        if isinstance(s, dict):
            s["rank"] = i


def build_sectors_unified(prev_up, prev_down, prev_all, ths_list=None):
    """行业板块统一构建：同花顺(主)→东财push2delay(备)→新浪(备)→保留上一轮(R91m)。
    返回 (sectorsUp, sectorsDown, allBoards, source, cut)；source∈{ths,em,sina,prev}。
    cut = {"basis": 排序口径说明, "poolN": 参与排序的板块数, "up6"/"down6": 第 6 名（被截断的第一名）}。
    ths_list: 可选预取的同花顺行业列表（避免重复请求）。"""
    # 1) 同花顺主源
    ths = ths_list if ths_list is not None else fetch_ths_industries()
    if len(ths) >= 10:
        ranked = sorted(ths, key=lambda x: -x["pct"])
        asc = sorted(ths, key=lambda x: x["pct"])
        ups = [_ths_to_item(x) for x in ranked[:5]]
        downs = [_ths_to_item(x) for x in asc[:5]]
        _annotate_ranks(ups, downs)
        cut = {"basis": "同花顺行业一级行业按当日涨跌幅降序",
               "poolN": len(ths),
               "up6": ({"name": ranked[5]["name"], "pct": ranked[5]["pct"]} if len(ranked) > 5 else None),
               "down6": ({"name": asc[5]["name"], "pct": asc[5]["pct"]} if len(asc) > 5 else None)}
        # R98d：领涨/领跌板块补齐成分股 TOP5（详情页 desc/asc），失败保留单条领涨股
        enrich_ths_tops(ups, downs)
        all_b = [{"code": x["code"], "name": x["name"], "pct": x["pct"],
                  "netInflow": x["netInflow"], "upCount": x["up"], "downCount": x["down"],
                  "lead": x.get("lead"), "leadPct": x.get("leadPct")}
                 for x in ths]
        # R98h：全板块富化（涨停数 ztCount / 近5日涨幅 pct5），失败字段留空不阻塞主流程
        try:
            enrich_boards_full(all_b)
        except Exception as _e:
            print(f"[warn] allBoards 富化异常（保留基础字段）：{_e}")
        # 2026-12-27：同花顺 K 线被封 → pct5 全空；东财 f109（5日）兜底 + 每条挂 em 代码
        try:
            _n_em, _n_pct = fill_boards_em_pct5(all_b)
            if _n_pct:
                print(f"[info] allBoards 5日涨幅：东财 f109 兜底补齐 {_n_pct}/{len(all_b)} 条（em 代码 {_n_em} 条）")
        except Exception as _e:
            print(f"[warn] allBoards 东财 pct5 兜底异常（跳过）：{_e}")
        print(f"[info] 行业板块主源=同花顺（{len(ths)} 个行业）")
        return ups, downs, all_b, "ths", cut
    # 2) 东财 push2delay 备源（原有逻辑）
    print("[info] 同花顺不可达/不足，回退东财 push2delay 行业板块")
    up_rows = fetch_boards("f3", 1)
    time.sleep(1)
    down_rows = fetch_boards("f3", 0)
    if up_rows and down_rows:
        r = _build_sectors_em(up_rows, down_rows)
        if r[0] is not None and r[1] is not None:
            all_b = build_all_boards()
            if all_b:
                _annotate_ranks(r[0], r[1])
                cut = {"basis": "东财行业板块按当日涨跌幅降序", "poolN": len(all_b),
                       "up6": _pick6(up_rows), "down6": _pick6(down_rows)}
                return r[0], r[1], all_b, "em", cut
    # 3) 新浪备源
    r2 = build_sectors_sina()
    if r2[0] is not None and r2[1] is not None:
        sb = fetch_sina_boards()
        all_b = [{"code": (b.get("code") or n), "name": n, "pct": round(b["pct"], 2)}
                 for n, b in sb.items() if isinstance(b, dict) and b.get("pct") is not None][:120]
        _annotate_ranks(r2[0], r2[1])
        _srt = sorted(all_b, key=lambda x: -x["pct"])
        cut = {"basis": "新浪行业板块按当日涨跌幅降序", "poolN": len(_srt),
               "up6": (_srt[5] if len(_srt) > 5 else None),
               "down6": (_srt[-6] if len(_srt) > 5 else None)}
        print(f"[info] 行业板块回退新浪口径（{len(all_b)} 个板块）")
        return r2[0], r2[1], all_b, "sina", cut
    # 4) 保留上一轮（R91m）
    print("[warn] 行业板块全部源失败，保留上一轮数据")
    return (prev_up or []), (prev_down or []), (prev_all or []), "prev", None



# ---------- R99h: 板块异动胶囊内嵌板块日K线（同花顺行业口径，供前端弹窗直读） ----------
def fetch_ths_board_kline(ths_code, days=30):
    """同花顺行业板块近 N 根日K线（与 check_duanban.fetch_ths_kline_full 同源）。
    返回 [[date, open, close, high, low, volume], ...] 或 None。失败不阻塞主流程。"""
    if not ths_code:
        return None
    url = f"https://d.10jqka.com.cn/v4/line/bk_{ths_code}/01/last.js"
    try:
        r = subprocess.run(["curl", "-s", "--max-time", "15",
                            "-H", "User-Agent: Mozilla/5.0",
                            "-H", "Referer: https://q.10jqka.com.cn/", url],
                           capture_output=True, timeout=25)
        raw = (r.stdout or b"").decode("utf-8", errors="replace")
    except Exception:
        return None
    m = re.search(r"\((\{.*\})\)", raw)
    if not m:
        return None
    try:
        d = json.loads(m.group(1))
    except Exception:
        return None
    bars = str(d.get("data") or "").split(";")
    out = []
    for bar in bars:
        parts = bar.split(",")
        if len(parts) < 6:
            continue
        day = parts[0]
        if len(day) == 8:
            day = f"{day[:4]}-{day[4:6]}-{day[6:]}"
        try:
            out.append([day, float(parts[1]), float(parts[4]),
                        float(parts[2]), float(parts[3]), float(parts[5])])
        except Exception:
            continue
    if len(out) < 2:
        return None
    return out[-days:]


# ---------- 2026-12-27：东财行业板块兜底（同花顺 K 线站 d.10jqka 被封后） ----------
# 背景：同花顺是行业名单 / 当日涨幅的主源，但它的日K（d.10jqka.com.cn）自 12-24 起返回 403：
#   ① sectorsUp/sectorsDown 的 kline 停在上一交易日（旧实现「已有 kline 就跳过」，陈旧值一直留任）；
#   ② allBoards.pct5（5 日累计涨幅）全空 → board_life 只能拿今日涨幅冒充 5 日，生命周期判错档。
# 这里用东财行业板块（m:90+t:2）补：f109 = 5 日涨跌幅（口径见 check_duanban._em_board_clist_all：
# f109 是 5 日、f127 是 3 日），日K 走 push2his（与 topBoards 同源同口径），`em` 字段存东财板块代码供前端兜底。
EM_CLIST_URL = "https://push2.eastmoney.com/api/qt/clist/get"
EM_HIS_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
EM_UT_TOKEN = "fa5c3db4f1ca16c5b6e3b9a3f3ae3dfa"
_EM_IND_INDEX = None  # {"by_code": {...}, "by_norm": {...}}，一次运行只拉一次


def _norm_ind_name(name):
    return re.sub(r"[ⅡⅢⅠ\s]", "", str(name or "")).strip()


def _industry_em_alias():
    """同花顺行业名 → 东财行业板块代码（industry_em_map.json，18 个别名；缺文件返回 {}）。"""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "industry_em_map.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001 —— 缺/坏映射文件时退回按名称匹配，不影响主流程
        return {}


def _em_industry_index(force=False):
    """东财行业板块目录（代码 / 名称 / f109 5日）→ {by_code, by_norm}；失败返回 None。"""
    global _EM_IND_INDEX
    if _EM_IND_INDEX is not None and not force:
        return _EM_IND_INDEX
    rows = []
    for pn in range(1, 6):
        url = (f"{EM_CLIST_URL}?pn={pn}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3"
               f"&fs=m%3A90%2Bt%3A2&fields=f12,f14,f3,f109&ut={EM_UT_TOKEN}")
        j = get_json(url, retries=1, gap=2)
        diff = ((j or {}).get("data") or {}).get("diff") or []
        if not diff:
            break
        for r in diff:
            try:
                rows.append({"code": str(r.get("f12") or ""), "name": str(r.get("f14") or ""),
                             "pct": round(float(r.get("f3")), 2),
                             "pct5": round(float(r.get("f109")), 2)})
            except (TypeError, ValueError):  # noqa: BLE001 —— 单条脏数据跳过，不影响其余板块
                continue
        if len(diff) < 100:
            break
        time.sleep(0.2)
    if not rows:
        return None
    by_code = {r["code"]: r for r in rows}
    by_norm = {}
    for r in rows:
        by_norm.setdefault(_norm_ind_name(r["name"]), []).append(r)
    _EM_IND_INDEX = {"by_code": by_code, "by_norm": by_norm}
    return _EM_IND_INDEX


def _em_board_for(ths_name, idx=None, alias=None):
    """同花顺行业名 → 东财行业板块条目 {code,name,pct5}；匹配不到返回 None。
    匹配顺序与 check_duanban.fetch_top_boards 一致：别名表 → 去 Ⅱ/Ⅲ 后缀同名（优先无后缀 → Ⅱ → Ⅲ）。"""
    idx = idx or _em_industry_index()
    if not idx:
        return None
    alias = alias if alias is not None else _industry_em_alias()
    row = idx["by_code"].get(alias.get(str(ths_name), ""))
    if row is None:
        cand = idx["by_norm"].get(_norm_ind_name(ths_name)) or []
        if cand:
            cand = sorted(cand, key=lambda r: (r["name"].endswith("Ⅲ"),
                                               r["name"].endswith("Ⅱ"), len(r["name"])))
            row = cand[0]
    return row


def fetch_em_board_kline(bk_code, days=30):
    """东财行业/概念板块日 K → [[day, open, close, high, low, volume], ...]（与 THS 输出同格式）。失败 None。"""
    if not bk_code:
        return None
    url = (f"{EM_HIS_URL}?secid=90.{bk_code}&fields1=f1,f2,f3"
           f"&fields2=f51,f52,f53,f54,f55,f56&klt=101&fqt=0&beg=0&end=20500101&ut={EM_UT_TOKEN}")
    j = get_json(url, retries=1, gap=2)
    kls = ((j or {}).get("data") or {}).get("klines") or []
    out = []
    for x in kls:
        p = str(x).split(",")
        if len(p) < 6:
            continue
        try:
            out.append([p[0], float(p[1]), float(p[2]), float(p[3]), float(p[4]), float(p[5])])
        except (TypeError, ValueError):  # noqa: BLE001 —— 单根脏K线跳过，不影响其余
            continue
    return out[-days:] if len(out) >= 2 else None


def fill_boards_em_pct5(all_b):
    """allBoards 补东财兜底：① 每条挂 `em`（东财行业代码，前端板块K线弹窗的东财 JSONP 兜底用）；
    ② pct5 为空时用东财 f109（5日涨跌幅）补。返回 (挂上 em 的条数, 补了 pct5 的条数)。"""
    if not all_b:
        return 0, 0
    idx = _em_industry_index()
    if not idx:
        return 0, 0
    alias = _industry_em_alias()
    n_em = n_pct = 0
    for b in all_b:
        if not isinstance(b, dict) or not b.get("name"):
            continue
        row = _em_board_for(b["name"], idx, alias)
        if not row:
            continue
        b["em"] = row["code"]
        n_em += 1
        if b.get("pct5") is None and row.get("pct5") is not None:
            b["pct5"] = row["pct5"]
            n_pct += 1
    return n_em, n_pct


def attach_sector_klines(sectors_up, sectors_down, trade_date=None):
    """给 sectorsUp/sectorsDown 各条目附 kline（30根日K）。
    2026-12-27：判据从「没有 kline 才抓」改成「没有、或最后一根不是本交易日就重抓」——
    同花顺 K 线站被封后，旧实现把 12-24 的陈旧 K 线当成有效值一直留在 12-25 的数据里。
    取数顺序：同花顺日K（末根 == 交易日才算数）→ 东财行业板块日K → 都不行：去掉陈旧内嵌 K 线、
    挂 `em` 代码（前端走东财 JSONP 兜底；取不到则弹窗如实提示暂不可用）。"""
    td = trade_date or datetime.now(TZ8).strftime("%Y-%m-%d")
    idx = None
    alias = None
    n_ths = n_em = n_drop = 0
    for s in (sectors_up or []) + (sectors_down or []):
        if not isinstance(s, dict) or not s.get("thsCode"):
            continue
        kl = s.get("kline")
        if kl and str(kl[-1][0]) == td:
            n_ths += 1
            continue
        new_kl = fetch_ths_board_kline(s["thsCode"])
        if new_kl and str(new_kl[-1][0]) == td:
            s["kline"] = new_kl
            n_ths += 1
            continue
        if idx is None:
            idx = _em_industry_index()
            alias = _industry_em_alias()
        row = _em_board_for(s.get("name") or "", idx, alias) if idx else None
        em_kl = fetch_em_board_kline(row["code"]) if row else None
        if em_kl and str(em_kl[-1][0]) == td:
            s["kline"] = em_kl
            s["em"] = row["code"]
            n_em += 1
            continue
        if kl:
            s.pop("kline", None)
            n_drop += 1
        if row:
            s["em"] = row["code"]
    print(f"[info] 板块K线内嵌：同花顺/已有 {n_ths} 条 · 东财兜底 {n_em} 条 · 无源移除陈旧 {n_drop} 条")

# ---------- R97g: 同花顺涨停池/连板/资金流（替代东财，除断板池 topBoards 外全换同花顺） ----------
# R100z6：curl_ths_json 收口到 common.ths_json（本文件调用保持 datacenterph Referer 不变）；
# THS_DATACENTER_REFERER 已自 common 导入。curl_ths_html 仅本文件使用，保留。
THS_LIMITUP_API = "https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool"
THS_FUND_URL = "https://data.10jqka.com.cn/funds/hyzjl/"
THS_FUND_REFERER = "https://data.10jqka.com.cn/"

def curl_ths_json(url, timeout=20):
    return ths_json(url, timeout=timeout, referer=THS_DATACENTER_REFERER)

def curl_ths_html(url, referer, timeout=20):
    r = subprocess.run(["curl", "-s", "--max-time", str(timeout),
                       "-H", "User-Agent: " + UA,
                       "-H", "Referer: " + referer, url],
                      capture_output=True, timeout=timeout + 10)
    raw = r.stdout or b""
    try:
        return raw.decode("gbk", errors="replace")
    except Exception:
        return raw.decode("utf-8", errors="replace")

def _ths_lbc_of(item):
    """从 high_days_value 解连板板数：高 16 位=涨停板数（65537=首板,196611=3天3板,458761=9天7板）。"""
    v = item.get("high_days_value") or 0
    try:
        lbc = (int(v) >> 16) & 0xFFFF
    except Exception:
        lbc = 0
    if lbc <= 0:  # 兜底：从 high_days 文本解析
        s = str(item.get("high_days") or "")
        m = re.search(r"(\d+)\s*连板", s)
        if m:
            lbc = int(m.group(1))
        elif "首板" in s:
            lbc = 1
        else:
            lbc = 1
    return lbc

# ---------------- R100z157：主板口径 + 连板 hybk 兜底 ----------------
MAIN_BOARD_PREFIX = ("60", "00")


def is_main_board(code):
    """沪深主板判定（60/00），与 validate_stocks.py 第 4 条硬约束同口径。
    禁：688/689（科创）、300/301/302（创业）、4/8/92（北交）、200/900（B股）。"""
    c = str(code or "").strip()
    return len(c) == 6 and c.startswith(MAIN_BOARD_PREFIX)


# 申万名 → 同花顺一级（只收「同名不同写法」与 4 字截断，语义归并与
# check_duanban.SPECIAL / timing_plan.FIX 保持同源；改这里要三处一起看）
_HYBK_FIX = {
    "游戏Ⅱ": "游戏", "影视院线Ⅱ": "影视院线", "广告营销Ⅱ": "文化传媒",
    "水泥": "建筑材料", "水泥制造": "建筑材料", "玻璃玻纤": "建筑材料",
    "炼化及贸": "石油加工贸易", "炼化及贸易": "石油加工贸易",
    "汽车零部": "汽车零部件", "光学光电": "光学光电子",
    "塑料": "塑料制品", "橡胶": "橡胶制品", "电子化学": "电子化学品",
    "非金属材": "非金属材料", "互联网电": "互联网电商",
    "汽车服务": "汽车服务及其他", "饲料": "养殖业", "林业": "种植业与林业",
    "专业工程": "建筑装饰", "装修装饰": "建筑装饰", "基础建设": "建筑装饰",
    "航空装备": "军工装备", "航天装备": "军工装备", "地面兵装": "军工装备",
    "出版": "文化传媒", "电视广播": "文化传媒", "数字媒体": "文化传媒",
    "酒店餐饮": "旅游及酒店", "旅游及景区": "旅游及酒店",
    "一般零售": "零售", "调味发酵": "食品加工制造", "休闲食品": "食品加工制造",
    "饮料乳品": "饮料制造", "普钢": "钢铁", "特钢": "钢铁", "焦炭": "煤炭开采加工",
}


def clean_hybk(name):
    """连板 hybk 归一：去申万 Ⅱ/Ⅲ 分级后缀，再按 _HYBK_FIX 补全为同花顺一级名。"""
    import re as _re
    s = str(name or "").strip()
    if not s:
        return s
    if s in _HYBK_FIX:
        return _HYBK_FIX[s]
    base = _re.sub(r"[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+$", "", s)
    return _HYBK_FIX.get(base, base)


_sector_map_cache = {}


def load_sector_map_fallback():
    """读 data.js 的 sectorMap（个股代码→同花顺行业名，embed_klines.py 产出）作 hybk 兜底。
    只在东财涨停池 hybk 未命中时才查；读失败返回 {}（不阻塞连板产出）。进程内缓存。"""
    if _sector_map_cache:
        return _sector_map_cache
    try:
        from common import load_dashboard_data
        D = load_dashboard_data(BASE) or {}
        sm = D.get("sectorMap") or {}
        if isinstance(sm, dict):
            _sector_map_cache.update({str(k): str(v) for k, v in sm.items() if v})
    except Exception as e:
        print("[warn] sectorMap 兜底读取失败（连板 hybk 可能留空）：" + str(e))
    return _sector_map_cache


def fetch_ths_limit_up(date=None):
    """同花顺涨停池 JSON。返回 (items, total)；失败返回 (None, None)。
    items: [{code,name,pct,lbc,reason,high_days,open_num,limit_up_type,hybk}]。"""
    if date is None:
        date = datetime.now(TZ8).strftime("%Y%m%d")
    d = curl_ths_json(f"{THS_LIMITUP_API}?page=1&limit=200&field=199112,10,9001,330323,330324,330325,9002,330329,133971"
                      f"&filter=HS,GEM2STAR&order_field=330324&order_type=0&date={date}")
    if not d or d.get("status_code") not in (0, None) or not (d.get("data") or {}).get("info"):
        return None, None
    info = d["data"]["info"]
    total = ((d.get("data") or {}).get("page") or {}).get("total", len(info))
    out = []
    for it in info:
        code = str(it.get("code") or "")
        if not code:
            continue
        pct = it.get("change_rate")
        try:
            pct = float(pct) if pct not in (None, "") else 0
        except Exception:
            pct = 0
        out.append({
            "code": code,
            "name": str(it.get("name") or ""),
            "pct": pct,
            "lbc": _ths_lbc_of(it),
            "reason": str(it.get("reason_type") or "").strip(),
            "high_days": str(it.get("high_days") or ""),
            "open_num": it.get("open_num"),
            "limit_up_type": str(it.get("limit_up_type") or ""),
            # R100z157：THS 涨停池不含行业字段（field 参数里没有），先留 None，
            # 由 fetch_ths_lianban 按 code 用东财 hybk / sectorMap 回填。别在这里硬写空值后就算完。
            "hybk": None,
        })
    return out, total

def fetch_ths_lianban(date=None):
    """连板梯队：同花顺涨停池中 lbc>=2 的**沪深主板**标的，按 lbc 降序、pct 降序。失败返回 None。
    R100z5e：THS high_days_value 高16位是「X天Y板」的**累计板数**而非连板数，断续板会虚高
    （实证：澳弘电子 2026-09-29 12天8板 → 旧解码 lbc=8，真实连板=1——9/28 跌停断档、
    当日首板）。用东财涨停池 lbc（标准连板数）按 code 覆写后**重过滤 lbc>=2 + 重排序**；
    东财池失败（None）时保留 THS 解码值并在日志打 [warn]（此时断续板仍可能虚标）。

    R100z157（用户拍板「连板只留主板」）：
      ① **主板过滤下沉到本函数**——旧实现只过滤 lbc>=2，导致 301313 凡拓数创（创业板 20cm，
         2 连板）混进 ashare.lianban，与 validate_stocks 第 4 条「只许 60/00」硬约束打架，
         且是「既没过滤也没豁免」的灰色地带。现与全站口径统一：只留 60/00。
      ② **hybk（板块归类）回填**——旧实现 fetch_ths_limit_up 里写死 `"hybk": None`，
         前端 stkSecOf 拿不到 → 连板弹窗无板块徽章、题材聚合失效。现按 code 从东财涨停池
         回填（东财自带 hybk），东财不可达时用 data.js 的 sectorMap（个股→同花顺行业）兜底。
    """
    items, _ = fetch_ths_limit_up(date)
    if items is None:
        return None
    lb = [x for x in items if (x.get("lbc") or 1) >= 2]
    em_pool = fetch_zt_pool_raw(date)
    em_map = {}
    em_hy = {}
    em_fund = {}
    if em_pool:
        for p in em_pool:
            try:
                c = str(p.get("c"))
                em_map[c] = int(p.get("lbc") or 1)
                h = str(p.get("hybk") or "").strip()
                if h:
                    em_hy[c] = h
                if p.get("fund") is not None:
                    em_fund[c] = p.get("fund")
            except Exception:
                continue
    if em_map:
        for x in lb:
            c = str(x.get("code") or "")
            if c in em_map:
                x["lbc"] = em_map[c]
    elif em_pool is None:
        print("[warn] 东财涨停池不可达，连板数保留THS「X天Y板」累计板数解码（断续板可能虚标）")
    _n_before = len(lb)
    lb = [x for x in lb if (x.get("lbc") or 1) >= 2 and is_main_board(x.get("code"))]
    _dropped = _n_before - len(lb)
    if _dropped > 0:
        print(f"[info] 连板梯队剔除 {_dropped} 只非沪深主板标的（创业板/科创/北交，R100z157 口径）")
    # hybk 回填（东财优先 → sectorMap 兜底）；缺数据时留空串，前端按无徽章降级处理
    if any(not x.get("hybk") for x in lb):
        sm = load_sector_map_fallback()
    else:
        sm = {}
    for x in lb:
        if x.get("hybk"):
            continue
        c = str(x.get("code") or "")
        x["hybk"] = em_hy.get(c) or sm.get(c) or ""
    _missing = sum(1 for x in lb if not x.get("hybk"))
    if _missing:
        print(f"[warn] 仍有 {_missing}/{len(lb)} 只连板标的板块归类缺失（东财 hybk 与 sectorMap 均未命中）")
    # R100z343（2026-11-16）：东财涨停池的 hybk 是**申万**名（带 Ⅱ/Ⅲ 分级后缀或 4 字截断），
    # 而全站板块口径是同花顺 90 一级。不归一就会出现同一张页面里连板卡写「游戏Ⅱ」「水泥」
    # 「炼化及贸」、行业全景写「游戏」「建筑材料」「石油加工贸易」，读者以为是不同板块。
    for x in lb:
        if x.get("hybk"):
            x["hybk"] = clean_hybk(x["hybk"])
    # 封单资金（东财 fund，单位元）一并回填——弹窗「封单资金」此前恒为空
    for x in lb:
        if x.get("fund") in (None, ""):
            x["fund"] = em_fund.get(str(x.get("code") or ""))
    lb.sort(key=lambda x: (-(x["lbc"] or 1), -fpct_of(x)))

    # ---------------- R100z157：连板角色 / 情绪阶段结构化 ----------------
    # 用户问「连板逻辑、资金情绪、炒作风格是否分析透彻」——此前这三项只存在于 AI 写的 story
    # 文本里，不可排序、不可聚合、无法追问「谁是龙头」。这里补两个**确定性**字段
    # （AI 只保留语义复核，不给判定权）：
    #   role  龙头/卡位/跟风：最高板梯队里封单资金最大者为龙头，其余同梯队为卡位，低板为跟风
    #   phase 一致/换手/分歧：按当日开板次数 open_num（0 = 封板一致，1~2 = 换手，≥3 = 分歧）
    # ⚠️ 字段名刻意不用 sentiment——该名在全站已被 duanban 占用为 bull/bear/neutral，
    #    复用会污染前端 stkSentiment 的方向判定（连板没有方向语义）。
    def _fund_of(x):
        try:
            return float(em_fund.get(str(x.get("code") or "")))
        except Exception:
            return -1.0

    _top_lbc = lb[0]["lbc"] if lb else 0
    _top = [x for x in lb if (x.get("lbc") or 1) == _top_lbc]
    _second = [x for x in lb if (x.get("lbc") or 1) == _top_lbc - 1]
    _top_sorted = sorted(_top, key=_fund_of, reverse=True)
    _role_map = {}
    for i, x in enumerate(_top_sorted):
        _role_map[id(x)] = "龙头" if i == 0 else "卡位"
    # 最高板只有 1 只（常见）时，卡位从次高板梯队里按封单资金取前 2——否则「卡位」永远不出现
    if len(_top) < 2:
        for x in sorted(_second, key=_fund_of, reverse=True)[:2]:
            _role_map[id(x)] = "卡位"
    for x in lb:
        x["role"] = _role_map.get(id(x), "跟风")
        try:
            _on = int(x.get("open_num"))
        except Exception:
            _on = None
        if _on is not None:
            x["phase"] = "一致" if _on == 0 else ("换手" if _on <= 2 else "分歧")
        else:
            # 无开板次数（常见于同花顺缺字段）时用形态兜底：一字板=封板一致，T字/换手板=换手
            _typ = str(x.get("limit_up_type") or "")
            x["phase"] = ("一致" if "一字" in _typ else
                          ("换手" if ("T字" in _typ or "换手" in _typ) else ""))
    _roles = {}
    for x in lb:
        _roles[x.get("role") or "—"] = _roles.get(x.get("role") or "—", 0) + 1
    print("[info] 连板角色：" + "、".join(f"{k}{v}只" for k, v in _roles.items()))
    return lb

def fetch_ths_funds():
    """同花顺行业资金流（hyzjl，GBK 服务端渲染）。返回 (fundIn, fundOut) 各 TOP3 [{name,value}]；失败 (None,None)。
    列序：序号(0)/行业(1)/行业指数(2)/涨跌幅(3)/流入(4)/流出(5)/净额(6)/公司家数(7)/领涨股(8)/领涨股涨跌幅(9)/当前价(10)；
    净额(亿)=列6=主力净流入。"""
    html = curl_ths_html(THS_FUND_URL, THS_FUND_REFERER)
    if not html:
        return None, None
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)
    data = []
    for row in rows:
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 7:
            continue
        name = cells[1]
        if not name or not re.search(r"[\u4e00-\u9fa5]", name):
            continue
        def _f(s):
            s = s.replace("%", "").replace("亿", "").replace(",", "").strip()
            try:
                return float(s)
            except Exception:
                return None
        net = _f(cells[6])
        if net is None:
            continue
        pct = _f(cells[3])
        data.append({"name": name, "value": round(net, 2), "pct": pct})
    if len(data) < 5:
        return None, None
    data.sort(key=lambda x: -x["value"])
    ins = data[:3]
    data.sort(key=lambda x: x["value"])
    outs = data[:3]
    return ins, outs

def fetch_dt_count(date):
    """R98j：东财跌停池家数（getTopicDTPool 的 tc 字段；剔除 ST，与涨停池同口径）。
    同花顺无公开跌停接口，此为跌停数主源；失败返回 None。"""
    d = get_json(f"{EX}/getTopicDTPool?ut={UT_ZT}&dpt=wz.ztzt&Pageindex=0&pagesize=600&sort=fund%3Aasc&date={date}")
    if not d:
        return None
    try:
        tc = (d.get("data") or {}).get("tc")
        return int(tc) if tc is not None else None
    except Exception:
        return None


def build_breadth_ths(ths_list=None, prev_breadth=None, date=None, notes=None):
    """同花顺口径涨跌家数：行业页 up/down 家数求和（含 ST，与东财剔除 ST 口径不同）。
    R98j：涨停数=同花顺涨停池 total（失败→东财涨停池 tc 兜底）；
    跌停数=东财跌停池 tc（同花顺无源；东财也失败才沿用上一轮）。
    返回 dict 或 None。"""
    if ths_list is None:
        ths_list = fetch_ths_industries()
    if not ths_list or len(ths_list) < 10:
        return None
    up = sum(x["up"] for x in ths_list if isinstance(x.get("up"), int))
    down = sum(x["down"] for x in ths_list if isinstance(x.get("down"), int))
    if up <= 0 and down <= 0:
        return None
    if date is None:
        date = datetime.now(TZ8).strftime("%Y%m%d")
    lu_items, lu_total = fetch_ths_limit_up(date)
    if lu_items is not None and lu_total is not None:
        b = {"up": up, "down": down, "limitUp": lu_total}
    else:
        pool = fetch_zt_pool_raw(date)  # 东财涨停池兜底
        b = {"up": up, "down": down}
        if pool is not None:
            b["limitUp"] = len(pool)
        if notes is not None and pool is not None:
            notes.append("涨停数为东财涨停池口径(同花顺涨停池失败)")
    dt = fetch_dt_count(date)
    if dt is not None:
        b["limitDown"] = dt
    elif notes is not None:
        notes.append("跌停数沿用上一轮(同花顺无跌停接口/东财跌停池失败)")
    ld = (prev_breadth or {}).get("limitDown")
    if b.get("limitDown") is None and ld is not None:
        b["limitDown"] = ld
    pf = (prev_breadth or {}).get("flat")
    if isinstance(pf, int):
        b["flat"] = pf
    return b

def build_funds():
    in_rows = fetch_boards("f62", 1)
    time.sleep(2)
    out_rows = fetch_boards("f62", 0)
    if not in_rows or not out_rows:
        return None, None
    def mk(r):
        v = to_f(r.get("f62"))
        if v is None or not r.get("f14"):
            return None
        return {"name": r.get("f14"), "value": round(v / 1e8, 2)}
    ins = [x for x in (mk(r) for r in in_rows) if x][:3]
    outs = [x for x in (mk(r) for r in out_rows) if x][:3]
    if not ins or not outs:
        return None, None
    return ins, outs

def build_all_boards():
    """约前 120 个板块（涨前60+跌前60）完整涨幅榜，供 19:30 叙事步 AI 预测验证按板块名匹配实际涨跌幅；不参与页面展示。"""
    out = {}
    for po in (1, 0):
        rows = fetch_boards("f3", po)
        if not rows:
            continue
        for r in rows[:60]:
            code = r.get("f12")
            name = r.get("f14")
            pct = to_f(r.get("f3"))
            if not code or not name or pct is None:
                continue
            out[code] = {"code": code, "name": name, "pct": round(pct, 2)}
    # R93b 新浪备用源兜底：东财 push2/push2delay 被 WAF 按 IP 段封锁时（本地+CF 反代+WebFetch 云端均不可达），
    # 行业板块已走新浪口径，这里全板块榜同样回退新浪，避免全景 A股 tab 残留 9/18 旧值。
    if not out:
        sb = fetch_sina_boards()
        if len(sb) >= 10:
            for name, b in sb.items():
                if isinstance(b, dict) and b.get("pct") is not None:
                    cid = b.get("code") or name
                    out[cid] = {"code": cid, "name": name, "pct": round(b["pct"], 2)}
            print(f"[info] allBoards 走新浪备用源（{len(out)} 个板块）")
    return list(out.values())

# ---------- 主流程 ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只打印不写回 data.js")
    args = ap.parse_args()

    # 先读取现有 data.js，用于保留上一轮字段（如跌停数失败时回退到原值）
    try:
        with open("data.js", encoding="utf-8") as f:
            s = f.read()
        m = re.search(r'window\s*\.\s*DASHBOARD_DATA\s*=\s*(\{[\s\S]*\});?\s*$', s)
        D = json.loads(m.group(1))
    except Exception as e:
        print("[error] 读取 data.js 失败：" + str(e))
        sys.exit(1)
    prev_breadth = (D.get("ashare") or {}).get("breadth")

    indices, vol = fetch_indices()
    if indices is None:
        print("[warn] 指数获取失败，保留原值")
    # 失败清单：updatedAt 诚实标注 + [EM_FAIL] 标记供自动化 AI 走 WebFetch 兜底（R91n/R97g）。
    # R97g 起涨跌家数/连板/主力资金主源=同花顺，东财 push2ex/push2 作兜底；
    # 仅当同花顺+东财全部失败才记为 failed（保留上一轮）。
    em_failed = []
    notes_extra = []
    today_str = datetime.now(TZ8).strftime("%Y%m%d")
    # 同花顺行业页只取一次，板块/涨跌家数共用（避免重复请求、限频）
    ths_ind = fetch_ths_industries()
    # ---- 涨跌家数：同花顺(行业页 up/down 求和) 主源 → 东财 push2ex 兜底 ----
    breadth = build_breadth_ths(ths_ind, prev_breadth, date=today_str, notes=notes_extra)
    if breadth is None:
        breadth = fetch_breadth(prev_breadth)  # 东财兜底
    if breadth is None:
        em_failed.append("涨跌家数")
        print("[warn] 涨跌家数获取失败（同花顺+东财均失败），保留原值")
    # R97f 方案A：行业板块统一构建（同花顺主源 → 东财push2delay备 → 新浪备 → 保留上一轮）
    prev_sec_up = (D.get("ashare") or {}).get("sectorsUp")
    prev_sec_down = (D.get("ashare") or {}).get("sectorsDown")
    prev_all = (D.get("ashare") or {}).get("allBoards")
    sectors_up, sectors_down, all_boards, sector_src, sector_cut = build_sectors_unified(
        prev_sec_up, prev_sec_down, prev_all, ths_ind)
    if sector_src == "prev":
        em_failed.append("行业板块")
        print("[warn] 行业板块全部源失败，保留上一轮值")
    # R99h：板块异动胶囊内嵌板块日K线（同花顺主源 → 东财兜底；最后一根必须 == 交易日，否则视为陈旧重取）
    # 2026-12-29 修正：新鲜判据要用「今天」而不是收盘前的旧 tradeDate（D 是上一交易日的数据，
    # 会把昨天的 K 线当成今天的而跳过重抓）；今天非交易日（周末/节假日）才回退旧 tradeDate。
    try:
        import cal_factor as _cf
        _rg, _ = _cf.holiday_ranges(_cf.HOLIDAYS, _cf.REOPEN_OVERRIDE)
        _ktd = (datetime.now(TZ8).strftime("%Y-%m-%d")
                if _cf.is_trading_day(datetime.now(TZ8).date(), _rg)
                else (D.get("ashare") or {}).get("tradeDate"))
    except Exception:  # noqa: BLE001 —— 日历不可用时退回旧 tradeDate（宁旧勿假）
        _ktd = (D.get("ashare") or {}).get("tradeDate")
    try:
        attach_sector_klines(sectors_up, sectors_down, trade_date=_ktd)
    except Exception as _e:
        print(f"[warn] 板块K线内嵌异常（跳过）：{_e}")
    # ---- 主力资金：同花顺行业资金流(hyzjl) 主源 → 东财 push2 f62 兜底 ----
    fund_in, fund_out = fetch_ths_funds()
    if fund_in is None:
        fund_in, fund_out = build_funds()  # 东财兜底
    if fund_in is None:
        em_failed.append("主力资金")
        print("[warn] 主力资金获取失败，保留原值")

    # 连板梯队：同花顺涨停池(主) → 东财涨停池(兜底)，含连板数 lbc + 题材 reason_type
    lianban = fetch_ths_lianban(today_str)
    if lianban is None:
        lianban = fetch_zt_ladder(today_str)  # 东财兜底
    if lianban is None:
        em_failed.append("连板梯队")
        print("[warn] 连板梯队获取失败，保留原值")

    # 东财源失败兜底（R91n，修复原 L464 死条件）：
    # 原判断 `sectors_up is None and indices is None` 因 indices 来自腾讯 gtimg（几乎总
    # 成功）而永不触发 → 东财全挂时仍照刷 tradeDate/status/updatedAt，把上一交易日旧
    # 板块数据伪装成当日收盘（freshness 谎报）。现改为：
    #   - 任一东财源失败：打印 [EM_FAIL] 标记行，自动化 AI 检测后可对失败项走 WebFetch 兜底；
    #   - 全部 4 项东财源失败：exit 1 且不写 data.js（完整保留既有值，绝不静默清场/谎报当日）。
    if em_failed:
        print("[EM_FAIL] " + "/".join(em_failed))
    if len(em_failed) >= 4:  # 恰好 4 项东财源全失败
        print("[error] 东财数据源全部失败（涨跌家数/行业板块/主力资金/连板梯队），"
              "不写 data.js，保留既有值（自动化可对上述项走 WebFetch 兜底）")
        sys.exit(1)

    updated_parts = []

    # 成交额文本（亿元 → 万亿）
    volume_text = None
    if vol:
        total_yi = vol / 1e4  # 万元 → 亿元
        volume_text = f"成交约 {total_yi/10000:.2f} 万亿" if total_yi >= 10000 else f"成交约 {total_yi:.0f} 亿"

    if not args.dry_run:
        # 写回 data.js（D 已在 main 开头读取）
        a = D.setdefault("ashare", {})
        now = datetime.now(TZ8).strftime("%Y-%m-%d")
        if indices is not None:
            a["indices"] = indices
            updated_parts.append("指数")
        if breadth is not None:
            a["breadth"] = breadth
            updated_parts.append("涨跌家数")
        if volume_text:
            b = dict(a.get("breadth") or {})
            b["volumeText"] = volume_text
            a["breadth"] = b
        if sectors_up is not None:
            # 当日 reason 保留：19:30 叙事步由 AI 写入板块 reason，本脚本重建板块时
            # 若直接覆盖会把当日的 reason 洗掉（页面上"异动原因"消失）。
            # 仅当已有数据同为今日（tradeDate 相同）时按板块名保留 reason；
            # 跨日不保留，避免昨天的原因挂今天的行情（跨日 reason 由 19:30 叙事步 AI 重新生成）。
            if a.get("tradeDate") == now:
                old_reason = {}
                for s in (a.get("sectorsUp") or []) + (a.get("sectorsDown") or []):
                    if isinstance(s, dict) and s.get("reason") and s.get("name"):
                        old_reason[s["name"]] = s["reason"]
                for s in sectors_up + sectors_down:
                    if s.get("name") in old_reason:
                        s["reason"] = old_reason[s["name"]]
                if old_reason:
                    print(f"[info] 保留当日板块 reason {len(old_reason)} 条")
            a["sectorsUp"] = sectors_up
            a["sectorsDown"] = sectors_down
            a["sectorSource"] = sector_src
            # R100z157：排序口径 + 第 6 名（被前 5 截断的第一名），让「第 6 名被谁顶掉」可查证
            if sector_cut:
                a["sectorRank"] = sector_cut
            # R100z6 曾在 panorama 层镜像一份 sectorSource，理由是「行业全景排查口径时要翻两层」。
            # R100z172 删除：`index.html` 只按 `ashare.sectorSource` 读（行 1999/2016），
            # `panorama.sectorSource` 全库零读方——纯写不读的镜像，两处一旦漂移就是口径分裂。
            # 这类「同值跨层镜像」由 G45 兜（忽略 tradeDate/date 等各模块必需的水位字段）。
            updated_parts.append("行业板块TOP5")
            # 全板块涨幅榜（同花顺/东财push2delay/新浪，供 19:30 叙事步 AI 预测验证按板块名匹配实际涨跌幅；不参与页面展示）
            all_b = all_boards
            if all_b:
                # R100z310（用户 2026-11-08「板块异动往往是涨好了才更新」）：
                # 给每个板块挂生命周期（启动/主升/高位/退潮/休整）+ 扩散度 + 假板块标记。
                # 只加字段不改原有 pct/netInflow，19:30 的 AI 预测验证仍按 pct 匹配，不受影响。
                for _b in all_b:
                    if isinstance(_b, dict):
                        try:
                            _b["life"] = board_life(_b)
                        except Exception:
                            pass
                a["allBoards"] = all_b
                # R100z310：sectorsUp/Down（领涨/领跌 TOP5）本身没有 ztCount/pct5，
                # 按板块名从 allBoards 借一份再算生命周期，避免退化成「只看今日涨幅」。
                _by_name = {x.get("name"): x for x in all_b if isinstance(x, dict)}
                for _arr in (a.get("sectorsUp") or [], a.get("sectorsDown") or []):
                    for _s in _arr:
                        if not isinstance(_s, dict):
                            continue
                        _src = _by_name.get(_s.get("name")) or _s
                        try:
                            _s["life"] = board_life(_src)
                        except Exception:
                            pass
                # 行业全景 A股 tab：全板块涨幅同步到 panorama.markets（前端 A股 tab 板块网格）。
                # 与 us/kr/jp 市场项并列，in-place 更新，不动其他市场项。
                pano_mk = D.setdefault("panorama", {}).setdefault("markets", [])
                ash_m = None
                for _m in pano_mk:
                    if isinstance(_m, dict) and _m.get("key") == "ashare":
                        ash_m = _m
                        break
                if ash_m is None:
                    ash_m = {"key": "ashare", "name": "A股"}
                    pano_mk.insert(0, ash_m)
                try:
                    ash_m["date"] = f"{int(now[5:7])}/{int(now[8:10])} 收盘"
                except Exception:
                    ash_m["date"] = f"{now} 收盘"
                if indices:
                    ash_m["indices"] = [
                        {"name": _i.get("name"), "changePct": _i.get("changePct")}
                        for _i in indices
                        if isinstance(_i, dict) and _i.get("changePct") is not None
                    ]
                _items = []
                for _b in all_b:
                    if not (isinstance(_b, dict) and _b.get("name") is not None
                            and isinstance(_b.get("pct"), (int, float))):
                        continue
                    _it = {"name": _b["name"], "pct": _b["pct"]}
                    # R98h：行业全景 A股条目透传富化字段（缺省字段不写，前端条件渲染）
                    for _k in ("netInflow", "upCount", "downCount",
                               "lead", "leadPct", "ztCount", "pct5"):
                        if _b.get(_k) is not None:
                            _it[_k] = _b[_k]
                    # R100z310：生命周期一起透传（前端按它排序/上色，不再只看 pct）
                    if isinstance(_b.get("life"), dict):
                        _it["life"] = _b["life"]
                    _items.append(_it)
                # R100z310：排序从「今日涨幅降序」改成「生命周期分优先」——
                # 同样涨 2%，D1 启动与 D6 高位的意义相反，按 pct 排等于把涨完的顶到最前。
                _items.sort(key=lambda x: (-((x.get("life") or {}).get("score") or 0),
                                           -x["pct"]))
                ash_m["items"] = _items
        if fund_in is not None:
            a["fundIn"] = fund_in
            a["fundOut"] = fund_out
            updated_parts.append("主力资金")
            a.pop("fundNote", None)
        else:
            # R93b 诚实降级：板块主力资金流（f62）唯一源是东财 push2/push2delay，已被 WAF 按 IP 段封锁；
            # 已验证新浪/通达信/腾讯/Cloudflare 反代均无法提供板块级资金流字段。保留最近一次成功取值
            # （2026-09-18）并在卡片上加可见备注，绝不在无数据源时编造或清空。
            a["fundNote"] = ("板块主力资金流数据源（东财 push2）自 2026-09-18 起受网络层风控，"
                             "当前新浪/通达信/腾讯/Cloudflare 反代均无法提供该字段，"
                             "数据沿用最近一次成功取值（2026-09-18），待数据源恢复后自动刷新。")
        if lianban is not None:
            # 空池且已有原值时保留（避免限频 rc:102 空池清空真实数据）；非空或首次则写回
            if lianban or not a.get("lianban"):
                # 同日 reason/story 保留：19:30 叙事步由 AI 为连板标的补异动原因（reason）
                # 与深度解读（story），本脚本若同日重跑会重建 lianban（脚本侧 reason/story 恒为空），
                # 把刚补的内容洗掉——与板块 reason 同类防护。
                # 仅当已有数据同为今日（tradeDate 相同）时按 code 保留；跨日不保留
                # （昨日理由不挂今日涨停池，跨日由 19:30 叙事步 AI 重新补全）。
                if a.get("tradeDate") == now:
                    old_reason = {}
                    for s in (a.get("lianban") or []):
                        if isinstance(s, dict) and s.get("code") and (s.get("reason") or s.get("story")):
                            old_reason[s["code"]] = s
                    for s in lianban:
                        if isinstance(s, dict) and s.get("code") in old_reason:
                            old = old_reason[s["code"]]
                            if old.get("reason"):
                                s["reason"] = old["reason"]
                            if old.get("story"):
                                s["story"] = old["story"]
                    if old_reason:
                        print(f"[info] 保留当日连板 reason/story {len(old_reason)} 条")
                a["lianban"] = lianban
                updated_parts.append("连板梯队")
            else:
                print("[info] 连板梯队空池，保留原值")
        # R100z167：tradeDate/status 与 updatedAt 必须同进同退。原先这两行在
        # `if updated_parts:` 之外，一旦所有源都返回 None（但没到 4 项全失败的红线）
        # 就会出现「tradeDate 已翻到今日、updatedAt 还是昨天」——新鲜度谎报，
        # G28 会把它判成 FAIL，所以这里顺手收口。
        if updated_parts:
            a["tradeDate"] = now
            a["status"] = "收盘"
        if updated_parts:
            note = f"（A股收盘已自动更新：{'/'.join(updated_parts)}）"
            if em_failed:
                # 诚实标注：失败项沿用上一轮数据，页面读者/自动化 AI 可识别哪些字段是旧的
                note = (f"（A股收盘已自动更新：{'/'.join(updated_parts)}；"
                        f"{'/'.join(em_failed)}数据源失败，保留上一轮数据）")
            if notes_extra:
                note += "；" + "/".join(notes_extra)
            D["updatedAt"] = datetime.now(TZ8).strftime('%Y-%m-%d %H:%M') + note
            # R100z167：A股这一格由脚本自己维护。原先 ashare.updatedAt 只有 AI 手写，
            # 于是长期出现「脚本已刷 17:20、ashare.updatedAt 还挂在昨天 17:22」，
            # 且 refresh_stamp.py 取不到这格就永远算不出真正最新的时间。
            a["updatedAt"] = D["updatedAt"]
        out = "window.DASHBOARD_DATA = " + json.dumps(D, ensure_ascii=False, separators=(',', ':')) + ";\n"
        # R100z165（L10 写盘原子化）：原为单行 open(...).write()，无 with、无关闭保证
        _tmp = "data.js.tmp"
        with open(_tmp, "w", encoding="utf-8") as f:
            f.write(out)
        os.replace(_tmp, "data.js")
        # 语法校验：定位 node（与 deploy.sh/run_push.sh/push_notify.py 一致，避免自动化环境
        # PATH 缺失 node 而崩溃）。node 实在不可用时跳过校验（json.dumps 已保证结构有效），
        # 仅当 node 可用且校验确实失败时仍报错，防止推送坏数据。
        try:
            node_bin = find_node()
            chk = subprocess.run([node_bin, "--check", "data.js"], capture_output=True, text=True)
            if chk.returncode != 0:
                print("[error] data.js 语法校验失败：" + (chk.stderr or "")[:300])
                sys.exit(2)
        except Exception as e:
            print("[warn] 跳过 node --check（node 不可用）：" + str(e))
        msg = f"[info] data.js 已更新（{'/'.join(updated_parts)}）"
        if em_failed:
            msg += f"；东财源失败保留原值：{'/'.join(em_failed)}"
        print(msg)
    else:
        print("[dry-run] 指数:", json.dumps(indices, ensure_ascii=False))
        print("[dry-run] 涨跌家数:", json.dumps(breadth, ensure_ascii=False), "|", volume_text)
        print("[dry-run] 领涨TOP5:", json.dumps(sectors_up, ensure_ascii=False))
        print("[dry-run] 领跌TOP5:", json.dumps(sectors_down, ensure_ascii=False))
        print("[dry-run] 资金流入TOP3:", json.dumps(fund_in, ensure_ascii=False))
        print("[dry-run] 资金流出TOP3:", json.dumps(fund_out, ensure_ascii=False))

if __name__ == "__main__":
    main()
