#!/bin/bash
# 每日市场看板自动部署脚本
# 用法: ./deploy.sh
# 说明: 更新 index.html 版本戳后，用部署专用 SSH 私钥推送到 GitHub，触发 GitHub Pages 自动部署
#       不再依赖 GitHub PAT（token 复制易截断），改用项目内 .deploy_key 私钥。

set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO_DIR"

# 自动化环境 PATH 可能缺失 python3 / node，显式定位（与 run_push.sh 一致）
PY=$(command -v python3 2>/dev/null || ls /Users/loccco/.workbuddy/binaries/python/versions/*/bin/python3 2>/dev/null | tail -1)
NODE=$(command -v node 2>/dev/null || ls /Users/loccco/.workbuddy/binaries/node/versions/*/bin/node 2>/dev/null | tail -1)
if [ -z "$PY" ]; then echo "❌ 找不到 python3"; exit 1; fi
if [ -z "$NODE" ]; then echo "❌ 找不到 node"; exit 1; fi
echo "[info] using python3: $PY | node: $NODE"

# ---------- R100z3xx（2026-11-27）：把「本脚本由已持 data 锁的任务调用」显式告知子脚本 ----------
# deploy 内部有一批会写 data.js 的步骤（pool_success / alert_gap / ledger_doctor …），
# 它们各自 acquire 同一把锁 → 被**父任务自己的锁**挡住。2026-11-27 09:53 实测三处
# `[FAIL] 拿不到 data 锁`：成功池归集、距异动、台账诊断当天的 data.js 部分都没写，
# 而这三处都自报「不影响部署」，最容易被当成噪音漏掉（连续几天就会是「某块数据突然不更新」）。
# 判定只用锁文件本身：锁存在且心跳未僵死 → 导出它的 task 标签；没锁就不导出，
# 子脚本照常抢锁（被别人持有时该等就等，行为完全不变）。
LOCK_FILE="$REPO_DIR/.pipeline-data.lock"
if [[ -f "$LOCK_FILE" ]]; then
    LOCK_TASK=$("$PY" - "$LOCK_FILE" <<'PYEOF'
import json, sys, time
try:
    m = json.load(open(sys.argv[1], encoding='utf-8'))
    age = time.time() - float(m.get('beat') or m.get('ts') or 0)
    print((m.get('task') or '') if age <= 3600 else '')
except Exception:
    print('')
PYEOF
)
    if [[ -n "$LOCK_TASK" ]]; then
        export PIPELINE_LOCK_TASK="$LOCK_TASK"
        echo "[lock] 继承 data 锁 task=${LOCK_TASK}：内部写盘步骤按同链放行（不重复抢锁）"
    fi
fi

# ---------- 配置 git 使用部署专用 SSH 私钥 ----------
DEPLOY_KEY="$REPO_DIR/.deploy_key"
if [[ ! -f "$DEPLOY_KEY" ]]; then
    echo "❌ 找不到部署私钥: $DEPLOY_KEY"
    echo "   请确认 .deploy_key 存在于项目目录（由本机生成，不可提交到仓库）。"
    exit 1
fi

# 第三层兜底用的可达 IP（2026-11-24 08:30 实测：按主机名走的 443/22 全断，下面这些仍能认证）
# 140.82.112.3 / 140.82.112.4 是 github.com 的 SSH 入口，20.205.243.166 是亚太节点。
FALLBACK_IPS="${FALLBACK_IPS:-140.82.112.3 140.82.112.4 20.205.243.166}"

