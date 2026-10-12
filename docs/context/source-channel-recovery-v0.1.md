# Source Channel Recovery V0.1

核查：2026-10-09，Asia/Shanghai。基线 `6c2dffe`，当前 feature branch
`codex/library-integration-v01`。这是限定的网络修复与公开通道验证，
不是自动监控上线，也不重新设计领域模型、契约或前端。

后续同日的 [官方正文/开发文档回溯](official-collector-backfill-v0.1.md) 已恢复 DeepMind
正文并取得 1,066 份唯一资料；OpenAI 正文仍为 403。下文保留本轮较早的单页检查
和失败回执，不把历史 timeout 覆写为成功，也不把当前文档快照当近期新闻。

## 结论

**网络与文章筛选有了可验证的修复；跨来源采集仍为 PARTIAL。**
arXiv 元数据、部分 Neo Lab 网页和 X 的第三方公开发现路径本轮确实可读。
它们还没有成为新 Workbench 中自动持续运行的完整 research flow。
首次 [采集审计](collector-verification-v0.1.md) 的失败回执保留，后续成功不抹掉历史。

## 超时如何处理

旧 Workbench 使用 pinned-IP 直连，不读取 macOS 的系统代理；旧 collector 的
`urllib` 网络入口则可能读取系统代理。因此浏览器可读不等于两套采集器都可读。
本机已有 HTTP(S) 代理，本轮没有安装代理、更改系统网络或导出浏览器凭证。

同一 OpenAI RSS 的对照：直连 0.767s、loopback 代理 2.764s 均成功，
767,810 bytes 的内容 hash 相同。这证明两条路在那个时刻均可用，
**不证明代理缺失是此前所有超时的唯一原因，也不证明代理总是更快或更稳定**。

### 已实现的窄修复

- [网络入口](../../src/getinfo/workbench/network.py) 默认读取已有 host proxy；
  只允许无凭证、literal loopback IP 的 HTTP 代理，不接受远程/LAN/SOCKS/带 token 的代理配置。
- `GETINFO_PUBLIC_HTTP_PROXY` 是宿主配置，可显式指定本机代理；空字符串强制直连。
  未设置时读取系统配置并遵守系统 bypass。来源输入、页面及 API 不拥有代理选择权。
- HTTP 请求和 HTTPS CONNECT 均固定到已检查的公开 IP；每次重定向重新检查。
  保留原始 Host、TLS SNI 和证书校验。内部地址、mixed DNS 和危险重定向仍被拒绝。
- `FetchError.phase` 区分 `dns_policy`、`dns`、`proxy_policy`、`tcp_connect`、
  `proxy_connect`、`tls`、`request`、`response_headers`、`response_body`、
  `response_decode`、`redirect`。没有通过无限重试或降低验证要求掩盖失败。
- 支持有限 gzip 解码，wire bytes 与解码后 bytes 都受上限约束；拒绝膨胀、截断、
  拼接流和不支持的编码。阶段期限继续保留，系统 DNS resolver 本身并非可强制中断的异步任务。
- [文章筛选](../../src/getinfo/workbench/ingest.py) 排除 Anthropic `/research/team` 与其子页，
  团队介绍不再作为刷新候选新闻；手动读取团队背景仍允许。

这次没有自动切换代理/直连来绕过 403、验证码或限流。当前仍只选第一个合格 DNS IP，
没有据单次失败实现盲目的多节点重试。网络代码已通过新进程验证；没有重启现有预览
backend，因此不要把代码修复当作所有正在运行的进程已部署了新行为。

## 现场通道矩阵

每项单页或少量元数据，串行、限额内执行；不运行旧全库 collector。
以下是请求/解析层的事实，不是来源质量、全天可靠率或新闻完整率。

