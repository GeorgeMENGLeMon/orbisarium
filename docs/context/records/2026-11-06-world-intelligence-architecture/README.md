# Orbisarium 架构讨论完整复原记录

**记录日期：2026-11-06（Asia/Shanghai）。**<br>
**类型：用户提供的 Chat 回答及视觉附件存档／架构提案；不是当前产品能力或新架构批准。**

[回到总交接](../../getinformation-chat-handoff.md#architecture-chat-record) · [当前实现与限制](../../current-progress.md#current-state) · [逐字原始导出](source.txt) · [复原与附件清单](restoration.json)

## 记录范围与阅读说明

- 本记录完整承接用户本次提供的 893 行／50,332 字节文字导出，包含十四节、全部原表格、代码树、公式、链接和最终架构建议。不概括替代正文，不补造未提供的用户提问、其他回答、说话人或消息时间。
- 本次另提供 9 张 PNG，按 SHA-256 确认是 5 张不同原图与 4 张重复附件；全部逻辑附件都有清单映射，重复不等于遗漏。图像原字节、尺寸和裁切均保留，未重画或压缩。
- 原始截图是视觉保真依据；可编辑 Markdown 是内容复原。没有截图或图源的卡片只按原文结构转为表格，不能声称复原了未知的交互、字体文件或原始空间布局。
- 导出中一处 Mermaid 变成了 CSS／拼接标签：以用户提供的完整 PNG 恢复显示，另附按原图核对的可编辑 Mermaid，明确区分原图与重建源码。两处公式标记和一处被压成一行的概念接口仅作排版修复，逐字原件不变。
- 下方“我建议”“当前”“下一轮”“新增”、框架能力、PR 状态与路线均属于所提供回答的语境。本轮不重新认证其外部说法，不执行其中的建目录、模型调用、云端、调度、迁移或合并建议。当前行为仍由现行代码、批准契约、权限与用户决定约束。
- 原稿中的外部图片代理链接、来源 favicon 和引用标签原样保留；它们不是本地已保存的原图或已验证的当前引用。没有额外下载远程素材，也不承诺这些外链永久可用。

## 本次提供的视觉附件

| 附件编号 | 对应原图 | 原始尺寸 | 复原位置 |
| --- | --- | --- | --- |
| 1、8 | [Kernel 五项职责卡片](assets/kernel-responsibilities.png) | 1588 × 1004 | 第六节 |
| 2、7 | [Specialist／Micro Agent 表格](assets/specialist-and-micro-agent.png) | 1588 × 1004 | 第四节 |
| 3、6 | [目标代码组织卡片](assets/target-code-organization.png) | 1588 × 1142 | 第三节；截图底部未完全展开，全文代码树保留 |
| 4、5 | [八个模块表格](assets/eight-modules.png) | 1588 × 1142 | 第三节 |
| 9 | [核心数据关系完整原图](assets/core-data-relations.png) | 1744 × 1592 | 第七节 |

## 原回答目录

- [一、从当前项目出发：已经有哪些基础？](#source-section-01)
- [二、总体架构：App 和 Agent 是两个参与者，Kernel 才是共同核心](#source-section-02)
- [三、8 个主要模块，以及每个模块应承担什么](#source-section-03)
- [四、Agent 到底应该怎样编排？](#source-section-04)
- [五、我们需要什么 Tools？Web Search 能不能替代传统爬虫？](#source-section-05)
- [六、Cognitive Kernel 应该具体负责什么？](#source-section-06)
- [七、Database：不是只需要一个知识图谱](#source-section-07)
- [八、Harness 怎么设计，才能让 Agent 真正长期运行？](#source-section-08)
- [九、云端主动运行：Agent 不必一直醒着](#source-section-09)
- [十、一个真实场景：系统如何从新信息走向潜在机会？](#source-section-10)
- [十一、现代软件工程上还需要三个重要约束](#source-section-11)
- [十二、真正衡量 Orbisarium 是否进步的 Evals](#source-section-12)
- [十三、从今天的进度到长期架构，我建议按这六个里程碑实施](#source-section-13)
- [十四、我认为最值得长期研究的两个核心技术问题](#source-section-14)
- [最终架构建议](#source-conclusion)

---

<!-- preserved-source-body:start -->

# Orbisarium：从现有软件走向独立 World Intelligence System 的完整架构

我建议把 Orbisarium 设计成一个 Agent-native、Local-first、Cloud-capable 的持续认知系统。

它既不是传统资讯软件加一个 AI Chatbot，也不是一群 Agent 自动生成报告。它应该有自己的世界状态、研究记忆、调查策略和验证机制，能够在无人提问时持续观察变化，在值得调查时主动行动，并将发现转化为用户能够理解、追踪和进一步探索的知识。

我先给出一个关键的架构判断：

不建议一开始采用“主 Agent → 多个 Agent 编排器 → 大量 Micro Agents”的三级智能组织。

我更推荐：

一个由软件掌控的确定性执行系统 + 一个负责研究决策的主 Agent + 按需调用的专业 Agent/工具。

以后如果复杂度确实提高，再增加分层编排，而不是预先把所有工作都变成 Agent。

<a id="source-section-01"></a>

## 一、从当前项目出发：已经有哪些基础？

我重新核对了最新的 [PR #10 — Real Public Collection and Reading MVP](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/10?utm_source=chatgpt.com)，这是目前很重要的实际代码进展。

| 能力                        | 当前实际情况                                | 下一步            |
| ------------------------- | ------------------------------------- | -------------- |
| 本地 Workbench              | 可安装运行，React + FastAPI                 | 稳定长期使用         |
| 来源采集                      | 12 个公开来源预设，有限真实测试                     | 可靠增量监控和更多来源    |
| Library / Reader          | 真实文章、正文状态、批注和阅读恢复                     | 增强长文、PDF、浏览器体验 |
| 研究数据                      | SQLite、DocumentVersion、Evidence 等已有实现 | 统一持久研究状态       |
| Codex Research Agent      | 旧试点已有真实多轮调查                           | 与最新阅读版本接通      |
| ResearchQuestion / Thread | 领域模型、查询和提案机制已有                        | 真正形成持续研究闭环     |
| Opportunity Discovery     | 有方法与需求设计                              | 形成可运行的发现机制     |
| 动态知识星图                    | 已有关系读取基础                              | 交互式多主题可视化      |
| Cloud Agent               | 尚未实现                                  | 持久任务和云端唤醒      |
| 独立 Cognitive Kernel       | 已有部分应用层基础                             | 明确内核接口与决策职责    |

PR #10 报告中，开发环境有 166 条去重信息、10 篇完整正文；干净安装首次因网络问题只有 4 篇全文，之后通过有界刷新增加到 8 篇。它没有声称所有来源都已经稳定，也没有启用新的 Agent 调查或定时监控。

因此我们当前的位置不是“从零开始做 Agent”，而是：

已经具备真实的信息获取和研究数据基础，现在需要把它们连接成能够自主工作的系统。

<a id="source-section-02"></a>

## 二、总体架构：App 和 Agent 是两个参与者，Kernel 才是共同核心

我建议将整个产品划分成 8 个逻辑模块，但初期仍然保持一个主要代码仓库和尽量少的部署服务。

> **结构化复原：**此处未提供原始卡片截图；下表完整保留导出条目，不臆造卡片的原始空间布局或连线。

| 原始卡片标题 | 原始卡片内容 |
| --- | --- |
| App / Experience | 阅读 · 星图 · 交互 · 审核 |
| Agent / Agency | 主动调查 · 推演 · 工具使用 |
| Orbisarium Cognitive Kernel | 世界研究状态 · Inquiry Policy · 证据/修订 · Memory · 任务与权限 · 反馈 |
| Observation | 网页、论文、社媒、数据库 |
| Tools & Compute | 搜索、浏览器、代码、数学分析 |
| Persistence | 关系数据、原文对象、检索索引 |
| Execution Infrastructure | 队列、调度、云端 Worker、日志 |

这里有一个软件工程上的重要原则：

App 不应该有一套研究逻辑，Agent 再实现另一套。

它们应该通过同一个 `ResearchApplication` 和业务接口操作相同的对象。

例如用户在 App 里保存某个 ResearchQuestion，Agent 可以在授权范围内读取、调查并提出修订；用户看到的内容与 Agent 使用的内容来自同一个持久化研究系统，而不是靠两段聊天上下文勉强同步。

<a id="source-section-03"></a>

## 三、8 个主要模块，以及每个模块应承担什么

![八个主要模块的原始截图，附件 4 与 5 为相同图像](assets/eight-modules.png)

> 原始视觉快照：附件 4／5，保持原字节与尺寸；下方保留完整可复制表格。截图下缘以外的正文仍按文字附件完整收录。

这里的模块是 Bounded Context（业务职责边界），不是要求建立八个微服务。

| 一级模块                         | 二级模块                                                            | 关键微能力                     | 现状     |
| ---------------------------- | --------------------------------------------------------------- | ------------------------- | ------ |
| M1 · Observation 世界观察        | Source Registry、Collector、Search Discovery、Browser Intake       | 来源发现、版本检测、去重、正文质量、失败重试、权限 | 已有基础   |
| M2 · Research State 研究状态     | Entity、Event、Evidence、ResearchThread、Hypothesis                 | 身份、时间事实、证据关系、问题版本、纠错历史    | 已有部分   |
| M3 · Inquiry Engine 主动调查     | Trigger、Priority、Planner、Investigator、Critic                    | 选择问题、制定计划、竞争解释、反证、停止      | 部分待建   |
| M4 · Opportunity Engine 机会探索 | Signal Mining、Cross-domain Bridge、Foresight、Validation Plan     | 新能力与需求匹配、机会假说、未来分支、验证建议   | 主要待建   |
| M5 · Memory & Learning 记忆与进化 | User Memory、Research Memory、Context Builder、Feedback、Evals      | 上下文选择、历史修正、策略对比、预测校准      | 基础已有   |
| M6 · Tools & Execution 工具和执行 | Tool Registry、Search、Browser、Code、Data、Sandbox                  | 受控查证、计算、回放、实验、工具权限        | 已有部分   |
| M7 · Experience 产品交互         | Timeline、Reader、Investigation、Galaxy、Brief、Notifications        | 阅读、图文解释、互动星图、研究进度、主动提醒    | 阅读基础已有 |
| M8 · Platform 运行平台           | API、Database、Object Store、Workflow、Scheduler、Auth、Observability | 持久运行、云端唤醒、任务恢复、同步、审计      | 本地已有基础 |

其中 M2、M3 和 M5 的核心业务规则共同构成 Cognitive Kernel；其他模块通过它协作。

我会特别避免两个常见错误。

一是把 Kernel 做成一个什么都负责的 `CoreAgent` 类，最后来源、模型、数据库、浏览器都耦合在里面。

二是把所有任务拆成微服务甚至 Micro Agents，使每一个简单操作都要消耗一次模型推理。

更合理的做法是：业务状态统一、能力接口清楚、执行策略可替换、部署结构逐步拆分。

### 这八个模块在代码里如何落地？

![目标代码组织的原始截图，附件 3 与 6 为相同图像](assets/target-code-organization.png)

> 原始视觉快照：附件 3／6。截图中的代码卡片底部未完全展开，下方代码树依据文字附件完整保留，不猜补截图未显示的内容。

我建议沿用现有 `getinfo` 包，并在有真实需求时增加少量清晰的业务包，而不是重新命名所有目录。

```
src/getinfo/
│
├── workbench/          现有 App 与本地操作
├── collectors/         现有采集适配器
├── sources/            来源、身份与覆盖
├── source_documents/   原文、版本、片段
├── application/        共用业务操作
├── research_slice/     现有研究领域与读取
├── discovery/          现有 Codex Agent 运行适配
├── ai_tools/           工具与权限
│
├── inquiry/            新增：问题选择与调查策略
│   ├── triggers.py
│   ├── prioritization.py
│   ├── plans.py
│   └── review.py
│
├── opportunities/      新增：潜在机会与分支探索
│   ├── candidates.py
│   ├── bridges.py
│   └── evaluation.py
│
├── memory/             将来：上下文选择和反馈
├── workflows/          将来：持久任务编排
└── ...
```

这只是目标代码组织建议，不是要 Work 立即创建所有空目录。

例如 `inquiry` 的优先级选择，可以先只有一个小模块；`opportunities` 最初甚至可以只是现有 ResearchQuestion/Analysis 服务上的新业务方法。

关键是不要再复制一套 `ResearchApplication` 或另建第三种 Hypothesis 数据库。

<a id="source-section-04"></a>

## 四、Agent 到底应该怎样编排？

这是你的核心问题之一。

首先区分两个词：

Orchestrator 是编排器的通用名称，指负责协调任务、工具或 Agent 的组件。

Orchestra 也确实是一个开源 Agent 框架的名称，其 `Conduct` 机制允许 Agent 动态委派任务。

[image](https://www.google.com/s2/favicons?domain=https://docs.orchestra.org\&sz=32)

Orchestra+1



但 Orbisarium 不必为了采用“编排”思想而依赖某个叫 Orchestra 的框架。

现代 OpenAI Agents SDK 主要支持两种常见协作模式：Manager 调用 Specialist Agents as Tools，或者 Handoffs 将控制权交给 Specialist。对你这种希望统一研究结果、证据与用户体验的系统，我更推荐前者为主。

[image](https://www.google.com/s2/favicons?domain=https://developers.openai.com\&sz=32)

OpenAI API+1



### 我推荐的编排结构

> **结构化复原：**以下保留原卡片的标题、角色与启用说明；没有原始截图的部分不声称像素级复原。

| 原始卡片标题 | 原始卡片内容 |
| --- | --- |
| Durable Workflow Controller | 由代码实现：任务调度、恢复、重试、预算、审批 |
| Lead Inquiry Agent | 由 LLM 驱动：理解目标、决定调查路线、选择下一步、综合判断 |
| Source Investigator | 按需启用 |
| Mechanism Analyst | 按需启用 |
| Opportunity Explorer | 按需启用 |
| Skeptical Reviewer | 按需启用 |
| Shared Tools + Research State | 所有调查共享受控工具与同一研究数据，不共享无限上下文 |

### 为什么要有两个不同的 Orchestrator？

实际上，我更喜欢区分：

Execution Orchestrator（执行编排器）：普通软件代码，负责哪项任务什么时候执行、失败后如何恢复、预算是否用完、是否需要用户批准。

Cognitive Orchestrator（认知编排器）：Lead Inquiry Agent，负责研究什么、下一步查什么、哪些假说值得继续、什么时候证据已足够。

两个职责完全不同。

例如 Agent 可以决定需要比较 NVIDIA 财报和市场异常收益；但它不能自行修改金融数据 API 的权限、创建无限数量任务或绕过执行预算。

### Specialist Agent 和 Micro Agent 应该怎样区分？

![Specialist Agent 与 Micro Agent 区分的原始截图，附件 2 与 7 为相同图像](assets/specialist-and-micro-agent.png)

> 原始视觉快照：附件 2／7；下方表格和说明为可编辑文字，不以截图取代正文。

| 工作                    | 推荐方式                | 原因            |
| --------------------- | ------------------- | ------------- |
| 读取 RSS、HTTP 请求、SHA 去重 | Python 函数/Worker    | 确定性的操作，不需要 AI |
| 识别文中主要论点              | LLM 工具任务            | 需要语义理解        |
| 核对某篇论文的实验细节           | Source Investigator | 需要持续使用多个来源工具  |
| 比较三种市场解释              | Mechanism Analyst   | 需要独立的分析目标     |
| 查找反例和研究先例             | Skeptical Reviewer  | 适合独立判断与审查     |
| 生成关系图的数据结构            | 代码 + 经验证的关系记录       | 不应让模型凭空画关系    |
| 判断要不要再查一篇论文           | Lead Inquiry Agent  | 属于调查策略        |
| 定时唤醒某研究任务             | Workflow Scheduler  | 不需要 LLM 持续醒着  |

不要把 Micro Agent 理解为一切都要由更小的 LLM 负责。 很多所谓的 Micro Agent，其实应该只是有明确输入输出的 Tool 或 Task。

当某个任务确实需要独立的模型上下文、专业工具、不同权限或独立评价时，再升级为 Specialist Agent。

这样我们将来可以拥有很多能力，而不需要长期维护几十个常驻 Agent。

<a id="source-section-05"></a>

## 五、我们需要什么 Tools？Web Search 能不能替代传统爬虫？

我的答案是：可以替代一部分“发现网页”的工作，但不应该替代可靠的数据采集与保存机制。

这是 Orbisarium 需要采用混合系统的原因。

### 一套分层的信息获取系统

| 层级                         | 方式                          | 适合什么              |
| -------------------------- | --------------------------- | ----------------- |
| L1 · Structured Sources    | RSS、Atom、官方 API、Webhook、数据库 | 稳定、低成本、可重复监控      |
| L2 · Search Discovery      | Web Search、论文搜索、代码搜索        | 发现未知来源、跨领域探索      |
| L3 · Content Acquisition   | HTTP Fetch、HTML/PDF 解析、文件下载 | 获取准确原件、保存版本与证据    |
| L4 · Browser Investigation | 浏览器渲染、页面交互、授权登录             | 动态网页、需要交互的公开或私人页面 |
| L5 · Analytical Data       | 金融时序、财报、政策、学术数据库            | 可计算、可比较的数据分析      |

它们应该由同一个 Source/Tool Gateway 管理，但可以使用不同实现。

举例来说，OpenAI 的 Responses API 已支持内置 `web_search`，不仅能搜索，还能在受支持模型中打开页面、查找页面内容，并返回引用信息。

[image](https://www.google.com/s2/favicons?domain=https://developers.openai.com\&sz=32)

OpenAI API



这对自主发现非常有价值。

但搜索结果不等于 Orbisarium 已经拥有一份完整、可重复验证的文档。

我建议采用这样的流程：

```
Agent 产生调查目标
         │
         ▼
Search Provider 找到候选来源
         │
         ▼
Source Resolution
确定原始 URL、来源身份、日期与权限
         │
         ▼
Capture / Extract
实际获取可保存的内容
         │
         ▼
Quality & Provenance
检查完整性、Hash、版本与证据范围
         │
         ▼
DocumentVersion / Library
         │
         ▼
Agent 阅读准确版本并展开调查
```

如果 Web Search 能找到来源，但我们的采集器无法获得完整正文，可以把它保存为有引用的 Discovery Candidate，标记 `metadata_only`、`excerpt_only` 或 `blocked`，继续通过原始网页、授权浏览器或其他合法来源核查。

不要把搜索摘要伪装成完整原文。

这正好可以沿用 PR #10 中已经建立的 `Source Health` 与 `Reader Quality` 分离机制。

### 我建议建立的第一批 Agent Tools

| Tool                      | 具体职责                                           |
| ------------------------- | ---------------------------------------------- |
| `search_web`              | 网络发现，限定时间、域名、预算                                |
| `search_papers`           | arXiv、OpenAlex、Crossref、Semantic Scholar 等论文发现 |
| `search_code`             | GitHub 项目、源码、提交、Issue、Release                  |
| `fetch_source`            | 获取允许访问的原始内容                                    |
| `read_document_version`   | 读取已经保存的准确版本                                    |
| `search_research_state`   | 查找现有研究问题、对象、历史判断                               |
| `get_entity_context`      | 人物、Lab、公司、作品与关系                                |
| `compare_versions`        | 比较文章、源码、数据的版本变化                                |
| `inspect_evidence`        | 阅读证据、准确引用、支持和反对关系                              |
| `query_structured_data`   | 对已授权的数据集执行受控查询                                 |
| `run_analysis`            | 在 Sandbox 执行代码、统计、图表分析                         |
| `propose_hypothesis`      | 保存一个待审查假说及验证条件                                 |
| `propose_opportunity`     | 生成可追踪的机会候选                                     |
| `request_reconsideration` | 提议重新检查受到新证据影响的旧判断                              |
| `render_research_view`    | 将经过验证的对象与结果交给可视化系统                             |

这是目标 Tool Catalog，不是当前已有的真实 API 列表。当前 `ResearchTools` 和 `discovery` 已有相应的部分能力，新的工具必须优先复用现有服务。

尤其要注意：`propose_*` 和 `request_*` 是提出候选，而不是允许模型直接批准事实、修改正式研究目标或发起无限执行。

### 金融、政策和社会数据如何接入？

我不建议把所有数据都通过浏览器抓取。

例如，美国 SEC 官方 EDGAR API 已提供公司披露记录和 XBRL 财务数据，可以直接获取 10-K、10-Q 等财报的结构化资料。它比让 Agent 截图阅读财报数字更适合量化分析。

[image](https://www.google.com/s2/favicons?domain=https://www.sec.gov\&sz=32)

EDGAR Application Programming Interfaces (APIs)



宏观经济数据可以通过 FRED 等官方或授权数据来源取得。股票价格、交易量、公司行为、期权等则应使用许可明确、具有时间戳和复权口径的数据服务。

Reddit、X 等需要遵守平台 API、数据使用和隐私限制，不能将第三方搜索发现视为获得了无限采集授权；Reddit 的 API 条款就是一个需要单独纳入 Source Policy 的例子。

[image](https://www.google.com/s2/favicons?domain=https://redditinc.com\&sz=32)

redditinc.com



由此形成一个重要原则：

结构化问题优先使用结构化数据；语义问题交给模型；无法直接访问的网页使用有权限的 Browser；重复性采集交给确定性 Worker。

<a id="source-section-06"></a>

## 六、Cognitive Kernel 应该具体负责什么？

![Cognitive Kernel 五项职责的原始卡片截图，附件 1 与 8 为相同图像](assets/kernel-responsibilities.png)

> 原始视觉快照：附件 1／8；图标、分隔线、深色配色和排版保留在原图中。下方五项职责及后续 Inquiry Policy 论述均完整保留。

我认为内核应当有五项稳定的业务职责。

1\. Research State Manager

维护对象、证据、假说、问题、机会、版本与修订。它是持久状态的权威入口，不让前端和 Agent 自行操作数据库真相。

2\. Inquiry Policy

决定哪些变化值得调查、下一步需要什么证据、如何分配探索预算、何时停止和重启。

3\. Evidence & Belief Revision

管理解释与证据的依赖关系；新资料出现时找出可能过时的旧判断，生成复查候选。

4\. Authorization & Execution Contracts

控制调用什么工具、访问哪些资料、能否执行计算、外发数据和改变正式状态。

5\. Feedback & Evaluation

保留用户评价、错误、放弃原因、预测结果、成本和调查收益，用于改进研究策略。

### Inquiry Policy 是最值得研究的智能模块

我甚至认为，长期来看它可能比“多 Agent 如何协作”更具有独立价值。

例如今天收到 500 条新动态，Orbisarium 不应该为每条调用 Astra 进行深入研究。

它可以先使用低成本、确定性筛选和轻量模型，得到 20 个值得进一步考虑的候选；再围绕其中几个展开调查。

选择标准可以包括：

$$
U(a) \approx \mathbb E[\text{决策或认知改进}\mid a] -\lambda\,\operatorname{Cost}(a) -\mu\,\operatorname{Risk}(a)
$$

其中 $a$ 是下一项调查行动。

这个公式是设计目标，不是我们目前可以准确计算的真实效用函数。

实践中可以先用可解释的优先级、任务约束和历史反馈近似。只有累积足够的真实评价数据后，再考虑训练调度模型或使用更严格的 Value of Information 估计。

一个优秀的 Lead Agent 应该能比较：

- 再搜索十篇讨论文章；
- 查看原始实验日志；
- 查一个缺失的基线结果；
- 对同一问题做一次简单数值验证。

然后选择最有可能改变关键判断的一项。

主动性不等于行动数量多，而是能够选择高价值的下一步。

<a id="source-section-07"></a>

## 七、Database：不是只需要一个知识图谱

我建议至少区分四种数据：

世界来源数据、认知状态、执行状态、个人记忆。

它们可以存储在同一关系数据库中，但逻辑上不能混为一谈。

### 核心数据关系

![核心数据关系原图：保留用户提供的完整 PNG，不以新布局替换](assets/core-data-relations.png)

> **复原说明：**这是本次附件 9 的原始图像。文字导出在此处混入了 Mermaid 的 CSS 和拼接标签，原始文字仍逐字保存在 [source.txt](source.txt)。图中有 14 个节点、17 条有向连线；它是原稿的逻辑关联示意，不是已批准的事实晋级或物理数据库设计。

<details>
<summary>可编辑 Mermaid 复原（节点与连线依原图；不宣称取得原始 Mermaid 源码或相同自动布局）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif","fontSize":"14px","primaryColor":"#181818","primaryTextColor":"#e8e8e8","primaryBorderColor":"#333333","lineColor":"#888888","background":"#181818"}}}%%
flowchart TD
    S("Source") --> DV("DocumentVersion")
    DV --> E("Evidence")
    DV --> O("Observation")
    O --> ES("Event / Signal")
    E --> C("Claim / Interpretation")
    C --> H("Hypothesis Revision")
    H --> RQ("ResearchQuestion")
    RQ --> RT("ResearchThread")
    H --> OC("Opportunity Candidate")
    OC --> NA("NextAction / Validation")
    NA --> IR("InvestigationRun")
    IR --> E
    ENTITY("Entity / Work / Concept") --> H
    ENTITY --> RQ
    ENTITY --> ES
    F("Feedback / Evaluation") --> H
    F --> IR
```

同一份可编辑代码：[core-data-relations.mmd](core-data-relations.mmd)。原始 PNG 是视觉保真依据；不同 Markdown／Mermaid 渲染器可能产生不同排布。

</details>

图中的连线是逻辑关联，不表示它们全都必须成为新的物理表，更不表示一条 Observation 会自动晋升为事实。

### 建议的数据模型

| 数据域   | 关键对象                                                           | 设计重点              |
| ----- | -------------------------------------------------------------- | ----------------- |
| 来源与原文 | `Source`, `SourceDocument`, `DocumentVersion`, `PassageAnchor` | 原件、版本、Hash、权限、可读性 |
| 世界状态  | `Entity`, `Event`, `Assertion`, `Relation`                     | 身份、事实时间、观察时间、状态   |
| 研究认知  | `EvidenceUse`, `Interpretation`, `HypothesisRevision`          | 支持、反对、范围、修订理由     |
| 长期研究  | `ResearchQuestion`, `ResearchThread`, `Investigation`          | 目标、进度、障碍、下一步      |
| 机会发现  | `OpportunityCandidate`, `Prerequisite`, `Trigger`              | 潜力、依赖条件、复查与验证     |
| 执行    | `Task`, `Run`, `ToolCall`, `Approval`, `Checkpoint`            | 状态、重试、费用、权限       |
| 反馈与预测 | `Feedback`, `Forecast`, `Outcome`                              | 多维评价、预测结算、校准      |
| 个人记忆  | `Preference`, `Goal`, `MemoryRevision`                         | 来源、有效范围、用户确认、撤销   |

其中许多数据语义已经可以由当前 `ResearchApplication`、Dossier、Journal 和 SourceDocumentRepository 承载。

第一次实现不要照表创建二三十张新表。 先做现有结构的映射和缺口检查，优先增加能够完成一条真实认知闭环的最小字段与读写接口。

### Knowledge Galaxy 怎样基于数据库实现？

我不建议立刻换成 Neo4j 或大型图数据库。

第一版可以这样设计：

- SQLite 保存稳定对象、关系、证据、研究问题。
- 一个研究主题可以关联多个人物、论文、项目和假说。
- 同一个对象可以属于多个主题，使用多对多关系，不复制身份。
- 查询得到一个有界 `Neighborhood`。
- 前端把这个结果渲染成星系式多中心视图。
- 点击节点和边，打开原始来源、证据、研究问题和修订历史。

当前领域模型已经具备 `TrackedEntity` 与 `ResearchQuestion/Thread` 两条主轴。它们非常适合作为 Knowledge Galaxy 的起点。

本地阶段优先考虑 SQLite + FTS5 + 现有对象存储。向云端扩展时，再评估 PostgreSQL + pgvector + S3/R2 对象存储。

向量检索可以帮助寻找候选联系，但不能把向量相似度自动变成真实关系或因果证据。

<a id="source-section-08"></a>

## 八、Harness 怎么设计，才能让 Agent 真正长期运行？

这里首先要分清两个不同层次。

Agent Harness 负责模型调用、工具循环、会话、上下文、子任务和输出。

Durable Workflow Runtime 负责一个任务在进程中断、服务器重启、模型失败或等待用户审批后，仍能够正确继续。

一个成熟系统通常需要同时考虑这两者。

### 我建议的 Harness 结构

```
Orbisarium Agent Runtime
│
├── 1. Agent Definition
│     模型、角色、指令、工具和输出契约
│
├── 2. Context Builder
│     当前目标、旧判断、相关证据、有效记忆
│
├── 3. Planner & Tool Loop
│     规划、调用工具、读取结果、调整计划
│
├── 4. Specialist Dispatch
│     按需委派，不固定启动多个 Agent
│
├── 5. State Checkpoint
│     保存任务进度、引用、预算、停止位置
│
├── 6. Safety & Approval
│     沙箱、权限、工具 allowlist、用户审批
│
├── 7. Observability
│     Trace、ToolCall、失败类型、成本与延迟
│
└── 8. Evaluation
      来源正确性、反证质量、研究价值、成本
```

目前 PR #3 的 `discovery/` 已经实现其中相当一部分：Codex 执行适配、MCP 工具、独立运行审计、预算与受控 Continue。

所以现在最好的方案不是立即开发第二套完整 Harness。

而是定义一个可替换的 `InvestigatorRuntime` 边界：

```python
class InvestigatorRuntime(Protocol):
    def start(self, task, context, policy): ...
    def resume(self, checkpoint, context, policy): ...
    def cancel(self, run_id): ...
    def events(self, run_id): ...
```

这是概念接口示例，具体数据类型需要与现有代码统一。

然后接入不同执行器：

| Runtime             | 优点                                 | 建议           |
| ------------------- | ---------------------------------- | ------------ |
| 当前 Codex SDK        | 已经在项目中真实验证工具调用和 Continue           | 近期主用         |
| OpenAI Agents SDK   | 应用自己控制 Agent、工具、存储、审批与运行环境         | 未来第二执行器      |
| OpenAI Agents API   | OpenAI 托管 Codex Harness，可管理长期任务与会话 | 云端候选         |
| Responses API 自定义循环 | 自由度高                               | 只有需要特殊控制时再考虑 |

OpenAI 当前官方文档对这三条 API 路线也有明确区分：Agents API 提供托管 Harness，Agents SDK 在应用内运行，而 Responses API 适合更底层的集成。

[image](https://www.google.com/s2/favicons?domain=https://developers.openai.com\&sz=32)

OpenAI API+1



如果未来使用托管 Agents API，还要单独评估其数据驻留、会话保存与隐私条件，不能默认与本地 Codex 登录或数据政策完全一致。

[image](https://www.google.com/s2/favicons?domain=https://developers.openai.com\&sz=32)

OpenAI API



### 这里还有一个你此前已经遇到过的真实问题：Context Engineering

我们不能依赖原生聊天线程永远记得所有研究历史。

一次新调查应由 Context Builder 从 Orbisarium 自己的持久数据中构造上下文：

```
Investigation Context
│
├── 当前问题 / 研究目标
├── 上次真实进展
├── 目前最可信的证据及准确版本
├── 已经否定或收窄的假说
├── 尚未解决的关键不确定性
├── 可用工具及权限
├── 当前预算与停止条件
└── 相关个人记忆（仅限获准范围）
```

这里最重要的是：Context Builder 应选择相关的、仍然有效的上下文，而不是只选择语义最相似的旧文本。

以前 A-SR 的资料已经保存，却被 Planner 错误判断为只有摘要，这类问题就应该成为我们的 Context Selection 回归测试。

另外，如果未来换了模型、修改了工具 Schema 或迁移云端，原生 Thread 不一定可以直接恢复。应该依靠保存的研究状态重新构造任务，再建立明确的新会话交接，而不是绕过现有兼容性检查。

<a id="source-section-09"></a>

## 九、云端主动运行：Agent 不必一直醒着

你提到类似 Dot、云端长期运行的个人 Agent，我认为这是必然要考虑的方向。

但这里有一个容易误解的地方：

一个能够持续数月开展工作的 Agent，不一定是一个持续数月不停止的进程。

更合理的模式是：

Persistent State + Scheduled Wakeup + Event-driven Execution + Durable Recovery。

例如：

```
09:00  云端 Scheduler 唤醒观察任务
       ↓
检查来源与新增内容
       ↓
发现一个可能影响旧 ResearchQuestion 的变化
       ↓
创建 Investigation Job
       ↓
Agent 在预算内调查
       ↓
保存判断与待查项目
       ↓
等待下次事件或用户回应
       ↓
计算资源释放，研究状态仍然存在
```

下次有新证据、Webhook、用户指令或已批准的定时触发时，再恢复相应任务。

这比保持一个永不结束的 LLM 推理循环更便宜、更可控，也更容易审计。

### 有哪些现实技术路线？

[Cloudflare & Queue-it | Safeguarding Website Performance](https://images.openai.com/static-rsc-4/A7y3R0N_SMaomLJnMjxXwZN5wXLM0zzLfS0-hD5lL_z-t0Mxf2YVaKx47fI_KFLYf3Ikbvgj7xuk752Drtkn59G0aGvb8kzpqLnUIxk50D_0wiDHKqboCvvhDVrBiAnYaw8A3kz0RBAXRInT2VO9tO04p4cEkOMiiOJlnaL83EQ?purpose=inline)

Cloudflare Agents + Workflows

提供持久状态、WebSocket、调度、任务唤醒与恢复。对于轻量云端 Agent 和事件驱动系统是值得研究的候选。Cloudflare 官方特别说明，长期 Agent 是能够持续唤醒和恢复的持久实体，而非永不停止的进程。

[image](https://www.google.com/s2/favicons?domain=https://developers.cloudflare.com\&sz=32)

Cloudflare Agents docs+2



[Brand | Temporal](https://images.openai.com/static-rsc-4/Fqt2Irxq-kWE1k-v9FydEy3AbVdqQhRwCtIuYAlxlowBdpWAQ9ce2Z6HJE06Su6vgcK-xI7inbL9irURsjm-1mCuUoChvnHB51DIG3eIzvh-7SRlWaGQd0TRKoih9uLQJMPwwwb6phOY0sb_RAxO-dXHyLvXy0rxOSyhfmV8Gl4?purpose=inline)

Temporal + Python Worker

更适合复杂、长时间、需要可靠重试与中断恢复的任务。可以保留既有 Python 服务，但增加运行和运维复杂度。

[image](https://www.google.com/s2/favicons?domain=https://docs.temporal.io\&sz=32)

Temporal Documentation



[Demystifying Agentic AI: Why LangGraph Outshines LangChain for Complex AI Workflows](https://images.openai.com/static-rsc-4/UPZLuqWIm8bqWpfJTgafB-uoJEZ1ebyX_Fr3cLr6v-R-Y3AWqpdPW-7iXUBn6hdXzev2nnRi0BTZDC21D6_N3yt6NH5WR9CIrhWYmRO88oX5LpZ3Q8smNIS69N5iJaFvCRwOHHDKC5_R9F3Xim6WK0Psnd3J2TXHU6QBK7S-5pM?purpose=inline)

LangGraph

适合有状态调查流程、检查点、人工介入和恢复。它区分短期线程 Checkpoint 与跨线程长期存储，这与 Orbisarium 的记忆边界比较契合。

[image](https://www.google.com/s2/favicons?domain=https://docs.langchain.com\&sz=32)

Docs by LangChain



注意，LangGraph 主要解决 Agent 工作流与状态编排，不等于自动提供整个平台的云端定时调度、身份认证和数据同步。

### 我建议现在的部署路线

> **结构化复原：**没有提供本组卡片的原始截图；以下不新增同步方向或部署连线。

| 原始卡片标题 | 原始卡片内容 |
| --- | --- |
| Web App / Desktop App | Timeline · Reader · Research Galaxy · Agent Activity |
| Orbisarium API + Cognitive Kernel | 共享业务状态、权限、研究工具、事件和数据操作 |
| Local Runtime | 本地数据库、私有浏览器、开发和深度阅读 |
| Cloud Runtime | 持久调度、公共来源监测、获准的后台研究 |

短期内推荐 Local-first + Cloud Observation 的渐进式混合架构。

但它有一个必须解决的现实问题：

如果云端 Agent 需要访问的研究状态只存在于你已经关机的 Mac 中，它就无法完成调查。因此必须明确哪些数据在云端持久保存、哪些通过安全同步共享、哪些只能在本地授权后访问。

我不建议马上双向复制整个 SQLite。

更合理的是先定义持久对象的同步接口、版本、权限、冲突处理和对象存储策略，再逐步迁移公开来源与授权的研究状态。

Sites 可以成为产品 Web 入口，但Site 托管、Agent 执行和持久研究数据库仍是独立的架构决策，不应该因为选择一个部署平台就重写 Kernel。

<a id="source-section-10"></a>

## 十、一个真实场景：系统如何从新信息走向潜在机会？

为了让架构不只是框图，我们假设 Orbisarium 观察到一条真实论文更新，内容涉及低成本推理。

一次认知闭环的执行流程 · 示意

1. Observation Worker

   发现一项新的推理优化方法，获取原文与准确版本，区分论文陈述、实验结果和自己的分析。
2. Kernel · Trigger Assessment

   将新方法与已有 KV Cache、Edge RAG、Agent Serving 等研究问题进行关联，发现它可能改变某个既有系统瓶颈。
3. Inquiry Policy

   判断值得深入调查，选择先核查论文实验、源码与已有 Baseline，而不是立即生成结论。
4. Lead Agent + Specialists

   Source Investigator 检查实验依据；Mechanism Analyst 分析优化机制；Opportunity Explorer 寻找可迁移的场景；Reviewer 寻找反例。
5. Research State Manager

   保存一个有具体前提、来源、反证与下一步行动的 Opportunity Candidate，不自动宣称科研创新已被证明。
6. App · Discovery View

   主动展示：某项新优化可能使一个过去不经济的部署场景变得值得重新评估。用户可以展开证据、机制图和其他解释。
7. Feedback & Reconsideration

   用户决定暂时保存；之后新论文或成本变化出现，系统重新检查这一机会的前提条件。

整个过程中，每次调查不是一篇新的孤立 Markdown。

它应该形成可追溯的对象关系，例如：

```
Research Thread: Efficient Edge Intelligence
│
├── 已有瓶颈：推理成本与延迟
├── 先前研究：KV Cache / Edge RAG
├── 新证据：某项推理优化
├── 机制假说：特定条件下可减少资源需求
├── 机会候选：重新评估过去不可行的部署方式
├── 反证：可能不适用于目标模型或硬件
└── 下一步：最小复现或成本比较
```

这样，Orbisarium 就真正拥有了“研究连续性”。

而研究过程中产生的关系可以进入 Knowledge Galaxy 的候选层，通过同一对象连接多个研究主题。

<a id="source-section-11"></a>

## 十一、现代软件工程上还需要三个重要约束

### 1. 采用清晰的 Domain Ownership

我建议保持一个 Python Backend 和现有 React App，不急着拆微服务。

采用 DDD 的思想明确：哪个模块拥有某类对象的写入规则、谁有权修改它。

同时可以适度采用 CQRS 思想：复杂的 Knowledge Galaxy、Timeline、Research Brief 使用专门的读取投影，但最终事实和审批仍经过统一 Application Service。

例如，Agent 不能为了方便直接向 `assertions` 表写入结论。它应调用 `propose_assertion`，由内核检查权限、来源、版本和审批。

### 2. 使用事件驱动，但不要无限事件链

我建议逐步引入少量明确的 Domain Events：

```
SourceVersionCaptured
CandidateChangeDetected
InvestigationRequested
HypothesisProposed
EvidenceContradictionFound
ResearchReviewRequested
OpportunityReconsiderationDue
UserFeedbackRecorded
```

事件只表达已经发生的事情或被批准的请求。

例如 `SourceVersionCaptured` 不代表论文结论正确；`HypothesisProposed` 不代表机会成立。

每个后台任务应有唯一 ID、幂等键、执行结果、重试策略和失败记录。需要可靠投递时可以采用 Transactional Outbox，而不是数据库刚写完就临时发一个容易丢失的消息。

最重要的是限制自动分支的数量与总预算。一次调查可以提出十个可能问题，但不应该自动再启动十个无界调查。

### 3. 让可视化成为 Kernel 的读取能力

Knowledge Galaxy 不应独立保存另一份“星系真相”。

应该由现有关系、研究和证据服务产生一个明确的数据视图：

```
ResearchGraphView
├── nodes
│   ├── id
│   ├── type
│   ├── title
│   └── themeMemberships
│
├── edges
│   ├── sourceId
│   ├── targetId
│   ├── relationshipType
│   ├── evidenceRefs
│   └── epistemicState
│
└── timeRange / filters / layoutHints
```

前端再决定如何将主题表现为中心星体、共享节点、卫星和跨主题桥接。

而且同一个关系数据应该可以切换为时间线、证据列表或机制图。

因为最好的可视化不是永远展示一张星图，而是根据用户想理解的问题选择正确的表达。

<a id="source-section-12"></a>

## 十二、真正衡量 Orbisarium 是否进步的 Evals

这一部分我建议从第一版 Inquiry Engine 开始就保留。

| 能力                     | 怎样验收                   |
| ---------------------- | ---------------------- |
| Observation Fidelity   | 是否正确获取原始内容、时间、来源与完整性   |
| Evidence Grounding     | 关键主张是否能准确回到支持或反对它的原始版本 |
| Inquiry Efficiency     | 是否选择了比无目的搜索更有价值的下一步    |
| Competing Explanations | 是否考虑重要的替代解释和混杂因素       |
| Opportunity Quality    | 是否提出具体、合理、值得继续的方向      |
| Research Continuity    | 能否复用旧结果，并在证据变化后正确复查    |
| Forecast Calibration   | 有明确期限的概率预测是否长期校准       |
| User Value             | 是否真正节省时间、启发新认识或改变决策    |
| Cost & Reliability     | 工具费用、失败率、恢复率、时间和重复工作   |

我特别建议建立一个小型 Orbisarium Evaluation Corpus，使用真实论文、财报、政策变化和过去发生过的研究纠错案例。

但必须区分：历史回顾用于测试取证与推理，不能证明 Agent 具有真正的未来预测能力。

未来预测应提前登记假说、期限和判定标准，再等待真实结果。

更重要的是做对照：

同一个问题，直接使用 ChatGPT Work，与使用 Orbisarium 的持久研究状态和主动调查流程，各自实际发现了什么？

如果 Orbisarium 只比 Work 多生成一些漂亮图表，却没有改善来源忠实度、研究连续性和发现价值，就需要重新审视架构。

<a id="source-section-13"></a>

## 十三、从今天的进度到长期架构，我建议按这六个里程碑实施

这里我会比较坚决地控制范围，不再让 Orbisarium 陷入“设计巨大系统、但用户还没有真正用起来”的情况。

| 里程碑                                | 主要交付                                            | 是否现在优先       |
| ---------------------------------- | ----------------------------------------------- | ------------ |
| S0 · Engineering Baseline          | 整合 PR #1–#10 的依赖和测试基线，确保主线清楚                    | 优先           |
| S1 · Unified Research Loop         | PR #10 真实阅读接通 PR #3 Agent 调查、提案与 ResearchThread | 优先           |
| S2 · Proactive Inquiry V1          | 新信号触发候选调查、优先级、停止与复查                             | 第二步          |
| S3 · Opportunity & Belief Revision | 跨领域联系、机会候选、反证与旧判断影响追踪                           | 第三步          |
| S4 · Knowledge Galaxy              | 多中心主题、共享节点、时间与证据探索                              | 并行设计，核心稳定后开发 |
| S5 · Durable Cloud Agency          | 云端任务唤醒、同步、持续观察、恢复和主动通知                          | 稳定后迁移        |

S0 很重要，因为最新 PR #10 仍叠加在之前的 Draft PR 上，而不是直接基于已经整合的 `main`。若不先治理工程基线，新功能开发会继续扩大集成风险。

### 我认为下一轮 Work 应先完成什么？

不是让它一次性实现上述八个模块。

应该给它一个明确的任务：

Orbisarium Cognitive Kernel — Vertical Slice V0.1

要求从 PR #10 选择一条真实采集到的信息，在现有 Workbench 内完成：

```
Captured Source
      ↓
Research Trigger Candidate
      ↓
Inquiry Decision
      ↓
Codex Investigation
      ↓
Evidence / Hypothesis / Opportunity Candidate
      ↓
User Review
      ↓
Persistent ResearchThread
      ↓
Reconsideration on New Evidence
```

同时记录从用户发起、系统主动触发、工具调用到最终结果之间的所有关键状态。

第一轮只需要一个 Lead Investigator；Skeptical Reviewer 可以作为一次独立的受限工具任务。

如果一个主 Agent 就能完成高质量调查，不需要为了展示 Multi-Agent 架构而额外增加三个 Specialist。

这里可以沿用现有模型运行审批，不自动开启新的定时任务或外部付费服务。

<a id="source-section-14"></a>

## 十四、我认为最值得长期研究的两个核心技术问题

最后，我想再把整套架构收束到两个可能具有真正技术深度的研究主题。

### A. Active Inquiry & Value of Information

一个长期运行的智能系统，怎样决定什么值得调查，以及调查到什么程度？

这涉及主动学习、贝叶斯决策、信息价值估计、Bandit、预算约束的规划，以及 Agent 自身的评价与控制。

它决定 Orbisarium 能否从信息采集走向有选择的自主探索。

### B. Persistent Epistemic Memory & Belief Revision

怎样让一个 Agent 在持续接收可能相互矛盾、时效不同、可靠性不同的信息时，保持有依据、可纠错且可继续的认知状态？

这涉及时间知识图谱、来源追溯、证据依赖、长期记忆、Context Engineering 和假说修订。

它决定系统是否真正积累认识，而不是只积累越来越多的文本。

我认为这两项比“做一个巨大 Multi-Agent Orchestra”更接近你真正想创造的独立能力。

<a id="source-conclusion"></a>

## 最终架构建议

我会把 Orbisarium 定位成：

产品层： 一个主动的个人世界智能工作台，让用户阅读、理解、发现并探索。

认知内核： 一个由 Research State、Inquiry Policy 和 Feedback 驱动的持续学习与修订系统。

Agent 层： 一个 Lead Inquiry Agent，按需调用专业 Agent 与工具，不预设庞大的层级组织。

执行层： 确定性 Workflow Controller 负责运行、调度、恢复、预算与权限。

数据层： 来源与版本、证据、研究状态、执行状态和个人记忆分层管理，保持同一套业务真相。

部署层： 先本地完整闭环，再渐进接入 Cloud Runtime；云端 Agent 靠持久状态、事件和定时唤醒保持主动性，而不是持续空转。

这套设计也允许未来替换 Codex、采用新的 Agent SDK、增加 Sandbox、数学概率模型、专业分析工具或更强的多 Agent 编排。

Orbisarium 最不应该被替换的，不是某个模型或 Harness，而是它长期建立的世界理解、研究历史、潜在联系、纠错记录，以及选择下一步探索的能力。

如果要用一句软件工程语言总结，我会称它为：

An evidence-grounded, event-driven, agent-native cognitive system with durable research state and adaptive inquiry orchestration.

中文就是：一个以证据为基础、事件驱动、Agent 原生，拥有持久研究状态和自适应调查编排能力的认知系统。

这既保留了你想做的宏大叙事，也让我们能够从当前已经运行的 Orbisarium，一步一步真正实现它。

<!-- preserved-source-body:end -->
