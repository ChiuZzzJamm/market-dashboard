#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🌟 开盘精选（R98k→R99，每日 10:00 自动化调用）。

职责（脚本自包含、AI 只复核不改结构）：
  1. 读 data.js 断板反包双池（07:00 复核后的 confirmed/watching，sentiment/probability 已校准）；
  2. 抓开盘半小时盘面：指数涨跌+成交额（腾讯 gtimg，本机可达）、
     同花顺行业涨跌幅（fetch_ths_industries）、行业主力资金净额（fetch_ths_funds）；
  3. 个股当日实时涨幅批量快照（腾讯 gtimg，一次批量）；
  4. 确定性筛选「板块挂钩」标的写入 duanban.brief（R99b）：
     合格板块 = 开盘涨幅>0（板块情绪正向）且 主力净流入>0（资金正向）的板块；
     精选 = 池内非利空标的、其板块与合格板块匹配（互含模糊匹配），按上涨概率降序；
     无合格板块则 picks 为空（宁缺勿滥），绝不放板块不挂钩的标的；
     R100z156：行业/资金接口抓空（连续 2 次）按「数据缺口」降级——不做板块挂钩判定，
     marketLine/sentiment/pushText 三处显式标注，**不写成「无合格板块」**；
  5. marketLine / sentiment 写模板句（R99：只写开盘后板块情绪与资金情绪，不再含集合竞价），
     pushText 留空——由自动化 AI 复核改写为「📖 分析」。

只写 duanban.brief（含 generatedAt 不动），其余字段一律不动；东财被 WAF 不影响（同花顺/腾讯源）。
用法：python3 update_brief.py [--dry]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_ashare_sectors as uas  # noqa: E402  （复用 curl/UA/同花顺解析）
import common  # noqa: E402  R100z285：清临时文件用 purge_tmp（不删，见 common.purge_tmp）

# R100z55：原为无兜底硬编码路径，托管 node 升版后目录消失即崩；改为存在性判断 + PATH 兜底。
_NODE_CAND = "/Users/loccco/.workbuddy/binaries/run-node"
NODE = _NODE_CAND if os.path.exists(_NODE_CAND) else "node"
IDX_QT = "https://qt.gtimg.cn/q=sh000001,sz399001,sz399006,sz399106"
IDX_NAMES = {"sh000001": "上证指数", "sz399001": "深证成指", "sz399006": "创业板指",
             "sz399106": "深证综指"}

# R100z192（2026-10-24）：竞价跳空门槛。数字全部来自 24.50 的回测，**不在这里写结论**。
# 回测（1152 个「断板确认池股票-日」样本、开盘买当日收盘卖、扣 0.20%）：
#   竞价跳空 < −2%  → +0.99%、中位 +0.06%、胜率 50.8%、日聚类 t=+2.15  ← 唯一 t>2 的档
#   −2~−1%          → +0.14%、中位 −0.07%、胜率 50.0%、t=+0.55
#   −1~0%           → +0.03%、中位 −0.46%、胜率 45.4%、t=+0.36
#   0~+1%           → −0.16%、中位 −0.25%、胜率 46.9%、t=−0.37
#   +1~+2%          → −0.45%、中位 −0.94%、胜率 40.0%、t=−1.31  ← 最差
#   > +2%           → −0.33%、中位 −0.18%、胜率 48.8%、t=−1.05
# 注意：−5~−3% 那档只有 +0.18%/中位 −0.69%/t=0.04，**所以不是「越低越好」**，
#      这里只做「≥0 不追、≤−2% 可接」的两端标注，中间档如实写「中性」，禁止拿它排序。
# 2026-12-11 除虫：常量 GAP_REPAIR 已无引用，删除
# 2026-12-11 除虫：常量 GAP_NOCHASE 已无引用，删除



