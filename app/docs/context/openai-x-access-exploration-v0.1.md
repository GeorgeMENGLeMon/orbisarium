# OpenAI 与相关人物：公开来源试读 V0.1

核查日期：2026-10-11，Asia/Shanghai。范围是**公开通道可获得性**，不是正式研究
报告、人员任职数据库更新或持续追踪上线。沿用已有安全网络入口，所有正文仅保存在
隔离本机 artifacts 中；没有改 Approved Figma、领域模型、冻结契约或运行数据库。

## 先看结论

**OpenAI 并非只有 `openai.com/index/` 一种来源。** 本轮取得 Developer Blog 正文、
Markdown Changelog、版本固定的 Cookbook 技术材料、官方数学研究仓库和一份官方
CDN 博客 PDF。它们是独立的官方制品，不自动等价于主站文章全文。

**X 人物身份入口可找，完整动态获取尚未打通。** 四个人的主页确认了 X 账号链接，
但本轮自动帖子正文、时间线条数均为 **0**。X、FxEmbed 和官方 Publish oEmbed 的
robots 检查排除了当前采集器请求。未轮换身份、代理、实例或凭证绕过限制。

共保存 **13 份可读文本、28 份原始响应、13 个唯一图片 URL 引用**。13 份文本包括
目录和人物主页，**不是 13 条新闻**；图片引用尚未独立下载。另下载了包含原有
页面图像的 8,573,289-byte PDF，38 页文本可提取，第一页已实际渲染检查。

## OpenAI 通道矩阵

