---
name: tradingagents-data
description: >-
  use this when preparing as-of price, indicator, filing, news, macro or insider
  data for an investment experiment (e.g. TradingAgents). Fetch only; do not
  call an LLM or give buy/sell advice.
---
# TradingAgents as-of 取数

仅供研究，不构成投资建议。不接券商、不下单。

## 什么时候用
- 为一轮投资试验（路线 A 基线或路线 B 多 agent）准备「截至 as-of 日」的数据包。
- 需要可复查的数字来源，或者要核对 agent 报告里的数字。
- 不用于实时行情或交易信号。

## 脚本位置（tr-mini-m4）
- 稳定路径：`~/multica-handoff/tradingagents/scripts/fetch_asof.sh`（包装脚本）和 `fetch_asof.py`；预取缓存生成器 `make_prefetch.py`。
- 依赖：TradingAgents v0.7.0 仓库 `~/Workspace/agent-helpers/tradingagents/repo`（commit e8f5503）及其 `.venv`。取数走仓库 `tradingagents/dataflows` 的 vendor 函数，指标在本地计算。
- 原始产出与首次实测记录：`~/multica-handoff/helpers/runs/agent-steward/ta-data-skill-20261114/`，以及 `scripts/fetch_asof.RESULT-20261114.md`。
- 完整 LLM 基线（会调用 9router）另走 `~/multica-handoff/tradingagents/run_baseline.sh TICKER AS_OF`，key 从 `~/.config/tradingagents-pilot/9router.env` 读取。那个 key 只放行 `cx/gpt-6-luna` 和 `cx/gpt-6-sol`。本 skill 的取数脚本不需要它。

## 怎么运行
1. 在 mini 上，用中性目录作为 cwd（如 `/tmp`），不要在 Multica 任务 workdir 里运行。
2. 运行：
   `~/multica-handoff/tradingagents/scripts/fetch_asof.sh TICKER YYYY-MM-DD --out <输出目录> [--lookback-days 180] [--news-days 14] [--prefetch-dir <缓存目录>]`
   输出目录每次用新的，不要覆盖已有产出。
3. 读 `<输出目录>/<TICKER>_<AS_OF>/manifest.json`，确认每块的 `status`、`max_date` 和 `dropped_future_rows`，再引用数据。
4. 交给 agent 或写进报告时，每个数字都要注明来源 vendor 和日期。`missing` 或 `error` 的块要原样标注「缺失」，不要补造数字。

## 环境变量与 env 文件（只写变量名）
两个包装脚本（`scripts/fetch_asof.sh`、`run_baseline.sh`）都会自动 source 下面的文件（文件存在才读），值不打印：
| 文件（mini，目录 700、文件 600） | 变量 | 用途 |
|---|---|---|
| `~/.config/tradingagents-pilot/sec.env` | `SEC_EDGAR_USER_AGENT` | SEC EDGAR 联系人（已配置为用户本人的专用地址；manifest 显示 `configured`） |
| `~/.config/tradingagents-pilot/fred.env` | `FRED_API_KEY` | FRED/ALFRED 宏观数据（文件由投资试验 PM 维护，不要改） |
| `~/.config/tradingagents-pilot/9router.env` | `TA_9ROUTER_BASE_URL`、`TA_9ROUTER_API_KEY` | 只给 `run_baseline.sh` 的 LLM 调用用；取数脚本不读 |

其它可选变量：`TRADINGAGENTS_REPO`（仓库根）、`TRADINGAGENTS_PILOT_CONFIG`（改 env 目录）、`TRADINGAGENTS_CACHE_DIR`（脚本改写到 `<out>/_vendor_cache`）、`ALPHA_VANTAGE_API_KEY`（默认链不用）。`FETCH_ASOF_SEC_UA_PLACEHOLDER` 是内部标记，不需要手设。

## 外部预取缓存（mini 上 Yahoo 被限流时用）
mini 访问 Yahoo 经常返回 429。这时可以从别的出口（例如 Grok Bot box）取原始响应，做成预取缓存交给 fetch_asof。从哪个出口取、取什么，要先经用户批准。

