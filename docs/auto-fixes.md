# 自动化「当场修复」台账

> 目的：把每条自动化的修复明细从**对话汇报**里挪到这里，汇报只留 3 条摘要。
> 起因：2026-12-04 用户「怎么每次自动跑都在修复」——不是修得多，是汇报把过程全铺开了。

| 日期 | 任务 | 修复项 | 文件/提交 |
|---|---|---|---|
| 12-25 | 08:30 | 同花顺板块日线 `d.10jqka.com.cn/v4/line/bk_*` 现要求 Referer，缺了返回 Nginx forbidden → 6 板块 fundCheck 量比/接盘区间全空。`fetch_ths_board_kline` 补 `Referer: https://q.10jqka.com.cn/`；`entry_zone._kline_of` 再加同源兜底（现抓失败退回 ashare.sectorsUp/Down 内嵌的同日板块日线） | update_ashare_sectors.py:779 · entry_zone.py:137+236 |
| 12-21 | 19:30 | `ledger_doctor.py` 的 data.js `ledgerDiag.actions` 截断 top20，而 `ledger_actions.json` 随日累计到 23 条 → G82「23 条 / 20 条」当天必 FAIL 拦部署；已去掉截断（R100z398），两处同条数 | ledger_doctor.py · 随 704344a 后工作树 |
| 12-08 | 10:00 | `minute_score` 的「前半小时涨幅」原按**开盘价**算，一字板即失效：002767 先锋电子当日一字跌停 -9.99%，open==last → 涨幅记 0.00%、振幅 0、全程「站上均价」，分时 79 分挤进前五。改为读 gtimg 当日涨跌幅（对昨收，与 12-01 mood 修法同口径）作该子项，并对当日跌幅 ≥5% 直接判不入选；一字涨停也不再被记 0% | open_pick10.py · c225d0a |
| 12-07 | 16:00 | 利空线索补「个股级必须点名本票」校验（原只校验利好）：国泰航空→国泰集团、律所警示→亚太实业这类他方主体不再以个股级利空×2 入账 | check_duanban.py:2537 |
| 12-04 | 16:00 | kept/reback 补 pct 与板块涨幅；回流 K 线改数组 | check_duanban.py · b65bc91 |
| 12-04 | 16:00 | 摘帽公告不再被判负面标题 | stock_news.py · b65bc91 |
| 12-04 | 10:00 | star 模式无 picks 时仍推送 | push_notify.py · 928b7be |
| 12-04 | 19:30 | direction 误填「利空」×3；来源白名单 ×2；summary 陈旧 | 文案侧（无代码） |

## 2026-12-13 周日 22:00 部署步

- G62 池归属：`ashare.macroNews[0].poolHits[0]`（603708 家家悦）档位 confirm → watch，与周末重排后的 duanban 观察池一致（数据级修正，未改要闻正文）。
- G63 止损锚：重跑 `atr_stop.py` 刷新 `atrStops`（三联锻造 14.43 → 14.48，与涨停日最低价对齐）。

## 2026-12-25 10:00 开盘精选

- 资金口径：`update_brief.py` 的「主力净流入/流出」原先取 `fetch_ths_funds()`（data.10jqka.com.cn/funds/hyzjl），12-25 早盘该页返回**昨日**数据（自动化设备 +3.00%/+37.2亿，而实时行业页为 -2.02%/净流出），模板会把资金方向说反。改为优先取 `fetch_ths_industries()` 同页同快照的 `netInflow`（与涨幅一致），仅当行业页缺 netInflow 时才退回 hyzjl。

## 2026-12-25 16:00 A股数据步

- K20 误报（check_code.py:k20_eval）：美东圣诞 12-25 03:00（北京 16:00）时 07:00 数据步写下的 `us.status=收盘 / sessionDate=12-24 / updatedAt=12-25 07:01` 全部真实（美东当时还是 12-24 18:00 正常收盘），下次 07:00（美东 12-25 18:00）才轮到标「休市」。原判据「closed 且 status≠休市 → FAIL」在假日盘前必然误报。抽 `k20_eval()`：假日未标休市只在「sessionDate 自称今天」或「updatedAt 早于美东今天（数据过期）」时 FAIL；7 条合成用例埋雷（假日盘前放行 / 自称今天拦 / 过期拦 / 已标休市放行 / 休市自称已更新拦 / 交易日标休市拦 / 周末放行）全过，`check_code` 23 PASS / 2 WARN / 0 FAIL。

## 2026-12-27 周日 22:00 部署步

