# 深度研究情报工作流

## 1. 定位

这条工作流不是“再做一份更长的新闻摘要”，而是把 GetInformation 从日常信号扫描扩展成可回放、可追溯、可多轮迭代的深度研究情报系统。

它面向的对象不是单条新闻，而是一个持续演化的研究主题、技术方向、实验室、人物网络、项目谱系，或者一个需要解释其来龙去脉与未来走向的问题。例如：

- 一个方向为什么在最近 1-5 个月突然加速
- 哪些关键人物、实验室、组织、项目在共同推动它
- 今日看到的信号，到底是孤立事件，还是更长演化链条的一环
- 下一波值得监控的指标、节点、风险与机会是什么

因此，深度研究工作流必须同时支持：

- 广覆盖收集
- 1-5 个月历史回填
- 多轮证据扩展与图谱构建
- 事实、评论、推断三层分离
- 从 `daily brief` 到 `deep dive` 的产品路由
- 未来 specialist subagent 的并行接力

## 2. 与现有仓库概念的关系

这份设计不另起炉灶，而是建立在仓库已经存在的核心概念之上。

| 仓库概念 | 在深度研究中的作用 |
| --- | --- |
| `candidate queue` | 所有新事件、新来源、新人物、新关系的入口，深度研究首先扩大并清洗候选池。 |
| `ranking` | 用可解释分数把大批候选信号压缩成少量值得继续追的主题、证据链和关系线索。 |
| `source discovery` | 顺着作者、引用、coauthor、repo maintainer、quote/reply 链继续扩图，不直接信任新来源。 |
| `personal feeds` | 提供兴趣先验和学习方向，但不是事实证据，必须与原始公开来源分离。 |
| `daily brief` | 只承接高价值、已过最小质量门槛、对“今天”有意义的部分，不承接全部深研正文。 |
| `deep dive` | 深度研究的长文输出层，用来解释背景、演化、技术谱系、关键来源和开放问题。 |
| `people graph` | 用 `entities`、`event_entities`、`entity_edges` 表达人物、机构、实验室、项目、论文及其关系。 |

现有数据主线仍然成立：

```text
sources
-> raw_events
-> normalized_events
-> candidate_items
-> signal_scores
-> signal_events
-> report_outputs
```

深度研究的新增价值不是替换这条链，而是在 `candidate_items` 与 `report_outputs` 之间插入更强的历史回填、图谱扩展、假设迭代与预测层。

## 3. 目标与非目标

### 3.1 目标

- 让系统能围绕一个主题形成 1-5 个月的连续时间线，而不是只看今天。
- 让系统能从内容层走到关系层，解释“谁在推动什么”“谁和谁有关”“哪些边只是评论层，哪些边已被证实”。
- 让系统能经过多轮研究收敛出较高质量判断，而不是一轮抓取后直接写文章。
- 让系统能把结果路由到 `AI Daily Brief`、`Weekly Review`、`Learning Path`、`Deep Dive` 等不同产品。
- 让未来 specialist subagent 可以消费稳定的中间产物，而不是只能重跑整个流程。

### 3.2 非目标

- 不把私人推荐流直接当作事实来源。
- 不把 X/论坛/社区上的单点评论直接升级为已证实结论。
- 不要求每次深度研究都覆盖全网；目标是足够解释当前问题，而不是无限扩张。
- 不允许深度研究阶段绕过 provenance、source health、candidate lifecycle 等现有治理规则。

## 4. 设计原则

### 4.1 证据优先，而不是观点优先

深度研究首先积累和组织证据，然后才做解释。任何结论都应能回链到 `raw_events`、`normalized_events`、来源 URL、实体和边。

### 4.2 历史优先，而不是只看最新

如果一个主题是过去 1-5 个月持续演化出来的，那么只看“今天发生了什么”会严重误判。回填时间线是第一等能力，不是可选增强。

### 4.3 图谱优先，而不是文章优先