1. 取原始响应：
   - Yahoo v8 chart：日线，`includeAdjustedClose=true`，区间要覆盖 as-of 前至少 200 个交易日加上 lookback，否则 SMA200 为空。
   - 可选：Yahoo v1 search 的新闻。
   - 可选（须经用户批准）：公开 Google News RSS（`news.google.com/rss/search`，无需 API key）。查询里可用 `after:YYYY-MM-DD` / `before:YYYY-MM-DD`。接口大约每查询最多返回 100 条，窗口查询不够时可以按日补取，但繁忙日仍可能被截断。
   - 记下取数出口和时间。从哪个出口取、取什么，要先经用户批准。Yahoo 若返回 429，不要编造行情，也不要用空结果覆盖已经取到的缓存。
2. 生成缓存（Python 标准库即可）：
   - 首次：`python3 ~/multica-handoff/tradingagents/scripts/make_prefetch.py TICKER AS_OF --chart-raw <chart.json> [--news-raw <search.json>] [--google-news-manifest <manifest.json>] --out <缓存根目录> --egress "<出口>" --fetched-at "<ISO 时间带时区>" [--crosscheck-ohlcv <已有转换件>]`
   - 只往已有缓存里加 Google News（不改 ohlcv / Yahoo 新闻）：再加 `--update-existing --google-news-manifest <manifest.json>`，不要同时带 `--chart-raw` 或 `--news-raw`。
   - 只更新已有缓存里的行情（不改 `news.json` / `google_news.json`）：`--update-existing --chart-raw <chart.json> --egress "<出口>" --fetched-at "<ISO 时间带时区>"`，不要同时带 `--news-raw` 或 `--google-news-manifest`。`source.json` 顶层的 `fetched_at` 保持不动（仍对应原先的 Yahoo 新闻取数）；新的 egress / fetched_at / 覆盖窗写在 `ohlcv.csv` 和 `raw/yahoo_chart_raw.json` 条目上。
   - manifest 列出每条 RSS 的本地路径、完整 URL、取数时间和 block（如 `nvda` / `market`）。相对路径按 manifest 所在目录解析。
3. 缓存目录 `<缓存根目录>/<TICKER>_<AS_OF>/`，schema 为 `tradingagents-prefetch/v1`：

   | 文件 | 内容 |
   |---|---|
   | `ohlcv.csv` | Date, Open, High, Low, Close, Adj Close, Volume。原始未调整价加 adjclose，日期为交易所当地日期 |
   | `news.json` | Yahoo 新闻 [{uuid, title, publisher, link, providerPublishTime（UTC epoch 秒）, type, relatedTickers}]，已剔除晚于 as-of 日美东 23:59:59 的条目 |
   | `google_news.json` | Google News（可选，单独来源，**不要**并进 `news.json`）。字段包括 title、link、publisher、pubDate、带时区的发布时间、providerPublishTime，以及 `blocks`（如 `nvda` / `market`）。同样只保留 pubDate ≤ as-of 日 23:59:59 America/New_York 的条目 |
   | `raw/` | 原始响应，不改。Google News 放在 `raw/google_news/` |
   | `source.json` | egress、endpoint/URL、fetched_at、每个文件的 sha256、行数/条数、覆盖时间窗（UTC / ET / UTC+8）、`dropped_after_cutoff`、分红事件、可选的对照结果。Google News 条目另有分块统计和 `cap_hit_queries` |

