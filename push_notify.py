#!/usr/bin/env python3
# 固化微信推送脚本：从 data.js 读最新数据，按模块空行排版，推送给 .notify-config.json 中所有人
# 用法: python3 push_notify.py [ashare|us|weekend|brief|krjp]
import json, sys, urllib.request, time, os, re
from common import find_node, load_dashboard_data, strip_dd_prefix

# R100z6 防护：本脚本为模块级流程脚本（无 main 函数），被 import 会直接执行微信推送
# （2026-09-29 排查时 import 冒烟测试误触发过一次重复推送）。自动化一律以命令行调用，
# 若出现本提示说明有工具在 import 本脚本——请改用 subprocess 调用。
if __name__ != "__main__":
    sys.stderr.write("[guard] push_notify.py 仅支持命令行运行，禁止 import（防误触发推送）\n")
    sys.exit(1)

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)

# 定位 node：优先 PATH，其次 workbuddy 管理的多版本目录（避免定时任务环境 PATH 缺失导致崩溃）
NODE = find_node()
print('[info] using node:', NODE)

# 1) 用 node 把 data.js 转成 JSON
D = load_dashboard_data(BASE)

mode = sys.argv[1] if len(sys.argv) > 1 else 'ashare'

def fmt_pct(x):
    try: return f"{float(x):+.2f}%"
    except (TypeError, ValueError): return str(x)

def fmt_panorama_items(market, max_items=4):
    """把 panorama 一个市场的 items 格式化为紧凑字符串。

    2026-12-18 用户：早晚两次推送的日韩只要说板块，不需要说板块内个股涨幅。
    页面 panorama 仍保留 ref 供核对；推送这里只取「板块名+涨跌幅」。
    """
    if not market or not market.get('items'):
        return ''
    parts = []
    for it in market['items'][:max_items]:
        name = it.get('name', '')
        pct = fmt_pct(it.get('pct', 0))
        parts.append(f"{name}{pct}")
    return ' '.join(parts)

def build_panorama_line(panorama):
    """生成 🌏 日韩 推送行；数据缺失才 fallback 详见网页"""
    if not panorama or not panorama.get('markets'):
        return '🌏 日韩：详见网页'
    markets = {m['key']: m for m in panorama['markets']}
    kr = markets.get('kr')
    jp = markets.get('jp')
    if not kr and not jp:
        return '🌏 日韩：详见网页'
    pieces = []
    if kr:
        kr_date = kr.get('date','') or ''
        # 休市日不展示过期板块数据，只标「休市」
        if '休市' in kr_date:
            pieces.append(f"韩股 {kr_date}")
        else:
            kr_txt = fmt_panorama_items(kr)
            if kr_txt:
                pieces.append(f"韩股 {kr_date}：{kr_txt}")
    if jp:
        jp_date = jp.get('date','') or ''
        if '休市' in jp_date:
            pieces.append(f"日经 {jp_date}")
        else:
            jp_txt = fmt_panorama_items(jp)
            if jp_txt:
                pieces.append(f"日经 {jp_date}：{jp_txt}")
    if pieces:
        return '🌏 日韩：' + ' | '.join(pieces)
    return '🌏 日韩：详见网页'

def build_krjp_line(panorama):
    """🌏 日韩：只输出「KOSPI / 日经225 + 板块表现」，不输出任何个股（2026-12-29 用户口径：
    日韩部分仅输出板块表现及 KOSPI、日经）。休市市场只标休市。"""
    if not panorama or not panorama.get('markets'):
        return '🌏 日韩：详见网页'
    markets = {m.get('key'): m for m in panorama['markets'] if isinstance(m, dict)}
    segs = []
    for mk, idx_lab in (('kr', 'KOSPI'), ('jp', '日经225')):
        m = markets.get(mk)
        if not m:
            continue
        date = str(m.get('date') or '')
        if '休市' in date:
            segs.append(f"{idx_lab} 休市")
            continue
        ix = ''
        for it in (m.get('indices') or [])[:1]:
            if it and it.get('changePct') is not None:
                ix = f"{idx_lab}{fmt_pct(it.get('changePct'))}"
        items = [x for x in (m.get('items') or []) if isinstance(x, dict) and x.get('pct') is not None]
        items_sorted = sorted(items, key=lambda x: -float(x.get('pct') or 0))
        top = '、'.join(f"{x.get('name')}{fmt_pct(x.get('pct'))}" for x in items_sorted[:3])
        losers = [y for y in items_sorted if float(y.get('pct') or 0) < 0][-1:]
        bot = '、'.join(f"{x.get('name')}{fmt_pct(x.get('pct'))}" for x in losers)
        seg = ix or idx_lab
        if top:
            seg += f"｜领涨 {top}"
        if bot:
            seg += f"｜领跌 {bot}"
        segs.append(seg)
    if not segs:
        return '🌏 日韩：详见网页'
    return '🌏 日韩：' + '；'.join(segs)