- `stock_risk_blacklist.py:456 cut_kind`：把「关于控股股东未实施减持的公告」「承诺未来12个月内不减持」误判为「减持进行中」→ red 硬剔（当日 000796 凯撒旅业 / 603039 泛微网络 / 603122 合富中国 三只假红，砍掉营收/年审/董监高到期未减的公告被算成减持进行中）。新增 `NEG_KW` 先行返回 None（未实施减持/未减持/不减持/不再减持/无减持/中止减持/终止减持/提前终止/不存在减持）。
- 数据级：周末重跑 `check_duanban --module` 后 600785 新华百货 已不在断板池 → 剔除 `ashare.bearNews[2].poolHits` 的过期条目（G62 PASS）。
- 断板周末复核 AI 改判 21 只：假红 3 只+张冠李戴 3 只+重组风险提示 1 只（603069 海汽集团 bull→bear）+主动降温 1 只（603348 文灿股份 bull→bear）+603119 浙江荣泰补利空；另 8 只有周末催化的改写 story。

## 2026-12-27 23:3x 全模块巡检（用户：检查修复优化看板所有模块）

- `common.board_life`：`down and (up+down)>0` 把 `down==0` 当缺数据 → 扩散度 None → 全线上涨板块被误判「假板块」且分数腰斩（保险 5涨0跌 fake=True、why「扩散—」）。改 `down is not None and (up+down)>0`；pct5 缺失不再静默写「5日=今日」，why 标「5日—（缺，按今日近似）」。
- `update_ashare_sectors.py`：`attach_sector_klines` 陈旧判据改「kline 末根 == 交易日」（旧「已有即跳过」让 7/10 板块 K 线停在 12-24）；新增东财行业板块兜底 `_em_industry_index/_em_board_for/fetch_em_board_kline/fill_boards_em_pct5`（f109=5日涨幅补 allBoards.pct5，挂 `em` 东财代码；K 线 THS→东财→去陈旧挂 em）。
- `check_duanban.fetch_top_boards`：topBoards 条目保留 `em`（东财行业板块代码，前端 K 线兜底用）。
- `index.html`：`openSectorKline` 增加内嵌 K 线优先（sectorsUp/Down + topBoards，末根==交易日）→ THS JSONP → 东财 JSONP（`emBoardKlineJsonp`/`emParseKline`）；`_SEC_KL_FAIL` 改 60s TTL；失败文案与切板块防串写。
- `validate_stocks.check_top_boards`：新增内嵌K线新鲜度（topBoards/conceptBoards/sectorsUp·Down）、pct3 与K线自洽、allBoards.pct5 覆盖率 四类 WARN；`check_source_names` 豁免「彭博新能源财经」。
- 数据回填 12-25：allBoards 90/90 pct5+em；领涨领跌 7 条陈旧K线换新（5 条复用 topBoards 东财K线 + 电机/元件补东财K线）；life 重算、全景重排；`split_web_data` 重生成 slim/pages。

## 2026-12-27 23:4x–00:1x 既有告警清零

- `rebound_quality.py`：`quality.slope/burst/runShare` 改为优先取 `m.steep.*`（classify 实际判的最陡窗口斜率），缺才回退旧的 `m.slope/burst/runShare`；回填 002482 广田集团 102.6/1.1/7（K21 PASS）。
- `intraday_digest.py`：新增 `pool_anchor_date(D, code)`（池记录 entryDate/ztDate/successDate 最大值）——`find_break_day` 认不出 0.9~1.0× 非倍量断板导致 passed>KEEP_DAYS 被跳过、分时永不刷新（G71 报 5 只）；并加 `_merge_rows` 合并时保留 [beg,end] 区间前的旧行。实跑 `--write` 刷新 10 只（腾讯 m5 兜底），G71 PASS。
- `data.js`：16 条 `us` 五节要闻补 `deduce.falsifyIf`（gap ±3，code=impacts 首只）；`aiPrediction.indexLine` 改写为带正负号的涨跌幅（+0.86%/-0.96%…）过 G26b。
- 记忆：11-25/11-26 日志蒸馏进 24.228、24.229 后删除；`check_memory` 22 PASS/0 WARN/0 FAIL。
- `audit_pipeline.py` G26b：涨跌幅正则补 `[涨跌]\s*\d+(\.\d+)?%` 写法（indexLine「道指涨0.86%」不带 + 号被误报 → 与 validate._parse_idx_pct 同口径）。

## 2026-12-29 20:5x 微信推送文案二改（用户 8 条反馈）

