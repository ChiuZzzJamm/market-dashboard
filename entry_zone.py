#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板块「资金三重确认 + 明日接盘区间」（R100z194，2026-10-24）。

## 为什么改

用户原话：「AI 预测根据要闻+隔夜美股+昨日 A 股情绪推荐的板块，再到该板块的标的胜率很低」。
数据上这条路走不通，原因有两层：

1. **「明天哪个板块涨」预测不了**。49 个板块 × 4312 个板块日：板块当日涨幅的次日自相关
   IC = −0.026；今日 Top10 明日仍在 Top10 的比例 24.3%，明日排名分位均值 51.4%（=随机）。
   资金今天进、明天出——这是用户的原话，也是数据。
2. **从预测板块里机械取 8 只，把一次错误放大 8 倍**。板块判错 → 8 只全错。

所以本脚本不预测方向，只做两件可核查的事：

- **A. 昨日资金三重确认**：净流入 / 上涨家数占比 / 放量倍数。
  把「我猜它明天走强」换成「昨天进它的钱是不是已成共识」。
- **B. 明日接盘区间**：承接价 / 不追上限 / 证伪价（全部用**百分比**，可映射到任意个股）。
  把「方向」换成「价位」。

`direction` 字段保留（前端与 prompt 词表依赖），但语义改为确认状态的映射：
passed=3 → 走强、passed=2 → 偏强、passed≤1 → 承压。**这是描述昨天，不是预言明天。**

## 数据来源（全部来自 data.js 的 ashare.allBoards，零新增外部依赖）

    {code,name,pct,netInflow(亿),upCount,downCount,lead,leadPct,ztCount,pct5,
     kline:[[day,open,close,high,low,vol],…30 根]}

## 用法

    python3 entry_zone.py                     # 打印 6 个预测板块的三重确认
    python3 entry_zone.py --json              # 给 AI 读的结构化结果（不写盘）
    python3 entry_zone.py --write             # 把 fundCheck/entry 补进 aiPrediction.sectors
    python3 entry_zone.py --selftest          # 自检