def build_lianban_line(a):
    """生成 🔥 连板 推送行；按连板高度降序取前 N 只；数据缺失返回 None（调用方跳过）"""
    items = (a.get('lianban') or []) if isinstance(a, dict) else []
    if not items:
        return None
    try:
        items = sorted(items, key=lambda x: (x.get('lbc', 0) or 0, x.get('pct', 0) or 0), reverse=True)
    except Exception:
        pass
    pieces = []
    for it in items[:6]:
        name = it.get('name', '')
        lbc = it.get('lbc', 0) or 0
        if name and lbc:
            pieces.append(f"{name}{lbc}板")
    if not pieces:
        return None
    return '🔥 连板：' + ' / '.join(pieces)


def build_breakout_line(D):
    """🔴 启动 推送行：横盘启动池里「今天刚开始启动」的票。

    R100z321（用户 2026-11-09 22:19：「这个推送内容你看是 16:00 更新还是 19:30 更新，
    反正推送肯定是安排在 19:30 的吧？」）—— 分工：
      16:00 数据步跑 breakout_watch.py 算好写 breakoutPool.watch（**只算不推**）；
      19:30 run_push.sh ashare 才推送（这里是唯一出口）。
    为什么不在 16:00 推：推送清单与其它段（研判/资金/连板）是同一份文件，
    分成两个时点发，读者会收到两条内容重叠的消息。

    ⚠️ 只推 triggered（今天开始启动），不推 near（接近）：near 每天几十只，
    推了等于没有提醒可言。没有 triggered 就返回 None，调用方跳过（静默）。
    """
    w = ((D.get('breakoutPool') or {}).get('watch') or {}) if isinstance(D, dict) else {}
    rows = [r for r in (w.get('triggered') or []) if isinstance(r, dict) and r.get('name')]
    if not rows:
        return None
    try:
        rows = sorted(rows, key=lambda x: (x.get('todayPct') or 0), reverse=True)
    except Exception:
        pass
    pieces = []
    for r in rows[:6]:
        pct = r.get('todayPct')
        pc = ('%+.2f' % float(pct)).rstrip('0').rstrip('.') if isinstance(pct, (int, float)) else ''
        pieces.append('%s%s' % (r.get('name', ''), pc))
    if not pieces:
        return None
    tail = '' if len(rows) <= 6 else f" 等{len(rows)}只"
    return '🔴 启动：' + ' / '.join(pieces) + tail + '（洗盘结束刚放量，非已涨完）'

_TRAIL_PUNCT = '，。、；：！？,.;:!? 　…'


def cut_text(s, n):
    """按字数截断并清掉截断处遗留的标点。

    R100z354（2026-11-16）：原来直接 `s[:20]`，6 个板块的主推句都正好在逗号处被切，
    微信里推成「…而非需求改善，；」——读者看到的是半句话加两个标点。
    截断过的补一个省略号（一眼能看出被截），未截断的原样返回。
    """
    s = str(s or '').strip()
    if len(s) <= n:
        return s
    t = s[:n].rstrip(_TRAIL_PUNCT)
    return (t or s[:n].strip()) + '…'



# fin-strategy-engine 的三候选推演已并入各模块内容（题材掘金/要闻/AI预测），
# 微信推送不再单独成段，相关字段随原模块段一并送达。

def fmt_deduce_brief(dd, max_main=40, max_counter=32):
    """把 deduce 压成微信友好的一行：主推（确信度）反证。无 deduce 返回空串。"""
    if not dd or not isinstance(dd, dict):
        return ''
    parts = []
    if dd.get('main'):
        m = cut_text(dd['main'], max_main)
        if dd.get('conf'):
            m += '（' + str(dd['conf']) + '）'
        parts.append('推演：' + m)
    if dd.get('counter'):
        # R100z173：AI 常自写「反证是…」，不清洗会推成「反证：反证是…」
        parts.append('反证：' + cut_text(strip_dd_prefix(dd['counter']), max_counter))
    return ' '.join(parts)