系统存储的核心不是文章列表，而是可回放的 intelligence graph：事件、实体、关系、来源健康度、时间线、产品路由。

### 4.4 迭代优先，而不是单轮生成

深度研究至少应经历 2-6 轮“收集 -> 回填 -> 排序 -> 扩图 -> 校验 -> 重排”的迭代，直到主要盲点被显式暴露或主要问题得到解释。

### 4.5 评论、事实、推断分层

- `fact`: 可以回到原始公开证据
- `commentary`: 观点、解读、社区讨论、X 线程、论坛判断
- `inference`: 系统基于多源证据给出的结构化推断

三者可以共存，但不能混写成同一置信度结论。

### 4.6 可交接给 subagent

每一阶段都应产出可复用 artifact，使未来的论文分析 agent、人物图谱 agent、预测 agent、冲突审查 agent 可以接棒，而不需要重做前序工作。

## 5. 总体工作流

```text
topic trigger
-> research contract
-> seed collection
-> candidate queue bootstrap
-> 1-5 month backfill
-> entity resolution + people graph expansion
-> ranking + clustering + hypothesis queue
-> source discovery follow-the-thread loops
-> deep analysis synthesis
-> product routing:
   - daily brief
   - deep dive
   - learning path
   - weekly review
-> prediction + watchlist
-> feedback + specialist subagent handoff
```

其中，`rapid_scan`、`x_timeline`、`source_discovery`、`daily`、`weekly_curator` 这些现有节奏仍然成立，但深度研究会在它们之上增加一个更长、更重的研究闭环。

## 6. 触发条件

深度研究不应对每个 topic 自动启动。推荐触发条件如下：

- 用户明确要求 `deep dive`
- `daily brief` 中同一主题连续多日出现
- `weekly_curator` 发现某个 cluster 正在快速升温
- 某个人物、实验室、项目在 `people graph` 中突然变成高中心性节点
- 某类信号存在大量冲突说法，需要做来源与关系澄清
- 某个 personal feed 线索反复出现，并且已能映射到公开原始来源

触发后，系统应先立项，再进入深研，而不是直接写长文。

## 7. 分阶段设计

下面的阶段从初始收集一路覆盖到深度分析与预测。每一阶段都定义输入、动作、输出和失败模式。

### 阶段 0 - 立项与研究合同

**目的**

把“我想研究这个主题”变成一个可执行的研究合同，而不是一句模糊命令。

**输入**

- 用户请求
- `make_deep_dive` 反馈
- `daily brief` / `weekly review` 中反复出现的 cluster
- 当前 `watchlist` 或 `track_topic` 记录

**动作**

- 定义 `topic_id`
- 定义研究问题：要回答什么，而不只是收集什么
- 冻结时间窗口，默认 `1-5 个月`
- 指定初始 seed：人物、机构、实验室、项目、论文、产品、关键词
- 定义输出目标：偏 `daily brief bridge`、偏 `deep dive`、偏 `learning path`、还是偏 `forecast`
- 定义停止条件和升级条件

**输出**

- `research_contract`
- `seed_query_pack`
- `seed_entities`
- `time_window`
- `expected_outputs`

**失败模式**

- 主题过大，例如“研究所有 AI”
- 没有明确时间窗口，导致研究无限扩张
- 只有关键词，没有研究问题
- 还没定义输出目标就直接进入抓取

### 阶段 1 - 初始收集与候选池启动

**目的**

先把当前主题相关的公开信号、私有兴趣先验、已有仓库实体和来源聚起来，形成第一版 `candidate queue`。

**输入**

- `research_contract`
- 现有 `sources` / `entity_channels`
- personal feeds
- query packs
- 最近 `signal_events`

**动作**

- 用现有 collector 采集官方博客、论文页、GitHub、平台 changelog、社区讨论、X commentary
- personal feeds 只作为兴趣先验写入候选，不直接升级为事实
- 将所有发现写入 `raw_events` 和 `normalized_events`
- 去重、规范化 URL、抽取基础实体
- 形成主题相关的第一版 `candidate_items`

