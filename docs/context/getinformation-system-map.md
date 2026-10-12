# GetInformation 系统地图与当前位置

核查日期：2026-10-09，Asia/Shanghai。代码基线：`6c2dffe`，分支
`codex/library-integration-v01`。这是现状、复用与实施顺序说明，**不是重新设计架构**。
冻结领域模型、UI contracts 和 Approved Figma 均保持不变。

后续同日 [来源通道修复](source-channel-recovery-v0.1.md) 已补安全本机代理、分阶段错误、
有限 gzip 解码和 Anthropic 团队页排除，另核 arXiv / Neo Lab / X 的公开路径。
它不改变本图中的当前位置：网络部分恢复，真实采集到 research flow 的桥仍未接通。
以下首次三源失败结果保留其原始时点；不是后续全部探测的最终汇总。

## 1. 我们现在的 WebUI 应该叫什么

建议产品名称：**GetInformation Research Workbench（研究工作台）**。
整套产品的定位是 Personal Research Intelligence Workstation；Workbench 是你使用它的界面。

| 名称 | 指的是什么 | 当前对应 |
|---|---|---|
| GetInformation | 整套信息与研究系统 | 前端、业务服务、资料库、工具、采集与运行记录 |
| Research Workbench | 用户打开并操作的工作台 | Stream、Library、Reader、Context / Evidence |
| WebUI / Web Frontend | 浏览器交付方式与前端实现 | `webui/`，React + TypeScript + Vite |
| Presentation Layer | 前端在架构里的职责 | 展示、交互、选择、阅读状态、向 API 发请求 |
| Application Services | 可复用的业务操作入口 | `ResearchApplication`；供 HTTP 与 AI Tools 使用 |
| Domain / Read Models | 身份、时间事实、证据、问题的含义与投影 | 冻结的领域语义与 `ui-read.v0.1` |
| Infrastructure | 保存、网络、模型协议和运行机制 | SQLite、文档对象存储、HTTP、CPA adapter |

**Frontend 不是整套研究系统，WebUI 也不是后端。** 前端不应该自行判断任职、
合并身份或把文章升级为事实。API 是边界，不是另一个数据库。
`src/getinfo/workbench/` 是配套的本地后端能力，不要因同名把它与 `webui/` 混淆。
本轮不需要重命名文件夹，也不更换已批准的视觉设计。

## 2. 全局职责地图

图中的连接表示职责流向，**不表示每条连接已经上线**。

```mermaid
flowchart TD
    SRC[官网 / Blog / X / 论文 / GitHub / Seminar]
    COL[采集适配器：限额、权限、网络与来源健康]
    DOC[原始资料 + 清洗表示 + DocumentVersion + hash / 时间 / 出处]
    OBS[CaptureResult → Observation → CandidateChange]
    REV[有依据的审核 → verified Signal → 可选 AssertionRevision]
    DOMAIN[实体 / 时间事实 / 关系 / Evidence / ResearchQuestion / Thread]
    APP[Application Services：统一业务操作]
    API[Read API：冻结 UI read models]
    TOOLS[AI Tools：查询、分析草稿、proposal、audit]
    UI[Research Workbench：Stream / Library / Reader / Context]
    HUMAN[你：阅读、提出问题、批注、审批]
    SRC --> COL --> DOC --> OBS --> REV --> DOMAIN --> APP
    APP --> API --> UI --> HUMAN
    APP --> TOOLS
    TOOLS -->|草稿与提案，不自动写事实| HUMAN
    HUMAN -->|可信宿主审批，保留历史| REV
```

网页变化可以产生 Observation / CandidateChange，但**不能直接改领域事实**。
资料可读、官方发布、支持某个 claim、模型认为重要，是不同状态。
搜索分组和 Core / Network / Context / History 是读取视图，不是新 ontology。

## 3. 实际已接通的两条路径

