#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""标的数量与配比硬校验（R82，零依赖，读本地 data.js）。

校验规则（与用户分层口径逐字对应）：
1) 五节要闻（bullNews/bearNews/macroNews/intlNews/bankViews）每条 impacts 的每个板块：
   恰好 8 只，且四类配比必须符合 N 分层表（N = 该板块 stocks 中「断板反包」数量）：
       N>=5: 龙头1 概念1 小盘1 断板5
       N=4 : 龙头2 概念1 小盘1 断板4
       N=3 : 龙头2 概念2 小盘1 断板3
       N=2 : 龙头2 概念2 小盘2 断板2
       N=1 : 龙头2 概念2 小盘3 断板1
       N=0 : 龙头2 概念2 小盘4 断板0
2) aiPrediction.sectors 每个板块：同样恰好 8 只 + 上述配比。
3) 每个主题的标的与主板范围校验。
4) 所有标的 code 必须为 60/00 开头沪深主板（禁 688/689、300/301/302、4/8/92 开头）。
5) macroNews/intlNews/bankViews 每条要闻卡应含 direction 字段（看涨/看跌/中性）；缺失或非法值
   在写回 data.js 时自动补为 中性（前端渲染为中性灰，降级表现与旧版一致），并输出 WARNING 日志，
   但不阻断部署（避免单一装饰字段卡死整轮更新）。bullNews/bearNews 无 direction，不处理。
6) 五节要闻 impacts（R100z216 双段口径）：第 1 组＝主组恰好 8 只、四类配比按 N 分层与顺序硬约束；
   第 2~4 组＝次生组各 2~4 只、只装小盘人气/断板反包；跨组同一 code 不得重复。整条合计 8~20 只。
   次生组表达「同一事件的第二条传导链」，theme 必须与新闻传导链相关、宁少勿凑（R90b B 方案）。
   另含要闻质量软闸门（R90b）：theme 与 title/summary 无关联、组内标的重复凑数（重复>2）、
   同 sector 跨节重复出现——均 WARNING 不阻断，由自动化 prompt 与 AI 自检负责修正。
7) duanban 断板反包模块（R87，软闸门）：确认池/观察池全部标的须 60/00 开头沪深主板
   （违规自动剔除 + WARNING）、probability 缺失/非法**不再补值**（R100z197：留空、排序置末、
   页面显示「—」，WARN 提示 AI 补齐）、缺 bullRefs/kline 输出 WARNING。模块整体缺失不检查（16:00 数据步职责）。

类别按 note 前缀判定：断板反包→断板；板块龙头/龙头→龙头；相关概念/概念→概念；
小盘→小盘；其余前缀视为无法识别（报违规）。

顺序硬约束（R83）：每只清单内的标的必须按「龙头 → 概念 → 小盘人气 → 断板反包」
的先后顺序排列（同类内保持原相对序），不得穿插交错，否则判违规。

