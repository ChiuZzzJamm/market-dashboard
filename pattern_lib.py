#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""形态分类（pattern_lib.py，2026-12-01 用户口径）。

用户的边界（原话）：
    「连续连板涨的那些就不用分析了，风险大于收益……二连板然后断板洗盘再涨停这个也算是断板反包，
      但是二连板晋级三连、晋级四连这种没有洗盘的就不用了。」

所以只认一种形态：

    断板反包 = 涨停 → **至少一天未封板（断板）** → 洗盘（可以 0~N 天，但不能再涨停）
              → 当日再次涨停

反向排除：
    · 连板晋级：昨天也是涨停、中间没有断板 → 不是反包（含一字板、缩量板）
    · 首板：前面没有“涨停后断板”的结构 → 不是反包

分类结果给 success 池 / 台账 / 卡片共用，避免同一个词三种理解。
"""


def _pct(bars, i):
    try:
        return (float(bars[i][2]) / float(bars[i - 1][2]) - 1) * 100
    except Exception:                                            # noqa: BLE001
        return 0.0


def limit_pct(code):
    return 19.9 if str(code).startswith(("30", "68")) else (
        29.9 if str(code).startswith(("4", "8", "92")) else 9.8)


def pattern_of(code, bars, upto=None):
    """返回 (pattern, detail)。

    pattern ∈ {"断板反包", "连板晋级", "首板", "其他"}
    bars 为 [[day, open, close, high, low, volume], ...]（升序），upto 为判定日（默认最后一根）。
    """
    if not bars or len(bars) < 4:
        return "其他", {"why": "K 线不足"}
    lim = limit_pct(code) - 0.3
    idx = len(bars) - 1
    if upto:
        for i, b in enumerate(bars):
            if str(b[0])[:10] <= str(upto) and i > 0:
                idx = i
    if _pct(bars, idx) < lim:                       # 当日不是涨停 → 不是任何“反包”
        return "其他", {"why": "当日未涨停"}
    # 往前找最近的断板日：连续涨停段之后第一个未封板日
    i = idx - 1
    if i < 1:
        return "首板", {"why": "无前置结构"}
    if _pct(bars, i) >= lim:
        # 昨天也涨停 → 连板延续，往前追溯是否曾有断板
        j = i
        while j >= 1 and _pct(bars, j) >= lim:
            j -= 1
        # j 是连板段之前的那个交易日
        if j >= 1 and _pct(bars, j) < lim:
            # 连板段之前若还有涨停，则“断板→再连板”属于反包后接续，这里按连板晋级处理
            return "连板晋级", {"why": "连续涨停 %d 天（中间无断板）" % (idx - j), "run": idx - j}
        return "连板晋级", {"why": "连板延续", "run": idx - i + 1}
    # 昨天未封板 → 需要更早有涨停，且从断板日到今天之间不能再有涨停
    k = i
    while k >= 1:
        if _pct(bars, k) >= lim:
            break
        k -= 1
    if k < 1:
        return "首板", {"why": "前面没有涨停"}
    # k = 最近一次涨停日；断板日应为 k+1（未封板）
    # 洗盘天数**不含断板日本身**：11-26 涨停 → 11-27 断板 → 11-30 洗 1 日 → 12-01 反包 = 洗 1 日
    wash = idx - (k + 2)
    if wash < 0:
        return "其他", {"why": "结构异常"}
    for m in range(k + 1, idx):
        if _pct(bars, m) >= lim:                    # 洗盘期又涨停 → 不属于“洗盘后反包”
            return "连板晋级", {"why": "洗盘中再度涨停"}
    if wash < 0:
        wash = 0
    return "断板反包", {"limitDay": str(bars[k][0])[:10], "washDays": wash}