# 用 GIT_SSH_COMMAND 显式指定私钥，不依赖 ssh-agent / macOS keychain，适合自动化环境
# 注意：本环境 22 端口 SSH 被协议级过滤，改用 GitHub 的 443 端口 SSH（ssh.github.com:443）
# ⚠️ 私钥路径必须用双引号包进 -i 的参数里：项目目录名含空格（"market dashboard"），
#    不加引号会被 ssh 拆成 `Identity file /Users/.../market` + 主机名 `dashboard/.deploy_key`，
#    表现为 "Could not resolve hostname dashboard/.deploy_key"（2026-10-04 实测踩坑）。
#    这里用 -F 传临时 config 避免 shell 分词，最稳妥。
# R100z285：原来是 `mktemp -t gitssh.XXXXXX` + `trap 'rm -f' EXIT` —— 每次 push 一个新名字，
# 而**沙箱把 rm 接管成「移到废纸篓」**（不报错、也不真删），于是每部署一次就留一个
# `gitssh.*.XXXX` 垃圾（2026-10-30 实测废纸篓里就躺着一个 202 字节的）。
# 改固定路径 + 覆盖写 + 永不删除：下面整段内容是常量（只取决于 $DEPLOY_KEY），幂等；
# 两个 deploy 同时写同一份内容也无害（deploy.sh 本来就要持 pipeline 锁）。
SSH_CFG="${TMPDIR:-/tmp}/mdashboard_gitssh.conf"
( umask 077; : > "$SSH_CFG" )
{
    # Host 必须与 remote URL 里的主机名一致（ssh://git@ssh.github.com:443/...），
    # 否则整段配置不匹配、被 ssh 静默忽略 → 回落到默认密钥 → Permission denied (publickey)。
    echo "Host ssh.github.com"
    echo "  HostName ssh.github.com"
    echo "  Port 443"
    echo "  User git"
    echo "  IdentityFile \"$DEPLOY_KEY\""
    echo "  IdentitiesOnly yes"
    echo "  StrictHostKeyChecking no"
    echo "  BatchMode yes"
    # R100z306：补一个 22 端口的 Host 块。443 被中间设备 reset 时（2026-11-04 两次实测），
    # 22 有时还通——没有这一段，走 22 的那次重试就拿不到密钥，会伪装成「公钥没加」。
    echo "Host github.com"
    echo "  HostName github.com"
    echo "  Port 22"
    echo "  User git"
    echo "  IdentityFile \"$DEPLOY_KEY\""
    echo "  IdentitiesOnly yes"
    echo "  StrictHostKeyChecking no"
    echo "  BatchMode yes"
    # R100z307（2026-11-24 08:30 实测）：ssh.github.com:443 与 github.com:22 同时被
    # 掐（github.com 解析到 140.82.112.35，握手即断），而 140.82.112.3 / 20.205.243.166
    # 的 22 端口仍能完成 SSH 认证 —— 按主机名走的重试永远试不到这两个 IP。
    # 所以给可达 IP 各配一个 Host 块，第三层兜底才有密钥可用。
    for _ip in $FALLBACK_IPS; do
        echo "Host $_ip"
        echo "  HostName $_ip"
        echo "  Port 22"
        echo "  User git"
        echo "  IdentityFile \"$DEPLOY_KEY\""
        echo "  IdentitiesOnly yes"
        echo "  StrictHostKeyChecking no"
        echo "  BatchMode yes"
    done
} > "$SSH_CFG"
export GIT_SSH_COMMAND="ssh -F \"$SSH_CFG\""

# remote 统一使用 SSH over 443 地址（绕过 22 端口过滤）
git remote set-url origin "ssh://git@ssh.github.com:443/ChiuZzzJamm/market-dashboard.git"

# ---------- 更新缓存版本号（防浏览器/CDN 缓存）----------
echo "📈 更新 data.js 版本戳防止浏览器/CDN缓存..."
"$PY" - <<'PY'
import re, pathlib, time
p = pathlib.Path("index.html")
t = p.read_text(encoding="utf-8")
ts = time.strftime("%Y%m%d%H%M")
t2 = re.sub(r'((?:data\.slim\.js|data\.pages\.js|data\.js|klines\.js|news\.js)\?v=)\d+', r'\g<1>' + ts, t)
t2 = re.sub(r"(window\.__ASSET_V__=')\d+(')", r'\g<1>' + ts + r'\g<2>', t2)
p.write_text(t2, encoding="utf-8")
print("version stamp updated to", ts)
PY

# ---------- 生成网页瘦身数据（data.slim.js + data.pages.js + 分片）----------
echo "📦 生成瘦身数据 data.slim.js + data.pages.js + K线/消息分片 ..."
"$PY" split_web_data.py || { echo "❌ split_web_data.py 失败"; exit 1; }

# ---------- 校验 data.js 语法 ----------
echo "🔍 校验 data.js 语法..."
"$NODE" --check data.js
"$NODE" --check data.slim.js
"$NODE" --check data.pages.js

# ---------- R100z205：index.html 内联 JS 语法闸门（**阻断**）----------
# 背景（2026-10-25）：此前只校验 data.js。而白屏有两种坏法——data.js 语法坏（已拦）、
# index.html 的 30 万字符内联 <script> 语法坏（**从来没拦过**）。后者更隐蔽：
# 改渲染代码少一个括号、删死函数多留一个 `}`，data.js 依旧完美，audit 75 项全绿
# （它查数据契约与字符串，不做 JS 解析），check_code 的 K1 也只查 py/sh 与 data.js，
# 于是闸门全绿 → 直接推上线 → 用户打开白屏。
# 那天删 newsTag/shortDate 是我手工抽出来验过才敢推的——「靠人记得验」的环节不能留。
echo "🔍 校验 index.html 内联 JS 语法（check_inline_js.py）..."
# ⚠️ 与 check_code 一样：不能写成 `if ! "$PY" x.py | tail`（管道退出码取 tail，恒 0）。
if ! "$PY" check_inline_js.py; then
    echo "❌ index.html 内联 JS 语法未通过，已阻断部署（推上去就是白屏）。"
    echo "   处理办法：按上面给的行号修 index.html；确需紧急推送用 SKIP_AUDIT=1 ./deploy.sh"
    exit 1