def fmt_up_theme(t, idx):
    """利好板块：优先用题材（R100z326），没有才退回行业名 + 括号说明"""
    _tags = [str(x) for x in (t.get('themeTags') or []) if str(x).strip()]
    theme = ' / '.join(_tags) if _tags else t.get('theme', '').strip()
    theme = re.sub(r'\s+', ' ', theme)
    m = re.match(r'^(.+?)[（(]([^）)]+)[）)](.*)$', theme)
    if m:
        before = m.group(1).strip()
        inner = m.group(2).strip()
        before = before[:18] + ('…' if len(before) > 18 else '')
        inner = inner[:22] + ('…' if len(inner) > 22 else '')
        theme = f"{before}（{inner}）"
    elif len(theme) > 34:
        theme = theme[:34] + '…'
    stocks = ' '.join([s.get('name','') for s in t.get('stocks',[])[:3]])
    db = fmt_deduce_brief(t.get('deduce'))
    if stocks and db:
        return f"{idx}. {theme}｜{stocks[:28]}\n   {db}"
    if stocks:
        return f"{idx}. {theme}｜{stocks[:28]}"
    if db:
        return f"{idx}. {theme}\n   {db}"
    return f"{idx}. {theme}"

def fmt_down_theme(t, idx):
    """利空板块：优先题材（R100z326），没有才退回行业/方向说明"""
    _tags = [str(x) for x in (t.get('themeTags') or []) if str(x).strip()]
    theme = ' / '.join(_tags) if _tags else t.get('theme', '').strip()
    theme = re.sub(r'\s+', ' ', theme)
    m = re.match(r'^(.+?)[（(]([^）)]+)[）)](.*)$', theme)
    if m:
        before = m.group(1).strip()
        inner = m.group(2).strip()
        before = before[:18] + ('…' if len(before) > 18 else '')
        inner = inner[:26] + ('…' if len(inner) > 26 else '')
        theme = f"{before}（{inner}）"
    elif len(theme) > 42:
        theme = theme[:42] + '…'
    db = fmt_deduce_brief(t.get('deduce'))
    if db:
        return f"{idx}. {theme}\n   {db}"
    return f"{idx}. {theme}"

# 国内/国际要闻识别关键词（用于给要闻打 🇨🇳/🌍 图标；面向新闻 title/summary 文本，比 weekend 模式的 theme 关键词更宽）
DOM_KEYS = ['国常会','证监会','央行','国务院','工信部','财政部','发改委','中方','我国','国内','A股','港股','政策','十五五','券商','印花税','北向','两融','逆回购','LPR','光博会','算力网','算力大会','人民币','出口','关税']
INTL_KEYS = ['美联储','美股','纳指','道指','标普','美债','美元','加息','降息','特朗普','白宫','中东','沙特','伊朗','以色列','俄乌','俄罗斯','乌克兰','地缘','油价','原油','黄金','能源','油运','日本','日经','日元','韩国','KOSPI','亚太','欧洲','英国','英伟达','苹果','特斯拉','半导体','芯片']

def news_tag(item):
    """按 title/summary 识别国内(🇨🇳)/国际(🌍)要闻，未命中给 🌐。
    title 优先（title 更能代表新闻归属，避免国际新闻因 summary 提及 A 股映射被误判为国内）"""
    title = (item.get('title','') or '').strip()
    summary = (item.get('summary','') or '').strip()
    if any(k in title for k in DOM_KEYS):
        return '🇨🇳'
    if any(k in title for k in INTL_KEYS):
        return '🌍'
    text = title + ' ' + summary
    if any(k in text for k in DOM_KEYS):
        return '🇨🇳'
    if any(k in text for k in INTL_KEYS):
        return '🌍'
    return '🌐'


GROUP_TAG = {'macroNews': '宏观', 'intlNews': '国际', 'bankViews': '投行'}

