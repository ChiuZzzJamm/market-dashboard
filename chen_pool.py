#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""陈学长「断板反包」独立技术指标（data.js 顶层 chenPool）。

================================================================================
为什么单独建一个指标（2026-10-25 用户要求）
================================================================================
原话：「建一个陈学长技术指标，而不是更新断板反包，这样过一周可以回测哪个胜率高，
也能看两个技术指标选出来的标的有什么区别。」

所以本脚本**只读不改** check_duanban.py / merge_duanban.py / duanban 节点：
断板反包池保持原样做对照，本脚本产出并行的第二套池。两边用**同一套结算口径**
（见 settle_one）算胜率，结果才可比。

口径来源：抖音「陈学长不吃面」（自称狼哥/狼王）269 份视频蒸馏 ——
技能 duanban-fanbao-chen（SKILL.md / GLOSSARY.md / EVIDENCE.md）+ 工作区
`/Users/loccco/WorkBuddy/2026-10-25-16-47-48/陈学长断板反包/` 的实证结论。

================================================================================
口径（2026-10-25 冻结；回测出结果前不许改这些数字，否则就是拿未来调参）
================================================================================
连板数不是门槛 —— 只有一套规则，「T 日连板数 ≥ 2」不作准入门槛。
  用户 2026-10-25 纠正：「陈学长没有要求连板≥2，首板也可以。」
  他确实说过 001「你连板都没有，你反包什么呢兄弟」，但那是**偏好/打分**语境，不是准入条件；
  把它当硬门槛是我方早期的取舍（当时的注释写过「这是单一条件里边际最大的一条」= 统计结论，
  不是他的规则），已删。首板进池后连板数仍然算出来、仍然显示在卡片与弹窗上、仍然参与排序 ——
  「有连板前情」是他的加分项，不是门票。这条改动同时把「断板池 87% 是首板」这个
  两池差异的主因拆掉了，所以两个池的重合度会明显上升，差异主要来自「爆量断板」这一层。

硬结构 —— strict 严格池与 loose 放宽池都要求：

  S1 沪深主板 60/00，最新收盘 ≥ 4 元
       他 041：「四块钱以下的不要」。这条没被数据反驳，照做。
  S2 T 日涨停（涨幅 ≥ 9.8%，主板口径）
  S3 T 日连板数 —— **只计算、只展示、只排序，不做门槛**（见上）
       实测边际仍在（首板 触+3.5% 36.2% → 2 连板 50.9% → 3 连板 61.5%），
       所以卡片上照样写「N 板」，读者能自己按这个维度再筛一遍。
       ⚠️ 连板数由 K 线自算（calc_lbc），不用涨停池 lbc 字段——涨停池只回看 5 天，
       且东财兜底源根本没有该字段，靠字段会在降级时把全池误杀。
  S4 T+1 断板（未续板）且量比 V(T+1)/V(T) ≥ 2.0，**不设上限**
       他 008：「这根大阴它的量要越大越好。」实测 1.1~3.5 倍之间毫无区别
       （37.5/37.5/38.7），3.5 倍以上才是信息所在（3.5–5 倍 46.3%、5–8 倍 49.7%）。
       看板 `1.1 <= r1 <= 3.5` 的上限把最好一档砍掉了。
       >8 倍均值转负（-0.35%），不排除但前端标「爆量尾部风险」。
  S5 T+2 起缩量：V(T+2) < V(T+1)
  S6 洗盘 2~5 日（T 日距今 2~5 个交易日；涨停=异动，次日=洗盘第 1 日）
       他 025：「洗个七八天？没道理。」实测缩量 1 天反包率 23.0% > 2 天 18.4% > 3 天 14.8%，
       故窗口收到 4 天（看板是 5 天）。
  S7 收盘不破 T 日最低价 ×0.98
       他 269 说破位只是「进入观察」，但实测「破了 T 日开盘价但没破 low」那 580 笔
       反而更好（触+3.5% 41.9% vs 守住 37.3%）→ 锚点用 low 比用开盘价更合适。
  S8 最新收盘 ≥ MA5 ×0.97（站稳）

软条件 —— 只有 strict 严格池额外要求（这两条最严，会把样本砍到 1/6）：

  S9 T 日缩量：V(T) / 前 5 日均量 ≤ 1.0
       他 008：「缩量代表着高度控盘，没有什么人出也没有什么进。」
       实测单调 16 个点：<0.8 → 触+3.5% 44.7%，>3 → 28.9%。
  S10 T+1 大阴：涨跌幅 ≤ -3%
       他 008：「砸得越深越好，一步洗到位。」实测 <-7% 触+3.5% 50.6%，
       而 -3~0% 是全部档位里唯一均值为负的（-0.06%、33.6%）。

⭐ 为什么拆 strict / loose 两个池：单测「叠加越多越好」在记忆里已被证伪——
   ⑦⑧ 两条叠加后样本从 1105 掉到 132，边际只剩 2~3 个点。所以两个池都留痕，
   一周后能直接回答「他这两条软条件到底值不值」。这是本模块存在的意义。

⭐ 为什么没有漏斗（用户 2026-10-25「这个删掉」）：
   漏斗解释的是「为什么只剩这几只」，但它把「一天的分层统计」放到了用户每天要看的位置，
   而且连板那道门（当时拦下 110 只）本身是错的。判定逻辑没变，只是不再向 data.js 输出 funnel。
   判据的可解释性改由「口径折叠块 + 卡片脚注的形态串」承担。

================================================================================
明确不采纳的三条（他的原话，但数据方向相反）—— 不许后人再「补上」
================================================================================
  ① 「三十五十亿市值」（041）：实测 >100 亿 触+3.5% 44.0% > 30–50 亿 33.6%，
     完全反向。他那句话的上下文是「成交量好不好算」= 执行便利性，不是收益优势。
  ② 「最上面的不做」（041）：实测高位组（收盘/120日最高 >0.95）41.9% > 低位组 32.4%。
     他指的是「没有连板前情、没人接力」的那种高位，不是有连板的强势高位。
  ③ 「已经反过一次的不做」（006）：实测已反过一次 52.7% vs 还没反过 36.8%，差 4 倍。
     他指的是「反过之后又走弱两天」，数据里多数是「还在连板中的强势票」= 动量。
  → 这三条是「配他的执行方式才成立」的条件，当筛选器用会反向。

================================================================================
日线做不到的（如实标注，不假装实现）
================================================================================
分时单根量 ≥ 流通市值 0.5%／量额双放／量能递增／盘口撤单／量化特征（九十度角、锯齿分时）／
板块内角色（将军·元帅·气氛组）／自选池熟悉度。这些是他真正的决策依据，
但免费源无历史分时。页面写「缺口」，不写「已实现」。

================================================================================
买点 / 卖点 / 止损 / 仓位 —— 看板完全没有，这里给
================================================================================
  买点：确认日**次日开盘**买入（确认式：等洗盘缩量走完再进，不追涨）。
        他 149：「我的目的就是今天要走，我想要的就是 3、4、5 厘米。」
  卖点（2026-12-31 用户）：反包成功＝当日涨幅≥5% 或涨停；涨停→涨停价止盈，未涨停→日内最高价止盈。
        或持仓满 HOLD_DAYS（当前 5）个交易日无条件走。
        他 006：「抓一只羊一般不超过两天。」（原法 +3.5% / 2 日 → 实测 +5% / 10 日 → 现 +7% / 5 日）
  止损：洗盘段（T+1..确认日）最低价。他 269：「破了第一天小阴的支撑位……就是止损的时候。」

  ⚠️ R100z233（2026-10-26）：上面三条是**他本人的原法**，实测已改为 +5% / 持 10 日 /
      止损锚=T 日最低价（原法 +0.701% → 实测 +3.054%）。**这是对原法的主动偏离，
      不是我读错了他的规则**——原话引文保留在这里，就是为了让读者能一眼看出差在哪、
      以及为什么改（原因见 RULE_FROZEN_AT 上方的分解表）。
  仓位：RISK_BUDGET / 止损距离 —— 单笔最大亏总仓 1.5%（他的原话是「高 4 低 6」那套
        按位置分档的量法，但那一档没在视频里量化到可复现，所以这里只用能算的部分：
        亏多少由「仓位 × 止损距离」决定，止损越宽仓位越小，1.5% 封顶）。
        ⚠️ 这不是可选建议：实测放开连板/爆量后亏超 -5% 的比例从 8.4% 升到 14.3%，
        只改筛选不改仓位就是把胜率换成爆仓概率。

================================================================================
用法
================================================================================
  python3 chen_pool.py --module --out chen_draft.json   # 只出草稿（不写 data.js）
  python3 chen_pool.py --merge                          # 出草稿并合并进 data.js（含留痕结算）
  python3 chen_pool.py --settle-only                    # 只结算留痕，不动池