| 通道 | 这次实际取得什么 | 未解决的边界 / 合理接入路径 |
|---|---|---|
| OpenAI RSS | 返回并解析 1,259 个 feed 项 | 不是 1,259 条今日研究；首候选正文 403，未绕过。混合 feed 的 research 分类与缺 category 项仍需核查 |
| Anthropic | 原先误选团队页；排除后实际取得研究文章 9,948 字符，时间 `2026-10-08T20:59:00+00:00` | 仅隔离存储/重复导入/读回验证；新选择规则另用此次原始响应重放，不伪装成第二次 live capture |
| DeepMind RSS / 正文 | RSS 后续返回 69,499 bytes；此前一次编码被拒 | 正文经代理 TLS 超时；显式直连在收到重定向后 TCP 超时。feed 可读不等于全文恢复 |
| arXiv API | exact ReAct `2210.03629v3` 的标题、作者、摘要、版本及原始发布时间 | 这是 2022 年论文的本次元数据获取，不是今日新论文或全文复现 |
| arXiv cs.AI RSS | 取得 1,032,716 bytes，并用既有 parser 重放前 20 项 | 首次 probe 漏传 `max_results`，是测试脚本错误；原回执保留，离线修正未重复网络请求 |
| Google Scholar | 本轮只核查官方使用说明及仓库登记，不抓取 Scholar profile | 有 `scholar_profile` 配置不等于已有可靠采集器；无 paper query 的现有条目会被 paper collector skip |
| OpenAlex | 无 key 的少量公开搜索返回 429 | 不解释成“没有论文”；具体额度/共享出口原因未确认，没有申请 key 或启动付费方案 |
| X / FxEmbed 指定帖子 | 正确返回用户此前提供的 Karpathy post ID，原始时间为 2026-08-02 | 第三方发现来源；未在 X 原站独立复核，不升级身份/关系/事实 |
| X / FxEmbed timeline | 既有 parser 取得 2 条 Karpathy 公开回复，时间分别为 2026-10-04 与 2026-10-02 | 不证明最新/完整 timeline 或今日动态；不等于 Following/Home、全回帖或登录恢复 |
| X / RSSHub | 本轮 TLS 超时 | 一个实例失败不等于所有 RSSHub route 均失效；未轮换大量代理/实例绕过限制 |