# R100z254（用户 2026-10-28「回测数据很低要么删掉，要么就辅佐卡片」）：
# **横盘启动·贴沿 不再进买入清单**。理由不是口味，是它自己的回测：
#   实测（N 字形态研究 §8.2）—— 贴沿提前买 70.4% 胜率、**单笔仅 +0.22%**、盈亏比 1.16、均持 3.5 日；
#   `24.87` 同一口径按信号日聚类：T+5 超额 **+0.148%、t=0.41（不显著）**。
# 而它在 10-28 那天占了清单 21/29 只（72%），被「深跌不接」挡掉的 10 只里也有 9 只是它——
# **唯一没有 edge 的一源，贡献了绝大部分噪声，还把有 edge 的断板池/陈学长淹在里面**。
# 所以不是删池子（横盘启动子页原样保留、形态照样看），是**不让它冒充「今天该买什么」**。
# 回退只要把这个常量改 True；改之前请先重跑 chen_study / breakout 口径，别凭印象。
# 2026-12-11 除虫：常量 BUY_INCLUDE_BP 已无引用，删除


def _num(x):
    """安全转 float：None / '' / NaN / 非数值一律 None（不做 0 兜底，0 是合法价格）。"""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if v != v else v


# 2026-12-11 除虫：常量 SPILL_MAX_ROWS 已无引用，删除
# 2026-12-11 除虫：常量 SPILL_MAX_MATCH 已无引用，删除


def load_data(data_path):
    with open(data_path, encoding="utf-8") as f:
        s = f.read()
    i = s.index("{")
    return s, json.loads(s[i:s.rindex("}") + 1])


def fetch_open_indices():
    """腾讯 gtimg 指数快照 → [{name, pct, amount亿}]；失败 []。"""
    try:
        r = subprocess.run(["curl", "-s", "--max-time", "15", IDX_QT],
                           capture_output=True, timeout=25)
        txt = r.stdout.decode("gbk", errors="ignore")
    except Exception:
        return []
    out = []
    for m in re.finditer(r'v_(sh|sz)(\d{6})="([^"]+)"', txt):
        sym = m.group(1) + m.group(2)
        f = m.group(3).split("~")
        if len(f) <= 37:
            continue
        try:
            cur, prev = float(f[3]), float(f[4])
            pct = round((cur - prev) / prev * 100, 2) if prev else 0.0
            open_pct = None
            try:
                op = float(f[5])
                open_pct = round((op - prev) / prev * 100, 2) if prev and op > 0 else None
            except Exception:
                pass
            amt_yi = round(float(f[37]) / 10000, 0)  # gtimg 成交额单位万元 → 亿
            out.append({"sym": sym, "name": IDX_NAMES.get(sym, f[1]), "pct": pct,
                        "openPct": open_pct, "amount": amt_yi})
        except Exception:
            continue
    return out


def fetch_industries_resilient():
    """同花顺行业一览：抓空重试一次，仍空返回 (None, 原因)。

    R100z156（2026-10-20）：`common.fetch_ths_industries` 的契约是「抓空返回 []，
    由调用方自行走备源/兜底」，但本脚本原来只写 `or []`，把「接口抓空」静默当成
    「当日没有合格板块」——10-20 09:54 行业页被反爬打回 17KB 空页（20:05 复测已
    恢复 90 行，属间歇性），star 判定「合格板块：无」，断板池 0 只入选，页面与
    微信推送都看不出是取数故障。现改为：二次重试 → 仍空则显式降级（marketLine /
    sentiment 标数据缺口、pushText 写兜底提示、stdout 打 [WARN]），
    **绝不把「抓不到」写成「没有」**。
    """
    last_n, last_err = 0, None
    for attempt in (1, 2):
        try:
            rows = uas.fetch_ths_industries() or []
            last_err = None
        except Exception as e:  # noqa: BLE001 —— 任何抓取异常都按「抓空」处理
            rows, last_err = [], repr(e)
        last_n = len(rows)
        if last_n >= 10:
            if attempt == 2:
                print(f"[WARN] 同花顺行业接口第 2 次重试成功（{last_n} 行），本次数据可用")
            return rows, None
        if attempt == 1:
            print(f"[WARN] 同花顺行业接口仅返回 {last_n} 行（<10，疑似反爬空页），2s 后重试一次")
            time.sleep(2.0)
    reason = f"同花顺行业接口连续 2 次抓空（末次 {last_n} 行"
    if last_err:
        reason += f"，异常 {last_err}"
    return None, reason + "）"