def collect_news(src, max_n=6, groups=('bullNews', 'bearNews', 'macroNews', 'intlNews', 'bankViews')):
    """汇总多组要闻，去重后取前 max_n 条，带 🇨🇳/🌍/🌐 图标；宏观/国际/投行组追加【宏观】【国际】【投行】标签。
    分配策略（修复：此前按组顺序取前 5，bull/bear 两组共 8-10 条把宏观/国际/投行全部挤出推送）：
    先保底 bull×2、bear×1、宏观×1、国际×1、投行×1（共 6 条），某组不足时名额轮转给其余组；
    组内去重，组间按 title 全局去重。"""
    pools, seen = {}, set()
    for grp in groups:
        lst = []
        for n in (src.get(grp) or []):
            if isinstance(n, dict):
                t = (n.get('title') or '').strip()
                if t and t not in seen:
                    seen.add(t)
                    lst.append(n)
        pools[grp] = lst
    picked = []
    def take(grp, n):
        for x in pools[grp][:n]:
            picked.append((grp, x))
        pools[grp] = pools[grp][n:]
    take('bullNews', 2)
    take('bearNews', 1)
    take('macroNews', 1)
    take('intlNews', 1)
    take('bankViews', 1)
    # 名额补足：保底组不足时轮转其余组，直到满 max_n 或无料可取
    while len(picked) < max_n:
        before = len(picked)
        for grp in groups:
            if pools[grp]:
                picked.append((grp, pools[grp].pop(0)))
                break
        if len(picked) == before:
            break
    out = []
    for grp, n in picked[:max_n]:
        tag = news_tag(n)
        label = GROUP_TAG.get(grp)
        t = (n.get('title') or '').strip()
        out.append(f"{tag}【{label}】{t}" if label else f"{tag} {t}")
    return out


if mode == 'ashare':
    a = D.get('ashare')
    if not a or not a.get('indices'):
        print('[warn] ashare 数据缺失，跳过推送'); sys.exit(0)
    # R100z54（16:00 数据步休市分支）：A股休市时**绝不能**把上一交易日的指数/板块/资金
    # 当作「今日收盘」推送——那会让休市日产生虚假行情。改为只推休市短讯：
    # 链接 + 休市说明 + 页面数据所属交易日，不含任何行情/标的/预测数字。
    _status = str(a.get('status') or '')
    if '休市' in _status:
        # R100z54a（用户 2026-10-04 拍板）：**只有 A 股休市**才零推送，直接结束。
        # 上一版 R100z54 会推一条「休市短讯」（链接 + 休市说明 + 下一交易日），但它
        # ① 零行情零决策信息，只占 Server酱 每日免费额度（1/5）；
        # ② 与 07:00 / 08:30 / 10:00 三条「A股休市直接结束、什么都发」的口径不一致。
        # ⚠️ 作用域只限本分支（mode=ashare 且 ashare.status 含「休市」）：
        #    **A 股开市**照常推收盘（本 else 分支）；
        #    **美股 / 日韩休市**（美股感恩节、元旦、日本黄金周等）**不影响任何推送**——
        #    mode=us / weekend / star 三个模式一律照常发，美股休市期页面本就有
        #    「美股休市」文案（见 us 分支的休市标记），不靠"停推送"来提示。
        #    改这里必须同步复核上面三种模式没被误伤。
        # 若日后要恢复「复市前提醒」，把本分支还原成推短讯即可（口径只在注释里留档）。
        print('[info] A 股休市（status 含「休市」）→ 按「A股休市零推送」策略跳过 ashare 微信推送；'
              '美股/日韩休市不受影响、其余模式照常推送；页面休市状态已随 deploy 上线。')
        sys.exit(0)
    else:
        idx0 = (a.get('indices') or [{}])[0]
        title = f"[A股收盘] {a.get('tradeDate','')[-5:]} 沪指{fmt_pct(idx0.get('changePct'))}"
        leaders = '  '.join([f"{s.get('name','')}{fmt_pct(s.get('pct'))}" for s in (a.get('sectorsUp') or [])[:5]])
        laggards = '  '.join([f"{s.get('name','')}{fmt_pct(s.get('pct'))}" for s in (a.get('sectorsDown') or [])[:5]])
        fi = ' '.join([f"{s.get('name','')}{s.get('value',0):+.1f}亿" for s in (a.get('fundIn') or [])[:3]])
        fo = ' '.join([f"{s.get('name','')}{s.get('value',0):+.1f}亿" for s in (a.get('fundOut') or [])[:3]])
        # 微信推送保持连续自然段，避免主动换行被截断；data.js 里 outlook 为 {date,content} 对象，优先取 content
        _ol = a.get('outlook') or ''
        if isinstance(_ol, dict):
            _ol = _ol.get('content') or _ol.get('text') or ''
        outlook_text = str(_ol).replace('\n', ' ').strip()
        lianban_line = build_lianban_line(a)
        desp_parts = [
            '🌐 https://chiuzzzjamm.github.io/market-dashboard',
            f"💡 研判：{outlook_text}" if outlook_text else '',
            f"💰 资金：流入 {fi} | 流出 {fo}",
            f"📈 领涨：{leaders}",
            f"📉 领跌：{laggards}",
        ]
        if lianban_line:
            desp_parts.append(lianban_line)
        # R100z321：横盘启动「今天开始启动」预警——16:00 算好、19:30 随本条推送发出
        breakout_line = build_breakout_line(D)
        if breakout_line:
            desp_parts.append(breakout_line)
        desp_parts.append(build_panorama_line(D.get('panorama')))
        # R100z4f：19:30 推送定稿清单=💡研判/💰资金/📈领涨/📉领跌/🔥连板/🌏日韩，删除「🧩 题材掘金」独立段（页面模块与 deduce 内嵌保留）
        desp = '\n\n'.join(desp_parts)
        # 2026-12-29 微信文案新口径：优先用 AI 独立改写的 ashare.pushText（不照抄页面 outlook），
        # 带 pushDate == tradeDate 新鲜度守卫；缺失/过期则回退上面的旧拼接。
        _pt = str(a.get('pushText') or '').strip()
        if _pt and str(a.get('pushDate') or '')[:10] == str(a.get('tradeDate') or '')[:10]:
            desp = '\n\n'.join(['🌐 https://chiuzzjamm.github.io/market-dashboard', _pt])