4. 运行 fetch_asof 时加 `--prefetch-dir <缓存根目录或 TICKER_AS_OF 目录>`：
   - 先逐个核对 sha256（包括新增的 `google_news.json` 和各份原始 RSS）。有不一致、缺文件，或 ticker、as-of 对不上，就报错退出，不使用缓存。
   - ohlcv、indicators、个股 Yahoo 新闻、以及存在时的 Google News 优先读缓存；Yahoo 全球新闻和其它块仍走现场 vendor。
   - 价格按 yfinance `auto_adjust=True` 的口径调整：ratio = Adj Close / Close，开高低价乘 ratio，Close 取 Adj Close，成交量不变。
   - 新闻只保留 [as-of − news-days 00:00 ET, as-of 23:59:59 ET] 内的条目。缓存覆盖不到窗口起点（差距超过 1 天）时，status 记为 `partial`（「部分缺失」），并写明实际覆盖的时间窗（UTC、ET、UTC+8 三种写法）。Google News 若有查询触达约 100 条上限，即使窗口内每天都有条目，也标为部分缺失。
   - manifest 顶层有 `prefetch` 段（目录、egress、取数时间、source.json 的 sha256、逐文件校验结果、实际用到的文件）；Yahoo `news` 块保持独立；Google News 写入单独的 `news_google` 块（vendor、status、source、rows、coverage、dropped_after_cutoff、sha256；市场/全球是子块，不和个股或 Yahoo 混在一起）。
   - `news.md` 里 Yahoo 个股、Google 个股、Google 市场/全球、现场全球新闻是分开的章节。
5. Yahoo v1 search 只返回最近几十条新闻，补不满 14 天窗口。缺多少就如实标多少，不要编造。Google News RSS 按 as-of 过滤后作为单独标明来源的块；即使用按日查询补覆盖，100 条上限仍可能让繁忙日不完整，必须如实标记。

## 宏观数据的 vintage 规则
- 所有 FRED 请求都按 ALFRED vintage 取：`realtime_start` = `realtime_end` = as-of 日（若 as-of 晚于 FRED 所在美国中部时间的今天，则夹到那天）。这样回测只看到 as-of 当天已发布的数值，看不到之后的修订。
- 观测窗口为 as-of 前 365 天到 as-of；序列为 FEDFUNDS、CPIAUCSL、UNRATE、DGS10、VIXCLS。
- `fetch_asof.py` 逐条校验返回的每个观测满足 `realtime_start ≤ as-of ≤ realtime_end`，不满足记入 `vintage_mismatch_rows` 并把该序列标 error；日期晚于 as-of 的观测剔除并记入 `dropped_future_rows`。
- 完整基线（TradingAgents v0.7.0）的 FRED vendor 本身已按交易日 pin vintage（`realtime_start` = `realtime_end` = `trade_date`），不需要改上游。

## 产出格式（`<out>/<TICKER>_<AS_OF>/`）
| 文件 | 内容 |
|---|---|
| `ohlcv.csv` | Date, Open, High, Low, Close, Volume。窗口为 as-of 往前 lookback 天，日期不晚于 as-of |
| `indicators.csv` | SMA50、SMA200、RSI14（Wilder）、MACD 12/26、signal 9、hist、ATR14（Wilder） |
| `fundamentals.md` | SEC EDGAR 优先、Yahoo 兜底的概览和三大表原文 |
| `news.md` | Yahoo 个股新闻（as-of 前 news-days 天）、可选的 Google News 独立章节（个股与市场/全球分开），以及现场全球新闻原文 |
| `macro.md` | FRED 序列（fed funds、CPI、失业率、10Y、VIX），每段标 vintage |
| `macro_vintage.csv` | series, series_id, date, value, realtime_start, realtime_end（逐条观测，可复核 vintage） |
| `insider.md` | 内部人交易原文 |
| `manifest.json` | 顶层另有 `prefetch` 段（用了缓存时）；每块的 vendor、status（ok/partial/missing/error）、error、rows、last_date、max_date、dropped_future_rows、抓取时间（UTC 和 UTC+8）；用了 Google News 时另有 `news_google` 块（含 coverage、dropped_after_cutoff、sha256 和子块）；macro 块另有 `vintage` 和逐序列的 `series`（含 vintage_mismatch_rows） |

价格用 yfinance `auto_adjust=True`，即拆股和股息都做了调整。它和 ChartExchange 这类未调整的来源在长均线上会有小差异：例如 NVDA 2026-10-23 的 SMA200，这里是 203.36，TA-2 是 203.67。对照时要写明口径。