TZ8 = timezone(timedelta(hours=8))
THS_ZT_POOL = "https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool"
THS_ZT_BLOCK = "https://data.10jqka.com.cn/dataapi/limit_up/block_top"
THS_ZT_FIELDS = "199112,10,9001,330323,330324,330325,9002,330329,133971"
EM_ZT_POOL = ("https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989"
              "&dpt=wz.ztzt&Pageindex=0&pagesize=600&sort=fbt%3Aasc&date={date}")
# 涨停板块榜里过滤掉的泛标签（不是可交易题材，计进去只会把榜单拉成"国改/一带一路"）
ZT_THEME_SKIP = {"国企改革", "央企国企改革", "专精特新", "中字头股票", "中字头", "一带一路",
                 "物业管理", "融资融券", "深股通", "沪股通", "西部大开发", "创投",
                 "参股银行", "参股券商", "预盈预增", "长三角一体化", "粤港澳大湾区"}


def _zt_code_ok(code):
    """只留 沪深主板/创业板/科创板（60/00/30/68），剔北交所 4/8/92。"""
    return bool(re.match(r"^(60|00|30|68)\d{4}$", str(code or "")))


def _zt_bad_name(name):
    """剔除 ST（含 *ST）与新股（同花顺 is_new 已另判；名称 N/C 前缀为上市首日/次新）。"""
    n = re.sub(r"\s+", "", str(name or "")).upper()
    if not n:
        return False
    if "ST" in n:
        return True
    return n[0] in ("N", "C")


def _zt_sealed_ts(first, last, cutoff_ts):
    """10:00 时点仍封板：首封 ≤ 10:00 且最后封板 ≤ 10:00（10:00 后回封的算开过板，不计）。"""
    try:
        return int(first or 0) <= cutoff_ts and int(last or 0) <= cutoff_ts
    except (TypeError, ValueError):
        return False


def _zt_sealed_hhmmss(fbt, lbt, zbc, cutoff_hhmmss=100000):
    """东财兜底（fbt/lbt 为 HHMMSS 整数）：首封 ≤ 10:00 且（未炸板或最后回封 ≤ 10:00）。"""
    try:
        f = int(fbt or 0)
        l = int(lbt or 0)
        z = int(zbc or 0)
    except (TypeError, ValueError):
        return False
    return f <= cutoff_hhmmss and (z == 0 or l <= cutoff_hhmmss)


def _fetch_zt_ths(date_ymd):
    out = []
    for page in range(1, 4):
        d = common.ths_json(
            f"{THS_ZT_POOL}?page={page}&limit=200&field={THS_ZT_FIELDS}&filter=HS,GEM2STAR"
            f"&order_field=330324&order_type=0&date={date_ymd}")
        info = ((d or {}).get("data") or {}).get("info") if isinstance(d, dict) else None
        if not info:
            return out if page > 1 and out else None
        out.extend(info)
        if len(info) < 200:
            break
    return out


def _fetch_zt_blocks_ths(date_ymd):
    d = common.ths_json(f"{THS_ZT_BLOCK}?filter=HS,GEM2STAR&limit=20&date={date_ymd}")
    arr = (d or {}).get("data") if isinstance(d, dict) else None
    return arr if isinstance(arr, list) else None


def _fetch_zt_em(date_ymd):
    try:
        d = uas.get_json(EM_ZT_POOL.format(date=date_ymd), retries=1, gap=2)
    except Exception:
        d = None
    pool = ((d or {}).get("data") or {}).get("pool") if isinstance(d, dict) else None
    return pool if pool else None


def _norm_ind(x):
    return re.sub(r"[ⅡⅢⅠ\s]", "", str(x or ""))


def _map_ind(raw, ind_names):
    """涨停池行业名（东财申万常被截成 4 字，如 计算机设/房地产开）→ 同花顺 90 行业名（前缀匹配），
    匹配不上就保留清理后的原名（如 专业工程）。"""
    h = _norm_ind(raw)
    if not h:
        return ""
    for n in ind_names:
        if _norm_ind(n) == h:
            return n
    for n in ind_names:
        nn = _norm_ind(n)
        if len(nn) >= 2 and (nn.startswith(h) or h.startswith(nn)):
            return n
    return h