- `validate_stocks.check_push_copy`：字数 380-600；`pushScore` 改 `{total, reason, action}`（旧五维键出现即 WARN）；正文须含 `{total}/100`；禁五维分项写法与 `综合得分 0.xx` 小数分；08:30/周末须含「利好/利空」；周末禁「下周…」；08:30 禁写日韩；brief 须含「外围」；pushDate 守卫保留。
- `push_notify.py`：删除 `krjp` 模式（08:30 已带 🌏 日韩行）；brief 不再把换行 replace 成空格；`_shrink` 改按字节（`_MAX_BYTES=1980`，Server酱单条约 2048 字节），触发阈值也改字节。
- `data.js`：四段示范文案按新口径重写（要闻带利好/利空+板块/概念+涨跌幅+延续判断；评分只给综合分+原因+建议；10:00 ④改【外围冲击】；板块/资金带概念；核验写「兑现度 80/100」；周末写「周一」）；`openOutlook.verification.note` 的「综合得分 0.8」→「兑现度 80/100」。
- prompt（08:30/10:00/19:30/22:00）同步新规范（DB 直改，/tmp 备份）。

## 2026-12-29 21:0x 推送文案三改

- `validate_stocks.check_push_copy`：新增四字小标题（【】内 4 字）、各模式固定段名、`主线：`（带冒号）、板块/资金概念括号 ≥3 等断言；负向 6 例全拦。
- `push_notify.py`：brief 去掉「📖 分析：」前缀，正文直接从【开盘情绪】开始。
- `data.js`：四段文案按三改重写（【美股板块】/【A股情绪】/【板块状况】/【资金流向】/【预测核验】等四字标题；今日研判写主线+题材；各处带概念题材如 后量子密码·量子科技）。
- prompt（08:30/10:00/19:30/22:00）同步：四字小标题、主线题材格式、去分析前缀、概念题材要求。

## 2026-12-29 21:4x 推送四改 + 看板题材/板块分

- `validate_stocks.check_push_copy`：新增「——原因」（ai/weekend ≥1）、ashare「——」≥3、brief「——」≥1 断言。
- `data.js`：四段文案按四改重写（主线/次线/回避带原因；19:30 与 10:00 每个板块带「——原因」并交代是否消息驱动）。
- `index.html`：`sectorThemes`/`sectorScore`/`_sectorThemeIndex` 三个函数，领涨/领跌卡片显示「题材：…」「板块分 NN」；`render()` 记 `__CUR_MKT`，`__renderPagesAfterLoad` 重绘主页面（stockConcepts 在 pages 分片）。
- prompt（08:30/10:00/19:30/22:00）同步原因与驱动类型要求。

## 2026-12-29 21:5x 研判卡四字小标题 + 题材

- `data.js`：ashare.outlook 五段改四字标题（【盘面概况】【资金结构】【板块轮动】【风险警示】【预测核验】）并在资金/板块后加概念题材括号；us.outlook 三个旧标题改名；openOutlook 的【风险与避险】→【风险警示】。
- `validate_stocks.check_outlook_depth`：outlook 小标题必须 4 字；ashare【板块轮动】至少 2 处题材括号；`check_openoutlook` dims 改「风险警示」。
- prompt（19:30/07:00/21:00/22:00/08:30）旧标题同步替换；19:30 加四字标题与板块题材硬要求。

## 2026-12-30 10:1x 开盘精选不再写个股名单（brief_ai_rewrite.py）

- `brief_ai_rewrite.py`：旧版仍硬编码一份 `PICKS`（5 只、含买点/作废价）并在每次改写时写回 `duanban.brief.picks`，与 2026-12-29「10:00 不推荐任何标的、不产出精选清单」口径冲突，且会把前一天的名单天天重推。已删除 `PICKS`/`DROP_CODES` 整块，main() 改为写回时顺手 `pop('picks')` 清掉历史残留；docstring 同步口径。
- 今日 marketLine/sentiment/pushText 三段按当日盘面重写，`duanban.brief` 只含 date/time/marketLine/sentiment/pushText/generatedBy。

## 2026-12-30 23:0x 10:00 推送新增前半小时涨停统计

- `update_brief.py`：新增 `build_limit_top()`（10:00 时点仍封板；含创业板/科创板；剔ST与新股；主源同花顺涨停池+涨停板块榜，东财涨停池兜底，全失败 total=null）；`star.limitTop` 落 `duanban.brief.limitTop`；`--dry` 打印该字段。
- `validate_stocks.py`：`check_push_copy` 10:00 文案上限 380-700 字；`check_star_module` 校验 limitTop 结构、2026-12-31 起必填、有值则 pushText 必含「前半小时」。
- `index.html`：🌟 开盘精选卡片显示「前半小时涨停 N 家…：涨停最多 …」行（未取到显示降级原因）。
- prompt（10:00）：pushText 380-700 字 + 末尾固定涨停统计句（数字只取 limitTop）；audit_expectations 登记 `duanban.brief.limitTop`。