```mermaid
flowchart LR
    OLD[已有公开备份] --> WB[WorkbenchStore + DocumentRepository]
    MAN[手动粘贴 / 三家来源刷新] --> Q[本地任务队列 + 采集质量检查]
    Q --> WB
    WB --> WAPI[Workbench API]
    WAPI --> STREAM[Stream / 全文 Reader / 收藏与批注]
    PACK[审计后的 GROUNDED packet] --> PREP[独立 prepared research store]
    PREP --> APP[ResearchApplication]
    APP --> RAPI[Research Read API]
    RAPI --> LIB[Library / Search / Snapshot / Neighborhood / Evidence]
    WB -. 尚未接通的采集到研究适配 .-> PREP
```

这里的虚线是当前最重要的产品断点：**新采集文章还不会自动进入 Library 的研究事实、
关系与信号流程**。应新增窄范围的捕获/观察适配，不能将整个 Workbench 库直接复制为
已核实事实，也不能把 prepared packet 的导入方法当网络事实写入口。
两条路径复用同类存储与服务，但当前预览使用独立数据库；不是一套实时同步的数据。

本轮只读核查得到：

| 范围 | 实际记录 / 返回 | 不能由此推断 |
|---|---|---|
| 原使用数据库 | 140 实体、140 directory records；110 阅读条目、110 文档、111 文档版本 | 140 个目标每天成功追踪 |
| 原名册 / Source Atlas | 18 行名册、100 个 Atlas 对象；另有 22 个 Lab Radar 种子 | 全部身份、渠道、关系已核验；名册中 DAIR.AI 不是人物 |
| 集成预览 Stream | 本轮 GET 返回 100 条备份导入资料 | 今天新采集了 100 条 |
| 集成预览研究读取 | ReAct：2 Matches / 2 Related / 2 Mentioned in；4 个 Signal | 全库实时索引、4 条新动态或全部 Signal 都绑定实体 |
| 研究预览时间 | 返回 `asOf = 2026-10-06`，scope 为本地导入 grounded journal | `asOf` 是此刻实时观测 |

集成预览：<http://127.0.0.1:5177/>；5176 是独立的历史 Make 原型，不能当后端接通的产品。
上述预览 GET 已在本轮核查；原库仅以只读方式查询。

## 4. 我们在进度地图的哪里

```mermaid
flowchart LR
    A[1 语义 / 设计 / 契约冻结] --> B[2 离线领域闭环]
    B --> C[3 Application / API / Tools]
    C --> D[4 Library 只读集成：我们在这里]
    D --> E[5 新采集到研究流程的窄闭环]
    E --> F[6 上下文 AI Session + 人类审批]
    F --> G[7 少量目标持续追踪试点]
    G --> H[8 扩展覆盖 / 报告 / Opportunities / 工作流改进]
    classDef current fill:#e9f3ff,stroke:#1565c0,stroke-width:3px,color:#12263a;
    class D current;
```

| 能力 | 状态与边界 |
|---|---|
| 时间事实、修订、证据、问题与线程语义 | 已冻结；离线实现与测试存在 |
| 搜索 / Snapshot / LocalNeighborhood API | 已实现，Library 已连接；当前数据范围有限 |
| Stream 全文、收藏、阅读位置、版本绑定批注 | 已实现；上一轮有浏览器验收，本轮复查相关后端测试 |
| Library 档案、关系、证据、原文/摘录导航 | 已集成；真实缺字段与 excerpt-only 明示 |
| 手动公开 HTML 获取与三家来源刷新 | 已实现，但本轮现场获取 **PARTIAL**，不能验收为可靠今日采集 |
| X、论文、GitHub、Seminar 等旧采集模块 | 有实现和相关 fixture 测试；不等于接通新工作台或当前现场可用 |
| 新采集 → Observation / CandidateChange → 审核 → Signal | 确定性离线路径已实现；真实采集与工作台的桥未完成 |
| AI 受控查询、草稿、提案与审批策略 | 基础已实现；网页 AI Session / 审批命令传输尚未完成 |
| CPA 真模型 | 历史 saved-context SSE 恢复通过；不是一次新完整验收。本轮不调用模型，不判断当前 auth |
| 全自动追踪、每日 15–20 条研究报告 | 旧流程有代码，但不是当前 v0.1 已交付的稳定闭环 |
| 招生 / 岗位 / 比赛、研究工作流自进化 | 既有模块与愿景可保留，待核心链路稳定后单独接入 |
| GPU / SSH 实验执行 | 保留方向；不是当前优先实施项 |