**输出**

- 第一版 `candidate queue`
- 初始来源分桶：official / research / community / personal / commentary
- 原始证据归档

**失败模式**

- 只抓一个来源，导致样本偏差
- 把 personal feeds 当成事实证据
- 没有 URL 规范化和去重，导致同一事件多次污染排序
- 只抓最新内容，没有保存证据原文或快照

### 阶段 2 - 1-5 个月历史回填

**目的**

把主题从“今天的几条信号”扩展成“过去一段时间的演化链”。

**输入**

- 第一版 `candidate queue`
- `seed_entities`
- 时间窗口
- 历史来源入口：博客 archive、论文版本、repo releases、quote/reply chain、论坛历史讨论、搜索回填

**动作**

- 以月、周为单位回填主题时间线
- 对核心人物、实验室、repo、paper 做时间向后的 evidence 回收
- 回填重要里程碑：首次出现、关键发布、路线转向、合作关系变化、引用爆发点
- 建立 coverage map，标记哪些周覆盖良好，哪些周仍为空洞
- 将历史材料继续写回 `raw_events` / `normalized_events`

**输出**

- `backfill_timeline`
- `coverage_map`
- 历史事件候选集
- 关键时间节点列表

**失败模式**

- 只回填“现在看起来重要的人”，形成幸存者偏差
- 丢失日期精度，无法做先后关系判断
- 只收文章标题，不收正文或关键上下文
- 历史链条只有转述，没有原始证据

### 阶段 3 - 实体解析与 People Graph 构建

**目的**

把事件流转成“谁、什么组织、什么项目、什么论文、什么关系”的可分析图谱。

**输入**

- `normalized_events`
- `backfill_timeline`
- 仓库已有 `entities`、`entity_channels`、`entity_edges`

**动作**

- 抽取 `person`、`organization`、`lab`、`project`、`publication`、`dataset`、`benchmark`
- 做 alias resolution，避免同一实体多名分裂
- 建立 `event_entities`
- 建立或更新 `entity_edges`
- 对边打置信度，并保留 `evidence_event_id` 或 `evidence_url`
- 区分硬边与软边：
  - `coauthor`、`works_at`、`published_by` 等偏硬
  - `mentions`、`quotes`、`reposts`、`commentary association` 等偏软

**输出**

- `graph_slice`
- `candidate_people`
- `candidate_sources`
- `candidate_edges`
- 核心人物/机构/项目列表

**失败模式**

- 实体合并错误，把不同人错并
- 同名机构或实验室被错误拆散
- X-only 评论被写成高置信关系边
- 只建人物节点，不保留项目、论文、组织节点，导致后续推理失真

### 阶段 4 - 多轮排序、聚类与假设队列

**目的**

把大量候选事件和图谱线索压缩成少量值得继续验证的主题簇与假设。

**输入**

- `candidate_items`
- `graph_slice`
- `source_health`
- 用户反馈先验
- personal feed prior

**动作**

- 复用现有 `ranking` 思路，按 novelty、source trust、person weight、graph signal、research value、learning value、actionability、cross-validation、recency 评分
- 对候选做 cluster，形成主题簇、人物簇、项目簇、争议簇
- 建立 `hypothesis_queue`，例如：
  - 某实验室正在从论文输出转向 workflow productization
  - 某人物是跨多个关键信号的桥节点
  - 某项目的热度上升来自 ecosystem 依赖扩张，而不是单一发布
- 为每个假设记录支持证据、反证、缺口、下一轮要查什么

**输出**

- `ranked_clusters`
- `hypothesis_queue`
- `contradiction_queue`
- accepted / shortlisted / candidate 分层结果

**失败模式**

- 过度依赖 recency，忽略长时间演化链
- 过度依赖 engagement，错把流量当重要性
- cluster 太碎，无法形成研究对象
- 没有反证队列，只积累支持证据