Anthropic 正文来源为
[Using Claude Science to produce the first complete map of the sky in UV light](https://www.anthropic.com/research/the-missing-map-of-the-sky)。
发布时间转换为 Asia/Shanghai 是 2026-10-09；上述时间仅是原站 metadata，
本轮没有独立验证文章研究结论，也没有运行 AI 分析。

## Neo Lab：从机构入口下钻，而非只收首页

沿用已有 8 个 Emerging Lab seed，加上 Source Atlas 的 Thinking Machines / Goodfire，
不创建新身份或修改 active source registry。10 个入口中 9 个返回可读页面；
**机构介绍 / research 列表成功不计成新增 Event**。

| 已有目标 | 本次入口结果 | 下一步适配要点 |
|---|---|---|
| Sakana AI | 首页可读，发现 research blog 入口 | 从列表到具体文章、论文/代码；不要把主页介绍当每日新动态 |
| Kyutai | 首页可读，带日期的 blog 与 GitHub/arXiv 链接可见 | 试读一篇文章只得到 shell，被正确拒绝；需要该站内容适配或许可范围内的公开渲染 |
| Prime Intellect | 首页可读，research blog / 项目候选可见 | 分类研究、合作公告与产品信息，分别保存出处与时间 |
| World Labs | 首页可读 | 下钻 research/artifact，而非从营销文案推定研究结果 |
| Physical Intelligence | 429 | 尊重限流和冷却；另核官方论文/代码入口，不以缓存主页冒充成功 |
| Letta | research 入口可读 | 按论文、工程文章与产品材料分类，检查独立正文与日期 |
| FutureHouse | 首页可读 | 绑定具体作品与作者，不将机构宣传自动当独立证据 |
| Arc Institute | research 入口可读 | 具体项目/论文关系与采集时间分开 |
| Thinking Machines | blog 列表可读；一篇文章实际保存 15,975 字符，读回与去重通过 | 本次正文 parser 未识别发布时间，保持 unknown；列表日期可作线索，不能偷偷回填抓取时间 |
| Goodfire | research 列表及 arXiv 候选可见 | 逐篇核对正文、发布日期与制品，避免聚合目录假装独立交叉证据 |

NeoLab Map 仍只是 discovery directory。直接读取官网不是 repeated capture，
也不是 independent corroboration；本轮不晋级任何候选。

## 每类入口的接入原则

### arXiv：适合作为公开论文主通道

复用 [paper collector](../../src/getinfo/collectors/papers.py) 的 API / RSS parser、exact ID
检查与作者处理。RSS 用于发现，API 用于元数据与版本确认，全文按原始可获取链接另做
capture。避免按同名直接合并作者，也不把摘要当完整论文。

官方要求 legacy API / RSS 全部受控机器合计不超过每三秒一请求，且单连接串行；
本轮两次请求已留间隔。持续运行前仍需共享限额/缓存/失败退避的验收，不能只靠本次
脚本的 sleep。元数据可复用，全文分发另看各论文许可。
[arXiv API](https://info.arxiv.org/help/api/user-manual.html)、
[RSS](https://info.arxiv.org/help/rss.html)、[使用条款](https://info.arxiv.org/help/api/tou.html)。

### Scholar：身份入口与提醒，不承诺 bulk scrape

保留已确认的 canonical Scholar profile；用官方新文/引用 email alerts 发现线索，
再到作者官网、arXiv 或许可的出版来源获取。邮箱接入需要另行授权，本轮没读邮件。
Scholar 明确不提供 bulk access，并要求自动化遵守 robots；不解决验证码、不复用日常
浏览器 cookies。OpenAlex 是可补充的开放索引，不冒充 Scholar 的覆盖或引用数。
[Scholar 官方说明](https://scholar.google.com/intl/us/scholar/help.html)。

OpenAlex 当前官方文档允许少量无 key 查询，也提供免费 key 扩大额度与查看使用量；
本次 anonymous 429 仍必须如实处理，不能推定免费 key 已经解决所有限制。
需要接入时只放本机 secret store/env，避免把 query key 写入 request 日志。
[OpenAlex Authentication](https://help.openalex.org/api/authentication/)。

### X：区分公开发现、公开复核和私有个性化

复用 [X collector](../../src/getinfo/collectors/x_sources.py) 的已知 post ID、作者过滤、
回复解析与 full-note 支持；第三方结果保留 provider 和原始 URL，作为 discovery。
它不是 X 的官方服务，也不是稳定性的保证。
[FxEmbed 官方仓库](https://github.com/FxEmbed/FxEmbed)。

后续公开复核失败时仍标候选/不可用，不伪装为 verified Signal。
私有 Following/Home 仍走独立授权档案，原始私有信息留本机；本次没打开私人浏览器。
旧 `_cached_items` 的 missing published time 回填 fetched time 问题仍待修复，
本轮完全没调用该缓存路径。抓取成功不允许把 10 月 2 日内容标成 10 月 9 日发布。

官方 X API 当前是 pay-per-use；需要预算与用户授权，不能为修复公开通道顺手开通。
[X Pricing](https://docs.x.com/x-api/getting-started/pricing)。

## 下一步顺序与未接通的桥

1. 固定一个已取得完整公开正文的来源/目标，例如本轮 Anthropic 文章；接入现有
   DocumentVersion 与 source identity。当前仅隔离验证，不能宣称网页 Library 已出现这篇新材料。
2. 建 allowlisted collector → Observation / CandidateChange 的最小适配，经显式审核才
   产生 verified Signal，需要改事实时再走 AssertionRevision。不使用 fixture importer 绕过审核。
3. 把 arXiv RSS/API 接入同一 capture receipt 与阅读存储，先验作者绑定、版本去重、日期、限额。
4. 逐站适配 Neo Lab article lists/body/date；受限页面可保存 discovery metadata，
   明确正文未获取。不要把一个 universal HTML scraper 当所有网站的完整实现。
5. X 按 known-post / public timeline / personalized feed 分别验收；Scholar alerts 与
   OpenAlex key 若需要授权另处理。最后才考虑少量目标低频监控。

前端、AI Session、正式监控均不在本轮变更中。没有新 API、schema migration、
graph DB、模型调用、付费服务、VPS 部署或 timer 操作。

## 验证与回执

新 network tests 验证 proxy pinning / 原始 Host 与 SNI、private redirect、bypass、
secret-safe 错误、403 不回退、socket cleanup、gzip 上限与完整性。
文章筛选先以两个失败测试复现团队页问题，再修复与重放真实公开响应。
完整 scoped regression：**164 passed，0 failed / error / skipped，59.90 秒**，
结果见 `final-tests.xml`；不是网络全天可用率测试。
Python compilation 与 `git diff --check` 通过；本轮五份 context 文档的 82 个内部链接
全部存在，含使用到的 Markdown anchors。最终保护检查见 `validation.json`。

本机 ignored 根目录：`artifacts/runs/2026-10-09/source-channel-recovery/`。

- `network-diagnostic.json`：同 URL / payload 的 direct 与 loopback A/B。
- `live-channels/receipt.json`：19 个逻辑 fetch 的原始通道结果；保留 harness 错误。
- `live-channels/receipt-with-offline-replay.json`：arXiv RSS 离线修正，不重复请求。
- `transport-followup.json`：DeepMind encoding / 显式 direct redirect 链失败。
- `live-probe/receipt.json`：修复网络后的三源首候选；仍包含修复筛选前的 team 结果。
- `article-probe/receipt.json`：2 个正文成功、1 个 shell 拒绝；正文仅写新隔离库。
- `selection-replay.json`：正式筛选器对本次真实响应的离线 replay。
- `final-tests.xml`：最终 scoped regression。
- `validation.json`：测试汇总、内部链接与原库 / frozen artifacts 最终 hash。

所有测试脚本、public payload、隔离 DB 与缓存均不纳入 Git。本轮 production code
仅改 `workbench/network.py`、`workbench/ingest.py`，加相关测试和本说明及索引。
原 Workbench DB、冻结 DTO / design packet 的前后 hash 均相同。
未重启服务、提交或 push；待与下一条集成工作一起审查。