不使用“完成 80%”之类比例：愿景包含多条未来流程，这种比例无法被验证。
当前更准确的判断是：**有能阅读与查证的应用，有研究后端；还不是稳定的自动研究情报系统。**

## 5. 之前哪些东西可以复用

| 资产与代码入口 | 如何复用 | 不应直接照搬 |
|---|---|---|
| [前端入口](../../webui/src/app/App.tsx)、[Library](../../webui/src/features/library/ResearchLibraryWorkspace.tsx) | 保留 pane、选择、搜索、返回、加载与失败状态 | 不整体换成 Make export，不另建前端领域真相 |
| [全文/批注](../../webui/src/features/reader/AnnotatedSource.tsx) | 复用版本、hash、block、文字范围绑定 | 不给缺正文的 excerpt 假装完整批注 |
| [WorkbenchStore](../../src/getinfo/workbench/store.py)、[任务](../../src/getinfo/workbench/jobs.py) | 复用手动任务、去重、source health、阅读存储 | 不把任务成功当研究事实已核实 |
| [文档存储](../../src/getinfo/source_documents/repository.py) | 统一原文、版本、内容指纹、passage anchor | 不重复造正文版本系统 |
| [来源治理](../../src/getinfo/sources/registry.py)、[身份消歧](../../src/getinfo/sources/identity.py) | 保留候选、身份依据、渠道与捕获状态区别 | 不因为名称、共享网址或一次合作直接合并 |
| [官网质量检查](../../src/getinfo/collectors/official_sources.py)、[coverage](../../src/getinfo/collectors/source_coverage.py) | 复用拦截墙、截断、文章级候选、采集回执 | 官网页面介绍不能作为新新闻；老事件投影不能直接变新 Assertion |
| [论文](../../src/getinfo/collectors/papers.py)、[X](../../src/getinfo/collectors/x_sources.py) | 复用 exact ID、作者筛选、公开来源、full-note 支持 | 缓存不能伪装成新获取；旧写入/发现关系先适配到候选边界 |
| [Target Radar](../../src/getinfo/collectors/target_radar.py)、[X bridge](../../src/getinfo/collectors/target_radar_x_bridge.py) | 复用按来源 ID 限定、public/private 边界和发现清单 | 不直接启动所有目标，不能把“没有目标”空 pass 当采集成功 |
| [Application](../../src/getinfo/application/research.py)、[SliceService](../../src/getinfo/research_slice/service.py) | 同一业务入口供 API / AI；保留审核和修订规则 | deterministic capture 仍是本地输入，不能标成真实联网工具 |
| [研究读取 API](../../src/getinfo/api/routes/research.py)、[冻结 DTO](../contracts/ui-read-model-v0.1.ts) | 复用 Matches / Related / Mentioned in 与局部网络语义 | 不为方便集成重开架构或增加 graph DB |
| [安全工具](../../src/getinfo/ai_tools/research.py)、[SDK](../../src/getinfo/ai_tools/sdk_agent.py)、[CPA](../../src/getinfo/ai_tools/cpa_runtime.py) | 复用工具循环、限额、错误、run/audit、proposal-first | 接模型不等于获得完整 ChatGPT/Codex harness；审批权限不交给模型 |
| [旧 Target Radar 分析](../../src/getinfo/intelligence/target_radar_analysis.py)、[报告](../../src/getinfo/reporting/target_radar.py) | 逐个复用证据检查、分析材料与渲染逻辑 | 不复启庞大的实验链作为日常采集主流程；草稿不能冒充正式报告 |
| [Source Atlas](../research/source-atlas/README.md)、[研究参考库](../research/README.md) | 长期来源地图与方法资料继续维护 | 资料数量不是覆盖率，也不是自动捕获证明 |