elif mode == 'us':
    u = D.get('us')
    if not u:
        print('[warn] us 数据缺失，跳过推送'); sys.exit(0)
    us_trade = u.get('tradeDate', '') or ''
    us_date = (us_trade.split('（')[0][5:] if us_trade else '')
    idx0 = (u.get('indices') or [{}])[0]
    # 2026-11-27 修：休市日不能把「上一交易日」写成今天的行情（用户截图质问）。
    _closed = (u.get('status') or '') == '休市'
    if _closed:
        _sd = str(u.get('sessionDate') or '')[5:]
        _last = str(u.get('lastSessionDate') or us_trade or '').split('（')[0][5:]
        title = (f"[美股] {_sd} 休市（{u.get('holidayName') or '节假日'}）"
                 f"｜上一交易日 {_last} 道指{fmt_pct(idx0.get('changePct'))}")
    else:
        title = f"[美股] {us_date} 道指{fmt_pct(idx0.get('changePct'))}"
    # 微信端保持连续自然段，避免被截断；outlook 为 {date,content} 对象时取 content
    _ol = u.get('outlook') or ''
    if isinstance(_ol, dict):
        _ol = _ol.get('content') or _ol.get('text') or ''
    outlook_text = str(_ol).replace('\n', ' ').strip()
    # 开盘前瞻（R72 起为顶层 openOutlook.content，带日期；微信端连续自然段）
    _oo = D.get('openOutlook') or {}
    open_outlook_text = str(_oo.get('content') or '').replace('\n', ' ').strip()
    # 要闻：合并利好/利空/宏观/国际/投行五组，保底分配取 6 条，带 🇨🇳/🌍 图标与【宏观】【国际】【投行】标签（修复 B）
    news_parts = collect_news(u, 6)
    parts = [
        '🌐 https://chiuzzzjamm.github.io/market-dashboard',
        ("📊 美股（休市·上一交易日）：" if _closed else "📊 美股：") + str(u.get('summary','')),
        f"📈 前瞻：{open_outlook_text}" if open_outlook_text else '',
        build_panorama_line(D.get('panorama')),
    ]
    # 2026-12-10 用户：「把 AI 预测删掉」——微信推送不再带 🎯 段（页面保留）。
    # 原因：这一段 200~300 字，删掉后腾出的空间让美股/前瞻/要闻能完整显示。
    desp = '\n\n'.join(parts)
    # 2026-12-29 新口径：aiPrediction.pushText（AI 独立改写：隔夜美股+全球要闻+今日多维预测+满分100评分）
    # 存在且 pushDate==date 时替代旧拼接；日韩行改为 build_krjp_line（仅 KOSPI/日经 + 板块表现，无个股）。
    _ap = D.get('aiPrediction') or {}
    _apt = str(_ap.get('pushText') or '').strip()
    if _apt and str(_ap.get('pushDate') or '')[:10] == str(_ap.get('date') or '')[:10]:
        _seg = ['🌐 https://chiuzzjamm.github.io/market-dashboard', _apt]
        _kj = build_krjp_line(D.get('panorama'))
        if _kj:
            _seg.append(_kj)
        desp = '\n\n'.join(_seg)