用法: python3 validate_stocks.py [--json]
退出码: 0 = 全部合规(输出 ALL OK)；1 = 有违规。
"""
import difflib
import json
import os
import re
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# R100z53：新闻来源白名单从「只写在看板自动化 prompt 正文里」下沉成机器闸门，
# 判定口径单一来源 news_sources.py（prompt 只指路，不再各写一份免得口径漂移）。
import news_sources

# R100z175：deduce 前缀判定**复用 common 的单一事实源**，不许在本文件再写一份。
# 事故：本文件一度自带 `(主推|反证)\s*([:：]|是)`，只认冒号与「是」→ 实际出现的
# 「反证在资金：」与裸拼「反证证券跌1.21%」都被**静默放行**（第五份副本没跟上）。
# 判据必须与清洗器逐字一致：清洗器会剥的形态，校验器就必须拦，否则脏数据合法通过。
from common import _DD_PREFIX_RE

BAD_PREFIX = ('688', '689', '300', '301', '302', '4', '8', '92')

VALID_DIR = ('看涨', '看跌', '中性')

# 仅这三节要闻需要 direction（页面涨跌徽标来源）。
DIR_KEYS = ('macroNews', 'intlNews', 'bankViews')

TIERS = {
    5: (1, 1, 1), 6: (1, 1, 1),  # N>=5
    4: (2, 1, 1),
    3: (2, 2, 1),
    2: (2, 2, 2),
    1: (2, 2, 3),
    0: (2, 2, 4),
}


def load_data():
    """R100z158c：改走 common.load_dashboard_data —— 与 R100z156 同口径。

    旧实现固定走 node eval 通道，JS 的 `JSON.stringify` 会把 31304.0 归一成 31304；
    而本脚本在**非 --no-fix** 模式下会在 main 尾部把整份 D 重排写回 data.js（reorder 落盘），
    于是「读-改-写」一次就把 12 万个成交量/整数价格从 `31304.0` 变成 `31304`，产生约
    25 万字符的**纯格式 diff**（2026-10-20 22:32 手动跑一次实测 249,408 字符），把当天真改动
    全淹掉、也让 git blame 失真。自动化链路都带 `--no-fix` 所以一直没暴露。

    现在：优先 Python json.loads 直解（保留 int/float 字面量，加载→写回可字节级不变）；
    仅当文本非纯 JSON（遗留 JS 字面量 / NaN / Infinity）才回退 node 通道，且 node 路径
    由 common.find_node() 解析（不再硬编码 `run-node` 单一路径）。
    """
    import common
    return common.load_dashboard_data(os.path.dirname(os.path.abspath(__file__)))


def cat_of(note):
    n = (note or '').strip()
    if n.startswith('断板反包'):
        return 'D'
    if n.startswith('板块龙头') or n.startswith('龙头'):
        return 'L'
    if n.startswith('相关概念') or n.startswith('概念'):
        return 'C'
    if n.startswith('小盘'):
        return 'X'
    return '?'


def board_bad(code):
    c = str(code or '')
    return (not re.fullmatch(r'\d{6}', c)) or c.startswith(BAD_PREFIX)


def check_tiered(stocks, where, violations):
    """恰好 8 只 + N 分层配比 + 主板过滤 + 顺序硬约束（龙头→概念→小盘→断板）。"""
    if not isinstance(stocks, list) or not stocks:
        violations.append(f"{where}: stocks 缺失或为空")
        return
    for s in stocks:
        if isinstance(s, dict) and board_bad(s.get('code')):
            violations.append(f"{where}: 含非沪深主板标的 {s.get('code')} {s.get('name','')}")
    from collections import Counter
    cnt = Counter()
    seq = []
    for s in stocks:
        c = cat_of((s or {}).get('note', ''))
        cnt[c] += 1
        seq.append(c)
    n = len(stocks)
    if n != 8:
        violations.append(
            f"{where}: 共 {n} 只（应为 8）| 配比 L{cnt['L']} C{cnt['C']} X{cnt['X']} D{cnt['D']}"
            + ("| 含无法识别类别note " + str(dict(cnt)['?']) if cnt['?'] else ''))
        return
    # 组内 code 必须互不相同（防「8 个位置只有 6~7 只不同标的」的隐藏重复 bug）
    codes = [str((s or {}).get('code')) for s in stocks]
    if len(set(codes)) != 8:
        dup = [c for c, k in Counter(codes).items() if k > 1]
        violations.append(f"{where}: 组内标的 code 存在重复 {dup}（{len(set(codes))} 只互异，应为 8 只互不相同）")
        return
    d = cnt['D']
    if d > 5:
        violations.append(f"{where}: 断板反包 {d} 只 > 5，超出分层表上限")
        return
    if cnt['?']:
        violations.append(
            f"{where}: {cnt['?']} 只标的 note 前缀无法识别四类身份（须以 断板反包/板块龙头/相关概念/小盘 开头）")
        return
    need = TIERS[d]
    if (cnt['L'], cnt['C'], cnt['X']) != need:
        violations.append(
            f"{where}: N={d} 应为 龙头{need[0]} 概念{need[1]} 小盘{need[2]} 断板{d}，"
            f"实际 龙头{cnt['L']} 概念{cnt['C']} 小盘{cnt['X']} 断板{cnt['D']}")
        return
    # 顺序硬约束：必须严格 龙头(全部) → 概念(全部) → 小盘(全部) → 断板(全部)
    ORDER = {'L': 0, 'C': 1, 'X': 2, 'D': 3}
    if seq != sorted(seq, key=lambda c: ORDER[c]):
        violations.append(
            f"{where}: 顺序不合规（应为 龙头→概念→小盘人气→断板反包），实际序列 {' '.join(seq)}")


# ==== R100z216：要闻 impacts 改为「主组 8 只 + 次生组 2~4 只」双段结构 ====
# 起因：R90b 允许 1~4 组是为了「一条新闻挂多个相关板块」，但 866bf30 把闸门改成
# 「整条扁平合计 8 只」后，多组只能把 8 只切稀（6+2/5+3），A 股侧实测 0 条用多组，
# 多板块传导实际死亡；而 prompt 仍写「每组恰好 8 只」，导致 AI 每天先写 N×8 再被
# 闸门打回返工。现改为：主组（第 0 组）必须 8 只四类配比完整，次生组 2~4 只只装
# 小盘人气/断板反包（龙头/概念名额归主组），整条合计 8 + 2~12 只。
# 2026-12-11 除虫：常量 MAIN_GROUP_N 已无引用，删除
SUB_MIN_N, SUB_MAX_N = 2, 4    # 次生组只数区间
MAX_IMPACT_GROUPS = 4          # 主组 1 + 次生组最多 3
SUB_CATS = ('X', 'D')          # 次生组只允许 小盘人气 / 断板反包


def check_sub_group(stocks, where, violations):
    """次生组：2~4 只、只装小盘人气/断板反包、主板过滤、组内 code 互异、组内顺序 X→D。"""
    if not isinstance(stocks, list) or not stocks:
        violations.append(f"{where}: stocks 缺失或为空（次生组应为 {SUB_MIN_N}~{SUB_MAX_N} 只）")
        return
    n = len(stocks)
    if not (SUB_MIN_N <= n <= SUB_MAX_N):
        violations.append(
            f"{where}: 次生组共 {n} 只（应为 {SUB_MIN_N}~{SUB_MAX_N} 只；主组已占 8 只四类名额，"
            f"次生组只装小盘人气/断板反包）")
        return
    for s in stocks:
        if not isinstance(s, dict):
            violations.append(f"{where}: stocks 含非对象元素")
            return
        if board_bad(s.get('code')):
            violations.append(f"{where}: 含非沪深主板标的 {s.get('code')} {s.get('name', '')}")
    codes = [str((s or {}).get('code')) for s in stocks]
    if len(set(codes)) != n:
        violations.append(f"{where}: 组内标的 code 存在重复（{len(set(codes))} 只互异，应为 {n} 只互不相同）")
        return
    seq = [cat_of((s or {}).get('note', '')) for s in stocks]
    if '?' in seq:
        violations.append(
            f"{where}: {seq.count('?')} 只标的 note 前缀无法识别四类身份"
            f"（须以 断板反包/板块龙头/相关概念/小盘 开头）")
        return
    bad = [c for c in seq if c not in SUB_CATS]
    if bad:
        violations.append(
            f"{where}: 次生组含 {len(bad)} 只非「小盘人气/断板反包」标的"
            f"（龙头 L{seq.count('L')}/概念 C{seq.count('C')} 名额归主组，次生组只做补充分支）")
        return
    ORDER = {'L': 0, 'C': 1, 'X': 2, 'D': 3}
    if seq != sorted(seq, key=lambda c: ORDER[c]):
        violations.append(f"{where}: 次生组顺序不合规（应为 小盘人气→断板反包），实际序列 {' '.join(seq)}")


def check_impacts(nw, where, violations):
    """五节要闻 impacts 统一校验（R100z216）：主组 8 只四类配比 + 次生组各 2~4 只。"""
    imps = [im for im in (nw.get('impacts') or []) if isinstance(im, dict)]
    if not imps:
        violations.append(f"{where}: impacts 缺失或为空")
        return
    if len(imps) > MAX_IMPACT_GROUPS:
        violations.append(
            f"{where}: impacts 分组数 {len(imps)}（上限 {MAX_IMPACT_GROUPS} 组＝主组 1 + 次生组最多 3）")
        return
    check_tiered(imps[0].get('stocks'),
                 f"{where}.impacts[0]({(imps[0].get('theme') or '')[:14]})", violations)
    for j in range(1, len(imps)):
        check_sub_group(imps[j].get('stocks'),
                        f"{where}.impacts[{j}]({(imps[j].get('theme') or '')[:14]})", violations)
    # 跨组复用硬闸：同一 code 不得同时出现在主组与任一次生组（同一只票挂两个板块）
    codes = [str((s or {}).get('code')) for im in imps
             for s in (im.get('stocks') or []) if isinstance(s, dict)]
    dup = sorted({c for c in codes if codes.count(c) > 1})
    if dup:
        violations.append(f"{where}: 同一标的跨 impacts 分组重复出现 {dup[:5]}（同一只票不得挂两个板块）")


# 2026-12-04 用户「全部修复掉，深度不变」：AI 会把 direction 写成「利多/利空」，
# 旧逻辑一律补成「中性」——**信息丢了**（利空本意是看跌），于是每轮都要人工再改一遍。
# 这里按语义映射到三值；映射不出来的才回落「中性」，校验强度不减。
DIR_ALIAS = {
    '利多': '看涨', '利好': '看涨', '偏多': '看涨', '上涨': '看涨', '看多': '看涨', '↑': '看涨',
    '走强': '看涨', '偏强': '看涨', '强势': '看涨', '上升': '看涨', '拉涨': '看涨',
    '利空': '看跌', '偏空': '看跌', '下跌': '看跌', '看空': '看跌', '↓': '看跌',
    '走弱': '看跌', '偏弱': '看跌', '弱势': '看跌', '承压': '看跌', '回落': '看跌', '下行': '看跌',
    '中性': '中性', '震荡': '中性', '平稳': '中性', '横盘': '中性', '整理': '中性',
    '观望': '中性', '胶着': '中性', '分歧': '中性',
}


def _norm_direction(v):
    """返回 (规范值, 是否映射过)。合法值原样返回。"""
    if v in VALID_DIR:
        return v, False
    t = str(v or '').strip()
    if t in DIR_ALIAS:
        return DIR_ALIAS[t], True
    for k, out in DIR_ALIAS.items():
        if k and k in t:
            return out, True
    return '中性', False


AI_DIR_WORDS = ('走强', '偏强', '中性', '偏弱', '承压')
AI_DIR_ALIAS = {'走强': '走强', '强势': '走强', '看涨': '走强', '上涨': '走强', '拉升': '走强',
                '偏强': '偏强', '走多': '偏强', '偏多': '偏强',
                '中性': '中性', '震荡': '中性', '横盘': '中性', '整理': '中性', '观望': '中性',
                '胶着': '中性', '分歧': '中性',
                '偏弱': '偏弱', '偏空': '偏弱', '走弱': '偏弱', '回落': '偏弱', '下行': '偏弱',
                '承压': '承压', '看跌': '承压', '下跌': '承压', '杀跌': '承压'}


def _norm_ai_direction(v):
    """把方向文本归一到五档。返回 (值, 是否映射)。"""
    t = str(v or '').strip()
    if t in AI_DIR_WORDS:
        return t, False
    if t in AI_DIR_ALIAS:
        return AI_DIR_ALIAS[t], True
    for k, out in AI_DIR_ALIAS.items():
        if k and k in t:
            return out, True
    return '中性', False


def check_ai_direction(D, dry_run=False):
    """aiPrediction.sectors[].direction 须为 看涨/看跌/中性（2026-12-14）。

    事故背景（用户问「中性那么久只有 1 条」）：47 个交易日 282 条预测里，
    AI 只写过「偏强/承压/走强/看涨/中性」5 种词，**中性仅 1 条**——
    因为它一直在二选一，从不给「震荡」。结果：预测复盘里中性组永远样本不足，
    而且「强行给方向」会把震荡日的蒙对也算成命中，抬高成绩。
    词表是**五档**：走强 / 偏强 / 中性 / 偏弱 / 承压（2026-12-14 扩档）。

    原来只有三档（走强/偏强/承压）——**结构上不存在「中性」**，于是预测复盘的中性组永远 0~1 条
    （用户问「中性那么久只有 1 条是不是 bug」）。扩档后 AI 才有位置表达「震荡」。
    """
    warns = []
    for i, sec in enumerate((D.get('aiPrediction') or {}).get('sectors') or []):
        if not isinstance(sec, dict):
            continue
        d = sec.get('direction')
        if d in AI_DIR_WORDS:
            continue
        nv, mapped = _norm_ai_direction(d)
        msg = ("aiPrediction.sectors[%d](%s): direction=%r 不是三值枚举"
               % (i, str(sec.get('sector') or '')[:12], d))
        if dry_run:
            warns.append(msg + "（--no-fix 只报不补）")
        else:
            sec['direction'] = nv
            warns.append(msg + " → 归一为 %s" % nv + ("（语义映射）" if mapped else ""))
    return warns


def fix_direction_inplace(D, dry_run=False):
    """macroNews/intlNews/bankViews 每条应带 direction（看涨/看跌/中性）；缺失/非法自动补为 中性。

    R100z291 修空转：原实现只有「检查 + 修复」一个函数，main 里写成
    `fix_direction_inplace(D) if not no_fix else []`——于是 7 条自动化（全带 --no-fix）
    **从来没有执行过 direction 检查**，而 main 尾部仍无条件打印「均含合法 direction」。
    实证：2026-11-01 21:00 步把 us.macroNews/intlNews/bankViews 七条写成 `level`，
    `validate --no-fix --scope us` 报 ALL OK，最后靠 check_automations B6 才抓到。
    dry_run=True 时只检查、只报告，不动 D。
    """
    warns = []
    for mk in ('ashare', 'us'):
        sec = D.get(mk) or {}
        for key in DIR_KEYS:
            for i, nw in enumerate(sec.get(key) or []):
                if not isinstance(nw, dict):
                    continue
                d = nw.get('direction')
                if d not in VALID_DIR:
                    if dry_run:
                        warns.append(
                            f"{mk}.{key}[{i}]({(nw.get('sector') or '')[:14]}): direction 缺失/非法"
                            f"（{d!r}）—— 必须由本步写对（--no-fix 只报不补）")
                    else:
                        nv, mapped = _norm_direction(d)
                        nw['direction'] = nv
                        warns.append(
                            f"{mk}.{key}[{i}]({(nw.get('sector') or '')[:14]}): direction 缺失/非法"
                            f"（{d!r}）→ 自动归一为 {nv}" + ("（语义映射）" if mapped else ""))
    return warns


def check_impact_count(D):
    """五节要闻 impacts 分组数上限检查（R90b B方案：分组数 1~4、宁少勿凑——theme 必须与
    新闻传导链相关，允许只挂 1~2 组；仅对 >4 超上限输出 WARNING，不阻断部署）。"""
    warns = []
    for mk in ('ashare', 'us'):
        sec = D.get(mk) or {}
        for key in ('bullNews', 'bearNews', 'macroNews', 'intlNews', 'bankViews'):
            for i, nw in enumerate(sec.get(key) or []):
                if not isinstance(nw, dict):
                    continue
                n_imp = len(nw.get('impacts') or [])
                if n_imp > 4:
                    warns.append(
                        f"{mk}.{key}[{i}]({(nw.get('sector') or '')[:14]}): impacts 分组数 {n_imp}"
                        f"（上限 4 组＝主组 1 + 次生组最多 3，应精简为实际受影响板块）")
    return warns


def _bigrams(s):
    s = re.sub(r'\s+', '', str(s or ''))
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else {s}


def check_news_quality(D):
    """R90b B/C 方案软闸门（全部 WARN，不阻断部署）：
    a) theme 相关性：impact theme 与该条 title+summary 无任何二字片段交集 → 可能凑板块；
    b) 组内重复凑数：同一 impact 组内同 code 出现 >1 次，超额（重复只数）>2 → WARN；
    c) 条目级复用：同一条要闻内同一标的跨组出现（R100z216：已升为 `check_impacts` 硬闸，
       此处仅保留兜底 WARN，正常数据不会触发）；
    d) 跨节同主题重复：同一卡内同一 sector 出现在 ≥2 节 → WARN（美债既看涨又中性类问题）。
    e) 主角板块（R91e）：第一组 theme 与 title/summary 无二字交集 → WARN（主角板块缺席、只挂外围板块类问题）。"""
    warns = []
    for mk in ('ashare', 'us'):
        sec = D.get(mk) or {}
        sector_secs = {}
        for key in ('bullNews', 'bearNews', 'macroNews', 'intlNews', 'bankViews'):
            for i, nw in enumerate(sec.get(key) or []):
                if not isinstance(nw, dict):
                    continue
                label = f"{mk}.{key}[{i}]({(nw.get('sector') or '')[:14]})"
                text = str(nw.get('title') or '') + str(nw.get('summary') or '')
                text_bg = _bigrams(text)
                entry_cnt = {}
                for j, imp in enumerate(nw.get('impacts') or []):
                    if not isinstance(imp, dict):
                        continue
                    th = str(imp.get('theme') or '')
                    if th and not (_bigrams(th) & text_bg):
                        if j == 0:
                            warns.append(f"{label}.impacts[0](theme={th[:12]}): 第一组非主角板块且与新闻无传导关联（R91e：第一组必须是消息主角板块本身，如黄金新闻第一组应为「贵金属」而非「饰品」）")
                        else:
                            warns.append(f"{label}.impacts[{j}](theme={th[:12]}): theme 未在 title/summary 传导链出现，疑似凑板块（B口径：宁少勿凑）")
                    stocks = imp.get('stocks') or []
                    from collections import Counter
                    cc = Counter(str(s.get('code')) for s in stocks if isinstance(s, dict))
                    dup_extra = sum(v - 1 for v in cc.values() if v > 1)
                    if dup_extra > 2:
                        dnames = {str((s or {}).get('code')): (s or {}).get('name') for s in stocks if isinstance(s, dict)}
                        dups = {dnames.get(k, k): v for k, v in cc.items() if v > 1}
                        warns.append(f"{label}.impacts[{j}]({th[:12]}): 组内标的重复凑数 {dups}（重复 {dup_extra} 只 >2；小板块允许少量复用但须换 note 角度）")
                    for s in stocks:
                        if isinstance(s, dict):
                            entry_cnt[str(s.get('code'))] = entry_cnt.get(str(s.get('code')), 0) + 1
                over = {k: v for k, v in entry_cnt.items() if v > 3}
                if over:
                    warns.append(f"{label}: 同一标的在条目内跨组复用 {over}（R100z216 起硬闸已禁跨组重复，此条仅作兜底提示）")
                sector_secs.setdefault(str(nw.get('sector') or ''), set()).add(key)
        for sv, keys in sector_secs.items():
            if sv and len(keys) >= 2:
                warns.append(f"{mk}: 同主题「{sv[:16]}」跨节出现在 {sorted(keys)}（C口径：同一事件只保留一条，方向冲突以最新事件为准）")
    return warns


def check_freshness(D):
    """ashare.updatedAt 与 tradeDate 日期不一致 → WARN（防止行情数据新鲜但时间戳停留在旧日）。"""
    a = D.get('ashare') or {}
    td = str(a.get('tradeDate') or '')
    ua = str(a.get('updatedAt') or '')
    m = re.match(r'(\d{4}-\d{2}-\d{2})', ua)
    if td and m and m.group(1) != td:
        return [f"ashare.updatedAt 日期({m.group(1)})与 tradeDate({td}) 不一致——行情数据可能已更新但时间戳未刷新，请核对"]
    return []


def check_horizon(D):
    """R91：macroNews/intlNews/bankViews 每个 impact 须带 horizon（长线/短线）→ 缺失/非法 WARN。"""
    warns = []
    for mk in ('ashare', 'us'):
        sec = D.get(mk) or {}
        for key in ('macroNews', 'intlNews', 'bankViews'):
            for i, nw in enumerate(sec.get(key) or []):
                if not isinstance(nw, dict):
                    continue
                for j, imp in enumerate(nw.get('impacts') or []):
                    if not isinstance(imp, dict):
                        continue
                    hz = imp.get('horizon')
                    if hz not in ('长线', '短线'):
                        warns.append(
                            f"{mk}.{key}[{i}].impacts[{j}]({imp.get('theme', '')}): "
                            f"horizon 缺失或非法（{hz!r}），须为「长线」或「短线」")
    return warns


# ── R100z152g（2026-10-19）：叙事型 deduce 白名单 + scope 分派 ─────────────────────
# 实发事故：ashare.fundNote_deduce.conf='中确信'（应为「中等确信」）溜过原闸门并上线——
# 原 check_deduce 只扫 aiPrediction.sectors，19:30 run 照它的报错修掉了 sectors 内 5 处同错、
# 唯独漏掉闸门外的这 1 处（git 实证：「中确信」6→1、「中等确信」61→66）。
# 分派原则 =「写它的任务跑哪个 scope」，与 check_logic_depth(ai) / check_reason_depth(us) 对齐：
#   ai 组 = 决策链（aiPrediction + A股利好/利空卡）
#   us 组 = 叙事段落（A股/美股 板块理由、五节要闻、题材掘金 + ashare.fundNote_deduce）
# 不入白名单：量化池（harmonic/breakoutPool）的 deduce 恒为 None（纯指标页
#   by-design 占位，2026-10-19 实测 99 处全 None）。
# 列表节点用「有则校验」语义（deduce 缺失/非对象 = 未启用，跳过）；仅 aiPrediction.sectors
#   保持「缺失即 FAIL」旧语义（三候挑选股是前端推演段硬依赖）。
_NARRATIVE_DEDUCE_AI = (
    ('aiPrediction', 'sectors', True),
)
_NARRATIVE_DEDUCE_US = (
    ('ashare', 'sectorsUp', False), ('ashare', 'sectorsDown', False),
    ('ashare', 'themePicks', False),
    ('ashare', 'bullNews', False), ('ashare', 'bearNews', False),
    ('ashare', 'macroNews', False), ('ashare', 'intlNews', False),
    ('ashare', 'bankViews', False),
    ('us', 'sectorsUp', False), ('us', 'sectorsDown', False),
    ('us', 'bullNews', False), ('us', 'bearNews', False),
    ('us', 'macroNews', False), ('us', 'intlNews', False),
    ('us', 'bankViews', False),
)


def _dd_validate(d, tag, hards, warns):
    """单条 deduce 结构校验（R100z152g：自 check_deduce 抽出，供白名单各节点复用）。
    结构缺失/枚举非法 → hard（阻断部署）；文本过短 → warn。d 须为 dict（调用方保证）。"""
    cands = d.get('cands')
    if not isinstance(cands, list) or len(cands) != 2:
        cnt = 0 if cands is None else (len(cands) if isinstance(cands, list) else f"非列表({type(cands).__name__})")
        hards.append(f"{tag}: deduce.cands 必须恰好 2 个候选（当前 {cnt} 个）")
    for k, c in enumerate(cands if isinstance(cands, list) else []):
        if not isinstance(c, dict) or not str(c.get('text') or '').strip():
            hards.append(f"{tag}: deduce.cands[{k}] 缺 text 推演内容")
    conf = d.get('conf')
    if conf not in ('高确信', '中等确信', '推测', '直觉'):
        hards.append(f"{tag}: deduce.conf 非法（{conf!r}），须取 高确信/中等确信/推测/直觉 之一（禁方向词）")
    counter = d.get('counter')
    if not isinstance(counter, str) or not counter.strip():
        hards.append(f"{tag}: deduce.counter 反证缺失或为空（R99p：不分确信度必列）")
    for key in ('main', 'counter'):
        v = d.get(key)
        if isinstance(v, str):
            # R100z173/R100z175：前缀判定改用 common._DD_PREFIX_RE（单一事实源），
            # 覆盖 冒号 / 「是」 / 「在<标记词>：」 / 裸拼 四种真实形态，
            # 谓语白名单（成立/不成立/已被证伪…）不误伤。禁止在本文件另写正则。
            _pm = _DD_PREFIX_RE.match(v)
            if _pm:
                _lbl = '主推' if _pm.group(0).strip().startswith('主推') else '反证'
                hards.append(f"{tag}: deduce.{key} 自带「{_pm.group(0).strip()[:12]}」前缀"
                             f"（R100z175：渲染层会补「{_lbl}：」→ 页面重复成"
                             f"「{_lbl}：{_lbl}…」）")
            if len(v.strip()) < 6:
                warns.append(f"{tag}: deduce.{key} 过短（{len(v.strip())} 字），推演信息量不足")


def check_deduce(D, scope='all'):
    """R99m/R99o/R99p：aiPrediction 每板块必须内嵌 deduce 三候选推演（前端推演段依赖）。
    结构性缺失（deduce 非对象 / cands 数≠2 / conf 非枚举 / counter 缺失或为空 / 自带「主推：」「反证：」前缀）
    → 硬违规（FAIL，阻断部署）；cands 文本过短等质量项 → WARN。

    R100z152g：白名单扩到全部叙事型 deduce 节点，按 scope 过滤（ai 组 / us 组，见上方注释）。"""
    hards, warns = [], []
    targets = []
    if scope in ('all', 'ai'):
        targets += _NARRATIVE_DEDUCE_AI
    if scope in ('all', 'us'):
        targets += _NARRATIVE_DEDUCE_US
    for mkt, key, required in targets:
        arr = (D.get(mkt) or {}).get(key) or []
        if not isinstance(arr, list):
            warns.append(f"{mkt}.{key} 非列表（{type(arr).__name__}），deduce 校验跳过")
            continue
        for i, item in enumerate(arr):
            if not isinstance(item, dict):
                continue
            nm = str(item.get('name') or item.get('sector') or item.get('title') or '')[:14]
            tag = f"{mkt}.{key}[{i}]({nm})"
            d = item.get('deduce')
            if not isinstance(d, dict):
                if required:
                    hards.append(f"{tag}: 缺 deduce 三候选推演对象（R99m 内嵌硬约束，前端推演段将空白）")
                continue
            _dd_validate(d, tag, hards, warns)
        if required and not arr:
            warns.append(f"{mkt}.{key} 为空，deduce 校验跳过")
    if scope in ('all', 'us'):
        d = (D.get('ashare') or {}).get('fundNote_deduce')
        if isinstance(d, dict):
            _dd_validate(d, 'ashare.fundNote_deduce', hards, warns)
    return hards, warns


def check_exp(D):
    """R100z11：aiPrediction.sectors[].exp —— 4c 的 price-in / 四象限落位结构化成字段（前端徽章 + 脚本可校验的前提）。
    带 exp 就必须字段完整；exp.layer=='E' 时该板块 confidence 不得为「高」
    （预期层上限「中等确信」，对应 08:30 禁令⑰）。E 层字段不齐 → 硬违规 FAIL。"""
    hards, warns = [], []
    for i, s in enumerate((D.get('aiPrediction') or {}).get('sectors') or []):
        if not isinstance(s, dict):
            continue
        tag = f"aiPrediction.sectors[{i}]({str(s.get('sector'))[:14]})"
        exp = s.get('exp')
        if not isinstance(exp, dict) or not exp:
            continue  # 未声明预期层 → 不在机械校验范围（散文口径仍有效）
        if exp.get('layer') not in ('F', 'E', 'O'):
            hards.append(f"{tag}: exp.layer 非法（{exp.get('layer')!r}），须为 F/E/O 之一")
        if exp.get('layer') == 'E':
            if str(s.get('confidence')) == '高':
                hards.append(f"{tag}: 预期层(E) 标了「高确信」，上限只能是「中等确信」（R100z9 禁令⑰）")
            pi = exp.get('priceIn')
            if isinstance(pi, bool) or not isinstance(pi, (int, float)) or not -100 <= pi <= 200:
                hards.append(f"{tag}: exp.priceIn 须为 -100~200 的数值（当前 {pi!r}）")
            if not str(exp.get('priceInBasis') or '').strip():
                hards.append(f"{tag}: exp.priceInBasis 为空（须写「窗口期板块累计 +X%、龙头 N 连板、扩散 M 只」可核查依据）")
            if str(exp.get('verdict') or '') not in ('加确认', '维持', '兑现降级'):
                hards.append(f"{tag}: exp.verdict 非法（{exp.get('verdict')!r}），须为 加确认/维持/兑现降级 三选一")
            if '×' not in str(exp.get('quad') or ''):
                warns.append(f"{tag}: exp.quad 未写成「公布值×price-in」四象限格式（当前 {exp.get('quad')!r}）")
    return hards, warns


def check_stockcheck(D):
    """R100z11：verification.stockCheck —— 验证颗粒度下移到标的层面（方向对但 8 只全选错必须被检出）。
    hitN 须 0~8 整数、alignRate 须 = hitN/8、avgPct 须数值，details 条数对齐 sectors → WARN。"""
    ap = D.get('aiPrediction') or {}
    # R100z12 闸门口径修正：verification 由 19:30 叙事步填写，08:30（盘前）与周日（date=下周一）
    # 按设计就是 null，此时「stockCheck 缺失」属正常，绝不能报成每日必现的假 WARN
    #（否则 08:30 的 5.5 校验会出现一个永远修不好的 WARN，逼 AI 反复绕）。
    if not isinstance(ap.get('verification'), dict):
        return []
    v = ap['verification']
    sc = v.get('stockCheck')
    if sc is None:
        # 当日既已写了 verification 却没有 stockCheck → 才真正属于漏项
        return ["顶层 aiPrediction.verification 已写但 stockCheck 缺失（R100z11：标的层面验证未落地，"
                "「方向对但选股错」无法被检出）"]
    if not isinstance(sc, list):
        return ["verification.stockCheck 不是数组"]
    warns = []
    n_sec = len(ap.get('sectors') or [])
    if n_sec and len(sc) != n_sec:
        warns.append(f"verification.stockCheck({len(sc)} 条) 与 sectors({n_sec} 个) 不一一对应")
    for i, x in enumerate(sc):
        if not isinstance(x, dict):
            warns.append(f"stockCheck[{i}] 不是对象")
            continue
        nm = str(x.get('sector') or '')[:14]
        n = x.get('hitN')
        if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= 8:
            warns.append(f"stockCheck[{i}]({nm}): hitN 非法（{n!r}），须 0~8 的整数")
            continue
        ar = x.get('alignRate')
        if not isinstance(ar, (int, float)):
            warns.append(f"stockCheck[{i}]({nm}): alignRate 缺失或非法（须 = hitN/8 = {n / 8.0:.3f}）")
        elif abs(ar - n / 8.0) > 0.01:
            warns.append(f"stockCheck[{i}]({nm}): alignRate({ar}) 与 hitN/8({n / 8.0:.3f}) 不一致")
        if not isinstance(x.get('avgPct'), (int, float)):
            warns.append(f"stockCheck[{i}]({nm}): avgPct 缺失或非数值（8 只标的当日平均涨幅）")
    return warns


def check_impact_merge(D):
    """R100z81：同一条要闻内出现多个 theme 完全相同的 impact 分组 → 数据层碎片化
    （本应合并为 1 组 8 只去重）。前端已按 theme 归并兜底，但源头仍须禁止，故 WARN。"""
    warns = []
    from collections import Counter
    for mk in ('ashare', 'us'):
        sec = D.get(mk) or {}
        for key in ('bullNews', 'bearNews', 'macroNews', 'intlNews', 'bankViews'):
            for i, nw in enumerate(sec.get(key) or []):
                if not isinstance(nw, dict):
                    continue
                themes = [str(im.get('theme') or im.get('sector') or '').strip()
                          for im in (nw.get('impacts') or []) if isinstance(im, dict)]
                cnt = Counter(t for t in themes if t)
                for th, c in cnt.items():
                    if c > 1:
                        warns.append(
                            f"{mk}.{key}[{i}]({(nw.get('sector') or '')[:14]}): "
                            f"同 theme「{th}」被拆成 {c} 个 impact 分组（应合并为 1 组 8 只去重，"
                            f"避免前端重复标题 + 稀疏网格）")
    return warns


def check_outlook_depth(D):
    """R100z81：大盘趋势研判 outlook 深度 + 禁英文内部字段名。
    <300 字 → WARN；含 cal_factor / alignRate 等内部变量名 → WARN（CRO 是合法医药术语，不查）。"""
    warns = []
    for mk in ('ashare', 'us'):
        d = (D.get(mk) or {}).get('outlook')
        if not d:
            continue
        text = str(d)
        if len(text) < 300:
            warns.append(f"{mk}.outlook 仅 {len(text)} 字（硬要求 300-500 字，深度不足）")
        for kw in ('cal_factor', 'alignRate'):
            if kw in text:
                warns.append(f"{mk}.outlook 含英文内部字段名「{kw}」（须改写为中文叙述，"
                             f"如「与节前量化给出的落袋/回补倾向一致」）")
        # 2026-12-29：outlook 段落小标题一律 4 个字（与微信推送同规范）
        heads = re.findall(r'【([^】]+)】', text)
        bad = [h for h in heads if len(h.split(' ')[0]) != 4]
        if bad:
            warns.append(f"{mk}.outlook 有非四字小标题：{'、'.join('【'+x+'】' for x in bad[:4])}（【】内一律 4 个字）")
        # 2026-12-29：A股 outlook 的【板块轮动】涨跌板块后必须带概念题材（如 软件开发涨 4.14%（信创·网络安全））
        if mk == 'ashare':
            m = re.search(r'【板块轮动】([\s\S]*?)(?=【|$)', text)
            seg = m.group(1) if m else ''
            if seg and len(re.findall(r'（[^）]{2,}）', seg)) < 2:
                warns.append("ashare.outlook 的【板块轮动】涨跌板块后要带概念题材（至少 2 处「涨 4.14%（信创·网络安全）」）")
    return warns


def check_reason_depth(D):
    """R100z81：板块异动 reason.detail 与题材掘金 logic 深度 + 模板化检测。
    reason.detail <40 字或题材掘金 logic <40 字 → WARN；跨板块高度雷同（模板化套话）→ WARN。"""
    warns = []
    from difflib import SequenceMatcher
    for mk in ('ashare', 'us'):
        sec = D.get(mk) or {}
        for key in ('sectorsUp', 'sectorsDown'):
            for i, s in enumerate(sec.get(key) or []):
                if not isinstance(s, dict):
                    continue
                det = str((s.get('reason') or {}).get('detail') or '').strip()
                if det and len(det) < 40:
                    warns.append(f"{mk}.{key}[{i}]({(s.get('name') or '')[:14]}): 行业原因仅 {len(det)} 字"
                                 f"（<40，须写满 60-110 字含研报/政策/事件催化）")
        for i, t in enumerate(sec.get('themePicks') or []):
            if not isinstance(t, dict):
                continue
            lg = str(t.get('logic') or '').strip()
            if lg and len(lg) < 40:
                warns.append(f"{mk}.themePicks[{i}]({(t.get('event') or '')[:14]}): 逻辑传导仅 {len(lg)} 字"
                             f"（<40，须写满 70-140 字四级传导链）")
    # 模板化：同一市场内多条 reason.detail 两两相似度 ≥0.85（雷同套话）
    for mk in ('ashare', 'us'):
        dets = [str((s.get('reason') or {}).get('detail') or '').strip()
                for s in (((D.get(mk) or {}).get('sectorsUp') or []) + ((D.get(mk) or {}).get('sectorsDown') or []))
                if isinstance(s, dict) and (s.get('reason') or {}).get('detail')]
        n = len(dets)
        hit = False
        for a in range(n):
            if hit:
                break
            for b in range(a + 1, n):
                if len(dets[a]) >= 20 and len(dets[b]) >= 20:
                    if SequenceMatcher(None, dets[a], dets[b]).ratio() >= 0.85:
                        warns.append(f"{mk}: 板块异动行业原因存在高度雷同（相似度 "
                                     f"{SequenceMatcher(None, dets[a], dets[b]).ratio():.0%}），"
                                     f"疑似模板化套话，须按各板块真实催化分别撰写")
                        hit = True
                        break
    return warns


def check_note_leak(D):
    """R100z81：verification / stockCheck 的 note 禁写 alignRate= 等英文内部字段名
    （前端已清洗，但源头须禁止，故 WARN）。"""
    warns = []
    ap = D.get('aiPrediction') or {}
    v = ap.get('verification')
    if not isinstance(v, dict):
        return warns
    for d in (v.get('details') or []):
        if isinstance(d, dict) and ('alignRate' in str(d.get('note') or '') or 'cal_factor' in str(d.get('note') or '')):
            warns.append(f"aiPrediction.verification.details({str(d.get('sector') or '')[:14]}): note 含英文内部字段名（须中文叙述）")
    for sc in (v.get('stockCheck') or []):
        if isinstance(sc, dict) and ('alignRate' in str(sc.get('note') or '') or 'cal_factor' in str(sc.get('note') or '')):
            warns.append(f"aiPrediction.verification.stockCheck({str(sc.get('sector') or '')[:14]}): note 含 alignRate= 等英文内部字段名（前端已清洗，源头须禁写）")
    return warns


def check_calibration(D):
    """R100z11：置信度后验校准门槛落地校验——读 calibration_state.json 的降档门槛，
    当日标「高确信」的条数若超过门槛 → WARN（台账已生效但当日越线）。
    ★R100z13：文件名不带点——GitHub Pages 不发布 dotfile，前端要靠 fetch('calibration_log.json')
    画命中横条，两个台账都必须能在 Pages 上被读到。"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'calibration_state.json')
    if not os.path.exists(path):
        return ["未找到 calibration_state.json（track_calibration.py 未运行，置信度后验校准门槛未生效）"]
    try:
        state = json.load(open(path, encoding='utf-8'))
    except Exception as e:
        return [f"校准台账 calibration_state.json 解析失败（{e}）"]
    warns = []
    secs = (D.get('aiPrediction') or {}).get('sectors') or []
    gates = state.get('gates') or {}
    for key, cap_field in (('高', 'maxHighConf'), ('中', 'maxConf')):
        gate = gates.get(key) or {}
        cap = gate.get(cap_field)
        if cap is None:
            continue
        if cap == 0:
            n = len([s for s in secs if isinstance(s, dict) and str(s.get('confidence')) == '高'])
            if n:
                warns.append(f"校准门槛：「{key}」层已禁用（{gate.get('reason')}），但当日仍标 {n} 条「高确信」")
        elif isinstance(cap, int) and cap == 1:
            n = len([s for s in secs if isinstance(s, dict) and str(s.get('confidence')) == '高'])
            if n > 1:
                warns.append(f"校准门槛：当日最多 1 条「高确信」（{gate.get('reason')}），实际 {n} 条")
    return warns