Make export 是视觉/交互历史参考；Approved Figma 是视觉权威；生产前端与后端才是运行实现。

## 6. 下一步：按能验收的闭环推进

### Gate A：先修采集可靠性，再扩大覆盖

1. 处理本轮证实的候选筛选问题：团队/目录页与有发布时间的文章分开；选择依据和缺失日期可见。
2. 诊断失败请求的 DNS、连接、TLS、HTTP、正文读取阶段；限额内处理失败，不无限重试、不绕过登录/验证码。
3. 固定一个官网和一个目标做试点，得到真实文章、正确时间、完整正文、hash / version 与回执。
4. 再验三家来源的手动刷新，区分 added / updated / duplicate / blocked / failed。

验收：一篇真正的公开动态可读；重复导入不重复；失败与未知日期不包装成“今日无新闻”或“今日发布”。
**不是先增加 100 个来源或重做前端。** [本轮采集报告](collector-verification-v0.1.md)给出具体阻塞项。

### Gate B：接上新资料与研究读取，不重做领域模型

把真实 DocumentVersion 绑定既有目标及合法出处，进入既有 Observation / CandidateChange。
先用显式审核产生 Signal；需要变化事实时才执行带审批的 AssertionRevision。
不把正文字符串塞进 fixture seed/import 入口来绕过验证。
在原 UI 中读到新增 Signal、Evidence 和对应文档，并能回到实体。

验收：同一版本/证据从采集回执可追到 UI；观察或页面变化本身不改变 canonical facts；旧事实历史仍在。

### Gate C：上下文 AI Research Session

在现有服务、Tools 和审批策略之上补最薄的 run / proposal / approval 传输。
重新做一次有预算的 CPA 完整工具循环，明确 source/evidence 引用与失败状态；
UI 只按批准的 Figma 交互接入，不先扩聊天产品。
模型提案仍不等于批准后的事实、关系或研究问题。

验收：模型自行检索与取证、回答可回跳、proposal 可审查；未审批时 canonical state 不变。
可以并行准备传输测试，但不得用 AI 填补采集缺失或假装实时监控。

### Gate D：少量目标持续试点，然后再扩展愿景

先选少量人物/Lab，用预算、失败分母、最后成功时间、重复率和实际可读率验收。
试点通过后才讨论低频自动运行与 18 人物 / 22 Lab 扩展；完整合格资料进 Library，
日报只做精选。招生、招聘、比赛和工作流改进分别建可回溯的后续闭环。
GPU 实验接口保持后续方向，不让它阻塞信息获取与阅读。

## 7. 本轮证据与变更边界

- 本轮重新运行 **127 项**相关测试：全部通过，0 skipped。
- 三家官网限定试抓共 6 次 fetch 调用：OpenAI 超时；DeepMind feed 成功、正文超时；
  Anthropic 保存了团队页且去重通过，但不算合格新闻动态。总体 **PARTIAL**。
- 预览的 Stream、ReAct Search、Signals 三个 GET 均为 200；没有对该预览执行获取命令。
- 原 Workbench DB、冻结 TypeScript DTO 和设计 packet 的前后 hash 不变。
- 本轮仅新增现状文档与本地验证 artifacts；无 UI / domain / schema / collector 实现更改。
- 未启动定时器、模型或云任务；未检查 VPS/账单或宣称所有历史定时器状态已审计。
- 运行回执在 `artifacts/runs/2026-10-09/system-map-collector-verification/`，不进入版本库。

继续阅读：[Library 集成验收](library-integration-v0.1.md)、
[当前交接](getinformation-chat-handoff.md)、[采集核查](collector-verification-v0.1.md)。