elif mode == 'weekend':
    # 周末推送改源：周末消息面前瞻卡已删除（与全球要闻重合），推送改用
    # 周末更新的全球要闻（R68 起周日写入美股卡：us.bullNews/bearNews/intlNews/bankViews/macroNews，
    # 旧数据兜底读 ashare 同名字段）+ 下一交易日开盘前瞻（顶层 openOutlook.content）。
    # ⚠️ 别再看「周一开盘预判（weekendNews.mondayOutlook）」——那是改源前的旧实现。
    #    R100z55 核对：weekendNews 现只保留 {date, source} 元信息，mondayOutlook 早已下线，
    #    本分支读的是 D['openOutlook']['content']，周末与周一两条前瞻都走这个键（见下方 _oo）。
    a = D.get('ashare') or {}
    w = D.get('weekendNews') or {}
    u = D.get('us') or {}
    src = u if (u.get('bullNews') or u.get('macroNews') or u.get('intlNews') or u.get('bankViews')) else a
    title = f"[周末要闻] {(w.get('date') or a.get('tradeDate') or '')[5:]} 汇总"

    # 美股周五收盘（直接取 us 最新数据，周日脚本已更新到周五）
    idx_part = ' '.join([f"{i.get('name','')}{fmt_pct(i.get('changePct'))}" for i in (u.get('indices') or [])[:3]])
    up_str = '、'.join([f"{s.get('name','')}{fmt_pct(s.get('pct'))}" for s in (u.get('sectorsUp') or [])[:3]])
    down_str = '、'.join([f"{s.get('name','')}{fmt_pct(s.get('pct'))}" for s in (u.get('sectorsDown') or [])[:3]])
    if up_str and down_str:
        us_line = f"{idx_part}。领涨：{up_str}；领跌：{down_str}。"
    elif idx_part:
        us_line = idx_part
    else:
        us_line = '（详见网页）'

    # 要闻：从周末全球要闻标题中分国内/国际各取 2 条（news_tag 识别， title 截 40 字）
    pool = []
    for grp in ('bullNews', 'bearNews', 'intlNews', 'bankViews', 'macroNews'):
        for n in (src.get(grp) or []):
            if isinstance(n, dict) and n.get('title'):
                pool.append(n)
    domestic, international, seen_titles = [], [], set()
    for n in pool:
        t = (n.get('title') or '').strip()
        if not t or t in seen_titles:
            continue
        seen_titles.add(t)
        tag = news_tag(n)
        short = t[:40] + ('…' if len(t) > 40 else '')
        if tag == '🇨🇳' and len(domestic) < 3:
            domestic.append(short)
        elif tag in ('🌍', '🌐') and len(international) < 2:
            international.append(short)
        if len(domestic) + len(international) >= 5:
            break
    news_parts = [f"🇨🇳 {d}" for d in domestic] + [f"🌍 {i}" for i in international]
    weekend_news = ' '.join(news_parts) if news_parts else '（详见网页）'

    # 利好/利空：映射 bullNews/bearNews → 上面两个格式化函数所需 {theme, stocks}
    def news_to_theme(it):
        return {'theme': f"{(it.get('sector') or '').strip()}（{(it.get('title') or '').strip()}）",
                'stocks': ((it.get('impacts') or [{}])[0].get('stocks') or []),
                'deduce': it.get('deduce')}
    up_lines = [fmt_up_theme(news_to_theme(t), i+1) for i, t in enumerate((src.get('bullNews') or [])[:3])]
    down_lines = [fmt_down_theme(news_to_theme(t), i+1) for i, t in enumerate((src.get('bearNews') or [])[:3])]

    # 开盘前瞻（R72 起为顶层 openOutlook.content，带日期；周末/周一均适用）
    _oo = D.get('openOutlook') or {}
    monday_outlook = (_oo.get('content') or '').replace('\n', ' ').strip()

    # 顺序：美股 → 开盘前瞻 → 要闻 → AI预测（周一板块） → 利好 → 利空
    parts = [
        '🌐 https://chiuzzzjamm.github.io/market-dashboard',
        f"📊 美股：{us_line}",
        f"📈 前瞻：{monday_outlook}" if monday_outlook else '',
        f"📰 要闻：\n{weekend_news}",
    ]
    # 2026-12-10 用户：「把 AI 预测删掉」——周末推送同样不再带 🎯 段。
    if up_lines:
        parts.append("✅ 利好：\n" + '\n'.join(up_lines))
    if down_lines:
        parts.append("⚠️ 利空：\n" + '\n'.join(down_lines))
    desp = '\n\n'.join(parts)
    # 2026-12-29 新口径：weekendNews.pushText（全球要闻+周五美股→A股情绪/下一交易日+满分100评分）
    _wt = str(w.get('pushText') or '').strip()
    if _wt and str(w.get('pushDate') or '')[:10] == str(w.get('date') or '')[:10]:
        desp = '\n\n'.join(['🌐 https://chiuzzjamm.github.io/market-dashboard', _wt])