| 入口 | 本轮实际结果 | 应怎样使用 / 不应怎样理解 |
|---|---|---|
| [News RSS](https://openai.com/news/rss.xml) | 1,287 个 feed 项；2026-07-11 至 10-11 上海自然日范围内 180 个元数据项，其中 6 项明确标有 Research category | 混合 research、产品、客户案例等；仅元数据，不代表 180 份正文或全站完整覆盖 |
| [主站研究文章](https://openai.com/index/sharing-ai-progress-in-mathematics/) | 本机安全采集器 HTTP 403；本轮 web 阅读工具能读正文 | 人工 web-tool 可读与本机 collector 恢复是两件事，不能把前者计入本机全文成功数 |
| [Developer Blog](https://developers.openai.com/blog) | 索引发现 36 个文章链接；限量试读 2 篇取得 6,255 / 6,818 字符正文 | 可作为技术与工程信息的独立通道；36 是本页发现数，不是全站文章总量 |
| [Developers 文档索引](https://developers.openai.com/llms.txt) | 索引文本可读 | 用于发现精确文档地址，索引本身不是文章；不要一次性重复抓整个文档站 |
| [Markdown Changelog](https://developers.openai.com/api/docs/changelog.md) | 74,341 字符的当前文档快照及链接可读 | 页面汇集多个日期条目，不赋予整个快照一个伪造的新闻发布时间 |
| [官方 Cookbook registry](https://github.com/openai/openai-cookbook/blob/main/registry.yaml) | 323 个目录记录、140 个作者目录项；试读 2 份技术源文件成功 | 日期来自 registry，不来自 Git commit 时间；署名不能直接推定作者任职或所有权关系 |
| [官方 math 仓库](https://github.com/openai/math) | README 与 CONTENTS 可读并固定 revision | 是主站报道链接到的研究制品；取得目录不等于读完所有稿件，更不等于验证其中研究结论 |
| [官方 CDN 博客 PDF](https://cdn.openai.com/API/docs/deep_research_blog.pdf) | Introducing deep research，38 页，可读文本及可见版式确认 | 首页面内发表日期 2025-02-02；页眉打印日期 2025-02-21 不能当发表日期。历史技术资料，不是近期动态 |

Cookbook 固定版本：`5bd6cb40b6b84b69b2032d810610aa85064102df`。
math 固定版本：`fd4aeeb2ee4fc729c18d98444fed42fd0529eeeb`。
版本号只固定本次源码内容，不证明发布日、研究质量或作者当前雇主。

### 最值得先打开的材料

- [Rethinking skills and prompts for GPT-6 Astra](https://developers.openai.com/blog/rethinking-skills-and-prompts-for-gpt-6-astra)：2026-09-11，页面署名 Eric Provencher；提示、skills 与 coding-agent 工作流的官方技术文章。
- [What makes a great ChatGPT app](https://developers.openai.com/blog/what-makes-a-great-chatgpt-app)：2025-11-24，页面署名 Corey Ching；是经典开发参考，不放进“今日动态”。
- [Run Agents API sandboxes on AWS Lambda MicroVMs](https://github.com/openai/openai-cookbook/blob/5bd6cb40b6b84b69b2032d810610aa85064102df/examples/agents_api/sandboxes/aws/README.md)：registry 日期 2026-09-29；只保存/读源文件，本轮没有运行代码、创建 AWS 资源或安装其中的组件。
- [Harness-aware evaluation of plugins](https://github.com/openai/openai-cookbook/blob/5bd6cb40b6b84b69b2032d810610aa85064102df/examples/partners/harness_aware_plugin_evals/harness_aware_plugin_evals.ipynb)：registry 日期 2026-09-23；保存完整 notebook 原件，并提取 Markdown cells 阅读，未执行代码。

这是来源与阅读入口清单，不是对这些文章建议的独立有效性评估。

## 人物与 X：身份、时间、可获得性分开

[候选 watchlist](../../artifacts/runs/2026-10-11/oai-x-channel-exploration/watchlist.json)
保存 8 个对象及出处；3 个已有人物复用名册 ID，其余不分配新的 canonical ID。
这里不把“相关人物”一律归成“当前 OpenAI 员工”。

| 对象 | 已核的入口 | 当前边界 |
|---|---|---|
| Noam Brown | [主页](https://noambrown.com/)直接链接 [@polynoamial](https://x.com/polynoamial)、Scholar 和 LinkedIn；主页自述研究 reasoning/RL/self-play/multi-agent | 自述在 OpenAI 任职，但主页没有可确认的更新时间；当前任职未独立复核 |
| Jakub Pachocki | [An Alien Mind](https://openai.com/index/an-alien-mind/) 是 2026-09-06 官方署名文章，标为 Chief Scientist | 可按署名文章、论文和演讲追踪；未核到可靠 X 账号，不猜 handle；职位声明保留来源日期 |
| Mark Chen | [2025-03-24 官方公告](https://openai.com/index/leadership-updates-march-2025/)记载 Chief Research Officer | X `markchen90` 仍只是候选；相同 Reddit username 不证明 X 身份。公告不是当前任职的无期限确认 |
| Shunyu Yao | [主页](https://ysymyth.github.io/)链接 [@ShunyuYao12](https://x.com/ShunyuYao12)、论文、代码、演讲 | 主页明确 last updated Feb 2025；其中 OpenAI 自述不能直接当 2026 年当前任职 |
| Lilian Weng | [技术博客](https://lilianweng.github.io/)链接 [@lilianweng](https://x.com/lilianweng) 和 Scholar | 博客索引本次取得；尚未抓完整历史博客。当前任职未核，不采用 Grok 趋势摘要作人事事实 |
| Andrej Karpathy | [主页](https://karpathy.ai/)链接 [@karpathy](https://x.com/karpathy)、GitHub、YouTube | 官网列出的 OpenAI 经历为 2015–2017、2023–2024；展示为历史经历，不归为当前员工 |
| Eric Provencher | 上述 Developer Blog 2026-09-11 文章署名 | 是已核文章作者；未核任职角色和 X 账号，不补造 |
| Corey Ching | 上述 Developer Blog 2025-11-24 文章署名 | 是已核文章作者；未核任职角色和 X 账号，不补造 |

主页中指向合作者的 tweet、GitHub 项目或论文链接，不自动当成主页主人的账号、
本人独立作品或确认关系。Scholar 只记录身份主页提供的入口，本轮未抓 profile。
机构账号 [@OpenAI](https://x.com/OpenAI) 由官网链接确认；机构发布与个人观点须分栏。

### X 通道的实际失败是什么

1. X 个人页：robots 排除当前 `GetInformation-Reader`；没有将登录页或空壳计为成功。
2. FxEmbed：6 个公开 timeline 候选和 1 个已知帖子候选被 robots 门禁排除，未请求这些 API 内容；不能据此说服务已关闭或 API 返回了空时间线。
3. [官方 oEmbed 文档](https://docs.x.com/x-for-websites/oembed-api)明确提供匿名发布接口。实际检查 `publish.x.com` 的 robots 后，本轮采集器仍 fail-closed，没有将“文档声称支持”写成“现场取到帖子”。
4. web 阅读工具单独打开 Noam、Shunyu、Karpathy 三个指定 permalink，均为 403。搜索中的个人账号、外部转述或 Grok 趋势仅作发现，不能替代全文。

10-09 的较早 FxEmbed probe 曾返回一条指定帖及两条 timeline item；旧回执保留。
本轮额外应用 robots 门禁，所以结果与旧 probe 的检查范围不同，**不是已证明 X
或 FxEmbed 在两天内发生了服务退化**。也未读取私人 Following/Home 或导出 Cookie。

## 本轮最小代码修复

GitHub 两个公开 API 请求初始为 HTTP 415。安全 fetch 的固定 `Accept` 列表只有
HTML/XML/RSS，没有 JSON。先新增 2 个失败的协商回归用例，再补入
`application/json,text/plain`。相同两个 API 在新回执中成功，取得可固定的 revision。

没有增加任意 headers/认证注入，没有改变 Host、TLS、公开地址固定、重定向、大小
与时间限制，也没有为 403 自动切换代理。原 415 回执没有覆写。
已有运行中的后端没有重启；新进程 probe 使用了修复后的代码，不代表所有预览已部署。

另发现 Developer Blog 日期适配缺口：页面可见日期和作者存在，但既有正文 extractor
的 `published_at` 返回 null。本轮只在隔离 manifest 中从保存的 DOM 提取，并保留
选择器、原始响应路径与 hash；原 receipt 保留 null。没有借抓取时间填成发布日期。
后续正式接入需为该 DOM 适配独立加 fixtures/tests。

## 回执与可复查产物

固定本机入口：
`artifacts/runs/2026-10-11/oai-x-channel-exploration/`。

- [Manifest](../../artifacts/runs/2026-10-11/oai-x-channel-exploration/manifest.json)：13 份正文/目录、来源 URL、响应/body hash、日期出处、链接与图片引用。
- [第一次试采](../../artifacts/runs/2026-10-11/oai-x-channel-exploration/receipt.json)：RSS/Developer Blog/PDF/人物主页、403、415、robots 排除。
- [GitHub 修复后回执](../../artifacts/runs/2026-10-11/oai-x-channel-exploration/github-json-followup/receipt.json)：版本固定和技术源文件。
- [X 官方 oEmbed 检查](../../artifacts/runs/2026-10-11/oai-x-channel-exploration/x-official-oembed/receipt.json)：实际 robots 门禁结果，0 帖子、0 时间线内容。
- [最近三个月 RSS 元数据](../../artifacts/runs/2026-10-11/oai-x-channel-exploration/rss-last-three-months-metadata.json)：上海日期转换与原 feed 日期并存，均未标为正文。
- [校验结果](../../artifacts/runs/2026-10-11/oai-x-channel-exploration/validation.json)：28 响应/13 正文 hash；本机数据库、冻结 DTO/packet 不变。
- [PDF 第一页](../../artifacts/runs/2026-10-11/oai-x-channel-exploration/deep-research-first-page.png)：实际渲染结果。

102 项相关回归通过，包括网络门禁、协商、文章/Markdown 解析、发现、隔离存储与
阅读。新协商用例修复前 2 项失败，修复后通过。离线 finalizer 无网络，并可重复生成
相同 manifest。没有在本轮重跑整个后端测试集，不将 10-09 的全量结果冒充新验证。

## 建议接入顺序（尚未执行）

1. 将 **Developer Blog + Cookbook + Changelog** 作为三个不同类型的官方候选渠道；先完成日期/作者、图片原链、去重和固定来源版本的适配。
2. OpenAI RSS 用于发现报道；关联官网明示的 GitHub、CDN、论文等研究制品。主站未取得正文时保留缺口，相关制品标 `linked artifact`，不冒充原文全文。
3. 人物从主页、署名文章、论文、公开代码和演讲先做可用追踪。身份与任职带 as-of，链接属于谁须消歧。
4. X 单独设接入验收门：先核条款、授权与请求范围，若采用官方数据 API，再由用户确定凭证和小额预算；不能把任意兼容代理、Grok 摘要或 timeline embed 当可靠动态数据。
5. 最后再将真实捕获送入现有 CaptureResult → Observation → CandidateChange 流程。正文访问与来源可信度不是同一项，也不直接 promote 为 verified Signal/Assertion。

本轮停在公开来源探索与最小传输缺陷修复：没有大规模 crawling、监控、模型调用、
定时器恢复、云资源/付费 API、新 UI 或 canonical writes。隔离原件不加入 Git。