fi

# ---------- R100z157：要闻信息等级 + 盘面杂音剔除（确定性脚本，零网络，绝不阻断部署）----------
# 背景：用户以为「要闻按信息等级排列」，实际组内完全按 AI 写入顺序渲染；杂音正则也只护个股层。
# sweep_news.py 给五节要闻逐条打 level（重点/关注/常规）并组内稳定排序，同时剔除
# 「N只股涨停/附股/炸板」这类盘面统计噪音。放在 enrich_policy 之前：政策解码读的是清洗后的要闻。
# 幂等、异常 exit 0，绝不阻断部署。
echo "🗞️ 要闻等级排序与杂音剔除（sweep_news.py）..."
"$PY" sweep_news.py || true

# ---------- R100z157：市场结构面（宽度/拥挤度/连板空间，确定性脚本，零网络，绝不阻断部署）----------
# 背景：A 股收盘只有「涨跌家数 + 涨停跌停」一行平铺，没有结构性判断；美股侧有 outlook 风险维度，
# A 股侧缺对称的量化小节。market_structure.py 从 ashare.breadth/lianban 确定性推导涨跌比区间、
# 涨跌停比、连板高度、高位分歧率、接力拥挤度，并用 market_structure.json 台账算 5 个交易日趋势。
# 位置在部署前、审计前：structure 参与 audit 的 data 契约检查。幂等（同 tradeDate 覆盖），异常 exit 0。
echo "📐 生成市场结构面（market_structure.py）..."
"$PY" market_structure.py || true

# ---------- R100z157：机械候选 vs 自选补位标注（确定性脚本，零网络，绝不阻断部署）----------
# 背景：08:30 的 AI 预测吃的是前一交易日 16:00 入库的 stock_pool.json，实测 6 板块候选只有
# 1/1/0/6/0/2 只，AI 大量「自选补位」在页面上与机械候选长得一模一样，用户无法核验。
# annotate_pool_meta.py 给每只标的打 poolHit、给 aiPrediction 加 poolMeta（快照日期/候选数/
# 命中数/有效期），让「哪些是机械选的、快照什么时候失效」在页面直接可见。异常 exit 0。
echo "🧷 标注机械候选与自选补位（annotate_pool_meta.py）..."
"$PY" annotate_pool_meta.py || true

# ---------- R100z111：政策信号解码前置刷新（一次接入全部自动化）----------
# 背景：此前只有 19:30 叙事步在 prompt 里手动调用 enrich_policy.py；07:00 美股收盘 /
# 周日 22:00 周末汇总同样会整体替换五节要闻，但 policySignals 不刷新 → 政策面板要滞后到
# 下一个交易日 19:30 才更新（用户 2026-10-10 反馈「包含央行的内容没进政策解码」链路缺口之一）。
# enrich_policy 零网络纯函数、任何异常兜底写空数组并 exit 0，绝不阻断部署；幂等可重复执行。
echo "📜 刷新政策信号解码（enrich_policy.py）..."
"$PY" enrich_policy.py || true

# ---------- R100z325：个股题材标签（同花顺 F10 概念题材页）----------
# 标的 pill 原来显示同花顺一级行业，而行业是静态分类、跟不上题材（浙文影业=纺织制造，
# 实际炒短剧游戏/AI应用）。本步抓当天展示的约 300 只票的概念，写 data.js 顶层
# stockConcepts；同日缓存 .concept_cache/ 复用，重复部署不重复抓。
# 单只失败不影响其它票；全失败时脚本保留旧节点（抓不到 ≠ 没有），exit 0 不阻断部署。
echo "🏷️  抓个股题材概念（stock_concept.py）..."
"$PY" stock_concept.py || true

# ---------- R100z326：要闻的题材标签 + 同题材池内候选 ----------
# 要闻 impacts[].theme 一直是同花顺行业（煤炭开采加工/军工装备），跟题材对不上。
# 本步用该条要闻 8 只标的的同花顺概念反推「这条要闻在说什么题材」（≥2 只共享才算），
# 再拿题材去断板/陈学长池找同题材且形态就绪的标的，写回条目内的 themeTags / poolHits
# （嵌在要闻条目里，不新建模块）。口径与 pill 共用 stock_concept.is_generic。
echo "🏷️  要闻题材标注后移至「反包成功池」之后（见下文 news_theme.py）"
# R100z390（2026-11-27）：本步必须排在 pool_success **之后**。pool_success 会把当日 ≥+7% 的票
# 从确认池/观察池移进成功池；若先按旧池标好 poolHits 再移池，G62 会判「池内候选不在断板/陈学长池里」
# 直接 FAIL 拦住部署（2026-11-27 实测 5 处：赛腾股份/超声电子/骏亚科技/超颖电子）。真正的调用见下文。