def _verif_not_due_yet(day, now=None):
    """该日的 verification 还没到产出时点？→ True（此时缺失属正常，不许报）。

    2026-10-26（用户截图 2「需要修复吗」）：`aiPrediction.verification` /
    `openOutlook.verification` 的产出时点是 **T 日 19:30**（叙事步打分写回）。
    而 08:30 一开市就写了新的前瞻——`pos` 有了、`verification` 还是 null，
    于是校验器每天早上必报一次「前瞻兑现闭环断了一天」。

    实测 git 里 14 个 data.js 版本，规律干净得没有例外：
      · `aiPrediction.date` = 当日、且当日 19:30 还没跑（10-26 00:18 / 01:51 / 08:37 / 08:39）
        → verification 一律 null；
      · `aiPrediction.date` = 2026-10-23（19:30 已跑）→ verification 一律是对象（score 0.35）。
    也就是说这不是数据坏了，是**在还没到这个时点就问它**。每晚必报一次的 WARN 等于训练读者
    忽略 WARN——真断的那天会被当成噪音跳过，所以这里必须静默，而不是降级。

    判据（不猜交易日历，只认时点）：日期在未来 → 未到；日期是今天且现在 < 19:30 → 未到；
    其余（日期已过去还缺）→ 真断，照报。解析不出日期时按「已到点」处理（宁可报，不可漏）。
    """
    s = str(day or '')[:10]
    if len(s) != 10:
        return False
    try:
        import datetime as _dt
        d = _dt.date.fromisoformat(s)
        now = now or _dt.datetime.now()
    except Exception:                                       # noqa: BLE001
        return False
    if d > now.date():
        return True
    return d == now.date() and (now.hour, now.minute) < (19, 30)