def build_limit_top(now=None, D=None):
    """前半小时涨停统计（2026-12-30 用户口径）。

    口径 A：10:00 时点仍封板（首封与最后封板都 ≤10:00）；含创业板、科创板（30/68）；剔北交所；
    剔除 ST 与新股（is_new / N·C 前缀）。主源=同花顺涨停池（总数）+同花顺涨停板块榜（题材概念计数，
    它是官方聚合概念，比逐票 reason_type 稳健）；**板块榜（行业）**取东财涨停池 hybk（申万，截断名按
    同花顺 90 行业前缀归一，东财不可用时退回 data.sectorMap），两者分开列（用户 2026-12-30 二改）；
    全失败显式写 total=null，禁止用 0 冒充。
    """
    now = now or datetime.now(TZ8)
    today = now.strftime("%Y-%m-%d")
    ymd = now.strftime("%Y%m%d")
    cutoff_ts = int(now.replace(hour=10, minute=0, second=0, microsecond=0).timestamp())
    base = {"asOf": "10:00", "date": today,
            "scope": "10:00 时点仍封板；含创业板、科创板；已剔除ST与新股"}

    ind_names = [b.get("name") for b in (((D or {}).get("ashare") or {}).get("allBoards") or [])
                 if isinstance(b, dict) and b.get("name")]
    sec_map = (D or {}).get("sectorMap") or {}

    rows = _fetch_zt_ths(ymd)
    if rows is not None:
        kept, seen = [], set()
        for it in rows:
            code = str(it.get("code") or "")
            if not _zt_code_ok(code) or code in seen:
                continue
            if int(it.get("is_new") or 0) or _zt_bad_name(it.get("name")):
                continue
            if not _zt_sealed_ts(it.get("first_limit_up_time"), it.get("last_limit_up_time"), cutoff_ts):
                continue
            seen.add(code)
            kept.append(it)
        # 板块（行业）榜：东财涨停池 hybk 优先，缺则退回 sectorMap
        hy = {}
        try:
            for x in (_fetch_zt_em(ymd) or []):
                c = str(x.get("c") or "")
                if c and x.get("hybk"):
                    hy[c] = str(x.get("hybk"))
        except Exception:  # noqa: BLE001 —— 行业源失败只影响板块榜，题材榜照常
            hy = {}
        sec_cnt = Counter()
        for it in kept:
            code = str(it.get("code") or "")
            raw = hy.get(code) or str(sec_map.get(code) or "")
            nm = _map_ind(raw, ind_names)
            if not nm or nm in ("其它行业", "其他行业", "未分类"):
                continue
            sec_cnt[nm] += 1
        sectors = [{"name": k, "n": v} for k, v in sorted(sec_cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
        cnt = Counter()
        for b in (_fetch_zt_blocks_ths(ymd) or []):
            name = str((b or {}).get("name") or "").strip()
            if not name or name in ZT_THEME_SKIP:
                continue
            n = 0
            for st in ((b or {}).get("stock_list") or []):
                if not _zt_code_ok(st.get("code")):
                    continue
                if int(st.get("is_new") or 0) or int(st.get("is_st") or 0):
                    continue
                if _zt_sealed_ts(st.get("first_limit_up_time"), st.get("last_limit_up_time"), cutoff_ts):
                    n += 1
            if n > 0:
                cnt[name] = n
        themes = [{"name": k, "n": v} for k, v in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
        base.update({"total": len(kept), "bySector": sectors, "byTheme": themes, "src": "ths"})
        return base

    em = _fetch_zt_em(ymd)
    if em:
        kept = []
        for it in em:
            code = str(it.get("c") or "")
            if not _zt_code_ok(code) or _zt_bad_name(it.get("n")):
                continue
            if not _zt_sealed_hhmmss(it.get("fbt"), it.get("lbt"), it.get("zbc")):
                continue
            kept.append(it)
        sec_cnt = Counter()
        for it in kept:
            nm = _map_ind(it.get("hybk") or str(sec_map.get(str(it.get("c")) or "") or ""), ind_names)
            if nm and nm not in ("其它行业", "其他行业", "未分类"):
                sec_cnt[nm] += 1
        sectors = [{"name": k, "n": v} for k, v in sorted(sec_cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
        base.update({"total": len(kept), "bySector": sectors, "byTheme": [], "src": "em",
                     "note": "同花顺涨停板块榜不可用，本次仅给总数与板块榜、无题材榜"})
        return base

    base.update({"total": None, "bySector": [], "byTheme": [], "src": "",
                 "error": "涨停池未取到（同花顺/东财均失败）"})
    return base


def build_star(D, base=None):
    """只产出「大盘 / 板块方向 / 资金」三段文字与快照，不产出任何个股名单。

    2026-11-25 用户：「开盘精选不再从技术池推荐标的，只需要说大盘情况、板块方向、
    资金流出流入情况」。所以这里不再读断板池/谐波/横盘启动/陈学长池，也不再算候选、
    买点、档位——只取盘面数据，写 marketLine / sentiment / pushText 三处。
    """
    base = base or os.path.dirname(os.path.abspath(__file__))
    now = datetime.now()

    # ---- 盘面：指数 / 行业涨幅 / 主力资金 ----
    idx = fetch_open_indices()
    ths, ths_err = fetch_industries_resilient()
    sectors = []
    for x in (ths or []):
        try:
            sectors.append({"name": x.get("name") or "", "code": x.get("code") or "",
                            "pct": round(float(x.get("pct") or 0), 2)})
        except Exception:
            continue
    sectors = [x for x in sectors if x["name"]]
    sectors.sort(key=lambda x: -x["pct"])
    # 2026-12-25：资金净额优先取同花顺行业一览页的 netInflow（与涨幅同一快照）。
    # data.10jqka.com.cn/funds/hyzjl/ 早盘会返回**昨日**数据（实测 12-25 10:07 返回的
    # 自动化设备 +3.00%/+37.2亿 与当日 -2.02%/净流出 对不上，领涨股也是昨日的），
    # 跨页混用会让「资金情绪」整段说反；仅当行业页缺 netInflow 时才退回 hyzjl。
    _live = []
    for x in (ths or []):
        try:
            if x.get("netInflow") is not None:
                _live.append({"name": x.get("name") or "", "value": round(float(x["netInflow"]), 2)})
        except Exception:
            continue
    if len(_live) >= 10:
        _live.sort(key=lambda x: -x["value"])
        fund_in, fund_out = _live[:3], sorted(_live, key=lambda x: x["value"])[:3]
    else:
        try:
            fund_in, fund_out = uas.fetch_ths_funds()
        except Exception:
            fund_in, fund_out = None, None

    # 行业涨幅 / 主力资金 任一条抓空 = 数据缺口，必须显式降级：
    # 「抓不到」不能写成「没有机会」。
    gap_reason = ths_err or (None if fund_in else "同花顺行业资金接口抓空（主力净流入判据缺失）")
    degraded = gap_reason is not None

    # ---- 文案模板（AI 只改写这两段，不新增内容）----
    # 深证综指只用于算成交额，不进文案（否则「三个指数」变四个，读者读不懂谁是谁）
    disp = [x for x in idx if x.get("sym") != "sz399106"]
    market_line = "，".join(
        (f"{x['name']}{x['pct']:+.2f}%（开盘{x['openPct']:+.2f}%）"
         if x.get("openPct") is not None else f"{x['name']}{x['pct']:+.2f}%")
        for x in disp) if disp else "指数快照获取失败"
    if disp:
        # R100z300：原来 sum 所有指数 = 上证 + 深成指 + 创业板指 → **深市算了两遍**
        # （创业板指成分股落在深市里），报出来的「两市成交」虚高约 1/4（实测 11234 vs 约 8900）。
        # 两市成交额正确口径 = 沪市（上证指数）+ 深市（深证综指 399106）。
        _amt = {x.get("sym"): (x.get("amount") or 0) for x in idx}
        total_amt = _amt.get("sh000001", 0) + (_amt.get("sz399106") or _amt.get("sz399001", 0))
        # 2026-12-09：这是**抓取时刻的累计额**（脚本常在 10:16 跑＝46 分钟），
        # 原来写成「半小时」虚高约 28%（实测 5829 vs 至10:00 约 4555 亿）。
        # 分时截断方案实测不可用：腾讯 day/query 的当日分时会在盘中重算，
        # 同一 10:00 两次取到 4555 / 5303，与快照不同源会自相矛盾——所以只修标签。
        market_line += f"，{now.strftime('%H:%M')} 累计两市成交约 {total_amt:.0f} 亿"
    if degraded:
        market_line += "（⚠️ 行业/资金接口抓空，板块判定本次不参与）"

    top3 = "、".join(f"{x['name']}{x['pct']:+.2f}%" for x in sectors[:3]) or "—"
    bot3 = "、".join(f"{x['name']}{x['pct']:+.2f}%" for x in sectors[-3:]) or "—"
    fi_txt = "、".join(f"{x['name']}{x['value']:+.1f}亿" for x in (fund_in or [])) or "—"
    fo_txt = "、".join(f"{x['name']}{x['value']:+.1f}亿" for x in (fund_out or [])) or "—"

    gap_head = ""
    if degraded:
        gap_head = (f"⚠️ 数据缺口：{gap_reason}。板块涨幅与主力净流入两项判据本次缺失，"
                    "按纪律不做板块判定。严禁把「接口抓空」写成「无机会」。")
    sentiment = (gap_head
                 + f"开盘板块情绪：领涨 {top3}；领跌 {bot3}。"
                 f"资金情绪：主力净流入前列 {fi_txt}；净流出前列 {fo_txt}。"
                 + "（AI 复核：改写为完整的大盘与板块方向判断，**不写个股**）")

    push_text = "" if not degraded else (
        "⚠️ 本次开盘精选存在数据缺口：同花顺行业涨幅与主力资金接口连续两次抓取失败，"
        "板块情绪与资金流向两项判据缺失。指数行情取自腾讯，正常可用。")

    try:
        _lt = build_limit_top(now, D)
    except Exception as _e:  # noqa: BLE001 —— 涨停统计失败不阻断 10:00 简报，显式降级
        _lt = {"asOf": "10:00", "date": now.strftime("%Y-%m-%d"), "total": None,
               "bySector": [], "byTheme": [], "error": "涨停统计异常：%s" % _e}
    star = {
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M"),
        "marketLine": market_line,
        "sentiment": sentiment,
        "pushText": push_text,
        "limitTop": _lt,
        "generatedBy": "update_brief.py：只产出大盘/板块/资金三段 + 前半小时涨停统计，不产出个股名单",
    }
    return star, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只打印不写回")
    args = ap.parse_args()
    data_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.js")
    base = os.path.dirname(data_path)
    _, D = load_data(data_path)
    star, err = build_star(D, base)
    if err:
        print(f"[FAIL] {err}，不写入")
        sys.exit(1)
    print(f"[star] {star['date']} {star['time']}")
    print("[star] marketLine:", star["marketLine"])
    print("[star] limitTop:", json.dumps(star.get("limitTop") or {}, ensure_ascii=False))
    if args.dry:
        print("[DRY-RUN] 未写回")
        return
    s, D = load_data(data_path)
    D.setdefault("duanban", {})["brief"] = star

    out = "window.DASHBOARD_DATA = " + json.dumps(D, ensure_ascii=False, separators=(',', ':')) + ";\n"
    # R100z179（L11 硬约束）：先写临时文件、node --check 通过再 os.replace。
    # 原写法 open(data_path,'w') 先截断再写、写完才 check——进程若在 write 中途被杀
    # （平台 90 分钟硬上限 / 超时重试），留下的是残缺 data.js，而 check 这一步
    # 根本没机会执行。临时名必须带 .js，node 22 拒绝未知扩展名。
    _tmp = data_path + ".tmp.js"
    with open(_tmp, "w", encoding="utf-8") as f:
        f.write(out)
    _chk = subprocess.run([NODE, "--check", _tmp], capture_output=True, text=True, timeout=30)
    if _chk.returncode != 0:
        common.purge_tmp(_tmp)      # R100z285：清空而不删——沙箱把 remove 变废纸篓
        raise SystemExit("[FAIL] star 写回未通过 node --check，已丢弃、data.js 保持原样：\n"
                         + (_chk.stderr or "")[:800])
    os.replace(_tmp, data_path)
    print("[star] data.js 写回完成，node --check 通过")


if __name__ == "__main__":
    main()