# ---------- R100z327：题材行的「池内同题材候选」 ----------
# 原来这行由前端按行业算，而「通用设备」这种大类会把同一批票挂到五个题材下（光伏里出现

# ---------- R100z117 前瞻层 + 信号闭环（确定性脚本，兜底写空 exit 0，绝不阻断部署）----------
# macro_calendar.py：未来 45 日确定性宏观事件（FOMC/GDP/CPI/PPI/MLF/LPR/工增固投社零），零网络纯函数；
# strategy_engine.py：聚合政策/AI预测/断板反包三类信号为盘前关注清单+仓位纪律，并写入回测反馈闭环。
# 两者均读整份 data.js 仅新增顶层键、改写整文件，与 enrich_policy 同机制、互不覆盖其它键。
echo "📅 生成宏观事件日历（macro_calendar.py）..."
"$PY" macro_calendar.py || true

# ---------- R100z247：趋势档必须在 strategy_engine **之前**重算 ----------
# 为什么加这一步（2026-10-27 实测）：原顺序只有 16:00 数据步跑 trend_state.py，而它读的
# stkKlines 指数日线要等 19:30 的 embed_klines 才刷到当日 → 16:00 算出来 asOf 恒为 T−1，
# 页面显示「上证 3697.52、下方 2.52%」，而当日真实收盘 3648.30、下方 3.44%、60 日分位 0%。
# 档位方向两天都是「弱」所以没炸，正是这种「结论对、数字旧」最难被发现。
# deploy 跑在 embed_klines 之后，此时指数日线已是当日 → 这里重算一次 asOf 就对齐了。
# 必须排在 strategy_engine 前面：strategy_engine 读 trendState.marketCapPct 当仓位上限，
# 顺序反了会让仓位纪律滞后一天（日历说 6-7 成、趋势已判「弱」却没压下去）。
# 指数日线仍不是当日时（如 10:00 早盘部署）脚本自己会产出 staleNote 明示，不编造。
# R100z278：这里同样带 --fetch（**不是**只靠 embed_klines 那一份）。理由是两个失效面互不覆盖：
#   · embed_klines 抓的是全站几百只，任一步异常整批跳过（脚本策略是「不清场、不阻断」），
#     指数那 5 根可能一起没刷到；
#   · --fetch 只抓 5 个指数、失败是软失败（退回 stkKlines 既有日线 + staleNote 自曝），
#     不会崩、不会清场，多花 <3 秒。所以它在 deploy 里是「第二源」而不是「重复劳动」。
# 两道都拿不到当日 → G57（asOf 必须==tradeDate）会 FAIL 拦部署，宁可不发也不发旧点位。
echo "📉 重算指数趋势档（trend_state.py --write --fetch）..."
"$PY" trend_state.py --write --fetch || true

echo "🎯 生成盘前策略闭环（strategy_engine.py）..."
"$PY" strategy_engine.py || true

# ---------- R100z367：ATR 止损锚与顶层 K 线同源重算 ----------
# atr_stop 的「涨停日最低价」锚是从顶层 stkKlines 反查的，而 16:00 数据步跑 atr_stop 时
# stkKlines 还没被 19:30 的 embed_klines 重新抓过（前复权基准一旦平移，同一根 bar 的最低价就变了）。
# 结果 G 闸「atrStops 止损 X ≠ 涨停日最低 Y」必 FAIL（2026-11-26 国光股份 7.90 vs 7.75 即此）。
# deploy 跑在 embed_klines 之后，这里按当前 stkKlines 重算一次即可对齐；幂等、只改 atrStops。
echo "🔧 重算 ATR 止损锚（atr_stop.py）..."
"$PY" atr_stop.py > /dev/null || true

# ---------- R100z158：回填历史行业基准（零网络，读 git 历史 data.js，绝不阻断部署）----------
# 回测口径改「同源行业基准」后（量纲错配修复），历史预测日的超额要拿当日的行业中位当尺子。
# 每次部署顺手把缺的历史行业基准补进 market_bench.json[history]，保证回测台账随时可重算、
# 不依赖手工补跑。同一 tradeDate 取最新提交、只补不改、幂等，异常 exit 0 兜底不阻断。
echo "📐 回填历史行业基准（market_bench.py --backfill-bench）..."
"$PY" market_bench.py --backfill-bench || true