def check_openoutlook_loop(D):
    """R100z13：开盘前瞻兑现闭环的两头闸门（WARN 级）。

    ★2026-10-01 修隐 bug：本函数原先与下面的「六维度深度」同名 check_openoutlook，
    被后定义者整体覆盖成死代码，闭环闸门一直没接线。现改名 check_openoutlook_loop，
    与 check_openoutlook（深度）并存，两个都在 main 里调用。

    用户拍板口径：T 日 08:30 写 openOutlook（含结构化假设 openOutlook.pos），
    T 日 19:30 叙事步打分开进 openOutlook.verification，T+1 08:30 新前瞻整字段覆盖旧的。
    因此只有「pos 与 verification 不同时出现」才算漏项（单看缺失会每天必报假 WARN）。
    R100z225：这把尺还不够——「同时不出现」在 19:30 之前是必然的，见 _verif_not_due_yet。"""
    warns = []
    oo = D.get('openOutlook')
    if not isinstance(oo, dict):
        return warns
    pos, ver = oo.get('pos'), oo.get('verification')
    has_pos = isinstance(pos, dict)
    has_ver = isinstance(ver, dict)
    if has_pos and not has_ver:
        # R100z225：19:30 之前这份前瞻本来就没打分，缺失是必然的，不报（见 _verif_not_due_yet）。
        if not _verif_not_due_yet(oo.get('date')):
            warns.append("openOutlook.pos 已写但 openOutlook.verification 缺失"
                         "（19:30 叙事步未跑 score_openoutlook.py 打分，或没把结果写回：前瞻兑现闭环断了一天）")
    elif has_ver and not has_pos:
        warns.append("openOutlook.verification 存在但 openOutlook.pos 缺失"
                     "（08:30 未写结构化假设 {tendency,bandLo,bandHi,volExpect}，事后没法核对这份前瞻该不该被判命中）")
    elif has_pos and has_ver:
        for k in ('tendency', 'bandLo', 'bandHi'):
            if pos.get(k) in (None, ''):
                warns.append(f"openOutlook.pos.{k} 缺失（结构化前瞻假设不完整，打分口径会漂）")
                break
        for k in ('score', 'verdict'):
            if ver.get(k) in (None, ''):
                warns.append(f"openOutlook.verification.{k} 缺失（19:30 叙事步打分结果没写全）")
                break
    return warns


def check_verification(D):
    """R99j/R100z6m：顶层 aiPrediction.verification 必须是对象（严禁纯字符串），
    且 details 与 sectors 一一对应 → WARN（不阻断部署，但缺失会导致命中闭环失效）。"""
    warns = []
    ap = D.get('aiPrediction') or {}
    v = ap.get('verification')
    if v is None:
        # R100z225：19:30 之前（以及 date 还是明天时）本来就没有这份验证，不算漏（见 _verif_not_due_yet）。
        if _verif_not_due_yet(ap.get('date')):
            return warns
        return ["顶层 aiPrediction.verification 缺失（R99j：须为对象 {total,hit,miss,summary,details}，"
                "命中验证闭环失效）——该日 19:30 已过仍为空，说明叙事步只写了新预测、没回写打分"]
    if isinstance(v, str):
        return ["顶层 aiPrediction.verification 是字符串，必须是对象（R99j 硬口径）"]
    if not isinstance(v, dict):
        return [f"顶层 aiPrediction.verification 类型异常（{type(v).__name__}），须为对象"]
    if len(v) < 4:
        warns.append(f"aiPrediction.verification 字段不全（当前 {sorted(v.keys())}，缺 total/hit/miss/summary/details 之一）")
    det = v.get('details')
    if isinstance(det, list):
        n_sec = len(ap.get('sectors') or [])
        if n_sec and len(det) != n_sec:
            warns.append(f"aiPrediction.verification.details({len(det)} 条) 与 sectors({n_sec} 个) 不一一对应（R100z6m）")
    else:
        warns.append("aiPrediction.verification.details 缺失或不是数组")
    return warns


def check_openoutlook(D):
    """R98p：顶层 openOutlook 必须存在且六维度齐全（消息面/政策面/外围映射/板块轮动/风险与避险/结论）、
    正文 ≥400 字 → WARN（不阻断部署）。"""
    warns = []
    oo = D.get('openOutlook')
    if not isinstance(oo, dict):
        return ["顶层 openOutlook 缺失或不是对象（开盘前瞻缺失）"]
    content = str(oo.get('content') or '')
    if len(content) < 400:
        warns.append(f"openOutlook.content 仅 {len(content)} 字（硬要求 450-650 字，深度不足）")
    dims = ['消息面', '政策面', '外围映射', '板块轮动', '风险警示', '结论']
    miss = [d for d in dims if f"【{d}】" not in content]
    if miss:
        warns.append(f"openOutlook 缺维度标题：{'、'.join(miss)}")
    return warns


def check_forecast_basis(D, scope='all'):
    """R100z291：forecastBasis 里的指数涨跌幅必须与 indexLine 自洽。

    为什么必须有（2026-11-02 08:30 实测）：周一 08:30 按规则**复用周日 22:00 预生成的
    aiPrediction**（六板块×8 只不重选），但周日版 forecastBasis 的 us/asia 两句里
    还嵌着周日当时的数据（纳指−1.38%/韩股−3.53%），而 indexLine 已被 07:00 侧更新成
    10-30 真值（纳指−2.86%/费半−8.24%）——**同一张卡里两个字段互相打脸**。
    那天靠 AI 自己读出来并重写，但没有任何闸门，所以每个周一都会复现一次。

    判据只做「同一指数、两处数值必须一致」：解析不到的跳过，绝不猜。
    差异 ≥ 0.5pp 判 FAIL（那必然是两天的数据拼在一起）；< 0.5pp 判 WARN（可能是四舍五入）。
    """
    fails, warns = [], []
    if scope == 'us':
        return fails, warns
    ai = D.get('aiPrediction') or {}
    idx_line = str(ai.get('indexLine') or '')
    fb = ai.get('forecastBasis') or {}
    if not idx_line or not isinstance(fb, dict):
        return fails, warns
    base = _parse_idx_pct(idx_line)
    if not base:
        return fails, warns
    for slot in ('us', 'asia'):
        txt = str(fb.get(slot) or '')
        if not txt:
            continue
        for name, val in _parse_idx_pct(txt).items():
            if name not in base:
                continue
            diff = abs(val - base[name])
            if diff >= 0.5:
                fails.append(
                    f'aiPrediction.forecastBasis.{slot}: 「{name}」写 {val:+.2f}%，'
                    f'而 indexLine 是 {base[name]:+.2f}% —— 差 {diff:.2f}pp，'
                    f'是两天数据拼在一起（同一张卡自相矛盾）。按 indexLine 的真值重写这一句；'
                    f'周一复用周日产物时必须逐项核对再改。')
            elif diff > 0.02:
                warns.append(
                    f'aiPrediction.forecastBasis.{slot}: 「{name}」{val:+.2f}% 与 indexLine '
                    f'{base[name]:+.2f}% 有 {diff:.2f}pp 出入（可能四舍五入）')
    return fails, warns


# 同一指数的多种写法 → 归一化。只登记 indexLine / forecastBasis 里真出现过的名字。
_IDX_ALIAS = {
    '道指': '道指', '道琼斯': '道指',
    '纳指': '纳指', '纳斯达克': '纳指',
    '标普500': '标普', '标普': '标普',
    '费城半导体': '费半', '费半': '费半',
    '上证': '上证', '上证指数': '上证',
}
_IDX_RE = re.compile('(' + '|'.join(sorted(_IDX_ALIAS, key=len, reverse=True)) + ')')


def _parse_idx_pct(text):
    """从一段话里抽 {归一化指数名: 涨跌幅%}。方向靠「涨/跌」字或 ± 号判定。

    「纳指跌2.86%收25437」「费半−8.24%」「道指涨 1.2%」都要吃得下。
    同一指数出现多次时取第一次（结论句里先写的那个）。
    """
    out = {}
    for m in _IDX_RE.finditer(text):
        seg = text[m.end():m.end() + 20]
        mm = re.search(r'(涨|跌|升|降|−|-|\+)?\s*(\d+(?:\.\d+)?)\s*%', seg)
        if not mm:
            continue
        key = _IDX_ALIAS[m.group(1)]
        if key in out:
            continue
        sign, val = mm.group(1), float(mm.group(2))
        if sign in ('跌', '降', '−', '-'):
            val = -val
        out[key] = val
    return out


def check_risk_blacklist(D, scope='all'):
    """R100z13：个股硬风险黑名单（FAIL 硬拦）。

    用户口径：一只票遭大股东减持 / 限售解禁 / ST，方向说得再对也会被市场锤，
    命中即换股、不进 8 只池。（R100z276：业绩类公告不看 —— 用户 2026-10-29 明确
    「不看业绩炒股，亏的票也可能利空落地开始涨」，stock_risk_blacklist 已删 loss 维度。）
    本闸读 stock_risk_blacklist.py --write 产出的
    risk_blacklist.json（源不可达的维度走 unknown，不判安全也不算命中）。

    注意：文件缺失只 WARN（脚本还没跑），只有「黑名单里确实有、且又被选进 8 只池」
    才 FAIL——那才是必须拦下来的选股。

    R100z76-④：severity 分级处置——
      red   → FAIL（硬剔，须换股，不进 8 只池）
      orange→ WARN（警示，可保留但需重点关注，不强制换股）
      yellow→ 跳过（仅作风险参考，如股东质押，不报错）
    旧版 JSON 缺 severity 字段时默认按 red 处理（保持硬闸语义，不静默放行）。

    R100z16：scope 决定扫哪些节点——
      all / ai  → aiPrediction.sectors（19:30、08:30、周日任务职责）
      all / us  → us + ashare 五节（07:00、周日任务职责；
                  这两个任务自己就是这些标的的选股者，必须自己过闸，不能
                  把黑名单推给 19:30 叙事步去背，否则等于没闸）
      all / star→ duanban.brief.picks（10:00 职责；star 同样由本任务自己挑，
                  10:00 又禁止池外补股，若不过闸就等于 star 这一支完全没有硬闸）

    ⚠️ R100z41 补记：scope='brief' 原本不在任何分支里，check_risk_blacklist 直接
    返回空、main() 的 violations 也恒为空——「--scope brief 跑出 ALL OK」其实是
    闸门空转，不是真的校验通过。现已按上述口径补齐。"""
    root = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(root, 'risk_blacklist.json')
    # R100z76-④：早期返回统一为 (fails, warns) 二元组，避免 main() 解包崩溃；
    # 文件缺失/损坏属 WARN（脚本还没跑），不硬拦部署（与 docstring 口径一致）。
    if not os.path.exists(path):
        return [], ["未找到 risk_blacklist.json（stock_risk_blacklist.py --write 未跑，"
                "个股硬风险黑名单没进闸门）"]
    try:
        with open(path, encoding='utf-8') as f:
            bl = json.load(f)
    except Exception as e:
        return [], [f"risk_blacklist.json 解析失败（{e}）"]
    if not isinstance(bl, dict):
        return [], ["risk_blacklist.json 结构异常（须含 blacklist 对象）"]

    bl_map = bl.get('blacklist') or {}

    def scan(stocks, where, hard=True, asof=None):
        """hard=True → 这是**选股池**（要买的东西），red 命中即 FAIL「须换股」。
        hard=False → 这是**要闻引用**（只是提到这只票），red 命中降级 WARN：
        新闻里出现 ST 股是事实，要求「换股」是错的口径 —— 真正要拦的是
        「把 ST 股写成受益/推荐标的」（R100z167：600079/600311 被 ST 命中后
        一直以「须换股，不得留在 8 只池」挂在审计里，而它们只在 intlNews/bearNews
        的 impacts 里，根本不在 8 只池 —— 假 FAIL 会训练人忽略真 FAIL）。
        asof=成稿日（仅 star.picks 用）：命中公告日期晚于成稿日 = 事后新增信息，
        当日精选按 prompt 硬约束**不可改写**，降 WARN 并点名「下一交易日自动剔除」。
        """
        for st in (stocks or []):
            if not isinstance(st, dict):
                continue
            code = str(st.get('code') or '').replace('.', '').replace('sh', '').replace('sz', '').zfill(6)
            hit = bl_map.get(str(code))
            if not hit:
                continue
            # R100z76-④：severity 分级处置——red 硬剔(FAIL)、orange 警示(WARN)、yellow 参考(跳过)。
            # 旧版 JSON 缺 severity 字段时默认 red（保持硬闸语义，不静默放行）。
            sev = hit.get('severity') or 'red'
            reasons = '；'.join(hit.get('reasons') or [])
            nm = hit.get('name') or st.get('name') or ''
            if sev == 'red':
                if hard:
                    late = [ds for ds in re.findall(r"(20\d{2}-\d{2}-\d{2})", reasons)
                            if asof and ds > asof]
                    if late:
                        warns_out.append(
                            f"开盘精选事后新增风险(红)：{code} {nm}（{reasons}）@ {where}"
                            f"——命中公告日期 {max(late)} 晚于精选成稿日 {asof}，属成稿后才披露的信息；"
                            f"当日精选不可改写（prompt 硬约束），下一交易日 10:00 用刷新后的黑名单自动剔除")
                    else:
                        out.append(f"个股硬风险黑名单命中(红/硬剔)：{code} {nm}"
                                   f"（{reasons}）——须换股，不得留在 8 只池（R100z13 硬闸）")
                else:
                    warns_out.append(f"要闻引用黑名单标的(红)：{code} {nm}（{reasons}）@ {where}"
                                     f"——引用事实可以，但不得作为受益/推荐标的；"
                                     f"若在 impacts/池里充当受益股，请换非 ST 的同板块替代")
            elif sev == 'orange':
                warns_out.append(f"个股硬风险黑名单命中(橙/警示)：{code} {nm}"
                                 f"（{reasons}）——可保留但需重点关注，不强制换股")
            else:  # yellow / none / 其它：仅风险参考，不报错
                continue

    out, warns_out = [], []
    if scope in ('all', 'ai'):
        for sec in ((D.get('aiPrediction') or {}).get('sectors') or []):
            if isinstance(sec, dict):
                scan(sec.get('stocks'), 'aiPrediction')
    if scope in ('all', 'us'):
        for mk in ('us', 'ashare'):
            sec = D.get(mk) or {}
            for key in ('bullNews', 'bearNews', 'macroNews', 'intlNews', 'bankViews'):
                for nw in (sec.get(key) or []):
                    if not isinstance(nw, dict):
                        continue
                    scan(nw.get('stocks'), f"{mk}.{key}", hard=False)
                    for imp in (nw.get('impacts') or []):
                        if isinstance(imp, dict):
                            scan(imp.get('stocks'), f"{mk}.{key}.impacts", hard=False)
    if scope in ('all', 'brief'):
        # R100z41：🌟开盘精选的 picks 是本任务自己挑的，不许池外补股，
        # 那就必须自己过闸——否则 10:00 整条链路完全没有硬风险拦截面。
        star = (D.get('duanban') or {}).get('brief') or {}
        scan(star.get('picks'), 'duanban.brief.picks', asof=str(star.get('date') or '')[:10] or None)
        # R100z167：断板确认池/观察池也要过一遍。它们是 check_duanban 的机械产物，
        # 没法「要求它换股」（会天天误报），但读者会当反包候选看 —— 命中就 WARN 让人看见。
        db = D.get('duanban') or {}
        for key in ('confirmed', 'watching'):
            scan(db.get(key), f'duanban.{key}', hard=False)
    return out, warns_out


