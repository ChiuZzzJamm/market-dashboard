#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_code.py · 脚本层机检（R100z179b）

背景（2026-10-23 用户第四轮追问「怎么每天都能查出问题？认真查了没？要下一次检查没问题」）：

前三轮查出来的东西有个共同点 —— **全部位于「脚本怎么写盘 / 怎么写时间戳 / 怎么回填」这一层**，
而现有闸门（audit_pipeline / check_automations）查的是「data.js 长什么样」和「prompt 说了什么」，
**中间那一层没人管**。于是同类问题换个脚本又冒出来：你修 `retag_duanban.py` 的原子写，
另外三个脚本（`macro_calendar` / `strategy_engine` / `sweep_news`）还在直接 `open(path,'w')` ——
其中两个就在 deploy.sh 的链条中间，被 kill 一次就是 0 字节 data.js、全站白屏、日志一行字、闸门全绿。

本脚本把这一层里**可判定**的部分固化成代码，让「脚本层有没有问题」也变成 exit code：

  K1 语法       全部 .py 过 py_compile、全部 .sh 过 `bash -n`
  K2 本地导入     `from common import x` 里的 x 在 common.py 里真的定义了
                 （改函数名忘改引用 = NameError 炸全链，硬约束 8 的自动化版）
                 反向也查：**调用了本地模块的公共函数，本文件就必须导入过它**
                 （2026-10-23 实撞：sweep_news 换成 write_data_js 却漏了 import，
                  py_compile 绿、正向 K2 绿，最后靠 audit 的 pyflakes 才抓到）
  K3 写盘原子性   data.js 写者必须登记在册，且每个成员都有原子证据
                 （`os.replace` 或 `common.write_data_js`）；新写者未登记 → FAIL
                 —— 硬约束 11 的自动化版：**谁漏了**不再靠人看
  K4 网络超时     `requests.get/post`、`urlopen` 等直调必须带 `timeout=`
                 （不带就是「可能永久挂住」，而平台 90 分钟硬上限会直接杀掉整条链）
  K5 死脚本       四类引用任何一个都没有的 .py → WARN（手工工具是合法的，故不 FAIL；
                 只防「写了忘接」）：7 份 prompt 点名 / deploy.sh 点名 / 被 import /
                 被其它脚本按文件名调用（`_run_tool("x.py")`、`subprocess … "x.py"`）
  K6 字段契约     7 份 prompt 里出现的 `a.b.c` 路径，逐个对着 data.js 下钻
                 （`panorama.us` / `aiPrediction.source` 这类「看着合理但不存在」的路径，
                 会让 AI 白跑一步或写出野字段 —— L18 的自动化版）
  K7 工序锁       会写 data.js 的自动化必须 `pipeline_lock.py acquire` + `release`
                 （R100z180 实撞：周日 21:00/22:00 两条都漏了锁，60 分钟间隔 + 整份读改写
                 = 互相覆盖；「谁该持锁」以前只写在记忆里没有判据 → 现在有 exit code）
  K8 去噪哨兵     盘面统计类标题不许当个股消息（R100z204）
  K9 环比闸门     池子轮换不许把内容悄悄带走（R100z208）
  K10 消息面顺序  时间倒序 / 三段顺序 / 口径净差判定（R100z210）
                 —— 这类退步**页面看起来还在**，只是顺序乱、口径错，肉眼很难发现
  K15 检查器自检  `check_narrative.py --only` 必须真的收窄：正向（目标字段真出现在结果里）、
                 收窄（受检数 < 全量）、负向（无其它前缀混入）三向同判（R100z292）
                 —— 「检查器自己坏了」不报错，只安静地变绿，只能靠拿已知字段反问它来发现
  K16 回测未来函数  回测/研究脚本的判定窗口右端不得取「全长 n」切片（`x[a:n]`，n=len 全序列）
                 —— chen_study S7 就这样把止损样本从分母抹掉，胜率 83.9%（R100z289/293）
  K20 休市口径    休市日不得把上一交易日写成今日行情（status/updatedAt 双向）
  K17 --help 守卫  会写 data.js 的脚本必须接住 `--help`（argparse / 显式判断 / _help_guard）
                 —— validate_stocks 手写 sys.argv，`--help` 被忽略后直接重写 data.js（R100z296）

★ 写规则时踩过的两个坑（别重犯）：
  1. **`s.get(...)` 不是网络调用**：`s` 在多数脚本里是 dict，`s.get('f5Tier')` 是 dict.get。
     用 `ast.unparse(func)` 精确匹配 `requests.get` 之类才不误报（首版误报 90+ 处）。
  2. **硬编码日期不能当 bug**：`cal_factor` / `common` 的节假日表、每个文件头的 changelog
     都是合法日期字面量。想查「写死今天的日期」只能查**代码路径**而非字符串，收益低于噪声，故不做。

用法:
    python3 check_code.py            # 全部检查（FAIL 时 exit 1）
    python3 check_code.py --verbose  # 附明细（谁引用了谁、每个写者的原子实现位置）
    python3 check_code.py --only K3  # 只跑某一类（K1-K20）