# ---------- R100z167：页头时间戳归一（必须在审计闸门之前）----------
# 背景：顶层 updatedAt 原先被 5 个脚本各自覆盖（谁最后跑谁赢），实测 A股 17:20 已更新、
# 页头还停在「16:01（韩股/日经）」。此脚本从各分格戳（ashare/us/panorama/四模块/stopTrack）
# 取最大时间戳，生成唯一来源的页头文案；幂等、只改一个字段、异常 exit 0 不阻断。
# 放在审计之前是为了让 G28（数据新鲜度一致性）看到归一后的结果。
echo "🕒 归一时间戳（refresh_stamp.py）..."
"$PY" refresh_stamp.py || true

# ---------- R100z168：个股简称对齐 + 硬风险 red 清出推荐位 ----------
# 背景（用户第二次问「怎么那么多遗留问题」后浮出来的两层）：
#   ① 简称层：AI 写要闻凭记忆填 name，实测 7 只已更名（韦尔股份→豪威集团、银泰黄金→
#      山金国际、郑煤机→中创智领…），其中 600079 人福医药→ST人福、600311 荣华实业→
#      *ST荣华 已戴帽却显示成正常公司，还被摆在「板块受益标的」里。sync_names.py 以
#      行情源为准校正（清洗空白/全角/除权前缀后再比，不误改「粤 传 媒」「XD工商银」）。
#   ② 风险层：stock_risk_blacklist 每天算 red，但只有 update_brief 会过滤；
#      check_duanban / breakout_pool 不读 → 603330 天洋新材
#      10-09 就公告减持，到 10-21 仍挂在「断板确认池」「量化筛选」里当推荐标的。
#      risk_gate.py 把 red 清出四个推荐池（公告日晚于交易日的「盘后新披露」保留：
#      当日盘中不可知，指标有效，次日 10:00 自动剔）。
# 两个脚本都幂等、原子写；sync_names 异常 exit 0 不阻断（外部源抖动不该拦住部署）。
# ⚠️ risk_gate 自 R100z276 起**不再无条件放行**：见下面独立段落，有残留就拦。
echo "🏷️  对齐个股简称（sync_names.py）..."
"$PY" sync_names.py --write || true

# ---------- 硬风险红灯闸（R100z276，2026-10-29 用户拍板「不能靠自律」）----------
# 原先是 `risk_gate.py --write || true`：一刀切放行，失败也不拦。等于这层防线全靠自觉。
# 现在按用户口径分两档：
#   · 红灯标的清完**仍在推荐位**          → 拦部署（真事故，红灯不该带着上线）
#   · 黑名单核心维度**全挂**（源不可达）  → 放行，但必须显式打标，
#     部署输出与报告里不许写成「已核查无风险」——「没查到」不等于「没风险」。
# 覆盖度由 risk_gate.py --coverage 判定（核心维度清单只写一处，不在 bash 里再抄一份）。
echo "🛡️  硬风险 red 清出推荐位（risk_gate.py）..."
RG_RC=0
"$PY" risk_gate.py --write || RG_RC=$?
RG_COV="$("$PY" risk_gate.py --coverage 2>/dev/null | head -1 || true)"
case "$RG_COV" in
    full|partial) ;;
    *) RG_COV=none ;;
esac
if [ "$RG_COV" = "none" ]; then
    echo "⚠️  黑名单核心维度全部未核查（源不可达/名单缺失）→ 本次**未做红灯剔除**，按口径放行"
    echo "    ⚠️ 报告里必须写明「本次未做红灯剔除」，不得写「已核查无风险」（G24 会拦）。"
elif ! "$PY" risk_gate.py --check; then
    echo "❌ 红灯标的仍在推荐位 → 拒绝部署。"
    echo "   可能原因：risk_gate 与池写入顺序冲突（先剔后被重算覆盖），或 data.js 被手改过。"
    exit 1
fi
if [ "$RG_RC" -ne 0 ]; then
    echo "⚠️  risk_gate.py --write 退出码 ${RG_RC}（已用 --check 复核残留）"
fi

# ---------- R100z224：板块买点（承接/不追/证伪）补齐 ----------
# 背景：entry_zone.py 原本只在 08:30 的 prompt 里被调 `--write`。而 aiPrediction.sectors 是
# 周日 22:00 写完并部署的 → 周日晚上到周一早上这一段，6 个预测板块**没有 fundCheck/entry**，
# 要等周一 08:30 才补上。买点是最该在「下单前」就有的东西，不该晚 10 小时。
# 下沉到 deploy.sh 后，任何一次部署（22:00 / 08:30 / 10:00）都会补齐，且幂等。
# 异常 exit 0 不阻断：板块日线抓不到时它只删掉过期 entry、不编造数字（显式降级交给页面）。
# 放在审计之前，让审计看到的是补齐后的终态。
echo "🎯 补齐板块买点（entry_zone.py --write）..."
"$PY" entry_zone.py --write || true