elif mode == 'brief':
    # R98k→R99：🌟 开盘精选推送（每日 10:00 自动化）。
    # R99：删掉 📊指数快照与 💡情绪段（与 📖 分析重复）；📖 分析（原深度分析）挪到最上；
    # 不含集合竞价内容，只讲开盘后板块情绪与资金情绪；随后 🌟 精选清单。
    db = D.get('duanban') or {}
    st = db.get('brief') or {}
    picks = st.get('picks') or []
    # 2026-11-25 用户口径（PROJECT-MEMORY 24.200）：开盘精选不再产个股，
    # brief 只有 marketLine/sentiment/pushText。旧判定以 picks 非空为前提 →
    # 口径改完后推送被静默跳过（2026-11-26 实测），故改为「有分析文字即推」。
    _has_text = bool(str(st.get('pushText') or '').strip() or str(st.get('sentiment') or '').strip())
    if not picks and not _has_text:
        print('[warn] duanban.brief 缺失/为空，跳过推送'); sys.exit(0)
    _d = str(st.get('date') or '')
    # 2026-12-29 用户口径：10:00 不推荐精选标的 → 标题与正文都不再带「精选/名单」，只推开盘半小时分析
    title = f"[开盘半小时] {_d[5:].replace('-','/')} 情绪·资金·板块"
    pt = str(st.get('pushText') or '').strip() or str(st.get('sentiment') or '').strip()
    desp_parts = [
        '🌐 https://chiuzzzjamm.github.io/market-dashboard',
        '📖 分析：' + pt.replace('\n', ' '),
    ]
    # 2026-12-11：原 R100z324「连板补涨映射」段已删除——生产端（update_brief 的 spillover、
    # theme_cands.py、.theme_plan.json）早已整块下线，这里 `st.get('spillover')` 恒为空，
    # 是永远不会触发的死消费者（会让人误以为功能还在）。
    desp = '\n\n'.join(desp_parts)

elif mode == 'krjp':
    # 2026-12-29：周一 8:00 规格的「日韩开盘」快讯——只推 KOSPI/日经 + 板块表现（不含个股）。
    # 可用 `bash run_push.sh krjp` 手动发；当前排程未启用（用户选「只改文案不动排程」）。
    pano = D.get('panorama') or {}
    krjp = build_krjp_line(pano)
    if not krjp or krjp.endswith('详见网页'):
        print('[warn] panorama 日韩数据缺失，跳过 krjp 推送'); sys.exit(0)
    _mk = {m.get('key'): m for m in (pano.get('markets') or []) if isinstance(m, dict)}
    def _ix(mk2):
        m2 = _mk.get(mk2) or {}
        for it in (m2.get('indices') or [])[:1]:
            if it and it.get('changePct') is not None:
                return fmt_pct(it.get('changePct'))
        return ''
    title = f"[日韩早盘] KOSPI{_ix('kr')} 日经{_ix('jp')}"
    desp = krjp

else:
    print('unknown mode'); sys.exit(1)

# 推送
try:
    cfg = json.load(open('.notify-config.json'))
    sendkeys = [r['sendkey'] for r in (cfg.get('recipients') or [])]
except Exception as e:
    print('[warn] 读取 .notify-config.json 失败，跳过推送:', e); sys.exit(0)
if not sendkeys:
    print('[warn] 无有效 sendkey，跳过推送'); sys.exit(0)
DRY = os.environ.get('PUSH_DRY') == '1'
print('=== TITLE ===')
print(title)
print('=== DESP ===')
print(desp)
# R100z53：原写法 `print('=== sendkeys ===', sendkeys)` 会把完整 SendKey 吐到 stdout，
# 而这段输出会被自动化日志 / AI 会话原文完整留下 → 等于把当前在用的 key 又泄露一遍
# （历史泄漏的教训没记到实时路径上）。改为只显示「条数 + 每段首尾 4 位」，够排障又不泄密。
def _mask_key(k):
    k = str(k)
    return f'{k[:4]}…{k[-4:]}({len(k)})' if len(k) > 12 else '(异常长度，不打印)'
print('=== sendkeys ===', len(sendkeys), '个:', [_mask_key(k) for k in sendkeys])
if DRY:
    print('[DRY-RUN] 未实际发送')
    sys.exit(0)

