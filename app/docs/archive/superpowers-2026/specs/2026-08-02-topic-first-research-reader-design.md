# Topic-First Research Reader and Organization Signals

Date: 2026-08-02

## 1. Objective

将 AI Daily Brief 从按 pipeline layer 展开的调试型长文，改造成按研究主题组织、能快速扫读也能逐层深入的私人研究刊物。

日报承担三个任务：

1. 先让读者准确看见今天发生了什么、原始来源在哪里、谁在讨论。
2. 对少量高价值事件提供完整机制、学习路线、人物图谱和实验准备。
3. 把事件继续连接到论文、人物、实验室、公司资源流向、个人机会和可执行实验。

本阶段先以 r15 本地快照制作阅读层原型，不立即改变生产 collector、数据库 schema 或 VPS schedule。Reader 原型通过后，再反推数据 contract 和 agent harness。

## 2. Current Problems

当前 AI Daily Brief 大约 791 行。每条事件按固定模板直接展开十多个小节，主要问题是：

- `Flash Layer / Deep Intelligence Layer` 暴露了 pipeline 结构，而不是用户的阅读主题。
- 事实、原文、解释、推断、学习、实验和内部质量状态处在同一视觉层级。
- X、博客、实验室新闻、公司更新和纯论文索引没有形成清晰的信息流差异。
- 事件标题不是稳定的一手来源入口。
- 原文和深度研究内容没有 progressive disclosure，导致一开始就出现阅读墙。
- 公司招聘目前只有少量 careers seed 和关键词聚合，不能可靠表达团队形成与资源流向。

## 3. Design Thesis

### Visual thesis

一份安静、清晰、略带技术刊物质感的研究阅读器：暖白或深色纸面、蓝色一手来源链接、低透明度 Flash 信息带、紧凑但不拥挤的事件正文。避免 dashboard 卡片拼贴、装饰性渐变和层层套卡。

### Content thesis

主页面先呈现事实与判断，再按需展开研究档案。来源类型只是标签，主题和事件才是阅读主轴。

### Interaction thesis

- 阅读进度与左侧主题目录保持现有轻量交互。
- 每条事件的深度模块使用原生 `details/summary`，展开状态稳定且可打印。
- X 内容在线时增强为原生 embed；离线时始终保留本地快照和原链接。

## 4. Information Architecture

日报一级结构改为：

```text
Flash
AI Frontier Signals
Paper Radar
Research Programs
Talent and Resource Allocation
Opportunities
Watchlist
Source Index
```

### 4.1 Flash

Flash 是低权重的今日触点，不是主要正文：

- 整个区域表现为一个低透明度信息带。
- 内部可以有 2-4 个近方形条目，但不再嵌套卡片。
- 圆角不超过 6px，使用细边框和轻微背景透明度。
- 只写变化、提醒、截止日期、异常和一句话判断。
- 不在 Flash 内放长摘要、研究解释或内部 debug 状态。

### 4.2 AI Frontier Signals

收录带有明确事件或人物语境的 AI / CS 信号：

- X 帖子、thread、quote 和高价值回复。
- 研究员博客、实验室新闻、公司研究或产品更新。
- 研究员、实验室或社区主动分享并解释的论文。
- FAI-Seminar、大学 seminar、talk、课程和研究社区动态。
- 代码发布、benchmark、developer update 与研究方向变化。

### 4.3 Paper Radar

收录主要由 arXiv、OpenReview、Scholar、论文索引或 citation graph 发现，暂时没有强事件语境的论文。Paper Radar 不只展示标题和摘要，而是提供：

- 论文解决的问题。
- 相对前置工作的变化。
- 当前证据完整度。
- 是否值得进入完整 paper walkthrough。
- 关联代码、数据集和复现入口。

### 4.4 Talent and Resource Allocation

招聘不是普通职位列表，而是组织能力和研究资源流向的传感器。该区域只显示经过聚类和交叉验证的强信号。

与用户匹配的 internship、student program、research assistant、new graduate 或 fellowship 同时进入 `Opportunities`；高级全职岗位主要作为战略证据，不自动进入个人申请队列。