# ---------- 2026-12-17：所有数据步写完后再生成一次瘦身数据 ----------
# 事故：split 只在脚本开头跑过一次，而后续 enrich_policy / stock_concept / trend_state / news_theme /
# ledger_doctor 等都会改 data.js —— 结果推送的 data.slim.js / data.pages.js 落后于 data.js。
# 这里在审计前重跑一次（幂等、纯派生、不改 data.js），保证页面拿到的就是终态数据。
echo "📦 重生成瘦身数据（数据步全部完成后）..."
"$PY" split_web_data.py || { echo "❌ split_web_data.py 失败"; exit 1; }
"$NODE" --check data.slim.js && "$NODE" --check data.pages.js

# ---------- R100z53：审计闸门下沉（一次性覆盖五条自动化）----------
# 背景（子代理对账 P0-1）：此前只有 19:30 / 周末两条 automation 的 prompt 里手写了
# 「deploy 前先跑 audit_pipeline」，07:00 / 08:30 / 10:00 三条没有 → 那三条改完代码可以直接 push，
# 闸门等于没有。下沉到 deploy.sh 后，不管哪条任务调它，闸口都在同一处。
# 退出码：audit_pipeline.py 0=无 FAIL，1=有 FAIL。WARN 不拦（WARN 是历史遗留归对应任务处理）。
if [ "${SKIP_AUDIT:-0}" != "1" ]; then
    # 池内分时承接（R100z389）：腾讯分钟线 → intraday_minute.json（页面「分时」行）
echo "📈 分时承接体检（intraday_pool.py --write）..."
"$PY" intraday_pool.py --write --limit 300 --if-fresh || echo "[warn] 分时体检失败，页面只是不显示那一行（不影响部署）"

# 反包成功池（2026-11-26）：确认/观察池里当日 ≥+7% 的票移进 success，再从原池移除
echo "🚀 反包成功池（pool_success.py --write）..."
"$PY" pool_success.py --write || echo "[warn] 成功池归集失败（不影响部署，票会留在确认池）"

# 要闻题材 + 同题材池内候选（R100z326）：必须在 pool_success 之后跑，否则 poolHits 会指向
# 已被移进成功池的票，G62 判「池内候选不在池里」FAIL（R100z390，2026-11-27 实测拦住部署）。
echo "🏷️  标注要闻题材与池内候选（news_theme.py）..."
"$PY" news_theme.py || true

# 学习台账：把已结算样本按判据分箱，反证 ≥3 例就报警（2026-11-28 用户：每天进化）
echo "📚 学习台账（learn_ledger.py --write）..."
"$PY" learn_ledger.py --write 2>&1 | tail -14 || echo "[warn] 学习台账失败（不影响部署）"

# 政策信号台账：记录当日信号 + 板块涨幅快照，次日结算命中率（2026-11-28 用户）
echo "🏛 政策信号台账（policy_ledger.py --write）..."
"$PY" policy_ledger.py --write 2>&1 | tail -6 || echo "[warn] 政策台账失败（不影响部署）"

# 反包质量：成功池拆「主动/情绪」（2026-11-28 用户：看量能关系与斜率，不看封板时间）
echo "🎯 反包质量判定（rebound_quality.py --write）..."
"$PY" rebound_quality.py --write --limit 90 || echo "[warn] 反包质量判定失败（不影响部署，卡片少一枚标记）"

# 反包登记复盘（R100z388）：读 rebound_log.json 算证据 → rebound_review.json（页面 fetch）
echo "🔍 反包登记复盘（rebound_review.py --write）..."
"$PY" rebound_review.py --harvest-fail --write || echo "[warn] 反包复盘失败，页面只是不显示均值（不影响部署）"

# 连板标的「距异动」点数（R100z382）：按交易所偏离值口径算好写进 duanban.alertGap。
echo "📐 距异动点数（alert_gap.py --write）..."
"$PY" alert_gap.py --write || echo "[warn] 距异动计算失败，页面只是不显示这个标（不影响部署）"

# 台账诊断闭环（R100z380）：在审计之前跑，G82 才有 ledgerDiag 可查。
# 只写 data.js 的 ledgerDiag + ledger_actions.json / ledger_weights.json；不改任何交易规则。
echo "🩺 台账诊断（ledger_doctor.py --write --quiet）..."
"$PY" ledger_doctor.py --write --quiet || echo "[warn] 台账诊断失败，G82 会拦下（不阻断 deploy 本身的其它检查）"