def check_logic_depth(D):
    """R100z15 缺口⑤：内容深度没人管 → 机器兜底。

    体检实测（2026-10-01）：aiPrediction.sectors[].logic 只有 32~55 字，
    而 R98p 定的标准是 110-160 字；更关键的是 validate 里**没有任何闸管字数**——
    写多短全靠 AI 自觉，偷懒了照样上线。这里补上。

    R100z162（2026-10-21）：阈值与提示文案统一到现行 G16 口径（logic 200 / main 60）。
    旧版阈值 40/80 与「写满 110-160 字」是 R98p 时代的数字，照着写 160 字反而会被
    G16 拦下——两套口径打架，等于把 AI 往 FAIL 上引导。现与 audit_pipeline 同源。
        logic < 200 字 → FAIL（G16 地板，低于即拦部署）
        logic < 240 字 → WARN（离 200-260 区间上沿还差一截）
        deduce.main < 60 字 → FAIL（G16 地板）
    """
    hards, warns = [], []
    ai = D.get('aiPrediction') or {}
    for s in (ai.get('sectors') or []):
        if not isinstance(s, dict):
            continue
        nm = str(s.get('sector') or '')[:16]
        lg = str(s.get('logic') or '').strip()
        if len(lg) < 200:
            hards.append(f"aiPrediction.{nm}.logic 仅 {len(lg)} 字（<200，G16 地板）——"
                         f"须按 200-260 字写足映射推演（驱动链/受益环节/验证信号）")
        elif len(lg) < 240:
            warns.append(f"aiPrediction.{nm}.logic 仅 {len(lg)} 字（目标 200-260 字）——偏薄")
        dd = s.get('deduce') or {}
        if isinstance(dd, dict):
            mm = str(dd.get('main') or '').strip()
            if len(mm) < 60:
                hards.append(f"aiPrediction.{nm}.deduce.main 仅 {len(mm)} 字（<60，G16 地板）——"
                             f"主推理由未说清")
    return hards, warns


def check_exit(D):
    """R100z15 缺口③：只有买入、没有卖出 → 每只标的必须带退出纪律。

    exit = {stop, target, falsify}：止损位 / 目标位 / 证伪条件，三者缺一不可。
    止损位若在现价之上（比现价还高）属于明显错误，单独点名。"""
    warns = []
    for s in ((D.get('aiPrediction') or {}).get('sectors') or []):
        if not isinstance(s, dict):
            continue
        nm = str(s.get('sector') or '')[:16]
        for st in (s.get('stocks') or []):
            if not isinstance(st, dict):
                continue
            tag = f"{st.get('code')} {st.get('name') or ''}".strip()
            ex = st.get('exit')
            if not isinstance(ex, dict) or not ex:
                warns.append(f"aiPrediction.{nm}.{tag}: 缺 exit（须含 stop / target / falsify 三项）——"
                             f"没有退出纪律的清单只是「想买什么」，不是交易计划")
                continue
            for k in ('stop', 'target', 'falsify'):
                if not (ex.get(k) or ('' if k == 'falsify' else None)):
                    warns.append(f"aiPrediction.{nm}.{tag}.exit.{k} 缺失")
            stop, last = ex.get('stop'), st.get('lastClose')
            if isinstance(stop, (int, float)) and isinstance(last, (int, float)) and stop >= last:
                warns.append(f"aiPrediction.{nm}.{tag}.exit.stop({stop}) ≥ 现价({last})——"
                             f"止损位在现价上方，逻辑荒谬")
    return warns


def check_stock_pool(D):
    """R100z15 缺口②：选股引擎必须进决策链 —— **但只管「断板反包」这一类槽位**。

    ⚠️ 口径铁律（R100z160c，2026-10-21 用户指出，勿回归）：
        8 只 = ①板块龙头 + ②相关概念股 + ③小盘人气股 + ④断板反包（N 只），
        其中**只有 ④ 必须取自机械池**；①②③ 本来就是 AI 按四类配比表选的
        （「游资/机构偏好的板块票」正落在 ③小盘人气：涨停基因好、换手活跃）。
        所以「池里只有 2 只、AI 选了 6 只池外」**不是违规**，是分层表要求的
        （N=2 → 龙头2 概念2 小盘2 断板2）。判据因此只能是：
            池内有 m 只断板候选（m≥1）而断板槽位一只都没取自池内 → FAIL
            m≥2 而只用了 1 只                                  → WARN
            池内 0 只 / 板块名没对上                             → WARN（全自选，属设计内）
        **禁止**再把「8 只必须整组照抄」或「outside≥2 即 FAIL」写回来：
        它与「每板块恰好 8 只」互斥，照抄必踩线（2026-10-21 08:30 实报）。
    """
    root = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(root, 'stock_pool.json')
    if not os.path.exists(path):
        return ([], ["未找到 stock_pool.json（build_stock_pool.py --write 未跑，"
                     "选股引擎没进决策链，AI 手挑的票无人兜底）"])
    try:
        with open(path, encoding='utf-8') as f:
            pool = json.load(f)
    except Exception as e:
        return ([], [f"stock_pool.json 解析失败（{e}）"])

    by = pool.get('bySector') or {}
    if not isinstance(by, dict) or not by:
        return ([], ["stock_pool.json 里 bySector 为空——机械池没产出，等于没接回决策链"])

    # 复用 build_stock_pool 的板块匹配（避免两份别名表各自漂移）
    try:
        sys.path.insert(0, root)
        import build_stock_pool as bsp
        _, sim, aliases_of = bsp.norm, bsp.sim, bsp.SECTOR_ALIAS
    except Exception:
        bsp = None

    def _segs(x):
        """板块名 → 段列表（按 ·、/，切）。用于段级精确匹配。"""
        return [y.strip() for y in re.split(r'[·、/／,，\s]+', str(x or '')) if y.strip()]

    def find_pool(sector):
        if sector in by:
            return sector, by[sector]
        # R100z160：段级精确匹配（字符 Jaccard 的结构性盲区）。
        # 预测板块名常写「大类」而池键是「大类·细分」——'半导体设备' vs '半导体设备·国产替代'
        # 去噪后 Jaccard 只有 0.375 < 0.5，'通信设备' vs '通信设备·光模块' 0.333 < 0.5，
        # 于是两个板块明明有机械候选却被判「无该板块候选」→ 照抄约束对它们整轮失明。
        # 只做**整段相等**（不做子串，避免 '消费电子' 被 '消费·食品加工' 的 '消费' 误牵）。
        ss = _segs(sector)
        if ss:
            for k, v in by.items():
                ks = _segs(k)
                if ks and (ss[0] == ks[0] or ss[0] in ks or ks[0] in ss):
                    return k, v
        if bsp:
            al = aliases_of.get(sector, [])
            best, bs = None, 0.0
            for k in by:
                s = sim(sector, k)
                ali = any((a == k) or (k in a) or (a in k) for a in al)
                if ali:
                    return k, by[k]
                if s > bs:
                    best, bs = k, s
            if bs >= 0.5:
                return best, by[best]
        return None, None

    hards, warns = [], []

    # R100z17 时序闸（2026-10-01 体检发现的结构性缺陷）：
    # 机械池若用「比预测更新的收盘数据」重算，再拿去考当日早上写死的预测，必然零交集——
    # 那不是 AI 自选违规，是检验时序错位。
    # R100z163（2026-10-21）修正判据：原来拿 pool['date'] 比 pred_date，而 date 是
    # **建键所对的预测日**（= aiPrediction.date）。08:30 盘前按当日板块名重键后
    # （build_stock_pool.py --sectors），date 直接等于 pred_date → 时序闸每天误触发，
    # 「④ 断板必须取自池内」这条硬约束整天降级成提示 —— 又一个「规则看着在、其实从不执行」。
    # 改用新增的 candidateDate（候选数据源的交易日 ashare.tradeDate）：
    #   08:30 重键 → candidateDate = 前一交易日 < pred_date → 照抄约束**生效**（这是本意）
    #   19:30（16:00 数据步已更新当日收盘）→ candidateDate = 当日 = pred_date → 降级为提示
    # 旧快照无 candidateDate 时回落到 date，行为与改动前完全一致。
    pred_date = str((D.get('aiPrediction') or {}).get('date') or '')
    pool_date = str(pool.get('date') or '')
    pool_src_date = str(pool.get('candidateDate') or pool_date or '')
    if pred_date and pool_src_date and pool_src_date >= pred_date:
        warns.append(f"stock_pool.json 的候选数据日({pool_src_date}) 不早于 aiPrediction(date={pred_date})："
                     f"机械池是用不早于预测日的收盘数据重算的，08:30 定稿的预测无从照抄，"
                     f"照抄约束降级为提示；下一交易日的 07:00/08:30/周日校验仍按同一规则硬拦（R100z17 时序闸）")
        return [], warns

    # R100z160c：判据改为「断板槽位是否取自池内」，不再拿 8 只整体算池外数。
    # 分层表（TIERS）才是配比的唯一事实源；本函数不重复校验配比，只校验「选择权是否上交」。
    idle, filled = [], 0     # idle=池内无该板块；filled=真·有机械候选的板块数

    def _code(x):
        return str(x or '').replace('.SH', '').replace('.SZ', '').zfill(6)

    for s in ((D.get('aiPrediction') or {}).get('sectors') or []):
        if not isinstance(s, dict):
            continue
        sector = str(s.get('sector') or '')
        if not sector:
            continue
        key, lst = find_pool(sector)
        via_global = False
        stocks = [st for st in (s.get('stocks') or []) if isinstance(st, dict)]
        chosen = {_code(st.get('code')) for st in stocks if st.get('code')}
        # 断板槽位＝note 以「断板反包」开头的那几只（与 check_tiered 同一套 cat_of 识别）
        db_chosen = {_code(st.get('code')) for st in stocks
                     if st.get('code') and cat_of(st.get('note')) == 'D'}
        if lst is None:
            # R100z167（2026-10-21 用户实报「怎么那么多遗留问题」）：
            # 旧逻辑在这里 WARN 一句「板块名未对齐，属设计内」就 continue —— 等于
            # 「④ 断板必须取自池内」对这批板块**整轮失明**，而页面看上去一切正常。
            # 池键是 AI 自由文本板块名、与同花顺行业名天然会漂移，靠人每天手动重键不是修法。
            # 兜底改为「全池断板候选」：范围比单板块大，但**绝不会把 AI 凭空捏的票当成池内票**，
            # 硬约束因此永不失明；键对上时仍走上面的板块级精确核对。
            gl = [it for v in by.values() for it in (v or [])
                  if str(it.get('src') or '').startswith('断板')]
            if not gl:
                idle.append(sector)
                warns.append(f"aiPrediction.{sector}: 机械池内无同名板块（板块名未对齐），"
                             f"且全池无任何断板候选——断板槽位按四类配比表自选，须在汇报点名")
                continue
            lst = gl
            via_global = True
            warns.append(f"aiPrediction.{sector}: 板块名与池键未对齐（池按上一交易日板块建键）"
                         f"——已改用**全池 {len(gl)} 只断板候选**核对，「④ 断板必须取自池内」照常生效；"
                         f"08:30 定完板块名后按当日名重键可恢复板块级精确核对"
                         f"（build_stock_pool.py --write --sectors \"…\"）")
        tag = '（池键未对齐，按全池断板候选核对）' if via_global else ''
        cand = {_code(x.get('code')) for x in lst}
        cand.discard('000000')
        if not cand:
            idle.append(sector)
            warns.append(f"aiPrediction.{sector}: 机械池该板块存在但候选为 0 只——"
                         f"断板槽位按四类配比表自选（N=0 → 龙头2 概念2 小盘4），须在汇报点名")
            continue
        filled += 1
        if not chosen:
            continue

        # 池内「断板反包」类候选（其余 src=谐波/强势/补位 可填任何槽位，不作硬约束）
        db_pool = {_code(x.get('code')) for x in lst
                   if str(x.get('src') or '').startswith('断板')}
        db_pool.discard('000000')
        used_db = db_chosen & cand          # 断板槽位里取自池内的
        used_all = chosen & cand            # 任意槽位里取自池内的（谐波/强势被用上也算）
        # R100z165（2026-10-21 全链路体检·L4 未撞型）：原来 need_db = min(len(db_pool), 5)，
        #   拿「池内候选数」当应使用数。只要池里断板候选多于今日断板槽位数就必然误报：
        #   实测造 3 只池内候选、AI 断板槽位只有 1 个（TIERS[1]=(2,2,3) 合规），
        #   却报「断板候选 3 只，只用了 1 只」——槽位只有 1 个，物理上不可能用 3 只。
        #   槽位数 = len(db_chosen)（note 以「断板反包」开头的只数），应使用数不能超过它。
        #   池内 3/槽位 1/用 1 → 不报；池内 2/槽位 2/用 1 → 才报（那才是真的漏用）。
        need_db = min(len(db_pool), len(db_chosen)) or 0

        if db_pool and not used_db:
            hards.append(f"aiPrediction.{sector}: 机械池{tag}有 {len(db_pool)} 只断板反包达标候选"
                         f"（{'、'.join(sorted(db_pool)[:5])}），断板槽位却 {len(db_chosen)} 只全部自选"
                         f"——断板这一类必须取自池内，AI 只保留解释权、交出选择权（R100z15）")
        elif len(db_pool) >= 2 and len(used_db) < need_db:
            warns.append(f"aiPrediction.{sector}: 机械池{tag}断板候选 {len(db_pool)} 只，"
                         f"断板槽位只用了 {len(used_db)} 只"
                         f"（{'、'.join(sorted(db_pool - used_db)[:4])} 未用）——"
                         f"须在 note 说明取舍理由（黑名单换股可接受）")
        elif used_all:
            # 正常：池里有货也用了；池外的那几只按四类配比表补（不是「补位」，别再说成违规）
            extra = len(chosen) - len(used_all)
            if extra > 0:
                warns.append(f"aiPrediction.{sector}: 池内用 {len(used_all)} 只 + "
                             f"四类配比自选 {extra} 只（机械池共 {len(cand)} 只）——"
                             f"属设计内，须在汇报点名「该板块机械池仅 {len(cand)} 只」")

    if idle and filled == 0:
        warns.append(f"⚠️ 机械池本轮对该批板块整体无候选：{len(idle)} 个板块（{'、'.join(idle)}）"
                     f"在 stock_pool.json(建键日={pool_date}/候选数据日={pool_src_date}) 里找不到同名板块——"
                     f"断板槽位整轮只能按四类配比表自选（①②③ 本就自选，受影响的是 ④ 断板一类）；"
                     f"若只是板块名对不上（池按上一交易日板块建键），**按当日板块名重键即可**："
                     f"build_stock_pool.py --write --sectors \"{'，'.join(idle[:6])}\"（R100z163）；"
                     f"若重键后仍为 0 只，才是候选真没货（须在汇报逐条点名）")
    return hards, warns


def check_source_names(D):
    """R91h/R91j 来源命名软闸门：全文只允许「彭博社」「路透社」「华尔街日报」，
    出现 彭博新闻社/路透通讯社/WSJ 或简称「彭博」「路透」→ WARN（不阻断部署）。
    2026-12-27：机构专名「彭博新能源财经」（BloombergNEF）不是「彭博社」的简称，命中后先剔除再判。"""
    forb = re.compile(r'彭博新闻社|路透通讯社|WSJ')
    short = re.compile(r'彭博(?!社)|路透(?!社)')
    hits = []

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str):
            s = o.replace('彭博新能源财经', '')   # 机构专名，不算来源简称违规
            if forb.search(s):
                hits.append('旧全称/WSJ: ' + o[:44])
            elif short.search(s):
                hits.append('简称: ' + o[:44])
    walk(D)
    out = [f"来源命名违规（只允许 彭博社/路透社/华尔街日报）：{h}" for h in hits[:8]]
    if len(hits) > 8:
        out.append(f"……另有 {len(hits) - 8} 处同类违规")
    return out