# 2026-12-09 用户：「分两次了，但是还没显示全」+ 截图底部「今日免费额度:2/5」——
# 真相有两层，我 12-06 的「拆条」方向是错的：
#   ① Server酱免费版 **5 条/天**，我们 4 次推送 × 2 个 sendkey 已经吃满，
#      再拆条 → 额度耗尽，后面的内容直接被额度提示顶掉；
#   ② 单条 desp 实际可显示约 **2048 字节 ≈ 650 汉字**，1800 字符（≈5400 字节）照样被截断。
# 所以正确做法不是拆条，是**压到一条 650 字以内**，完整内容留在页面。
_MAX_CHARS = 1250


def _shrink(desp, limit=_MAX_CHARS):
    """超长时：先按「软配额」压缩各段（保留所有段落），再不够才整段删。

    2026-12-10 三次修正：
      ① 旧版整段删 → 利好利空全没，只剩 AI 预测；
      ② 加段配额 → 前瞻被整段删（读者看不到结论）；
      ③ 现在：总量不超就不动；超了先给每段软配额（📈 380 / ✅ 260 / ⚠️ 240 …），
         这样「美股+前瞻+利好+利空」都能留，只是各自变短；仍超才按优先级删最低的段。
    """
    text = str(desp or '')
    if len(text) <= limit:
        return text
    # 按比例缩放，不写死绝对值：原文 1897 字 → 每段留 74%，2286 字 → 留 61%。
    # 这样「尽量显示全」，而且不同模式（us/weekend）自动适配各自的预算。
    _ratio = max(0.45, limit / float(len(text) or 1))
    RANK = {'🎯': 100, '📈': 96, '✅': 92, '⚠️': 88, '💡': 80, '📊': 70,
            '📉': 55, '💰': 50, '📰': 20, '🌏': 12, '🔥': 8, '🔴': 8, '🌐': 66}

    KEYS = ('🎯', '📈', '✅', '⚠️', '💡', '📊', '📰', '🌏', '💰', '📉', '🔥', '🔴', '🌐')

    def _head(seg):
        t = seg.strip()
        for k in KEYS:
            if t.startswith(k):
                return k
        return ''

    segs = [x for x in text.split('\n\n') if x.strip()]
    capped = []
    for seg in segs:
        keep = max(60, int(len(seg) * _ratio))
        if len(seg) > keep:
            seg = seg[:keep].rstrip('，、； ') + '…'
        capped.append(seg)
    segs = capped
    while sum(len(x) + 2 for x in segs) > limit and len(segs) > 1:
        idx = min(range(len(segs)), key=lambda i: (RANK.get(_head(segs[i]), 35), -len(segs[i])))
        segs.pop(idx)
    out = '\n\n'.join(segs)
    if len(out) > limit:
        longest = max(range(len(segs)), key=lambda i: len(segs[i]))
        over = len(out) - limit + 6
        segs[longest] = segs[longest][:max(40, len(segs[longest]) - over)] + '…'
        out = '\n\n'.join(segs)
    return out


# A股收盘版历史 1382 字可完整显示（未被投诉），只对周末/超长版压缩；
# 另外清掉被截断后留下的「3. …」孤行，避免正文尾巴像没写完。
def _tidy(t):
    keep = []
    for ln in str(t).split('\n'):
        if re.match(r'^\s*\d+\.\s*[…]?\s*$', ln):
            continue
        keep.append(ln)
    return '\n'.join(keep).strip()

# 阈值按**字节**判：ashare 原文 2790 字节历史上能完整显示 → 不压；
# weekend 6115 字节、us 5000+ 字节必压。
_DESP = _tidy(_shrink(desp)) if len(desp.encode()) > 3000 else _tidy(desp)
if len(_DESP) < len(str(desp or '')):
    print('[push] 正文 %d → %d 字（单条上限 %d，完整版见页面）'
          % (len(str(desp or '')), len(_DESP), _MAX_CHARS))

for sendkey in sendkeys:
    url = f'https://sctapi.ftqq.com/{sendkey}.send'
  
    req = urllib.request.Request(url, data=json.dumps(
        {'title': title, 'desp': _DESP}, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'})
    last_err = ''
    for attempt in range(1, 4):
        try:
            resp = urllib.request.urlopen(req, timeout=15)
            print('push ok:', _mask_key(sendkey), title, resp.read().decode('utf-8')[:90]); break
        except Exception as e:
            last_err = str(e)
            print('push attempt', attempt, 'failed:', _mask_key(sendkey), e)
            if attempt < 3: time.sleep(3)
    else:
        print('push failed after 3 attempts:', _mask_key(sendkey), last_err)