echo "🧪 运行流水线审计闸门（audit_pipeline.py，FAIL 将阻断部署）..."
    if ! "$PY" audit_pipeline.py; then
        echo "❌ 审计闸门未通过（存在 FAIL），已阻断部署，data.js / index.html 未推送。"
        echo "   处理办法：修掉对应 FAIL 后重跑 deploy.sh；"
        echo "   确需紧急推送时用：SKIP_AUDIT=1 ./deploy.sh"
        exit 1
    fi
    echo "✅ 审计闸门通过。"
    # 自动化体检（R100z169 新增，**非阻断**）：查的是 7 条自动化 prompt / 排程 / 死链 / 基线漂移，
    # 不是 data.js 内容。故意加 `|| true`——它是元层面体检，若哪天它自己判错，
    # 不应该把当天的行情部署一起拖死（那会变成新的单点故障）。
    # 需要它当闸门时手工跑：python3 check_automations.py；退出码 1=有 FAIL。
    if [ -f check_automations.py ]; then
        echo "🩺 自动化体检（check_automations.py，不阻断部署）..."
        "$PY" check_automations.py 2>&1 | tail -3 || true
    fi
    # 记忆体检（M0–M8，同样非阻断）：查 MEMORY.md 体积/路由可达/假未来陈述/归档索引对账。
    # 记忆坏了不会报错，只会安静返回错答案——这类问题只能靠固定判据定期扫。
    if [ -f check_memory.py ]; then
        echo "🧠 记忆体检（check_memory.py，不阻断部署）..."
        "$PY" check_memory.py --quiet 2>&1 | tail -6 || true
    fi
    # 脚本层体检（K1–K11，R100z179b **阻断**）：查的是「脚本怎么写盘」，不是 data.js 内容也不是 prompt。
    # 前四轮修的 bug 全在这一层（非原子写 / 非幂等回填 / 时间戳污染），而 audit 与 check_automations
    # 都看不见它 —— 于是同类问题换个脚本又冒出来。这里 FAIL 必须拦：语法错/裸写 data.js 的脚本
    # 推到线上就是白屏，没有「先上线再说」的余地。
    if [ -f check_code.py ]; then
        echo "🔧 脚本层体检（check_code.py，FAIL 将阻断部署）..."
        # ⚠️ 不能写成 `if ! "$PY" x.py | tail`：管道退出码取的是 tail 的（恒 0），
        #    闸门会变成永不触发。必须不带管道直接判。
        if ! "$PY" check_code.py; then
            echo "❌ 脚本层体检未通过（K1–K11 有 FAIL），已阻断部署。"
            echo "   处理办法：按上面提示修脚本；确需紧急推送用 SKIP_AUDIT=1 ./deploy.sh"
            exit 1
        fi
    fi
else
    echo "⚠️ SKIP_AUDIT=1 —— 已跳过审计闸门（非紧急请勿使用，失败会被追责）。"
fi

# ---------- 提交并推送 ----------
echo "📤 提交并推送到 GitHub（触发 GitHub Pages 自动部署）..."
# git add -A：纳入所有改动（含 .py 脚本），敏感文件（.deploy_key/.notify-config.json 等）已由 .gitignore 排除
# ⚠️ 本地记忆层 .workbuddy/（PROJECT-MEMORY.md + 归档-*.md，含家庭网络/路由器私有信息）已在 .gitignore 硬排除，
#    别手贱 `git add -f .workbuddy/` —— 那是公开仓库。
git add -A
if git diff --cached --quiet; then
    echo "ℹ️ 没有可提交的变更，仅确保远程最新..."
fi

# 有变更才提交
if ! git diff --cached --quiet; then
    git commit -m "update: $(date '+%Y-%m-%d %H:%M') market data"
fi