def check_news_sources(D):
    """R100z53：新闻来源白名单机器闸（软拦——出 WARN 不阻断部署，但要改）。

    覆盖 ashare / us 五节要闻 + weekendNews 全节的 `source` 字段。
    白名单内容见 news_sources.py（含本次扩入的 证监会 / 沪深北三大交易所 / 中证登 /
    财联社 / 华尔街见闻 / 证券时报 / 中国证券报 / 第一财经 等部委与官方机构）。
    """
    out = []

    def one(mk, key, it):
        if not isinstance(it, dict):
            return
        reason, hint = news_sources.check_source(it.get('source'))
        if reason:
            title = str(it.get('title') or it.get('sector') or '')[:16]
            out.append(f"{mk}.{key} 来源不合规[{reason}]《{title}》→ {hint}")

    for mk in ('ashare', 'us'):
        sec = D.get(mk) or {}
        for key in ('bullNews', 'bearNews', 'macroNews', 'intlNews', 'bankViews'):
            for it in (sec.get(key) or []):
                one(f"{mk}.{key}", key, it)
    wk = D.get('weekendNews') or {}
    if isinstance(wk, dict):
        for key, items in wk.items():
            if isinstance(items, list):
                for it in items:
                    one(f"weekendNews.{key}", key, it)
    return out[:10]


def check_lianban_notes(D):
    """R91j 连板标注软闸门：标的 note 中的「N连板」必须与东财涨停池真实连板一致
    （离线口径：ashare.lianban 模块 lbc），不符/虚构 → WARN（不阻断部署）。"""
    lb = (D.get('ashare') or {}).get('lianban') or []
    lbc = {str(s.get('code') or ''): int(s.get('lbc') or 0)
           for s in lb if isinstance(s, dict)}
    warns = []

    def walk(o):
        if isinstance(o, dict):
            note = o.get('note')
            code = str(o.get('code') or '')
            if isinstance(note, str) and code and '连板' in note:
                m = re.search(r'(\d+)连板', note)
                if m:
                    n, real = int(m.group(1)), lbc.get(code, 0)
                    if real < n:
                        warns.append(
                            f"{code} {(o.get('name') or '')} note「{note}」"
                            f"与涨停池真实连板不符（连板梯队 lbc={real}）——连板数只能取自东财涨停池")
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(D)
    return warns


def check_story_quality(D):
    """R91j 用户反馈软闸门：断板反包 story 文本质量。
    ① 严禁出现「（形态：…）」形态描述——形态已有弹窗「形态」独立字段展示，
       story 只写消息面（利好/利空依据），走势描述不构成利好也不入 story；
    ② 严禁出现省略号「…」截断——story 须完整（可依据 bullRefs/bearRefs 全文重建）。"""
    db = D.get('duanban')
    if not isinstance(db, dict):
        return []
    warns = []
    for pool in ('confirmed', 'watching'):
        for e in db.get(pool) or []:
            if not isinstance(e, dict):
                continue
            st = e.get('story') or ''
            code, name = e.get('code'), e.get('name')
            if '（形态' in st or '仅作背景' in st:
                warns.append(f"{pool}.{code} {name} story 含「（形态：…）」形态描述——形态已在独立字段展示，story 只写消息面")
            if '…' in st:
                warns.append(f"{pool}.{code} {name} story 含省略号截断——请依据 bullRefs/bearRefs 全文重建完整 story")
    return warns


def check_star_module(D):
    """R98k 软闸门：① 双池上涨概率全池拉平（如全为 50%）→ 疑似未校准 WARN；
    ② duanban.brief（10:00 开盘精选）picks 数量不限（≥1，R98l）；
       picks 允许三类：a) 双池内标的（src='pool'）；b) src='board' 的板块动量标的
       （早盘真实强势板块领涨股，R98n，允许池外）；c) src='bp'/'hz'/'acc' 的技术池标的
       （横盘启动/谐波，R100m 前一日 16:00 数据步产物，允许池外）。
       纯池外且无合法 src/无板块依据的标的 → WARN。"""
    db = D.get('duanban')
    if not isinstance(db, dict):
        return []
    warns = []
    entries = [e for pool in ('confirmed', 'watching') for e in (db.get(pool) or [])
               if isinstance(e, dict)]
    probs = [e.get('probability') for e in entries if isinstance(e.get('probability'), (int, float))]
    if len(probs) >= 8 and len(set(probs)) == 1:
        warns.append(f"断板反包上涨概率全部为 {probs[0]}%——疑似未校准拉平（R98k：脚本基线按情绪分布，AI 校准严禁全池统一）")
    star = db.get('brief')
    if star is not None:
        if not isinstance(star, dict):
            warns.append("duanban.brief 非对象（应为 {date,time,marketLine,sentiment,pushText}）")
        else:
            for _k, _lo in (('marketLine', 8), ('sentiment', 40), ('pushText', 120)):
                _v = str(star.get(_k) or '').strip()
                if len(_v) < _lo:
                    warns.append(f"duanban.brief.{_k} 过短或为空（{len(_v)} 字，应 ≥{_lo}）——空着等于没写")
            # 2026-12-30：前半小时涨停统计（口径 A：10:00 仍封板·含创业板科创板·剔ST与新股）
            lt = star.get('limitTop')
            if isinstance(lt, dict):
                t = lt.get('total')
                if not (t is None or (isinstance(t, int) and not isinstance(t, bool) and t >= 0)):
                    warns.append(f"duanban.brief.limitTop.total 应为 ≥0 整数或 null（现 {t!r}）")
                for _fk in ('bySector', 'byTheme'):
                    th = lt.get(_fk)
                    if not isinstance(th, list):
                        warns.append(f"duanban.brief.limitTop.{_fk} 应为数组（板块与题材分开列）")
                        continue
                    for x in th[:5]:
                        if not (isinstance(x, dict) and isinstance(x.get('name'), str) and x.get('name')
                                and isinstance(x.get('n'), int) and not isinstance(x.get('n'), bool) and x.get('n') >= 1):
                            warns.append(f"duanban.brief.limitTop.{_fk} 条目格式错：{x!r}（应 {{name, n}}）")
                _bt = str(star.get('pushText') or '')
                if isinstance(t, int) and t >= 0 and ('前半小时' not in _bt or '涨停分布' not in _bt):
                    warns.append("duanban.brief.pushText 缺【涨停分布】前半小时涨停统计段（数字取 limitTop）")
            elif str(star.get('date') or '') >= '2026-12-31':
                warns.append("duanban.brief.limitTop 缺失（10:00 前半小时涨停统计，由 update_brief.py 写入）")
            if str(star.get('date') or '') >= '2026-12-31' and '涨停分布' not in str(star.get('pushText') or ''):
                warns.append("duanban.brief.pushText 缺【涨停分布】小标题段（10:00 起须单列一段、板块与题材分开）")
    return warns


def check_top_boards(D):
    """R91j/m：duanban.topBoards（近3日板块TOP10，申万行业口径）缺失/非数组/字段缺失 → WARN。"""
    db = D.get('duanban')
    if not isinstance(db, dict):
        return []
    tb = db.get('topBoards')
    if not isinstance(tb, list):
        return ["duanban.topBoards 缺失或非数组——近3日板块TOP10 模块将不显示，请由 check_duanban.py --module 生成"]
    warns = []
    for i, b in enumerate(tb):
        if not isinstance(b, dict):
            warns.append(f"topBoards[{i}] 非对象")
            continue
        for k in ('name', 'pct3', 'pctToday'):
            if b.get(k) is None:
                warns.append(f"topBoards[{i}]（{b.get('name') or '?'}）缺 {k}")
    # 2026-12-27：概念榜（东财概念板块近3日 TOP10，含量子科技/跨境支付这类概念指数）
    cb = db.get('conceptBoards')
    if cb is None:
        warns.append("duanban.conceptBoards 缺失——近3日概念榜模块将不显示（应由 check_duanban.py --module 生成）")
    elif not isinstance(cb, list):
        warns.append("duanban.conceptBoards 非数组")
    else:
        for i, b in enumerate(cb):
            if not isinstance(b, dict):
                warns.append(f"conceptBoards[{i}] 非对象")
                continue
            for k in ('name', 'pct3', 'pctToday'):
                if b.get(k) is None:
                    warns.append(f"conceptBoards[{i}]（{b.get('name') or '?'}）缺 {k}")
    # 2026-12-27：内嵌K线新鲜度 / pct3 自洽 / 5日涨幅覆盖——同花顺K线站被封导致的静默降级，
    # 页面上「看着正常」（K线停在上一天、5日栏消失、生命周期按今日近似），肉眼查不出来，闸门来兜。
    td = str((D.get('ashare') or {}).get('tradeDate') or '')

    def _kl_last(x):
        kl = x.get('kline')
        if isinstance(kl, list) and kl and isinstance(kl[-1], (list, tuple)) and kl[-1]:
            return str(kl[-1][0])
        return ''

    for label, arr in (('topBoards', tb), ('conceptBoards', cb if isinstance(cb, list) else [])):
        stale = []
        for b in arr:
            if not isinstance(b, dict) or not b.get('kline'):
                continue
            ld = _kl_last(b)
            if td and ld and ld != td:
                stale.append(f"{b.get('name')}({ld})")
            kl = b.get('kline')
            if len(kl) >= 4 and isinstance(b.get('pct3'), (int, float)):
                try:
                    calc = (float(kl[-1][2]) / float(kl[-4][2]) - 1) * 100
                    if abs(calc - float(b['pct3'])) > 0.08:
                        warns.append(f"{label} {b.get('name')} pct3={b['pct3']} 与K线算得 {calc:.2f} 不符")
                except (TypeError, ValueError, ZeroDivisionError):  # noqa: BLE001 —— 单条脏K线跳过
                    pass
        if stale:
            warns.append(f"{label} 内嵌K线末根日期 != 交易日 {td}：{'、'.join(stale[:6])}（陈旧K线会被弹窗当成最新画出来）")
    sstale = []
    for s in ((D.get('ashare') or {}).get('sectorsUp') or []) + ((D.get('ashare') or {}).get('sectorsDown') or []):
        if isinstance(s, dict) and s.get('kline'):
            ld = _kl_last(s)
            if td and ld and ld != td:
                sstale.append(f"{s.get('name')}({ld})")
    if sstale:
        warns.append(f"sectorsUp/Down 内嵌K线末根日期 != 交易日 {td}：{'、'.join(sstale[:6])}")
    ab = (D.get('ashare') or {}).get('allBoards') or []
    miss5 = [b.get('name') for b in ab if isinstance(b, dict) and b.get('pct5') is None]
    if ab and len(miss5) == len(ab):
        warns.append(f"allBoards.pct5 全部 {len(ab)} 条为空 → 板块生命周期只能用今日涨幅近似（同花顺K线源受限？）")
    elif ab and len(miss5) > len(ab) * 0.2:
        warns.append(f"allBoards.pct5 缺 {len(miss5)}/{len(ab)} 条（{'、'.join(str(x) for x in miss5[:5])}…）")
    return warns