## 已接入与已知缺口（2026-11-14 实测）
- 已接入 FRED：以 NVDA / as-of 2026-10-23 为例，macro 块 ok，5 个序列都按 vintage 2026-10-23 取到，vintage_mismatch_rows 全为 0，max_date 2026-10-23。r2（as-of 2026-11-13）重跑时 macro 仍为 ok，vintage 钉在 2026-11-13，max_date 2026-11-12。
- 已接入 SEC 联系人：manifest 的 `sec_edgar_user_agent` 为 `configured`，不再是「占位」。
- Yahoo 行情和新闻：mini 和 box 都经常被限流（HTTP 429）。限流时若没有预取缓存，ohlcv 块记为 error，indicators 记为 missing。处理办法是用上面的外部预取缓存；也可以把一份已下载、最后一根 bar 不晚于 as-of 的 Yahoo 缓存放进 `<out>/_vendor_cache/` 再跑。
- r2（NVDA，as-of 2026-11-13）预取缓存：`~/…/prefetch/NVDA_2026-11-13/`。
  - 更长行情已写入：2026-11-14 10:51:45 SGT 从 Grok Bot box 取到的 Yahoo v8 日线（interval=1d，includeAdjustedClose=true，period1=2024-06-01 00:00 ET，period2=2026-11-14 00:00 ET）。原始响应 sha256 `5a2232f8…2ea520`，616 根 bar（2024-06-03 至 2026-11-13，as-of 之后 0 根），`ohlcv.csv` sha256 `ece46f87…85019c`，最后收盘 162.85000610351562。同日 10:26:32 SGT 第一次探测同一形态接口返回 HTTP 429，当时没有重建、也没有编造价格；限流缓解后才写入这次成功结果。
  - 带更长行情的重跑（`.../r2-preflight/NVDA_2026-11-13-prefetch-long/`，10:55–10:56 SGT）中，as-of 2026-11-13 的 **SMA200=203.9202**（SMA50=214.632，RSI14=24.8596，ATR14=9.9803，MACD=-14.2249）。价格口径为 auto_adjust=True 等价。此前只有 129 根时 SMA200 为空。
  - Yahoo 个股新闻仍为 47 条，只覆盖 as-of 当晚 16:50–20:33 ET，标为部分缺失（`news.json` sha256 `e1d4fe8a…` 未因行情更新而改动）。
  - Google News RSS（用户于 10:24 SGT 批准）仍为单独来源：`google_news.json` 截止后 1840 条、sha256 `8518b54a…` 未改；fetch_asof 14 天窗口内 1750 条（个股 912、市场/全球 845）。窗口内每个日历日都有条目，覆盖约 2026-10-30 03:00 ET 至 2026-11-13 21:00 ET，`dropped_after_cutoff=0`。因部分查询触达约 100 条上限，且取数时美东仍是 as-of 日晚间，状态为部分缺失，不是完整。
  - 更早的产出未覆盖：10:02 的 `NVDA_2026-11-13/`、10:09 的 `NVDA_2026-11-13-prefetch/`、10:45 的 `NVDA_2026-11-13-prefetch-gnews/`。现场 Yahoo 全球新闻仍因 429 缺失。
- StockTwits：只提供近期帖子，历史 as-of 窗口为 missing。这不等于「当时没有帖子」。
- 估值概览和内部人交易：Yahoo 没有历史截面或申报日，vendor 为防前视主动不返回，记为 missing 或 withheld。

## 防泄露规则（必须遵守）
- 只使用日期不晚于 as-of 日的数据。脚本在写盘前会过滤，manifest 的 `max_date` 不得晚于 as-of。若出现更晚的行，就剔除并记入 `dropped_future_rows`。
- 下载日期晚于 as-of 不算前视；数据内容晚于 as-of 才算，必须剔除。
- 引用新闻时核对发布日期。估值或 profile 类「当前截面」数据不能当作历史值使用。
- 同一轮试验里，各角色是否允许读基线产出或彼此产出，按该轮试验的独立性规则执行。本 skill 只负责取数。
- 不打印、不落盘任何 key。产出末尾附「仅供研究，不构成投资建议」。