## 2026-12-30 23:1x 涨停分布二改

- `update_brief.build_limit_top`：新增 `bySector`（东财涨停池 hybk → `_map_ind` 归一到同花顺行业名，失败退回 `sectorMap`）；`byTheme` 仍为同花顺涨停板块榜概念；失败分支与异常分支都补 `bySector: []`。
- prompt（10:00）：pushText 改五段，新增独立段【涨停分布】（板块/题材分开列），字数 380-740。
- `index.html`：涨停分布独立卡片（标题四字），与开盘精选分离；板块最多/题材最多分行。
- `validate_stocks`：bySector/byTheme 结构校验；limitTop 与【涨停分布】自 2026-12-31 起必填（WARN）。

## 2026-12-31 10:1x 涨停分布文案去口径说明

- prompt（10:00）：`【涨停分布】前半小时涨停 {total} 家：板块最多 …；题材最多 …。`，口径说明不进文案。
- `validate_stocks.check_push_copy`：brief.pushText 出现 含创业板/科创板/剔ST/剔除ST/时点仍封板 → WARN。
- `index.html`：涨停分布卡片副标题改「前半小时（至 10:00）」，家数行不再带 scope 括号。
- `data.js`：12-31 brief.pushText 删除「（含创业板、科创板，剔ST与新股）」，重分片。

## 2026-12-31 11:0x 全量除虫瘦身

- 07:00 prompt：`【宏观驱动（汇率/美债）】`→`【宏观驱动】`，并加「所有【】一律 4 字」；今日 us.outlook 标题同步改并重分片。
- `check_fields.js`：同时载入 data.pages.js（运行时注入的 klEdge/klLast2/stockSenti 等不再误报），KNOWN 增 afterHours.level / stockNews.notices / klLast2.<code>；输出归零。
- `push_notify.py`：删除重复的日韩行老实现 fmt_panorama_items（-46 行），build_panorama_line 委托 build_krjp_line。
- `CHECKLIST.md`：过期临时文件名示例改 `.pipeline-data.lock / *.tmp.js`。

## 2026-12-31 12:2x 台账建议落地 + 洗盘口径对齐

- `rebound_review.py`：`washDays = len(seg)+1`（异动次日=洗盘第1日）；失败样本一次性迁移 `washVer=2`。
- `learn_ledger.py`：`WASH_EDGES` 改 洗1日·买不到 / 洗2~5日 / 洗≥6日·超期；加可交易口径行；反证阈值 洗≥6。
- `check_duanban.py`：确认池窗口 2~5 日、洗盘显示 +1、超期档文案；最低量<50% → 观察池「缩量过深·仅观察」。
- `chen_pool.py`：`MAX_WASH_DAYS 4→5`。
- `ledger_policy.json`/`ledger_doctor.py`：`autoWeightMaxShare 0.25` + 阻尼推进；`policy_ledger.py` `norm_tier`（产业类 tier 封顶 C）；`timing_plan.py` `costGate` + riskNote 闸门句。
- `index.html`、`rules/duanban-framework.md`：洗盘 2~5 日文案同步；prompt（08:30 倾向/量能校准；16:00 洗盘 2~5 日）。
- 数据重算：`rebound_review.json`/`learn_state.json`/`ledger_weights.json`/`data.js`/分片。

## 2026-12-31 12:4x 破位/止盈/止损口径（用户）

- `check_duanban.eval_stage`、`chen_pool._structure`：洗盘期内收盘跌破异动日最低价直接剔除；盘中破收盘站上保留（LOW_TOL→1.00）。
- `chen_pool.settle_one`：反包成功＝当日涨幅≥5% 或涨停；涨停按涨停价、未涨停按日内最高价止盈；`TARGET_PCT/DONE_PCT/SUCCESS_PCT/SWING_TGT_PCT` 7→5。
- `chen_pool._atr_stop_price` + `atr_stop.py`：两池止损改 ATR(14)×k 收盘确认（anchor=atr），删 zt_low 特例与死函数 zt_low_of。
- `audit_pipeline` G65 放宽锚校验（atr/zt_low 冻结）、G66 阈值引 pool_success.SUCCESS_PCT；`index.html` 两池优先 ATR 止损+文案、成功池 5%、兜底 1.05。
- 重跑数据：chen_pool --merge、pool_success --write、atr_stop、rebound_quality --limit 20、sync_names --write、split_web_data。