"""
import argparse
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:          # 脚本可被任意 cwd 调用（deploy.sh / 自动化），别依赖 cwd
    sys.path.insert(0, BASE)

# 三重确认阈值（集中放这里）
INFLOW_MIN = 0.0      # 主力净流入 > 0（亿）
UPRATIO_MIN = 0.60    # 上涨家数占比 ≥ 60%（不是被一两只拉的）
VOLRATIO_MIN = 1.05   # 板块成交额 ≥ 5 日均额 ×1.05（要有量）

ATR_N = 14            # 波动率窗口
SUPPORT_K = 0.5       # 承接价 = 昨收 − 0.5×ATR
CHASE_K = 0.5         # 不追上限 = 昨收 + 0.5×ATR
INVALID_K = 1.0       # 证伪价 = 昨收 − 1.0×ATR
SUPPORT_CAP = 2.0     # 承接价最深 2.0%（再深就不是回踩）
CHASE_CAP = 1.2       # 不追上限最高 1.2%
INVALID_CAP = 3.5     # 证伪最深 3.5%

VERDICT = {3: ('资金已成共识', '走强'),
           2: ('分歧未合', '偏强'),
           1: ('资金不支持', '承压'),
           0: ('资金不支持', '承压')}


def atr_pct(kline, n=ATR_N):
    """板块指数 ATR%（真实波幅均值 / 收盘）。kline 行 = [day,open,close,high,low,vol]。"""
    rows = []
    for b in kline or []:
        try:
            rows.append((float(b[2]), float(b[3]), float(b[4])))
        except (TypeError, ValueError, IndexError):
            continue
    if len(rows) < 3:
        return None
    trs = []
    for i in range(1, len(rows)):
        c, h, l = rows[i]
        pc = rows[i-1][0]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    win = trs[-n:] if len(trs) >= n else trs
    close = rows[-1][0]
    if close <= 0 or not win:
        return None
    return sum(win) / len(win) / close * 100


def vol_ratio(kline, n=5):
    """板块成交额放量倍数 = 最后一根量 / 前 n 根均量。"""
    vols = []
    for b in kline or []:
        try:
            vols.append(float(b[5]))
        except (TypeError, ValueError, IndexError):
            continue
    if len(vols) < n + 1:
        return None
    base = sum(vols[-n-1:-1]) / n
    return (vols[-1] / base) if base > 0 else None


def ma_pct(kline, n):
    cl = []
    for b in kline or []:
        try:
            cl.append(float(b[2]))
        except (TypeError, ValueError, IndexError):
            continue
    if len(cl) < n:
        return None
    return sum(cl[-n:]) / n


def _drop_partial_today(kl, now=None):
    """末根若是「今天且还没收盘」，丢掉它。

    R100z224 的连带风险：本脚本原本只在 08:30（开盘前）被调，kline 末根必然是**完整**交易日。
    下沉进 `deploy.sh` 之后，10:00 / 19:30 的部署也会重算 —— 10:00 时末根是当天进行中的
    bar：`close` 是活价、真实波幅只有十几分钟，照用的话 basis 会把**盘中活价写成「昨收」**，
    支撑位还会随盘中跳动。判据：末根日期 == 今天 且 现在 < 15:00 → 丢（A 股 15:00 收盘）。

    宁可少一根，也不给一个「挂错日期的数」——同日期的错数比没有数更坏（看不出错）。

    `now` 只为自检注入，生产不传（19:30 的部署也会跑自检，不能赌运行时刻）。
    """
    if not kl:
        return kl
    try:
        import datetime as _dt
        now = now or _dt.datetime.now()
        if str(kl[-1][0])[:10] == now.date().isoformat() and now.hour < 15:
            return kl[:-1]
    except Exception:                                       # noqa: BLE001
        pass
    return kl


_EMB_KLINE = {}     # 板块名→同源日线（build(D) 时从 ashare.sectorsUp/Down 的 kline 灌入）


def _kline_of(board):
    """板块日线：优先用 data.js 里已附的 kline，没有就抓同花顺行业日线。

    2026-10-24 实测：`ashare.allBoards` 的 90 条**只有 10 个字段、没有 kline**
    （kline 只挂在 sectorsUp/sectorsDown 的 top5 上）。所以 ATR 必须现抓，
    数据源与 update_ashare_sectors.py 同源（thsCode 就是 allBoards[].code）。
    现抓被限流（2026-12-25 实测 Nginx forbidden）时，退回 sectorsUp/Down 里
    16:00 数据步已内嵌的同源板块日线——同一交易日、同一指数，不是另找的数。
    """
    kl = _drop_partial_today(board.get('kline') or [])
    if len(kl) >= 5:
        return kl
    code = board.get('code')
    if code:
        try:
            import update_ashare_sectors as UAS
            kl = _drop_partial_today(UAS.fetch_ths_board_kline(str(code), days=30) or [])
            if len(kl) >= 5:
                return kl
        except Exception:                                   # noqa: BLE001
            pass
    emb = _EMB_KLINE.get(str(board.get('name') or ''))
    if emb:
        kl = _drop_partial_today(emb)
        if len(kl) >= 5:
            return kl
    return []


def analyze(board):
    """单板块 → (fundCheck, entry)。字段名与 data.js 对齐，别改。"""
    inflow = board.get('netInflow')
    up, dn = board.get('upCount'), board.get('downCount')
    up_ratio = None
    if isinstance(up, (int, float)) and isinstance(dn, (int, float)) and (up + dn) > 0:
        up_ratio = up / (up + dn)
    kl = _kline_of(board)
    vr = vol_ratio(kl)
    ap = atr_pct(kl)

    flags = [bool(inflow is not None and inflow > INFLOW_MIN),
             bool(up_ratio is not None and up_ratio >= UPRATIO_MIN),
             bool(vr is not None and vr >= VOLRATIO_MIN)]
    passed = sum(flags)
    verdict, dir_hint = VERDICT[passed]

    detail = []
    detail.append(f'净流入 {inflow:+.2f} 亿{"✔" if flags[0] else "✘"}' if inflow is not None
                  else '净流入缺失✘')
    detail.append(f'上涨家数占比 {up_ratio*100:.0f}%{"✔" if flags[1] else "✘"}' if up_ratio is not None
                  else '上涨家数缺失✘')
    detail.append(f'成交额 {vr:.2f} 倍{"✔" if flags[2] else "✘"}' if vr is not None
                  else '成交额放量缺失✘')
    fund = dict(inflow=round(inflow, 2) if inflow is not None else None,
                upRatio=round(up_ratio, 3) if up_ratio is not None else None,
                volRatio=round(vr, 2) if vr is not None else None,
                passed=passed, verdict=verdict, dirHint=dir_hint,
                text=f'昨日资金三重确认 {passed}/3：' + '、'.join(detail))

    entry = None
    if ap is not None:
        s = min(ap * SUPPORT_K, SUPPORT_CAP)
        c = min(ap * CHASE_K, CHASE_CAP)
        v = min(ap * INVALID_K, INVALID_CAP)
        entry = dict(supportPct=-round(s, 2), chaseCeilPct=round(c, 2),
                     invalidPct=-round(v, 2), atrPct=round(ap, 2),
                     ma5=round(ma_pct(kl, 5), 2) if ma_pct(kl, 5) else None,
                     ma10=round(ma_pct(kl, 10), 2) if ma_pct(kl, 10) else None,
                     close=round(float(kl[-1][2]), 2),
                     basis=(f'板块指数昨收 {float(kl[-1][2]):.2f}、'
                            f'{ATR_N} 日 ATR {ap:.2f}%：回踩 {s:.2f}% 视为有承接（再深就不是回踩），'
                            f'涨过 {c:.2f}% 视为追高（不追），收盘跌破 {v:.2f}% 视为逻辑失效'))
    return fund, entry


def build(D):
    """→ ({板块名: {fundCheck, entry, board}}, miss)。

    R100z224（2026-10-26）：**按名精确匹配改成「精确优先 + 别名回退」**。
    事故：AI 每周写的是主题名（创新药 / 光模块 / 半导体设备），而 allBoards 里是同花顺
    行业名（化学制药 / 通信设备 / 半导体）。原来 `boards.get(nm)` 找不到就 `continue`，
    只是把这几个名字塞进 miss 打一行 WARN —— 结果 6 个预测板块里 3~5 个**没有买点**，
    而前端照样能显示涨幅（走 pctAlias 别名），所以这个洞**看不见**：页面不报错，只是
    板块卡上少了「承接/不追/证伪」那一块，读者以为这板块就是没给买点。

    别名表在 board_alias.json（单一事实源，前端 pctAlias 由它生成）。
    多对一时（电子 → 半导体/元件/光学光电子…）取**列表里第一个命中的板块**当主板块：
    支撑位不能平均（均价算出来的支撑位谁都不是），必须落在一条真实指数上，并在 basis
    里写明「按 X 板块近似」，让读者知道这个数是哪条指数算的。
    """
    try:
        from board_alias import load_aliases
        alias = load_aliases()
    except Exception:                                        # noqa: BLE001
        alias = {}
    boards = {str(b.get('name')): b for b in (D.get('ashare', {}).get('allBoards') or [])}
    # 同源兜底：sectorsUp/Down 的 top5 带 16:00 数据步内嵌的板块日线（同一交易日、同一指数）
    _EMB_KLINE.clear()
    for _grp in ('sectorsUp', 'sectorsDown'):
        for _b in ((D.get('ashare') or {}).get(_grp) or []):
            if isinstance(_b, dict) and _b.get('name') and _b.get('kline'):
                _EMB_KLINE.setdefault(str(_b.get('name')), _b['kline'])
    out = {}
    miss = []
    for s in (D.get('aiPrediction', {}).get('sectors') or []):
        nm = str(s.get('sector') or '')
        b = boards.get(nm)
        via = None
        if not b:
            for alt in (alias.get(nm) or []):
                if alt in boards:
                    b, via = boards[alt], alt
                    break
        if not b:
            miss.append(nm)
            continue
        fund, entry = analyze(b)
        if via and entry:
            entry['basis'] = (f'按「{via}」板块指数近似（「{nm}」无同名行业板块）：'
                              + str(entry.get('basis') or ''))
        out[nm] = dict(fundCheck=fund, entry=entry, board=via or nm)
    return out, miss


def _direction_asof(D):
    """`direction` 徽章所依据的收盘日（= aiPrediction.date 的上一交易日）。

    为什么能推出来：direction 由 08:30 那一步按「上一交易日收盘」的 fundCheck.passed 映射，
    写在 aiPrediction.date 当天。所以它的基准日 = date 的前一个交易日，不需要 AI 多写字段
    （多一个字段就多一处会写错、会被别的步骤洗掉的地方）。
    异常兜底返回 ''——调用方见到空串就不做跨日保护，保持原行为，绝不因为算不出来而阻断写入。
    """
    d = str((D.get('aiPrediction') or {}).get('date') or '')
    try:
        y, m, dd = (int(x) for x in d.split('-'))
    except (ValueError, TypeError):
        return ''
    from datetime import date, timedelta
    import common                      # 函数内导入：本模块顶层不依赖 common（--selftest 可裸跑）
    cur = date(y, m, dd) - timedelta(days=1)
    for _ in range(12):
        if common.is_trade_day(cur):
            return cur.strftime('%Y-%m-%d')
        cur -= timedelta(days=1)
    return ''


def write_back(D, res):
    """只补 fundCheck/entry 两个字段，其余一字不动（含 direction/logic/exp/stocks）。

    R100z224：`entry` 算不出来（板块日线拿不到）时**删掉旧值**，不留上一次的数。
    留着的后果是幽灵数据：昨天按旧 ATR 算出的「承接 -1.2%」今天还挂在页面上，
    读者会当成当日买点用。宁可显示「—」，也不给一个过期数字（与「抓不到≠没有」同一条纪律）。

    ★R100z247（2026-10-27 夜，用户「AI 预测被改得很乱」）：**fundCheck 不能无条件覆盖**。
    事故现场（10-27 线上）：板块卡徽章写「昨日走强」（08:30 按 10-26 收盘由 passed=3 映射、
    写定后不再更新），正文却写「昨日资金三重确认 1/3：净流入 −3.08 亿✘」（19:56 部署时本函数
    用 10-27 收盘的 allBoards 重算了 fundCheck）。同一张卡里两个「昨日」= 两个不同的交易日，
    于是 6 个板块里 3 个出现「走强 / 资金不支持」自相矛盾。

    判据用 `directionAsOf`（08:30 写 direction 时一并写入的基准日，见 prompt 3.45 步）：
      · 该字段存在且 ≠ 本次 allBoards 的基准日 → **保留旧 fundCheck**，只标记 stale；
      · 字段缺失（老数据）→ 同样保留，因为无法证明两者同源，覆盖就等于赌；
      · 相等 → 正常覆盖（这正是 08:30 那一步自己的场景，pass 后立刻写，同源）。
    为什么不是「干脆连 direction 一起重算」：direction 是当天盘前结论、verification 里
    `predicted` 逐字复制它做复盘结算（19:30 prompt 硬约束），收盘后改它会让当天复盘
    对不上账。所以只能护住 fundCheck，让页面宁可少显示也不显示错。
    """
    asof = str((D.get('ashare') or {}).get('tradeDate') or '')
    dir_asof = _direction_asof(D)
    n = n_keep = 0
    for s in (D.get('aiPrediction', {}).get('sectors') or []):
        r = res.get(str(s.get('sector') or ''))
        if not r:
            continue
        # 显式字段优先（08:30 若写了 directionAsOf 就以它为准），否则用推出来的
        d_asof = str(s.get('directionAsOf') or dir_asof or '')
        if d_asof and asof and d_asof != asof:
            # 徽章基准日与本次数据不同源：fundCheck 保持旧值，但必须让页面能看出它过期了。
            # ★只护 fundCheck —— `entry`（承接/不追/证伪）面向**下一交易日**，
            # 天然该用最新收盘算，跟徽章的回顾口径不是一回事。一刀 continue 会连买点
            # 一起冻在昨天，那才是真把「明天跌到哪买」变成过期数字。
            fc = s.get('fundCheck')
            if fc:
                fc['staleAsOf'] = asof
                fc['staleReason'] = ('徽章基准日 %s ≠ 本次数据 %s，此处保留与徽章同源的那一份'
                                     % (d_asof, asof))
            if r.get('entry'):
                s['entry'] = r['entry']
            else:
                s.pop('entry', None)
            n_keep += 1
            n += 1
            continue
        s['fundCheck'] = r['fundCheck']
        if r.get('entry'):
            s['entry'] = r['entry']
        else:
            s.pop('entry', None)
        n += 1
    if n_keep:
        print(f'[entry_zone] 保留旧 fundCheck {n_keep} 个（徽章基准日与本次 allBoards 不同源，'
              f'覆盖会造出「走强 / 资金不支持」自相矛盾）')
    return n


def selftest():
    ok, bad = 0, []

    def chk(n, c, e=''):
        nonlocal ok
        if c:
            ok += 1
        else:
            bad.append(f'{n} {e}')

    # 造一个板块：净流入 5 亿、26 涨 0 跌、最后一根量是前 5 均量 2 倍
    kl = [[f'd{i}', 100, 100 + i, 101 + i, 99 + i, 1000.0] for i in range(20)]
    kl[-1][5] = 2000.0
    b = dict(name='测试板', netInflow=5.0, upCount=26, downCount=0, kline=kl)
    f, e = analyze(b)
    chk('三重确认全过', f['passed'] == 3 and f['verdict'] == '资金已成共识', str(f['passed']))
    chk('dirHint 走强', f['dirHint'] == '走强')
    chk('entry 有区间', e is not None and e['supportPct'] < 0 < e['chaseCeilPct'] > 0)
    chk('support 不为正', e['supportPct'] < 0)
    chk('invalid 比 support 更深', e['invalidPct'] < e['supportPct'])

    # 只过一项：净流出、上涨占比低、缩量
    kl2 = [[f'd{i}', 100, 100, 101, 99, 1000.0] for i in range(20)]
    kl2[-1][5] = 500.0
    b2 = dict(name='弱板', netInflow=-3.0, upCount=3, downCount=20, kline=kl2)
    f2, _ = analyze(b2)
    chk('三项全不过', f2['passed'] == 0 and f2['verdict'] == '资金不支持', str(f2['passed']))
    chk('dirHint 承压', f2['dirHint'] == '承压')

    # 缺字段：不许当 0 分算过，也不许炸
    f3, e3 = analyze(dict(name='空板'))
    chk('缺字段 passed=0', f3['passed'] == 0)
    chk('缺字段 inflow=None', f3['inflow'] is None)
    chk('缺 kline entry=None', e3 is None)

    # ATR 上限封顶
    kl3 = [[f'd{i}', 100, 100, 120, 80, 1000.0] for i in range(20)]
    _, e4 = analyze(dict(name='高波', netInflow=1, upCount=5, downCount=5, kline=kl3))
    chk('support 封顶 2.0', e4['supportPct'] >= -2.0, str(e4['supportPct']))
    chk('chase 封顶 1.2', e4['chaseCeilPct'] <= 1.2, str(e4['chaseCeilPct']))

    # R100z224：别名回退——AI 写「创新药」，allBoards 里只有「化学制药」，必须仍能算出买点
    klA = [[f'd{i}', 100, 100 + i * 0.5, 101 + i * 0.5, 99 + i * 0.5, 1000.0] for i in range(20)]
    DA = {'ashare': {'allBoards': [dict(name='化学制药', code='881140', netInflow=5.0,
                                        upCount=60, downCount=20, kline=klA)]},
          'aiPrediction': {'sectors': [{'sector': '创新药'}, {'sector': '不存在的主题'}]}}
    resA, missA = build(DA)
    chk('别名回退命中', '创新药' in resA, str(missA))
    chk('别名回退带 entry', bool(resA.get('创新药', {}).get('entry')))
    chk('别名 basis 注明近似板块',
        '化学制药' in str(resA.get('创新药', {}).get('entry', {}).get('basis', '')))
    chk('两处都没有 → miss', missA == ['不存在的主题'], str(missA))

    # R100z224：进行中的当日 bar 必须丢掉，否则盘中活价会被写成「昨收」
    import datetime as _dt
    klP = [[f'd{i}', 100, 100, 101, 99, 1000.0] for i in range(19)] + [['2026-10-26', 100, 103, 104, 99, 900.0]]
    chk('盘中(10:00)丢掉当日未走完的 bar',
        len(_drop_partial_today(klP, now=_dt.datetime(2026, 10, 26, 9, 45))) == 19)
    chk('收盘后(15:30)保留当日 bar',
        len(_drop_partial_today(klP, now=_dt.datetime(2026, 10, 26, 15, 30))) == 20)
    chk('末根是往日 → 不动',
        len(_drop_partial_today(klP, now=_dt.datetime(2026, 10, 27, 9, 45))) == 20)
    chk('空 kline → 不炸', _drop_partial_today([]) == [])

    # write_back：entry 算不出来时必须删旧值，不许留昨天的数（幽灵数据）
    DB = {'aiPrediction': {'sectors': [{'sector': '创新药', 'entry': {'supportPct': -9.9}}]}}
    write_back(DB, {'创新药': dict(fundCheck=f, entry=None, board='化学制药')})
    chk('entry=None 时删旧值', 'entry' not in DB['aiPrediction']['sectors'][0])

    # write_back 只动两个字段
    D = {'aiPrediction': {'sectors': [{'sector': '测试板', 'direction': '走强',
                                       'logic': '原文不许动', 'exp': {'layer': 'F'}}]}}
    res = {'测试板': dict(fundCheck=f, entry=e)}
    n = write_back(D, res)
    s = D['aiPrediction']['sectors'][0]
    chk('write_back 计数', n == 1)
    chk('其余字段不动', s['direction'] == '走强' and s['logic'] == '原文不许动' and s['exp'] == {'layer': 'F'})
    chk('补上 fundCheck', s['fundCheck']['passed'] == 3)

    # R100z247：跨日保护——徽章基准日 ≠ 本次 allBoards 基准日时，fundCheck 必须保持旧值
    # （否则页面出现「昨日走强 / 昨日资金三重确认 1/3 资金不支持」同卡自相矛盾）
    f_new = dict(f, inflow=-3.08, passed=1, verdict='资金不支持', dirHint='承压', text='新口径')
    DX = {'aiPrediction': {'date': '2026-10-27', 'sectors': [
              {'sector': '银行', 'direction': '走强',
               'fundCheck': {'passed': 3, 'verdict': '资金已成共识', 'text': '旧口径'}}]},
          'ashare': {'tradeDate': '2026-10-27'}}
    chk('推导徽章基准日 = aiPrediction.date 前一交易日',
        _direction_asof(DX) == '2026-10-26', _direction_asof(DX))
    write_back(DX, {'银行': dict(fundCheck=f_new, entry=None)})
    fcX = DX['aiPrediction']['sectors'][0]['fundCheck']
    chk('跨日不覆盖 fundCheck', fcX['passed'] == 3 and fcX['text'] == '旧口径', str(fcX.get('passed')))
    chk('跨日标记过期来源', fcX.get('staleAsOf') == '2026-10-27', str(fcX.get('staleAsOf')))

    # 同源时（aiPrediction.date 与 tradeDate 相差一天，direction 正好基于 tradeDate）→ 正常覆盖
    DY = {'aiPrediction': {'date': '2026-10-27', 'sectors': [{'sector': '银行', 'direction': '走强'}]},
          'ashare': {'tradeDate': '2026-10-26'}}
    write_back(DY, {'银行': dict(fundCheck=f_new, entry=None)})
    chk('同源时正常覆盖', DY['aiPrediction']['sectors'][0]['fundCheck']['passed'] == 1)

    # 日期缺失时不做跨日保护、也不炸（保持原行为，绝不因为推不出而阻断写入）
    DZ = {'aiPrediction': {'sectors': [{'sector': '银行', 'direction': '走强'}]}, 'ashare': {}}
    write_back(DZ, {'银行': dict(fundCheck=f_new, entry=None)})
    chk('日期缺失照常写入', DZ['aiPrediction']['sectors'][0]['fundCheck']['passed'] == 1)
    chk('日期缺失不崩', _direction_asof({'aiPrediction': {}}) == '')

    print(f'[entry_zone] 自检 {ok}/{ok+len(bad)} 通过')
    for x in bad:
        print('  FAIL', x)
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    import common
    D = common.load_dashboard_data(BASE)
    res, miss = build(D)
    if a.write:
        n = write_back(D, res)
        common.write_data_js(BASE, D, label='entry_zone')
        print(f'[entry_zone] 已补 {n} 个板块的 fundCheck/entry')
        # R100z224：走别名的那几个必须点名——否则「买点算出来了」看着一切正常，
        # 读者不知道这条支撑位其实是另一条板块指数算的。
        vias = [(k, v['board']) for k, v in res.items() if v.get('board') and v['board'] != k]
        if vias:
            print('[entry_zone] 别名映射 %d 个：%s（basis 已注明按哪条板块指数算，未编造）'
                  % (len(vias), '、'.join('%s→%s' % (k, b) for k, b in vias)))
        if miss:
            print(f'[entry_zone][WARN] {len(miss)} 个预测板块在 allBoards 与别名表里都找不到：'
                  f'{"、".join(miss)}（不补，前端显示「—」，严禁编造数值）')
            print('[entry_zone][WARN] 修法：python3 board_alias.py --add \'%s=<真实行业名>\'，'
                  '或把 sector 直接写成行业名（全表见 board_alias.py --json）' % miss[0])
        # 复验落盘
        D2 = common.load_dashboard_data(BASE)
        got = {str(s.get('sector')): bool(s.get('entry')) for s in
               (D2.get('aiPrediction', {}).get('sectors') or [])}
        print(f'[entry_zone] 落盘复验：{sum(got.values())}/{len(got)} 个板块带 entry')
        return
    if a.json:
        print(json.dumps({'ok': True, 'sectors': res, 'missing': miss}, ensure_ascii=False))
        return
    if not res:
        print('[entry_zone] aiPrediction.sectors 为空或无一匹配，无输出')
        return
    print(f'{"板块":<12}{"确认":<6}{"方向提示":<8}{"承接":>8}{"不追":>8}{"证伪":>8}  ATR')
    for nm, r in res.items():
        f, e = r['fundCheck'], r['entry'] or {}
        print(f'{nm:<12}{f["passed"]}/3   {f["dirHint"]:<8}'
              f'{e.get("supportPct", 0):>+7.2f}%{e.get("chaseCeilPct", 0):>+7.2f}%'
              f'{e.get("invalidPct", 0):>+7.2f}%  {e.get("atrPct", 0):.2f}%   {f["verdict"]}')
    if miss:
        print(f'[WARN] 未匹配板块：{"、".join(miss)}')


if __name__ == '__main__':
    main()