### 阶段 5 - Source Discovery 驱动的证据扩张

**目的**

沿着最值得追的线索继续扩图，把“看见一个好内容”升级成“看见它背后的网络与来源层级”。

**输入**

- `hypothesis_queue`
- `ranked_clusters`
- `candidate_people` / `candidate_sources` / `candidate_edges`

**动作**

- 对高价值 blog post：追作者主页、X、GitHub、Scholar、个人站、被引用文章
- 对高价值 paper：追 coauthors、affiliations、lab page、project page、repo、benchmark、dataset
- 对高价值 repo：追 maintainer、org、release history、issue/discussion、相关论文
- 对高价值 X thread：追 quote、reply、mentioned people，并把 X-only 事实保留为 `commentary_source`
- 对 strong forum thread：追 primary source 链接和高信号作者
- 对新发现来源执行 candidate lifecycle：`candidate -> probation -> active -> degraded -> paused -> deprecated`

**输出**

- 扩大的来源图
- 扩大的 people graph
- 更完整的证据包
- source promotion / degradation proposal

**失败模式**

- 无限制扩图，主题失焦
- 从低信任来源不断派生更多低信任来源
- source explosion，成本失控
- 因抓取失败误判来源质量

### 阶段 6 - 深度分析与结构化解释

**目的**

在证据足够密集后，开始回答“为什么重要”“怎么演化”“核心结构是什么”“哪些说法站不住脚”。

**输入**

- `backfill_timeline`
- `graph_slice`
- `ranked_clusters`
- `hypothesis_queue`
- `contradiction_queue`

**动作**

- 形成时间线叙事：起点、加速点、拐点、现在的位置
- 形成关系线叙事：关键人物、实验室、公司、repo、论文之间的结构关系
- 形成技术谱系：idea -> paper -> code -> workflow -> product / adoption
- 把事实、评论、推断分层写清
- 对每个核心判断补上 provenance 与 confidence
- 提炼哪些内容适合进入 `daily brief`，哪些内容只适合 `deep dive`

**输出**

- `analysis_memo`
- `deep_dive_outline`
- `claim_evidence_map`
- `open_questions`
- `watchlist_candidates`

**失败模式**

- 只有摘要，没有结构
- 没有把论点回链到证据
- 混淆事实与评论
- 忽略冲突说法，直接挑一个喜欢的叙事

### 阶段 7 - 产品路由：Daily Brief、Deep Dive、Learning Path

**目的**

让深度研究产物进入合适的输出产品，而不是把所有材料都塞进一个报告里。

**输入**

- `analysis_memo`
- `claim_evidence_map`
- `watchlist_candidates`
- accepted / shortlisted `signal_events`

**动作**

- 将“今天必须知道”的高价值新信号路由到 `AI Daily Brief`
- 将背景、谱系、长链解释路由到 `deep_dive`
- 将可学习的路线、前置材料、实践任务路由到 `learning_path`
- 将来源健康和图谱变化路由到 `weekly_review`
- 保持 `daily brief` 的高密度和可扫描性，不让它退化成长论文

**输出**

- `daily_brief_candidates`
- `deep_dive_draft`
- `learning_path_seeds`
- `weekly_review_notes`

**失败模式**

- `daily brief` 被历史回顾淹没
- `deep dive` 只是把 daily headlines 拼长
- 没有给出 `read / track / deep dive / ignore` 等动作入口
- 输出没有区分 private brief 与 public-safe draft

### 阶段 8 - 预测、预警与未来观察点

**目的**

深度研究不应止于解释过去，还应给出未来应该盯什么。

**输入**

- `analysis_memo`
- 时间线趋势
- 图谱中心性变化
- source health
- repeated clusters

**动作**

- 为每个主题给出 `prediction register`
- 每条预测都记录：
  - 预测本身
  - 信心等级
  - 支撑证据
  - 领先指标
  - 失效条件
  - 复查日期