## 5. Event Reading Contract

### 5.1 Default-visible fact layer

每条事件默认只显示：

1. 蓝色可点击标题，指向最权威的一手来源。
2. 来源、作者、时间、事件类型、证据状态。
3. `发生了什么`：只写来源直接支持的事实。
4. `为什么值得关注`：明确标记为分析或推断。
5. 原帖快照、关键图片或来源媒体。
6. 高价值回复、引用与相关研究员反应。
7. 一句可执行的下一步。

事实、评论、推断、预测和私人 prior 必须有不同标签，不能在自然语言里混成一个判断。

### 5.2 Collapsed research dossier

以下模块默认折叠：

#### 原文与证据

- 完整原文或依法保存的本地版本。
- source document、截图、媒体、引用和原链接。
- X 原帖、thread、quote、reply 的作者名与 URL。
- 原文很长时提供当前页折叠阅读和独立详情页两种入口。

#### 机制深解

- 技术机制、系统结构、算法、训练或推理过程。
- 为什么它可能有效，和哪些 baseline 不同。
- 来源没有回答的问题和容易误读的边界。
- 必要时包括公式、伪代码、流程图和论文谱系。

#### 从零学习路线

- prerequisite dependency graph。
- Fundamentals、core method、advanced paper、implementation 四层学习顺序。
- 大学课程、GitHub、论文、研究所文章、作者博客和高质量 lecture。
- 每个节点说明学什么、为什么学、学到什么程度、如何验证已掌握。

#### 人物与机构网络

- 原作者、评论者、引用者、实验室和公司团队。
- 每个人的公开来源、相关观点、论文、博客、代码和机构关系。
- 不把 research lens 生成内容写成专家本人观点。

#### 复现与实验工作台

- 可验证 hypothesis。
- 环境、依赖、数据集、baseline、candidate、metric 和算力估计。
- 1 天 smoke test、1 周复现、1-2 月 extension。
- 失败条件、证伪标准、风险和结果写回位置。
- 数据集和代码必须给一手链接；没有可靠 baseline 时明确标记缺口。

## 6. X and Social Rendering

X 使用双模式：

```text
captured local snapshot + canonical URL
-> always available
native X embed
-> optional online enhancement
```

本地快照是离线、Obsidian 和长期保存的阅读基线。原生 embed 只作为增强，不能成为唯一正文，因为脚本、地区、登录态或平台策略都可能使其失效。

高价值回复必须包含：

- 用户名和 profile URL。
- 回复 URL。
- 回复原文。
- 为什么它值得保留。
- 是否需要进入人物追踪候选池。

相关反应不限于直接 reply。系统可以搜索同期研究员博客、X、论文、GitHub 和访谈，但必须说明它是相关背景而不是当前 thread 的直接回复。

## 7. Deep Reading Agent Harness

每个高价值事件使用共享 context pack 运行以下序列：

```text
source fact extraction
-> high-reasoning mechanism explanation
-> hidden-value follow-up questions
-> prerequisite curriculum and literature retrieval
-> people/lab/paper graph expansion
-> experiment preparation
-> semantic critic
-> reader dossier
```

### 7.1 Source fact extraction

只读取 record-bound source chunks，输出事实、原文片段、作者、时间、链接、回复和未知项。相邻 topic 的材料不能补写本条事实。

### 7.2 Mechanism explanation

高推理模型先完成一轮完整讲解，再由 orchestrator 抽取其中尚未展开但有研究价值的问题，最多追加两轮定向追问。不是简单要求“更详细”。

### 7.3 Learning route

学习 agent 必须检索一手课程、作者论文、官方文档、代码和高质量 lecture。每个学习节点都绑定 source URL 和掌握标准。

### 7.4 Experiment preparation

实验 agent 只能输出两种状态：

- `ready`：有 topic-specific dataset、baseline、candidate、metric、hypothesis binding 和 falsification。
- `blocked`：明确缺少什么，并生成 source/search/build task。

通用 canary 或合成扰动只能算 implementation validation，不能升格为研究结果。