def check_push_copy(D):
    """微信推送文案（AI 独立改写字段）字数/评分/措辞软闸（2026-12-29，WARN 不拦部署）。

    新口径：
      08:30 aiPrediction.pushText（+ pushScore 综合评分）、19:30 ashare.pushText、
      周末 weekendNews.pushText（+ pushScore）、10:00 duanban.brief.pushText。
    评分只给**综合分 + 原因 + 建议**，不再列五维分项（用户 2026-12-29）；分数一律百分制
    （禁止「综合得分 0.80」这类 0-1 小数）。微信单条约 2048 字节 → 文案 380-600 字。
    """
    warns = []
    lo, hi = 380, 600
    HI_BY = {'duanban.brief.pushText': 740}   # 2026-12-30：10:00 加【涨停分布】段（实测 599+104=705），上限放到 740

    def _w(path, txt):
        if txt is None:
            return
        if not isinstance(txt, str):
            warns.append(f"{path} 非字符串（{type(txt).__name__}）")
            return
        n = len(txt.strip())
        h = HI_BY.get(path, hi)
        if n == 0:
            warns.append(f"{path} 为空字符串")
        elif n < lo or n > h:
            warns.append(f"{path} {n} 字，超出 {lo}-{h} 字（微信单条约 2048 字节）")

    ap = D.get('aiPrediction') or {}
    ash = D.get('ashare') or {}
    wn = D.get('weekendNews') or {}
    br = ((D.get('duanban') or {}).get('brief') or {})
    _w('aiPrediction.pushText', ap.get('pushText'))
    _w('ashare.pushText', ash.get('pushText'))
    _w('weekendNews.pushText', wn.get('pushText'))
    _w('duanban.brief.pushText', br.get('pushText'))

    # 评分：只允许 {total, reason, action}；旧的五维分项（board/mood/leader/overseas/tape/note）已废弃
    OLD_KEYS = ('board', 'mood', 'leader', 'overseas', 'tape', 'note')
    for path, node in (('aiPrediction', ap), ('weekendNews', wn)):
        sc = node.get('pushScore')
        if sc is None:
            continue
        if not isinstance(sc, dict):
            warns.append(f"{path}.pushScore 非对象（应为 {{total, reason, action}}）")
            continue
        stale = [k for k in OLD_KEYS if k in sc]
        if stale:
            warns.append(f"{path}.pushScore 仍含旧五维分项 {stale}（2026-12-29 起只给 total+reason+action）")
        t = sc.get('total')
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not (0 <= t <= 100):
            warns.append(f"{path}.pushScore total={t!r} 应为 0-100 的整数")
        else:
            txt = str(node.get('pushText') or '')
            if txt and f"{int(t)}/100" not in txt:
                warns.append(f"{path}.pushText 里找不到「{int(t)}/100」（须与 pushScore.total 一致，写成【今日评分 {int(t)}/100】）")
        for k, a, b in (('reason', 4, 60), ('action', 4, 40)):
            v = str(sc.get(k) or '').strip()
            if not v:
                warns.append(f"{path}.pushScore 缺 {k}（{a}-{b} 字）")
            elif len(v) < a or len(v) > b:
                warns.append(f"{path}.pushScore.{k} {len(v)} 字，应在 {a}-{b} 字")

    # 文本级措辞检查
    SUB = re.compile(r'(?:板块|市场情绪|情绪|高标[^0-9/]{0,6}|外围[^0-9/]{0,6}|盘面)\s*\d{1,2}\s*/\s*(?:30|25|20|15|10)')
    DEC = re.compile(r'综合(?:得分|分)?\s*[0-9]?\.[0-9]+')
    for path, txt in (('aiPrediction.pushText', ap.get('pushText')),
                      ('ashare.pushText', ash.get('pushText')),
                      ('weekendNews.pushText', wn.get('pushText')),
                      ('duanban.brief.pushText', br.get('pushText')),
                      ):
        t = str(txt or '')
        if not t:
            continue
        if SUB.search(t):
            warns.append(f"{path} 出现五维分项打分（{SUB.search(t).group(0)}）→ 只给综合分+原因+建议")
        m = DEC.search(t)
        if m:
            warns.append(f"{path} 出现小数分「{m.group(0)}」→ 百分制写「80/100」")
        if '下周' in t and path == 'weekendNews.pushText':
            warns.append(f"{path} 写了「下周…」→ 直接写「周一」")
    for path, txt in (('aiPrediction.pushText', ap.get('pushText')), ('weekendNews.pushText', wn.get('pushText'))):
        t = str(txt or '')
        if t and '利好' not in t and '利空' not in t:
            warns.append(f"{path} 没有「利好/利空」标注 → 要闻须写清利好/利空板块或概念")
    if 'KOSPI' in str(ap.get('pushText') or '') or '日经' in str(ap.get('pushText') or ''):
        warns.append("aiPrediction.pushText 里写了日韩 → 日韩由 push_notify 自动拼（只出 KOSPI/日经+板块）")
    bt = str(br.get('pushText') or '')
    if bt and '外围' not in bt:
        warns.append("duanban.brief.pushText 缺【外围冲击】定性（是否受外围冲击/独立行情/跟随日韩）")

    # 2026-12-29 二改：小标题一律 4 个字 + 各模式固定段名 + 主线/概念题材必须点到
    REQ = (
        ('aiPrediction.pushText', ap.get('pushText'), ('美股板块', '全球要闻', '今日研判', '今日评分')),
        ('weekendNews.pushText', wn.get('pushText'), ('周末要闻', '周五美股', '周一研判', '周一评分')),
        ('ashare.pushText', ash.get('pushText'), ('A股情绪', '板块状况', '资金流向', '预测核验')),
        ('duanban.brief.pushText', br.get('pushText'), ('开盘情绪', '资金状况', '板块轮动', '外围冲击')),
    )
    for path, txt, need in REQ:
        t = str(txt or '')
        if not t:
            continue
        heads = re.findall(r'【([^】]+)】', t)
        bad = []
        for h in heads:
            name = h.split(' ')[0].split('\u00a0')[0].strip()
            if len(name) != 4:
                bad.append(h)
        if bad:
            warns.append(f"{path} 有非四字小标题：{'、'.join('【'+x+'】' for x in bad[:4])}（【】内一律 4 个字）")
        miss = [h for h in need if not any(hh.startswith(h) for hh in heads)]
        if miss:
            warns.append(f"{path} 缺小标题 {'、'.join('【'+x+'】' for x in miss)}")
    if ap.get('pushText') and not re.search(r'主线\s*[:：]', str(ap.get('pushText'))):
        warns.append("aiPrediction.pushText 的【今日研判】要写明主线与题材（如「主线：信创·网络安全（题材：后量子密码）」）")
    _at = str(ash.get('pushText') or '')
    if _at and len(re.findall(r'[+\-−]\d+\.\d+%（[^）]{2,}', _at)) < 3:
        warns.append("ashare.pushText 板块/资金后面要带概念题材（至少 3 处「+4.14%（信创·网络安全）」这种写法）")
    _bt = str(br.get('pushText') or '')
    for _kw in ('含创业板', '科创板', '剔除ST', '剔ST', '时点仍封板'):
        if _bt and _kw in _bt:
            warns.append(f"duanban.brief.pushText 写了口径说明「{_kw}」→ 统计口径不进文案（我们自己知道即可）")
            break
    if _bt and len(re.findall(r'（[^）]{2,}）', _bt)) < 3:
        warns.append("duanban.brief.pushText 资金/板块后面要带概念题材（至少 3 处括号）")
    # 2026-12-29 四改：主线/板块/轮动都要写「为什么」——用「——」引出原因
    _apt = str(ap.get('pushText') or '')
    if _apt and '——原因' not in _apt:
        warns.append("aiPrediction.pushText 的主线/次线/回避要写「——原因：…」（为什么是主线、为什么回避）")
    _wt = str(wn.get('pushText') or '')
    if _wt and '——原因' not in _wt:
        warns.append("weekendNews.pushText 的主线/轮动/回避要写「——原因：…」")
    _as = str(ash.get('pushText') or '')
    if _as and _as.count('——') < 3:
        warns.append("ashare.pushText 领涨/领跌板块后要写「——原因：…」（消息面/业绩/资金轮动/情绪兑现，没消息也要说明属轮动或兑现）")
    if _bt and '——' not in _bt:
        warns.append("duanban.brief.pushText 板块轮动要写「——原因：…」（有消息点名消息，没消息写轮动/兑现）")

    # 时间戳守卫：push_notify 只在 pushDate == 数据日 时才采用 pushText；写了 pushText 必须同时写 pushDate
    for path, node, df in (('aiPrediction', ap, 'date'), ('ashare', ash, 'tradeDate'), ('weekendNews', wn, 'date')):
        if str(node.get('pushText') or '').strip():
            pd = str(node.get('pushDate') or '')[:10]
            dd = str(node.get(df) or '')[:10]
            if not pd:
                warns.append(f"{path}.pushDate 缺失（有 pushText 无 pushDate → push_notify 不会采用，回退旧拼接）")
            elif dd and pd != dd:
                warns.append(f"{path}.pushDate={pd} 与 {df}={dd} 不一致（push_notify 会回退旧拼接）")
    return warns


def reorder_inplace(D):
    """无破坏性地把所有标的清单重排为 龙头→概念→小盘人气→断板反包（同类内保序）。
    仅调顺序，不改数量与内容；幂等。"""
    ORDER = {'L': 0, 'C': 1, 'X': 2, 'D': 3}

    def r(stocks):
        if not isinstance(stocks, list):
            return stocks
        return sorted(stocks, key=lambda s: ORDER.get(cat_of((s or {}).get('note', '')), 9))

    for mk in ('ashare', 'us'):
        sec = D.get(mk) or {}
        for key in ('bullNews', 'bearNews', 'macroNews', 'intlNews', 'bankViews'):
            for nw in (sec.get(key) or []):
                if isinstance(nw, dict):
                    for imp in (nw.get('impacts') or []):
                        if isinstance(imp, dict) and isinstance(imp.get('stocks'), list):
                            imp['stocks'] = r(imp['stocks'])
    ai = D.get('aiPrediction') or {}
    for s in (ai.get('sectors') or []):
        if isinstance(s, dict) and isinstance(s.get('stocks'), list):
            s['stocks'] = r(s['stocks'])


def fix_duanban_inplace(D):
    """duanban 断板反包模块软闸门（R87 / R88 打标制）：非主板标的自动剔除、
    sentiment 非法补 neutral、probability 缺失**留空不补**，缺 bullRefs/kline 告警。
    模块整体缺失不处理（属 16:00 数据步职责）。返回 (改动?, 告警列表)。"""
    db = D.get('duanban')
    if not isinstance(db, dict):
        return False, []
    warns, changed = [], False
    for pool in ('confirmed', 'watching'):
        kept = []
        for e in (db.get(pool) or []):
            if not isinstance(e, dict):
                continue
            code = str(e.get('code') or '')
            if board_bad(code):
                warns.append(f"duanban.{pool}: 非沪深主板标的 {code} {(e.get('name') or '')} → 自动剔除")
                changed = True
                continue
            sent = str(e.get('sentiment') or '')
            if sent not in ('bull', 'bear', 'neutral'):
                e['sentiment'] = 'neutral'
                warns.append(f"duanban.{pool}: {code} sentiment 缺失/非法（{sent!r}）→ 自动补 neutral")
                changed = True
            p = e.get('probability')
            if not isinstance(p, (int, float)) or not (0 <= p <= 100):
                # R100z197（2026-10-24 用户拍板）：**不再自动补 50**。
                # 50 是一个凭空编出来的中位数，读者会把它当成「AI 认为五五开」，
                # 而真相是「没人给过这个数」。缺失就留缺失：update_brief 会把缺失排到
                # 有值之后，前端渲染成「—」。WARN 保留——它是提示 AI 去补的唯一信号。
                warns.append(f"duanban.{pool}: {code} probability 缺失/非法（{p!r}）"
                             f"→ 不补值，留空（精选排序置末、页面显示「—」）。"
                             f"请 AI 按形态完成度+题材热度给出 15-88 的基线")
            else:
                e['probability'] = round(float(p), 1)
            if e.get('sentiment') == 'bull' and not e.get('bullRefs'):
                warns.append(f"duanban.{pool}: {code} {(e.get('name') or '')} 口径利好但无 bullRefs（请复核）")
            if e.get('sentiment') == 'bear' and not e.get('bearRefs'):
                warns.append(f"duanban.{pool}: {code} {(e.get('name') or '')} 口径利空但无 bearRefs（请复核）")
            if not isinstance(e.get('story'), str):
                warns.append(f"duanban.{pool}: {code} story 缺失/非法（应为小作文文本，请复核）")
            if not e.get('kline'):
                warns.append(f"duanban.{pool}: {code} 无 kline（前端无K线图可画）")
            kept.append(e)
        if db.get(pool) != kept:
            db[pool] = kept
            changed = True
    return changed, warns


def check_selection_modules(D):
    """2026-09-26 选股扩展模块（谐波/横盘启动/必带数据）结构校验。

    软闸门：仅 WARN 不阻断部署（与质量类一致）。这些模块由新脚本在 16:00 数据步流水线生成，
    缺失时不报（流水线未跑不代表坏）；存在时校验关键字段与主板约束。
    """
    warns = []
    MAIN = re.compile(r'^(60|00)\d{4}$')

    h = D.get('harmonic')
    if h is not None:
        if not isinstance(h, dict):
            warns.append("harmonic 应为对象")
        else:
            for pool in ('confirmPool', 'watchPool'):
                arr = h.get(pool)
                if arr is None:
                    continue
                if not isinstance(arr, list):
                    warns.append(f"harmonic.{pool} 非数组"); continue
                for i, it in enumerate(arr):
                    if not isinstance(it, dict):
                        warns.append(f"harmonic.{pool}[{i}] 非对象"); continue
                    c = str(it.get('code') or '')
                    if not MAIN.match(c):
                        warns.append(f"harmonic.{pool}[{i}] code {c} 非 60/00 沪深主板")
                    for fld in ('pattern', 'stage', 'prz', 'stop', 'target1', 'target2', 'points', 'ratios'):
                        if fld not in it:
                            warns.append(f"harmonic.{pool}[{i}] 缺字段 {fld}")

    p = D.get('breakoutPool')
    if p is not None:
        if not isinstance(p, dict):
            warns.append("breakoutPool 应为对象")
        else:
            for i, it in enumerate(p.get('passed') or []):
                if not isinstance(it, dict):
                    warns.append(f"breakoutPool.passed[{i}] 非对象"); continue
                c = str(it.get('code') or '')
                if not MAIN.match(c):
                    warns.append(f"breakoutPool.passed[{i}] code {c} 非 60/00 沪深主板")
                if 'score' not in it:
                    warns.append(f"breakoutPool.passed[{i}] 缺 score")
                # 横盘启动的买区＝次日挂单带、证伪价＝涨停日最低×0.98；
                # **不再要求 target**（用户 2026-10-26「止盈你不用管」，目标由用户自定）。
                _e = it.get('entry') if isinstance(it.get('entry'), dict) else None
                if not _e or not all(_e.get(k) is not None
                                     for k in ('low', 'high', 'stop')):
                    warns.append(f"breakoutPool.passed[{i}] entry 缺 low/high/stop")
                # 失效线（较涨停板 +30%）是判定「已启动」的依据，缺了前端画不出这一行
                if it.get('invalidUp') is None or it.get('limitDay') in (None, ''):
                    warns.append(f"breakoutPool.passed[{i}] 缺 invalidUp/limitDay")

    # R100h：macroChecklist 校验已随必带数据清单模块下线删除
    return warns


def check_sector_board(D, scope='all'):
    """R100z224：`aiPrediction.sectors[].sector` 必须能被 `ashare.allBoards` 解析。

    事故（2026-10-22 / 10-23 / 10-26 实测，每周重演）：AI 写的是**主题名**
    （创新药 / 光模块 / 半导体设备 / 石油开采），而 allBoards 里是**同花顺行业名**
    （化学制药 / 通信设备 / 半导体 / 油气开采及服务）。对不上的后果：

      - `entry_zone.py` 按名精确匹配 → 找不到 → 不补 `fundCheck`/`entry`
        → 该板块**没有承接/不追/证伪三个买点**（6 个板块里曾有 3~5 个是空的）；
      - 前端涨幅走 `pctAlias` 别名 → **照常显示**。

    两个加在一起就是「坏得看不见」：页面不报错、涨幅有数，只是买点区安静地空着。
    而 prompt 明写「你只负责选对板块名」—— 这是可避免的写法错误，不是数据源不可抗力，
    所以在 22:00 写回时就该拦（此时 allBoards 是上一交易日的，90 个名字齐全；周末也在）。

    三级判定：
      ① 逐字命中 → 过；
      ② 命中 board_alias.json 的别名 → WARN（涨幅取均值、买点取主板块，两条指数可能不同，
         写明比含糊好；建议下次直接写行业名）；
      ③ 都不可解析 → FAIL，附最接近的 3 个行业名 + 一行修法（不许只说「错了」，
         不给修法的闸门等于把死循环从 08:30 挪到 22:00）。
    """
    fails, warns = [], []
    if scope not in ('all', 'ai'):
        return fails, warns
    boards = [str(b.get('name')) for b in ((D.get('ashare') or {}).get('allBoards') or [])
              if isinstance(b, dict) and b.get('name')]
    boards = list(dict.fromkeys(boards))     # 去重保序：近似候选不许出现三个同名
    # R100z400（2026-11-30）：同花顺行业分页只抓到第 1 页（50/90）时，跌幅靠后的行业
    # （银行、机场航运等）根本不在 allBoards 里 —— 那不是「AI 写错名字」，是数据缺页。
    # 旧阈值 20 会让 50 条的半量数据进严格校验，把真实行业名判成 FAIL 拦住部署。
    # allBoards 的设计口径是 90 个一级行业（R98h 分页抓全），不足 90 即视为不完整。
    if len(boards) < 90:
        warns.append('allBoards 只有 %d 个板块（口径应为 90，多半是分页只抓到第 1 页），'
                     '无法完整校验预测板块名：本轮按缺页处理，不判名字错' % len(boards))
        return fails, warns
    bset = set(boards)
    try:
        from board_alias import load_aliases
        alias = load_aliases()
    except Exception:                                        # noqa: BLE001
        alias = {}
    for i, s in enumerate(((D.get('aiPrediction') or {}).get('sectors') or [])):
        if not isinstance(s, dict):
            continue
        nm = str(s.get('sector') or '').strip()
        if not nm:
            fails.append(f'aiPrediction.sectors[{i}]: sector 为空')
            continue
        if nm in bset:
            continue
        cand = [x for x in (alias.get(nm) or []) if x in bset]
        if cand:
            warns.append(f'aiPrediction.sectors[{i}]({nm}): 是主题名不是行业名 —— '
                         f'买点按「{cand[0]}」算、'
                         + ('涨幅也按同一条算，' if len(cand) == 1
                            else f'涨幅按「{"/".join(cand)}」均值算，')
                         + f'建议直接把 sector 写成「{cand[0]}」')
            continue
        near = difflib.get_close_matches(nm, boards, n=3, cutoff=0.0)
        fails.append(f'aiPrediction.sectors[{i}]({nm}): 不在 ashare.allBoards 的 {len(boards)} 个'
                     f'行业板块里、也不在别名表 → entry_zone 算不出买点，页面只能显示「—」。'
                     f'最接近：{"、".join(near)}；改成上面某个真实行业名，'
                     f'或 python3 board_alias.py --add \'{nm}=<行业名>\'')
    return fails, warns