- 生成 watchlist：人物、实验室、repo、paper、事件、deadline
- 把高价值预测映射回未来的 query pack 和 collector cadence

**输出**

- `prediction_register`
- `future_watchlist`
- `monitoring_queries`
- `revisit_schedule`

**失败模式**

- 把预测写成事实
- 没有置信度和失效条件
- 没有复查日期，导致预测无法被审计
- 只做乐观判断，不记录 downside risk

### 阶段 9 - 反馈学习与 Specialist Subagent 交接

**目的**

让一次深度研究成为后续工作的起点，而不是终点。

**输入**

- 用户反馈
- `report_outputs`
- `prediction_register`
- `run.sqlite`、`trace.jsonl`、研究中间产物

**动作**

- 写回反馈：`useful`、`not_useful`、`track_person`、`track_topic`、`too_noisy`、`make_learning_path`、`make_deep_dive`、`ignore_source`
- 调整 topic prior、候选阈值、source health 和 future query pack
- 对未解问题打包给 specialist subagent

**输出**

- 更新后的 watchlist 和 feedback evidence
- specialist task bundle
- 下一轮深研的起始状态

**失败模式**

- 只产出文章，不沉淀结构化反馈
- 没有把 unresolved questions 保留下来
- subagent 没有明确输入边界，导致重复劳动

## 8. 多轮迭代机制

深度研究默认不是单次流水线，而是一个多轮收敛过程。推荐轮次如下：

### Round 1 - 建池

- 做 seed collection
- 建第一版 `candidate queue`
- 找到明显的主题簇和实体簇

### Round 2 - 回填

- 补 1-5 个月时间线
- 找关键里程碑与断层周
- 建 coverage map

### Round 3 - 扩图

- 跟作者、coauthor、lab、repo maintainer、quote chain 扩图
- 区分硬边与软边

### Round 4 - 反证与重排

- 检查冲突说法
- 重做 ranking
- 让弱证据退回 `candidate`

### Round 5 - 深度解释

- 形成演化叙事、技术谱系、关系网络解释
- 识别哪些部分能进 `daily brief`，哪些进入 `deep dive`

### Round 6 - 预测与监控

- 输出未来观察点
- 生成 watchlist 和 revisit schedule

如果在 Round 3 之后仍然缺少关键原始来源、关键人物无法解析、或时间线存在大断裂，系统应继续迭代，而不是提前写结论。

## 9. 关键输入与输出工件

为了让未来 specialist subagent 能接力，建议把深研中间产物放进现有 run capsule 结构里。

```text
artifacts/runs/YYYY-MM-DD/<run_id>/
  run.sqlite
  trace.jsonl
  summary.json
  research_contract.json
  seed_query_pack.json
  backfill_timeline.json
  coverage_map.json
  graph_slice.json
  hypothesis_queue.json
  contradiction_queue.json
  analysis_memo.md
  deep_dive_outline.md
  prediction_register.json
```

其中：

- `run.sqlite` 继续承担离线重放与 handoff 功能
- `trace.jsonl` 继续承担审计功能
- 新增工件负责给深研和 subagent 提供稳定上下文

## 10. Specialist Subagent 设计接口

未来可以把深度研究拆成几个专门 agent，但前提是主流程先产出清晰边界。

### 10.1 适合拆分的 specialist

- `paper_lineage_agent`：追论文、版本、引用、benchmark、dataset、project page
- `people_graph_agent`：修复人物别名、机构关系、coauthor 网络、quote/reply 网络
- `source_health_agent`：检查来源抓取稳定性、降噪、promotion/degradation proposal
- `contradiction_checker_agent`：专门处理冲突说法与证据缺口
- `forecast_agent`：把历史趋势、图谱变化和监控指标转成预测注册表
- `learning_path_agent`：把深研沉淀成课程、阅读顺序、实践任务

### 10.2 每个 subagent 的最小输入