### 7.5 Critic gate

critic 检查：

- 是否只是重复原文。
- 是否把推断写成事实。
- 是否有真正的新问题、新连接或实验。
- 学习路线是否只是书目堆积。
- 实验是否能运行并证伪。
- 人物观点是否有本人来源。

## 8. Hiring Intelligence

### 8.1 Purpose

招聘信号回答的不是“有哪些岗位”，而是：

- 组织正在建立什么能力。
- 哪个团队可能扩张。
- 哪类瓶颈重要到需要专门招人。
- 研究方向是否正在产品化。
- 资本、算力和人才是否支持公开战略。
- 哪些能力值得用户提前学习或进入。

### 8.2 Source priority

优先级从高到低：

1. 公司官方 careers/job detail 和实验室招聘页。
2. 官方 team page、research blog、engineering blog、产品文档和 earnings material。
3. LinkedIn company jobs 或招聘负责人公开帖，用于发现与交叉核对。
4. 可信的公开招聘聚合站，仅作为发现入口。

LinkedIn 或第三方条目不能覆盖官方职位状态。职位消失、重复或长期常驻也不能直接推断为团队变化。

### 8.3 Initial organization universe

第一批包括：

- OpenAI、Anthropic、Google DeepMind、Google Research。
- Meta / FAIR、Microsoft / MSR / MSRA、NVIDIA。
- Tesla AI / Autopilot / Optimus、xAI、World Labs。
- Apple ML、Amazon / AWS AI、Mistral、Hugging Face。
- 高价值大学实验室、AI for Science 团队和基础设施公司。

组织源集合仍采用 admission / probation / active 生命周期，不因品牌知名度跳过 source health 检查。

### 8.4 Normalized hiring signal

```yaml
hiring_signal_id:
organization_id:
team_id:
role_title:
role_family:
seniority:
employment_type:
locations:
posted_at:
first_seen_at:
last_seen_at:
closed_at:
official_url:
source_urls:
responsibilities:
required_capabilities:
preferred_capabilities:
research_topics:
product_surfaces:
infrastructure_terms:
people_or_manager:
evidence_ids:
content_fingerprint:
verification_status:
uncertainty:
```

### 8.5 Capability taxonomy

岗位文本需要映射到可解释能力向量，而不是只做关键词计数：

- foundation model pretraining。
- post-training、RL、reasoning、alignment。
- agents、tool use、memory、computer use、evals。
- inference serving、compiler、kernel、distributed systems。
- multimodal、video、spatial intelligence、robotics、simulation。
- AI for Science、biology、chemistry、materials、formal reasoning。
- safety、security、privacy、governance。
- data engine、synthetic data、benchmark 和 observability。
- product integration、enterprise deployment 和 developer platform。

### 8.6 Cluster and inference

单个职位只生成 `hiring_signal`。以下条件之一满足后，才生成 `team_formation_signal`：

- 同一团队在 30-90 天内出现多个互补岗位。
- 同类岗位跨地点持续增加。
- 招聘与官方论文、产品更新、GitHub、投资或 capex 同向。
- 职位描述出现具体新 program、模型、基础设施或负责人。

资源流向推断必须输出：

```text
observed facts
inferred capability vector
supporting and contradicting evidence
confidence
alternative explanations
next verification trigger
```

### 8.7 Anti-noise rules

- 去重 mirror、agency、重复 location 和同一 requisition。
- 区分 evergreen pipeline role 与短期新增岗位。
- 记录职位首次出现、修改、关闭和重新开放。
- 不从一个职位推断公司整体战略。
- headcount 减少、岗位关闭和组织调整作为负向信号保留。
- 招聘数量必须按组织规模、地点和岗位族解释，不能直接横向比较原始数量。

### 8.8 Reader output

Reader 中显示 `Talent and Resource Allocation`：

- 本周最强团队形成信号。
- 组织正在补齐的能力。
- 与论文、产品、GitHub pain、capex 的证据链。
- 反证和不确定性。
- 对用户的学习、研究、申请或项目启发。