def _print_help():
    """`--help` / `-h`：只打用法，绝不执行校验。

    R100z296（2026-11-03 实测踩到）：本脚本是**手写 sys.argv 解析、没有 argparse**，
    于是 `--help` 不被识别、被当普通参数忽略，直接走默认（非 --no-fix）路径 ——
    **全量校验并重写 data.js**（实测把 85 处 `probability: 52` 归一成 `52.0`）。
    一个会写盘的脚本对 `--help` 不设防，是「最小惊讶原则」的反面：任何人想查参数
    就会改掉线上数据文件。这里显式接住，用法与风险一次说清。
    """
    print(__doc__ or '')
    print("""
用法：
  python3 validate_stocks.py --no-fix [--scope all|ai|us|star] [--json]   # 只读校验（自动化都用这个）
  python3 validate_stocks.py [--scope ...]                                # 自动修复并**重写 data.js**
  python3 validate_stocks.py --help | -h                                  # 只看用法，不动任何文件

⚠️ 不带 --no-fix 会重写 data.js：补 direction / 剔非主板 / probability 归一成
   round(float(p),1) / 按统一顺序重排。7 条自动化全部带 --no-fix，别手跑默认模式。
""")
    sys.exit(0)


def main():
    if '--help' in sys.argv or '-h' in sys.argv:
        _print_help()
    as_json = '--json' in sys.argv
    # R100z16 --no-fix：纯只读校验，不自动补 direction / 不剔 duanban / 不重排 / 不写盘。
    # 10:00 唯一写入口是 duanban.brief，跑默认模式反会被 validate 改掉 duanban 池内
    # probability 与池成员、重排 aiPrediction 标的，等于从后门绕过任务自己的禁令。
    no_fix = '--no-fix' in sys.argv
    # R100z16 --scope：让每个自动化只对自己写的节点负责，拆掉
    # 「FAIL 全在 aiPrediction 却要 10:00 / 07:00 修到 ALL OK」的死锁——
    # 那两个任务被绝对禁止改 aiPrediction，等于被要求修自己碰不了的东西。
    scope = 'all'
    for _i, _a in enumerate(sys.argv):
        if _a == '--scope' and _i + 1 < len(sys.argv):
            scope = sys.argv[_i + 1]
        elif _a.startswith('--scope='):
            scope = _a.split('=', 1)[1]
    if scope not in ('all', 'ai', 'us', 'brief'):
        print(f"[ERROR] --scope 非法：{scope}（可选 all / ai / us / star）")
        sys.exit(2)
    D = load_data()

    # 先自动补救 direction（缺失/非法 → 中性）、duanban 软闸门（剔除非主板/补概率），
    # 再无破坏性地按统一顺序重排（龙头→概念→小盘人气→断板反包）；均写回但不阻断部署。
    # R100z291：--no-fix 只读也必须**检查** direction（原先是整段跳过 → 空转，见函数注释）
    dir_warns = fix_direction_inplace(D, dry_run=no_fix)
    # 2026-12-14：aiPrediction.sectors[].direction 三值归一必须在**写盘之前**跑，
    # 否则归一结果只在内存里（写盘在下方 reorder_inplace，之后才跑 check 系列）。
    ai_dir_warns = check_ai_direction(D, dry_run=no_fix)
    duanban_changed, duanban_warns = (fix_duanban_inplace(D) if not no_fix else (False, []))
    if (not no_fix) and ('--no-fix-order' not in sys.argv or duanban_changed):
        reorder_inplace(D)
        # R100z224（2026-10-26）：写盘前必须**自报家门**。本脚本默认就是「自动修复 + 重写整份
        # data.js」模式（补 direction / 剔非主板 / probability 归一成 round(float(p),1) / 统一重排），
        # 只有 --no-fix 才是纯只读。7 条自动化全带 --no-fix，所以平时看不到这层；
        # 但手跑一次不带参数，就会**静默**改写线上数据 —— 2026-10-26 09:2x 我复跑检查时就踩了：
        # 56 个 probability 由 int 变 float、整份文件被重写（R100z156 之后 churn 只剩这类归一化，
        # 早先是 node eval 通道造成的 24 万字符重排）。校验器不该默默写盘：把「谁动了数据」印出来。
        print('[validate_stocks] ⚠ 非 --no-fix 模式：本次将重写 data.js'
              '（自动补 direction / 剔非主板 / probability 归一 / 统一重排）。'
              '只读校验请加 --no-fix。')
        # R100z165（L10 写盘原子化）：先 .tmp 再 os.replace
        _tmp = 'data.js.tmp'
        with open(_tmp, 'w', encoding='utf-8') as f:
            f.write('window.DASHBOARD_DATA = ' + json.dumps(D, ensure_ascii=False, separators=(',', ':')) + ';\n')
        os.replace(_tmp, 'data.js')

    violations = []
    imp_cnt_warns = check_impact_count(D)
    quality_warns = check_news_quality(D)
    fresh_warns = check_freshness(D)
    horizon_warns = check_horizon(D)
    # ai_dir_warns 已在写盘前算好（见上，避免归一不落盘）
    # R100z10 新增闸门：deduce 结构硬校验 / verification 闭环软校验 / openOutlook 六维度软校验
    # R100z152g：check_deduce 内部按 scope 过滤白名单（ai 组/ us 组），这里如实传入即可
    deduce_hards, deduce_warns = check_deduce(D, scope=scope)
    # R100z11：预期差结构化字段 / 标的层面验证 / 置信度校准门槛
    exp_hards, exp_warns = check_exp(D)
    veri_warns = check_verification(D)
    stock_warns = check_stockcheck(D)
    calib_warns = check_calibration(D)
    src_warns = check_source_names(D)
    nsrc_warns = check_news_sources(D)   # R100z53：新闻来源白名单机器闸
    lb_warns = check_lianban_notes(D)
    tb_warns = check_top_boards(D)
    pc_warns = check_push_copy(D)
    # R100z81：碎片化 / 深度 / 英文泄漏 机器闸（按 scope 决定谁负责：新闻+outlook+reason 归 us 职责，
    # verification.note 泄漏归 ai 职责——与 19:30 叙事步「先 --scope ai 再 --scope us」两次校验口径一致）
    imp_merge_warns = check_impact_merge(D) if scope in ('all', 'us') else []
    outlook_warns = check_outlook_depth(D) if scope in ('all', 'us') else []
    reason_warns = check_reason_depth(D) if scope in ('all', 'us') else []
    note_leak_warns = check_note_leak(D) if scope in ('all', 'ai') else []
    st_warns = check_story_quality(D)
    star_warns = check_star_module(D)
    sel_warns = check_selection_modules(D)
    oo_warns = check_openoutlook(D)                    # R100z13：开盘前瞻六维度深度
    ooloop_warns = check_openoutlook_loop(D)           # R100z13：前瞻兑现闭环两头闸
    fb_fails, fb_warns = check_forecast_basis(D, scope=scope)  # R100z291：forecastBasis 与 indexLine 自洽
    risk_fails, risk_warns = check_risk_blacklist(D, scope=scope)   # R100z76-④：个股硬风险黑名单（red=FAIL / orange=WARN / yellow=跳过）
    board_fails, board_warns = check_sector_board(D, scope=scope)   # R100z224：预测板块名必须能落到 allBoards（否则买点整块缺失）
    logic_hards, logic_warns = check_logic_depth(D)    # R100z15：内容深度机器闸
    exit_warns = check_exit(D)                         # R100z15：退出纪律（止损/目标/证伪）
    pool_hards, pool_warns = check_stock_pool(D)       # R100z15：机械选股池是否真进决策链
    # R100z16：只把「本职责范围内」的 FAIL 计入 violations。
    # R100z152g：deduce 白名单已含 us 组（要闻/理由/资金/美股），故 us scope 也须计入——
    # hards 已在 check_deduce 内按 scope 过滤，此处只放行、不重复过滤。
    if scope in ('all', 'ai', 'us'):
        violations.extend(deduce_hards)
        violations.extend(exp_hards)
        violations.extend(logic_hards)
        violations.extend(pool_hards)
    if scope in ('all', 'ai', 'us', 'brief'):  # R100z41：star 也要计（此前空转，闸门形同虚设）
        violations.extend(risk_fails)

    if scope in ('all', 'us'):
        for mk in ('ashare', 'us'):
            sec = D.get(mk) or {}
            for key in ('bullNews', 'bearNews', 'macroNews', 'intlNews', 'bankViews'):
                for i, nw in enumerate(sec.get(key) or []):
                    if not isinstance(nw, dict):
                        continue
                    # R100z216：双段口径——主组（impacts[0]）必须 8 只四类配比完整；
                    # 次生组（impacts[1:]）各 2~4 只、只装小盘人气/断板反包。
                    # 取代 866bf30 的「整条扁平合计 8 只」——那版让多组只能切稀 8 只，
                    # 多板块传导实际死亡（A 股侧 0 条用多组）。
                    check_impacts(nw, f"{mk}.{key}[{i}]({(nw.get('sector') or '')[:14]})", violations)

    if scope in ('all', 'ai'):
        violations.extend(board_fails)
        violations.extend(fb_fails)   # R100z291：forecastBasis 与 indexLine 打架（数据自相矛盾）
        ai = D.get('aiPrediction') or {}
        for i, s in enumerate(ai.get('sectors') or []):
            if isinstance(s, dict):
                check_tiered(s.get('stocks'), f"aiPrediction.{(s.get('sector') or '')[:16]}", violations)

    if as_json:
        print(json.dumps({'ok': not violations, 'direction_warnings': dir_warns,
                          'impact_count_warnings': imp_cnt_warns,
                          'quality_warnings': quality_warns,
                          'freshness_warnings': fresh_warns,
                          'horizon_warnings': horizon_warns,
                          'ai_direction_warnings': ai_dir_warns,
                          'source_name_warnings': src_warns,
                          'lianban_warnings': lb_warns,
                          'top_boards_warnings': tb_warns,
                          'story_warnings': st_warns,
                          'star_warnings': star_warns,
                          'deduce_warnings': deduce_warns,
                          'verification_warnings': veri_warns,
                          'exp_warnings': exp_warns,
                          'stockcheck_warnings': stock_warns,
                          'calibration_warnings': calib_warns,
                          'openoutlook_warnings': oo_warns,
                          'openoutlook_loop_warnings': ooloop_warns,
                          'forecast_basis_warnings': fb_warns,
                          'risk_blacklist_violations': risk_fails,
                          'risk_blacklist_warnings': risk_warns,
                          'sector_board_violations': board_fails,
                          'sector_board_warnings': board_warns,
                          'logic_depth_warnings': logic_warns,
                          'impact_merge_warnings': imp_merge_warns,
                          'outlook_depth_warnings': outlook_warns,
                          'reason_depth_warnings': reason_warns,
                          'note_leak_warnings': note_leak_warns,
                          'exit_warnings': exit_warns,
                          'stock_pool_warnings': pool_warns,
                          'duanban_warnings': duanban_warns,
                          'violations': violations}, ensure_ascii=False, indent=2))
    for w in dir_warns:
        print("[WARN] direction 自动补救:", w)
    for w in imp_cnt_warns:
        print("[WARN] impacts 分组数:", w)
    for w in quality_warns:
        print("[WARN] 要闻质量:", w)
    for w in fresh_warns:
        print("[WARN] 时间戳:", w)
    for w in horizon_warns:
        print("[WARN] horizon:", w)
    for w in ai_dir_warns:
        print("[WARN] 板块方向三值:", w)
    for w in duanban_warns:
        print("[WARN] duanban:", w)
    for w in src_warns:
        print("[WARN] 来源命名:", w)
    for w in nsrc_warns:
        print("[WARN] 新闻来源白名单:", w)
    for w in lb_warns:
        print("[WARN] 连板标注:", w)
    for w in tb_warns:
        print("[WARN] 板块TOP10:", w)
    for w in pc_warns:
        print("[WARN] 推送文案:", w)
    for w in st_warns:
        print("[WARN] story质量:", w)
    for w in star_warns:
        print("[WARN] 🌟开盘精选:", w)
    for w in deduce_warns:
        print("[WARN] deduce:", w)
    for w in veri_warns:
        print("[WARN] verification:", w)
    for w in exp_warns:
        print("[WARN] exp:", w)
    for w in stock_warns:
        print("[WARN] stockCheck:", w)
    for w in calib_warns:
        print("[WARN] calibration:", w)
    for w in oo_warns:
        print("[WARN] openOutlook:", w)
    for w in fb_warns:
        print("[WARN] forecastBasis 自洽:", w)
    for w in ooloop_warns:
        print("[WARN] openOutlook兑现闭环:", w)
    for w in sel_warns:
        print("[WARN] 选股扩展模块:", w)
    for w in risk_warns:
        print("[WARN] 硬风险黑名单(警示):", w)
    for w in board_warns:
        print("[WARN] 预测板块名:", w)
    for w in logic_warns:
        print("[WARN] 内容深度:", w)
    for w in imp_merge_warns:
        print("[WARN] impacts 碎片化:", w)
    for w in outlook_warns:
        print("[WARN] 大盘研判深度/英文:", w)
    for w in reason_warns:
        print("[WARN] 行业原因/题材逻辑深度:", w)
    for w in note_leak_warns:
        print("[WARN] 验证note英文泄漏:", w)
    for w in exit_warns:
        print("[WARN] 退出纪律:", w)
    for w in pool_warns:
        print("[WARN] 机械选股池:", w)
    if violations:
        print(f"[FAIL] 共 {len(violations)} 处违规：")
        for v in violations:
            print("  -", v)
        sys.exit(1)
    # R100z291：末句原先无条件断言 direction 合法 —— --no-fix 下该检查根本不执行，
    # 属于「打印了一句没人验证过的结论」。改为按实测结果说话。
    _dir_tail = ('macroNews/intlNews/bankViews 均含合法 direction（看涨/看跌/中性）。'
                 if not dir_warns else
                 f'macroNews/intlNews/bankViews 有 {len(dir_warns)} 条 direction 缺失/非法'
                 f'（见上方 [WARN]，前端涨跌徽标会错）。')
    print("ALL OK: 五节要闻每条 impacts 主组（第 1 组）恰好 8 只且配比符合 N 分层表、"
          "顺序为龙头→概念→小盘人气→断板反包；次生组（第 2~4 组）各 2~4 只、只装小盘人气/断板反包；"
          "aiPrediction 每板块恰好 8 只，全部标的为沪深主板；"
          + _dir_tail)


if __name__ == '__main__':
    main()