# ---------- 带重试的 push ----------
# R100z306（2026-11-04 09:1x，用户「部署一直失败，什么原因？修复一下」）：
# 原来只重试 3 次 × 固定 5 秒，且失败信息一律写「公钥可能没加」——但 04 日 00:38 与 08:57
# 两次真事故都不是凭证问题：`Connection closed by 140.82.113.35 port 443`，
# 同时 HTTPS `SSL_ERROR_SYSCALL`、而 `github.io` 200 正常 —— 是到 github.com 的连接被 reset。
# 于是三处改动：
#   ① 重试 5 次、退避 5/10/20/30/45 秒（抖动通常 1 分钟内恢复，固定 5 秒等于三次连发）；
#   ② 443 连续失败两次就改走 22 端口试一次（两条路都断才是真断），试完把 remote 换回来；
#   ③ 失败原因按探测分流：认证失败 / 连接被 reset / 其它，不再一律甩「公钥」。
SUCCESS() {
    # ---------- 刷新 jsDelivr 缓存（页面数据主源走 CDN，见 index.html 顶部注释）----------
for _f in data.slim.js data.pages.js intraday_web.json index.html; do
    curl -sS --max-time 15 "https://purge.jsdelivr.net/gh/ChiuZzzJamm/market-dashboard@main/$_f" >/dev/null 2>&1 || true
done
echo "🔄 已请求刷新 jsDelivr 边缘缓存（data.slim.js / data.pages.js / intraday_web.json / index.html）"

echo "✅ 推送成功！GitHub Pages 将在 1-2 分钟内自动部署。"
    echo "   公开访问地址: https://chiuzzzjamm.github.io/market-dashboard"
    exit 0
}
# `ssh -T` 认证成功时退出码也是 1（GitHub 不给 shell），所以只能看输出内容，不能看退出码
probe_ssh() {
    local out
    out=$(ssh -F "$SSH_CFG" -o ConnectTimeout=10 -o BatchMode=yes -T git@ssh.github.com 2>&1 || true)
    case "$out" in
        *"successfully authenticated"*) echo "ok" ;;
        *"Permission denied"*|*"publickey"*) echo "auth" ;;
        *"Connection closed"*|*"Connection reset"*|*"Connection timed out"*|*"Connection refused"*|*"kex_exchange"*) echo "net" ;;
        *) echo "other" ;;
    esac
}

REMOTE_443="ssh://git@ssh.github.com:443/ChiuZzzJamm/market-dashboard.git"
REMOTE_22="ssh://git@github.com/ChiuZzzJamm/market-dashboard.git"
DELAYS="5 10 20 30 45"
i=0
for d in $DELAYS; do
    i=$((i + 1))
    echo "   推送尝试 $i/5..."
    if GIT_TERMINAL_PROMPT=0 git push origin main 2>&1; then SUCCESS; fi

    # 443 连挂两次 → 换 22 试一次（成功后 remote 保持在 22，下次直接走通的这条路）
    if [ "$i" -eq 2 ]; then
        echo "   443 已连续失败 2 次，改走 22 端口试一次..."
        git remote set-url origin "$REMOTE_22"
        if GIT_TERMINAL_PROMPT=0 git push origin main 2>&1; then SUCCESS; fi
        git remote set-url origin "$REMOTE_443"
        echo "   22 也不通，换回 443。"
    fi

    # 第三层：按主机名的两条路都断时，逐个试可达 IP（R100z307，2026-11-24 实测有效）
    if [ "$i" -eq 3 ]; then
        for _ip in $FALLBACK_IPS; do
            echo "   按主机名的 443/22 均不通，改试 $FALLBACK_IPS 中的 $_ip:22 ..."
            git remote set-url origin "ssh://git@$_ip/ChiuZzzJamm/market-dashboard.git"
            if GIT_TERMINAL_PROMPT=0 git push origin main 2>&1; then SUCCESS; fi
        done
        git remote set-url origin "$REMOTE_443"
        echo "   直连 IP 也不通，换回 443。"
    fi

    echo "   推送失败，${d} 秒后重试..."
    sleep "$d"
done

# ---------- 全部重试失败：给能据此动手的原因，而不是一律甩「公钥」----------
echo "❌ git push 连续 5 次失败（443、22 与直连 IP 三层都试过），部署未触发。"
case "$(probe_ssh)" in
    auth)
        echo "   原因: SSH 认证被拒（Permission denied）——.deploy_key 的公钥可能没加到 GitHub。"
        echo "   处置: 把 .deploy_key.pub 内容贴到 GitHub → Settings → SSH and GPG keys。"
        ;;
    net)
        echo "   原因: 到 github.com 的连接被重置/超时（不是密钥问题）——本机网络或代理把它掐了。"
        echo "   判据: 国内站点正常、github.com 与 cloudflare 都不通 → 代理链路挂了，不是本地断网。"
        echo "   处置: 检查路由器 Clash 对 github.com 的分流；或手工 git push 到 \$FALLBACK_IPS 里的某个 IP。提交已留在本地。"
        ;;
    ok)
        echo "   原因: SSH 认证本身是通的（本次探测成功），说明是推送瞬间的抖动或仓库侧限流。"
        echo "   处置: 稍后直接重跑 ./deploy.sh；本地提交没丢，不会重复提交。"
        ;;
    *)
        echo "   原因: 未知（探测未给出明确结论）。"
        echo "   处置: 手动跑一次 ssh -F $SSH_CFG -T git@ssh.github.com 看输出。"
        ;;
esac
exit 1