"""
import argparse
import ast
import glob
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.expanduser('~/.workbuddy/workbuddy.db')

# ---------------------------------------------------------------- 登记表
# data.js 的写者（整份读-改-写）。新增写者必须在这里登记 —— K3 会做双向对账：
# 表里有、盘上没有 → FAIL（脚本被删，登记该清）；盘上有、表里没有 → FAIL（新写者未审）。
# 原子实现的两种合法形态：调 `common.write_data_js()`（推荐，唯一入口），
# 或脚本内自己 `.tmp` + `os.replace`（历史实现，等价安全）。
DATA_WRITERS = [
    'update_summary_quote.py',   # 2026-12-04：16:00 写当日摘要骨架（走 common.write_data_js）
    'annotate_pool_meta.py',    # 池元信息
    'apply_narrative.py',       # AI 叙事写回
    'atr_stop.py',              # R100z160：atrStops（全站唯一权威止损源）
    'breakout_watch.py',        # R100z320：breakoutPool.watch（横盘启动「开始启动」预警；走 write_data_js）
    'build_stock_pool.py',      # 机械选股池
    'chen_pool.py',             # R100z218：chenPool（陈学长第二套断板反包口径；走 write_data_js）
    'common.py',                # write_data_js() 本体（唯一入口，自身即实现）
    'counter_check.py',         # R100z366：反证核验 → ashare.counterScore（走 write_data_js）
    'embed_klines.py',          # 内嵌 stkKlines
    'intraday_digest.py',       # R100z345：stkIntraday 5 分钟分时摘要（走 write_data_js）
    'enrich_policy.py',         # policySignals 解码
    'entry_zone.py',            # R100z194：aiPrediction.sectors[].fundCheck/entry（走 write_data_js）
    'ledger_doctor.py',         # R100z380：ledgerDiag 台账诊断（走 write_data_js + 持锁）
    'forecast_scorecard.py',    # R100z161：forecastScore（预测成绩单；只读 calibration_log.json）
    'full_scan.py',             # 全市场扫描
    'harmonic_detect.py',       # 谐波形态
    'lhb.py',                   # R100z195：ashare.lhb（龙虎榜席位结构；走 write_data_js）
    'macro_calendar.py',        # macroCalendar（走 write_data_js）
    'market_bench.py',          # 行业基准回填
    'market_structure.py',      # 市场结构
    'merge_duanban.py',         # 断板合并
    'breakout_pool.py',         # 横盘启动池（涨停锚口径；走 write_data_js）
    'resettle_ledger.py',      # R100z299：按当前 settle_one 口径重算 chen_ledger 全部条目，并只刷新 chenPool.compare/track（走 write_data_js）
    'refresh_stamp.py',         # updatedAt 单一主人（正则手术式改写）
    'retag_duanban.py',         # 断板重打标
    'risk_gate.py',             # 个股风险闸
    'signal_attribution.py',    # R100z160：signalPerf（指标归因台账）
    'brief_ai_rewrite.py',       # 10:00 精选文案
    'stock_news.py',            # stockNews
    'stock_concept.py',        # R100z325：stockConcepts（个股题材/概念，抓同花顺 F10；走 write_data_js）
    'news_theme.py',           # R100z326：要闻 themeTags / poolHits（走 write_data_js）
    'stop_tracker.py',          # 止损跟踪
    'strategy_engine.py',       # strategy 卡片（走 write_data_js）
    'sweep_news.py',            # 要闻分级（走 write_data_js）
    'sync_names.py',            # 简称同步
    'timing_plan.py',           # R101：timingPlan（时间口挂单清单；走 write_data_js）
    'trend_state.py',           # R101：trendState（五指数趋势档；走 write_data_js）
    'update_ashare_sectors.py',  # A 股板块
    'update_kr_jp.py',          # 日韩早盘
    'update_brief.py',           # 10:00 精选落库
    'update_us_from_quotes.py',  # 美股行情
    'validate_stocks.py',       # 标的校验（--no-fix 关掉重排写回）
    'alert_gap.py',            # R100z382：duanban.alertGap（距异动点数，走 write_data_js + 持锁）
    'pool_success.py',         # 成功池（当日涨幅≥7% 的断板二次启动确认；走 write_data_js）
    'rebound_quality.py',      # 2026-11-28：成功池打「主动/情绪」标记（分钟线斜率+量能）；走 write_data_js
]

# 「原子写 + 提到 data.js，但写的不是 data.js」—— 明确豁免，防止 heuristic 误判。
# 判据统一：detected = 文本含 data.js 且真的调用 os.replace/write_data_js。
# 落在 detected 里却不在下面两张表任何一张的 → K3 FAIL（新写者必须审一遍）。
NON_DATA_WRITERS = {
    'kline_cache.py': '原子写的是 K 线缓存文件，只是顺带解析 data.js',
    'pipeline_lock.py': '原子写的是锁文件 / 心跳',
    'backtest_indicators.py': '原子写的是 .bt_cache K线缓存 + backtest_report.md/result.json，从不碰 data.js',
    'board_alias.py': 'R100z224：原子写的是 index.html 里的 pctAlias 段（从 board_alias.json 生成），'
                      '读 data.js 只为 --add 校验目标板块是否存在',
    'check_automations.py': 'R100z261：B6 规则 ⑥ 的哨兵状态，原子写 .cache/b6_selfwrite_state.json'
                            '（本机滚动状态，.cache/ 已在 .gitignore 排除）；data.js 只读不写',
    'check_duanban.py': 'R100z377：原子写的是 SECTOR_SEED_FILE（板块名种子，os.replace）；'
                        'data.js 只读，用来取既有池成员的 sector 与要闻做一致性交叉核验，从不写它',
    'intraday_pool.py': '2026-12-31：原子写的是 intraday_minute.json（含 --backfill-flush 回填）；data.js 只读（取池子与 K 线）',
    'learn_intraday.py': '2026-12-31：原子写的是 learn_state.json 的 intraday 键；data.js 只读（取 stkKlines）',
}

# 死脚本白名单：合法的「手工跑、不进自动化」工具，写明用途才准留
DEAD_OK = {
    'swing.py': '2026-12-01：按价格极值切分时段，输出每段量价（禁止目测段）；分析拉升/回落时必跑',
    'intraday_mood.py': '2026-12-01：盘中三判（涨跌家数比/昨涨停红盘率/炸板率），09:35 手动或按需跑；不接每日链',
    'learn_intraday.py': '2026-12-31 重写：事件级（洗盘日 t 一条观测，y=次日≥+5%），16:00 自动化每日跑；写 learn_state.json 的 intraday 键，连续10日同向+配对|t|≥2 才可改权重',
    'newrules_bt.py': '2026-11-28：新口径全市场回测（15 万样本）。手工触发——改判据前先看它跑出的分桶数字',
    'edge_study.py': 'R100z363：用 chen_ledger 做胜率/期望归因（风险 R 分桶、出场口径对照、'
                     '入场因子分层）。只读 data.js 与台账、不写盘，手工触发——规则要不要改，'
                     '先看它跑出来的数字，别凭印象',
    'open_pick10.py': '2026-12-29：10:00 开盘精选按用户口径不再推荐个股（1b 步 / 精选清单已从 prompt 移除），'
                      '脚本暂留作手工实验「池内评分」，不接每日链',
    'resettle_ledger.py': 'R100z299：结算规则本身改过时（本轮：止盈从买入当天改成次日），把 chen_ledger 全部条目按新规则重算并只刷新 chenPool.compare/track。手工触发（--dry 只打对照），不进流水线',
    'track_calibration.py': '校准曲线统计，手工触发',
    'score_openoutlook.py': '开盘前瞻打分，手工/被 import',
    'stock_fundflow.py': '个股资金流对照，手工触发',
    'decode_policy.py': '政策词表纯函数，被 enrich_policy import',
    'kline_cache.py': 'K 线缓存模块，被 harmonic_detect / breakout_pool import',
    'backtest_indicators.py': '四指标 2 年滚动回测（信号归因+组合年化），纯本地、手工触发',
    'duanban_timing.py': 'R101：断板反包「时间口」对照回测（买点×卖点九宫格 + 限价挂单口径），'
                         '口径唯一来源（LIMIT_K/FLOOR_K/SLOTS 被 timing_plan import），纯本地、手工触发',
    'trend_state.py': 'R101：五指数趋势档（从 stkKlines 现算 MA20/斜率/60日分位→仓位上限），'
                      '被 strategy_engine 读作 positionBand 上限',
    'timing_plan.py': 'R101：时间口挂单清单（16:00 数据步跑，产出 data.js 顶层 timingPlan），'
                      '10:00 的 update_brief 只产大盘/板块/资金文案，不碰挂单',
    'nshape_fetch.py': 'N 字形态研究：全市场日K抓取（东财/腾讯双源→.kline_hist/），纯本地、手工触发',
    'backtest_breakout.py': '横盘启动接入 backtest_indicators 同一跑道的年化对照，纯本地、手工触发',
    'chen_study.py': '陈学长口径研究：卖点/持有天数网格 + 训练-样本外切分，纯本地、手工触发',
    'duanban_study.py': '断板反包口径研究：买点/卖点/止损锚分层，纯本地、手工触发',
    'duanban_tune.py': '断板反包参数寻优（量比/回撤/确认日），纯本地、手工触发',
    'rule_final_check.py': '陈学长口径终选：换参前后样本重算校验，纯本地、手工触发',
    'nshape_backtest.py': 'N 字形态研究：组合回测，纯本地、手工触发',
    'nshape_bt.py': 'N 字形态研究：回测口径对照，纯本地、手工触发',
    'duanban_mcap_bt.py': 'R100z277：断板反包按市值五档（≤100/200/300/400/500 亿）做年化回测，'
                          '回答「哪一档值得单独提仓」；组合层 8 槽位+波动拖累拆解，纯本地、手工触发',
    'nextday_bt.py': 'R100z295：断板反包/陈学长标的「涨停→倍量断板→T+2尾盘买→T+3卖」年化回测，'
                     '卖点三档（highest理论上限/limit触发价单/close收盘）对比，纯本地、手工触发',
}

NET_CALLS = {
    'requests.get', 'requests.post', 'requests.put', 'requests.head',
    'urlopen', 'urllib.request.urlopen', 'urllib2.urlopen',
    'httpx.get', 'httpx.post',
}


# ---------------------------------------------------------------- 记录器
class R:
    def __init__(self):
        self.rows = []
        self.fail_n = self.warn_n = self.pass_n = 0

    def ok(self, code, msg):
        self.pass_n += 1
        self.rows.append(('PASS', code, msg))

    def warn(self, code, msg):
        self.warn_n += 1
        self.rows.append(('WARN', code, msg))

    def fail(self, code, msg):
        self.fail_n += 1
        self.rows.append(('FAIL', code, msg))

    def dump(self):
        print()
        print('-' * 78)
        for st, code, msg in self.rows:
            print('  %-4s %-3s %s' % (st, code, msg))
        print('-' * 78)
        print('  PASS=%d  WARN=%d  FAIL=%d' % (self.pass_n, self.warn_n, self.fail_n))
        print('-' * 78)
        return 1 if self.fail_n else 0


# ---------------------------------------------------------------- 工具
def _py_files():
    return sorted(glob.glob(os.path.join(HERE, '*.py')))


def _read(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def _module_names(src):
    """模块级可见名字：def/class/赋值/annassign/import/try 内的赋值。"""
    names = set()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                names.add(a.asname or a.name.split('.')[0])
    return names


# ---------------------------------------------------------------- K1
def k1_syntax(r):
    bad = []
    # R100z285：原来每个 .py 都 `tempfile.mktemp()` 起一个 .pyc、编译完 `os.remove`。
    # 项目 100+ 个脚本 = **每跑一次 check_code 就往废纸篓塞 100+ 个文件**（沙箱把
    # remove 接管成 trash，不报错也不真删）。改固定路径 + 覆盖写 + 永不删除：
    # py_compile 是 for 循环串行调用的，同一时刻只有一个文件在用这个路径。
    tmp = os.path.join(tempfile.gettempdir(), 'mdashboard_k1_syntax.pyc')
    for p in _py_files():
        try:
            import py_compile
            py_compile.compile(p, cfile=tmp, doraise=True)
        except Exception as e:
            msg = [x for x in str(e).strip().split('\n') if x.strip()]
            bad.append('%s: %s' % (os.path.basename(p), (msg[-1] if msg else '')[:140]))
    if bad:
        for b in bad:
            r.fail('K1', 'Python 语法错误：%s' % b)
    else:
        r.ok('K1', '%d 个 .py 全部通过 py_compile' % len(_py_files()))

    shs = sorted(glob.glob(os.path.join(HERE, '*.sh')))
    shbad = []
    for p in shs:
        cp = subprocess.run(['bash', '-n', p], capture_output=True, text=True)
        if cp.returncode != 0:
            shbad.append('%s: %s' % (os.path.basename(p), (cp.stderr or '').strip()[:120]))
    if shbad:
        for b in shbad:
            r.fail('K1', 'Shell 语法错误：%s' % b)
    else:
        r.ok('K1', '%d 个 .sh 全部通过 bash -n' % len(shs))


# ---------------------------------------------------------------- K2
def k2_imports(r):
    mods = {os.path.splitext(os.path.basename(p))[0]: p for p in _py_files()}
    probs = []
    for p in _py_files():
        try:
            tree = ast.parse(_read(p))
        except SyntaxError:
            continue        # K1 已报
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.level or node.module not in mods:
                continue
            have = _module_names(_read(mods[node.module]))
            for a in node.names:
                if a.name == '*':
                    continue
                if a.name not in have:
                    probs.append('%s:%d 从 %s 导入 %s，但该模块没有这个符号'
                                 % (os.path.basename(p), node.lineno, node.module, a.name))
    if probs:
        for x in probs:
            r.fail('K2', x + ' —— 改函数名忘改引用会 NameError 炸全链')
    else:
        r.ok('K2', '本地模块导入符号全部存在（%d 个模块互查）' % len(mods))


def _bound_names(tree):
    """本文件内「已绑定」的名字全集（保守：局部变量也算绑定，宁可漏报不误杀）。"""
    bound = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                if a.name == '*':
                    continue
                bound.add((a.asname or a.name).split('.')[0])
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.Global):
            bound.update(node.names)
    return bound


def k2b_unbound(r):
    """K2 反向：调用了本地模块的公共函数，但本文件没有导入 / 没有定义。

    为什么需要它（2026-10-23 实撞，别重犯）：`sweep_news.py` 把 `open(path,'w')` 换成
    `write_data_js(...)` 时**漏了那行 import**。当时 K1 `py_compile` 通过（语法完全合法）、
    K2 正向检查也通过（文件里压根没有 import 语句可供对账）—— 这一层是**空的**，
    最后是 audit_pipeline 的 pyflakes 抓出来的。为了让「脚本层闸门」自己就能拦住，
    这里补一条正向可判的规则：**调用了本地模块的公共函数 → 必须在本文件里绑定过同名名字**。

    保守口径：名字在任意位置做过 Store（含局部变量、函数参数、循环变量、except 名）
    都算已绑定；`from m import *` 视为全绑定。宁可漏报，不可把正常代码判死。
    """
    mods = {os.path.splitext(os.path.basename(p))[0]: p for p in _py_files()}
    # 候选名字集：本地模块**模块级公开 def/class**。为什么不从「已有的 import 语句」反推？
    # 因为那样会漏掉本案：sweep_news 是**唯一**导入 write_data_js 的文件，它漏了 import 之后
    # 整个项目里就没有一条 `from common import write_data_js`，反向规则直接空转（首版实测
    # 反向测试拿到「无可互查的本地函数名」，闸门假绿）。改成以「谁定义了」为锚才抓得住。
    localfn = {}
    for name, p in mods.items():
        try:
            tree = ast.parse(_read(p))
        except SyntaxError:
            continue
        for node in tree.body:            # 只看模块顶层，函数内嵌套 def 不算公共 API
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if not node.name.startswith('_'):
                    localfn.setdefault(node.name, set()).add(name)
    if not localfn:
        r.ok('K2', '无可互查的本地公共函数名')
        return
    probs = []
    for p in _py_files():
        base = os.path.basename(p)
        src = _read(p)
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        bound = _bound_names(tree)
        star = [n.module for n in ast.walk(tree)
                if isinstance(n, ast.ImportFrom) and not n.level and n.module in mods
                and any(a.name == '*' for a in n.names)]
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Name):
                continue
            name = n.func.id
            if name not in localfn or name in bound:
                continue
            if any(name in _module_names(_read(mods[m])) for m in star):
                continue
            probs.append('%s:%d 调用了 %s（定义在 %s），但本文件没有导入它'
                         % (base, getattr(n, 'lineno', 0), name,
                            '/'.join(sorted(localfn[name]))))
    if probs:
        for x in probs:
            r.fail('K2', x + ' —— 语法合法但一跑就 NameError')
    else:
        r.ok('K2', '本地公共函数调用点全部有配套导入（%d 个名字互查）' % len(localfn))


# ---------------------------------------------------------------- K3
def _uses_atomic(src):
    """AST 判定「真的调用了原子写」—— 不能只做字符串匹配：
    check_code.py 自己的文档里就写着 write_data_js，纯文本匹配会把它算成写者。"""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = ast.unparse(node.func)
        if fn.endswith('write_data_js') or fn == 'os.replace':
            return True
    return False


def k3_atomic(r, verbose=False):
    """data.js 写者的双向对账 + 裸写检测。

    检测口径（唯一，别改）：detected = 源码文本含 `data.js` 且 AST 里真的调用了
    `os.replace` 或 `common.write_data_js`。用 AST 而不是字符串，是因为
    `check_code.py` 自己的文档里就写着这两个名字，纯文本匹配会把它算成写者。
    """
    detected = set()
    for p in _py_files():
        src = _read(p)
        if 'data.js' not in src:
            continue
        if _uses_atomic(src):
            detected.add(os.path.basename(p))

    reg = set(DATA_WRITERS)
    known = reg | set(NON_DATA_WRITERS)

    unknown = sorted(detected - known)
    missing = sorted(reg - detected)
    if unknown:
        r.fail('K3', '新 data.js 写者未登记 %d 个：%s —— 先确认用 write_data_js() 或 '
                     '`.tmp`+os.replace 再登记进 DATA_WRITERS；写的是别的文件则登记 NON_DATA_WRITERS'
                     % (len(unknown), '、'.join(unknown[:6]) + ('…' if len(unknown) > 6 else '')))
    if missing:
        r.fail('K3', '登记的写者盘上无「data.js + 原子写」证据 %d 个：%s —— 脚本被删要清登记，'
                     '否则是原子写被回退' % (len(missing), '、'.join(missing[:6]) + ('…' if len(missing) > 6 else '')))
    if not unknown and not missing:
        r.ok('K3', 'data.js 写者双向对账一致：登记 %d 个 / 盘上检出 %d 个 / 豁免 %d 个'
                    '（全部具备原子写证据）' % (len(reg), len(detected), len(NON_DATA_WRITERS)))
        if verbose:
            for m in sorted(reg):
                print('      %-30s ← 已登记' % m)
            for m in sorted(NON_DATA_WRITERS):
                print('      %-30s ← 豁免：%s' % (m, NON_DATA_WRITERS[m]))

    # 裸写检测：登记成员里若出现「目标是 data.js 的 open(...,'w') 且不带 tmp」→ FAIL
    naked = []
    for m in sorted(reg & detected):
        src = _read(os.path.join(HERE, m))
        if 'write_data_js' in src and m != 'common.py':
            if re.search(r'window\.DASHBOARD_DATA\s*=\s*[\'"]', src):
                naked.append('%s 同时调 write_data_js 又自己拼 data.js 头' % m)
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == 'open'):
                continue
            mode = None
            if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                mode = node.args[1].value
            for kw in node.keywords:
                if kw.arg == 'mode' and isinstance(kw.value, ast.Constant):
                    mode = kw.value.value
            if not mode or not (set(mode) & set('wax')):
                continue
            tgt = ast.unparse(node.args[0]) if node.args else ''
            if 'tmp' in tgt.lower():
                continue
            if re.search(r"data\.js|^DATA(_JS|_PATH)?$|^path$|^DATA$", tgt):
                naked.append('%s:%d open(%s, %r) 未走临时文件' % (m, node.lineno, tgt, mode))
    if naked:
        for x in naked:
            r.fail('K3', '非原子写 data.js：%s —— 进程被杀即 0 字节，全站白屏' % x)
    else:
        r.ok('K3', '未发现绕过临时文件的 data.js 裸写')

    k3b_json(r)


# 关键 JSON 状态文件：被杀不会白屏，但会变成**静默降级**——
# `_cal_factor()` 读到半截 JSON → 走 except → 用默认阈值继续跑，
# 「后验校准」这个功能从此安静地不生效。比白屏更难发现，所以同样要机器盯。
CRITICAL_JSON = (
    'stock_pool.json',
    'calibration_state.json',
    'calibration_log.json',
    'portfolio_curve.json',
    'strategy_feedback.json',
    'market_bench.json',
)


def _const_map(tree):
    """模块级「常量名 → 值表达式文本」，用来把 `open(LOG_FILE, 'w')` 还原成真实文件名。"""
    m = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            m[node.targets[0].id] = ast.unparse(node.value)
    return m


def k3b_json(r):
    """关键 JSON 的裸写扫描（全量 .py，不限登记表成员）。

    为什么单列：硬约束 11 只点了 `data.js` / `stock_pool.json`，于是 2026-10-23 一扫发现
    `calibration_state` / `calibration_log` / `portfolio_curve` / `strategy_feedback`
    共 5 处仍是裸 `open(...,'w')`（`track_calibration` 4 处 + `strategy_engine` 1 处）。
    规则本身不新，缺的是**覆盖面** —— 所以这里不按登记表扫，按「目标文件名」扫。
    常量要穿透：源码里写的是 `open(LOG_FILE, 'w')`，字面只有 `LOG_FILE`。
    """
    bad = []
    for p in _py_files():
        base = os.path.basename(p)
        src = _read(p)
        if not any(t in src for t in CRITICAL_JSON):
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        cmap = _const_map(tree)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == 'open' and node.args):
                continue
            mode = None
            if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                mode = node.args[1].value
            for kw in node.keywords:
                if kw.arg == 'mode' and isinstance(kw.value, ast.Constant):
                    mode = kw.value.value
            if not mode or not isinstance(mode, str) or not (set(mode) & set('wax')):
                continue
            tgt = ast.unparse(node.args[0])
            real = cmap.get(tgt, tgt) if isinstance(node.args[0], ast.Name) else tgt
            hit = [t for t in CRITICAL_JSON if t in real or t in tgt]
            if not hit:
                continue
            if 'tmp' in tgt.lower() or 'tmp' in real.lower():
                continue
            bad.append('%s:%d open(%s, %r) → %s 未走临时文件'
                       % (base, node.lineno, tgt, mode, hit[0]))
    if bad:
        for x in bad:
            r.fail('K3', '关键 JSON 非原子写：%s —— 被杀留半截，下游 except 后静默降级'
                         '（改用 common.write_json_atomic）' % x)
    else:
        r.ok('K3', '关键 JSON（%d 类）全部走原子写' % len(CRITICAL_JSON))


# ---------------------------------------------------------------- K4
def k4_timeout(r):
    bad = []
    for p in _py_files():
        try:
            tree = ast.parse(_read(p))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = ast.unparse(node.func)
            if fn not in NET_CALLS:
                continue
            if 'timeout' not in {k.arg for k in node.keywords}:
                bad.append('%s:%d %s(...) 未设 timeout' % (os.path.basename(p), node.lineno, fn))
    if bad:
        for x in bad:
            r.fail('K4', '%s —— 无超时的网络调用可能永久挂住，平台 90 分钟上限会杀掉整条链' % x)
    else:
        r.ok('K4', '直连网络调用全部显式设了 timeout（%d 类调用点）' % len(NET_CALLS))


# ---------------------------------------------------------------- K6
# 2026-11-30：K6 只该校「读路径」。写入目标（本任务自己要产出的字段）现在还不存在，
# 拿它下钻必然 FAIL —— 10:00 开盘精选新增 brief.picks 当天就撞了。带「写入/写到/字段」的
# 行属于产出契约，跳过（禁令语境仍由 NEG_RE 处理）。
WRITE_RE = re.compile(r'写入|写到|写进|产出|生成至|字段：|\.picks 数组')
NEG_RE = re.compile(r'严禁|禁止|不得|勿写|禁写|不写|别写|不可写|不要写'
                     r'|不再写|不要再写|已删|已删除|已从 data\.js 删除')
# R100z171：`不要再写 X` / `X 已删` 是比 `不要写` 更常见的写法，旧词表只认后者，
# 于是「已删节点」的说明句仍被当成「引用不存在路径」报 FAIL（本轮实测踩到）。
# 只影响「该行是否跳过」，不改变下钻判据。
PATH_RE = re.compile(r'(?<![\w.])([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*){1,4})(?![\w.])')


def _drill(D, parts):
    cur = D
    for k in parts:
        if isinstance(cur, list):
            cur = cur[0] if cur else None
            if not isinstance(cur, dict):
                return False
        if not isinstance(cur, dict) or k not in cur:
            return False
        cur = cur[k]
    return True


def k6_contract(r, verbose=False):
    """prompt 里的字段路径 → 对着 data.js 下钻。

    两条降噪规则（都是踩出来的，别删）：
      ① **整行否定语境**：`严禁写 panorama.kr/jp` 这类禁令里出现的路径不是「要读的路径」；
      ② **斜杠简写**：`panorama.kr/jp` 是「kr 和 jp 两项」的口语写法，路径本身只到 `panorama.kr`。
    跳掉这两类之后，剩下的命中都是真问题（本轮据此修掉周末 21:00 的 `panorama.us`）。
    """
    path = os.path.join(HERE, 'data.js')
    if not os.path.exists(path):
        r.warn('K6', 'data.js 不存在，跳过字段契约下钻')
        return
    src = _read(path)
    m = re.search(r'window\s*\.\s*DASHBOARD_DATA\s*=\s*(\{[\s\S]*\});?\s*$', src)
    if not m:
        r.fail('K6', 'data.js 里找不到 window.DASHBOARD_DATA，契约无基准可比')
        return
    try:
        D = json.loads(m.group(1))
    except Exception as e:
        r.fail('K6', 'data.js 不是合法 JSON（%s），契约无基准可比' % str(e)[:80])
        return
    top = set(D)
    try:
        con = sqlite3.connect(DB)
        rows = [(nm, pm or '') for nm, pm in con.execute(
            "select name,prompt from automations where prompt like '%run-python %' order by name")]
        con.close()
    except Exception as e:
        r.warn('K6', '读不到自动化库（%s），跳过字段契约下钻' % e)
        return

    total = bad_total = 0
    for nm, pm in rows:
        bad = []
        for mm in PATH_RE.finditer(pm):
            path_txt = mm.group(1)
            parts = path_txt.split('.')
            if parts[0] not in top:
                continue
            if pm[mm.end():mm.end() + 1] == '/':          # 斜杠简写
                continue
            ls = pm.rfind('\n', 0, mm.start()) + 1
            le = pm.find('\n', mm.end())
            line = pm[ls:(len(pm) if le < 0 else le)]
            if NEG_RE.search(line) or WRITE_RE.search(line):
                continue
            total += 1
            if not _drill(D, parts):
                bad.append((path_txt, line.strip()[:60]))
        for path_txt, line in bad:
            bad_total += 1
            r.fail('K6', '%s 里引用了不存在的路径 %s —— 该行：%s' % (nm, path_txt, line))
        if verbose:
            print('      %-28s 路径 %d 条' % (nm, total))
    if not bad_total:
        r.ok('K6', '7 份 prompt 的 %d 条字段路径全部能下钻到真实数据（已过滤禁令语境与斜杠简写）' % total)


# ---------------------------------------------------------------- K7
def k7_lock(r, verbose=False):
    """K7 工序锁覆盖：会写 data.js 的自动化必须持锁。

    R100z180 实撞：21:00 与 22:00 两条都没接 pipeline_lock —— 周日 21:00 预计 55-70 分钟、
    22:00 只隔 60 分钟，两条都对 data.js 做整份读-改-写，重叠即互相覆盖（对方刚落的整段
    字段被抹掉，症状是「某模块突然变回旧值」，日志里查不出谁干的）。16:00/19:30 早在
    24.27 就接了锁，周日这两条整条漏了 —— 因为「谁该持锁」一直只写在记忆里，没有判据。

    判据（宽进严出，只看「写不写」和「有没有 acquire/release」）：
      prompt 出现 `apply_narrative` 或「写回 … data.js」→ 必须同时出现
      `pipeline_lock.py acquire` 与 `pipeline_lock.py release`。
    """
    try:
        con = sqlite3.connect(DB)
        con.row_factory = sqlite3.Row
        rows = [(x['name'], x['prompt'] or '') for x in con.execute(
            "select name,prompt from automations where cwds like '%market dashboard%'")]
        con.close()
    except Exception as e:                                   # noqa: BLE001
        r.warn('K7', '读不到自动化库（%s），跳过工序锁覆盖检查' % e)
        return
    if not rows:
        r.warn('K7', '库里没有看板自动化，跳过工序锁覆盖检查')
        return

    bad, held = [], 0
    for nm, pm in rows:
        writes = ('apply_narrative' in pm) or bool(re.search(r'写回[^\n]{0,60}data\.js', pm))
        if not writes:
            continue
        has_a = 'pipeline_lock.py acquire' in pm
        has_r = 'pipeline_lock.py release' in pm
        if has_a and has_r:
            held += 1
            if verbose:
                print('      %-34s 持锁 ✓' % nm)
        else:
            bad.append('%s（acquire=%s / release=%s）' % (nm, '有' if has_a else '缺',
                                                        '有' if has_r else '缺'))
    for x in bad:
        r.fail('K7', '%s 会写 data.js 却没有完整工序锁 —— 与相邻任务重叠时整份覆盖，'
                     '字段会莫名变回旧值' % x)
    if not bad:
        r.ok('K7', '会写 data.js 的 %d 条自动化全部持锁（acquire + release 都在 prompt 里）' % held)


# ---------------------------------------------------------------- K5
def k5_dead(r, verbose=False):
    # 1) 引用语料：7 份 prompt + deploy.sh + 所有脚本源码
    refs = {}
    try:
        con = sqlite3.connect(DB)
        for (p,) in con.execute("select prompt from automations where prompt like '%run-python %'"):
            for m in re.finditer(r'([A-Za-z0-9_]+\.py)', p or ''):
                refs.setdefault(m.group(1), set()).add('prompt')
        con.close()
    except Exception as e:
        r.warn('K5', '读不到自动化库（%s），死脚本判定降级为「只比项目内引用」' % e)
    dep = os.path.join(HERE, 'deploy.sh')
    if os.path.exists(dep):
        for m in re.finditer(r'([A-Za-z0-9_]+\.py)', _read(dep)):
            refs.setdefault(m.group(1), set()).add('deploy.sh')
    for p in _py_files():
        s = _read(p)
        stem = os.path.splitext(os.path.basename(p))[0]
        for m in re.finditer(r'(?:^|\n)\s*(?:from\s+([A-Za-z0-9_]+)\s+import|import\s+([A-Za-z0-9_]+))',
                             s):
            mod = m.group(1) or m.group(2)
            if mod != stem:
                refs.setdefault(mod + '.py', set()).add('import')
        # 4) 被其它脚本「按文件名」调用（audit_pipeline._run_tool / subprocess 直接点名）
        #    这类接线既不写 import、也不进 prompt，K5 原来认不出来：把工具接进审计链当 G 闸门后
        #    仍被判「死脚本」，逼人往 DEAD_OK 里塞一句假话（它明明在链上）。
        #    只认「字符串字面量 + .py」这种强形式，避免散文里提一嘴就算引用（那会让 K5 失效）。
        for m in re.finditer(r'_run_tool\(\s*[\'"]([A-Za-z0-9_]+\.py)[\'"]', s):
            refs.setdefault(m.group(1), set()).add('run_tool')
        for m in re.finditer(r'subprocess\.\w+\(\s*[\[\(][^\]\)]{0,120}?'
                             r'[\'"]([A-Za-z0-9_]+\.py)[\'"]', s):
            refs.setdefault(m.group(1), set()).add('subprocess')

    dead = []
    for p in _py_files():
        b = os.path.basename(p)
        if b in refs or b in DEAD_OK:
            continue
        dead.append(b)
    if dead:
        for d in dead:
            r.warn('K5', '死脚本（无 prompt / deploy.sh / import 引用）：%s —— '
                         '接进链或加进 DEAD_OK 并写明用途' % d)
    else:
        r.ok('K5', '无未引用脚本（%d 个 .py，%d 个引用源）' % (len(_py_files()), len(refs)))
    if verbose:
        for k in sorted(refs):
            print('      %-32s ← %s' % (k, ','.join(sorted(refs[k]))))


# ---------------------------------------------------------------- K8
# 去噪哨兵（R100z205）。**这是唯一一条能发现「真消息被误删」的判据。**
#
# 为什么必须有（用户 2026-10-25 原话「让你优化没让你减少要闻深度」）：
#   `stock_news.NEWS_STATS_PAT` 被 `sweep_news.py` 反过来 import 去清洗「五节要闻」，
#   于是「两张表能不能合并」成了悬在要闻层头上的刀：合并当天，`sweep_news` 会静默
#   删掉 ETF 资金面、涨停潮、板块广度这类**真信号**，而 audit 的 G22 只查
#   「要闻里还有没有噪音」——删干净了它反而报 PASS。**没有任何闸门能发现少东西。**
#   同一天我还撞出第二类：把判断写宽了（`多只个股走强` 写在共用表里），
#   要闻层连「机器人概念午后拉升，多只个股走强」都吃掉。
#
# 判据是双向的，缺一半就没意义：
#   ① must_drop  个股层必须丢（40 条真实噪音标题，来自四轮清理的实测样本）
#   ② must_keep  个股层必须留（真公司消息；含四条被踩过的误杀边界）
#   ③ ashare_keep 要闻层（只过 NEWS_STATS_PAT）必须留 —— **专治「两层合并」**
# 任何一条不符 → FAIL，deploy.sh 阻断。
K8_MUST_DROP = (
    '56只股涨停 最大封单资金19.88亿元',
    '45只股上午收盘涨停(附股)',
    '10月23日A股涨跌停情况梳理',
    '汽车行业今日净流入资金9.64亿元，比亚迪获净买入',
    '主力动向：10月23日特大单净流入95.56亿元',
    '机械设备行业资金流入榜：三一重工等净流入资金居前',
    '今日盘中突破半年线个股',
    '107家公司获机构调研（附名单）',
    '北交所成交活跃股排行榜',
    'A股股票回购一览：149家公司实施回购',
    '10月14日盘前停复牌汇总',
    'A股收评：三大指数集体收涨',
    '午报｜沪指涨0.3% 创业板指走强',
    '盘前情报丨美股三大指数收涨',
    '公告避雷针：多家公司披露减持计划',
    '投资日历：下周关注这些大事',
    '10月23日盘后固定价格交易额9.15亿元',
    '45只A股筹码大换手（10月19日）',
    '晚间公告｜10月23日这些公告有看头',
    '10月22日早间新闻精选',
    '深沪北百元股数量达172只',
    '业绩潜力股名单来了',
    '筹码新动向：机构增仓这些股',
    '涨停股复盘：16股封单超亿元',
    '涨跌停统计：涨停家数创月内新高',
    # R100z280：炸板类只有**带统计主语**的才丢（单票炸板见 K8_MUST_KEEP ①b）
    '7只个股炸板 电力设备板块领跌',
    '炸板率升至32% 高位股集体退潮',
    '强势股追踪：5连阳个股曝光',
    '化工ETF汇添富(159093)标的指数涨超1%',
    '15只概念股低估值且大幅回调',
    '超4800只个股飘红',
    '人形机器人板块掀涨停潮',
    '昨日行情回顾：三大指数普涨',
    '两融余额缩水，杠杆资金大幅加仓165股',
    '多只个股逆市爆发',
    '券商评级观察：机构上调目标价',
    '10月22日早报｜今日值得关注的公司',
    '6只股获北向资金连续净买入',
    # ---- R100z207：跨标的盘点稿的典型标题（这类占 448 条，靠正则穷举做不到，
    #      真正的判据是 stock_news._drop_crossdup 的「同一标题挂 ≥3 只票且不含本公司名」。
    #      这里只放几条最典型的，用于防止「有人把 crossdup 判据删了/阈值改成 99」
    #      —— 那几条一旦回流，下面的样本会立刻 FAIL（它们单靠正则是抓不住的）。----
    '人形机器人概念涨1.46%，主力资金净流入这些股',
    'ChatGPT概念涨4.45%，主力资金净流入70股',
    '300296，三分钟直线涨停！两大板块，逆市大涨！',
    '龙虎榜动向：7股获机构及北向资金集体净买入',
    '168家公司预告前三季度业绩 124家预增',
    '003021，直线涨停！5天3板',
)

K8_MUST_KEEP = (
    # ① 公司自己的涨跌停动态（不是「N只股涨停」那种市场统计）
    '慕思股份连收3个涨停板',
    '天威视讯涨停走出2连板',
    # ①b R100z280：**单票炸板**是真事件，不是盘面统计——本站主线就是断板，
    #     旧表里的裸 `炸板` 把它当统计吃掉（实测 2026-10-29 删掉了下面这条）。
    #     这条样本锁住「炸板必须带统计主语才丢」：改回裸 `炸板` 立刻 FAIL。
    '自动化设备·襄阳轴承一字炸板',
    '中际旭创午后炸板 成交额破80亿元',
    # ② 立案 + 名单（名单类只丢括注形式，不能因「名单出炉」丢利空）
    '300198，被立案调查！机构龙虎榜抢筹名单出炉',
    # ③ 公司上榜 ≠ 排行榜栏目（`股榜` 会误杀「A股榜首」）
    '长鑫科技市值重回3万亿，再登A股榜首',
    # ④ 筹码集中度是公司消息（裸 `筹码集中` 会误杀）
    '星源材质：前十大流通股东换仓后筹码集中度提升',
    # ⑤ 栏目里的公司实质动作（业绩/定增/回购/中标…）
    '杉杉股份拟向海螺集团定增募资不超40亿元',
    '东百集团：终止收购江西东百100%股权',
    '宁德时代前三季度净利润同比增长36%',
    '贵州茅台：拟回购股份用于注销',
    '比亚迪10月新能源汽车销量同比增长21%',
    '中国平安获摩根大通增持H股',
    '立讯精密：签订重大合同 金额约23亿元',
    '中际旭创：1.6T光模块已批量出货',
    '【调研快报】立讯精密接待3家机构调研',
    '紫金矿业：拟收购海外金矿资产',
    '隆基绿能：BC二代组件量产进度符合预期',
    '赛力斯：8月销量同比增长',
    '工业富联涨停 成交额超50亿元',
    '爱尔眼科：三季度门诊量恢复至疫情前',
    '中国中免：海南离岛免税销售额环比回升',
)

# 要闻层必须留（只过共用表 NEWS_STATS_PAT）。这三类正是「个股层噪音、要闻层真信号」
K8_ASHARE_KEEP = (
    '超危漏洞叠加AI新政 软件板块涨停潮',
    '四家头部基金各出2亿自购 宽基ETF净流入1900亿',
    '沪指收复4100点 两市成交额重回2万亿',
    '证监会：扩大ETF互联互通标的范围',
    '央行开展5000亿元MLF操作 中标利率持平',
    '人形机器人概念午后拉升 多只个股走强',
    '机器人概念多股涨停 产业链公司密集披露订单',
    '三大指数集体收涨 创业板指涨超2%',
    '杠杆资金加仓 两融余额重返1.9万亿',
)


def _load_stock_news():
    """导入 stock_news 取词表与判定函数（不用 import 语句：避免 check_code 自身被 K2 审视）。"""
    import importlib.util
    p = os.path.join(HERE, 'stock_news.py')
    spec = importlib.util.spec_from_file_location('_k8_stock_news', p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def k8_noise_sentinel(r, verbose=False):
    try:
        sn = _load_stock_news()
    except Exception as e:
        r.fail('K8', '无法导入 stock_news 词表（%s）—— 哨兵失效等于没有哨兵' % e)
        return

    bad = []
    for t in K8_MUST_DROP:
        if not sn.is_stats_title(t):
            bad.append(('漏网（应丢未丢）', t))
    for t in K8_MUST_KEEP:
        if sn.is_stats_title(t):
            bad.append(('误杀（应留被丢）', t))
    for t in K8_ASHARE_KEEP:
        hit = [p.pattern for p in sn.NEWS_STATS_PAT if p.search(t)]
        if hit:
            bad.append(('要闻层被共用表误杀', t + ' ← ' + hit[0]))

    # R100z207：**跨标的去重是纯逻辑判据，正则样本测不到它** ——
    # 上面那些 must_drop 样本现在的正则也能抓到，所以把 `_drop_crossdup` 的阈值
    # 改成 99（等于关掉）它们照样 PASS（实测踩过）。这条单独构造假数据测函数本身：
    # 同一标题挂 3 只票、且不含任何一只的名字 → 必须删 3 条；
    # 标题里含自己名字的那只 → 必须留。
    try:
        fake = {
            'A': {'name': '甲公司', 'news': [{'title': '某公司签署战略合作协议'}]},
            'B': {'name': '乙公司', 'news': [{'title': '某公司签署战略合作协议'}]},
            'C': {'name': '丙公司', 'news': [{'title': '某公司签署战略合作协议'}]},
            'D': {'name': '丁公司', 'news': [{'title': '某公司签署战略合作协议'},
                                             {'title': '丁公司签署战略合作协议'}]},
        }
        n = sn._drop_crossdup(fake)
        left = sum(len(v.get('news') or []) for v in fake.values())
        # 「某公司签署战略合作协议」挂 4 只、且不含 A/B/C/D 任一名字 → 4 条全删；
        # 「丁公司签署战略合作协议」只挂 D 一只 → 留。所以是删 4 留 1。
        if n != 4 or left != 1:
            bad.append(('跨标的去重失效',
                        '期望删 4 留 1，实际删 %d 留 %d —— 检查 _drop_crossdup 的 min_stocks' %
                        (n, left)))
        if not any('丁公司签署战略合作协议' == x.get('title')
                   for x in (fake['D'].get('news') or [])):
            bad.append(('跨标的去重误杀', '标题含本公司名的条目被删了'))
    except Exception as e:
        bad.append(('跨标的去重无法自检', repr(e)))

    if bad:
        for kind, t in bad:
            r.fail('K8', '%s：%s' % (kind, t))
        r.fail('K8', '去噪哨兵 %d/%d 条不符 —— 改词表前先读 '
                     'stock_news.py 文件头「两层词表别合并」' %
               (len(bad), len(K8_MUST_DROP) + len(K8_MUST_KEEP) + len(K8_ASHARE_KEEP)))
    else:
        n = len(K8_MUST_DROP) + len(K8_MUST_KEEP) + len(K8_ASHARE_KEEP)
        r.ok('K8', '去噪哨兵 %d 条样本全部符合（丢弃 %d / 个股保留 %d / 要闻保留 %d）' %
             (n, len(K8_MUST_DROP), len(K8_MUST_KEEP), len(K8_ASHARE_KEEP)))
    if verbose:
        print('      NEWS_STATS_PAT %d 条 / NEWS_STOCK_ONLY %d 条' %
              (len(sn.NEWS_STATS_PAT), len(sn.NEWS_STOCK_ONLY)))


# ---------------------------------------------------------------- main
def k9_depth_guard(r, verbose=False):
    """K9 环比闸门自检 —— 专治「少东西没人发现」（R100z208，用户 2026-10-25 授权）。

    要防的事故（真实发生过）：池子轮换把 36 只标的连同弹窗公告一起带走，
    标的数 533 → 530（-0.6%），人眼盯着数字看不出来，是用户点开某只票才发现的。
    数量指标对「少 30 条」不敏感，对「少 30%」才敏感 —— 所以判断交给机器。

    这条闸门本身最容易失效的三种方式，逐个设卡：
      ① 函数还在，但 main 里没人调（重构时被摘掉）→ AST 查调用点
      ② 阈值被偷偷放松（10% 改成 90%）→ 查常量 + **注入式假数据**验证判定真的用了阈值
      ③ 拦下来还照写（`return` 丢了）→ 查 if breach 块内有无 Return
    外加一条顺序约束：基线必须在 merge_depth **之前**取，否则被就地删除的旧条目
    会把基线拉低，该报的断崖报不出来（本人 2026-10-25 实际踩过这个顺序）。
    """
    p = os.path.join(HERE, 'stock_news.py')
    try:
        src = open(p, encoding='utf-8').read()
        tree = ast.parse(src)
    except Exception as e:
        r.fail('K9', '无法解析 stock_news.py（%s）—— 深度闸门自检失效' % e)
        return

    bad = []

    # ① 必须挂在 main 的写盘路径上
    main_fn = next((n for n in tree.body
                    if isinstance(n, (ast.FunctionDef,)) and n.name == 'main'), None)
    if main_fn is None:
        bad.append('找不到 main()')
    else:
        names = {n.func.id for n in ast.walk(main_fn)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        if 'guard_ratio' not in names:
            bad.append('main() 没调用 guard_ratio —— 闸门被摘掉了（等于没有闸门）')
        # ③ 拦下必须 return，不能继续写盘
        ret_inside = False
        for n in ast.walk(main_fn):
            if isinstance(n, ast.If):
                th = n.test
                if (isinstance(th, ast.Name) and th.id == 'breach') or \
                   (isinstance(th, ast.UnaryOp) and isinstance(th.operand, ast.Name)
                        and th.operand.id == 'breach'):
                    if any(isinstance(x, ast.Return) for x in ast.walk(n)):
                        ret_inside = True
        if not ret_inside:
            bad.append('拦下分支里没有 return —— 会「报警照写盘」，等于没拦')

    # ② 阈值不许放松
    m = re.search(r'^RATIO_MAX_DROP\s*=\s*([\d.]+)', src, re.M)
    if not m:
        bad.append('找不到 RATIO_MAX_DROP 常量')
    elif float(m.group(1)) > 0.15:
        bad.append('RATIO_MAX_DROP=%s 被放松（> 0.15 等于关闸门）' % m.group(1))

    # 顺序：基线取在 merge_depth 之前
    i_base = src.find('base_stats = _sn_stats(old)')
    i_merge = src.find('merge_depth(D[\'stockNews\'], old)')
    if i_base < 0:
        bad.append('找不到 base_stats 基线取值')
    elif i_merge > 0 and i_base > i_merge:
        bad.append('基线取在 merge_depth 之后 —— merge 会就地删旧条目，基线偏低会漏报')

    # ④ 注入式假数据：判定本身必须正确（不是只验常量）
    try:
        sn = _load_stock_news()
        cases = [
            # (旧, 新, 期望是否拦, 说明)
            ({'news': 1000}, {'news': 890}, True, '-11% 应拦'),
            ({'news': 1000}, {'news': 910}, False, '-9% 应放'),
            ({'news': 1000}, {'news': 900}, False, '恰好 -10% 应放（「超过」才拦）'),
            ({'stocks': 20, 'news': 30, 'notices': 10},
             {'stocks': 2, 'news': 3, 'notices': 1}, False, '小基数（<50）不判'),
            ({'stocks': 545, 'news': 2205, 'notices': 783},
             {'stocks': 545, 'news': 1200, 'notices': 783}, True, '单项新闻掉 45% 必须拦'),
            ({'stocks': 545, 'news': 2205, 'notices': 783},
             {'stocks': 400, 'news': 2205, 'notices': 783}, True, '池子轮换少 145 只必须拦'),
        ]
        for old_d, new_d, want, label in cases:
            b, _rows = sn.guard_ratio(new_d, old_d)
            if bool(b) != want:
                bad.append('%s：期望%s，实际%s' % (label, '拦' if want else '放',
                                                 '拦' if b else '放'))
        # allow 通道
        b, _ = sn.guard_ratio({'news': 500}, {'news': 1000}, allow=True)
        if b:
            bad.append('--allow-drop 没生效（显式豁免通道断了）')
        # 反向自检：把阈值注入成 0.90，同一组数据必须放行
        #   —— 若这行也「拦」，说明判定写死了 0.10，常量是摆设
        b, _ = sn.guard_ratio({'news': 890}, {'news': 1000}, max_drop=0.90)
        if b:
            bad.append('max_drop 注入无效 —— 判定没用传入的阈值（写死了？）')
        # 双基线：峰值高于上次时，分母取峰值
        b, _ = sn.guard_ratio({'news': 800}, {'news': 840}, peak={'news': 1000})
        if not b:
            bad.append('五日峰基线失效 —— 慢速流失（每天 -7%）会一路漏过去')
    except Exception as e:
        bad.append('假数据自检无法运行（%r）' % e)

    if bad:
        for x in bad:
            r.fail('K9', x)
        r.fail('K9', '环比闸门 %d 项不符 —— 它是唯一能自动发现「池子轮换把内容带走」的'
                     '机制，别关' % len(bad))
    else:
        r.ok('K9', '环比闸门自检通过（三项指标 / 双基线 / 拦截不写盘 / 6 组假数据 + '
                   'allow 豁免 + 阈值注入）')
    if verbose:
        print('      RATIO_MAX_DROP=%s  RATIO_MIN_BASE=%s  RATIO_PEAK_N=%s'
              % (m.group(1) if m else '?',
                 (re.search(r'^RATIO_MIN_BASE\s*=\s*(\d+)', src, re.M) or [None, '?'])[1],
                 (re.search(r'^RATIO_PEAK_N\s*=\s*(\d+)', src, re.M) or [None, '?'])[1]))


# ---------------------------------------------------------------- K10
def _extract_js_fn(html, name):
    """从 index.html 抽出一个具名函数（括号配平，跳过字符串 / 模板串 / 注释 / 正则）。

    为什么不硬编码一份副本：副本会腐化 —— 改了 index.html 忘了改副本，闸门测的是尸体。
    为什么不 eval 整块 <script>：30 万字符里全是 DOM 初始化，eval 直接炸。
    """
    m = re.search(r'\bfunction\s+' + re.escape(name) + r'\s*\(', html)
    if not m:
        return None
    i = html.find('{', m.end())
    if i < 0:
        return None
    depth, j, n, prev = 0, i, len(html), ''
    while j < n:
        c = html[j]
        if c in ('"', "'", '`'):
            q, j = c, j + 1
            while j < n:
                if html[j] == '\\':
                    j += 2
                    continue
                if html[j] == q:
                    break
                j += 1
        elif c == '/' and j + 1 < n and html[j + 1] == '/':
            j = html.find('\n', j)
            if j < 0:
                return None
        elif c == '/' and j + 1 < n and html[j + 1] == '*':
            e = html.find('*/', j + 2)
            if e < 0:
                return None
            j = e + 1
        elif c == '/' and prev in '(,=:[!&|?{};':
            j += 1
            while j < n:
                if html[j] == '\\':
                    j += 2
                    continue
                if html[j] == '[':
                    while j < n and html[j] != ']':
                        j += 1
                if html[j] == '/':
                    break
                j += 1
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return html[m.start():j + 1]
        if not c.isspace():
            prev = c
        j += 1
    return None


def _find_node():
    """找 node：PATH 优先，再兜底受管二进制（自动化环境 PATH 常常不全，deploy.sh 里同理）。"""
    cands = ['node']
    cands += sorted(glob.glob(os.path.expanduser(
        '~/.workbuddy/binaries/node/versions/*/bin/node')))
    cands += sorted(glob.glob('/Users/loccco/.nvm/versions/node/*/bin/node'))
    for c in cands:
        try:
            subprocess.run([c, '--version'], capture_output=True, timeout=8, check=True)
            return c
        except Exception:
            continue
    return None


def k10_news_order(r, verbose=False):
    """K10 消息面顺序与口径自检（R100z210，用户 2026-10-25「不要每次等我确认」授权）。

    要防的事故（R100z209 刚修完，最怕下一次重构又退回去，而且退回去**页面看起来还在**）：
      ① `stock_news.py` 的 `rank()` 是**选取**排序（方向性 bull→bear→neutral 在前），
         **不是展示排序** —— 落盘前漏了重排，弹窗就是「20:06 → 20:58 → 21:25 → 17:16」；
      ② `merge_depth()` 把补回的旧条目 **append 到末尾** —— 它负责「不少」，不负责「有序」；
      ③ 三段顺序（公告 → 新闻 → 板块）被改回平铺；
      ④ 口径判定从「净差」退回「票数多数」—— 这条最阴：绝大多数场景结果一样，
         只有「中性条目占多数」时才不同（冰山冷热 利好2/利空1/中性8 会被判成利好口径）。

    四组检查，前两组看数据、第三组看结构、第四组**用假数据跑真函数**：
      A 数据层源码 —— `merge_depth` / `fetch_stock_news` 里必须有 reverse 排序归一
      B 真数据结果 —— `data.js` 里每只标的的 news/notices 必须严格非增（查结果，不查代码）
      C 前端结构   —— `faceVerdict` 存在且被调用、三段字面量顺序、三处按时间倒序
      D 口径语义   —— node 跑 12 组假数据（node 缺失降级 WARN：查不了 ≠ 有问题，不该拦部署）

    ★ 为什么口径要抽成独立函数 `faceVerdict`：闸门没法测埋在渲染函数里的 if 链。
      抽出纯函数后可以做**故障注入**（实测：退回票数多数拦 3 组 / 净差门槛放松拦 2 组 /
      消费 tieBreak 拦 1 组 / 一律中性拦 7 组）。**没做过故障注入的闸门等于没做。**
    """
    bad = []
    n_stocks = 0        # B 组查了多少只标的（成功消息里要报出总数，否则是抽样不是全量）

    # ---- A 数据层源码：排序归一不许丢
    #   ⚠️ 判据要匹配**语义**而不是**形状**：`merge_depth` 用一层 for 遍历
    #   (('news','time'), ('notices','date')) 两个字段，一次 sorted(reverse=True) 就覆盖两处。
    #   首版数「reverse=True 出现次数 >= 2」→ 真代码只有 1 处 → 误报。
    #   正确判据：有 reverse 归一 + 两个字段名都出现在函数体里。
    #   真正防「只给 news 排、忘了 notices」的是 B 组（真数据全量倒序），这里只防「整段被删」。
    sp = os.path.join(HERE, 'stock_news.py')
    if not os.path.exists(sp):
        r.fail('K10', 'stock_news.py 不存在 —— 消息面顺序无生产者，闸门失效')
        return
    ssrc = _read(sp)
    try:
        stree = ast.parse(ssrc)
    except Exception as e:
        r.fail('K10', 'stock_news.py 语法错（%s），无法自检' % str(e)[:60])
        return
    #   fields 是「必须出现的字段名字面量」：merge_depth 里要覆盖 news 与 notices 两个键；
    #   fetch_stock_news 里排的是变量 picked（不是字典键），所以不要求字段名，只要求 reverse 归一。
    for fname, fields in (('merge_depth', ('news', 'notices')),
                          ('fetch_stock_news', ())):
        fn = next((n for n in ast.walk(stree)
                   if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and n.name == fname), None)
        if fn is None:
            bad.append('%s() 不见了 —— 没有它就没人做排序归一' % fname)
            continue
        seg = ast.get_source_segment(ssrc, fn) or ''
        if not re.search(r'reverse\s*=\s*True', seg):
            bad.append('%s() 里没有 reverse=True 排序 —— 选取排序（rank）会直接进展示，'
                       '弹窗时间会乱' % fname)
            continue
        missing = [f for f in fields if ("'%s'" % f) not in seg and ('"%s"' % f) not in seg]
        if missing:
            bad.append('%s() 里没出现字段 %s —— 排序归一没覆盖它'
                       % (fname, '/'.join(missing)))

    # ---- B 真数据结果：每只标的必须严格非增
    dp = os.path.join(HERE, 'data.js')
    if not os.path.exists(dp):
        r.warn('K10', 'data.js 不存在，跳过倒序结果校验')
    else:
        m = re.search(r'window\s*\.\s*DASHBOARD_DATA\s*=\s*(\{[\s\S]*\});?\s*$', _read(dp))
        if not m:
            bad.append('data.js 里找不到 window.DASHBOARD_DATA')
        else:
            try:
                D = json.loads(m.group(1))
            except Exception as e:
                bad.append('data.js 不是合法 JSON（%s）' % str(e)[:60])
                D = None
            if D is not None:
                sn = D.get('stockNews') or {}
                n_stocks = len(sn)
                n_bad, samples = 0, []
                for code, v in sn.items():
                    if not isinstance(v, dict):
                        continue
                    for field, key in (('news', 'time'), ('notices', 'date')):
                        lst = v.get(field) or []
                        ks = [str(x.get(key) or '') for x in lst if isinstance(x, dict)]
                        if ks != sorted(ks, reverse=True):
                            n_bad += 1
                            if len(samples) < 3:
                                samples.append('%s.%s %s' % (code, field, ks[:4]))
                if n_bad:
                    bad.append('data.js 里 %d 个数组没有严格倒序（共 %d 只标的）—— '
                               '例：%s；用 stock_news.py 重跑或一次性重排'
                               % (n_bad, len(sn), '；'.join(samples)))
                elif verbose:
                    print('      stockNews %d 只标的，news/notices 全部严格倒序' % len(sn))

    # ---- C 前端结构：三段顺序 + 排序调用 + 口径函数被调用
    hp = os.path.join(HERE, 'index.html')
    if not os.path.exists(hp):
        bad.append('index.html 不存在')
    else:
        html = _read(hp)
        if 'function faceVerdict(' not in html:
            bad.append('找不到 faceVerdict() —— 口径判定被内联回渲染函数，闸门再也测不到它'
                       '（K10 的 D 组依赖它独立存在）')
        body = _extract_js_fn(html, 'newsFaceBlock')
        if not body:
            bad.append('找不到 newsFaceBlock() —— 消息面渲染入口被改名或删除')
        else:
            if 'faceVerdict(nB, nE' not in body:
                bad.append('newsFaceBlock 没有调用 faceVerdict —— 口径判定被绕开了')
            if '[notices, news, sector]' not in body:
                bad.append('三段字面量 [notices, news, sector] 不在 —— '
                           '公告→新闻→板块的顺序被改（若是有意重构，同步更新 K10）')
            n_sort = body.count('.sort(snByTsDesc)')
            if n_sort < 3:
                bad.append('newsFaceBlock 里按时间倒序只有 %d 处（需 3：公告/新闻/板块各一）'
                           % n_sort)
        # ⑤ story 里的【个股消息】段**不许丢弃**（R100z210 实撞）：
        #   上一轮为了「剔除空的个股消息区块」，把 story 里同一标签的段也 return 掉了 ——
        #   全库 56 条、每段 30-80 字的真实小作文随之消失，正是用户明令禁止的「以减内容为代价」。
        #   用户说的「空」指的是 UI 里由要闻 impacts 拼出来的假区块，与 story 段是两回事。
        for m_drop in re.finditer(
                r"dbStoryParaKind\s*\(\s*p\s*\)\s*===\s*'stock'\s*\)\s*\{?\s*return", html):
            line = html[:m_drop.start()].count('\n') + 1
            bad.append('index.html:%d 把 story 的【个股消息】段丢弃了 —— '
                       '那是真实内容（全库 56 条、每段 30-80 字），'
                       '应归入「个股新闻」组（kind:news + ts:0）而不是 return' % line)
        # ⑥ 反向兜底：⑤ 只拦「写成同一条 return」；若有人改成 filter 掉、或整块删掉
        #   extra.push，⑤ 一条都拦不到（正则匹配的是形状）。所以这里改问正向语义：
        #   **两个消息面渲染入口都得真的把 story 段输出出来，且按 isStk 归到新闻组**。
        #   注意 `openDbModal` 里变量名是 isStk2 —— 判据用 `isStk` 前缀，两种命名都覆盖。
        for fn_name in ('stkNewsHtml', 'openDbModal'):
            fbody = _extract_js_fn(html, fn_name)
            if not fbody:
                bad.append('%s() 抽取失败或不存在 —— 该入口的 story 段渲染无法自检（K10 ⑥）'
                           % fn_name)
            elif 'dbStoryParaHtml(' not in fbody:
                bad.append('%s() 没调用 dbStoryParaHtml —— story 里的段落被整块删了；'
                           '「删 UI 假区块」不等于「删真实段落」（全库 56 条）' % fn_name)
            elif 'isStk' not in fbody:
                bad.append('%s() 没给 story 段分派 kind（isStk 缺失）—— '
                           '它会掉出 公告/新闻/板块 三段结构' % fn_name)

    # ---- D 口径语义：用假数据跑真函数（node 缺失只降级，不阻断）
    CASES = [
        (2, 1, '', 'neutral', '冰山冷热反例 2:1（8 条中性）→ 中性'),
        (0, 0, 'bull', 'neutral', '全中性不消费 tieBreak'),
        (0, 0, '', 'neutral', '全中性 → 中性'),
        (3, 0, '', 'bull', '净差 3 → 利好'),
        (2, 0, '', 'bull', '小样本 2:0 → 利好'),
        (1, 0, '', 'bull', '单条利好 → 利好'),
        (0, 1, '', 'bear', '单条利空 → 利空'),
        (2, 2, '', 'neutral', '贴脸 2:2 无 AI 判定 → 中性'),
        (2, 2, 'bull', 'bull', '贴脸 2:2 有 AI 判定 → 沿用'),
        (1, 1, 'bear', 'bear', '贴脸 1:1 有 AI 判定 → 沿用'),
        (4, 3, '', 'neutral', '净差 1 且 m=7 → 贴脸 → 中性'),
        (5, 3, '', 'bull', '净差 2 → 利好'),
    ]
    if os.path.exists(hp):
        fn_src = _extract_js_fn(_read(hp), 'faceVerdict')
        node = _find_node()
        if not fn_src:
            pass  # 上面 C 组已经报过，不重复
        elif not node:
            r.warn('K10', '找不到 node，口径语义测试跳过（12 组假数据未跑）—— '
                          '这不是「没问题」，是「查不了」')
        else:
            js = fn_src + '\nvar C=' + json.dumps(
                [[a, b, c, d, e] for a, b, c, d, e in CASES], ensure_ascii=False) + '''
var bad = [];
C.forEach(function (x) {
  var got = faceVerdict(x[0], x[1], x[2]);
  if (got !== x[3]) bad.push(x[4] + '：期望 ' + x[3] + '，实际 ' + got);
});
if (bad.length) { console.log('BAD'); bad.forEach(function (b) { console.log('  ' + b); }); }
else console.log('OK');
'''
            # R100z285：原来 mkstemp + finally unlink —— 沙箱把 unlink 接管成「移到废纸篓」，
            # 于是**每跑一次 check_code 就多一个垃圾**。固定路径 + 覆盖写 + 永不删除。
            tmp = os.path.join(tempfile.gettempdir(), 'mdashboard_k10_tape_check.js')
            try:
                with open(tmp, 'w', encoding='utf-8') as f:
                    f.write(js)
                pr = subprocess.run([node, tmp], capture_output=True, text=True, timeout=30)
                out = (pr.stdout or '') + (pr.stderr or '')
                if 'OK' not in out:
                    for line in [x.strip() for x in out.split('\n') if x.strip()]:
                        if line not in ('BAD',):
                            bad.append('口径语义 %s' % line)
                    if not any('口径语义' in b for b in bad):
                        bad.append('口径语义测试异常退出：%s' % out.strip()[:120])
            except Exception as e:
                bad.append('口径语义测试跑不起来（%r）' % (e,))

    if bad:
        for x in bad:
            r.fail('K10', x)
        r.fail('K10', '消息面顺序/口径 %d 项不符 —— 这类退步**页面看起来还在**，'
                      '只是顺序乱、口径错，肉眼很难发现，别关这条闸门' % len(bad))
    else:
        r.ok('K10', '消息面顺序与口径自检通过（源码排序归一 / %d 只标的严格倒序 / '
                    '三段顺序+三处倒序 / 12 组口径语义）' % n_stocks)


def k12_earnings_scope(r, verbose=False):
    """K12 业绩不得参与方向判定（R100z276）。

    用户口径（2026-10-29 原话）：「关于业绩的公告、预公告不用管，就算是亏的 A 股
    也可能利空落地开始涨，所以不看业绩炒股」。

    为什么需要这道闸：这条口径被**三处**实现分别执行过，且互不知情 ——
      ① `stock_risk_blacklist`（硬风险黑名单，已删 dims.loss）
      ② `check_duanban.NOTICE_*_KW` + `classify_earnings`（断板池个股打标）
      ③ `stock_news.NEWS_*_PAIRS`（消息面净差）
    只改 ①，②③ 仍会把「预亏」标成 bear：个股级×2 权重、观察池排末位、
    probability −2、消息面净差被拉负 —— 页面看起来一切正常，只是把用户
    明确否掉的口径反向执行了一遍。这类「在同一件事上写三份口径」正是
    旧 bug 的形态，所以用闸门把它们钉在一起。

    判据两组，**双向**：
      A 业绩不许回来：公告词表/新闻词对里不得再出现业绩词；`classify_earnings`
        不许被重新定义（有人加回来必被这一步抓住）；
      B 真事件不许被顺手删：摘词时容易连坐，「终止收购」「立案」「减持」这些
        确定性利空必须仍判 bear（实测这三类是 000700/002249 等票唯一的看空依据）。
    """
    import importlib.util
    bad = []

    def _load(fname, alias):
        spec = importlib.util.spec_from_file_location(alias, os.path.join(HERE, fname))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    try:
        cd = _load('check_duanban.py', '_k12_cd')
        sn = _load('stock_news.py', '_k12_sn')
    except Exception as e:                                   # noqa: BLE001
        r.fail('K12', '无法载入 check_duanban.py / stock_news.py（%s）—— 业绩口径自检失效' % e)
        return

    # ---- A 业绩不许回来
    EPS_WORDS = ('预亏', '业绩预减', '业绩快亏', '下调业绩', '下修业绩', '预增', '业绩预增')
    for name in ('NOTICE_BEAR_KW', 'NOTICE_BULL_KW'):
        kw = tuple(getattr(cd, name, ()) or ())
        hit = [w for w in EPS_WORDS if w in kw]
        if hit:
            bad.append('%s 里又有业绩词 %s —— 业绩不参与方向判定（R100z276）' % (name, hit))
    for name in ('NEWS_BEAR_PAIRS', 'NEWS_BULL_PAIRS'):
        prs = tuple(getattr(sn, name, ()) or ())
        hit = [a for a, _b in prs if a in EPS_WORDS or a == '下滑']
        if hit:
            bad.append('%s 里又有业绩词对 %s —— 公告与新闻两侧必须同时摘' % (name, hit))
    if hasattr(cd, 'classify_earnings'):
        bad.append('classify_earnings() 又被定义了 —— 数值方向判业绩已被用户否掉，'
                   '留着它等于留了一条绕过词表的后门')

    # ---- 行为验证：业绩标题必须判 None（光看词表不够，防有人换个写法绕过）
    EPS_TITLES = (
        '关于2026年前三季度业绩预亏的公告',
        '2026年第三季度报告（净利润同比下降70.58%）',
        '2026年半年度业绩预增公告',
        '关于2026年度业绩预告的公告',
    )
    for t in EPS_TITLES:
        got = cd.classify_notice(t)
        if got is not None:
            bad.append('业绩标题被判成 %r：%s —— 应恒为 None' % (got, t[:28]))

    # ---- B 真事件不许被顺手删（摘业绩时最容易被连坐）
    REAL_BEAR = (
        ('关于终止收购杭州快灵光电科技有限公司的公告', '终止收购'),
        ('关于收到中国证监会立案告知书的公告', '立案'),
        ('关于持股5%以上股东减持股份的公告', '减持'),
    )
    for t, why in REAL_BEAR:
        if cd.classify_notice(t) != 'bear':
            bad.append('「%s」类确定性利空不再判 bear（%r）—— 摘业绩词时把它连坐删掉了'
                       % (why, cd.classify_notice(t)))

    if bad:
        for m in bad:
            r.fail('K12', m)
    else:
        r.ok('K12', '业绩不参与方向判定（公告词表/新闻词对双向清零、classify_earnings 已退役、'
                    '%d 条业绩标题恒 None）；终止收购·立案·减持仍判 bear'
             % len(EPS_TITLES))


def k13_gate_readable(r, verbose=False):
    """K13 审计结论必须「不依赖退出码」、且「下游真会读」。

    R100z284 实撞（2026-10-30 07:00 自动化日志）：
        python3 audit_pipeline.py 2>&1 | tail -30; echo "AUDIT_RC=$?"
    这一轮实际 `FAIL=1`（G29：600006 东风汽车→东风股份 简称没同步），日志里却印着
    `AUDIT_RC=0` —— **`$?` 拿到的是 tail 的退出码**。10:00 那条换成 `${PIPESTATUS[0]}`
    也一样是空字符串，因为自动化跑在 sh 不是 bash（PIPESTATUS 是 bash 专有）。

    两件事同时成立才会出事故：
      ① 判据只有退出码这一条通道（一进管道就丢）；
      ② 丢了自己也没察觉（日志里看着是 0）。
    于是「FAIL 了但记成 success」这一整类问题都没有症状，只有翻代码才能发现。

    修法不是教模型写对命令（它每次自由拼，教不完），而是让结论**活在输出正文里**：
    `audit_pipeline.py` 末尾固定打印 `AUDIT_GATE=PASS|FAIL PASS=.. WARN=.. FAIL=..`，
    一进管道也能被 tail 带出来；看不到这一行，就说明审计根本没跑完。

    判据（产出端 + 消费端，缺一头就是半成品）：
      a) audit_pipeline.py 里真的构造了 AUDIT_GATE 行并 print 出来；
      b) 每条会跑审计的自动化 prompt 都点名 `AUDIT_GATE`（否则模型仍只盯退出码）；
      c) 这些 prompt 必须把 refresh_stamp / sync_names 放在审计**之前**——
         这两步 deploy.sh 里本来就有，模型单独跑审计时却常常漏，于是每天必撞一次
         G28（页头时间戳落后）/ G29（简称是旧的），白跑一轮再审。
    """
    bad = []
    ap = os.path.join(HERE, 'audit_pipeline.py')
    try:
        s = open(ap, encoding='utf-8').read()
        tree = ast.parse(s)
    except OSError as e:                                     # noqa: BLE001
        r.warn('K13', '读不到 audit_pipeline.py（%s），跳过结论行校验' % e)
        return
    except SyntaxError as e:                                 # noqa: BLE001
        r.fail('K13', 'audit_pipeline.py 语法错误（%s），审计根本跑不起来' % e)
        return

    # 判据走 AST，不走正则：注释掉的行不进语法树。
    # R100z282 的教训——正则会被 `<!-- 接 bindDrag(dei,2) -->` 骗过；审计脚本这边同理，
    # 把 gate_line 注释掉、只在注释里留一句 `AUDIT_GATE=%s` 就能让文本匹配变绿。
    has_assign, has_print = False, False
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == 'gate_line' for t in node.targets):
            for sub in ast.walk(node.value):
                if (isinstance(sub, ast.Constant) and isinstance(sub.value, str)
                        and sub.value.startswith('AUDIT_GATE=')):
                    has_assign = True
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == 'print' and 'gate_line' in ast.dump(node)):
            has_print = True
    if not has_assign:
        bad.append('audit_pipeline.py 不再构造 AUDIT_GATE 行——结论又只剩退出码一条通道，'
                   '一旦进了 `| tail` 就永久是 0（R100z284）')
    if not has_print:
        bad.append('AUDIT_GATE 行构造了却没打印——下游读不到等于没有')

    try:
        con = sqlite3.connect(DB)
        con.row_factory = sqlite3.Row
        rows = [(x['name'], x['prompt'] or '') for x in con.execute(
            "select name,prompt from automations where cwds like '%market dashboard%'")]
        con.close()
    except Exception as e:                                   # noqa: BLE001
        r.warn('K13', '读不到自动化库（%s），跳过消费端校验' % e)
        rows = []

    readers = 0
    for nm, pm in rows:
        if 'audit_pipeline' not in pm:
            continue
        readers += 1
        if 'AUDIT_GATE' not in pm:
            bad.append('%s：prompt 里没提 AUDIT_GATE —— 模型仍会去读 `$?`，'
                       '而 `| tail` 后面的 `$?` 恒 0（R100z284）' % nm)
        for tool, why in (('refresh_stamp', '页头时间戳 G28'),
                          ('sync_names', '个股简称 G29')):
            if tool not in pm:
                bad.append('%s：prompt 里没有 %s —— 审计前没先修%s，'
                           '每天必白跑一轮「FAIL→修→再审」' % (nm, tool, why))

    if bad:
        for m in bad:
            r.fail('K13', m)
    else:
        r.ok('K13', '审计结论走 AUDIT_GATE 行（不依赖退出码）；%d 条会跑审计的自动化都点名了'
                    '该行，且 refresh_stamp/sync_names 前置在审计之前' % readers)


def k14_no_bare_delete(r, verbose=False):
    """K14 全项目不得出现「裸删除」调用（R100z285）。

    要防的事故（2026-10-30，用户截图废纸篓里 13 个 722KB 的 `_probe_shrink_*.html`）：
    自动化沙箱把 `os.remove` / `os.unlink` / `shutil.rmtree` 接管成「移到废纸篓」
    （`safeDeleteEvents: {operation: "trash"}`）——**既不报错、也不真删**。
    于是「写临时文件再删」这种最平常的写法，在自动化里就是垃圾制造机；
    而本机 shell 跑同一份代码完全正常，肉眼根本复现不了。

    正确形态（三种，按场景选）：
      · 临时文件 → **固定路径 + 覆盖写 + 永不删除**，幂等靠内容而不是唯一文件名；
      · 要释放空间 → `os.truncate(path, 0)`（`common.purge_tmp` / `kline_cache._purge_cache_file`）；
      · 要留档 → `os.replace` 到固定槽位，覆盖不增长（`pipeline_lock` 的 `.released`/`.stale`）。

    判据走 AST：只认 `ast.Call`，注释和字符串里的字面量不算 —— 字符串型判据会被
    自己写的「为什么不能这么写」说明文字骗成假绿（R100z282 的教训）。
    """
    banned = {'os.remove', 'os.unlink', 'shutil.rmtree', 'os.rmdir'}
    bad, scanned = [], 0
    for path in sorted(glob.glob(os.path.join(HERE, '*.py'))):
        fn = os.path.basename(path)
        try:
            tree = ast.parse(open(path, encoding='utf-8').read())
        except OSError as e:
            r.fail('K14', '%s 读不了（%s）—— 没法确认它是否在裸删除' % (fn, e))
            continue
        except SyntaxError as e:
            r.fail('K14', '%s 语法错误（%s）' % (fn, e))
            continue
        scanned += 1
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            name = ''
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
                name = '%s.%s' % (f.value.id, f.attr)
            if name in banned:
                bad.append('%s:%d 在调 %s()' % (fn, node.lineno, name))

    if bad:
        for m in bad[:10]:
            r.fail('K14', m)
        r.fail('K14', '裸删除 %d 处 —— 沙箱会把它变成「移到废纸篓」，每跑一次多一份垃圾，'
                      '而本机测不出来。改固定路径+覆盖写+永不删除，或 os.truncate(p, 0)'
                      '（R100z285）' % len(bad))
    else:
        r.ok('K14', '全项目无裸删除（扫 %d 个 .py）：临时文件一律固定路径+覆盖写，'
                    '要释放空间走 truncate 归零' % scanned)


def k15_selftest(r, verbose=False):
    """K15 检查器自检：`check_narrative.py --only` 必须真的收窄、且不是「匹配一切」（R100z292）。

    要防的事故（2026-11-02 实撞，静默漏检约两周）：
        `--only` 的实现是**无条件**给参数补一个「.」再 `label.startswith(only)`。
        带点的前缀（`ashare.` / `us.` / `aiPrediction.`）没事，但**顶层单标签字段本身不带点**：
        `--only openOutlook` 于是搜的是 `"openOutlook."` → 恒 False → 一条都不匹配，
        脚本报「0 处过短 / 0 处超上限」，看着比全量还干净；实测该字段 1683 字、超上限 1033。
        危害的形状是：**检查器坏了不报错，只安静地变绿**。这一整类问题没有任何症状，
        只能靠「拿一个已知存在的字段去问它」才能发现。

    判据（正负双向，缺一个方向都自欺）：
      a) 正向：`--only openOutlook` 的受检数 > 0，且表里**真有** openOutlook 这一行
         （只判 >0 会被 `deduce` 兜底骗过 —— deduce 恒受检，任何前缀都能凑出非零）；
      b) 收窄：该次受检数**严格小于**全量受检数（否则等于 `--only` 被当成「全查」）；
      c) 负向：该次结果里不得出现 `ashare.` / `aiPrediction.` 的行（否则收窄是假的）。

    为什么不直接 import 函数来测：`wanted()` 是 main() 里的闭包，坏就坏在 CLI 参数这条路径上，
    单测函数体会漏掉「参数怎么进来」这一段 —— 而那正是出事的地方。
    """
    script = os.path.join(HERE, 'check_narrative.py')
    if not os.path.exists(script):
        r.warn('K15', '找不到 check_narrative.py，跳过检查器自检')
        return

    def run(args):
        try:
            p = subprocess.run([sys.executable, script] + args, cwd=HERE,
                               capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            return None, '超时 300s'
        return p.stdout + p.stderr, None

    def field_count(out):
        m = re.search(r'\[G16\] 叙事字数：(\d+) 处受检', out)
        return int(m.group(1)) if m else None

    out_only, err = run(['--only', 'openOutlook', '--table'])
    if err:
        r.fail('K15', '`--only openOutlook` 跑不起来（%s）—— 检查器先坏了，'
                      '后面所有字数结论都不可信' % err)
        return
    out_all, err2 = run(['--table'])
    if err2:
        r.fail('K15', '全量跑 `check_narrative.py --table` 失败（%s）' % err2)
        return

    n_only, n_all = field_count(out_only), field_count(out_all)
    if n_only is None:
        # 解析不到「N 处受检」说明输出格式变了：自检本身失效，必须喊出来而不是静默跳过
        r.fail('K15', '解析不到 check_narrative.py 的「N 处受检」行 —— 输出格式变了，'
                      '自检已失效（改格式时同步改这里，否则这道闸门变成摆设）')
        return
    if n_all is None:
        r.fail('K15', '全量跑的输出里没有「N 处受检」行')
        return

    bad = []
    has_row = bool(re.search(r'(?m)^\s{2}openOutlook\s+\d+\s+\d+\s+\S+\s+(SHORT|OVER|NEAR|ok)', out_only))
    if not has_row:
        bad.append('`--only openOutlook` 的实测表里没有 openOutlook 这一行——'
                   '要么字段不在 data.js（K6 会报），要么 **--only 又恒不匹配了**（R100z292 原样复发）')
    if n_only <= 0:
        bad.append('`--only openOutlook` 受检 0 处，恒不匹配')
    if n_all and n_only >= n_all:
        bad.append('`--only openOutlook` 受检 %d 处 ≥ 全量 %d 处 —— --only 等于没写，'
                   '收窄失效（所有「只查这一块」的结论都不成立）' % (n_only, n_all))
    leaked = re.findall(r'(?m)^\s{2}((?:ashare|aiPrediction)\.\S+)\s+\d+', out_only)
    if leaked:
        bad.append('`--only openOutlook` 的结果里混入了 %d 条其它前缀的字段（如 %s）—— '
                   '收窄是假的' % (len(leaked), leaked[0]))

    if bad:
        for m in bad:
            r.fail('K15', m)
    else:
        if verbose:
            print('[K15] --only openOutlook 受检 %d 处 / 全量 %d 处，表内确含 openOutlook' % (n_only, n_all))
        r.ok('K15', '检查器自检通过：`--only openOutlook` 受检 %d 处（全量 %d 处）、表内确含该字段、'
                    '无其它前缀混入 —— --only 的收窄是真的在收窄' % (n_only, n_all))


def k16_backtest_lookahead(r, verbose=False):
    """K16 回测脚本不得用「全长 n」当判定窗口右端（R100z293，chen_study 同型事故）。

    要防的事故（2026-11-01 实撞，R100z289）：
        `chen_study.collect` 的 S7（不破 T 日低点）原写 `min(st.c[i1:n])` ——
        n 是「到数据末尾」的全长，不是信号日下标。等于站在今天回看：凡确认后
        （甚至持有窗口之后）曾收盘跌破 T 日低点的票，整条样本被删掉；而跌破 T 日
        低点正是止损触发条件 → **止损出局的样本全部从分母消失**，胜率凭空 83.9%。
        形状是：**判定窗口右端 = 整条序列长度**，而不是信号/确认下标。

    为什么必须机检：修一个 chen_study 不够——同型写法散落在 14 个回测脚本里，
    下次新写一个（或把线上判定抄进回测）大概率又犯。这层与 K15 不同：
    K15 查「检查器自己」，K16 查「被回测的代码自己」。

    判据（AST，不看注释字符串——注释里引用老写法是合法的演进记录）：
      扫描 backtest_*.py / *_study.py / *_bt.py / *_backtest.py / *_final.py：
      任何 `x[<信号下标>:n]` 或 `x[n]`（n = len(整条序列)）出现在**样本/判定**上下文
      → FAIL。豁免：n 是 `range(max(WARMUP,start), n)` 这种**信号迭代循环**的终点
      （信号在 k 处判定、只用 `[:k+1]`，这是合法的前向扫描），不算。
    """
    import ast as _ast
    scripts = sorted(glob.glob(os.path.join(HERE, '*.py')))
    targets = [f for f in scripts
               if any(t in os.path.basename(f) for t in
                      ('backtest_', '_study', '_bt', '_backtest', '_final'))]
    bad = []
    for path in targets:
        fn = os.path.basename(path)
        try:
            tree = _ast.parse(open(path, encoding='utf-8').read())
        except (OSError, SyntaxError):
            continue
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Subscript):
                continue
            try:
                sl = node.slice
            except Exception:                                        # noqa: BLE001
                continue
            # 只认 `x[a:n]`（a 是下标变量/表达式，n 是名字）与 `x[n]`
            if isinstance(sl, _ast.Name) and sl.id == 'n':
                bad.append('%s:%d `x[n]` 全序列长度下标 —— 疑似未来函数' % (fn, node.lineno))
                continue
            # `[i1:n]` 在 AST 里是 ast.Slice（lower/upper/step），不是 Tuple ——
            # Python 里 `[a:b]` 与 `[a, b]` 是两种不同节点，都必须认
            hi = None
            if isinstance(sl, _ast.Slice):
                hi = sl.upper
            elif isinstance(sl, _ast.Tuple) and len(sl.elts) == 2:
                hi = sl.elts[1]
            if not (isinstance(hi, _ast.Name) and hi.id == 'n'):
                continue
            # 排除「range(..., n) 信号迭代循环」形态：node 在 range 调用里
            is_range = False
            p = node
            while isinstance(p, _ast.Subscript):
                p = p.value
            if isinstance(p, _ast.Call) and isinstance(p.func, _ast.Name) \
                    and p.func.id == 'range':
                is_range = True
            if not is_range:
                bad.append('%s:%d 切片右端取全长 n —— 判定窗口必须收在信号/确认下标'
                           '（R100z289：chen_study S7 就这样把止损样本抹掉，胜率 83.9%%）'
                           % (fn, node.lineno))
    if bad:
        for m in bad:
            r.fail('K16', m)
        r.fail('K16', '共 %d 处回测未来函数嫌疑 —— 窗口右端一律用信号下标 `[:k]`/`[:conf]`，'
                      '别用 `[:n]`（n=len 全序列）' % len(bad))
    else:
        r.ok('K16', '%d 个回测/研究脚本无「全长 n 当判定窗口」切片 —— '
                    'chen_study 那个 83.9%% 的坑没有复发形态' % len(targets))


def k17_help_guard(r, verbose):
    """K17：会写 data.js 的脚本必须接住 `--help`（R100z296）。

    2026-11-03 实测踩到的坑：`validate_stocks.py` 手写 sys.argv 解析、没有 argparse，
    于是 `--help` 被当普通参数忽略，直奔默认（非 --no-fix）路径 ——
    **全量校验并重写 data.js**（把 85 处 `probability: 52` 归一成 `52.0`）。
    「想查参数」这个最无害的动作，变成了「改线上数据」。

    判据三选一即可（任一成立算通过）：
      a) 用了 argparse（默认自带 -h/--help）；
      b) 显式判断 `'--help' in sys.argv` / `'-h' in sys.argv`；
      c) 有 `_help_guard()` 这类封装。
    `common.py` 是库、无 __main__ 入口，豁免。

    判 WARN 不判 FAIL：warn 能进体检报告，但不会拦部署（部署链路自己都带 --no-fix，
    正常情况下不会踩）；真正的目的是让「新增写盘脚本忘了接 --help」在体检里看得见。
    """
    EXEMPT = {'common.py'}          # 库，无入口
    bad = []
    for f in DATA_WRITERS:
        if f in EXEMPT:
            continue
        path = os.path.join(HERE, f)
        if not os.path.exists(path):
            continue
        src = open(path, encoding='utf-8', errors='ignore').read()
        # 注意：`_help_guard` 要匹配**调用行**（`    _help_guard()`），不能只匹配字符串。
        # 首版写成 `'_help_guard' in src`，负向测试立刻暴露问题：只删调用、留着函数定义
        # 也照样 PASS —— 判据太松等于没有。这类「只看符号在不在、不看它有没有被用」
        # 的检测，是本体论错误里最常见的一种（同 24.12b）。
        ok = (re.search(r'\bargparse\b', src)
              or re.search(r"['\"]--help['\"]\s+in\s+sys\.argv", src)
              or re.search(r"['\"]-h['\"]\s+in\s+sys\.argv", src)
              or re.search(r'(?m)^\s+_help_guard\(\)\s*$', src))
        if not ok:
            bad.append(f)
    if bad:
        for f in bad:
            r.warn('K17', '%s 会写 data.js 但没接住 `--help` —— 探参数会直接跑主流程'
                           '（validate_stocks 2026-11-03 就这样重写了 data.js）。'
                           '加 argparse，或 `if \'--help\' in sys.argv: print(__doc__); raise SystemExit(0)`'
                           % f)
    else:
        r.ok('K17', '%d 个 data.js 写者全部接住 `--help`（argparse / 显式判断 / _help_guard）——'
                    '「探参数变成改数据」这一类不会再发生' % (len(DATA_WRITERS) - len(EXEMPT)))


def _num_conflicts(text, truth):
    """纯函数：prompt 文本里写死的数字 vs 代码常量，返回冲突说明列表。

    truth: [(正则, 真值, 说明)]，正则第 1 组是数字。
    """
    out = []
    for pat, want, label in truth:
        for m in re.finditer(pat, text or ''):
            try:
                got = int(m.group(1))
            except (TypeError, ValueError):
                continue
            if got != int(want):
                out.append('%s 写 %d（代码是 %d）' % (label, got, int(want)))
    return out


def k18_prompt_numbers(r, verbose=False):
    """K18 prompt 里写死的数字必须等于代码常量（R100z354，2026-11-17）。

    由来：11-17 体检发现三份 prompt 还在写「近60根日K线」「断板后 ≤10 日」「每天 7 个数字」，
    而代码早已是 90 根 / 20 日 / 20 个字段（KEEP_DAYS 于 11-11 从 10 放宽到 20，
    BARS_DEFAULT 自 R100z6g 起就是 90）。这类漂移**不报错、不影响渲染**，只让读 prompt 的
    AI 按错的前提讲话——24.180「下发的 note 与真实门槛不是一回事」的同一族。

    判据：把 prompt 里的「近N根」「断板后 ≤N 日」抽出来跟常量比；判 WARN 不判 FAIL
    （文案错不该拦部署，但必须每次体检都看得见）。
    """
    try:
        import embed_klines as EK
        import intraday_digest as ID
        truth = [
            # 「近 60 根日K」与「近60根日K线」两种写法都要抓；⚠️ 不能写成 `近(\d+)根`——
            # 「近30根**板块**日K线」是 check_duanban 的同花顺行业K线（days=30，另一个口径），
            # 抓进来就变成每天 3 条假 WARN（本项目的老毛病：判据一放宽就淹掉真信号）。
            (r'近\s*(\d+)\s*根日K', EK.BARS_DEFAULT, 'K 线根数'),
            (r'断板后 ≤(\d+) 日', ID.KEEP_DAYS, '分时窗口天数'),
        ]
    except Exception as e:                                   # noqa: BLE001
        r.warn('K18', '读不到常量模块（%s），跳过 prompt 数字对账' % str(e)[:60])
        return

    # 自检（24.173）：错样本必须被拦、对样本不许误伤 —— 判据本身先过一遍
    _selftest = [
        ('近60根日K线', True), ('近90根日K线', False),
        ('近 60 根日K', True), ('近 90 根日K', False),
        ('近30根板块日K线', False),          # 行业K线是另一个口径，绝不能误伤
        ('断板后 ≤10 日', True), ('断板后 ≤20 日', False),
    ]
    _bad_st = [t for t, want_hit in _selftest if bool(_num_conflicts(t, truth)) != want_hit]
    if _bad_st:
        r.fail('K18', '自检失败：样本 %s 判定与预期相反（先修闸门）' % '、'.join(_bad_st))
        return

    try:
        con = sqlite3.connect(DB)
        rows = [(nm, pm or '') for nm, pm in con.execute(
            "select name,prompt from automations where prompt like '%run-python %' order by name")]
        con.close()
    except Exception as e:                                   # noqa: BLE001
        r.warn('K18', '读不到自动化库（%s），跳过 prompt 数字对账' % str(e)[:60])
        return

    bad = []
    for nm, pm in rows:
        for x in _num_conflicts(pm, truth):
            bad.append('%s：%s' % (nm.split('（')[0], x))
    if bad:
        for x in bad:
            r.warn('K18', 'prompt 数字与代码不符 —— %s（改 prompt 走 DB 直改，别改代码迁就文案）' % x)
    else:
        r.ok('K18', 'prompt 里的 K 线根数 / 分时窗口天数与代码常量一致（%d 份已核对）' % len(rows))


def k19_dead_names(r):
    """K19 已删模块的专名不许复活（R100z375，2026-11-23）。

    事故：删掉三个模块之后，源码注释/前端注释/审计文案里仍散着 53 处专名——
    逻辑上没跑，但下一个人 grep 到那些文件名会去找不存在的东西（名单见 dead_names.json）。
    用户 2026-11-23：「已经没有的东西为什么不彻底清理」。
    判据：`dead_names.json` 列出专名，`.py`/`index.html` 里出现即 FAIL；
    只有 allow 里登记过、且必须按名字匹配历史数据的行（脚本计数）豁免。
    """
    import json as _json
    try:
        conf = _json.load(open(os.path.join(HERE, "dead_names.json"), encoding="utf-8"))
    except Exception as e:                                   # noqa: BLE001
        r.warn("K19", "dead_names.json 读不到，跳过死名检查：%s" % str(e)[:40])
        return
    names = conf.get("names") or []
    allow = conf.get("allow") or {}
    bad, seen = [], {}
    targets = [f for f in os.listdir(HERE) if f.endswith(".py")] + ["index.html"]
    for f in targets:
        p = os.path.join(HERE, f)
        try:
            s = open(p, encoding="utf-8").read()
        except OSError:
            continue
        for n in names:
            c = s.count(n)
            if c:
                seen[f] = seen.get(f, 0) + c
                if c > allow.get(f, 0):
                    ln = s[:s.index(n)].count("\n") + 1
                    bad.append("%s:%d 「%s」" % (f, ln, n))
    if bad:
        r.fail("K19", "已删模块的专名仍在代码里 (%d 处)：%s —— 删干净，别只删逻辑留名字"
                     % (len(bad), "；".join(bad[:5])))
    else:
        r.ok("K19", "死名清零：dead_names.json 的 %d 个专名在代码/前端 0 处（豁免 %d 处按名匹配数据）"
             % (len(names), sum(allow.values())))


# ---------------------------------------------------------------- K20
def k20_eval(us, et, hol):
    """K20 纯判定（us 节点 + 美东当前时间 et + 今日节日名 hol）→ bad 列表。

    2026-12-25 首次撞上美圣诞（K20 于 12-11 上线后首个美股假日）：
    北京 16:00 = 美东 03:00，07:00 数据步跑时美东还是 12-24 18:00（正常交易日），
    写下的 status=收盘 / sessionDate=12-24 / updatedAt=12-25 07:01 全部真实；
    要等到下一个 07:00（美东 12-25 18:00）才有机会标「休市」。
    原判据「closed 且 status != 休市 → FAIL」在假日盘前必然误报。
    改为：假日且未标休市时，只有「数据自称今天（sessionDate==美东今天）」或
    「戳已过期（updatedAt 早于美东今天）」才 FAIL；数据如实是上一交易日且戳是今晨 → 放行。
    """
    closed = bool(hol) or et.weekday() >= 5
    status = str(us.get('status') or '')
    up = str(us.get('updatedAt') or '')
    bad = []
    if closed and status != '休市':
        sess = str(us.get('sessionDate') or us.get('tradeDate') or '')[:10]
        up_day = up[:10]
        if sess == et.date().isoformat():
            bad.append('今天美东是%s，但 us.status=%r 且 sessionDate 自称今天'
                       % (hol or '周末', status))
        elif not up_day or up_day < et.date().isoformat():
            bad.append('今天美东是%s，us.status=%r 且数据停留在 %r（未标休市）'
                       % (hol or '周末', status, up[:26]))
    if status == '休市':
        if '休市' not in up:
            bad.append('status=休市 但 updatedAt 不含「休市」：%r' % up[:40])
        if '已更新' in up:
            bad.append('status=休市 但 updatedAt 自称「已更新」：%r' % up[:40])
    # ③ 只在「声称今天休市」时才判矛盾：ET 已进入下一交易日、但数据仍是上一交易日休市
    #    （sessionDate=昨天）属于正常过渡（美东凌晨 4 点、A股这边 16 点），不算错。
    if (not closed) and status == '休市' and str(us.get('sessionDate') or '')[:10] == et.date().isoformat():
        bad.append('今天美东是交易日（%s），却标成「休市」' % et.strftime('%m-%d %a'))
    return bad


def k20_us_holiday(r, data=None):
    """K18 休市口径一致（2026-11-27 用户截图：「美股昨天休市你微信推送怎么写 25 号的情况？」）。

    那条 bug 每年感恩节/圣诞/元旦都会复发，所以必须有闸门。判三件事：
      ① 今天（美东）非交易日（周末或美国法定假日）→ us.status 必须是「休市」；
      ② us.status == 「休市」→ updatedAt 必须含「休市」，且**不得**含「已更新」（数据没更新就别自称更新）；
      ③ 今天（美东）是交易日 → us.status 不得写成「休市」（防反向误标）。

    data 参数只为测试可注入；生产路径读 data.js。
    """
    from zoneinfo import ZoneInfo
    import datetime as _dtm
    try:
        import common as _C
    except Exception as e:                                       # noqa: BLE001
        r.warn('K20', 'common 导入失败（%s），跳过休市口径' % e)
        return
    if data is None:
        path = os.path.join(HERE, 'data.js')
        if not os.path.exists(path):
            r.warn('K20', 'data.js 不存在，跳过休市口径')
            return
        raw = _read(path)
        try:
            data = json.loads(raw.split('=', 1)[1].rstrip().rstrip(';'))
        except Exception as e:                                   # noqa: BLE001
            r.warn('K20', 'data.js 解析失败（%s），跳过' % e)
            return
    us = (data or {}).get('us') or {}
    if not us:
        r.warn('K20', 'us 节点缺失，跳过休市口径')
        return
    et = _dtm.datetime.now(_dtm.timezone.utc).astimezone(ZoneInfo('America/New_York'))
    hol = _C.us_holiday_name(et.date())
    bad = k20_eval(us, et, hol)
    status = str(us.get('status') or '')
    closed = bool(hol) or et.weekday() >= 5
    if bad:
        r.fail('K20', '休市口径不一致：' + '；'.join(bad[:3]))
    else:
        _desc = ('美东 %s %s' % (et.strftime('%m-%d'), hol or ('交易日' if not closed else '周末')))
        if status == '休市' and not closed:
            _desc += '；数据仍为 %s 休市，今日待收盘' % (str(us.get('sessionDate') or '')[:10])
        r.ok('K20', '休市口径一致（%s，status=%s）' % (_desc, status or '—'))


def k21_review_coverage(r):
    """反包成功样本必须带「质量标签 + 斜率」，否则复盘只能靠嘴（2026-12-02 用户发火点）。

    根因不是忘了规则，是**规则跑不出数据**：rebound_quality 抓分时失败时写入 type=「无分时」，
    而它的跳过条件把「有 wash+verify」当成已处理 → 这条永远不再重试，于是每次复盘我都没有斜率可用。
    这里把「成功池里无分时比例过高」变成可见的 FAIL，避免再次静默退化。
    """
    import json as _json
    import os as _os
    p = _os.path.join(HERE, "data.js")
    try:
        raw = open(p, encoding="utf-8").read()
        D = _json.loads(raw.split("=", 1)[1].rstrip().rstrip(";"))
    except Exception as e:                                       # noqa: BLE001
        r.warn("K21", "读不到 data.js，反包样本质量无法核对（%s）" % str(e)[:60])
        return
    total = blank = 0
    for node in ("duanban", "chenPool"):
        for e in (D.get(node) or {}).get("success") or []:
            if not isinstance(e, dict):
                continue
            total += 1
            q = e.get("quality") or {}
            # 「一字/秒板」没有承接段可算斜率，属正常空值，不算缺失
            if q.get("type") == "一字/秒板":
                continue
            if not q.get("type") or q.get("type") == "无分时" or q.get("slope") in (None, 0):
                blank += 1
    if not total:
        r.ok("K21", "成功池为空，无样本可核（不算缺陷）")
        return
    if blank and blank == total:
        r.fail("K21", "成功池 %d 只全部没有斜率判据（type=无分时）—— rebond_quality 链路已断："
                      "复盘拿不到斜率，只能靠嘴说，这正是 12-02 被指出的问题" % total)
    elif blank:
        r.warn("K21", "成功池 %d 只里有 %d 只缺斜率判据（抓分时失败），复盘时这些样本不能讲斜率"
               % (total, blank))
    else:
        r.ok("K21", "成功池 %d 只均带 type+slope，复盘可引用实时判据" % total)


def k22_silent_except(r):
    """静默吞异常棘轮（2026-12-11 除虫）：633 个 except 里 188 个 catch 后直接 pass/continue。

    这不是要求一次清完（多数是「抓取失败就跳过」的正常兜底），而是**防止继续恶化**：
    12-04 政策台账「永远待结算」、12-02 pct 缺失，都是被静默 except 藏起来的。
    基线写死在这里，新增超过 +5 就 FAIL —— 想让数字变大，先来改基线并说明理由。
    """
    import glob as _g
    import re as _re
    # 2026-12-11 第二轮：给 6 处高危静默点补了 stderr 日志，基线收紧到 183（棘轮只许往下）
    BASELINE = 183
    silent = 0
    for f in _g.glob(os.path.join(HERE, "*.py")):
        src = open(f, encoding="utf-8", errors="ignore").read().split("\n")
        for i, l in enumerate(src):
            if "except" not in l:
                continue
            nxt = " ".join(x.strip() for x in src[i + 1:i + 3])
            if _re.match(r"^(pass|continue|return None|return \[\]|return \{\})", nxt) and "noqa" not in l:
                silent += 1
    if silent > BASELINE + 5:
        r.fail("K22", "静默吞异常 %d 处（基线 %d）—— 又在用 except: pass 藏问题；"
                      "该分支要么加 stderr 打印，要么补 # noqa: BLE001 说明为何安全"
               % (silent, BASELINE))
    elif silent > BASELINE:
        r.warn("K22", "静默吞异常 %d 处（基线 %d，+%d）—— 盯一下新增的是哪几处"
               % (silent, BASELINE, silent - BASELINE))
    else:
        r.ok("K22", "静默吞异常 %d 处 ≤ 基线 %d（棘轮未松动）" % (silent, BASELINE))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--verbose', action='store_true')
    ap.add_argument('--only', default='', help='只跑某一类，如 K3 / K10')
    a = ap.parse_args()

    r = R()
    only = a.only.strip().upper()
    if not only or only == 'K1':
        k1_syntax(r)
    if not only or only == 'K2':
        k2_imports(r)
        k2b_unbound(r)
    if not only or only == 'K3':
        k3_atomic(r, a.verbose)
    if not only or only == 'K4':
        k4_timeout(r)
    if not only or only == 'K5':
        k5_dead(r, a.verbose)
    if not only or only == 'K6':
        k19_dead_names(r)
    k6_contract(r, a.verbose)
    if not only or only == 'K20':
        k20_us_holiday(r)
    if not only or only == 'K7':
        k7_lock(r, a.verbose)
    if not only or only == 'K8':
        k8_noise_sentinel(r, a.verbose)
    if not only or only == 'K9':
        k9_depth_guard(r, a.verbose)
    if not only or only == 'K10':
        k10_news_order(r, a.verbose)
    if not only or only == 'K12':
        k12_earnings_scope(r, a.verbose)
    if not only or only == 'K13':
        k13_gate_readable(r, a.verbose)
    if not only or only == 'K14':
        k14_no_bare_delete(r, a.verbose)
    if not only or only == 'K15':
        k15_selftest(r, a.verbose)
    if not only or only == 'K16':
        k16_backtest_lookahead(r, a.verbose)
    if not only or only == 'K17':
        k17_help_guard(r, a.verbose)
    if not only or only == 'K18':
        k18_prompt_numbers(r, a.verbose)
    if not only or only == 'K21':
        k21_review_coverage(r)
    if not only or only == 'K22':
        k22_silent_except(r)
    return r.dump()


if __name__ == '__main__':
    sys.exit(main())