退出码恒为 0（池空是合法状态）。抓取失败会在 stderr 明确告警，并保留既有 chenPool。
"""
import argparse
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import check_duanban as CD                       # 复用抓取/打标（只 import，不改它）
from common import (write_data_js, write_json_atomic, roll_fail_pool,
                    trading_days_between, today_trade_date, is_trade_day,
                    split_suspended)

DATA_JS = os.path.join(HERE, "data.js")
LEDGER = os.path.join(HERE, "chen_ledger.json")

# ---------------------------------------------------------------- 冻结参数
# R100z221（用户 2026-10-26）：「不要有什么 v1v2，就只有一个版本」。
# 原先这里挂着 RULE_VERSION 常量、台账每一条都写 ruleVersion、页面口径块里写「本版的修正点，
# 上一版误把连板≥2 当成准入门槛」——三处都在解释一段已经不存在的历史，读者要花力气才能确认
# 「我现在看的到底是哪一版」。现在只留冻结日期：参数在回测出结果之前定死、出结果后不调参，
# 这个承诺用日期表达就够了，不需要版本号（只有一个版本时，版本号是噪音）。
# ⚠️ 台账里已有的 13 条样本**不删**：旧口径（要求连板≥2）选出来的票是新口径的子集，
#    它们同样满足今天的全部条件，混在一起不构成污染；删掉等于凭空减少样本量。
#    这也与审核意见 §6「清掉旧版从零计数」不同——那条建议假定两套规则互斥，实际是包含关系。
#
# R100z233（2026-10-26）：**冻结被解除了，日期随之更新到 2026-10-26**。
# 2026-10-25 那次冻结的承诺是「回测出结果前不调参」；现在 829 笔样本已跑完
# （`chen_study.py` 基线 → `rule_final_check.py` 八组候选 → 训练/样本外分段验证），
# 按用户当日「深度优化陈学长」的指令，把实测更优的口径换进来，并重新冻结。
# 改了三处、只这三处：入场加「距MA5≥3%」、止盈 3.5%→5%、持有 2→10 日、止损锚
# 洗盘段最低价→T日最低价。逐项分解与反直觉说明见下方 R100z233 常量块。
# 解冻不是「随手调参」：新口径的样本外（2026-01~）是 +2.972%，训练段 +3.090%，
# 两段一致；而原法样本外只有 +0.770%。没有这条对比就不该解冻。
RULE_FROZEN_AT = "2026-10-26"
PRICE_MIN = 4.0          # S1 股价下限（元）
VOL_UP_MIN = 2.0         # S4 断板日放量倍数下限（无上限）
SHRINK_MAX = 1.0         # S9 T 日缩量上限 V(T)/前5日均量
BIGDROP_MAX = -3.0       # S10 T+1 涨跌幅上限（%），≤ -3 才算大阴
MAX_WASH_DAYS = 5        # S6 洗盘 2~5 日（2026-12-31 用户口径：涨停次日算洗盘第 1 日，区间 2~5 日）
# 2026-12-31 用户：洗盘期内**收盘**跌破异动日最低价直接剔除进失效池；盘中跌破、收盘站上 → 仍留在池里。
BREAK_ON_CLOSE = True
LOW_TOL = 1.00           # S7 破位判据＝收盘价对异动日最低价，不容忍（2026-12-31 用户口径：收盘跌破即剔除；盘中破不算）
MA5_TOL = 0.97           # S8 站稳容忍 3%
TARGET_PCT = 5.0         # 反包成功线 +5%（2026-12-31 用户：涨幅≥5% 算反包成功；涨停按涨停价、未涨停按日内最高价止盈，不再固定 7%）
TRADE_COST_PCT = 0.20    # 双边交易成本估算：佣金~0.05% + 卖出印花税0.05% + 过户费 + 滑点~0.1%（净收益口径用）
STOP_PCT_FALLBACK = -3.0  # 止损兜底（无 T 日最低价时）
# R100z365（2026-11-20 23:37 交易员复核）：10 日 → **5 日**。
# 台账同一样本按持有期复算（+5% 止盈、结构止损）：
#   全样本   3 日 −0.13%｜5 日 −0.95%｜10 日 −1.36%
#   可做集(R≤5%) 3 日 +1.65%｜5 日 **+1.78%**｜10 日 +1.49%
# 越拿越差：这类形态的溢价在 2~3 天内释放完，第 4 天起只是把浮盈还回去。
# 5 日留一天缓冲（T+1 交割 + 停牌），比 3 日更稳；冻结在条目上，老样本不受影响。
HOLD_DAYS = 5            # 持仓上限（交易日）
RISK_BUDGET = 1.5        # 单笔最大亏总仓 %
# 结算明细（页面弹窗）保留多少个交易日 —— 用户 2026-11-04：「卖出后 30 个交易日清除」。
# ⚠️ 只作用于**渲染**，台账一条不删：统计（胜率/均值）用的是全量，删了就是把历史胜率改写一遍。
SETTLE_KEEP_DAYS = 30
# R100z233b：**旧口径的数值必须留在代码里**，不是为了兼容旧代码，而是为了让台账里
# 换版前就开仓的样本能按它自己的参数结算。settle_one 改读条目自带的 tgtPct/holdDays 之后，
# 这两个常量是「历史条目的缺省值」——删掉它们，那 9 条 2026-10-25 的样本会被 5%/10 日
# 重新结算，等于换版那天把历史胜率悄悄改写一遍（这正是我差点犯的错：第一次跑 --merge
# 时它们已经被按 +5% 记成 win 了）。
TARGET_PCT_PREV = 3.5    # 换参前的止盈（只给台账旧条目结算用，别删）
HOLD_DAYS_PREV = 2       # 换参前的持有上限（同上）

# ---------------------------------------------------------------- 口径（2026-10-26 定稿）
# 出处：`chen_study.py` / `rule_final_check.py`，全市场 829 笔基线样本，
# 训练 2024-01~2025-12 / 样本外 2026-01~ 分开验（冻结参数不动，只改这三处）。
#
#   ⚠️ 2026-11-01（R100z289）：下表**作废，不要引用**。`chen_study.collect()` 的 S7
#   （不破 T 日低点）当时写成 `min(st.c[i1:n])`，n 是数据末尾而不是信号日，等于站在
#   今天回看整段未来；而「跌破 T 日低点」正是止损触发条件 → **止损出局的样本被整条删掉**，
#   只留下赢的和没破位的。窗口截到确认日后同口径重跑（5866 笔）：
#
#     口径                                        全样本      训练      样本外    胜率
#     原法（wash_low 止损 / +3.5% / 持 2 日）    −0.150%   −0.149%   −0.153%   48.6%
#     本口径（zt_low 止损 / +5% / 持 10 日 / 本过滤） +0.319%   +0.374%   +0.174%   63.8%
#
#   **排序没变**：候选 g（本口径）仍是八组里最高的一组，所以参数不是选错了，
#   是量级被高估了约一个数量级。样本外仍为正但只有训练段的一半，衰减是真的。
#   下表保留原文只为可追溯，任何「本口径 +3.054%」的说法都不要再写进页面/推送。
#
#   口径                                        全样本      训练      样本外    胜率
#   （作废）原法                                 +0.701%   +0.671%   +0.770%   59.6%
#   （作废）本口径                               +3.054%   +3.090%   +2.972%   83.9%
#
# 三处改动各自单独测过的效果（不是可加关系，每一项都是和原法比）：
#   · 止损锚 wash_low → zt_low（T 日最低价）：59.6% → 67.6%，+0.701% → +1.010%
#     原因：洗盘段最低价常常只比买价低 2~3%，等于把止损挂在噪声里，日内正常
#     波动就被打掉；T 日最低价是形态的**定义边界**，破了才说明反包失败。
#   · 止盈/持有 +3.5%/2 日 → +5%/10 日：+1.446%（原法只持 2 天，走不完反包的第二段）
#   · 距 MA5 ≥ 3%（MA5_GAP_MIN）：这是最强的一条，见下。
#
#   ⚠️ 这三条的方向在诚实样本上依然成立（zt_low 优于 wash_low：−0.150%→−0.047%；
#   加距MA5 过滤 +0.132%→+0.209%；持 10 日优于持 5 日 +0.209%→+0.319%），
#   但下面引用的幅度全部来自污染样本，需要按上表打折后再看。
#
# ⚠️ 反直觉但实测，别「好心」改回去：距 MA5 **越远越好**。
#      0~2%：45.4% 胜率 / +0.018%      2~5%：过渡段
#      >5% ：68.6% 胜率 / +1.078%
#   直觉以为「刚站上 MA5 就买最便宜」，实测相反——刚贴住 MA5 说明反包还没被
#   资金确认，只是止跌；真正要走的那一波，确认日收盘就已经明显脱离 MA5 了。
#
# 密度：1.50 只/交易日（602 笔 / 341 个信号日），池子不会空转也不会灌水。
MA5_GAP_MIN = 3.0        # 确认日收盘相对 MA5 的最小溢价（%）
# R100z222（审核意见 §19.4）：次新股硬门槛。Tencent 主源回 70 根、新浪备用回 40 根，
# 上市不足 35 个交易日的票两根源都会短于这个数——用它判「次新」比任何日期字段都可靠
# （get_kline 只回 K 线，拿不到上市日）。他明确不做新股：首板要「横盘整理」之后，
# 新股没有横盘；而 calc_lbc 会把上市首日的 +44% 当成「涨停 + 1 板」。
NEW_STOCK_MIN_BARS = 35
# 审核意见 §8：止损距离 > 10% 的票单独标记（本口径持有 10 日，宽止损是可达的，
# 标记含义已从「止损形同虚设」改为「止损偏远、仓位压到底仍偏险」，见 trade_params）。
STOP_FAR_PCT = 10.0
# R100z365（2026-11-20 23:37「从专业交易员身份判断」）：**改买点，不改止损**。
# 上一版把止损硬收口到「买价 −5%」，数值上把期望从 −1.36% 抬到 −0.05%，但那是**用错工具**：
# 止损从「结构位」变成了与形态无关的固定百分比，代价是胜率 58% → 48%（被噪音扫掉）。
# 同一样本换成「不买」实现同样的 5% 风险上限：
#    只做 R≤5%（结构止损不动）→ n=25、胜率 56%、均值 **+1.49%**、最大亏 −4.1%；
#    止损收口 −5%          → n=179、胜率 48%、均值 −0.05%。
# 结论：**风险预算该由「买点」和「仓位」管，不该由「止损位」管**。
# 所以：止损永远是结构位；R>5% 的票不给「可做」，改给「等回踩」+ 回踩目标价。
ENTRY_R_MAX = 5.0        # R=(参考买价−结构止损)/参考买价，≤5% 才叫「可做」
ENTRY_R_WATCH = 8.0      # 5~8% = 等回踩；>8% = 不追
POS_FLOOR = 2.0          # 仓位下限 5% → 2%：R 大的单子自动缩到很小，靠仓位而不是止损控风险
# 已删除 LBC_MIN（连板门槛）：连板数仍由 calc_lbc 算出，只展示/排序，不拦截。
# 用户 2026-10-25：「陈学长没有要求连板≥2，首板也可以」。


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- 判定
def calc_lbc(kl, iT, th):
    """从 K 线自算 T 日连板数（含 T 日）。容忍 0.3 个点（前复权微调）。

    为什么不用涨停池的 lbc 字段：① 涨停池只回看 5 天，更早起的连板数不到；
    ② 东财兜底源（fetch_zt_pool_em）根本没有 lbc 字段，靠它会在降级时把全池误杀成「首板」。
    """
    cnt = 0
    i = iT
    while i >= 1:
        c0 = float(kl[i - 1].get("close") or 0)
        c1 = float(kl[i].get("close") or 0)
        if c0 <= 0:
            break
        if (c1 - c0) / c0 * 100 >= th - 0.3:
            cnt += 1
            i -= 1
        else:
            break
    return cnt


def _lbc_txt(lbc):
    """连板数的中文写法。首板是合法候选，写成「1板」会让人以为门槛还在。"""
    n = int(lbc or 0)
    if n <= 0:
        return "涨停"
    return "首板" if n == 1 else ("%d板" % n)


def _ma5(kl, j):
    """第 j 根（含）往前 5 根收盘均值。j < 4 时返回 0（不够 5 根不算站稳）。"""
    if j < 4:
        return 0.0
    s = 0.0
    for i in range(j - 4, j + 1):
        c = float(kl[i].get("close") or 0)
        if c <= 0:
            return 0.0
        s += c
    return s / 5.0


def _structure(code, kl, zt_iso, min_days_ago):
    """chen_stage / chen_watch 共用的前置硬结构（S1/S2/S4/S7）。

    R100z222（审核意见 §18）：原先两个函数把这套判定逐行复制了两遍，注释还写着
    「共用前置判定，避免两套口径」——那正是 24.10 那类死链的标准来源：下次只改一处
    （VOL_UP_MIN / LOW_TOL），新增的票就按老规则判，而你看不出来。
    现在只有这一份实现，两个池的差异被压缩成「min_days_ago 传 1 还是 2」和
    后面各自的收尾（确认 vs 待缩量/待企稳）。

    返回 dict（键见 return）或 None（不成立 / 窗口外）。
    """
    n = len(kl)
    # 次新股门槛（§19.4）：K 线不足 35 根 → 上市太近，他明确不做（首板要有横盘整理）
    if n < NEW_STOCK_MIN_BARS:
        return None
    if not re.match(r"^(60|00)\d{4}$", str(code)):
        return None
    iT = next((i for i, k in enumerate(kl) if str(k.get("day")) == zt_iso), None)
    if iT is None:
        return None

    def CL(i):
        return float(kl[i].get("close") or 0)

    def LO(i):
        return float(kl[i].get("low") or 0)

    def VO(i):
        return float(kl[i].get("volume") or 0)

    def PC(i):
        if i < 1 or CL(i - 1) <= 0:
            return 0.0
        return (CL(i) - CL(i - 1)) / CL(i - 1) * 100

    # S1 股价
    if CL(n - 1) < PRICE_MIN:
        return None
    # S2 T 日涨停
    th = CD.limit_ratio(code)
    if PC(iT) < th:
        return None
    vT = VO(iT)
    if vT <= 0:
        return None
    # S3 连板数（只算不拦：首板同样是合法候选——用户 2026-10-25 纠正）
    lbc = calc_lbc(kl, iT, th)
    days_ago = n - 1 - iT
    if days_ago < min_days_ago or days_ago > MAX_WASH_DAYS:
        return None
    # S4 T+1 断板放量
    i1 = iT + 1
    if i1 > n - 1:
        return None
    r1 = VO(i1) / vT
    if PC(i1) >= th or r1 < VOL_UP_MIN:
        return None
    # S7 不破 T 日低点（先查，破了直接失效，不再进观察池）
    lowT = LO(iT)
    wash_low = min([LO(i) for i in range(i1, n)] or [0])
    if lowT > 0 and min(CL(i) for i in range(i1, n)) < lowT * LOW_TOL:
        return None

    # 软条件用到的量能基准（S9：T 日量 / 前 5 日均量）
    v5 = [VO(i) for i in range(max(0, iT - 5), iT)]
    avg5 = (sum(v5) / len(v5)) if v5 else 0.0
    return {
        "n": n, "iT": iT, "i1": i1, "i2": iT + 2, "lbc": lbc, "th": th,
        "r1": r1, "drop1": PC(i1), "days_ago": days_ago, "wash_low": wash_low,
        # 止损锚用 T 日最低价。它固定在 T 日、不随后续走势移动，
        # 是「反包失败」的定义边界；wash_low 会随着确认后的K线滚滚下移，
        # 同一笔交易昨天和今天算出的止损价不一样，台账没法复现。
        "zt_low": lowT,
        "shrink_t": (vT / avg5) if avg5 > 0 else None,
        "zt_md": "%s/%s" % (zt_iso[5:7], zt_iso[8:10]),
        "CL": CL, "VO": VO,
    }


def _atr_stop_price(kl, upto):
    """ATR(14)×k 止损（2026-12-31 起两池的持仓止损）：k＝上行 2.0 / 其余 1.5，
    宽度钳在 2.5%~10%，**收盘确认**才出。直接复用 atr_stop 的公式（不复制第二份）。"""
    try:
        import atr_stop as _AS
    except Exception:  # noqa: BLE001 —— atr_stop 导入失败只影响止损计算，退回旧锚
        return None
    bars = []
    for b in kl[:upto + 1]:
        try:
            bars.append([b.get("day"), float(b.get("open") or 0), float(b.get("close") or 0),
                         float(b.get("high") or 0), float(b.get("low") or 0),
                         float(b.get("volume") or 0)])
        except (TypeError, ValueError):
            return None
    if len(bars) < 6:
        return None
    atr, _n, _enough = _AS.atr_wilder(bars)
    if atr is None:
        atr = _AS.amp_fallback(bars)
    if not atr or atr <= 0:
        return None
    trend, _m20, _m60 = _AS.trend_of(bars)
    k = _AS.K_TREND if trend == "上行" else _AS.K_RANGE
    stop, _basis, _over = _AS.stop_of(float(bars[-1][2]), atr, k, bars)
    v = round(float(stop), 2)
    return v if v > 0 else None


def chen_stage(code, kl, zt_iso):
    """单只候选的陈学长口径判定（确认池）。

    返回 dict：
      {pool:'confirmed', tier:'strict'|'loose', stage, form, metrics,
       days_ago, stop_price, confirm_idx, since_confirm}
    或 None（不成立 / 窗口外）。

    R100z222（审核意见 §1/§2/§4）：**确认日不再等于「T+2 那一天」**。
    S5（缩量）钉死在 T+2，但 S8（站稳 MA5）原来只看最后一根——于是
      · 一只票在 T+2 确认后，只要形态不破就会连着挂 T+3、T+4，页面把「确认后第 3 天」
        当今天的买入信号，台账却只记第一天（§2）；
      · form 里写「N日缩量」，而 N 实际是「涨停日距今几天」，且最后一根的量从没验过（§4）。
    现在从 T+2 起逐根找**第一根站上 MA5 的交易日**，那就是它真实的确认日；
    `since_confirm = 0` 表示今天就是确认日，>0 表示这只票是几天前该买的。
    判定只用 confirm_idx 及其之前的数据，不含任何前视。
    """
    st = _structure(code, kl, zt_iso, 2)
    if not st:
        return None
    n, i2, VO, CL = st["n"], st["i2"], st["VO"], st["CL"]
    if i2 > n - 1:
        return None                  # 还没到 T+2 = 待缩量（走 chen_watch）
    if not (0 < VO(i2) < VO(st["i1"])):
        return None                  # S5 缩量未过

    # S8 + S8b：确认日 = 从 T+2 起**第一根同时满足「站稳 MA5」且「溢价达标」**的交易日。
    # S8b 溢价门槛的用意是「确认日必须明显脱离 MA5，不能只是贴住」——
    # 这条把期望从 +0.70% 拉到 +3.05%（详见文件头 R100z233 表的 0~2% vs >5% 对比）。
    #
    # ⚠️ 2026-10-27 修 bug（用户问「大洋电机为什么没进陈学长池」时查出来）：
    # 原写法是「先取第一根站稳的日 j 当确认日，再拿 j 的溢价去卡 3%」，两步是**串联**的。
    # 于是 T+2 只站上 MA5 一点点（如 +1.69%）、T+3 才明显脱离（+7.66%）的票，
    # 第一步就把 confirm_i 钉在 T+2，第二步用 T+2 那个不够的溢价把**整只票永久判死**——
    # 它明明在窗口内走到了合格状态，却因为「第一次站上时还不够强」再也不会被看到。
    # 实测大洋电机 002249 正是这个形状：10-26 站上（+1.69%，差 1.31pp）→ 被拒；
    # 10-27 涨到 +7.66%（远超 3%）→ 但因为 confirm_i 已经钉死，今天照样进不来。
    # 全市场同形状的实测：现行口径 n=1338（胜率 71.7% / 均值 +0.769%），
    # 改成本写法 n=1443（71.6% / +0.767%）——**多 63 笔、胜率均值几乎不动**，
    # 说明漏掉的不是「差票」，是被第 2 步误杀的好票。所以这是纯漏筛，不是放松标准。
    # 现在把两步合并成一个条件：不达标就继续往后找，找到即确认日。
    confirm_i = None
    gap_ma5 = -99.0
    for j in range(i2, n):
        m = _ma5(kl, j)
        if m <= 0 or CL(j) < m * MA5_TOL:
            continue
        g = (CL(j) / m - 1) * 100
        if g < MA5_GAP_MIN:
            continue                     # 这根只是站上、还没脱离 → 继续等下一根
        confirm_i, gap_ma5 = j, g
        break
    if confirm_i is None:
        return None

    # ---- 软条件（只影响 strict / loose 分档）
    shrink_t = st["shrink_t"]
    drop1 = st["drop1"]
    soft_ok = (shrink_t is not None and shrink_t <= SHRINK_MAX and drop1 <= BIGDROP_MAX)

    lbc, r1, wash_low = st["lbc"], st["r1"], st["wash_low"]
    # 2026-12-31 用户：持仓止损改 ATR(14)×k（收盘确认）；异动日最低价退回成 S7 剔除线。
    # 取不到 ATR（K线不足/异常）才退回旧锚（zt_low / wash_low），并在锚标记里如实写。
    stop_anchor = st.get("zt_low") or wash_low
    _stop_tag = "zt_low" if st.get("zt_low") else "wash_low"
    _atr_stop = _atr_stop_price(kl, confirm_i)
    if _atr_stop:
        stop_anchor, _stop_tag = _atr_stop, "atr"
    lag = confirm_i - st["i1"]              # 断板日 → 确认日 间隔（交易日）
    # 2026-11-26 重定义严格池：软条件达标 **且** 主题材 **且** 确认不超过 3 个交易日。
    # 依据：成功样本 11/11 在主线；洗盘 ≤4 日。缺一条就退到放宽池——不是剔除，
    # 是让它带着「为什么没进严格池」的理由待在放宽池里。
    # 概念库只覆盖 242 只（不是全市场）→ 查不到不能当「非主线」罚下去，
    # 否则严格池会被覆盖缺口清零（2026-11-26 实测：加这条后 strict=0）。
    # 三态：True 主线 / False 明确非主线 / None 未知（放行，但 form 里标出来）。
    _ml = _MAINLINE.get(str(code))
    mainline = (_ml is not False)
    tier = "strict" if (soft_ok and mainline and lag <= 3) else "loose"
    why_loose = ""
    if tier == "loose":
        miss = []
        if not soft_ok:
            miss.append("量能条件未达标")
        if _ml is False:
            miss.append("非当期主线")
        elif _ml is None:
            miss.append("题材未知（概念库未覆盖）")
        if lag > 3:
            miss.append("确认滞后 %d 日" % lag)
        why_loose = "、".join(miss)
    since = n - 1 - confirm_i               # 确认后已过几个交易日（0 = 今天确认）
    lag_txt = "次日缩量确认" if lag == 1 else ("%d日缩量确认" % lag)
    form = "%s %s涨停→次%.1f倍量收%+.1f%%→%s·站稳MA5" % (
        st["zt_md"], _lbc_txt(lbc), r1, drop1, lag_txt)
    if why_loose:
        form += "·放宽：" + why_loose
    if shrink_t is not None:
        form += "（T日量%.2f倍均量）" % shrink_t
    form += "（较MA5+%.1f%%）" % gap_ma5
    if since > 0:
        # 老票必须自曝：否则读者会把它当今天的买入信号（§2 的核心问题）
        form += "（确认后第%d日·非当日新信号）" % (since + 1)

    metrics = {
        "lbc": lbc,
        "volRatio": round(r1, 2),
        "shrinkT": round(shrink_t, 2) if shrink_t is not None else None,
        "drop1": round(drop1, 2),
        # §4：washDays 的字面意思被误读成「缩量了几天」。改成两个语义明确的字段：
        "confirmLag": lag,          # 断板日到确认日隔了几个交易日
        "sinceConfirm": since,      # 确认后又过了几个交易日（0 = 今天确认）
        "washDays": since,          # 兼容旧读者，值同 sinceConfirm（确认后第 N 天）
        "stopPrice": round(stop_anchor, 2) if stop_anchor > 0 else None,
        # R100z351：把「这个止损价锚在哪」一起记下来（旧条目 zt_low，2026-12-31 起 atr）。
        "stopAnchor": _stop_tag,
        "tailRisk": r1 > 8.0,
    }
    return {"pool": "confirmed", "tier": tier, "stage": "缩量确认", "form": form,
            "metrics": metrics, "days_ago": st["days_ago"], "stop_price": stop_anchor,
            "confirm_day": str(kl[confirm_i].get("day") or ""),
            "confirm_idx": confirm_i, "since_confirm": since}


def chen_watch(code, kl, zt_iso):
    """观察池：硬结构已走到「断板放量 + 未破位」，只差缩量/企稳。

    R100z222：前置判定改调 `_structure`（原先两个函数是逐行复制，§18）。
    """
    st = _structure(code, kl, zt_iso, 1)
    if not st:
        return None
    n, i1, CL = st["n"], st["i1"], st["CL"]
    lbc, r1, wash_low = st["lbc"], st["r1"], st["wash_low"]
    stop_anchor = st.get("zt_low") or wash_low        # 取不到 ATR 时的回退锚
    _stop_tag = "zt_low" if st.get("zt_low") else "wash_low"
    _atr_stop = _atr_stop_price(kl, n - 1)
    if _atr_stop:
        stop_anchor, _stop_tag = _atr_stop, "atr"
    if i1 == n - 1:
        stage, form = "待缩量", "%s %s→次%.1f倍量断板·待缩量" % (st["zt_md"], _lbc_txt(lbc), r1)
    else:
        m = _ma5(kl, n - 1)
        if m > 0 and CL(n - 1) < m * MA5_TOL:
            stage, form = "待企稳", "%s %s→次%.1f倍量断板→已缩量·待收复MA5" % (
                st["zt_md"], _lbc_txt(lbc), r1)
        else:
            # R100z223 修死区（与断板池 eval_stage 对称的同一处漏筛）：
            # 原实现在「已缩量 + 站上 MA5」时直接 return None —— 站上 MA5 但
            # 溢价不足 MA5_GAP_MIN 的票既不进确认池（chen_stage 要求 ≥3%），
            # 也不进观察池，直接掉出两池。实测 2026-10-27：大洋电机 002249
            # 10-26 收 7.00 / MA5 6.884 = +1.69%（差 1.31pp），两池全丢；
            # 10-27 涨停。这类票的正确状态是「已站稳、只差脱离幅度」，必须可见。
            gap = ((CL(n - 1) / m - 1) * 100) if m > 0 else -99.0
            if m > 0 and gap < MA5_GAP_MIN:
                # 负溢价（收盘在 MA5 之下但没破 MA5_TOL）也落这档，用带符号格式
                # 避免写出「+-0.1%」这种双符号（断板池同一处 2026-10-27 实测踩到）
                stage, form = "待脱离", (
                    "%s %s→次%.1f倍量断板→已缩量·站稳MA5（距MA5 %+.1f%%，需 +%.0f%%）"
                    % (st["zt_md"], _lbc_txt(lbc), r1, gap, MA5_GAP_MIN))
            else:
                return None
    return {"pool": "watch", "tier": None, "stage": stage, "form": form,
            "metrics": {"lbc": lbc, "volRatio": round(r1, 2),
                        "stopPrice": round(stop_anchor, 2) if stop_anchor > 0 else None,
                        "stopAnchor": _stop_tag},
            "days_ago": st["days_ago"], "stop_price": stop_anchor,
            "confirm_day": "", "confirm_idx": None, "since_confirm": None}


# ---------------------------------------------------------------- 交易参数
def trade_params(ref_close, stop_price):
    """买点/卖点/止损/仓位 —— 全部由冻结口径推出，不含任何主观调速。

    ref_close：确认日收盘价（买价基准用它的次日开盘，这里先给参考值）。
    止损：T 日最低价（原为洗盘段最低价，实测洗盘段更窄、更容易被插针打掉）；缺失时用 -3% 兜底（不编更宽的数）。
    仓位：RISK_BUDGET / 止损距离，上限 30%（三条线不可能全仓一只）。

    R100z222（审核意见 §8）：`stopFar` / `riskBreach` 两个标记位。
    实测池里出现过止损距 26.4% 的票。持有窗口从 2 日拉到 10 日之后，这条标记的
    **含义变了**：原来 2 天窗口里跌 26% 几乎不可能，标记等于「裸持到日收盘平」；
    现在 10 天窗口里 10%+ 的止损距离是**正常可达**的，所以它不再是「止损形同虚设」，
    而是「止损很远、仓位已被压到下限，单笔风险仍然偏大」——文案按新含义重写，
    不留一句被参数改动架空的话。**不剔除**（那会改选股，属于策略决策），只在卡上标出来：
      · stopFar     = 止损距离 > STOP_FAR_PCT（10%），标记「止损偏远、仓位已压到底」
      · riskBreach  = 5% 的仓位下限把 1.5% 的风险预算顶破了（dist > 30% 时才可能）
    """
    buy = float(ref_close or 0)
    stop = float(stop_price or 0)
    if buy <= 0:
        return {}
    if stop <= 0 or stop >= buy:
        stop = round(buy * (1 + STOP_PCT_FALLBACK / 100), 2)
    # 最小止损距离 2%：A 股日线正常波动就有 2–3%，止损位若离买价不到 2%
    # （洗盘最后一天的低点常常贴着收盘），任何噪音都会把仓位打掉——那不是策略失败，
    # 是止损设在噪音里。收紧到 2% 后仓位自然降到 ≤75%/上限 30%，风险预算仍守 1.5%。
    if (buy - stop) / buy * 100 < 2.0:
        stop = round(buy * 0.98, 2)
    # R100z365：**不收口止损**。R 只用来决定「做不做 / 做多重」。
    raw_dist = dist = (buy - stop) / buy * 100
    pos = min(30, max(POS_FLOOR, round(RISK_BUDGET / dist * 100))) if dist > 0.2 else POS_FLOOR
    risk = round(pos * dist / 100, 2)
    # 只有「5% 的仓位下限」真的把预算顶破才算 breach：dist=26% 时 5.77→6 只是取整（1.56%），
    # 不值得报警；dist≥35% 才会变成 1.75% 以上，那才是预算失效。
    breach = risk > RISK_BUDGET * 1.15
    note = "单笔最大亏总仓 %.1f%%：仓位 %d%% × 止损 %.1f%%" % (
        RISK_BUDGET, pos, dist)
    if breach:
        note += "｜⚠️ 止损 %.1f%% 过宽，%d%% 的仓位下限已顶破预算（实际单笔亏 %.2f%%）" % (
            dist, pos, risk)
    if dist > ENTRY_R_WATCH:
        gate = "不追"
        note += "｜R %.1f%% > %.0f%%，形态位太远，本波不做（仓位已被动缩到 %d%%）" % (
            dist, ENTRY_R_WATCH, pos)
    elif dist > ENTRY_R_MAX:
        gate = "等回踩"
        note += "｜R %.1f%% 超预算：回到 %.2f 以内再进（仓位按 R 反向缩到 %d%%）" % (
            dist, round(stop * 1.05, 2), pos)
    else:
        gate = "可做"
        note += "｜R %.1f%% 在预算内，可按计划进场" % dist
    return {
        "refClose": round(buy, 2),
        "buyRule": "确认日次日开盘买入（等洗盘缩量走完再进，不追涨）",
        "targetPct": TARGET_PCT,
        "targetPrice": round(buy * (1 + TARGET_PCT / 100), 2),
        "stopPrice": round(stop, 2),
        "stopPct": round(dist, 2),
        "holdDays": HOLD_DAYS,
        "posPct": pos,
        "riskPct": risk,
        "entryGate": gate,
        "pullbackPx": round(stop * 1.05, 2),
        "stopFar": raw_dist > STOP_FAR_PCT,   # 保留：表示「形态位本身很远」，与是否收口无关
        "riskBreach": breach,
        "riskNote": note,
    }


# ---------------------------------------------------------------- 候选收集
def collect_candidates(dates, limit):
    """收集候选：code -> {name, hybk, zt:[YYYY-MM-DD...]}。返回 (cand, failed_dates)。"""
    cand, failed = {}, []
    for d in dates:
        pool = CD.fetch_zt_pool(d)
        if pool is None:
            failed.append(d)
            print("[warn] 涨停池 %s 拉取失败（限频/网络），该日候选缺失" % d, file=sys.stderr)
            continue
        for p in pool or []:
            code = str(p.get("c") or "")
            if not re.fullmatch(r"\d{6}", code):
                continue
            rec = cand.setdefault(code, {"name": p.get("n") or code,
                                         "hybk": p.get("hybk") or "", "zt": []})
            if d not in rec["zt"]:
                rec["zt"].append(d)
        time.sleep(0.4)
    return cand, failed


MAIN_WORDS = ("算力", "CPO", "共封装", "PCB", "机器人", "减速器", "存储", "封装",
              "商业航天", "短剧", "AI", "光伏", "固态", "数据中心", "光模块")
_MAINLINE = {}          # code -> bool，由 main() 从 data.js 的 stockConcepts 灌入


def load_mainline(D):
    """把「是否主题材」算成一张表，供 strict/loose 分档。
    2026-11-26 重定义：11 只成功样本 11/11 在主线，题材不该只是页面标签，应当影响分档。"""
    _MAINLINE.clear()
    items = ((D or {}).get("stockConcepts") or {}).get("items") or {}
    for c, v in items.items():
        names = [str(x.get("n") or "") for x in (v.get("concepts") or [])]
        _MAINLINE[str(c)] = any(any(w in n for w in MAIN_WORDS) for n in names)


def eval_candidate(code, rec, kl):
    """对候选的每个涨停日做判定，确认池优先于观察池。

    不带漏斗计数器（用户要求删漏斗）：每个涨停日都按同一口径判，
    取「最好的那个涨停日」作为该票的阶段——连板票在窗口内可能有多个涨停日，
    它究竟从哪一波起算，取决于哪个涨停日走到了最后一步。
    """
    best = None
    for d in sorted(rec["zt"], reverse=True):
        iso = "%s-%s-%s" % (d[:4], d[4:6], d[6:])
        st = None
        try:
            st = chen_stage(code, kl, iso)
        except Exception:
            st = None
        if not st:
            try:
                st = chen_watch(code, kl, iso)
            except Exception:
                st = None
        if not st:
            continue
        if best is None or (st["pool"] == "confirmed" and best["stage_info"]["pool"] != "confirmed"):
            best = {"code": code, "name": rec["name"], "hybk": rec["hybk"],
                    "ztDate": iso, "stage_info": st, "kl": kl}
    return best


# ---------------------------------------------------------------- 留痕与结算
def load_ledger():
    if not os.path.exists(LEDGER):
        return {"entries": [], "updatedAt": ""}
    try:
        d = json.load(open(LEDGER, encoding="utf-8"))
        if not isinstance(d, dict):
            raise ValueError("ledger 不是 dict")
        d.setdefault("entries", [])
        # R100z221：原先这里每次强制写 d["version"]=RULE_VERSION（旧写法只 setdefault，
        # 文件已存在就永远停在旧版，台账头顶与条目会对不上）。现在只有一个口径、没有版本号，
        # 这个字段连同条目级的 ruleVersion 一起删除；读到旧台账时顺手清掉，避免僵尸字段
        # 又被人当成分组维度（无读者字段＝僵尸字段，24.45 的教训）。
        d.pop("version", None)
        # R100z222（审核意见 §1）：旧条目只有 entryDate，读进来时就地补齐两个新字段——
        # confirmDate 沿用原 entryDate（不改变已结算样本的买价，历史结果可复现），
        # firstSeenDate 同样沿用。这样下游只读新字段，不必到处写 `or entryDate`。
        for x in d.get("entries") or []:
            if not isinstance(x, dict):
                continue
            if not x.get("confirmDate"):
                x["confirmDate"] = x.get("entryDate") or ""
            if not x.get("firstSeenDate"):
                x["firstSeenDate"] = x.get("entryDate") or x.get("confirmDate") or ""
            # R100z233b：旧条目（记在 2026-10-26 换口径之前）没有 tgtPct/holdDays/ruleFrom。
            # 按「开仓时在用的参数」补齐 = 旧值，并把 ruleFrom 标成换版前那天——
            # 这样它们既不会被新参数重新结算，也不会混进新口径的胜率表。
            if not x.get("tgtPct") or not x.get("holdDays"):
                x.setdefault("tgtPct", TARGET_PCT_PREV)
                x.setdefault("holdDays", HOLD_DAYS_PREV)
            if not x.get("ruleFrom"):
                x["ruleFrom"] = "legacy"
        return d
    except Exception as e:
        print("[warn] 留痕台账读取失败（%s），按空台账继续" % e, file=sys.stderr)
        return {"entries": [], "updatedAt": ""}


def buy_of(e, kl):
    """确认日 → 买入日 / 买价（`settle_one` 与 `open_rows` 共用，**别各写一遍**）。

    R100z222（审核意见 §1）：结算基准是 confirmDate（数据日）——买入永远是它的
    **下一根开盘**，语义与「看到信号之后才买」一致；entryDate 只作旧台账的兼容回退。
    R100z219：原实现按 entryDate 精确 index()，脚本在周日 23:5x 跑时 entryDate 落在
    非交易日 → ValueError → 该条永不出结果且**不报错**（胜率表永远 0 样本，看着像没到期）。
    现在改成「≤ 确认日的最后一根 K 线」：确认日恰是交易日时与 index() 完全一致，
    落在周末/节假日时就近回落到上一个交易日，买价仍是它之后那根的开盘——
    这才是实盘能成交的时点（周五收盘确认、周一开盘买）。

    返回 None 的两种情况都必须当成「还不能算收益」而不是「亏了」：
      · 确认日早于全部 K 线（拿不到历史）→ idx < 0；
      · 下一根还没出现（今天刚确认、明天才开盘）→ idx+1 越界。
    """
    days = [str(k.get("day")) for k in kl]
    key = str(e.get("confirmDate") or e.get("entryDate") or "")
    if not key:
        return None
    idx = -1
    for i, d in enumerate(days):
        if d <= key:
            idx = i
    if idx < 0:
        return None
    if idx + 1 > len(kl) - 1:
        return None
    buy = float(kl[idx + 1].get("open") or 0)
    if buy <= 0:
        return None
    return {"idx": idx, "days": days, "buyDay": days[idx + 1], "buy": buy,
            "lastIdx": len(kl) - 1}


def settle_one(e, kl):
    """统一结算口径（两个池、两套指标共用，不然胜率不可比）。

    买价 = 确认日**次一交易日开盘**（唯一可成交的时点；用确认日收盘价属偷看未来）。
    窗口 = 买入日起 `holdDays` 个交易日（**取条目自带的参数**，缺省才用当前常量）。
    ⚠️ 最早卖点 = **买入日的下一个交易日**（R100z299）：原循环从 `idx+1`（买入当天）开始判止盈，
    等于「早盘买入、当天盘中冲高卖出」——A 股 T+1 交割下这笔卖单不存在。实测 2026-11-03
    就是这么把陈学长放宽池算成 14 笔 92.9%、均 +4.25%（几乎全是「当天摸到 +5%」）。
      · 止盈：**盘中最高** ≥ +tgtPct% → 赢（可挂单，按 +tgtPct% 计）；可卖日涨停封板按涨停价、
        炸板且收盘盈利不足止盈线按止盈线计
      · 止损：**收盘**跌破止损价 → 亏（按当日收盘价计）
      · 买入日开盘即涨停（开盘价不可成交）→ notExecuted，不进胜负分母
      · ⚠️ 买入日**封板**不是卖点：T+1 不可卖，继续持有到 idx+2 起再判（2026-12-17b 修正）
        ⚠️ 为什么止损看收盘、止盈看盘中：这是实盘可执行的不对称——
        止盈能挂单，止损只有收盘才确认破位（两个池的形态判定也都是收盘口径，
        盘中最低价破位就出局等于用噪音选股，会把两边胜率一起压低）。
      · 同一日先判止损（保守）
      · 都没触 → 窗口末收盘平（expired，按实际收益计）
      · 开盘价已 ≤ 止损 → **不进场**（notExecuted，不计入胜负）

    R100z222（审核意见 §9）：实测 2,479 个事件里 226 笔（9.1%）开盘价已在止损位之下。
    真实操作里「跌破止损位不接」是纪律，不是可选项；原来这些被记成正常交易，
    等于把「你根本不会下的单」也算进胜率。改成 notExecuted 并单独计数（skip），
    分母里不含它们——它们既不是赢也不是亏，是没做。

    R100z233b：止盈线/持有窗口改为**读条目自带字段** `tgtPct` / `holdDays`。
    理由：参数一改，所有「已开仓未结算」的样本会被新参数重新解释，历史胜率在换版当天
    被静默改写。冻结在条目上才是可复现的（止损价 stopPrice 本来就是这么做的）。
    """
    # 2026-12-31 用户：止盈不再固定 7%——反包成功（收盘涨幅≥5%，或涨停）当日在涨停价
    # （封板/触板）或日内最高价（未涨停）止盈；旧条目 tgtPct 字段只作史料，不再决定卖点。
    hold_days = int(e.get("holdDays") or HOLD_DAYS)
    _b = buy_of(e, kl)          # 确认日→买入日/买价（与 open_rows 同一份实现）
    if not _b:
        return None
    days, idx, buy = _b["days"], _b["idx"], _b["buy"]
    stop = float(e.get("stopPrice") or 0)
    if stop > 0 and buy <= stop:
        # §9：开盘就在止损位之下 → 纪律上不进场。记为 notExecuted，不进胜负分母。
        return {"status": "settled", "result": "notExecuted", "exitDay": days[idx + 1],
                "buyDay": days[idx + 1],
                "exitPrice": round(buy, 2), "buyPrice": round(buy, 2), "retPct": 0.0,
                "note": "开盘价 %.2f 已跌破止损位 %.2f，按纪律不进场" % (buy, stop)}
    # 涨停幅度用**精确值**（主板 10 / 创业科创 20 / ST 5）。不能用 CD.limit_ratio：
    # 那是「判定阈值」(9.8/19.8)，拿它乘出来的价不是涨停价（40.72×1.098=44.71 ≠ 44.79）。
    _c0 = str(e.get("code") or "")
    _nm0 = str(e.get("name") or "")
    _lim_ratio = 20.0 if _c0.startswith(("30", "68")) else (5.0 if "ST" in _nm0.upper() else 10.0)

    def _lim_of(j):
        """第 j 天的涨停价（由前收算）。"""
        if j < 1:
            return 0.0
        pc = float(kl[j - 1].get("close") or 0)
        return round(pc * (1 + _lim_ratio / 100.0), 2) if pc > 0 else 0.0

    # 2026-12-17b（T+1 修正）：买入日开盘即涨停 → 这个开盘价**不可成交**（竞价涨停/一字板买不到），
    # 按纪律记 notExecuted（不进胜负分母），不能虚构一笔「按涨停价买入」的成交。
    _lim1 = _lim_of(idx + 1)
    if _lim1 > 0 and buy >= _lim1 - 0.006:
        return {"status": "settled", "result": "notExecuted", "skipReason": "limitOpen",
                "exitDay": days[idx + 1],
                "buyDay": days[idx + 1], "exitPrice": round(buy, 2), "buyPrice": round(buy, 2),
                "retPct": 0.0,
                "note": "买入日开盘即涨停（%.2f），开盘价不可成交 → 按纪律不进场" % buy}
    # 2026-12-17 用户：「如果当天涨停不炸板那就按涨停算，如果炸板且炸板后盈利低于 7% 按 7% 算」。
    # ⚠️ 只适用于**可卖日**（idx+2 起，T+1 交割）。买入日（idx+1）封板不能当天卖：
    #   早先这里把买入日封板直接按涨停价结算（exitDay==buyDay），等于 T+0 卖出 + 白送一个涨停，
    #   46 笔虚增 +358 个点、把整张表从负均值抬成正均值。现在买入日封板只表示继续持有，
    #   真正卖出从下一个交易日起按下面循环的同一套规则判。
    # R100z299：买入日 = idx+1，最早能卖的是 idx+2（T+1 交割）。原从 idx+1 起判，
    # 「当天开盘买、当天盘中触 +5% 卖」是卖不出去的；止损同理——买入当天收盘破位也只能次日再走。
    # 窗口同步后移一天，保证「持 holdDays 个交易日」的语义不变（原先实际只持了 holdDays-1 天）。
    last = min(idx + 1 + hold_days, len(kl) - 1)
    for j in range(idx + 2, last + 1):
        hi = float(kl[j].get("high") or 0)
        cl = float(kl[j].get("close") or 0)
        pc = float(kl[j - 1].get("close") or 0) if j >= 1 else 0.0
        hit_stop = stop > 0 and cl <= stop
        if hit_stop:
            return {"status": "settled", "result": "loss", "exitDay": days[j],
                    "buyDay": days[idx + 1],
                    "exitPrice": round(cl, 2), "buyPrice": round(buy, 2),
                    "retPct": round((cl - buy) / buy * 100, 2),
                    "note": "收盘跌破止损位 %.2f（收盘确认，不盘中扫损）" % stop}
        _limj = _lim_of(j)
        _sealed = _limj > 0 and cl >= _limj - 0.006 and hi >= _limj - 0.006
        _chg = ((cl / pc - 1) * 100) if pc > 0 else 0.0
        # 2026-12-31 用户规则：
        #   反包成功 = 当日涨幅（收盘）≥ TARGET_PCT（5%），或涨停封板；
        #   涨停 → 止盈价＝涨停价；反包成功但没涨停 → 止盈价＝当日最高价。
        _ok_rebound = _sealed or _chg >= TARGET_PCT
        if _ok_rebound:
            px = _limj if _sealed else (hi if hi > 0 else cl)
            _rs = (px - buy) / buy * 100
            return {"status": "settled", "result": ("win" if _rs > 0 else "loss"), "exitDay": days[j],
                    "buyDay": days[idx + 1], "exitPrice": round(px, 2), "buyPrice": round(buy, 2),
                    "retPct": round(_rs, 2),
                    "note": ("涨停封板 → 按涨停价 %.2f 止盈" % px) if _sealed else
                            ("反包成功（当日 +%.1f%% ≥ %.0f%%）→ 按日内最高价 %.2f 止盈"
                             % (_chg, TARGET_PCT, px))}
    if len(kl) - 1 >= idx + 1 + hold_days:
        c = float(kl[idx + 1 + hold_days].get("close") or 0)
        return {"status": "settled", "result": "expired", "exitDay": days[idx + 1 + hold_days],
                "buyDay": days[idx + 1],
                "exitPrice": round(c, 2), "buyPrice": round(buy, 2),
                "retPct": round((c - buy) / buy * 100, 2),
                "note": "持仓 %d 日未触目标也未破止损，收盘平" % hold_days}
    return None


def pool_stats(entries):
    """胜率统计。`n = win + loss + expired`，`skip` 是「开盘破止损没进场」的条数。

    R100z222（审核意见 §11）：notExecuted 单列 `skip`，**不进 n**——它们不是输赢，
    是没做。混进分母会把胜率稀释成「包含你根本不会下的单」的数。

    R100z233b：只统计 `ruleFrom == RULE_FROZEN_AT`（当前口径）的样本，换口径前的样本
    单独计数进 `legacyN`。否则每改一次参数，历史胜率表就在页面上自己改写一次——
    这不是「统计」，是给记分牌重新判分。
    """
    allin = list(entries or [])
    legacy = [e for e in allin if (e.get("ruleFrom") or "legacy") != RULE_FROZEN_AT]
    entries = [e for e in allin if (e.get("ruleFrom") or "legacy") == RULE_FROZEN_AT]
    settled = [e for e in entries if (e.get("result") or {}).get("status") == "settled"]
    skip = sum(1 for e in settled if (e["result"] or {}).get("result") == "notExecuted")
    # §7：止损位取不到（stopPrice ≤ 0）的条目**不进同一张表**——没有止损时只有止盈和到期，
    # 亏的那一档被系统性抹掉，胜率天然偏高；而缺止损的恰恰多是对照组。
    nostop = sum(1 for e in settled
                 if (e["result"] or {}).get("result") != "notExecuted"
                 and not float(e.get("stopPrice") or 0))
    done = [e for e in settled
            if (e["result"] or {}).get("result") != "notExecuted"
            and float(e.get("stopPrice") or 0)]
    if not done:
        return {"n": 0, "win": 0, "loss": 0, "expired": 0, "skip": skip,
                "noStop": nostop, "legacyN": len(legacy), "winRate": None,
                "avgRet": None, "avgRetNet": None, "avgWin": None, "avgLoss": None,
                "odds": None, "profitFactor": None}
    rets = [float((e["result"] or {}).get("retPct") or 0) for e in done]
    win = sum(1 for e in done if (e["result"] or {}).get("result") == "win")
    loss = sum(1 for e in done if (e["result"] or {}).get("result") == "loss")
    exp = len(done) - win - loss
    wl = [r for r in rets if r > 0]
    ll = [r for r in rets if r <= 0]
    avg_win = round(sum(wl) / len(wl), 2) if wl else None
    avg_loss = round(sum(ll) / len(ll), 2) if ll else None
    odds = round(abs(avg_win / avg_loss), 2) if (avg_win and avg_loss) else None
    gross_win = sum(r for r in rets if r > 0)
    gross_loss = abs(sum(r for r in rets if r < 0))
    return {
        "n": len(done), "win": win, "loss": loss, "expired": exp, "skip": skip,
        "noStop": nostop, "legacyN": len(legacy),
        "winRate": round(win / len(done) * 100, 1),
        "avgRet": round(sum(rets) / len(rets), 2),
        "avgRetNet": round(sum(rets) / len(rets) - TRADE_COST_PCT, 2),
        "avgWin": avg_win,
        "avgLoss": avg_loss,
        "odds": odds,
        "profitFactor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
    }


def settle_ledger(ledger, kl_cache):
    """结算所有 open 条目。kl_cache: code -> kline（并发预先抓好）。"""
    n_settled = 0
    for e in ledger.get("entries") or []:
        if (e.get("result") or {}).get("status") == "settled":
            continue
        kl = kl_cache.get(str(e.get("code")))
        if not kl:
            continue
        r = settle_one(e, kl)
        if r:
            e["result"] = r
            n_settled += 1
    return n_settled


def _anchor_tag(e):
    """台账条目的止损锚标记：zt_low / wash_low / legacy-unk。

    R100z351：这个字段以前没有任何代码写，G65 每天 FAIL 一次也没人追。
    现在在写入侧一次写清；判据是"metrics 的原始锚价 ≈ 最终 stopPrice"，
    被 trade_params 的最小 2% 距离改动过的如实标 legacy-unk。
    """
    m = e.get("metrics") or {}
    a = str(m.get("stopAnchor") or "")
    raw = m.get("stopPrice")
    final = ((e.get("trade") or {}).get("stopPrice")
             or raw or e.get("stopPrice"))
    try:
        if a and raw is not None and final is not None and abs(float(final) - float(raw)) < 0.011:
            return a
    except (TypeError, ValueError):
        pass
    return "legacy-unk"


def record_entries(ledger, pool_key, entries, today, tier=None, cross=None, pre_map=None):
    """把当日池内标的写入台账。同一 (pool, code, confirmDate) 只记一次。

    R100z222（审核意见 §1/§10）：字段拆成语义明确的两个日期 ——
      · `confirmDate`  结算基准（= 数据日；买入永远是它的下一根开盘）
      · `firstSeenDate` 页面展示用（这只票第一次出现在池子里的那天）
    原来只有一个 `entryDate`，同时承担「入池日」和「确认日」两个含义，
    结果结算买在了确认信号出现**之前**那根 K 线的开盘（实测把胜率虚高约 12 个点）。
    `entryDate` 保留 = confirmDate，只为兼容历史台账与还没更新的前端。
    """
    have = {(x.get("pool"), str(x.get("code")), x.get("confirmDate") or x.get("entryDate"))
            for x in ledger.get("entries") or []}
    # R100z222：原注释写「已在池但结果未结算的旧条目，把 stopPrice 更新为最新」，
    # 但下面只有 continue、没有任何更新动作（审核意见 §10）。实际行为是**止损价在
    # 入池日冻结**——这是对的（回测必须可复现），所以把注释改成事实，别再让人以为它会动。
    live = {str(x.get("code")) for x in ledger.get("entries") or []
            if (x.get("result") or {}).get("status") != "settled"}
    added = 0
    for e in entries:
        code = str(e.get("code") or "")
        if not code:
            continue
        cd = e.get("confirmDate") or today
        if (pool_key, code, cd) in have:
            continue
        if code in live:
            continue          # 该票已有一条未结算记录，不重复记（同一波形态只算一次）
        ledger["entries"].append({
            "pool": pool_key, "tier": tier, "code": code,
            # R100z221：条目级 ruleVersion 已删——只有一套口径，这个字段恒为同一个值，
            # 却会诱使后人按它分组做「新旧对比」（样本各只剩几条，比出来的差异全是噪音）。
            "name": e.get("name") or "",
            "confirmDate": cd,
            "firstSeenDate": e.get("firstSeenDate") or cd,
            "entryDate": cd,
            # §19.1：记账当时的两池交集标签（both / chen / db）——事后按今天的池子反推
            # 会把历史样本标错，标签必须一次定死。批次内有混合时由条目自带的 `_cross` 覆盖。
            "cross": e.get("_cross") or cross,
            # R100z311（2026-11-08）：冻结当时的**反包条件三因子分**。
            # 为什么必须存：2026-11-08 拿历史 data.js 回测三因子时发现，人气分在历史样本里
            # 恒为常数（断板票都不在连板梯队），四种权重扫出来的分档结果**完全一样**——
            # 等于这一项永远无法验证。要验证，只能在记账当天把分数写进台账。
            # 现在不写，三个月后还是同一句「人气未经验证」。
            # 取不到留空 dict（不是 None，避免下游 .get 报错）。
            "preSnapshot": dict(pre_map.get(code) or {}) if pre_map else {},
            "ztDate": e.get("ztDate") or "",
            # 止损价必须与页面展示的、能成交的那个一致（trade.stopPrice 含 2% 最小距离），
            # 否则会出现「页面写 30、回测按 31 结算」的静默口径分叉。
            "stopPrice": (e.get("trade") or {}).get("stopPrice")
                         or (e.get("metrics") or {}).get("stopPrice") or e.get("stopPrice"),
            # R100z351：锚标记必须与 stopPrice 一起冻在条目上，否则 G65 每天都有一条看不出来源的 FAIL。
            # 判据：metrics 里的原始锚价与最终写进台账的 stopPrice 一致 → 就是那个锚；
            # 不一致说明被 trade_params 的最小 2% 距离调过，如实标 legacy-unk（审计会跳过而不是误报）。
            "stopAnchor": _anchor_tag(e),
            # R100z352：把**记账当天**的涨停日最低价一起冻结。
            # 顶层 stkKlines 是 qfq、每天重算，补进新 K 线/遇到除权分红，历史价会整体平移
            # （2026-11-11 实测歌尔 0.72%、大洋电机 1.39%）。拿今天的复权价去比"当时冻结的
            # stopPrice"必然对不上，而那个差异不是口径错。存一份当时的 low 才可复现。
            "ztLow": ((e.get("metrics") or {}).get("stopPrice")
                      or e.get("stopPrice")),
            # R100z233b：止盈线、持有窗口、口径起始日一起冻结在条目上。
            # 只冻结 stopPrice 是不够的——2026-10-26 改口径时，9 条 10-25 开仓的样本
            # 就是被新的 +5%/10 日重新结算成了 win(5.0)，胜率表在换版当天自己变好看。
            # 冻结之后 pool_stats 只统计 ruleFrom == 当前口径 的样本，旧样本单列 legacyN。
            "ruleFrom": RULE_FROZEN_AT,
            "tgtPct": TARGET_PCT,
            "holdDays": HOLD_DAYS,
            "result": None,
        })
        added += 1
    return added


# ---------------------------------------------------------------- 元信息装配
def _attach_flow(entries):
    """陈学长四池也标资金性质（派发 / 无承接阴跌），与断板同一套判据。"""
    try:
        from check_duanban import flow_tag
    except Exception:                                            # noqa: BLE001
        return
    for e in entries:
        if not isinstance(e, dict):
            continue
        kl = e.get("kline") or []
        # 卡片里的 kline 是 [day,o,c,h,l,v] 数组；flow_tag 要 dict —— 这里转换
        bars = [{"day": r[0], "open": r[1], "close": r[2], "high": r[3],
                 "low": r[4], "volume": r[5]} for r in kl if isinstance(r, (list, tuple))]
        if bars:
            e["flow"] = flow_tag(bars, e.get("ztDate") or "")


def _attach_minute(entries):
    """给陈学长三池挂分时摘要（2026-11-28 用户：陈学长和断板 K 线形态差不多，
    严格/放宽/观察/成功池也要一样看分时量——承接、红柱爆量、尾盘红绿）。

    与断板同一口径、同一份数据（intraday_minute.json），只做摘要不做判定：
    判定仍由 check_duanban.minute_tag 负责，这里只保证陈学长池**看得到**。
    """
    import os, json as _j
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "intraday_minute.json")
    try:
        st = (_j.load(open(p, encoding="utf-8")).get("stocks") or {})
    except Exception:                                            # noqa: BLE001
        return
    for e in entries:
        if not isinstance(e, dict):
            continue
        m0 = st.get(str(e.get("code") or ""))
        if not m0:
            e["minuteTag"] = "无分时"
            continue
        m = (m0.get("prev") or m0) if m0.get("limitUp") else m0   # 今天涨停才回看昨天
        hold = m.get("hold")
        red = sum(1 for b in (m.get("bursts") or []) if b.get("dir") == "红")
        tail = m.get("tailRedPct")
        parts = ["承接" + ("✓" if hold is True else ("✗" if hold is False else "·")),
                 "红爆%d" % red]
        if tail is not None:
            parts.append("尾红%d%%" % int(tail))
        e["minuteTag"] = " ".join(parts)
        e["minute"] = {"hold": hold, "redBurst": red, "tailRedPct": tail,
                       "abovePct": m.get("abovePct")}


def build_entries(hits, D, tier_filter=None):
    """把命中记录装配成前端要的卡片结构（含 K 线/板块/情绪/交易参数）。

    R100z222（审核意见 §17）：**调用方只调一次**。原先 main() 里对 strict / loose / watch
    各调一遍，而这里每次都会跑 fetch_ths_board_map / fetch_board_map / _stock_clist_agg /
    fetch_notices_batch / tag_entries + 每只票一次 fetch_ths_board_pct_on —— 同一天的同三份
    数据被拉三遍，公告拉三遍，打标跑三遍。16 只票时看不出来，断板池那种 50+ 只的规模
    就会顶到 300s 预算。现在一次装配全部命中，调用方按 tier / pool 切三份。
    `tier_filter` 保留只为兼容外部调用，正常路径不传。
    """
    ths_map = CD.fetch_ths_board_map()
    ths_names = set(ths_map.keys())
    board_map = CD.fetch_board_map()
    ind_agg = CD._stock_clist_agg()
    entries = []
    for p in hits:
        si = p["stage_info"]
        if tier_filter and si.get("tier") != tier_filter:
            continue
        kl = p["kl"][-60:]
        bars = []
        for b in kl:
            try:
                bars.append([str(b.get("day")),
                             round(float(b.get("open") or 0), 2),
                             round(float(b.get("close") or 0), 2),
                             round(float(b.get("high") or 0), 2),
                             round(float(b.get("low") or 0), 2),
                             int(float(b.get("volume") or 0))])
            except Exception:
                continue
        pct = 0.0
        if len(kl) >= 2 and float(kl[-2].get("close") or 0) > 0:
            pct = round((float(kl[-1].get("close") or 0) - float(kl[-2].get("close") or 0))
                        / float(kl[-2].get("close")) * 100, 2)
        ths_name = CD.match_ths_industry(p["hybk"], ths_names)
        # 截断护栏（与 check_duanban.build_module 同口径，R100z170 方向）
        if ths_name and p["hybk"] and ths_name.startswith(p["hybk"]) and ths_name != p["hybk"]:
            ths_name = None
        if ths_name:
            bpt = round(ths_map[ths_name]["pct"], 2)
            bk_code = ths_map[ths_name]["code"]
            bpz = CD.fetch_ths_board_pct_on(bk_code, p["ztDate"])
            sector = ths_name
        else:
            ind_name = CD._industry_of(p["hybk"], ind_agg)
            if ind_name:
                bpt = round(ind_agg[ind_name]["pct"], 2)
                bk_code, bpz = None, None
            else:
                bk_code, bpt = CD.resolve_board(p["hybk"], board_map)
                bpz = CD.fetch_board_pct_on(bk_code, p["ztDate"]) if bk_code else None
            sector = p["hybk"] or "其他"
        ref_close = float(kl[-1].get("close") or 0) if kl else 0.0
        tp = trade_params(ref_close, si.get("stop_price"))
        entries.append({
            "code": p["code"], "name": p["name"], "sector": sector,
            "ztDate": p["ztDate"], "stage": si["stage"], "form": si["form"],
            "tier": si.get("tier"), "metrics": si.get("metrics") or {},
            # R100z222：两个日期由判定层带回（观察池没有确认日，留空由 main 兜底）。
            # 页面「新入池」高亮读 firstSeenDate，台账结算读 confirmDate。
            "confirmDate": si.get("confirm_day") or "",
            "firstSeenDate": "",
            "pct": pct, "boardPctToday": bpt, "boardPctZt": bpz, "bkCode": bk_code,
            "probability": None, "probNote": "",
            "trade": tp, "kline": bars,
        })
    # 公告 + 情绪打标（复用断板模块的同一套，不改它的行为）
    try:
        notices = CD.fetch_notices_batch([e["code"] for e in entries])
        for e in entries:
            e["notices"] = notices.get(str(e["code"])) or []
    except Exception as ex:
        print("[warn] 公告抓取失败（不影响主流程）: %s" % ex, file=sys.stderr)
    try:
        entries = CD.tag_entries(entries, D)
    except Exception as ex:
        print("[warn] 情绪打标失败（不影响主流程）: %s" % ex, file=sys.stderr)
        for e in entries:
            e.setdefault("sentiment", "neutral")
            e.setdefault("bullRefs", [])
            e.setdefault("bearRefs", [])
            e.setdefault("story", "")
    for e in entries:
        e.pop("notices", None)   # 中间字段，不落 data.js
    _attach_minute(entries)
    _attach_flow(entries)
    return entries


POOL_ZH = {"chen_strict": "陈学长·严格池", "chen_loose": "陈学长·放宽池",
           "duanban": "断板反包·确认池"}


def pools_of(e):
    """这只票在**记账当时**被哪几个池选中 → 给页面看的池名列表（R100z339）。

    用户 2026-11-11 00:48：「进行明细和结算明细里面的标的如果是双池的就都写上」。
    起因是明细里双池的票只显示了一个池名（截图圈的是华升股份那类行），读者看不出
    「这只票两套口径都选中了」——而这正是他最关心的信息（两套都选中 vs 只有一套）。

    ⛔ 判据只能用条目上**冻结的** `cross`，不能按今天的 `chenPool.strict/loose` /
    `duanban.confirmed` 反推：`cross` 是记账当时打死的标签（见 record_entries 的注释），
    今天池子早就换血了，用今天反推会把三个月前的结算明细标成「双池」。

    `cross='both'` 只可能出现在陈学长侧：断板侧条目在构造时就写死了 `cross="db"`
    （见 main 里 record_entries(..., cross="db")），所以「另一个池」就是断板反包确认池。
    真出现断板侧 both 的写法（理论不可达），按条目 tier 退化成陈学长严格/放宽。

    第一个元素永远是**这条记录自己的池**——明细里那行账就是按它记的。
    """
    pool = str(e.get("pool") or "")
    names = [POOL_ZH.get(pool, pool or "—")]
    if str(e.get("cross") or "") == "both":
        if pool == "duanban":
            other = POOL_ZH["chen_strict" if str(e.get("tier") or "") == "strict" else "chen_loose"]
        else:
            other = POOL_ZH["duanban"]
        if other not in names:
            names.append(other)
    return names


def _next_trade_day(day):
    """确认日之后的下一个交易日。

    为什么需要它：`settle_one` 从 2026-11-04 起才在 result 里写 `buyDay`（那才是 K 线里
    真实的买点，停牌复牌的票会隔好几天）。旧条目没有这个字段，明细要显示「买入日期」，
    只能按「确认日的下一个交易日」回退。
    ⚠️ 回退值**只用于显示**，不参与任何收益计算——收益用 result.buyPrice / exitPrice，
    那是结算当时从 K 线取的价，两者不会因此不一致（除非停牌，此时日期偏早、价格仍真）。
    """
    import datetime as _dt
    cur = _dt.datetime.strptime(str(day)[:10], "%Y-%m-%d").date()
    for _ in range(15):
        cur += _dt.timedelta(days=1)
        if is_trade_day(cur):
            return cur.strftime("%Y-%m-%d")
    return cur.strftime("%Y-%m-%d")


def _skip_row(e, r, kl_cache):
    """按纪律没进场的那笔：把「差多少破的止损」和「要是照买会怎样」一起留痕（R100z355）。

    用户 2026-11-17 19:14 问「台账部分是不是要更新的更完善」：这 6 条原来只有一个计数
    （`settleMeta.skip`），页面上只写「另有 N 条按纪律没进场」。可读者真正想知道的是
    「差几分钱没进场、后来涨没涨」——**后者才是纪律有没有帮上忙的唯一证据**
    （11-11 我手工算过：19 笔没进场里 12 笔后来涨超 5%，但那个结论页面查不到）。

    口径：买价取进场日**开盘价**（纪律价就是它被跌破才不进场），事后收益 =
    进场日之后第 N 个交易日收盘 ÷ 开盘价 − 1；K 线不够就只给已有的那几根，并标 N。
    """
    code = str(e.get("code") or "")
    buy_day = str(r.get("buyDay") or "")[:10]
    open_px = r.get("buyPrice")
    stop_px = e.get("stopPrice")
    out = {"code": code, "name": str(e.get("name") or ""),
           "poolZh": POOL_ZH.get(str(e.get("pool") or ""), str(e.get("pool") or "") or "—"),
           "buyDay": buy_day, "openPx": open_px, "stopPx": stop_px,
           "legacy": (e.get("ruleFrom") or "legacy") != RULE_FROZEN_AT,
           "skipReason": str(r.get("skipReason") or ("stop" if stop_px and open_px else "")),
           "gapPct": None, "afterPct": None, "afterDay": "", "afterN": 0,
           "note": str(r.get("note") or "")}
    try:
        if open_px and stop_px and out["skipReason"] != "limitOpen":
            out["gapPct"] = round((float(open_px) / float(stop_px) - 1) * 100, 2)
    except (TypeError, ValueError) as exc:
        print("[warn] skip_row gapPct %s: %s" % (code, exc), file=sys.stderr)
    kl = (kl_cache or {}).get(code) or []
    idx = next((i for i, b in enumerate(kl)
                if str((b or {}).get("day") or "")[:10] == buy_day), -1)
    if idx >= 0 and open_px:
        j = min(idx + 5, len(kl) - 1)
        if j > idx:
            try:
                out["afterPct"] = round((float(kl[j]["close"]) / float(open_px) - 1) * 100, 2)
                out["afterDay"] = str(kl[j].get("day") or "")[:10]
                out["afterN"] = j - idx
            except (TypeError, ValueError, KeyError):
                pass
    return out


def settle_rows(ledger, today=None, keep_days=None, kl_cache=None):
    """结算明细（复盘台账弹窗）：逐笔带买卖两端的日期与价格。

    与 pool_stats 的分工：那边回答「这套口径准不准」（全量样本、按池聚合、不设窗口），
    这边回答「最近到底成交了哪几笔」（逐笔、有保留窗口）。
    ⛔ 两个不能合并：明细一旦设窗口，用它算胜率就等于「按最近 30 个交易日重新判分」。

    保留窗口 = 卖出后 `SETTLE_KEEP_DAYS` 个交易日（用户 2026-11-04 指定 30）。
    超出窗口的只从**这个列表**里消失，台账一条不删；`cleared` 记着消失了多少条，
    这样「已结算 28 条 / 明细只有 20 条」不会变成一个没人能解释的差。

    `notExecuted`（开盘就破止损、按纪律没进场）不进 `rows`——它没有成交、没有卖出价；
    条数进 `skip`（与 pool_stats 的 skip 同源），逐条明细进 `skipped`（R100z355：
    原来只有计数，读者看不到「差几分钱没进场、后来涨没涨」）。
    """
    rows, cleared, skip, legacy_n, skipped = [], 0, 0, 0, []
    keep = SETTLE_KEEP_DAYS if keep_days is None else int(keep_days)
    today = str(today or today_trade_date())[:10]
    for e in (ledger.get("entries") or []):
        r = e.get("result") or {}
        if r.get("status") != "settled":
            continue
        if r.get("result") == "notExecuted":
            skip += 1
            skipped.append(_skip_row(e, r, kl_cache))
            continue
        ed = str(r.get("exitDay") or "")[:10]
        if not ed:
            continue
        if keep and ed <= today and trading_days_between(ed, today) > keep:
            cleared += 1
            continue
        is_legacy = (e.get("ruleFrom") or "legacy") != RULE_FROZEN_AT
        if is_legacy:
            legacy_n += 1
        pool = str(e.get("pool") or "")
        rows.append({
            "code": str(e.get("code") or ""),
            "name": str(e.get("name") or ""),
            "pool": pool,
            "poolZh": POOL_ZH.get(pool, pool or "—"),
            "pools": pools_of(e),
            "cross": str(e.get("cross") or ""),
            "buyDay": str(r.get("buyDay") or _next_trade_day(
                e.get("confirmDate") or e.get("entryDate") or ed))[:10],
            "buyPx": r.get("buyPrice"),
            "exitDay": ed,
            "exitPx": r.get("exitPrice"),
            "retPct": r.get("retPct"),
            "result": r.get("result"),
            "legacy": is_legacy,
            "tgtPct": e.get("tgtPct"),
            "holdDays": e.get("holdDays"),
        })
    # 新的在上：读者最关心「昨天那笔怎么样了」，不是两个月前那笔
    rows.sort(key=lambda x: (x["exitDay"], x["code"]), reverse=True)
    skipped.sort(key=lambda x: (str(x.get("buyDay") or ""), str(x.get("code") or "")), reverse=True)
    return rows, {"keepDays": keep, "shown": len(rows), "cleared": cleared,
                  "skip": skip, "skipped": skipped,
                  "legacyShown": legacy_n, "today": today}


def open_rows(ledger, kl_cache=None, today=None):
    """进行明细（用户 2026-11-11 00:06 指定）：**还没结算、还在等收益**的标的逐条浮盈浮亏。

    用户原话：「增加一个进行明细，里面是未结算还在等待完成收益的标的，这类标的要么收益是负的
    要么是还未达到 5% 的，每日更新，如果完成收益了就挪进结算明细」。

    ⛔ 与 settle_rows 的分工（两张表不能合并）：
      · 结算明细 = **已卖出**的逐笔成交（买价/卖价/结果），是胜率表的原始样本；
      · 进行明细 = **还拿着**的，只有一个当前价和浮动盈亏。
    两份都从**同一份台账、同一套买价口径**算（`buy_of` + `settle_one` 的 tgtPct/holdDays 常量），
    所以「这条什么时候从进行明细消失、出现在结算明细」不需要搬数据——结算 `settle_one`
    一旦能给出结果，它自然就不在这里了。**任何一侧都不自己另算一套**。

    为什么不在这里筛「只列亏的 / 只列没到 5% 的」：
    用户描述的是**这两类的并集 = 全部未结算**（收益为正但没到止盈线，同样在等）。
    真按 <0 或 <5% 过滤，等于把「+5.0% 已经摸到、但收盘回落」这类最该看的票藏起来；
    而且过滤条件一改，条数就和上面「待结算 N 条」对不上，读者会以为漏了。

    降级必须显式（抓不到 ≠ 没有）：
      · `state='noKline'` 取不到 K 线 → 现价/盈亏留空，不给 0；
      · `state='preBuy'` 今天刚确认、明天才开盘买 → 买入日写下一交易日、价格留空。
    两种情况都照常列出来（读者要知道「这条还在队列里」），只是数字空着。
    """
    kl_cache = kl_cache or {}
    today = str(today or today_trade_date())[:10]
    rows, no_kl, pre_buy = [], 0, 0
    for e in (ledger.get("entries") or []):
        if (e.get("result") or {}).get("status") == "settled":
            continue
        code = str(e.get("code") or "")
        if not code:
            continue
        pool = str(e.get("pool") or "")
        tgt_pct = float(e.get("tgtPct") or TARGET_PCT)
        hold_days = int(e.get("holdDays") or HOLD_DAYS)
        confirm_day = str(e.get("confirmDate") or e.get("entryDate") or "")[:10]
        row = {
            "code": code,
            "name": str(e.get("name") or ""),
            "pool": pool,
            "poolZh": POOL_ZH.get(pool, pool or "—"),
            "pools": pools_of(e),
            "cross": str(e.get("cross") or ""),
            "legacy": (e.get("ruleFrom") or "legacy") != RULE_FROZEN_AT,
            "confirmDay": confirm_day,
            "buyDay": _next_trade_day(confirm_day) if confirm_day else "",
            "buyPx": None, "curDay": "", "curPx": None,
            "retPct": None, "highPct": None,
            "tgtPct": tgt_pct, "tgtPx": None,
            "stopPx": e.get("stopPrice") or None,
            "holdDays": hold_days, "heldDays": None, "leftDays": None,
            "state": "noKline",
        }
        kl = kl_cache.get(code)
        b = buy_of(e, kl) if kl else None
        if not kl:
            no_kl += 1
        elif not b:
            # 确认日之后还没有新的 K 线（今天刚确认 / 停牌）→ 明天开盘买，价格还不知道
            row["state"] = "preBuy"
            pre_buy += 1
        else:
            row["state"] = "ok"
            row["buyDay"] = b["buyDay"]
            row["buyPx"] = round(b["buy"], 2)
            row["tgtPx"] = round(b["buy"] * (1 + tgt_pct / 100.0), 2)
            last = b["lastIdx"]
            row["curDay"] = str(kl[last].get("day") or "")[:10]
            cl = float(kl[last].get("close") or 0)
            if cl > 0:
                row["curPx"] = round(cl, 2)
                row["retPct"] = round((cl - b["buy"]) / b["buy"] * 100.0, 2)
            # 期间最高（自买入日次一交易日起，与 settle_one 的止盈判定同起点）：
            # 回答「为什么还没结算」——差多少到止盈线，或曾经摸到过又回落。
            hi = 0.0
            for j in range(b["idx"] + 2, last + 1):
                try:
                    hi = max(hi, float(kl[j].get("high") or 0))
                except (TypeError, ValueError):
                    pass
            if hi > 0:
                row["highPct"] = round((hi - b["buy"]) / b["buy"] * 100.0, 2)
            held = last - (b["idx"] + 1)
            row["heldDays"] = held
            row["leftDays"] = max(0, hold_days - held)
        rows.append(row)
    # 排序：**快到期的最上面**——这张表是用来决定「明天该不该走」的，
    # 持了 9/10 天的那条比昨天刚买的更急；还没买/没 K 线的放末尾（没有可读的进度）。
    # 两级稳定排序：先按确认日倒序（同剩余天数时新的在上），再按剩余天数升序。
    rows.sort(key=lambda x: (x["confirmDay"], x["code"]), reverse=True)
    rows.sort(key=lambda x: (x["state"] != "ok", x["leftDays"] if x["state"] == "ok" else 0))
    return rows, {"shown": len(rows), "noKline": no_kl, "preBuy": pre_buy,
                  "today": today}


def perf_of(rows):
    """已结算样本的**累计收益**（资金曲线模型，不是「逐笔相加」）。

    R100z313（用户 2026-11-09 00:13 截图圈「留痕回测进度」那行：「增加一个累计盈利百分比多少」）。

    ⛔ 为什么不能直接把每笔收益加起来：
    ① 同一笔的收益不能重复计——一天选出 11 只、每只都记 +5%，但资金只有一份；
    ② 各组持仓**时间重叠**（10-23 买的持到 11-06，10-27 买的也在同一周），
       所以「按日等权再累加」在数学上也不成立，更不能连乘。
    唯一站得住的做法是**资金曲线**：每天先结算到期、再用可用资金等权买入当天的新票。

    口径：满仓等权滚动（当天把可用资金平分给当天所有新票），不复利之外的费用、不扣手续费。
    **这是「池子等权」的成绩，不是「你只买 1~2 只」的成绩**——后者会差很远，页面必须写明。
    """
    cur = [r for r in (rows or []) if not r.get("legacy") and r.get("buyDay")]
    if not cur:
        return None
    bybuy = {}
    for r in cur:
        bybuy.setdefault(str(r["buyDay"]), []).append(r)
    days = sorted({str(r["buyDay"]) for r in cur} | {str(r["exitDay"]) for r in cur})

    def _run(cost_pct):
        cash, pos, curve = 100.0, [], []
        for d in days:
            still = []
            for ed, amt, ret in pos:
                if ed <= d:
                    cash += amt * (1 + (ret - cost_pct) / 100.0)
                else:
                    still.append((ed, amt, ret))
            pos = still
            picks = bybuy.get(d) or []
            if picks and cash > 1:
                per = cash / len(picks)
                seen = set()
                for r in picks:
                    # 同一只票同日只买一次（台账里同码多池会各记一条）
                    code = str(r.get("code") or "")
                    if code and code in seen:
                        continue
                    seen.add(code)
                    pos.append((str(r["exitDay"]), per, float(r["retPct"] or 0)))
                cash = 0.0
            curve.append({"day": d, "equity": round(cash + sum(a for _, a, _ in pos), 2)})
        tail = sum(a * (1 + (ret - cost_pct) / 100.0) for _, a, ret in pos)
        return round(cash + tail - 100.0, 2), curve[-12:]

    gross_cum, _ = _run(0.0)
    net_cum, curve = _run(TRADE_COST_PCT)
    rets = [float(r["retPct"] or 0) for r in cur]
    return {
        "n": len(cur), "startDay": days[0], "endDay": days[-1],
        "buyDays": len(bybuy), "totalDays": len(days),
        "avgPct": round(sum(rets) / len(rets), 2),
        "avgPctNet": round(sum(rets) / len(rets) - TRADE_COST_PCT, 2),
        "cumPct": gross_cum,
        "netCumPct": net_cum,
        "costPct": TRADE_COST_PCT,
        "bestPct": round(max(rets), 2), "worstPct": round(min(rets), 2),
        "winRate": round(100.0 * sum(1 for x in rets if x > 0) / len(rets), 1),
        "curve": curve,
        "model": "满仓等权滚动（每天把可用资金平分给当天新票，卖出回笼；曲线/累计为已扣双边成本 %.2f%% 的净口径）" % TRADE_COST_PCT,
    }


DONE_PCT = 5.0          # 当日涨幅 ≥ 此值 ＝ 反包今天已兑现（2026-12-31 用户：涨幅≥5% 算反包成功）


def today_done(D):
    """当日已兑现（涨停/准涨停）的标的 → 涨幅。**断板与陈学长两池全扫**。

    R100z332（用户 2026-11-10 22:34「怎么改完以后今天涨停的又计入明天买入了」）：
    这段逻辑原本内联在 build_module 里、只扫 `strict + loose + confirmed`，而
    `resettle_ledger.py` 重建 compare 时**根本没传 done** —— 重结一次，这层剔除就被静默清空，
    钧达股份 / 三利谱 / 安彩高科（当日 +10%）又回到「两个都选中 · 计入明日买入」。
    抽成函数让两个入口共用一份口径，并加闸门 G66 对账（`compare.today.done` 必须覆盖
    池内所有 pct≥9.8 的票，三组名单里不得再出现它们）。
    """
    out = {}

    def take(e):
        if not isinstance(e, dict):
            return
        try:
            v = float(e.get("pct"))
        except (KeyError, TypeError, ValueError):
            return
        c = str(e.get("code") or "")
        if c and v >= DONE_PCT:
            out[c] = round(v, 2)

    for k in ("strict", "loose", "watching", "success"):
        for e in ((D.get("chenPool") or {}).get(k) or []):
            take(e)
    # R100z392（2026-12-03）：**成功池也要扫**。audit G66 的 want 自 2026-11-26 起把
    #   `success` 也算「池内」（它们是被 pool_success 移出确认池的已兑现票），但这里只扫
    #   confirmed/watching —— 于是当天被移出的 7~8 只涨停票必然「没进今日已兑现」，
    #   G66 每天 FAIL（12-03 实测 002971/600560/002046/003007 四只）。两处口径必须同源。
    for k in ("confirmed", "watching", "success"):
        for e in ((D.get("duanban") or {}).get(k) or []):
            take(e)
    return out


def build_compare(chen_codes, db_codes, ledger, today=None, done=None, kl_cache=None):
    """当日池差异 + 历史胜率对比。

    R100z222（审核意见 §14）：`chen_codes` / `db_codes` 由调用方统一传**确认池**，
    不再一边含观察池、一边不含——那种不对称会把「同时在陈学长观察池和断板确认池里」的票
    错标成「只有断板选中」，who-picked-who 这张图就失真了。

    §19.1：除了按 pool 分组，再按 `cross`（两池都选中 / 只有陈学长 / 只有断板）分组。
    这才是「谁更准」真正要回答的问题，而 `cross` 在**记账当时**就打好了标签
    （见 record_entries 的 cross 参数），所以历史样本不会因为今天的池子变了而漂移。
    """
    chen_s, db_s = set(chen_codes), set(db_codes)
    # R100z329（用户 2026-11-10：「钧达股份、三利谱今天涨停，怎么还在两个都选中里？明早能买？」）：
    # 这两只今天已经涨停 = **反包已兑现**，不是「明天开盘待买」。原实现只做集合差集，
    # 于是它们照旧挂在「两个都选中 → 明早买入」里，读者会去追一个已经走完的形态。
    # 现在把它们从三组名单里剔除，单列 `done`（今日已兑现），并带上当日涨幅供核对。
    done = done or {}
    _done = {str(c) for c in done}
    ents = ledger.get("entries") or []
    groups, cross = {}, {}
    for e in ents:
        groups.setdefault(e.get("pool") or "?", []).append(e)
        if e.get("cross"):
            cross.setdefault(e["cross"], []).append(e)
    stats = {k: pool_stats(v) for k, v in groups.items()}
    for k, v in cross.items():
        stats["cross_" + k] = pool_stats(v)
    settles, settle_meta = settle_rows(ledger, today, kl_cache=kl_cache)
    # R100z337（用户 2026-11-11 00:06）：「进行明细」——未结算、还在等收益的逐条浮盈。
    # 与 settles 同一份台账、同一套买价口径；结算完成后它自然从这边消失、出现在 settles 里。
    # kl_cache 由调用方给（main 结算时已经抓过，resettle 重结时也在循环里抓过）——
    # 不在这里自己再抓一遍：两处各抓一次，盘中/收盘价就可能不同源。
    opens, open_meta = open_rows(ledger, kl_cache, today)
    perf = perf_of(settles)
    return {
        # R100z303（用户 2026-11-04）：「留痕回测进度」那块要能点开看逐笔买卖。
        # 明细与统计同源（同一个 ledger、同一个 settle_one 结果），只是多了一个保留窗口。
        "settles": settles,
        "settleMeta": settle_meta,
        # R100z337：进行明细（只读展示，不参与胜率/累计计算）
        "opens": opens,
        "openMeta": open_meta,
        # R100z313：累计收益（资金曲线口径，不是逐笔相加）
        "perf": perf,
        "today": {
            "both": sorted((chen_s & db_s) - _done),
            "chenOnly": sorted((chen_s - db_s) - _done),
            "duanbanOnly": sorted((db_s - chen_s) - _done),
            # 今日已兑现（涨停/准涨停）：不进「明日开盘买」名单，只作为当日结果展示。
            # R100z352b（2026-11-12）：原来写的是 _done & (chen_s | db_s)，把**观察池**里
            # 当日涨停的票过滤掉了（002021 中捷资源 +10.04% 在 duanban.watching，
            # 不在确认池 db_s 里 → done 里没有它）。而 G66 的判据是「池内所有 pct≥9.8 的票
            # 都要进 done」，两处口径不一致 → 闸门 FAIL 且报的是「已兑现剔除失效」，
            # 指向的却是展示层的过滤。已兑现是**事实**（这票今天确实涨停了），
            # 不该因为它不在确认池就不展示；三组名单的剔除仍走 _done，逻辑不变。
            "done": [{"code": c, "pct": done[c]} for c in sorted(_done)],
        },
        "stats": stats,
        "ledgerN": len(ents),
        # R100z233b：换口径前的样本条数（页面据此说明「它们单独结算、不进上表」）。
        # 放在这里而不是让前端累加各行 stats[].legacyN：同一只票既在某池行、又在交集行，
        # 前端累加会重复计数。
        "legacyN": sum(1 for e in ents
                       if (e.get("ruleFrom") or "legacy") != RULE_FROZEN_AT),
        "settledN": sum(1 for e in ents if (e.get("result") or {}).get("status") == "settled"),
    }


def build_track(ledger, just_settled=0, compare=None, today=None):
    """留痕回测的进度与口径说明（页面「起始 / 已结算 / 待结算」那一行）。

    R100z299：从 main() 里抽出来，因为离线重算脚本（resettle_ledger.py）也要写这两个键。
    两份各写一遍，改口径时必然漏一处——页面上的口径说明就会和结算代码对不上。
    """
    today = today or datetime.now().strftime("%Y-%m-%d")
    cur = [e for e in ledger.get("entries") or []
           if (e.get("ruleFrom") or "legacy") == RULE_FROZEN_AT]
    return {
        "since": min([e.get("confirmDate") or e.get("entryDate")
                      for e in cur
                      if (e.get("confirmDate") or e.get("entryDate"))] or [today]),
        # 与 since 同口径：只数当前口径的已结算条数（旧口径由 legacyN 单独交代）
        "settledN": sum(1 for e in cur
                        if (e.get("result") or {}).get("status") == "settled"),
        "openN": sum(1 for e in cur
                     if (e.get("result") or {}).get("status") != "settled"),
        "justSettled": just_settled,
        "legacyN": (compare or {}).get("legacyN", 0),
        "settleRule": ("买价=确认日（数据日）次一交易日开盘（开盘即涨停不可成交→不计样本）；最早卖点=买入日次一交易日（T+1 交割）；"
                       "窗口 %d 个交易日；"
                       "止盈：盘中触 +%.1f%% 算（可挂单）；涨停封板不炸板按涨停价算；"
                       "炸板且炸板后盈利低于 %.1f%% 按 %.1f%% 算；止损按收盘跌破止损位算（盘中不算），"
                       "开盘即破止损视为不进场（不进胜负分母），都不触按窗口末收盘计。"
                       # R100z331：读者会问「止损位到底是哪条线」——原来这里只说「止损位」，
                       # 而页面弹窗显示的、台账冻结的、ATR 引擎算的曾是三个不同的数。
                       "止损位＝涨停日（T 日）最低价，断板反包与陈学长两池同锚：它是这波启动的"
                       "下沿，收盘跌破才算形态失败；取不到该 K 线时退回 ATR 自适应位并单独标注。"
                       "两个池用同一口径，胜率才可比。"
                       % (HOLD_DAYS, TARGET_PCT, TARGET_PCT, TARGET_PCT)),
    }


# ---------------------------------------------------------------- 主流程
def build_module(args):
    dates = CD.recent_trade_dates(args.days)
    cand, failed_dates = collect_candidates(dates, args.limit)
    if not cand:
        # 抓空必须显式说出来（项目铁律：抓不到 ≠ 当天没有标的）。
        # 原来这条信息只在漏斗卡片底部显示，漏斗删掉后改走 stderr，避免静默降级。
        if failed_dates:
            print("[warn] %d 个交易日的涨停池没抓到（%s）—— 保留既有 chenPool"
                  % (len(failed_dates), "、".join(failed_dates)), file=sys.stderr)
        return None

    cands = sorted(cand.items(), key=lambda kv: max(kv[1]["zt"]), reverse=True)[:args.limit]
    t0 = time.time()
    try:
        deadline = float(os.environ.get("CHEN_DEADLINE", "300"))
    except ValueError:
        deadline = 300.0

    hits, failed_kl = [], []
    lock = threading.Lock()

    def worker(item):
        code, rec = item
        sym = CD.sina_symbol(code)
        if not sym:
            return code, rec, None
        return code, rec, CD.get_kline(code, sym)

    done = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(worker, it) for it in cands]
        for fut in as_completed(futs):
            code, rec, kl = fut.result()
            done += 1
            if not kl:
                with lock:
                    failed_kl.append(code)
            else:
                hit = eval_candidate(code, rec, kl)
                if hit:
                    with lock:
                        hits.append(hit)
            if done % 80 == 0:
                print("[info] 已判定 %d/%d 只，用时 %.0fs" % (done, len(cands), time.time() - t0),
                      file=sys.stderr)
            if time.time() - t0 > deadline:
                for f in futs:
                    f.cancel()
                print("[warn] 达到时间预算 %.0fs，取消剩余候选" % deadline, file=sys.stderr)
                break

    # 二轮重试（预算充足时）
    if failed_kl and time.time() - t0 < deadline * 0.7:
        time.sleep(10)
        for code in list(failed_kl):
            if time.time() - t0 > deadline:
                break
            sym = CD.sina_symbol(code)
            if not sym:
                continue
            kl = CD.get_kline(code, sym)
            if not kl:
                continue
            # R100z222（审核意见 §5）：重试成功必须把它从 failed_kl 里删掉，
            # 否则「抓到了」和「没抓到」同时出现在 failedCodes 里，前端会报一条假告警。
            with lock:
                if code in failed_kl:
                    failed_kl.remove(code)
            rec = cand.get(code) or {}
            hit = eval_candidate(code, rec, kl)
            if hit:
                with lock:
                    hits.append(hit)
            time.sleep(0.4)

    hits = [h for h in hits if str(h["code"]).startswith(("60", "00"))]
    print("[info] 候选 %d 只 → 命中 %d 只（用时 %.0fs）"
          % (len(cands), len(hits), time.time() - t0), file=sys.stderr)

    # 数据日 = 最新一根 K 线的日期，不是脚本运行时间。
    # 实测过：周日 23:5x 起跑、跨到周一 00:02，generatedAt 写成 10-26，而数据其实是 10-23 收盘的。
    # 页面上「数据日 2026-10-26」会让读者以为周一的盘已经出来（与 19:30 跨午夜那类坑同源）。
    trade_date = ""
    for h in hits:
        d = str((h.get("kl") or [{}])[-1].get("day") or "")
        if d > trade_date:
            trade_date = d
    if not trade_date and dates:
        # dates 是 YYYYMMDD 降序（check_duanban.recent_trade_dates），转成与 K 线 day 一致的 ISO
        d = dates[0]
        trade_date = "%s-%s-%s" % (d[:4], d[4:6], d[6:]) if len(d) == 8 else d

    # ---- 停牌闸门（R100z309）----
    # trade_date 是这批命中里最新的 K 线日期（= 市场最近交易日）。末根 K 线早于它的票，
    # 当天没有成交，不能进池——否则会出现「池里有它、买区还按停牌前收盘价算」那种假买点。
    hits, _susp = split_suspended(hits, None, trade_date)
    if _susp:
        print("[停牌] 陈学长池剔除 %d 只（末根 K 线早于 %s）：%s"
              % (len(_susp), trade_date,
                 "、".join("%s %s(%s)" % (x["name"], x["code"], x["lastDay"] or "—") for x in _susp)),
              file=sys.stderr)

    D = {}
    try:
        D = CD.load_dashboard(args.dashboard or DATA_JS)
    except Exception as e:
        print("[warn] data.js 解析失败（%s），情绪一律按 neutral 标注" % e, file=sys.stderr)

    # 主线表必须在装配前灌好：strict 分档要用它（2026-11-26 重定义）
    load_mainline(D)

    # §17：只装配一次，三份按 tier / pool 切——原先调三次＝三份网络抓取 + 三遍公告 + 三遍打标
    _all = build_entries(hits, D)
    strict = [e for e in _all if e.get("tier") == "strict"]
    loose = [e for e in _all if e.get("tier") == "loose"]
    watch = [e for e in _all if not e.get("tier")]

    mod = {
        "generatedAt": _now(),
        "tradeDate": trade_date,
        # R100z221：ruleVersion 已删（用户 2026-10-26：「不要有什么 v1v2，就只有一个版本」）；
        # 只留冻结日期——「参数在回测出结果之前定死」这个承诺用日期表达，不需要版本号。
        "ruleFrozenAt": RULE_FROZEN_AT,
        "note": (
            "陈学长口径（%s）：主板股价≥4元 → T日涨停（首板或连板都算，连板只作排序加分）→ "
            "T+1放量≥2倍断板（无上限）→ 未破T日低点 → T+2缩量 → 站稳MA5"
            "且确认日收盘较MA5≥%.1f%%（阈值口径见 ruleFrozenAt 冻结说明）；"
            "严格池另加「T日缩量≤1.0 + T+1跌≥3%%」两条软条件。"
            "买点=确认日次日开盘，卖点=+%.1f%%当天兑现或持仓%d日，止损=T日最低价，"
            "仓位=单笔亏总仓1.5%%。分时量能/盘口/板块角色是日线缺口，未假装实现。"
            % (RULE_FROZEN_AT, MA5_GAP_MIN, TARGET_PCT, HOLD_DAYS)
        ),
        "strict": strict,
        "loose": loose,
        "watching": watch,
        "failedDates": failed_dates,
        # R100z222（审核意见 §5）：failed_kl 原来只 print 一句就没了——一只票今天 K 线没抓到
        # 就进不了 hits，于是被失效池滚动写成「形态失效」，而页面上看不出任何异常
        # （违反「抓不到 ≠ 没有」）。现在给它出口：落盘 + 前端显式告警 + 不进失效池。
        "failedCodes": sorted(set(failed_kl)),
        # R100z309：因停牌被剔除的票（与 failedCodes 分开：那个是抓空，这个是抓到了但没成交）
        "suspended": _susp,
        "compare": {},
        "track": {},
    }
    return mod


def main():
    ap = argparse.ArgumentParser(description="陈学长断板反包独立技术指标（chenPool）")
    ap.add_argument("--days", type=int, default=7,
                    help="回看交易日数（默认 7，与 check_duanban.py 的 --days 7 对齐；"
                         "两个池的候选全集不同会让 A/B 的 both/only 统计带噪，审核意见 §16）")
    ap.add_argument("--limit", type=int, default=300, help="最多判定候选数")
    ap.add_argument("--module", action="store_true", help="输出 chenPool 模块 JSON")
    ap.add_argument("--out", default=None, help="模块 JSON 同时写入该文件")
    ap.add_argument("--merge", action="store_true", help="合并进 data.js（含留痕结算）")
    ap.add_argument("--settle-only", action="store_true", help="只结算留痕，不动池")
    ap.add_argument("--dashboard", default=None, help="data.js 路径（默认同目录）")
    args = ap.parse_args()

    ledger = load_ledger()
    today = datetime.now().strftime("%Y-%m-%d")

    # ---------- 只结算 ----------
    if args.settle_only:
        codes = sorted({str(e.get("code")) for e in ledger.get("entries") or []
                        if (e.get("result") or {}).get("status") != "settled"})
        klc = {}
        for c in codes:
            sym = CD.sina_symbol(c)
            if sym:
                kl = CD.get_kline(c, sym)
                if kl:
                    klc[c] = kl
        n = settle_ledger(ledger, klc)
        ledger["updatedAt"] = _now()
        write_json_atomic(LEDGER, ledger, label="[chen]")
        print("[settle] 结算 %d 条（open %d 条未到期）" % (n, len(codes) - n))
        return

    mod = build_module(args)

    if mod is None:
        # 抓取全败：保留既有 chenPool，绝不清空（与 check_duanban 的 R91m 防护同思路）
        print("[warn] 涨停池全源不可达，保留既有 chenPool", file=sys.stderr)
        if args.merge:
            try:
                old = CD.load_dashboard(args.dashboard or DATA_JS).get("chenPool") or {}
                if old:
                    print("[warn] 既有池：严格 %d / 放宽 %d / 观察 %d"
                          % (len(old.get("strict") or []), len(old.get("loose") or []),
                             len(old.get("watching") or [])), file=sys.stderr)
                    return
            except Exception as e:                               # noqa: BLE001
                # 不阻断流程，但必须留痕：读不到旧池时下面的 merge 可能把既有池覆盖成空。
                print("[warn] 读既有陈学长池失败（merge 将按本轮结果重写）：%s" % e, file=sys.stderr)
        return

    # ---------- 留痕（无论是否 merge 都写台账，保证不漏样本）----------
    if not args.merge and not args.out:
        print(json.dumps(mod, ensure_ascii=False, indent=1))
        return

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(json.dumps(mod, ensure_ascii=False, indent=1) + "\n")
        print("[chen] 草稿已写入 %s" % args.out, file=sys.stderr)

    if not args.merge:
        print(json.dumps(mod, ensure_ascii=False, indent=1))
        return

    # ---------- 合并进 data.js ----------
    old = {}
    try:
        old = CD.load_dashboard(args.dashboard or DATA_JS)
    except Exception as e:
        print("[warn] 旧 data.js 读取失败（%s），按全新建池" % e, file=sys.stderr)
    old_mod = (old.get("chenPool") or {})

    # R100z222（审核意见 §1/§13）：一个日期拆成两个，页面只出现「数据日」和「确认日」。
    #   confirmDate  = 数据日（tradeDate）——结算买价永远是它的下一根 K 线开盘，
    #                  即「看到今天这张卡片、明天开盘买」，与页面承诺一致，不可能偷看未来；
    #   firstSeenDate= 这只票第一次出现在池子里的那天（沿用上一版，供「新入池」高亮）。
    # 原先只有一个 entryDate：观察池→确认池升级时它会沿用 D1（断板当天），
    # 结算就在 D2 开盘成交——而 D2 收盘才确认。实测这条把胜率虚高约 12 个点。
    _data_day = str(mod.get("tradeDate") or "") or today
    prev_seen = {}
    for pool in ("strict", "loose", "watching"):
        for e in old_mod.get(pool) or []:
            if e.get("code"):
                prev_seen[str(e["code"])] = (e.get("firstSeenDate")
                                             or e.get("entryDate") or "")
    for pool in ("strict", "loose", "watching"):
        for e in mod[pool]:
            c = str(e["code"])
            if not e.get("confirmDate"):
                e["confirmDate"] = _data_day       # 观察池没有确认日 → 用数据日占位
            e["firstSeenDate"] = prev_seen.get(c) or today
            e["entryDate"] = e["confirmDate"]      # 兼容旧前端/旧台账读取方

    # 失效池滚动
    cur_codes = {str(e["code"]) for p in ("strict", "loose", "watching") for e in mod[p]}
    # §5：K 线抓取失败的票「状态未知」，不能判形态失效——单独挑出来，不进失效池。
    _failed = set(mod.get("failedCodes") or [])
    prev_all = {}
    for pool in ("strict", "loose", "watching"):
        for e in old_mod.get(pool) or []:
            if e.get("code"):
                prev_all[str(e["code"])] = e
    new_fails = []
    for c, e in prev_all.items():
        if c in cur_codes or c in _failed:
            continue
        new_fails.append({"code": c, "name": e.get("name") or "",
                          "sector": e.get("sector") or "", "form": e.get("form") or "",
                          # 2026-11-30 用户：「相似图形怎么都在失效池，是 bug 吗」——
                          # 这里原来是兜底桶：任何「今天不在池里」的票都被写成「形态失效」，
                          # 与断板池那边「形态本身没坏」自相矛盾，读起来像系统判定它坏了。
                          # 改成如实描述：今日未满足确认条件 ≠ 形态失效；具体差哪条看 form。
                          "reason": "今日未满足确认条件（形态本身没坏，差哪条见形态串）",
                          "archivedDate": _data_day,
                          "entryDate": _data_day})
    mod["failPool"] = roll_fail_pool(old_mod.get("failPool") or [], new_fails, _data_day,
                                     exclude_codes=cur_codes | _failed)

    # 台账：记录当日池。
    # §19.1：先把「今天谁选中了谁」算出来，记进条目的 cross 标签——标签必须记账当时定死，
    # 事后按今天的池子反推会把历史样本标错。
    db_mod = old.get("duanban") or {}
    _db_set = {str(e.get("code")) for e in (db_mod.get("confirmed") or [])}
    for e in mod["strict"] + mod["loose"]:
        e["_cross"] = "both" if str(e.get("code")) in _db_set else "chen"
    # R100z311：三因子快照的取值表——断板池是唯一产出 pre 的地方，按 code 建索引，
    # 陈学长池与断板池同一只票时也能拿到（当天 16:00 的 pre_batch 已经算好）。
    _pre_map = {}
    # 用 `old`（= 当日 data.js 的整份 dict，上面 db_mod 就是从它取的）而不是 `D`——
    # 本函数作用域里没有 `D`，写错会 pyflakes 直接拦（K 闸门就是这么救回来的）。
    _dbd = (old.get("duanban") or {}) if isinstance(old, dict) else {}
    for _arr in (_dbd.get("confirmed") or [], _dbd.get("watching") or [],
                 (_dbd.get("brief") or {}).get("picks") or []):
        for _x in _arr:
            if isinstance(_x, dict) and _x.get("code") and _x.get("pre"):
                _pre_map.setdefault(str(_x["code"]), _x["pre"])
    record_entries(ledger, "chen_strict", mod["strict"], today, tier="strict", pre_map=_pre_map)
    record_entries(ledger, "chen_loose", mod["loose"], today, tier="loose", pre_map=_pre_map)
    # 断板反包对照：只读它的池，不写它。
    # R100z222（审核意见 §3）：判断「新入池」不能看 entryDate == 今天——entryDate 是会被沿用的
    # 入池日，这个等式几乎永远不成立（实测 40 只票的 entryDate 全在 10-19~10-22，没有一只等于
    # 断板模块的 10-25）→ 对照组 40 只全员被 continue，「谁更准」的另一半样本永远是 0。
    # 改成「台账里有没有这个 (pool, code)」——台账本身就是判据。
    known = {(x.get("pool"), str(x.get("code"))) for x in ledger.get("entries") or []}
    db_entries = []
    for e in (db_mod.get("confirmed") or []):
        c = str(e.get("code"))
        if ("duanban", c) in known:
            continue
        db_entries.append({"code": c, "name": e.get("name"),
                           "ztDate": e.get("ztDate"),
                           "confirmDate": _data_day, "firstSeenDate": _data_day,
                           "_cross": "db",
                           "metrics": {"stopPrice": _db_stop(e)}})
    record_entries(ledger, "duanban", db_entries, today, cross="db", pre_map=_pre_map)
    for e in mod["strict"] + mod["loose"]:
        e.pop("_cross", None)

    # 结算（并发抓 open 记录的 K 线）
    open_codes = sorted({str(e.get("code")) for e in ledger.get("entries") or []
                         if (e.get("result") or {}).get("status") != "settled"
                         and str(e.get("code"))})
    # R100z355：按纪律没进场的那几条也要 K 线——它们要给「如果照买，第 5 个交易日收盘多少」。
    # 这几条是 **settled** 状态，原来不在 open_codes 里，于是 skipped[].afterPct 恒为 None
    # （第一次跑就是这样：明细有了、结论列全是「—」）。
    _skip_codes = sorted({str(e.get("code")) for e in ledger.get("entries") or []
                          if (e.get("result") or {}).get("result") == "notExecuted"
                          and str(e.get("code"))})
    open_codes = sorted(set(open_codes) | set(_skip_codes))
    klc = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(CD.get_kline, c, CD.sina_symbol(c)): c
                for c in open_codes if CD.sina_symbol(c)}
        for fut in as_completed(futs):
            c = futs[fut]
            try:
                kl = fut.result()
            except Exception:
                kl = None
            if kl:
                klc[c] = kl
    n_settled = settle_ledger(ledger, klc)
    ledger["updatedAt"] = _now()
    write_json_atomic(LEDGER, ledger, label="[chen]")

    # 对比（§14：两侧都用**确认池**口径，不再一边含观察池一边不含）
    chen_codes = [e["code"] for e in mod["strict"] + mod["loose"]]
    db_codes = [e.get("code") for e in (db_mod.get("confirmed") or [])]
    # 当日已兑现（R100z332：改用 today_done，与 resettle_ledger.py 共用同一份口径）
    _done = today_done({"chenPool": mod, "duanban": db_mod})
    mod["compare"] = build_compare(chen_codes, db_codes, ledger, done=_done, kl_cache=klc)
    # R100z233b：`since` 只从**当前口径**的样本里取。原写法取全台账最小值，
    # 换口径后页面会写成「起始日 2026-10-22 / 已结算 13 条」而表格里样本是 0——
    # 两个数字各说一套，读者只会认为这张表算错了。
    mod["track"] = build_track(ledger, n_settled, mod["compare"], today)

    old["chenPool"] = mod
    write_data_js(args.dashboard or DATA_JS, old, label="[chen]")

    print("[chen] 严格池 %d / 放宽池 %d / 观察 %d / 失效 %d｜今日结算 %d 条"
          % (len(mod["strict"]), len(mod["loose"]), len(mod["watching"]),
             len(mod["failPool"]), n_settled), file=sys.stderr)


def _db_stop(e):
    """断板池标的的止损位——**与陈学长同锚：涨停日（T 日）最低价**。

    R100z331（用户 2026-11-10 22:11「断板和陈学长还是按照涨停日最低点来」）。
    改之前这里是「T+1 起洗盘段最低」，而陈学长是 zt_low 优先 —— 两支池不同锚，
    而这张表存在的唯一目的是比较两支池，口径不同就没有可比性。

    为什么最终选 T 日最低价（实测，2026-10-26 起 77 笔样本）：
      · 断板日（T+1）最低价太贴：19 笔「买入日开盘就低于它、按纪律不进场」，
        其中 12 笔后来涨到 +5% 以上（百洋股份 +36.2%、润建股份 +22.1%），
        而且多只只差 1 分钱（凯撒文化 3.23 vs 3.23、宏英智能 34.40 vs 34.40）。
        换成断板日口径后整体累计从 +17.03% 崩到 +1.96%。
      · 洗盘段最低会随后续 K 线下移，同一笔交易昨天和今天算出不同止损价，台账不可复现。
      · T 日最低价固定在 T 日不动，是「反包启动失败」的定义边界，可复现、可执行。

    取不到 T 日那根（无 kline / 无 ztDate / 不在 K 线里）时，退回洗盘段最低，再退回末 5 根最低；
    仍取不到返回 0 —— 0 会在 pool_stats 里单列成 `noStop`，不当成「没有止损的盈利单」。
    """
    try:
        kl = e.get("kline") or []
        if not kl:
            return 0
        bars = [b for b in kl if isinstance(b, list) and len(b) >= 6]
        if not bars:
            return 0
        ztd = str(e.get("ztDate") or "")
        iT = None
        for i, b in enumerate(bars):
            if str(b[0]) == ztd:
                iT = i
                break
        if iT is not None:
            try:
                low_t = float(bars[iT][4])
            except (TypeError, ValueError):
                low_t = 0.0
            if low_t > 0:
                return round(low_t, 2)
            lows = [float(b[4]) for b in bars[iT + 1:]]
            if lows and min(lows) > 0:
                return round(min(lows), 2)
        lows = [float(b[4]) for b in bars[-5:]]
        return round(min(lows), 2) if lows else 0
    except Exception:
        return 0


if __name__ == "__main__":
    main()