- `topic_id`
- `time_window`
- `research_question`
- `graph_slice`
- `relevant_sources`
- `relevant_events`
- `open_questions`
- `quality_constraints`

### 10.3 每个 subagent 的最小输出

- 新证据
- 新增或修正的实体/边
- 证据冲突说明
- 对现有假设的支持或反证
- 需要交回主流程复排的建议

### 10.4 边界规则

- subagent 可以提出 source / people / edge promotion proposal，但不应绕过主流程直接修改治理配置
- subagent 输出必须带 provenance
- subagent 只负责自己的 slice，不重写整篇结论

## 11. 质量闸门

深度研究进入输出层前，至少应满足以下质量门槛：

### 11.1 时间线完整度

- 对目标窗口内的关键周或关键月有基本覆盖
- 明确标记空洞期，而不是假装连续

### 11.2 证据可回链

- 核心判断必须能回到来源 URL、事件、实体或边
- 没有 provenance 的论点不得进入最终结论层

### 11.3 关系置信度分层

- `works_at`、`coauthor`、`published_by` 等高置信边与 `mentions`、`quotes`、`reposts`、社区联想边必须分开

### 11.4 评论源治理

- X、论坛、社区讨论可用于发现与解释
- 但未经 cross-validation，不应升级为核心事实

### 11.5 产品路由清晰

- `daily brief` 只接最新高价值结果
- `deep dive` 承接背景、谱系、深分析
- `learning path` 承接学习动作

### 11.6 预测可审计

- 每条预测都有信心、指标、失效条件与复查时间

## 12. 常见失败模式总表

| 失败模式 | 表现 | 修复方向 |
| --- | --- | --- |
| 误把深研当新闻摘要 | 只有“今天发生了什么”，没有历史链和结构解释 | 强制回填 1-5 个月时间线，并输出 coverage map |
| 误把兴趣先验当事实 | personal feeds 直接进入结论 | 将 personal feeds 固定为 prior，只用来排序和发现 |
| 图谱太弱 | 只有文章列表，没有人物、实验室、项目关系 | 强制执行实体解析和 `entity_edges` 构建 |
| 一轮即写 | 抓完就输出 deep dive | 引入 `hypothesis_queue` 和多轮重排 |
| 主题无限扩张 | source discovery 越跑越散 | 在 research contract 中冻结问题、时间窗、停止条件 |
| 只有支持证据 | 没有 contradiction queue | 强制记录反证、冲突说法和低信心断言 |
| 每日产品被淹没 | `daily brief` 变成长篇背景综述 | 明确 `daily brief` 与 `deep dive` 的路由边界 |
| 预测不可审计 | 只有模糊判断，没有复查机制 | 使用 `prediction_register` |

## 13. 完成判定

一次深度研究不必追求“世界上最完整”，但至少要满足以下完成条件：

- 研究问题已被明确回答，或未回答部分被显式列为开放问题
- 1-5 个月窗口内的关键演化节点已基本成线
- 核心人物、实验室、项目、论文关系已形成可读图谱切片
- 关键判断已分层为 facts / commentary / inference
- 已生成合适的产品路由结果：`daily brief`、`deep dive`、`learning path`、`weekly review` 中至少一种
- 已生成 future watchlist 或 `prediction_register`
- 已留下可供下一个 agent 或下次运行接手的中间工件

## 14. 推荐落地顺序

如果要在现有 GetInformation 架构上逐步实现，建议按以下顺序推进：

1. 在现有 `candidate queue` 和 `ranking` 上增加 topic-scoped `research_contract`
2. 增加 1-5 个月 `backfill_timeline` 与 `coverage_map`
3. 强化 `people graph` / `entity_edges` 的深研切片输出
4. 增加 `hypothesis_queue`、`contradiction_queue`
5. 增加 `prediction_register` 与 watchlist 回写
6. 最后再拆分 specialist subagent

这样可以保证系统先具备“研究能力”，再具备“多 agent 分工能力”。
