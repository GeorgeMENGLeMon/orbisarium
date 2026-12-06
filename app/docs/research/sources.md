# 完整来源索引

[返回主导读](README.md)

按作品去重，论文的代码和项目页附在同一记录中；有独立论述的发布文章另列。条目标题使用稳定 ID，便于专题和以后聊天直接链接。英文正式题名便于检索，不要求你先读懂所有英文。

## Status

本轮核验日期：**2026-09-10**。核验深度不是质量排名，也不是你的阅读进度。

- **正文**：核读了相关正文或 README，非逐字通读全部附件，非运行验证。
- **摘要**：核读题名、作者、日期和摘要；未逐节核查论文与实验。
- **元数据**：核对身份或链接目的地；不足以支撑详细方法与性能结论。
- **历史**：从旧笔记或上轮核读记录保留，本轮未重新确认内容。遇到访问失败会另说。
- **待确认**：无法唯一定位作品、作者或原始内容，不作为已验证方法推荐。

论文日期优先记首次提交日期，修改版另注；持续维护的产品/文档没有固定发布日期时明确写“持续更新”。没有列出代码表示本轮没有确认配套代码，不意味着作者没有公开代码。所有条目均**未在本轮复现**。历史记录中的机构归属不作为人物当前任职证明。

导航：[个人实践](#personal) · [信息与媒体](#collection) · [研究 Agent](#agents) · [自进化](#improvement) · [设计](#design) · [基础思想](#foundations) · [覆盖与缺口](#coverage)

## Personal

本组导读：[个人研究所与知识积累](topics/personal-research.md)。来源主要为 2026-09-09 至 09-10 的本任务讨论与作者原始材料。

### karpathy-llm-wiki

**LLM Wiki** · Andrej Karpathy · 日期待重新确认 · 作者实践笔记。
- 原始来源：[Gist](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)。这是思路文件，不是完整软件发行版。
- 核验：**历史**。上一轮已核读；本轮两次网页访问超时，GitHub API 返回错误，没有以评论区或第三方文章替代作者正文。
- [详细导读](topics/personal-research.md#llm-wiki)。勿与下方同名论文系统混同。

### evergreen-notes

**Evergreen notes** · Andy Matuschak · 持续更新，入口未给固定日期 · 作者工作笔记。
- 原始来源：[笔记及关联原则](https://notes.andymatuschak.org/z5E5QawiXCMbtNtupvxeoEX)。作者其他项目：[主页](https://andymatuschak.org/)。
- 核验：**正文**，核读入口与其概念组织方式，未宣称读完全部链接；[导读](topics/personal-research.md#evergreen-notes)。

### tools-for-thought

**How can we develop transformative tools for thought?** · Andy Matuschak、Michael Nielsen · 2019（历史书目信息）· 长文。
- 原始来源：[Numinous Productions](https://numinous.productions/ttft/)。
- 核验：**历史**，本轮未通读；作为进一步阅读，不归为已实现的自主研究产品。

### simon-async-research

**Code research projects with async coding agents like Claude Code and Codex** · Simon Willison · 2025-11-06 · 个人实践文章。
- 原始来源：[作者博客](https://simonwillison.net/2025/Nov/6/async-code-research/)。
- 核验：**正文**，包括作者对未充分人工复核产出的限定；[导读](topics/personal-research.md#simon-willison)。

### simon-research-repo

**simonw/research** · Simon Willison 与其研究 agent 产出 · 持续更新 · 实践仓库。
- 原始来源：[研究目录与结果](https://github.com/simonw/research)。
- 核验：**历史**，上轮看过目录，本轮核对关联实践文章；未逐个验证仓库实验。代码与报告不是自动获得信任的依据。

### simon-beats

**Adding TILs, releases, museums, tools and research to my blog** · Simon Willison · 2026-02-20 · 工程实践文章。
- 原始来源：[Beats](https://simonwillison.net/2026/Feb/20/beats/)。
- 核验：**正文**（检索返回的相关文章段落）；用于不同活动汇入时间线，不是新闻采集权限说明。

### lifeos

**LifeOS** · Daniel Miessler 与贡献者 · 持续更新 · 开源个人 AI 工作环境。
- 原始来源：[仓库](https://github.com/danielmiessler/LifeOS)。检索别名：PAI、Personal AI Infrastructure；旧别名不额外计数。
- 核验：**正文**，README 的记忆、技能、个人目标及运行框架说明；未安装，未测试跨模型兼容性。[导读](topics/personal-research.md#lifeos)。

### llm-wiki-paper

**Retrieval as Reasoning: Self-Evolving Agent-Native Retrieval via LLM-Wiki** · 作者名单待复核 · 2026-05（arXiv 编号；日期待核）· 论文。
- 原始来源：[arXiv:2605.25480](https://arxiv.org/abs/2605.25480)；配套：[自述为官方发布的仓库](https://github.com/WeAgentAI/LLM-Wiki)。
- 核验：**元数据**，检索确认题名与仓库关联，未核读全文。与 Karpathy 的 gist 分列，不推断合作、继承或作者关系。

## Collection

本组导读：[信息追踪与研究阅读](topics/tracking-and-reading.md)。来源为当前对话、早期 People Source Graph / Signal System，以及 Dossier-first 设计。标“补充”的技术文档用于说明旧想法，不冒充早已配置成功的接口。

### folo

**Folo** · RSSNext 与贡献者 · 持续更新 · 开源阅读器；检索别名 Follow。
- 原始来源：[仓库](https://github.com/RSSNext/Folo)。
- 核验：**正文**，README 的订阅、AI 阅读和媒体类型说明；未审计私有后端或验证所有站点接入。

### rsshub

**RSSHub** · DIYgod 与贡献者 · 持续更新 · 来源适配与订阅项目。
- 原始来源：[仓库](https://github.com/DIYgod/RSSHub)；配套：[路由文档](https://docs.rsshub.app/)。
- 核验：仓库 **正文**；文档本轮错误/403，未把路由目录存在等同于路由运行成功。

### rss-spec

**RSS 2.0 Specification** · RSS Advisory Board · 2009-03-30，2.0.11 · 格式规范（本轮补充）。
- 原始来源：[规范](https://www.rssboard.org/rss-specification)。
- 核验：**正文**，重点 item、description、enclosure；用于区分元数据、摘要和媒体附件。

### fxembed

**FxEmbed / FxTwitter** · FxEmbed 项目 · 持续更新 · 第三方嵌入/解析服务。
- 原始来源：[项目文档](https://docs.fxembed.com/)。
- 核验：**历史**，由旧来源策略中的项目名定位；未测试 endpoint，不作 X 官方权限或完整性保证。

### x-embed

**X 嵌入与 oEmbed 文档线索** · X · 持续更新 · 官方文档。
- 原始来源：[旧 oEmbed 链接](https://developer.x.com/en/docs/x-for-websites/oembed-api)；本轮目的地：[X 文档总览](https://docs.x.com/overview)。
- 核验：**元数据**，旧地址重定向到通用入口，具体新文档定位待补；未测试嵌入或帖子获取。

### brave-search

**Brave Search API** · Brave · 持续更新 · 搜索接口。
- 原始来源：[官方入口](https://brave.com/search/api/)。
- 核验：**历史**；来自早期来源策略，搜索发现只能提供线索，未验证当前账户或计费。

### twscrape

**twscrape** · vladkens 与贡献者 · 持续更新 · 第三方项目。
- 原始来源：[仓库](https://github.com/vladkens/twscrape)。
- 核验：**历史**；旧笔记仅列作 P3 研究备用，非推荐启用方案，未访问账号或尝试绕过平台限制。

### arxiv-api

**arXiv API** · arXiv · 持续更新 · 书目检索文档。
- 原始来源：[API User's Manual](https://info.arxiv.org/help/api/user-manual.html)。
- 核验：**历史**；本文不固定其当前频率限制或认证政策，也不将检索返回当成 PDF 全文已获取。

### openalex

**OpenAlex Authentication** · OpenAlex · 页面更新 2026-08-19 · 官方文档。
- 原始来源：[当前帮助中心](https://help.openalex.org/api/authentication/)；原讨论地址 `developers.openalex.org/guides/authentication` 已重定向。
- 核验：**正文**，认证、预算与分页提示；未测试我们的凭证或批量任务。

### crossref

**Crossref REST API** · Crossref · 持续更新 · 元数据接口（按历史设计补充入口）。
- 原始来源：[官方文档](https://www.crossref.org/documentation/retrieve-metadata/rest-api/)。
- 核验：**历史**；作为 DOI、出版元数据线索，不承诺全文覆盖。

### semantic-scholar

**Semantic Scholar Academic Graph API** · Semantic Scholar / Ai2 · 持续更新 · 学术图谱接口。
- 原始来源：[官方入口](https://www.semanticscholar.org/product/api)。
- 核验：**历史**；旧 Signal System 明确引用，未实测当前权限、速率或完整性。

### orcid

**ORCID** · ORCID · 持续更新 · 研究者身份基础设施。
- 原始来源：[开发者说明](https://info.orcid.org/documentation/)。
- 核验：**历史**；从 Dossier-first 身份源名单补充官方入口，个人身份匹配仍需证据。

### dblp

**dblp** · dblp 团队 · 持续更新 · 计算机科学书目。
- 原始来源：[dblp](https://dblp.org/)。
- 核验：**历史**；保留发现与书目用途，未验证具体下载任务。

### openreview

**OpenReview** · OpenReview 团队 · 持续更新 · 论文与评审平台。
- 原始来源：[官方文档](https://docs.openreview.net/)。
- 核验：**历史**；平台公开条目与非公开评审信息的访问范围不能混淆。

### google-scholar

**Google Scholar Search Help** · Google · 持续更新 · 搜索帮助。
- 原始来源：[官方帮助](https://scholar.google.com/intl/en/scholar/help.html)。
- 核验：**历史**；不据此假定有可自由批量调用的 Scholar 公共 API。

### youtube-transcripts

**View video transcripts** · YouTube / Google · 持续更新 · 官方帮助。
- 原始来源：[转录说明](https://support.google.com/youtube/answer/15930243)。
- 核验：**元数据**，本轮确认该帮助页；不是任意视频下载字幕的授权或成功证明。

### podcast-rss

**Podcast RSS feed requirements** · Apple Podcasts for Creators · 持续更新 · 发布文档。
- 原始来源：[当前文档](https://podcasters.apple.com/support/823-podcast-requirements)。
- 核验：**元数据**；附件结构参照本索引的 RSS 规范，未获取任意用户节目。

### hust-library

**华中科技大学图书馆资源导航** · 华中科技大学图书馆 · 持续更新 · 用户提供的官方入口。
- 原始来源：[数据库导航](https://libresource.hust.edu.cn/next/resource/databases/navigation)；配套：[资源主页](https://lib.hust.edu.cn/index.html#/resource)。
- 核验：**历史**；未登录、未测试校园订阅、未保存会话或下载受限数据库。

### fai-seminar

**FAI-Seminar** · 组织者署名待官网复核 · 持续更新 · 讲座来源。
- 原始来源：[主页](https://www.fai-seminar.ac.cn/)；配套：[往期讲座](https://www.fai-seminar.ac.cn/FAI/previous.html)。
- 核验：**历史**；在当前 `research-community-seeds.yaml` 找到明确链接，Bilibili 条目仍标记需核 URL。种子存在不代表已经采集成功。

### karpathy-case

**Karpathy 长程 3D 生成案例原帖** · Andrej Karpathy · 发布时间本轮未重核 · X 帖子。
- 原始来源：[用户提供的帖子](https://x.com/karpathy/status/2083749667410727319)。去掉了分享参数。
- 核验：**历史**；来自阅读器改版案例，本轮未复核视频、代码、时长、成本或模型身份，不重新发布旧报告数字。

### feifei-case

**Fei-Fei Li 帖子线索** · 账号 `drfeifei` · 日期与正式内容待核 · X 帖子。
- 原始来源：[历史浏览上下文中的帖子](https://x.com/drfeifei/status/2082137344547963269)。
- 核验：**历史**；保存作来源回查，不根据邻近的比赛讨论就给帖子编造赛事题名。

### unresolved-products

**Deepod / Deport / Cast post** · 产品身份与作者未确定 · 日期未知 · 口述来源线索。
- 原始来源：可访问的用户对话，未提供可唯一定位的产品链接；“Castopod”只是可能混淆的名字，不认定为同一产品。
- 核验：**待确认**。需要产品网址或截图；目前仅保留视频/播客发现、字幕、翻译、摘要的需求，不替该产品编造内部实现。

### unresolved-neolab

**NeoLab Map 目录线索** · 维护者未知 · 日期未知 · 名称线索。
- 原始来源：Target Radar 计划中的目录名称，未定位唯一官方地址。
- 核验：**待确认**。仅说明目录可用于发现候选；不凭名称给任何 Lab 可信度背书。

### newsletters-wiki

**newsletters.wiki** · 维护者与日期待核 · 历史 newsletter 发现线索。
- 原始来源：[旧地址](http://newsletters.wiki)，来自早期 Signal System。
- 核验：**历史**；未确认可用性和所有权，不作为推荐基础设施。

### allmynews

**allmynews.com** · 维护者与日期待核 · 历史聚合入口线索。
- 原始来源：[旧地址](http://allmynews.com)，来自早期 Signal System。
- 核验：**历史**；未确认可用性和所有权，与 newsletters.wiki 分列。

## Agents

本组导读：[研究 Agent 与证据链](topics/research-agents.md)。历史来源：方法地图、方法注册表、agent ontology 与 Execution Harness 计划；新资料来自本轮讨论。

### coala

**Cognitive Architectures for Language Agents** · Theodore R. Sumers、Shunyu Yao、Karthik Narasimhan、Thomas L. Griffiths · 2023-09-05；修订 2024-03-15 · 框架论文。
- 原始来源：[arXiv:2309.02427](https://arxiv.org/abs/2309.02427)。
- 核验：**摘要**；记忆、动作、决策框架，不是完整部署包。[导读](topics/research-agents.md#coala-and-react)。

### react

**ReAct: Synergizing Reasoning and Acting in Language Models** · Shunyu Yao 等 · 2022-10-06 · 论文。
- 原始来源：[arXiv:2210.03629](https://arxiv.org/abs/2210.03629)；配套：[论文列出的项目站](https://react-lm.github.io/)。
- 核验：**摘要**；区分外部观察与只写推理文本，未复现基准。

### tree-of-thoughts

**Tree of Thoughts: Deliberate Problem Solving with Large Language Models** · Shunyu Yao 等 · 2023-05（具体日待核）· 论文。
- 原始来源：[arXiv:2305.10601](https://arxiv.org/abs/2305.10601)。
- 核验：**元数据**；来源 A/R/O，作为候选路径搜索的深入阅读。

### graph-of-thoughts

**Graph of Thoughts: Solving Elaborate Problems with Large Language Models** · Maciej Besta 等 · 2023-08（具体日待核）· 论文。
- 原始来源：[arXiv:2308.09687](https://arxiv.org/abs/2308.09687)。
- 核验：**元数据**，题名、作者与概述；非逐节方法复核。来源 A。

### multiagent-debate

**Improving Factuality and Reasoning in Language Models through Multiagent Debate** · Yilun Du、Shuang Li、Antonio Torralba、Joshua B. Tenenbaum、Igor Mordatch · 2023-05-23 · 论文。
- 原始来源：[arXiv:2305.14325](https://arxiv.org/abs/2305.14325)。
- 核验：**元数据**；来源 A/O。多个输出之间达成一致不自动等于独立证据。

### autogen

**AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation** · Qingyun Wu 等 · 2023-08（具体日待核）· 论文。
- 原始来源：[arXiv:2308.08155](https://arxiv.org/abs/2308.08155)。
- 核验：**元数据**；来源 O，保留为多 Agent 对话组织参照，不引入运行依赖。

### kosmos-engineering

**How We Built Kosmos** · Andrew D White、Michael Skarlinski、Ludovico Mitchener、Siddharth M. Narayanan、Tyler Nadolski · 2026-05-18 · 作者工程文章。
- 原始来源：[Edison Advances](https://advances.edisonscientific.com/research/how-we-built-kosmos/)。
- 核验：**正文**，包含持续协作与隔离环境说明；不是我们的独立产品审计。[导读](topics/research-agents.md#kosmos)。

### kosmos-launch

**Announcing Kosmos** · Edison Scientific 团队 · 2025-11-05（上一轮记录）· 发布说明。
- 原始来源：[Edison Advances](https://advances.edisonscientific.com/research/announcing-kosmos/)。
- 核验：**历史**；不将早期宣传性效率比较当作我们的预期收益。

### paperqa

**PaperQA** · FutureHouse / Edison 与贡献者 · 持续更新 · 开源科学文献问答项目。
- 原始来源：[仓库](https://github.com/Future-House/paper-qa)。
- 核验：**正文**，README 的引用问答、检索与版本说明；库、算法名称与商业产品版本需区分。[导读](topics/research-agents.md#paperqa)。

### paperqa3

**Introducing PaperQA3: a frontier multimodal deep research agent for science** · Andrew D White、James D Braza、Michael Pieler、Michael Skarlinski、Siddharth Narayanan · 2026-02-18 · 官方介绍。
- 原始来源：[Edison Advances](https://advances.edisonscientific.com/research/edison-literature-agent/)。代码关联见 `paperqa`，不重复登记。
- 核验：**正文**，相关多模态描述；性能与文献覆盖为作者/产品陈述，未独立验证。

### science-one-blog

**Science One Framework: A verifiable autonomous research framework via Chain-of-Evidence** · Rui Meng、Tomas Pfister · 2026-07-30 · Google Research 工程文章。
- 原始来源：[文章](https://research.google/blog/science-one-framework-a-verifiable-autonomous-research-framework-via-chain-of-evidence/)。
- 核验：**正文**；明确是实验性原型，不是生产就绪工具。[导读](topics/research-agents.md#science-one)。

### scientist-one

**ScientistOne: Towards Human-Level Autonomous Research via Chain-of-Evidence** · Rui Meng 等 · 2026-05-25 · 论文。
- 原始来源：[arXiv:2605.26340](https://arxiv.org/abs/2605.26340)；配套：[论文列出的项目页](https://scientist-one.github.io/)。
- 核验：**摘要**；与上方工程文章相互关联，不混用标题，也不把作者成绩写成普遍保证。

### google-co-scientist

**Accelerating scientific breakthroughs with an AI co-scientist** · Juraj Gottweis、Vivek Natarajan / Google Research · 2025-02-19（上一轮记录）· 官方研究介绍。
- 原始来源：[Google Research](https://research.google/blog/accelerating-scientific-breakthroughs-with-an-ai-co-scientist/)。
- 核验：**元数据**，本轮页面可访问；详细方法依据上一轮记录，未逐项重读实验。

### ai-scientist

**The AI Scientist: Towards Fully Automated Open-Ended Scientific Discovery** · Chris Lu、Cong Lu、Robert Tjarko Lange、Jakob Foerster、Jeff Clune、David Ha · 2024-08-12 · 论文。
- 原始来源：[arXiv:2408.06292](https://arxiv.org/abs/2408.06292)；配套：[作者项目介绍](https://sakana.ai/ai-scientist/)。
- 核验：**摘要**；来源 A/R。模拟评审的阈值不是现实论文录用证明。

### agent-laboratory

**Agent Laboratory: Using LLM Agents as Research Assistants** · Samuel Schmidgall 等 · 2025-01-08；修订 2025-06-17 · 论文。
- 原始来源：[arXiv:2501.04227](https://arxiv.org/abs/2501.04227)；配套：[作者仓库](https://github.com/SamuelSchmidgall/AgentLaboratory)。
- 核验：**摘要**；来源 R，不能把该项目归给 Sakana 团队。

### swe-agent

**SWE-agent** · SWE-agent 团队与贡献者 · 持续更新 · 编码 agent 项目。
- 原始来源：[仓库](https://github.com/SWE-agent/SWE-agent)。
- 核验：**历史**；来源 A，保留操作环境设计用途，不能与 SWE-bench 评测集混同。

### openai-harness

**Harness Engineering** · OpenAI · 日期待核 · 工程文章。
- 原始来源：[OpenAI](https://openai.com/index/harness-engineering/)。
- 核验：**历史**；来源 A/R/H。这里不根据旧配置判断当前 Codex 功能、模型或额度。

### anthropic-agents

**Building Effective Agents** · Anthropic · 日期待核 · 工程文章。
- 原始来源：[Anthropic Engineering](https://www.anthropic.com/engineering/building-effective-agents)。
- 核验：**历史**；来源 A/R/H，用于区分简单工作流与 agent 的研究参照。

### anthropic-context

**Effective Context Engineering for AI Agents** · Anthropic · 日期待核 · 工程文章。
- 原始来源：[Anthropic Engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)。
- 核验：**历史**；来源 A/R，未把标题相似的 ACE 当作同一作品。

### anthropic-long-running

**Effective Harnesses for Long-running Agents** · Justin Young / Anthropic · 2025-11-26 · 工程文章。
- 原始来源：[Anthropic Engineering](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)。
- 核验：**正文**；来源 H，本轮核读初始化、增量执行、交接记录与验证；不是我们的执行证明。[导读](topics/research-agents.md#returning-after-an-interruption)。

### codex-skills

**Build skills** · OpenAI · 持续更新 · 官方文档。
- 原始来源：[当前目的地](https://learn.chatgpt.com/docs/build-skills)；配套：[OpenAI skills 仓库](https://github.com/openai/skills)。
- 核验：**元数据**（历史链接重定向由只读核对任务确认）；来源 R/H，未安装。

### codex-agents-md

**AGENTS.md instructions** · OpenAI · 持续更新 · 官方文档。
- 原始来源：[当前目的地](https://learn.chatgpt.com/docs/agent-configuration/agents-md)。
- 核验：**元数据**（重定向）；来源 R/H，原始历史文档地址不重复列为另一作品。

### codex-hooks

**Hooks** · OpenAI · 持续更新 · 官方文档。
- 原始来源：[当前目的地](https://learn.chatgpt.com/docs/hooks)。
- 核验：**元数据**（重定向）；来源 H，不推导我们当前安装版本已支持所有功能。

### codex-subagents

**Subagents** · OpenAI · 持续更新 · 官方文档。
- 原始来源：[当前目的地](https://learn.chatgpt.com/docs/agent-configuration/subagents)。
- 核验：**元数据**（重定向）；来源 H。

### claude-skills

**Claude Code Skills** · Anthropic · 持续更新 · 官方文档。
- 原始来源：[Skills](https://code.claude.com/docs/en/skills)。
- 核验：**元数据**（旧域名重定向）；来源 H，仅比较方法，不切换我们的运行框架。

### claude-hooks

**Claude Code Hooks** · Anthropic · 持续更新 · 官方文档。
- 原始来源：[Hooks](https://code.claude.com/docs/en/hooks)。
- 核验：**元数据**（重定向）；来源 H。

### claude-subagents

**Claude Code Subagents** · Anthropic · 持续更新 · 官方文档。
- 原始来源：[Subagents](https://code.claude.com/docs/en/sub-agents)。
- 核验：**元数据**（重定向）；来源 H。

### claude-memory

**Claude Code Memory** · Anthropic · 持续更新 · 官方文档。
- 原始来源：[Memory](https://code.claude.com/docs/en/memory)。
- 核验：**元数据**（重定向）；来源 H，不等同于模型权重学习。

### claude-settings

**Claude Code Settings** · Anthropic · 持续更新 · 官方文档。
- 原始来源：[Settings](https://code.claude.com/docs/en/settings)。
- 核验：**元数据**（重定向）；来源 H，不在本库记录认证信息。

## Improvement

本组导读：[方法改进与自进化](topics/self-improvement.md)。来源为本轮、旧方法地图 A 与注册表 R；不采用未经复核的基准提升百分比作为本系统收益。

### ace

**Agentic Context Engineering: Evolving Contexts for Self-Improving Language Models** · Qizheng Zhang、Changran Hu 等，包含 James Zou、Kunle Olukotun · 2025-10-06；修订 2026-03-29 · 论文。
- 原始来源：[arXiv:2510.04618](https://arxiv.org/abs/2510.04618)。配套代码：本轮未完成作者仓库关联核验，不把同名社区实现自动标为官方。
- 核验：**摘要**，包括生成、反思、整理和增量更新的概述；[导读](topics/self-improvement.md#ace)。

### mce

**Meta Context Engineering via Agentic Skill Evolution** · Haoran Ye、Xuning He、Vincent Arak、Haonan Dong、Guojie Song · 2026-01-29；修订 2026-02-11 · 论文。
- 原始来源：[arXiv:2601.21557](https://arxiv.org/abs/2601.21557)；配套：[论文配套仓库](https://github.com/metaevo-ai/meta-context-engineering)。
- 核验：论文 **摘要**；仓库 README 相关 **正文**。版本和评估基线可能不同，不混用结果。[导读](topics/self-improvement.md#mce)。

### reflexion

**Reflexion: Language Agents with Verbal Reinforcement Learning** · Noah Shinn、Federico Cassano、Edward Berman、Ashwin Gopinath、Karthik Narasimhan、Shunyu Yao · 2023-03-20；修订 2023-10-10 · 论文。
- 原始来源：[arXiv:2303.11366](https://arxiv.org/abs/2303.11366)。
- 核验：**摘要**；来源 A/O，语言反馈与经验记忆不等于权重更新。[导读](topics/self-improvement.md#feedback-first)。

### self-refine

**Self-Refine: Iterative Refinement with Self-Feedback** · Aman Madaan、Niket Tandon 等 · 2023-03-30；修订 2023-05-25 · 论文。
- 原始来源：[arXiv:2303.17651](https://arxiv.org/abs/2303.17651)；配套：[论文列出的项目页](https://selfrefine.info/)。
- 核验：**摘要**；来源 A，与 Reflexion 的跨尝试记忆分开说明。

### dspy

**DSPy: Compiling Declarative Language Model Calls into Self-Improving Pipelines** · Omar Khattab 等 · 2023-10-05 · 论文与框架。
- 原始来源：[arXiv:2310.03714](https://arxiv.org/abs/2310.03714)；配套：[DSPy 文档](https://dspy.ai/)。
- 核验：论文 **摘要**，文档未逐项复核；来源 A/R。[导读](topics/self-improvement.md#dspy-and-evaluation)。

### gepa

**GEPA: Reflective Prompt Evolution Can Outperform Reinforcement Learning** · Lakshya A Agrawal、Shangyin Tan 等 · 2025-07-25 · 论文。
- 原始来源：[arXiv:2507.19457](https://arxiv.org/abs/2507.19457)；配套：[摘要列出的代码](https://github.com/gepa-ai/gepa)。
- 核验：**摘要**（检索返回），未检查代码或复现。不是 DSPy 2023 原论文的别名，也不推出对所有任务优于 RL。

### karpathy-autoresearch

**autoresearch** · Andrej Karpathy · 持续更新 · 代码研究项目。
- 原始来源：[仓库](https://github.com/karpathy/autoresearch)；配套：[program.md](https://github.com/karpathy/autoresearch/blob/master/program.md)。
- 核验：**正文**（检索返回的任务说明），确认可变训练文件与固定评价的分工；来源 A/R，与 LLM Wiki 分列。[导读](topics/self-improvement.md#autoresearch)。

### software-changing

**Software Is Changing (Again)** · Andrej Karpathy · 日期待核 · 演讲。
- 原始来源：[旧注册表提供的视频](https://www.youtube.com/watch?v=LCEmiRjPEtQ)。
- 核验：**历史**；来源 A/R，本轮未观看、未取得或校对逐字稿。

### voyager

**Voyager: An Open-Ended Embodied Agent with Large Language Models** · Guanzhi Wang、Yuqi Xie、Yunfan Jiang 等 · 2023-05-25 · 论文。
- 原始来源：[arXiv:2305.16291](https://arxiv.org/abs/2305.16291)；配套：[作者项目](https://voyager.minedojo.org/)。
- 核验：**摘要**；来源 A/R，技能积累的任务环境是 Minecraft，不能直接推出网络研究能力。

### eureka

**Eureka: Human-Level Reward Design via Coding Large Language Models** · Yecheng Jason Ma、William Liang 等 · 2023-10（具体日待核）· 论文。
- 原始来源：[arXiv:2310.12931](https://arxiv.org/abs/2310.12931)；配套：[作者项目](https://eureka-research.github.io/)。
- 核验：**元数据**；来源 A/R，具体 reward 搜索设置待深读。

### funsearch

**Mathematical discoveries from program search with large language models** · FunSearch 作者团队（完整署名待核）· 2023 · 论文。
- 原始来源：[Nature](https://www.nature.com/articles/s41586-023-06924-6)；配套：[DeepMind 介绍](https://deepmind.google/discover/blog/funsearch-making-new-discoveries-in-mathematical-sciences-using-large-language-models/)。
- 核验：**历史**；来源 A/R，有限问题的可执行评价不等于开放信息研究已有可靠评分器。

### alphaevolve

**AlphaEvolve: A Gemini-powered coding agent for designing advanced algorithms** · Google DeepMind · 日期待核 · 研究介绍。
- 原始来源：[当前文章路径](https://deepmind.google/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/)。
- 核验：**元数据**（旧 discover 路径的目的地由只读核对任务确认）；来源 A/R，未复现。

### swe-bench

**SWE-bench: Can Language Models Resolve Real-World GitHub Issues?** · Carlos E. Jimenez、John Yang 等 · 2023-10-10 · 基准论文。
- 原始来源：[arXiv:2310.06770](https://arxiv.org/abs/2310.06770)。
- 核验：**元数据**；来源 O，用于理解真实问题评估，不是我们的日报基准。

### tau-bench

**tau-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains** · Shunyu Yao、Noah Shinn、Pedram Razavi、Karthik Narasimhan · 2024-06-17 · 基准论文。
- 原始来源：[arXiv:2406.12045](https://arxiv.org/abs/2406.12045)。
- 核验：**元数据**；来源 O，检索别名 τ-bench。

### osworld

**OSWorld: Benchmarking Multimodal Agents for Open-Ended Tasks in Real Computer Environments** · Tianbao Xie、Danyang Zhang 等 · 2024-04-11 · 基准论文。
- 原始来源：[arXiv:2404.07972](https://arxiv.org/abs/2404.07972)。
- 核验：**元数据**；来源 O，不能用桌面任务表现代替研究真实性验证。

### operator-system-card

**Operator System Card** · OpenAI · 日期待核 · 系统卡。
- 原始来源：[官方 PDF](https://cdn.openai.com/operator_system_card.pdf)。
- 核验：**历史**；来源 O，未重读 PDF，不作当前产品能力或安全保证。

## Design

本组导读：[阅读体验与呈现](topics/reading-experience.md)。来源 U 为旧 WebUI 参考集，T 为旧主题设计，G 为折叠组件研究，S 为早期 Signal System。普通网站只作视觉/工作流样本，不是官方设计语言的完整规范。

### readwise-reader

**Readwise Reader** · Readwise · 持续更新 · 产品页面。
- 原始来源：[Reader](https://readwise.io/read)。
- 核验：**历史**；来源 T，产品定位参照，具体设置见下一条。

### readwise-appearance

**Appearance** · Readwise · 持续更新 · 官方帮助。
- 原始来源：[Reader 外观文档](https://docs.readwise.io/reader/docs/faqs/appearance)。
- 核验：**正文**，阅读外观相关说明；来源 T，不等于复刻完整 UI。

### notion

**Notion 产品页面** · Notion · 持续更新 · 网站样本。
- 原始来源：[当前产品入口](https://www.notion.com/product)。
- 核验：**元数据**（旧域名目的地）；来源 U，导航与知识工作结构参照。

### notion-page-design

**Updating the design of Notion pages** · Notion · 日期待核 · 官方设计文章。
- 原始来源：[文章](https://www.notion.com/blog/updating-the-design-of-notion-pages)。
- 核验：**元数据**；来源 T/G，合并其不同语言/域名副本，未逐节核读。

### notion-content-style

**Customize and style your content** · Notion · 持续更新 · 官方帮助。
- 原始来源：[帮助页](https://www.notion.com/en-gb/help/customize-and-style-your-content)。
- 核验：**元数据**；来源 T，不是本项目必须采用的块编辑架构。

### typora

**About Themes** · Typora · 持续更新 · 官方主题文档。
- 原始来源：[文档](https://support.typora.io/About-Themes/)。
- 核验：**元数据**；来源 G，保留 Markdown 主题研究入口。

### apple-buttons

**Buttons** · Apple · 持续更新 · Human Interface Guidelines。
- 原始来源：[官方指南](https://developer.apple.com/design/human-interface-guidelines/buttons)。
- 核验：**历史**；用户批准的 EN / 中 按钮计划引用，本轮未重新做视觉测试。

### apple-disclosure

**Disclosure controls** · Apple · 持续更新 · Human Interface Guidelines。
- 原始来源：[官方指南](https://developer.apple.com/design/human-interface-guidelines/disclosure-controls)。
- 核验：**元数据**；来源 G，功能状态与展开结构参照。

### fluent-button

**Button usage** · Microsoft Fluent 2 · 持续更新 · 组件说明。
- 原始来源：[官方文档](https://fluent2.microsoft.design/components/web/react/core/button/usage)。
- 核验：**历史**；用户按钮方案引用，仅保留设计参考，不引入 React 依赖。

### material-states

**Interaction states** · Google Material Design 3 · 持续更新 · 设计指南。
- 原始来源：[官方文档](https://m3.material.io/foundations/interaction/states/overview)。
- 核验：**历史**；用户按钮方案引用，当前细节待再次核读。

### google-motion

**Making motion meaningful** · Google Design · 日期待核 · 设计文章。
- 原始来源：[文章](https://design.google/library/making-motion-meaningful)。
- 核验：**元数据**；来源 G，动效研究参考，不把动画数量当作体验质量。

### anthropic-design

**Anthropic 网站** · Anthropic · 持续更新 · 网站样本。
- 原始来源：[首页](https://www.anthropic.com/)。
- 核验：**历史**；来源 U，文章节奏与低干扰视觉参照，非工程方法论文。

### claude-space-to-think

**Claude is a space to think** · Anthropic · 日期待核 · 官方文章。
- 原始来源：[文章](https://www.anthropic.com/news/claude-is-a-space-to-think)。
- 核验：**元数据**；来源 T/G，主题设计背景。

### claude-product

**Claude 产品网站** · Anthropic · 持续更新 · 产品样本。
- 原始来源：[Claude](https://claude.com/)。
- 核验：**元数据**；来源 T，与个人口述“cloud 风格”关联，名称已纠正为 Claude。

### openai-design

**OpenAI 网站** · OpenAI · 持续更新 · 网站样本。
- 原始来源：[首页](https://openai.com/)。
- 核验：**历史**；来源 U，不据此宣称特定字体、组件已被本库完整复刻。

### openai-brand

**OpenAI Brand Guidelines** · OpenAI · 持续更新 · 品牌指南。
- 原始来源：[官方指南](https://openai.com/brand/)。
- 核验：**元数据**；来源 G，参考不等于可任意使用品牌资产。

### openai-research-design

**OpenAI Research** · OpenAI · 持续更新 · 研究页面样本。
- 原始来源：[研究入口](https://openai.com/research/)。
- 核验：**元数据**；来源 T，阅读呈现参考，不批量收入该站所有研究文章。

### economic-research-exchange

**Economic Research Exchange** · OpenAI · 日期待核 · 文章页面样本。
- 原始来源：[原文章](https://openai.com/index/economic-research-exchange/)。
- 核验：**元数据**；来源 T，作为版式样本，不在本库提供经济结论。

### nature-design

**Nature 作者初次投稿指南** · Nature · 持续更新 · 作者文档。
- 原始来源：[Initial submission](https://www.nature.com/nature/for-authors/initial-submission)。
- 核验：**元数据**；来源 T，论文结构与图文规范参考，不是网页主题的全部定义。

### nature-editorial

**Let's go 2020** · Nature Machine Intelligence 编辑部（具体署名待核）· 2020 · 社论页面样本。
- 原始来源：[Nature](https://www.nature.com/articles/s42256-020-0144-y)。
- 核验：**元数据**；正文受限，来源 T。它是排版样本，不是 AI agent 方法论文。

### linear

**Linear** · Linear · 持续更新 · 网站/工作流样本。
- 原始来源：[官网](https://linear.app/)。
- 核验：**历史**；来源 U，列表与工作流密度参照。

### github-design

**GitHub** · GitHub · 持续更新 · 工程协作样本。
- 原始来源：[官网](https://github.com/)。
- 核验：**历史**；来源 U，代码、活动、审查的组织参照；不是某一篇研究的依据。

### figma-dev-mode

**Figma Dev Mode** · Figma · 持续更新 · 产品样本。
- 原始来源：[官网页面](https://www.figma.com/dev-mode/)。
- 核验：**历史**；来源 U，多栏工具和检查器参照。

### stripe

**Stripe** · Stripe · 持续更新 · 网站样本。
- 原始来源：[官网](https://stripe.com/)。
- 核验：**历史**；来源 U，栅格和层级的旧参考；没有集成支付。

### vercel

**Vercel** · Vercel · 持续更新 · 产品样本。
- 原始来源：[官网](https://vercel.com/)。
- 核验：**历史**；来源 U，部署/日志界面参照；没有部署本项目。

### cloudflare-design

**Cloudflare Developers** · Cloudflare · 持续更新 · 文档网站。
- 原始来源：[官方文档](https://developers.cloudflare.com/)。
- 核验：**历史**；来源 U，深层导航与说明结构参照。

### supabase

**Supabase** · Supabase · 持续更新 · 产品样本。
- 原始来源：[官网](https://supabase.com/)。
- 核验：**历史**；来源 U，数据库与日志操作面参照；没有迁移数据库。

### datadog

**Datadog** · Datadog · 持续更新 · 监控产品样本。
- 原始来源：[官网](https://www.datadoghq.com/)。
- 核验：**历史**；来源 U，不是当前系统的监控服务。

### grafana

**Grafana** · Grafana Labs · 持续更新 · 监控产品样本。
- 原始来源：[官网](https://grafana.com/)。
- 核验：**历史**；来源 U，时间范围与指标呈现参照。

### sentry

**Sentry** · Sentry · 持续更新 · 问题调查界面样本。
- 原始来源：[官网](https://sentry.io/)。
- 核验：**历史**；来源 U，错误与上下文组织参照。

### slack

**Slack** · Slack · 持续更新 · 消息协作样本。
- 原始来源：[官网](https://slack.com/)。
- 核验：**历史**；来源 U，活动流与上下文导航参照。

### retool

**Retool** · Retool · 持续更新 · 内部工具样本。
- 原始来源：[官网](https://retool.com/)。
- 核验：**历史**；来源 U，表单、列表与操作控件参照。

### lilian-weng

**Lil'Log** · Lilian Weng · 持续更新 · 作者博客。
- 原始来源：[博客](https://lilianweng.github.io/)。
- 核验：**历史**；来源 S，清晰研究解释的参考，旧笔记未指定某一篇，不能声称读过全站。

### jay-alammar

**Jay Alammar's blog** · Jay Alammar · 持续更新 · 作者博客。
- 原始来源：[博客](https://jalammar.github.io/)。
- 核验：**历史**；来源 S，图解说明参考，具体文章待选择。

### chip-huyen

**Chip Huyen's blog** · Chip Huyen · 持续更新 · 作者博客。
- 原始来源：[作者网站](https://huyenchip.com/)。
- 核验：**元数据**，历史姓名线索定位到作者站；来源 S，未指定单篇。

### colah

**Colah's Blog** · Christopher Olah · 持续更新 · 作者博客。
- 原始来源：[博客](https://colah.github.io/)。
- 核验：**历史**；来源 S，解释与图示参考，未通读全部内容。

### distill

**Distill** · Distill 编辑与作者群体 · 文章各有日期 · 研究解释与交互文章平台。
- 原始来源：[网站](https://distill.pub/)。
- 核验：**历史**；来源 S，历史交互文章样本，不假设该刊当前仍持续发表。

### infographic-wechat

**“Nano Banana 信息图生成方法”**（旧笔记的描述性标签，非已核实正式题名）· 作者与日期未知 · 微信文章线索。
- 原始来源：[旧计划链接](https://mp.weixin.qq.com/s/Sv-Uc4F5dM6Wod7_btftGQ)。
- 核验：**待确认**，本轮无法打开或按 URL token 识别；来源 I，不补造作者和内容。

## Foundations

本组导读：[基础思想与长期探索](topics/foundations.md)。来源主要为方法注册表 R、ontology O，部分补充自上一轮研究讨论。

### bitter-lesson

**The Bitter Lesson** · Richard Sutton · 2019（历史书目信息）· 作者文章。
- 原始来源：[作者网站](https://www.incompleteideas.net/IncIdeas/BitterLesson.html)。
- 核验：**历史**；来源 R，不据此推出无限计算预算或取消工程校验。

### reward-enough

**Reward is Enough** · David Silver、Satinder Singh、Doina Precup、Richard S. Sutton · 2021-05-24 在线发表；2021-10 卷期 · 论文。
- 原始来源：[出版页面](https://www.sciencedirect.com/science/article/pii/S0004370221000862)；配套：[作者所在大学托管的 PDF](https://web.eecs.umich.edu/~baveja/Papers/RewardIsEnough.pdf)、[David Silver 论文目录](https://davidstarsilver.wordpress.com/publications/)。
- 核验：**摘要**（出版页面与作者 PDF 的检索返回）；来源 R。出版页直接打开失败，未重读全文；目录不替代论文论证。

### measure-intelligence

**On the Measure of Intelligence** · François Chollet · 2019-11-05 · 论文。
- 原始来源：[arXiv:1911.01547](https://arxiv.org/abs/1911.01547)；配套：[相关评价项目 ARC Prize](https://arcprize.org/)。
- 核验：**摘要**；来源 R，核对技能获得效率、先验与泛化的主张；ARC Prize 与这篇论文有关但不是同一发表物。

### poet

**POET: Endlessly Generating Increasingly Complex and Diverse Learning Environments and their Solutions through the Paired Open-Ended Trailblazer** · Rui Wang、Kenneth O. Stanley、Jeff Clune、Joel Lehman · 页面标注 2019-01-07 · 项目文章。
- 原始来源：[原项目文章](https://www.uber.com/blog/poet-open-ended-deep-learning/)。
- 核验：**正文**；来源 R，核读任务与解法配对、迁移的说明。该日期是网页日期，未用它替代论文发表日期；不根据“开放”推导无预算采集。

### omni

**OMNI: Open-endedness via Models of human Notions of Interestingness** · Jenny Zhang、Joel Lehman、Kenneth Stanley、Jeff Clune · 2023-06-02 · 论文。
- 原始来源：[arXiv:2306.01711](https://arxiv.org/abs/2306.01711)。
- 核验：**摘要**；来源 R，核读模型判断 interestingness 与可学习性结合的概述；相关实验设置待深读。

### data-centric-ai

**Data-centric AI 资源入口** · 页面维护者待核；旧记录关联 Andrew Ng 的方法讨论 · 持续更新 · 资源网站。
- 原始来源：[资源入口](https://datacentricai.org/)。
- 核验：**历史**；来源 R，不将整个站点归为 Andrew Ng 亲自撰写。

### data-centric-report

**Why it's time for data-centric artificial intelligence** · MIT Sloan 网站（具体记者署名待核）· 日期待核 · 报道。
- 原始来源：[MIT Sloan](https://mitsloan.mit.edu/ideas-made-to-matter/why-its-time-data-centric-artificial-intelligence)。
- 核验：**历史**；来源 R，是关于该方法的报道，不是 Andrew Ng 原创论文。

### second-half

**The Second Half** · Shunyu Yao · 2025-04-10 · 作者文章。
- 原始来源：[作者网站](https://ysymyth.github.io/The-Second-Half/)。
- 核验：**正文**，来源 O，本轮核读 utility problem 与评价假设的讨论；属于作者观点，不是能力保证。

### palm-e

**PaLM-E: An Embodied Multimodal Language Model** · Danny Driess、Fei Xia 等 · 2023-03-06 · 论文。
- 原始来源：[arXiv:2303.03378](https://arxiv.org/abs/2303.03378)。
- 核验：**元数据**；来源 O，外围具身/多模态背景，不是当前研究阅读链的必装模块。

### rt2

**RT-2: Vision-Language-Action Models Transfer Web Knowledge to Robotic Control** · Anthony Brohan 等 · 2023-07（具体日待核）· 论文。
- 原始来源：[arXiv:2307.15818](https://arxiv.org/abs/2307.15818)。
- 核验：**元数据**；来源 O，与当前信息系统的研究能力或 world model 不能直接等同。

## Coverage

### Inventory

首版共 **130 条记录**，包含可定位的作品/入口与明确保留的待确认线索。不是 130 篇论文，也不是 130 项阅读任务。代码与项目页附在对应作品下，不额外充数；跨专题引用同一记录不重复计数。

| 所在分组 | 记录数 |
| --- | ---: |
| 个人实践 | 8 |
| 信息与媒体 | 25 |
| 研究 Agent | 29 |
| 方法改进 | 16 |
| 设计与解释参考 | 38 |
| 基础思想 | 10 |
| 历史上下文待补 | 4 |
| **合计** | **130** |

核验深度按每条记录的主要作品统计：**正文 17、摘要 15、元数据 39、历史 52、待确认 7**。MCE 以论文摘要计数，配套 README 的正文核读另记在条目内；不能因读过配套介绍，就把论文升为正文已读。52 条历史记录没有在本轮重新核对内容，另有 39 条只到元数据层。

优先补出处的 7 条为：[口述产品名称](#unresolved-products)、[NeoLab Map](#unresolved-neolab)、[微信信息图文章](#infographic-wechat)、[Notion 来源补充](#notion-sources-supplement)、[Notion 日报模板](#notion-digest-supplement)、[Notion 提示词补充](#notion-prompts-supplement)、[未定位的报告](#unresolved-report)。除此之外，已定位记录中仍有作者或日期待核项，均在各条目显示，不计作“已核全元数据”。

### Scan Boundary

本索引不是互联网所有相关工作的综述，也不声称恢复了不可访问的全部聊天。首版范围如下：

- 可访问的本任务历史，尤其个人研究所、Target Radar、Folo/媒体、阅读器与最近一轮参考研究；未检索其他无关私人任务。
- 只读历史核对任务扫描 **15 个来源文件**：下列 A/R/O/U/T/G 六个文件，加 `plan/` 内 9 个方法与设计计划。第 10 个 API-key 配置说明刻意排除。
- 当前主仓库的 Dossier-first 设计、首页、恢复验证说明，以及 `research-community-seeds.yaml` 的 FAI-Seminar 定向检索。
- 没有扫描 secrets、私有备份、数据库内容、运行产物海量副本；没有把所有被监控人物、Lab 主页或每日新闻都扩充进参考库。

### Provenance

- **A**：[AutoResearch 方法论地图](autoresearch-methodology-map-2026-06-16.md)，保留了方法说明和来源表。
- **R**：[actual-research-methodology-registry](../../config/actual-research-methodology-registry.yaml)，16 组条目、34 个链接引用；其 proposed transfers 不是实现证明。
- **O**：[agent-systems-ontology](../../config/agent-systems-ontology.yaml)，8 个分支、16 条种子记录、13 个去重 URL；覆盖目标不是已验证知识。
- **U**：[WebUI Reference Pack](../architecture/webui-reference-pack.md)。
- **T**：旧工作树 `docs/superpowers/specs/2026-08-02-reader-appearance-themes-design.md`。
- **G**：旧工作树 `docs/superpowers/specs/2026-08-04-source-reading-disclosure-gallery-design.md`。
- **H / P / S / I**：早期 `plan/` 中 Execution Harness 与 Skill Factory、People Source Graph、Signal System 总方法、Report 总结图制图规范。

旧工作树和 `plan/` 位于当前 Git 仓库之外，因此这里保留相对其原根目录的出处名称，**不制造在 GitHub 上会断开的跨仓库文件链接**。关键外部来源已在本索引逐条保存；原文件未移动、删除或复制。T/G 位于本地 `getinformation-codex/.worktrees/dossier-first-rebuild/`，计划位于工作区 `plan/`。

为便于以后重查，纳入扫描的 9 份早期计划为：

- `plan/codex版本/Codex 执行路线图.md`
- `plan/codex版本/Codex 信息收集系统总方案.md`
- `plan/openclawb版本/Execution Harness 与 Skill Factory 设计方案.md`
- `plan/openclawb版本/Worktree Implementation Master Plan.md`
- `plan/openclawb版本/People Source Graph 与人物信息源设计.md`
- `plan/openclawb版本/Codex 执行计划 932c6a2238494be38a7f9afe92ddbc39.md`
- `plan/openclawb版本/Report 总结图制图规范 2b7e96fdaf204dd294fdeab526b9e0cf.md`
- `plan/openclawb版本/OpenClaw 全面修改方案 a8a454ba88ae486ab6261d2010be6ebe.md`
- `plan/openclawb版本/Signal System 总方法 338341151c548163a356cda02a8c776e.md`

### Missing Context

以下 Notion 补充页来自旧计划，未打开，也未在本次限定文件清单中找到对应本地副本：

### notion-sources-supplement

**Sources expansion choices**（旧链接标签）· 作者与日期未核 · 项目私有补充线索。
- 原始来源：[Notion](https://www.notion.so/Sources-ae03f917a45f468493ec47d06b47f0b3)。
- 核验：**待确认**；不登录或请求权限，不猜测正文，不将其当作公共论文。

### notion-digest-supplement

**Daily Digest template choices**（旧链接标签）· 作者与日期未核 · 项目补充线索。
- 原始来源：[Notion](https://www.notion.so/Daily-Digest-a9c2127acdf5455b8ddad46b1a108031)。
- 核验：**待确认**；只保留定位线索。

### notion-prompts-supplement

**Codex / Claude Code prompt Parts 1–9**（旧链接标签）· 作者与日期未核 · 项目补充线索。
- 原始来源：[Notion](https://www.notion.so/Codex-Claude-Code-Prompt-Part-1-9-8a85e7aef19b4514baf50f1e416046eb)。
- 核验：**待确认**；不将不可见提示词当作已核查实现。

### unresolved-report

**“AI as a scientific…” 报告线索** · 作者、完整题名与日期未确定 · 历史口述。
- 原始来源：此前对阅读器第一条事件的讨论未给出唯一原始链接；本轮未扫描旧报告数据库补全。
- 核验：**待确认**。不把它擅自匹配成 Google co-scientist、AI Scientist 或其他同类标题。

### Limits and Corrections

LLM Wiki gist 的重新读取失败、RSSHub 文档受阻、X 旧嵌入链接重定向、Nature 样本正文受限，均不视为原始内容核验成功。时间戳、标题或 HTTP 成功本身都不是“已读全文”。

上轮关于长期研究的概括保留，但把“有代码”“作者展示过”“论文报告提升”“已在我们系统验证”分开。关于自进化，不再把 Reflexion 和 Self-Refine 合成一个没有区别的流程；Science One / ScientistOne、LLM Wiki 的不同作品、PaperQA 库与商业服务也分别标清。

旧的 OpenClaw 主运行时建议、旧模型启用状态、VPS 计费假设和历史 UI 验收结论不在本轮重新授权。科学实验相关方法继续收录，但不因此恢复实验链或定时器。

新增资料只更新相应记录和专题；撤回某项建议时保留简短理由。未核验的日期宁可明确待核，也不从聊天日期、抓取日期或论文编号推算一个精确发布日期。