策略岗位默认聚合展示，不逐条轰炸日报。只有强变化或高度个人匹配的岗位才单独成为事件卡。

### 8.9 Personal opportunity routing

以下岗位进入 `opportunity_event`：

- internship、new graduate、student researcher、research assistant。
- fellowship、residency、student challenge、grant、visiting program。
- 和用户能力、地点、时间窗口明显匹配的具体职位。

系统为这些机会生成 eligibility、fit、deadline、preparation steps、reminders 和 tracker。其他职位留在组织战略图谱中。

## 9. Additional Organization Signals

招聘需要和下面信号一起分析，单独使用价值有限：

- 论文作者与 affiliation 的持续变化。
- 核心研究员加入、离开、晋升和团队重组。
- 收购、投资、合作伙伴和供应商关系。
- 财报、capex、长期算力合同、数据中心、电力和芯片供应。
- 新产品、API、documentation、SDK 和 release cadence。
- GitHub repo、issue、PR、maintainer 和社区痛点。
- benchmark、数据集、专利、课程、seminar 和 conference program。
- 取消项目、延迟、岗位关闭、裁员和产品退场等负向证据。

这些共同形成：

```text
public claims
vs research output
vs product execution
vs talent allocation
vs capital allocation
vs developer reality
```

## 10. Data and Component Boundaries

Reader 不直接从松散 artifact 猜页面结构。生产阶段新增明确 view model：

```text
DailyReaderDocument
FlashItem
TopicStream
SignalEventCard
SourceSnapshot
ResearchDossier
HiringSignal
TeamFormationSignal
OrganizationCapabilityVector
```

Markdown 和 HTML 都消费同一个 `DailyReaderDocument`。HTML 可以提供交互增强，但 Markdown / Obsidian 必须保留完整语义和链接。

## 11. Quality Gates

正式事件卡必须满足：

- 蓝色标题有可用的一手链接。
- 默认事实层至少有一个 record-bound source chunk。
- X-only 内容明确标记 commentary，除非得到官方或论文交叉验证。
- 展开的原文属于本条记录，不混入 topic-level 相邻文档。
- 机制、课程、人物和实验模块有独立质量状态。
- 没有可靠数据集或 baseline 时，实验模块保持 blocked。
- 招聘战略判断至少有职位历史或第二类证据支持。
- 用户机会的 deadline 和 eligibility 必须来自官方页面。

## 12. First Prototype Scope

第一版只改本地 r15 Reader 快照：

1. 将 Flash 改成半透明信息带。
2. 将 `Recent Signals` 重排为 `AI Frontier Signals` 和 `Paper Radar`。
3. 让事件蓝色标题链接到一手来源。
4. 默认只展开事实层。
5. 把原文、机制、学习、人物和实验转换为折叠研究档案。
6. 为 X 和媒体预留 snapshot/embed component。
7. 添加静态 `Talent and Resource Allocation` 示例区，验证阅读方式，不伪造实时招聘数据。
8. 完成 desktop/mobile/print visual QA。

原型通过后再实施：

1. `DailyReaderDocument` view model。
2. agent dossier contract 和多轮生成 harness。
3. official careers collectors 与 job-detail versioning。
4. hiring cluster、capability vector 和 resource-allocation critic。
5. opportunity_event 路由。
6. PostgreSQL、WebUI、StudyOS 和正式 report deployment。

## 13. Acceptance Criteria

- 用户可以在 30 秒内扫完默认展开内容，并知道哪些事件值得继续读。
- 每条事件不展开时不再形成十多个连续小标题。
- 所有深度模块都能单独展开、复制、打印和链接。
- X 加载失败时仍能阅读本地原帖快照。
- 纯论文信号与人物/事件驱动信号明确分流。
- FAI-Seminar 类事件进入 AI Frontier Signals，并连接讲者、论文与录像。
- 招聘区展示能力和资源变化，不退化成职位列表。
- 个人匹配岗位进入机会生命周期并具有官方 deadline 证据。
- HTML 和 Markdown 使用同一结构化数据，不产生两套语义。
- 内部 trace、模型 prompt 和调试 blocker 不污染主阅读层。

