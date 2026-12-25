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
