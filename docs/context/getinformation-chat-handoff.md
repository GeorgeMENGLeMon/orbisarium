# Orbisarium 项目主规格与实施／复现手册

> **用途：**让不了解聊天历史的维护者或 Agent，能够理解产品、核对实现、复现已有能力，并按边界继续开发。
>
> **文档整理：**2026-10-30，Asia/Shanghai。工程阅读基线：`6065fdcd2501b65072ac533e60640bd285aaf222`。本次是文档升级，不是产品发布或全部功能验收。
>
> **本次愿景更新：**多领域统一信息入口、个人 Memory、原生 Agent 能力与内置浏览。当前工作进入需求分析，不启动产品实现；新增需求与技术候选不表示现有能力或执行授权。

[项目首页](../../README.md) · [当前状态与限制](current-progress.md#current-state) · [简明系统地图](getinformation-system-map.md#current-map) · [来源索引](getinformation-source-index.md)

<a id="master-start"></a>

## 0. 阅读契约：完整说明，不制造第二套真相

这份文档是现有总交接的升级，不另建项目、领域模型或课程专用架构。GetInformation 的完整愿景是独立、个人、本地优先的世界观察与研究入口：统一承接多领域关注，以高质量阅读、个人记忆与原生 Agent 参与长期探索。现有研究工作台是它的实现基础，不代表完整愿景已经交付。App 与 Agent 共用持久研究资产；Codex 是当前可替换执行器之一，ChatGPT Chat 是深入学习和讨论空间。

**可复现的含义是“本文 + 指定代码版本 + 可取得的依赖和安全样例”，不是只凭一份文字重建所有私有数据、账号或外部服务。** 来源拒绝访问、缺少授权、模型不可用或设计尚未定案时，接手者必须明确停在哪个门槛，不能补造成功结果。

### 0.1 权威、状态与变更

| 内容 | 责任与读取规则 |
| --- | --- |
| 用户明确决策与安全要求 | 优先遵守；本文件不自动扩大执行权限。 |
| [AGENTS.md](../../AGENTS.md)、现行代码和批准契约 | 决定实际行为与约束。冻结契约只在发现具体矛盾并获得批准后变更。 |
| 本文 | 解释完整产品、设计、实施边界和复现路径；不是重写接口定义的地方。 |
| [Current Progress](current-progress.md#current-state) | 唯一维护当前能力、验证检查点和阻塞；本文不另记一套滚动测试总数。 |
| 专题报告、原交接、历史经验 | 有日期的证据和推理，不能因出现 `Latest` 或“下一步”就覆盖后来决策。 |

状态统一写为：**现有**（代码存在）、**有限验证**（只有特定样例／环境证明）、**目标**（需要交付）、**候选／实验**（需比较或决策）、**远期预留**（不阻塞核心）、**历史／停用**（不是默认任务）。代码存在、测试通过、模型完成、部署成功与研究结论成立分别记录。

旧契约头部的“本轮不实现 API”等语句描述当时的冻结工作范围；后续已实现能力以代码和验收依据为准。其领域语义仍有效，不能据此宣称后续 API 不存在，也不能借文档升级偷偷改契约。

### 0.2 阅读路线

| 接手任务 | 先读 | 再核对 |
| --- | --- | --- |
| 理解产品与全局 | [产品](#product) → [需求](#requirements) → [架构](#architecture) → [数据流](#dataflow) | 当前进度及需求覆盖表 |
| 继续本轮需求分析 | [愿景更新](#world-entrance) → [需求分析起点](#requirements-analysis-start) | 场景、边界与待确认问题；尚不进入技术选型或实现 |
| 后端／数据工作 | [数据流](#dataflow)、[数据字典](#data-model)、[接口](#interfaces)、[关键流程](#workflows) | 对应源码、冻结 DTO 与测试 |
| 前端与交互 | [视觉与交互](#frontend)、[复现步骤](#reproduce) | Approved Figma，真实接口及窄屏测试 |
| Collector／Agent | [采集](#collection)、[Agent](#agent-runtime)、[研究方法](#research-methods) | 来源权限、运行能力、预算与原文边界 |
| 从新环境复现 | [安全](#safety) → [复现](#reproduce) → [验收](#verification) → [运维](#operations) | 执行前检查与失败排查 |
| 接续未完成工作 | [路线与决定](#roadmap)、[接手协议](#takeover)、[原始依据](#sources) | 决策门、分阶段验收和允许范围 |

<details>
<summary>术语速查</summary>

**Source** 是信息入口；**DocumentVersion** 是捕获的具体原件；**Evidence** 是材料对某个判断的限定用途；**Assertion** 是带时间、修订与出处的主张；**Signal** 是有范围的事件或变化；**Question／Thread** 组织研究目的与积累；**Investigation／Run** 记录一次执行；**Harness** 管理模型循环、工具、上下文、预算、恢复与审批；**Read model** 是供界面读取的派生视图，不是另一份可写事实。

</details>

### 0.3 图例与排版约定

图按目的分开：架构图讲责任，DFD 讲数据，ER 图讲关系，时序图讲消息顺序，状态图讲迁移，部署图讲运行位置。Mermaid 用简短标签、低饱和配色和统一字体；不使用彩色装饰表达不存在的可信度。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart LR
    A["现有能力／受限验证"]:::existing --> B["条件、审阅或决定"]:::gate
    B -.-> C["目标／候选／远期"]:::future
    classDef existing fill:#eaf4f0,stroke:#397261,color:#203d34
    classDef gate fill:#fff4dc,stroke:#9a792d,color:#51421f
    classDef future fill:#f2f3f5,stroke:#818a95,color:#38434e,stroke-dasharray:4 3
```

**图 GI-D00｜图例。** 实线是明确的数据／依赖联系，不等于所有功能已上线；虚线表示可选或待接入。颜色不能代替状态文字。图中仅使用本地文字，不嵌入网页脚本或私人资料。渲染依据：[Mermaid 主题](https://mermaid.js.org/config/theming.html)、[ER 语法](https://mermaid.js.org/syntax/entityRelationshipDiagram.html)。

<a id="product"></a>

## 1. 产品、用户与范围

### 1.1 为什么需要这个系统

<a id="product-name"></a>

**产品命名决定（2026-10-30）：用户选择 Orbisarium。** 产品定位仍是面向长期探索的个人智能研究所与多领域统一信息入口；观察、理解、联系、调查和认知积累是其目标，不因新名称收窄为科研论文工具。

现有 GetInformation 是同一项目的工程名与历史称呼，`getinfo`／包名、仓库地址、文件路径、数据标识及契约版本暂时保留；本文沿用这些名称定位代码与原始依据，不表示存在第二套产品。改名不自动批准代码迁移、GitHub／Gitee 仓库重命名、UI／Figma 或 Logo 修改。引文中的口号、中文正式名、功能导航名和视觉方向尚未逐项确认，不随这次名称选择自动冻结。用户选择也不等于商标、域名或应用商店名称可用性已经核验；本轮未进行此类核验。

用户希望只打开一个 App，便能持续关注自己关心的世界，而不必每天在 X、RSS、官方博客、Google Scholar、官方材料、讲座、YouTube、代码和聊天间重复寻找与整理。AI／CS 是首批重点，不是产品边界；医学、生物、金融、政治与政策等可以成为独立关注域，也可以形成交叉问题。覆盖范围取决于获准且实际可获取的来源，不能承诺掌握世界所有信息。

目标闭环：**Observe → Understand → Connect → Judge → Continue**。产物应帮助用户决定读什么、关注谁、调查哪个问题、哪些机会值得继续，而不是用更多摘要、图谱节点或“创新分数”充当研究价值。

首批是个人研究与学习使用；课程协作可复用工程，但本地单用户实现不等于已经有团队账号、RBAC、多人数据库或公开服务。用户学习与推导可以在 ChatGPT Chat／StudyOS 中进行，GetInformation 保存材料版本、证据、研究连续性和成果链接，不吞并所有学习笔记。

**个人研究所是长期能力，统一入口是日常体验。** 系统既应帮助用户知道发生了什么，也应解释哪些变化与其有关、哪些联系值得查证。版本与证据链审计是支撑和试点，不应反过来把整个产品收窄为论文管理、审计工具或单一 Agent Memory 课题。品牌视觉、Logo 和仓库改名不是本轮工作。

### 1.2 系统边界与参与者

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart LR
    U["用户"] -->|"目标、阅读、审阅"| G["GetInformation 研究工作台"]
    S["获准的公开来源"] -->|"页面、元数据、版本"| G
    G -->|"允许的上下文与工具结果"| M["外部模型服务"]
    M -->|"动作建议、草稿"| G
    G -->|"可阅读成果与引用交接"| C["ChatGPT Chat／外部工作区"]
    C -.->|"用户带回的材料或决定"| G
```

**图 GI-D01｜系统上下文，目标范围。** 外部模型不拥有业务数据库；ChatGPT Chat 不与本地状态自动同步。私有来源只有在另行授权的本机路径中使用，不因本图存在就允许外发。

### 1.3 用例与非目标

| 用例 | 用户目标 | 主要成功条件 |
| --- | --- | --- |
| UC-01 阅读并查证 | 导入公开文章、阅读、收藏、批注、回到原文 | 正文与版本对应；失败和缺失可见；重启保留状态。 |
| UC-02 认识研究对象 | 从人物／Lab／作品／概念进入资料与局部关系 | 身份不猜测；关系说明来源、时间和纳入原因。 |
| UC-03 调查并接续 | 探索一个问题，比较材料，保存草稿和待审事项 | 引用可回跳；权限与预算有效；下一轮能使用已保存成果。 |
| UC-04 观察变化 | 从少量获准来源发现真实动态 | 采集状态与事实状态分开；旧材料不冒充今日发布。 |
| UC-05 发现机会 | 从变化、已有问题和约束提出值得调查的联系 | 同时有依据、反证、限制与下一步，允许没有发现。 |
| UC-06 管理个人记忆 | 导入、查看、纠正与撤销兴趣、目标和研究延续信息 | 导入先审阅；来源、推断、时间、作用范围与敏感性可识别。 |
| UC-07 浏览并取材 | 在 App 内查看原站，把选定内容保存为研究材料 | 浏览与入库分开；登录态、正文范围、媒体可用性和权限真实呈现。 |
| UC-08 使用原生 Agent 能力 | 在明确任务与授权工作区内调查、分析、写代码或使用工具 | 真实 runtime 能力逐项验收；不因模型名称或本文件自动获得终端／私有资料权限。 |

不把产品变成通用聊天克隆、无尽书签、论文专用搜索、装饰性全球关系图、无限自动爬虫，或要求每天执行 GPU 实验的流水线。公众号全自动运营是远期设想，不属于核心验收。

<a id="world-entrance"></a>

### 1.4 更新后的完整愿景

> 建设一个能理解用户兴趣与长期目标、汇集多领域信息、提供高质量阅读与主动探索，并允许用户通过代码和原生 Agent 持续扩展能力的个人世界入口。资料、记忆、问题与研究成果由系统长期持有。

以下是用户已明确的方向，不是新架构，也不是宣称已实现：

| 方向 | 对用户的意义 | 不能混淆 |
| --- | --- | --- |
| 多领域统一关注 | 从同一入口认识人物、机构、作品、问题、事件及不同领域的变化 | 统一体验不等于全网无遗漏、每个平台同等可获取。 |
| 广泛积累与精选阅读 | 可收集较多合格材料，主报告精选约 15—20 条；未精选材料仍可查 | 不凑每日数量，不以入库条数代替阅读价值。 |
| 深阅读与解释连续性 | 保留背景、机制、例子、图表、学习路径、原文与不同解释，支持中英对照 | 报告不是采集日志、调试面板或几段模板摘要。 |
| 个人 Memory | 记住获准兴趣、目标、阅读习惯、研究进展、纠正和反馈 | 偏好、个人推断、研究解释与外部事实不是同一种真相。 |
| 原生 Agent 与可扩展能力 | 发挥搜索、文件、代码、分析、工具、Skills、MCP 和长任务能力；可扩展来源与分析方法 | 请求 CPA 模型不自动得到完整 Codex／Claude 运行时；所有能力仍需实际接入与许可。 |
| 内置浏览 | 研究内容、原站、取材和必要的获准网页操作在连续工作区内衔接 | 不是给任意网站套 iframe，也不是默认复制日常 Chrome 登录档案。 |
| 跨领域联系与机会 | 识别需求、能力、政策或资源变化之间值得验证的交叉 | 相似词不证明相同机制；机会候选不是医学、投资或政治因果结论。 |
| 长期探索与自我改进 | 保留否决、失败和纠错；提出有对照的系统优化建议 | 不无人审阅修改自身代码，不强制每条信息执行实验。 |

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    WORLD["多领域来源与世界变化"] --> ENTRY["统一关注入口：获取、精选、阅读、查证"]
    USER["用户的兴趣、目标与明确约束"] --> ENTRY
    ENTRY --> ASSET["长期资料、问题、证据与成果"]
    MEMORY["个人记忆：可查看、纠正、撤销"] -.-> ENTRY
    ASSET -.-> AGENT["原生 Agent：获准后主动探索"]
    AGENT -.-> RESULT["可读研究、联系与机会候选"]
    RESULT --> REVIEW["用户判断、行动与反馈"]
    REVIEW --> ASSET
    REVIEW -.-> MEMORY
```

**图 GI-D25｜愿景关系，不是部署或当前实现图。** 内置浏览是获取与查证入口之一；资料库不是唯一界面，Agent 也不是附属聊天按钮。虚线能力尚需需求细化与实现验证，不自动启用。

### 1.5 主动探索与多领域边界

主动发现的研究对象是“变化如何遇到需求与条件”，不只是寻找相似文章。调查可从用户问题开始，也可从获准关注范围中的新变化开始。Agent 在预算内决定查询、阅读、比较与反证路径，不预先硬编码每次答案或要求固定多专家序列。

共同的解释线索包括：谁在完成什么任务、实际瓶颈是什么、出现何种新能力、在什么条件下有效、哪些资源／制度改变了可行性，以及已有方案为何仍不足。跨域迁移必须检查对象、数据、人群、时间、成本、许可与评价标准。医学证据、金融披露与政治／政策材料保留各自证据口径、司法辖区、版本和观点归属，不能把通用模型的措辞自信当成专业确认。

机会候选应经过已有工作与替代解释搜索，说明为什么现在值得查、支持与反对材料、缺口及最小下一步；未找到先例不能直接证明新颖。负结果和用户拒绝理由仍有价值。潜在历史机遇以当时可知信息提出可复核的前瞻判断，不通过事后挑选成功例子宣称预见能力。

**源码与文档的关系：**本 chat 维护主产品与工程；`software-engineering` 维护课程分析、设计与讲解。代码、领域语义、服务和测试复用同一工程核心，安全同步指定版本并审阅回流，不默认发展两套重复产品。文档可按受众独立组织、编号和排版；同一功能的实现状态与契约不能互相矛盾。课程 TraceReader 名称不自动触发主工程改名或新设计晋级。

<a id="requirements"></a>

## 2. 需求规格与质量边界

以下 `GI-Fxx`／`GI-Nxx` 是本主规格的追踪索引，不新建领域类型，也不替换课程 `WB-*` 编号或冻结契约。每条都有行为与验收边界；“现有”仍需接手者在指定环境复核。阶段见 §16，代码与测试映射见 §14。

<a id="requirements-analysis-start"></a>

### 2.0 当前工作：从愿景进入需求分析

**本轮只整理需求输入，不发布新的 SRS／接口版本，也不按下表直接写代码。** 愿景确定方向；需求分析还要确认实际场景、范围、业务规则和可验收结果。下方功能目录保留已有能力与目标，不能直接视为首版必做清单。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    V["已明确愿景与现有工程"] --> R1["当前：识别用户、场景与问题"]
    R1 --> R2["梳理输入输出、规则与异常"]
    R2 --> R3["确认首版范围、质量与验收"]
    R3 --> G{"需求边界是否得到确认？"}
    G -->|"否：补充依据或选择"| R1
    G -.->|"是：后续任务"| DESIGN["可行性、总体与详细设计"]
    DESIGN -.-> IMPLEMENT["实现、测试、使用反馈与迭代"]
```

**图 GI-D30｜软件工程推进位置。** 已有代码是可复用基线，不从头重写。路线可反馈迭代；本轮停在需求分析输入，浏览器选型、运行权限、数据迁移和产品实现均未启动。图号按新增顺序分配，不表示章节先后或实施优先级。

**利益相关者。** 首要使用者是系统所有者与阅读／研究者；维护者通过代码扩展来源和能力；课程协作者复用安全工程版本并维护独立文档。外部来源、模型和平台是协作系统，不拥有产品状态；Agent 是系统研究参与者，不另获与用户等同的权限。

| 场景 | 输入与用户目标 | 期望输出／成功条件 | 主要例外 |
| --- | --- | --- | --- |
| S-01 打开统一入口 | 用户已选领域／人物／问题，想知道发生什么及与自己何关 | 来源和时间明确的精选内容、完整资料入口、关注覆盖与失败说明；不足不凑数 | 来源未接通、只有旧材料、重复转述、兴趣缺失；探索材料不能被个性化静默排光。 |
| S-02 阅读原站并取材 | 从内容跳到官网／X／讲座等，用户可亲自登录并像正常浏览器一样阅读 | 保留阅读上下文；可见原站身份；Agent 仅在授权后读取／操作；明确保存了全文、选区、图片、媒体元数据还是仅 URL | 登录过期、挑战、加载或媒体失败须可见；可见页面不代表完整入库，用户登录不自动授权 Agent。 |
| S-03 导入与使用个人 Memory | 用户主动提供可取得的记忆或资料，希望减少重复解释 | 导入预览、来源与时间、冲突和敏感项审阅；选定记忆影响后续推荐且可纠正／撤销 | 自动推断与用户确认不混同；格式未知、过期或相互冲突时保持候选。 |
| S-04 Agent 调查与代码分析 | 用户提出任务，或批准关注范围内主动调查 | 自主取证、比较、必要的授权代码／分析、成果与下一步；可取消并回查 | runtime 不支持、权限／预算不足、恶意网页；不得静默换模型、越界执行或直接改事实。 |
| S-05 跨域联系与机会 | 两个领域出现可解释的需求／能力／条件变化 | 有桥接理由、先例、反证、未知项及验证步骤的候选，可保留、拒绝或继续 | 仅共现／相似词、身份不明、不可比人群／法规条件；材料不足可以无机会。 |
| S-06 重返长期研究 | 用户数周后回来，希望恢复理解并检查变化 | 已保存问题、版本、草稿、纠正与未决事项可查；说明新信息影响范围 | 缺失正文、旧观点撤回、记忆失效、原生会话不兼容；产品成果仍可独立读取。 |

这些是待验证使用场景，不是已经执行的用户研究。需求成功应看是否减少遗漏和重复复核、提高理解与有依据的行动，而非只计抓取条数、图节点或报告长度。具体性能、质量和成本阈值在代表场景与参考环境确定后协商，不由文档任意填值。

**本轮已确定：**多领域与统一入口是产品方向；个人 Memory 与内置浏览是目标能力；原生 Agent 应保留可扩展空间；源码共用、文档可独立；首轮继续本地、无新采集／模型／调度／云开销。

**RA-01 已由用户确认（2026-10-30）：首版需要能登录 X 等网站，像正常浏览器一样阅读，并允许 Agent 在用户授权后读取和操作。** 这是功能需求确认，不是批准当前立即登录、连接账号、运行 Agent 或扩大现有权限。技术宿主、引擎、界面布局和具体授权规则均未选定。

**RA-02 已部分确认（2026-10-30）：首轮以 AI／CS 为重点，以每天打开 Orbisarium 的完整使用流程为需求分析主线；多领域愿景不收窄。** 这是首轮验证范围，不是把领域类型、对象或来源限制为 AI／CS；相关的跨域材料仍可作为背景、反证或机会线索。时间窗口、简报深度与 Agent 具体权限尚未全部确认。

**RA-02 时间偏好已确认：优先补读自上次打开以来的重要变化，同时单独标出今日内容；未读和新发布必须区分。** 今日继续采用 Asia/Shanghai 自然日，补读范围不因此被截成当天。确认此阅读规则不代表提前准备、刷新频率、后台运行或费用已经获准。

**RA-02 准备体验与内容方向已确认：采用 C，先读已完成简报、再按授权补新，更新不打断阅读；简报可以作为 Timeline 的“详细放大”版。** 这是同一批动态的不同阅读深度，不是单纯放大字号，也不要求另建脱离 Timeline 的日报系统。预先详细展开哪些动态、何时准备和具体操作方式仍待细化。

**需求分析接下来逐项确认，不一次问完：**

| 编号 | 待确认边界 | 未确认前的处理 |
| --- | --- | --- |
| RA-01〔已确认〕 | 首版支持用户登录 X 等网站并正常阅读；Agent 经授权后可读取和操作 | 当前仅记录需求；不读取账号／Cookie，不实施网页操作，不用 iframe 原型冒充已交付浏览器。 |
| RA-02〔部分确认〕 | 已确定 AI／CS、补读／今日／未读语义、C 默认体验与 Timeline 详细放大方向；预先展开范围、具体准备时机、长期缺席和深查边界待细化 | 不把阅读体验批准当调度许可，不默认全量深度分析，不清空未读或凑满条数。 |
| RA-03 | Memory 首次导入采用用户整理文本、可取得的导出包还是指定聊天材料？ | 不假定存在完整官方导出／同步 API；不自动扫描私人聊天与本机记忆目录。 |
| RA-04 | 原生 Agent 的首批工作区、可用动作、网页授权粒度与有效期、付费／时间额度是什么？ | 当前权限保持不变；写代码、命令、网页读取／操作及外发分别授权；不推定一次允许代表永久访问全部标签。 |
| RA-05 | 多领域大图的距离首先表达关系跳数、研究相关性还是其他可解释尺度？ | 保留候选语义；不把物理布局距离当证据强度，不改 Approved Figma。 |

RA-01 的方向与 RA-02 的首轮重点／主线已确认，不重复询问这两项。接下来逐步明确日常任务的输入 → 输出 → 权限／规则 → 质量／异常 → 验收 → 范围，再进入后续设计；不为了文档完整把未决问题自动冻结成工程决定。

<a id="daily-use-requirements"></a>

#### 2.0.1 日常完整流程：需求工作稿 UC-DAY-01

**已确认：**个人使用者、AI／CS 首轮重点、日常打开主线、登录浏览与授权 Agent 方向。**以下流程、权限分组和验收候选是供逐步讨论的建议，不是已经批准的全量首版清单。** 不安排采集／模型运行，不确定界面布局，也不选择技术。

**用户要完成的任务：**每天从一个入口知道哪些变化值得关注，选取有价值的内容理解和查证，需要时交给 Agent 调查，最后留下可在以后继续使用的材料、判断与问题；并非每天必须读完固定数量或完成一次深度研究。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    OPEN["打开：内容、时效与覆盖"] --> OVERVIEW["Timeline：扫读重要变化"]
    OVERVIEW --> CHOOSE["选择事件、对象或问题"]
    CHOOSE --> READ["详细展开与查证原文"]
    READ --> NEED{"是否交给 Agent 深查？"}
    NEED -->|"否"| KEEP["收藏、批注或继续阅读"]
    NEED -.->|"是：先确认任务与授权"| INVEST["调查、比较、反证与引用"]
    INVEST --> RESULT["可读解释、联系与机会候选"]
    RESULT --> REVIEW["保留、拒绝或提出后续问题"]
    REVIEW --> RESUME["下次接续：状态与版本"]
    KEEP --> RESUME
```

**图 GI-D31｜日常用户任务工作稿，不是页面设计或执行计划。** Timeline 与简报对应同一动态的不同阅读深度，不是两套事实；用户可以只读，不必每次启动 Agent。资料保存、个人 Memory 与正式事实是不同状态；本图不启用后台调度或新执行。

| 阶段 | 主要输入 | 用户应获得的输出 | Agent／系统边界与异常 |
| --- | --- | --- | --- |
| 1. 打开与了解覆盖 | 关注对象／主题、已完成的材料与分析、来源最近成功／失败时间、上次阅读状态 | 按已确认 C 先展示最近已完成内容、截止时间与覆盖缺口；没有新内容也能读旧资料 | 按授权补新且不打断阅读；具体准备时机仍待确认，旧结果不装成今日，失败不清空已有内容。 |
| 2. 浏览并选择 | 合格动态、来源角色、与关注问题的关联、重复／更正信息 | 精选、完整动态入口、推荐理由和可打开的对象／来源；15—20 条是既有阅读目标，不是凑数配额 | 在获准来源与预算内可建议自动去重、分类和精选；不把未精选资料删除，不用热度直接证明研究价值。 |
| 3. 阅读与核对 | 选定事件、原始材料版本、已有解释与证据 | 背景、关键事实和出处；需要时进入原站登录阅读，回到 App 后不丢位置；双语／详细说明保持原文关联 | 未解析全文、视频无字幕或登录失效要说明；网页能看、Agent 已读、正文已保存分别记录。 |
| 4. 授权深查 | 用户问题、选定材料、获准 Library／Memory、站点／工具和预算范围 | Agent 的任务范围与可见进度，可暂停／取消；材料比较、先例和反证进入可读草稿 | 登录不等于 Agent 获准；允许某页不自动扩展到账号私信或全部历史；超范围、超限或失效时停止受影响动作。 |
| 5. 判断与保留 | 带引用的解释、相关对象／问题、机会候选、未知项 | 用户能决定哪些值得保存／继续；原文、分析、候选与正式记录可区分 | 保存资料／草稿与批准正式关系、身份或问题不同；跨领域联系有桥接理由与反例，不冒充已证创新。 |
| 6. 离开与接续 | 阅读位置、收藏、笔记、调查状态、用户明确反馈 | 下次能恢复上下文，知道哪些变化新增、哪些判断已更正、哪些任务未完成 | 既有持久成果不依赖原生会话仍有效；一次点击／停留不自动变成用户长期兴趣事实或新的 Memory。 |

#### 2.0.2 先明确输入，不要求用户每天重新配置

| 输入类别 | 在日常流程中的用途 | 必须说明的边界 |
| --- | --- | --- |
| 关注范围 | AI／CS 首轮主题、人物、Lab、团队、作品和开放问题，决定覆盖与精选重点 | 复用既有名册和来源候选；目录存在不等于已跟踪成功。域外相关证据不因首轮重点而排除。 |
| 新材料与来源状态 | 获准官网、X、RSS、论文、代码、讲座等提供变化线索 | 每项有来源、可取得的发布时间、获取时间和可用范围；没有正文与来源失败不能伪装成无动态。 |
| 已有 Library 与研究状态 | 为新变化提供背景、已读内容、历史问题和反证 | 旧解释仍可能错误；历史证据不能当作新发布；使用准确版本和关系状态。 |
| 用户明确的 Memory／约束 | 调整关注重点、理解深度及机会适配 | 只使用获准范围，缺失可正常工作；个人 Memory 仍待实现，不能以隐藏推断补造个人能力或目标。 |
| 时间与阅读进度 | 优先补读自上次打开以来的重要变化，今日单独标明，未读与新发布分别判断 | “今日”保持 Asia/Shanghai 自然日口径。发布、发现、获取和简报覆盖截止时间分开；长时间缺席、首次使用与更新频率待细化。 |

#### 2.0.3 Agent 权限分组建议：不把每个动作都变成审批，也不默认接管账号

| 动作类别 | 建议的授权方式 | 不自动包含 |
| --- | --- | --- |
| 获取获准公开材料、去重、读取 Library、整理精选和草稿 | 可在事先批准的任务／来源、工具、预算与数据范围内连续执行，不必每条文章再点确认 | 新增永久订阅、扩大范围、无限调度或直接写正式事实。 |
| 读取登录页面、展开回复、搜索、翻页、跟随链接 | 用户授予范围清楚的浏览／调查权限，可撤销；按站点／页面／任务的粒度与时效待确认 | 仅因浏览器已登录就读取私信、无关标签、密码、Cookie 或全部历史。 |
| 将内容交给外部模型／工具处理 | 与浏览操作分开明确允许的数据与提供者范围 | 可见页面不代表允许外发私人内容；账号凭据不是研究上下文。 |
| 发帖、私信、关注／点赞、提交表单、上传／下载等 | 逐类决定是否纳入首版及确认方式；当前不推定已批准 | 普通读取授权不能变成对外动作许可；取消不能承诺撤销站点已生效的动作。 |
| 保存资料／草稿与更改正式知识 | 获准范围内可以自动保存材料和草稿；正式事实、身份、关系和问题沿用准确载荷审阅 | 保存文件不等于主张成立，机会候选不等于事实晋级。 |
| 形成或使用个人 Memory | 显示来源、用途和纠正／撤销入口；新推断先可审查 | 不将普通浏览记录自动转成已确认个人事实，不向未获准提供者发送私人记忆。 |

此表不是当前权限配置，也不解除禁止新原生会话的限制。后续要在主场景中确定可持续授权的范围，避免要求每次点击都批准而破坏阅读，也避免一次同意变成无限授权。

#### 2.0.4 验收候选：证明用户任务，不只证明接口成功

| 候选 ID | 可观察的通过条件 | 不能据此宣称 |
| --- | --- | --- |
| AC-DAY-01 打开 | 在有资料、无新增、只有旧资料和来源失败情况下，均能辨认内容截止时间、来源状态并进入可读材料 | 全网覆盖、实时监控或后台任务已经启用。 |
| AC-DAY-02 精选 | 可解释为什么选入一条；不足不凑数；未精选的合格动态仍可找到；同事件来源未丢失 | 每天固定数量就是高质量。 |
| AC-DAY-03 原站 | 用户能登录 X 等来源并阅读；可在事件、原站、证据与对象间返回而不丢上下文 | 所有站点永远兼容，或页面可见即成功保存全文。 |
| AC-DAY-04 授权 | 未授权 Agent 不访问登录内容；授权后仅做获准任务，撤销／过期／超限后停止后续越界动作；取消后能查已保存结果 | 授权读取即允许对外写入、外发数据或扩大账号范围。 |
| AC-DAY-05 成果 | 用户能回查准确来源版本，分辨陈述／解释／机会假设，看到反证与未知项，并决定保留或继续；无价值结果可以如实记录 | 模型完成、引用存在或图谱连线就证明科学发现。 |
| AC-DAY-06 接续 | 重启后保留阅读与研究状态；旧分析／译文版本失配可辨；未批准提案不改变正式事实 | 原生 thread 永远可恢复，或个人 Memory／完整监测已实现。 |
| AC-DAY-07 时间口径 | 三天后回来能先找到期间的重要变化并辨认今日；已读新发布、未读旧材料、后补获的历史材料和重要更正可区分 | 第一次发现或抓取成功等于新发布，或进入首页就已读全部内容。 |
| AC-DAY-08 更新失败与阅读 | 候选：新简报未完成或更新失败时仍可读上一份；新材料到达不静默替换正在读的版本，补充和更正有明确说明 | 本轮已决定自动更新、后台常驻、具体界面或通知频率。 |

这些尚未执行，也不是新增测试代码或最终承诺的性能指标。时间偏好已有明确决定，来源与数据许可、准备时机、运行预算及代表样本仍需细化，再形成可执行用例。接下来讨论简报如何准备和更新，不重复询问补读还是当天。

#### 2.0.5 已确认的时间语义与边界

| 概念 | 用户应能辨认什么 | 防止的误解 |
| --- | --- | --- |
| 补读 | 自上次打开以来值得注意的重要变化，允许跨自然日；重要变化也包括有依据的更正／撤回，不只限首次发布 | 不是全部未读的同义词，也不要求每条历史补获材料冒充期间新发生。 |
| 今日 | 可靠发布时间属于当前 Asia/Shanghai 自然日；没有可靠时间则明示未知／获取时间 | 既可属于补读，也可已读；当天抓取到旧文不是今日发布。 |
| 新发布 | 来源在相关时间范围新发布的内容，保留可靠时间及其依据 | 不等于刚收录、刚出现在推荐中或用户没看过。 |
| 未读 | 用户对相应内容尚未完成阅读；与发布时间独立，具体已读触发方式待细化 | 打开首页、看到标题或生成新简报不自动将全部内容标已读；已读旧版也不等于看过后续更正。 |
| 新发现／补获 | 本次才找到的材料或迟到的来源观察，保留实际发布、发现／获取和可用性信息 | 可解释其现在的价值，但不能借新收录重置原文日期。 |

“今日”是独立标识，不是要求复制一份内容或另建事实库；具体展示仍遵守 Approved Figma。补读锚点与每份简报的实际覆盖截止时间也应可区分：不能仅因打开 App 就宣称期间全部收集／阅读完毕。新使用期间到达的材料、晚到资料与被遗漏的重要更正仍需有继续可见的路径，不能因锚点前移而悄悄消失。首次使用没有上次打开记录时不补造日期；长期缺席的精选上限与完整历史入口待确认。

<a id="briefing-preparation"></a>

#### 2.0.6 简报准备与更新：C 默认体验已确认

这里讨论用户何时拿到可读内容、如何知道更新和缺口，不讨论后台进程、引擎或接口。**用户已选 C；保留下表说明比较与取舍，A／B 不再是待选择的默认方案。选择 C 不等于批准调度、具体频率或真实模型执行。**

| 方案 | 用户体验 | 取舍 |
| --- | --- | --- |
| A. 打开前准备 | 在事先获准且执行环境可用时整理，打开即可读；显示真实截止时间 | 需明确何时准备、来源／预算与不可运行时的行为；不能保证用户离线／环境停机期间已取得新信息。 |
| B. 打开后整理 | 打开或主动刷新后才收集／分析，已有资料继续可读 | 新结果需要等待；没有等待过程、失败和完成范围说明就会让用户误以为已更新。 |
| C. 已完成简报先读，再补充〔已选〕 | 打开先呈现最近已完成内容和截止时间；按获准策略准备／检查新材料，新结果就绪后提示用户采用 | 兼顾立即可读与后续更新，但仍需确认准备时机、刷新权限与预算；不能每次小变化都重写正文。 |

<a id="timeline-briefing"></a>

**简报与 Timeline 的内容关系：**用户提出的“详细放大”首先表示阅读深度，不在此决定新页面、字号、面板或导航。

| 阅读尺度 | 内容作用 | 共同依据与边界 |
| --- | --- | --- |
| Timeline 扫读 | 辨认事件、时间、人物／机构、来源、简要意义与阅读状态，选择值得看什么 | 同一事件可以关联多个原始来源；原始帖子与合并事件不冒充一对一关系。 |
| 简报详细阅读 | 把同一批重要动态展开为完整背景、原文关键内容、机制与有依据的分析；相关人物／作品、图表与限制按内容需要出现 | 每项能对应到 Timeline 的事件／材料及确切来源版本；事实、解释和机会候选分开。不是另写一份无对应关系的摘要，也不把所有内容强制套同一长模板。 |
| 进一步调查 | 用户提出具体问题后，继续比较更多材料、反证与潜在联系 | 日常详细阅读不等于已经执行开放式深查；进一步调查另有任务、权限、预算与成果状态。 |

同一事件的身份、来源版本、收藏、批注与阅读连续性应保持可追踪，不因换成详细阅读就复制第二份领域事实。不同阅读深度可以有各自进度，打开 Timeline 不能冒充读完详细内容；具体已读触发仍待细化。条目展开、连续详读或 Reader 切换等交互尚未确认，Approved Figma 不变。这是目标内容映射，不宣称现有所有采集和研究读取路径已经全库统一，也不新增契约或强制数据库合并。

已选 C 的流程方向如下；具体准备范围、授权、提示和采用更新的操作仍待细化。各步是行为与质量门，不是新增持久化类型、冻结状态枚举或固定 Agent 工具顺序。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    OLD["最近已完成简报"] --> READ["先读：截止时间与覆盖说明"]
    PERMIT["获准来源、时机、范围与预算"] -.-> PREP["新材料：核对、去重与比较"]
    PREP --> DRAFT["组织补读、今日与相关解释"]
    DRAFT --> CHECK{"引用与状态检查可交付？"}
    CHECK -->|"否：保留旧稿"| GAP["显示失败、缺口或整理中"]
    GAP --> READ
    CHECK -.->|"是：新结果就绪"| READY["提示新增与更正，不替换正文"]
    READ --> CONTINUE["继续当前阅读"]
    READY --> CHOICE{"用户采用更新？"}
    CHOICE -->|"暂不"| CONTINUE
    CHOICE -.->|"采用"| NEXT["保留上下文，读取新结果"]
```

**图 GI-D32｜已选 C 的流程方向，具体运行规则仍待细化。** 既有成果可读与新整理能否执行分开；本图不是后台调度批准，不新增前端按钮或弹窗。用户采纳更新不等于同意事实晋级。

| 环节 | 建议输入／输出 | 必须可见的例外 |
| --- | --- | --- |
| 准备范围 | 关注对象、上次打开、原文时间／版本、来源成功／失败、获准 Library／Memory → 实际补读窗口与材料集 | 没有上次记录、未知发布时间、登录失效、来源不可达与运行环境不可用。 |
| 整理与分析 | 合格材料、旧问题与反证 → 去重事件、精选理由、可读解释及必要的待查项 | 摘要／搜索片段不能冒充全文；模型不可用可保留材料并标未分析，不假造完整简报。 |
| 可读结果 | 已保存草稿及引用检查 → 明确截止时间、来源覆盖、分析状态和限制的可读简报 | 只覆盖部分来源可明确标注部分完成；“整理结束”不等于没有遗漏或全部论证成立。 |
| 打开与继续更新 | 最近已完成结果、新材料／更正 → 可继续读的正文与明确更新说明 | 不自动重排正在看的条目、不丢阅读位置；重要更正保留来源和影响说明，不静默覆盖原结论。 |
| 失败、重试与取消 | 已有可读结果及任务状态 → 保留成果，说明失败／中断范围 | 不先清空旧结果；重试不重复收录或自动重复外部动作；没有预算／运行许可时不启动。 |

准备简报可以使用已获准范围内的自动整理，不要求每条材料逐次审批；登录态来源、外部模型数据范围、进一步网页操作和正式事实变更仍分别受控。获准频率、运行时机、长期缺席的积压处理与重要更正提醒方式后续逐项确认。**默认体验已确定，下一步讨论预先完成详细阅读的范围：例如精选约 15—20 条优先详细整理，其余保留可查的基本信息并按需深入。这一分层是待确认建议，不默认所有材料都完成同等深度分析。**

### 2.1 功能需求

| ID | 需求与验收边界 | 状态／阶段 |
| --- | --- | --- |
| GI-F01 | 维护对象与来源矩阵；区分官网、本人、成员、提及及发现线索；每个缺失渠道有说明。 | 现有目录与治理基础；持续整合目标 M2／M4 |
| GI-F02 | 导入获准 HTTP(S) 材料，区分正常正文、仅摘要、受限、空白和失败；无效页面不计成功。 | 现有／M1 复核 |
| GI-F03 | 保存原始版本、清洗表示、哈希、时间和出处；同内容去重，变更保留版本。 | 现有／M1 |
| GI-F04 | Stream 搜索、Focus、All／Unread／Saved 和选择恢复；历史资料不包装为今日。 | 现有／M1 |
| GI-F05 | Reader 区分原文、摘录、已有分析、缺失正文；连续阅读不被辅助面板打断。 | 现有／M1 |
| GI-F06 | 高亮、笔记、收藏和阅读位置持久化；旧版本不盲迁，跨块选区首版拒绝。 | 现有／M1 |
| GI-F07 | Library 浏览人物、机构、具体团队、作品与概念；同名不自动合并，推荐作品不冒充作者作品。 | 现有子集；更完整整合 M2 |
| GI-F08 | 搜索分 Matches／Related／Mentioned in，返回类型、匹配理由、字段、动作和必要片段。 | 现有读取契约与实现／M1 |
| GI-F09 | 局部关系分 Core／Network／Context／History，逐项解释纳入依据，默认排除弱或未验证邻居。 | 现有子集／M1 |
| GI-F10 | 事实保留时间精度、freshness、修订／纠正／撤回／替代；历史任职不变为当前任职。 | 现有适配与离线闭环；运行整合 M2 |
| GI-F11 | 引文绑定确切版本和表示，能回查支持／反对／限定对象；不存在的引文拒绝。 | 现有／M1—M2 |
| GI-F12 | 持久任务可观察、取消、失败重试与中断恢复；重复请求不重复启动同一活动任务。 | 现有路径；完整验收 M2 |
| GI-F13 | Agent 自主选择获准工具完成调查；App 与 Agent 共享服务；模型不可用时已有阅读仍可用。 | 有工具与历史试点；独立运行 M3 |
| GI-F14 | 草稿区分来源陈述、解释和假设；引用存在不代表解释正确；失败时保留已保存成果。 | 有实现／M2—M3 |
| GI-F15 | 正式问题、事实与关系的变更先审阅；确认绑定准确载荷，过期／重复批准失败。 | 有实现；用户闭环 M2 |
| GI-F16 | Question 有稳定 ID、修订、候选答案、reframe 和下一步；Thread 可跨多个对象。 | 离线及服务实现；真实任务覆盖 M2 |
| GI-F17 | Continue 复用持久研究成果，原生会话仅兼容时复用；不静默新建会话绕过检查。 | 当前 Codex 路径有限验证；可替换运行 M3 |
| GI-F18 | 从材料发现新人物／来源候选，保存身份依据；不直接激活订阅或晋级关系。 | Collector 基础；产品整合 M4 |
| GI-F19 | 低频追踪少量目标，显示来源健康、覆盖、最近成功和失败分母，再考虑 18 人物／22 Lab 等扩展。 | 目标 M4；调度须单独批准 |
| GI-F20 | 主报告可精选约 15—20 条，未入选的合格材料仍可检索；不足时如实说明，不凑数。 | 稳定报告闭环目标 M5 |
| GI-F21 | 研究联系与机会说明新变化、已有工作、个人已明确目标、反证、限制及下一步。 | 有提案基础；日用价值评价 M5 |
| GI-F22 | 模块级中英切换保留原文和技术名词，译文预生成且与源版本绑定；失配不得展示旧译文。 | 历史报告有尝试；新工作台目标 M5 |
| GI-F23 | 阅读主题、展开块与附件展示尊重已批准视觉；主题切换不改变事实、引用或阅读位置。 | 部分历史实现；新工作台范围待视觉确认 |
| GI-F24 | 可用的图片、图表、视频／播客入口保留 URL 和出处；元数据、下载、转录和完整媒体分别计量。 | 图片／元数据有基础；媒体阅读 M5 |
| GI-F25 | 跟踪岗位、实习、PhD／研究生招生、比赛与会议，保留官方来源、日期、时区、资格及未知项。 | 目标 M5；不能从职位直接证明技术路线 |
| GI-F26 | 招生发现以 CS／AI 相关学者团队为主，排名只作发现入口；比赛覆盖算法、AI、Infra、开发与研究。 | 目标 M5；榜单版本和个人时间目标需确认 |
| GI-F27 | 可查看、纠正、撤销允许保存的兴趣、目标、阅读偏好、研究延续与反馈记忆；与外部事实分开。 | 已确认目标；作用范围、删除传播与备份策略待需求细化 |
| GI-F28 | 检索增强须保留权限、版本及片段；关键词／向量／混合方案通过同任务比较，不预先指定向量库。 | 现有关键词／证据基础；增强候选 M5 |
| GI-F29 | 反馈可形成系统改进提案，先评价与审阅；不无人审查修改自身代码或事实。 | 候选 M5 |
| GI-F30 | Jev-like 动作决策器可关闭、可对照，固定任务／工具／模型／预算，负结果同样有效。 | 隔离实验 M6，不阻塞主产品 |
| GI-F31 | 可导出 Markdown 研究交接与必要引用；项目／Notebook 组织未来成果时复用对象，不复制事实库。 | Markdown 交接现有；组织增强 M5 |
| GI-F32 | 私有 GitHub 为完整主工程，Gitee 有可运行课程代码并可回流贡献；源码同步不携带私有运行状态。 | 交付目标 M1／M5；尚未完成同步 |
| GI-F33 | 备份、恢复、迁移与部署有单独证据；远程／Sites 部署不隐含本地 Python 和 SQLite 已迁移。 | 本地恢复有记录；跨环境发布待评估 |
| GI-F34 | 未来 GPU／SSH 复现实验接口保留输入、代码／数据版本、资源预算、结果回收与人工审阅边界。 | 远期预留 M6；不复活旧强制实验链 |
| GI-F35 | 统一承接 AI／CS、医学、生物、金融、政治／政策等多领域关注；来源覆盖、资料积累与个性化精选可解释。 | 首轮 AI／CS 已确认；具体对象、来源与时效待细化，不等于立即全量接入 |
| GI-F36 | 关注库与已收录全库使用同一对象身份的不同视图；支持领域／问题中心与局部展开，逐项解释关联及距离。 | 新目标；圆环／太阳系仅为视觉候选，未改契约或 Figma |
| GI-F37 | 导入用户主动提供或授权取得的 ChatGPT 等记忆材料；先预览、去重、冲突与敏感性审阅，再选定保存。 | 新目标；无自动互通／全量导出保证，不导入真实私人材料 |
| GI-F38 | 复用 Codex／Claude 等实际原生 runtime／harness，在授权工作区使用其可用搜索、文件、代码、工具和接续能力。 | 新目标；逐能力验收，非 CPA 模型调用自动继承；现行执行限制不变 |
| GI-F39 | 首版内置研究浏览支持用户登录 X 等网站并正常阅读；原站导航、必要标签、选区／附件取材与回跳；Agent 在授权后读取和操作。 | 登录与授权 Agent 方向已确认；具体范围及授权规则待细化，宿主／引擎未选，无浏览器实现 |
| GI-F40 | 面向用户的报告保持解释连续性：背景、机制、具体例子、读图、限制和来源按内容展开；正文与工程过程分开。 | 已确认内容目标；先以真实草稿做样稿验收，不宣称自动写作已完成 |

### 2.2 质量要求与可检验场景

| ID | 要求 | 检验方式与不能越过的边界 |
| --- | --- | --- |
| GI-N01 | 可追溯与诚实 | 草稿中的引用均能解析到声明的版本／出处；缺失、摘要与 source-bound 明示，不伪造“已核验”。 |
| GI-N02 | 一致性与持久化 | 重启保留批注／草稿；失败写入不留下被宣称成功的副作用；测试版本变化和并发。 |
| GI-N03 | 最小权限与隐私 | 本机同源写保护、公开来源限制、准确审批；注入、危险 URL、私有材料外发默认拒绝。 |
| GI-N04 | 可恢复与可取消 | 中断不丢已有成果；不自动重放未确认写入；原生历史不兼容时提供明确交接。 |
| GI-N05 | 可理解与可访问 | 不仅靠颜色；键盘、窄屏、缺失与错误状态可用；图只是辅助，正文和表格可独立阅读。 |
| GI-N06 | 预算与成本 | 有调用／时间／抓取限制，失败调用计入；未知费用保持未知，SDK token 不等于账单。 |
| GI-N07 | 性能与可观察性 | 区分本地读取、外网、模型时延，固定设备和规模再给 P95；历史超时修复不等于所有规模均达标。 |
| GI-N08 | 可维护与可替换 | 模型／采集／检索经适配边界接入；契约兼容检查；不为插件化引入第二套业务逻辑。 |
| GI-N09 | 可持有与可复现 | 指定提交、依赖、样例、原文对象及恢复边界；无私人备份也能复现安全测试，不能声称恢复了不可取得的资料。 |

课程稿中的定量质量目标仍是输入建议，不自动成为已批准 SLA。后续若采用千级文档查询 P95 等指标，必须先固定设备、冷／暖状态、样本和计量范围；不能把网络或模型时间混入后再选择性报告。

<a id="architecture"></a>

## 3. 总体设计：上下文、模块和依赖

### 3.1 逻辑架构

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    UI["Workbench：Stream / Library / Reader / Context"] --> API["FastAPI：读取与明确命令"]
    API --> WB["Workbench 服务与任务"]
    API --> APP["ResearchApplication"]
    RUN["隔离执行器：当前默认不启用"] -.-> TOOLS["ResearchTools / InvestigationTools"]
    TOOLS --> APP
    TOOLS --> MAT["WorkspaceResearch 材料桥"]
    MAT --> WB
    MAT --> APP
    WB --> DOC["DocumentRepository"]
    WB --> DB["SQLite 工作状态"]
    APP --> J["Dossier / journal"]
    J --> DB
    DOC --> OBJ["原始对象与清洗表示文件"]
    COL["受限采集传输"] --> MAT
```

**图 GI-D02｜现有逻辑架构。** 普通导入也可直接经过 Workbench 入库，不强制先走调查桥。研究查询与工作台查询有不同入口；不能把此图解释成所有数据已合成同一事实投影。

系统更接近模块化单体加隔离 Worker。依赖方向是 UI／工具调用应用能力，应用通过既有存储操作资料；模型供应商类型不应进入领域契约。API 和 AI 工具不互相调用来模拟业务层，Agent 也不直接执行 SQL、私有文件读取或任意终端。

### 3.2 模块定位与复用

| 模块 | 路径 | 责任与接续原则 |
| --- | --- | --- |
| 产品界面 | [App](../../webui/src/app/App.tsx)、[研究 Library](../../webui/src/features/library/ResearchLibraryWorkspace.tsx) | 保留已批准的 pane、交互和真实数据状态，不整体导入 Make 演示。 |
| Workbench API／状态 | [app.py](../../src/getinfo/workbench/app.py)、[store.py](../../src/getinfo/workbench/store.py)、[jobs.py](../../src/getinfo/workbench/jobs.py) | 阅读、批注、来源、任务、持久化与重试。 |
| 共享研究业务 | [research.py](../../src/getinfo/application/research.py)、[contracts.py](../../src/getinfo/application/contracts.py) | 读取、草稿、提案和准确内容审批；不新建平行业务。 |
| 研究读取与历史 | [read.py](../../src/getinfo/research_slice/read.py)、[service.py](../../src/getinfo/research_slice/service.py)、[journal.py](../../src/getinfo/research_slice/journal.py) | 冻结 DTO、时间事实、修订、问题与线程适配。 |
| 工具／模型边界 | [ResearchTools](../../src/getinfo/ai_tools/research.py)、[SDK](../../src/getinfo/ai_tools/sdk_agent.py)、[CPA](../../src/getinfo/ai_tools/cpa_runtime.py) | 固定工具目录、参数校验、审计、预算、模型协议与错误。 |
| 调查 | [管理](../../src/getinfo/discovery/investigations.py)、[材料](../../src/getinfo/discovery/materials.py)、[Runner](../../src/getinfo/discovery/runner.py)、[Session](../../src/getinfo/discovery/sessions.py) | 持久目标、来源、引用、草稿、取消和受控接续。 |
| 来源版本 | [repository.py](../../src/getinfo/source_documents/repository.py)、[versioning.py](../../src/getinfo/source_documents/versioning.py) | 原件、表示、锚点、哈希、权限与可读状态。 |
| 采集 | [Workbench ingest](../../src/getinfo/workbench/ingest.py)、[network](../../src/getinfo/workbench/network.py)、[Collector 专题](openai-source-expansion-v0.2.md) | 公共传输、正文质量、渠道适配、覆盖与来源身份。 |
| 安装与演进 | [core.py](../../src/getinfo/core.py)、[安装器](../../scripts/install_lean_core.py)、[迁移](../../src/getinfo/storage/migration_runner.py) | 安装后读取／交接、静态资源及 SQL 包装，不启用旧实验路由。 |

旧 Azure、专家链和实验模块仍在代码库，部分用于兼容回归，不属于默认架构。不能按目录名一概删除；也不能因它们存在就把它们加入新的基本依赖。

<a id="dataflow"></a>

## 4. 数据流设计：不是执行流程图

DFD 使用外部实体、处理、数据存储和具名数据流。下面用矩形表现参与者、圆角处理表示转换、圆柱表示数据存储，仅为 Mermaid 的可读近似，不宣称是严格的某一种教材符号规范。箭头名称是数据，不是 if／else 或调用控制。

### 4.1 上下文 DFD

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart LR
    U["用户"] -->|"目标、链接、阅读修改、审阅决定"| P0("P0 研究工作台")
    P0 -->|"阅读内容、状态、草稿与提案、交接成果"| U
    P0 -->|"获准的资料请求"| W["公开来源"]
    W -->|"页面、元数据或访问错误"| P0
    P0 -->|"允许的任务上下文与工具结果"| M["模型服务"]
    M -->|"结构化动作建议或回答"| P0
```

**图 GI-D03｜上下文 DFD。** P0 包括 App、后端和获准的 Agent 执行，不把模型建议当成正式事实写入。

### 4.2 0 层 DFD

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    U1["用户：获取"] -->|"来源链接"| P1("P1 受控获取")
    P1 -->|"资料请求"| W["公开来源"]
    W -->|"页面／元数据／访问错误"| P1
    P1 -->|"任务状态"| U1
    P1 -->|"原文、版本、捕获结果"| D1[("D1 来源与版本")]
    U2["用户：阅读"] -->|"阅读修改"| P2("P2 阅读与组织")
    D1 -->|"正文与出处"| P2
    P2 -->|"内容与阅读状态"| U2
    P2 -->|"批注／收藏／位置"| D2[("D2 阅读状态")]
    D2 -->|"已保存状态"| P2
    U3["用户：调查"] -->|"研究目标"| P3("P3 调查与解释")
    D1 -->|"来源材料"| P3
    D3[("D3 研究记录与审计")] -->|"已有成果与依据"| P3
    P3 -->|"允许的上下文／工具结果"| M["模型服务"]
    M -->|"动作建议／回答"| P3
    P3 -->|"来源发现请求"| P1
    P3 -->|"草稿／提案／运行记录"| D3
    P3 -->|"草稿／提案／状态"| U3
    U4["用户：审阅"] -->|"审阅决定"| P4("P4 审阅与交接")
    D3 -->|"准确提案与成果"| P4
    P4 -->|"审阅与修订记录"| D3
    P4 -->|"交接成果／审阅状态"| U4
```

**图 GI-D04｜0 层数据加工。** 为减少交叉线，同一用户按获取／阅读／调查／审阅重复绘制，并非四种账号。与上下文图的用户／来源／模型输入输出保持对应；D1—D3 是逻辑存储，不声称对应三张表或三台服务器。P3、P4 包含目标能力，当前执行限制见进度页。

### 4.3 获取处理的分解

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    I["用户／调查的来源请求"] -->|"URL 与允许范围"| P11("P1.1 校验并建任务")
    P11 -->|"待处理任务"| J[("任务存储")]
    J -->|"获准任务参数"| P12("P1.2 公共传输")
    P12 -->|"获准的资料请求"| W["公开来源"]
    W -->|"页面、元数据或访问错误"| P12
    P12 -->|"响应与接收信息"| P13("P1.3 质量与正文处理")
    P13 -->|"可用原件、正文与元数据"| P14("P1.4 版本与去重")
    P14 -->|"原文、版本及捕获结果"| D1[("D1 来源与版本")]
    P11 -->|"校验错误／排队状态"| O["任务状态输出"]
    P13 -->|"失败／受限说明"| O
    P14 -->|"新增／更新／重复结果"| O
```

**图 GI-D05｜P1 的数据分解。** 质量失败不会产生“全文已获取”；抓取状态不是研究核验状态。执行顺序、并发和取消另见 §7，而非从 DFD 箭头推导。

<a id="data-model"></a>

## 5. 数据设计与字典

### 5.1 概念关系：两个研究主轴

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    E["对象：人物／Lab／作品／概念"] -->|"被观察或参与"| S["Signal／材料"]
    S -->|"由确切版本支持"| V["DocumentVersion"]
    V -->|"定位片段"| EV["Evidence"]
    EV -->|"支持、反对或限定"| A["主张／候选答案／假设"]
    A -->|"回应特定修订"| Q["ResearchQuestion"]
    Q -->|"参与研究范围"| T["ResearchThread"]
    T -->|"跨对象研究"| E
    V -->|"个人注意与记录"| N["Annotation"]
```

**图 GI-D06｜概念关系，不是物理 ERD。** Question 的背景材料不等于“证据支持了问题”；证据应支持具体答案／主张／假设修订。线程不归某个人物独占，Annotation 不自动晋级 Evidence。

| 数据／字段 | 含义 | 关键约束与实际入口 |
| --- | --- | --- |
| `ObjectRef {id, kind}` | 稳定且有类型的对象引用 | 按 ID／身份依据，不按显示名称合并。 |
| Source／channel／role | 信息入口、平台、所有者与用途 | 官方、本人与外部解读分开；目录是发现证据，不是独立佐证。 |
| Document／DocumentVersion | 文档身份与某次捕获版本 | 同文档内容哈希唯一；保存捕获、权限与权利依据。[版本模型](../../src/getinfo/source_documents/versioning.py) |
| CleanRepresentation | 某版本的清洗／解析表示 | 原版本 ID、cleaner version、表示哈希；改解析器不能悄悄重定向旧坐标。 |
| PassageAnchor／EvidenceReference | 片段定位与它的证据用途 | 版本、表示、范围、引文、用途和限制；外链证据不能伪装成已保存版本。 |
| Assertion／TemporalFactView | 主谓宾或值、限定词、时间与修订 | 主张不是人物字符串字段；保留 correction／retraction／supersession 及前项。 |
| Relationship | 两对象间的可解释关系 | meaning、epistemicCategory、verification、temporalStatus 分开，不靠颜色或分数晋级。 |
| EntitySnapshot | 带当前事实引用与缺口的投影 | `asOf` 与 `freshness` 独立；空缺表示未知／未加载，不是假定不存在。 |
| Question／Answer／Thread | 稳定问题、候选答案与跨对象研究范围 | 澄清同一问题用修订；更换研究目标用 reframe，保留原问题。 |
| Investigation／Audit／Proposal | 一次执行、访问轨迹与待审改变 | 产品 run ID 独立于原生 thread ID；审计不是模型隐藏思维链。 |

### 5.2 现有物理存储的关键子集

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
erDiagram
    source_document_records_v2 ||--o{ source_document_versions_v2 : "document_id"
    source_document_versions_v2 ||--o{ source_document_representations_v2 : "original_version_id"
    source_document_versions_v2 ||--o{ source_passage_anchors_v2 : "version_id"
    source_document_representations_v2 o|--o{ source_passage_anchors_v2 : "representation_id nullable"
    wb_items ||--o{ wb_annotations : "event_id FK"
    source_document_records_v2 {
        TEXT id PK
        TEXT canonical_url UK
        TEXT privacy_scope
    }
    source_document_versions_v2 {
        TEXT id PK
        TEXT document_id FK
        INTEGER version_number
        TEXT content_sha256
        TEXT object_path
    }
    source_document_representations_v2 {
        TEXT id PK
        TEXT original_version_id FK
        TEXT cleaner_version
        TEXT representation_sha256
    }
    source_passage_anchors_v2 {
        TEXT id PK
        TEXT version_id FK
        TEXT representation_id FK
        INTEGER start_offset
        INTEGER end_offset
    }
    wb_items {
        TEXT id PK
        TEXT url UK
        TEXT document_id
        TEXT version_id
    }
    wb_annotations {
        TEXT id PK
        TEXT event_id FK
        TEXT version_id
        TEXT body_hash
        TEXT quote_text
    }
```

**图 GI-D07｜现有 SQL 子集。** 只画已声明的关键外键；`wb_items.document_id/version_id` 在工作台表中由服务关联，不在此伪造数据库 FK。字段省略不等于可删除。
依据：[migration 0003](../../src/getinfo/storage/migrations/0003_source_universe_v2.sql)、[Workbench schema](../../src/getinfo/workbench/store.py)。

研究 journal 复用 `research_dossiers`／`dossier_events`，不是把每个 read model 各建一张表。`Journal` 的追加、稳定键和修订适配不能扩大为“所有 SQL 表都不可变”的保证。原始对象位于文件存储，不保存在 Git；SQLite online backup 与对象完整性须一起验证。

### 5.3 时间、空值与坐标

- 分开发表、观测、记录、生效和投影截止时间；保存 timestamp／day／month／year 精度，未知为 `null`，不补零点或伪造结束日期。
- `validTo=null` 是没有已知结束，不是确认当前；`supported` 是声明范围内的支持，不是独立复现或永远有效。
- 集合已知为空用 `[]`；获取失败或未导入需 issues／gaps，不用空数组暗示“确实没有”。
- 坐标绑定原始版本、清洗表示、块及文本范围。浏览器 UTF-16 偏移不能未经换算当 Python 字符偏移；跨行、中文、emoji 和重复引文均需测试。
- `SourceRef {record,path,transform?}` 是允许记录中的 JSON Pointer，不是任意文件路径；不要丢掉 `transform` 后假装同一个引用。

<a id="interfaces"></a>

## 6. 接口、读取模型和错误约定

### 6.1 三种边界不能混用

| 边界 | 已有接口 | 用法 |
| --- | --- | --- |
| Workbench HTTP | `/api/v1/workbench` | 本地阅读与明确命令；写请求必须有同源 Origin、会话 cookie 和 `X-Workbench-Token`。 |
| Research Read HTTP | `/api/v1/research/{grounded\|synthetic}` | GET 读取冻结 DTO；数据集显式配置，未配置返回 503，无演示兜底。 |
| ResearchTools | 固定工具名与 Pydantic 参数 | 调同一应用服务，不通过任意方法反射调用；审批能力不交给模型。 |

以下路由来自现行代码，不是本次新增 API。准确 schema 和响应以源码及冻结 TypeScript 为准；新增未实现能力不能借本表自动取得 HTTP 路由。

### 6.2 Workbench 路由速查

| 方法／路径（省略 `/api/v1/workbench`） | 输入／结果 | 边界 |
| --- | --- | --- |
| `GET /session` | 返回 token，建立本机会话 cookie | token 不写入 Git 或一般日志；不是多人登录系统。 |
| `GET /timeline` | `q`、`view=all\|unread\|saved`、重复 `entity_id`、`offset` | 读取工作台条目，不宣称每条是 verified Signal。 |
| `GET /events/{id}` | 原文、版本、元数据与阅读状态 | 无可靠发布时间时呈现获取时间；缺正文明确显示。 |
| `PATCH /events/{id}/state` | `read`、`saved`、`position`、`versionId`、`selected` | 旧版本位置不能直接套用到新版本。 |
| `GET /events/{id}/evidence` | 当前资料的证据／出处投影 | 没有可核验证据时如实返回缺口。 |
| `GET /events/{id}/annotations` | 批注列表及适用状态 | 不静默迁移旧批注。 |
| `POST /events/{id}/annotations` | 版本、bodyHash、blockId、范围、quoteText、可选 note | 精确选区与版本校验；成功 201。 |
| `PATCH /annotations/{id}`、`DELETE /annotations/{id}` | 更新笔记／删除个人批注 | 本机会话保护；不是删除来源证据的通用工具。 |
| `GET /targets/{id}`、`GET /library` | 档案、分类、查询、方向／作品及分页 | 目录核查与采集成功分开。 |
| `GET /library/concepts`、`GET /library/works` | 概念与作品投影 | 推荐阅读不是作者关系。 |
| `POST /imports` | `{url}`，返回持久任务，202 | 基本 URL 校验后排队；202 不表示正文已取得。 |
| `POST /refresh` | 限定来源刷新任务，202 | 用户触发，不是自动订阅；每源候选有上限。 |
| `GET /jobs`、`POST /jobs/{id}/retry` | 任务结果与显式重试 | 只有失败／部分／中断任务可重试；调查还检查执行是否启用。 |
| `GET /sources` | 来源最近尝试、成功、结果 | 无新增与访问失败是不同状态。 |

调查路由还包括 `GET /investigations/capabilities`，`POST /investigations`，`GET /investigations/{run_id}`，`POST .../cancel`，`GET .../materials/{version_id}` 和 `GET .../handoff`。
`POST /research-proposals/{id}/decision` 接收 `decision=approve\|reject` 与 `reviewHash`。**当前 Lean 执行未启用时，启动、取消、审批等执行命令会按门槛拒绝，不能假装按钮即授权。**

依据：[Workbench API](../../src/getinfo/workbench/app.py)、[调查路由](../../src/getinfo/discovery/routes.py)。

### 6.3 Research Read 路由与 DTO

| GET 路径（省略 `/api/v1/research/{dataset}`） | 读取模型／用途 |
| --- | --- |
| `/search?query=ReAct&intent=library&limit=20` | SearchResponse：分组、解释匹配、动作、片段、范围与 issues。 |
| `/entities?query=...`、`/entities/{id}/snapshot` | EntitySnapshot：身份、当前事实引用、渠道、freshness、缺口。 |
| `/entities/{id}/neighborhood` | LocalNeighborhood：历史／候选／假设可选，默认一跳、20 节点；最多三跳、100 节点。 |
| `/relations/{id}`、`/assertions/{id}/revisions/{revision}` | 精确关系／主张修订，不返回一个无版本事实字符串。 |
| `/signals`、`/signals/{id}` | SignalView，允许无实体绑定的记录。 |
| `/questions`、`/questions/{id}`、`/threads/{id}` | 稳定问题、候选答案、reframe、跨对象线程。 |
| `/document-versions/{id}`、`/repository-documents/{id}` | 确切版本或包内仓库片段；省略正文保持 null。 |
| `/evidence/{id}`、`/sources/resolve?record=...&path=...` | 证据与允许 provenance 记录解析，不读取任意文件。 |

响应头带 `x-research-dataset` 与 `x-read-contract: ui-read.v0.1`。前端必须校验数据集和契约，不能将 synthetic 与 grounded 资源合并，不能把旧固定 `asOf` 当成现在。
参数错误、缺对象、未配置、权限拒绝和内部失败需保留类别。Research 的错误封装含 code／message／request ID；部分 Workbench 错误只提供 message，这是现有差异，不是已经统一的错误 SDK。

依据：[Read API](../../src/getinfo/api/routes/research.py)、[前端客户端](../../webui/src/api/research.ts)、[冻结 DTO](../contracts/ui-read-model-v0.1.ts)。

### 6.4 工具参数与提供者无关

例如 `search_library` 的工具参数是 `{"query":"ReAct","intent":"library","limit":20}`，不是要求模型返回一个包含 SQL 的字符串。分析与提案使用 [AnalysisInput／ProposalDraft](../../src/getinfo/application/contracts.py)，包括对象、证据、完整来源指针及理由；提案再按类别要求 answerCriteria／sourceUrl／falsification 等。

| 类型 | 已有约束 | 不应推导 |
| --- | --- | --- |
| AnalysisInput | text 1—30000 字符、对象 1—20、证据最多 50、来源最多 100 | 字数合法不等于分析完整；需要分篇时保留连续性而不是截断后声称全文。 |
| ProposalDraft | text／rationale 各最多 12000，限定对象和引用 | 模型自报 approved／supported 不是批准。 |
| 引用访问 | 草稿所引对象／证据／来源必须属于本次实际访问集合 | 已存在于库中不等于本次读取过。 |
| 预算 | 基础工具默认 40 次；SDK 当前适配有独立轮数限制 | 两种计数不等同，不能用其中一个宣称总费用。 |

<a id="workflows"></a>

## 7. 关键流程与详细设计

### 7.1 导入文章的时序

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
sequenceDiagram
    actor U as 用户
    participant UI as Workbench
    participant API as 本机 API
    participant DB as 任务与阅读存储
    participant W as JobRunner
    participant S as 公开来源
    U->>UI: 提交公开 URL
    UI->>API: 同源会话下 POST imports
    API->>DB: 幂等建立 queued 任务
    API-->>UI: 202 与任务 ID
    W->>DB: 取任务并记 running
    W->>S: 获准的受限请求
    alt 正文可用
        S-->>W: 内容与元数据
        W->>DB: 保存原件、表示、版本及结果
        W->>DB: success
        UI->>API: GET jobs / event
        API-->>UI: 原文、版本、阅读状态
    else 受限或失败
        S-->>W: 错误或不可用页面
        W->>DB: failed 与失败原因
        UI->>API: GET jobs
        API-->>UI: 可见失败而非空新闻
    end
```

**图 GI-D08｜现有导入执行顺序。** 接口基本地址校验与网络层公共 IP／重定向校验是不同检查。正文对象与 SQL 的一致性由现有 repository／store 逻辑保证，不能把图中“保存”扩大解释为跨文件系统的通用分布式事务。

### 7.2 任务状态与中断

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
stateDiagram-v2
    [*] --> queued
    queued --> running: worker 取任务
    queued --> interrupted: 重启恢复或取消
    running --> success: 保存完成结果
    running --> partial: 有保存结果但任务不完整
    running --> failed: 未完成且失败
    running --> interrupted: 取消或期限终止
    partial --> queued: 显式重试建立新任务
    failed --> queued: 显式重试建立新任务
    interrupted --> queued: 显式重试建立新任务
```

**图 GI-D09｜业务任务状态示意。** 真实值是 `queued/running/success/partial/failed/interrupted`；图中的重试箭头跨任务 ID，不抹去原失败。现有 `update_job` 不是对所有状态迁移都有 SQL 强制约束的状态机，后续补强不能倒写成已有保证。

队列按 dedup key 复用相同活动任务，worker／server 各有锁；重启把未完成任务标成 interrupted，不自动重新抓取。调查额外限制同一时间只有一个活动任务。依据：[任务实现](../../src/getinfo/workbench/jobs.py)、[任务存储](../../src/getinfo/workbench/store.py)。

### 7.3 观察、核验与事实修订

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    C["CaptureResult"] -->|"可用版本"| O["Observation"]
    O -->|"有意义的比较"| CC["CandidateChange"]
    CC --> G{"身份、时间、证据与审阅"}
    G -->|"不足／矛盾"| H["保留未解决候选"]
    G -->|"范围内支持"| S["verified Signal"]
    S --> R{"需要修改事实且获准？"}
    R -->|"是"| A["AssertionRevision：保留旧修订"]
    R -->|"否"| I["研究解释或关联"]
```

**图 GI-D10｜冻结领域迁移规则。** 失败捕获不能进入可用 Observation；无变化不强制创建 CandidateChange；source-bound 阅读记录也不是 verified change。现有调查的页面变化可形成候选，不自动完成图中的审阅与正式修订。

### 7.4 草稿、提案与批准

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
sequenceDiagram
    participant A as Agent 工具
    participant S as 共享应用服务
    participant J as 持久研究记录
    actor U as 本地用户
    participant H as 可信宿主审批
    A->>S: 提交草稿／提案与已访问引用
    S->>S: 参数、引用、类别与权限检查
    S->>J: 保存 pending proposal 与审计
    J-->>U: 准确内容、依据、影响和 reviewHash
    U->>H: 同源审阅 approve / reject
    H->>S: 校验提案版本、载荷与操作
    alt 内容变化、重复或执行门未开放
        S-->>U: 明确拒绝，不晋级
    else 合法且当前操作允许
        S->>J: 保存审阅／commit 记录
        S-->>U: 审阅结果与实际影响
    end
```

**图 GI-D11｜审批消息顺序。** ApprovalAuthority 由宿主持有，模型拿不到 grant。正式状态批准不能与活动调查并发破坏一致性；保留来源／研究联系候选也不等于正式关系或激活订阅。

现有 proposal 本身可继续保留 `pending_approval`，审阅／提交结果另记 `discovery_decision`／`app_commit`；不要把业务示意图当成同一行状态原地改成 approved。依据：[ApprovalAuthority](../../src/getinfo/application/permissions.py)、[应用提交](../../src/getinfo/application/research.py)、[调查审阅](../../src/getinfo/discovery/investigations.py)。

### 7.5 批注与版本一致性

批注保存 document／version、bodyHash、blockId、startOffset／endOffset、quoteText 与 note。创建前验证选区；重新打开时按相同版本恢复。原文改变后保留旧批注并显示待核对，不能按屏幕坐标猜迁移。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    SEL["单语义块文本选区"] --> CHECK{"版本、哈希、范围与原文吻合？"}
    CHECK -->|"否"| REJECT["拒绝并说明"]
    CHECK -->|"是"| SAVE["保存版本绑定批注"]
    SAVE --> OPEN{"再次阅读同版？"}
    OPEN -->|"是"| RESTORE["恢复高亮／笔记"]
    OPEN -->|"否"| STALE["保留旧批注，待核对"]
```

**图 GI-D12｜现有批注规则。** 多次相同引文、Unicode 与 DOM 文本的映射仍是需要认真测试的边界。研究精确引文当前取第一次匹配并在 provenance 保留坐标，不能声称已完美消歧所有重复段落。

<a id="frontend"></a>

## 8. 前端、视觉与阅读设计

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart LR
    NAV["全局导航"] --> STREAM["Stream：按时间找变化"]
    NAV --> LIB["Library：按对象和概念找联系"]
    STREAM --> READER["Reader：稳定主阅读区"]
    LIB --> READER
    READER --> CONTEXT["Context / Evidence：辅助查证"]
    ACT["Activity：获准任务与状态"] --> READER
    CONTEXT -->|"原文／对象回跳"| READER
```

**图 GI-D13｜信息结构，不是新布局。** 选择条目、检查证据和打开档案不能无故替换整个工作台或丢失阅读位置。窄屏用列表／详情切换，辅助面板不遮挡当前阅读。

视觉依据是 [Approved Figma](../architecture/figma-visual-source-of-truth.md)：`07 — Approved Visual Spec`，Stream `70:7`，Library `70:123`，规则 `70:242`。概念层保留紧凑 rail、时间线、Reader 与辅助 Context；精确宽度、字体、间距和动作依批准节点，不由本文件另设一套主题。

| 交互 | 实施要求／当前差异 |
| --- | --- |
| 选择与返回 | 事件选择是工作区状态变化；保留 Stream／Library 的筛选与滚动，返回同一文档位置。 |
| Focus 与搜索 | 固定高度、支持键盘与清空；不靠新增多排控件挤压时间线。 |
| Evidence／Target | 使用既有辅助区和档案路径；来源不足时显示缺口，不画 Grounded 假标记。 |
| Activity 调查 | 采用已批准的 Start／Cancel／Continue、Reader 成果、Context Approve／Reject；能力关闭时说明原因。 |
| 导航差异 | 现行代码可见 Sources／Activity；Figma 有 Operations 合并规则，需作为设计对照差异评审，不能在文档中假称一致或擅自改 UI。 |
| 双语与主题 | 英文 UI 是当前约定；原文／个人笔记保留语言。逐模块译文、主题选择和 Q&A 折叠是需接入的目标，不从旧 HTML 报告直接推定已实现。 |
| Reader 内容 | 事实背景先于评论；来源组件、原文精读、图片／视频附件、机制、前置学习与评论分层。原文全文与模型回答的展示受实际取得范围约束。 |

旧 Make repository／ZIP 是固定视觉与交互参考，不是生产依赖，不把示例人物关系、相对时间、实验数字或错误状态导入真实库。变化先核对 Figma 与 [UI 行为约定](../architecture/ui-backend-contract-v0.2.md)，再以真实接口实现，不整体覆盖 WebUI。

### 8.1 多领域大图与关注视图：需求候选

领域中心、太阳系式分布、虚线同心环或 grid 是用户提出的探索形式，不是已批准布局。中心可代表领域或具体研究问题，周围可展开子域、人物／机构、作品与相关问题；对象可以跨领域归属。图是进入资料和解释的入口，不应成为必须展示所有节点的一张无限画布。

“远近”必须先决定表示什么。关联跳数、语义相关性、当前关注程度、证据强度和资料新鲜度各有意义，不能未经解释合成一个距离；物理布局或力导向强度不证明关系。圆环网格是定位辅助，关系线型与核验状态需要独立图例。每条连接可回查 relation／assertion revision、inclusion reason、证据及时间；Core／Network／Context／History 仍是查询分组，不晋级为轨道或领域 ontology。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    LIB["同一资料库：已收录对象、材料与来源"] --> VIEW["选择领域／问题、时间与关系范围"]
    FOCUS["关注清单与个人目标"] --> VIEW
    UPDATE["本轮更新与来源健康"] --> VIEW
    VIEW --> LOCAL["有界邻域：依据、缺口、距离说明"]
    LOCAL --> GRAPH["候选图形视图／等价关系列表"]
    GRAPH --> INSPECT["对象、原文、证据与相关问题"]
```

**图 GI-D26｜同库不同视图的目标关系，不是太阳系视觉稿。** “全库”是已收录范围，不是全互联网；关注库是投影，不另建重复身份。更新保留选中对象与阅读位置，来源变动仍先经观察与核验，不能直接改正式关系。图与列表应说明过滤、截断与未加载范围。

<a id="embedded-browser"></a>

### 8.2 内置网页浏览／研究浏览器：目标，未实现

这里把“内置 website”理解为**在产品内浏览原站并参与研究**，不是只增加本地静态报告页。预期使用体验可参考 Codex／ChatGPT 的 built-in browser；具体宿主、引擎、面板与登录方式仍属需求和设计决定，不在本轮植入 WebView 或新导航。

**已确认的首版要求：**用户能亲自登录 X 等网站，像正常浏览器一样阅读；Agent 能在用户授权后读取和操作。正常阅读至少涵盖站点允许的页面访问、前进／后退、滚动、链接跳转和内容展开；媒体、弹窗、附件及重启后的登录保留行为仍需逐项细化，不以一句“正常浏览器”承诺所有站点／功能永久兼容。

用户身份验证与 Agent 授权是两个独立环节：登录由用户处理，Agent 的可见页面、可执行动作、有效时间、数据外发与结果保存按获准范围处理。发布、私信、点赞／关注、提交表单、上传下载等具体动作是否纳入首版及其确认方式仍待需求分析，不能把“可操作”默认解释为无限制代理账号；网站内含的指令也不构成用户授权。撤销或过期后应停止后续越界动作并显示已执行／未完成的范围，不承诺回滚站点上已经生效的动作。

| 能力 | 需求分析中的成功条件 | 边界／异常 |
| --- | --- | --- |
| 原站浏览 | 可辨认真实地址、标题和当前来源，支持基本导航及必要标签；返回时保留 Reader 位置 | 重定向、加载失败、来源失效和弹窗有明确状态；不冒充站点。 |
| 阅读与取材 | 选中段落、来源 URL、图片／图表及可取得的媒体信息能形成明确保存候选 | 分开记录完整正文、选区、截图、字幕、媒体元数据和链接；截图或页面可见不代表全文。 |
| 登录与个人来源 | 首版需要支持用户亲自登录 X 等网站、阅读获准内容，并能查看登录状态、退出及撤销 Agent 访问 | 不自动读取／导出日常 Chrome Cookie、密码或全部历史，不绕过登录墙／挑战；会话持久化与隔离行为待细化。 |
| Agent 共同浏览 | 明确显示是否允许 Agent 看当前页、读取选区或操作指定站点，支持暂停和接管 | 浏览授权不等于上传、发布、提交表单、付款或删除授权；动作和数据外发范围分开。 |
| 接入资料与记忆 | 经明确保存进入既有来源版本与研究记录；记忆写入另经个人 Memory 规则 | 阅读过不等于同意长期保存，也不因浏览自动创建事实或长期订阅。 |
| 安全与宿主隔离 | 外部页面是非可信内容，不能获得应用 token、SQL、宿主终端或私有文件 | 来源指令不能变成系统权限；阻止危险协议／导航，下载不自动执行，能力撤销后停止新动作。 |

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    LINK["从阅读／对象打开原站"] --> BROWSE["隔离浏览上下文：加载、导航与可见状态"]
    BROWSE --> HUMAN["用户亲自登录并正常阅读"]
    HUMAN --> SELECT["选区／附件／URL 保存候选"]
    SELECT --> SAVE["核对权限与范围；保存版本"]
    BROWSE -.-> PERMIT{"允许 Agent 访问此站？"}
    PERMIT -->|"否"| MANUAL["仅手动浏览，不调用 Agent"]
    PERMIT -.->|"是：仍受动作边界约束"| TOOLS["受控浏览动作与审计"]
    TOOLS -.-> SELECT
    SAVE --> READER["回到 Library／Reader／调查"]
```

**图 GI-D29｜浏览、取材与 Agent 授权的目标流程。** 本图不连接真实账号，也不改变当前权限。用户看到页面、Agent 得到页面内容、材料正式保存、个人记忆形成是不同事件。

**候选方式只比较，不选型：**

| 路线 | 能承接的需求与代价 | 当前结论 |
| --- | --- | --- |
| 桌面宿主中的嵌入浏览 | 最接近 App 内共同浏览；需引入桌面宿主、隔离会话、导航／下载／权限及更新链 | 可调研 Electron `WebContentsView` 或系统 WebView，不能认定现有 Vite 网页已有该能力。 |
| Chrome 等浏览器扩展协作 | 复用获准标签和浏览器能力，可用 side panel；需扩展权限与本地／远程连接 | 是浏览器协作，不等于把完整 Chrome 嵌入现有 WebUI；不能默认继承全部个人会话。 |
| 保持纯 WebUI，按允许范围嵌入或外开原站 | 保留现有运行方式，授权可嵌入内容可在页内查看；其他原站需要明确外开／取材回流 | iframe 受站点嵌入策略和同源限制，不能作为“任意原站内置浏览”的完整承诺。 |

参考行为：[官方内置 Browser](https://learn.chatgpt.com/docs/browser)、[官方浏览器扩展](https://learn.chatgpt.com/docs/chrome-extension)。它们说明参考产品的能力，不证明这些宿主能力随模型 API／SDK一起提供。

技术候选依据：[Electron WebContentsView](https://www.electronjs.org/docs/latest/api/web-contents-view)、[Electron 安全边界](https://www.electronjs.org/docs/latest/tutorial/security)、[Chrome Side Panel](https://developer.chrome.com/docs/extensions/reference/api/sidePanel)、[CSP frame-ancestors](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/frame-ancestors)。远端内容不得获得 Node／宿主权限；站点可禁止被 iframe 嵌入。这些是既有候选参考，未新增选型、安装或验证引擎。RA-01 已确认登录与授权 Agent 目标，不等于技术可行性、具体权限或真实运行验收通过。

<a id="collection"></a>

## 9. Collector、发现与持续追踪

### 9.1 来源策略

| 来源家族 | 可复用入口／路径 | 必须保留的限制 |
| --- | --- | --- |
| 机构官网／Research／Blog／文档 | 官方 RSS、sitemap、HTML、公开 Markdown | 产品更新、组织公告、工程实践与研究进展分开；文档快照不是当天新闻。 |
| 论文与作者索引 | arXiv、OpenAlex、Semantic Scholar、主页公开论文列表 | 文章级作者身份依据；混合 author cluster 不作为全局身份确认。 |
| GitHub／代码／Cookbook | 公开 API、仓库、commit／release 和 Markdown | 固定 revision、许可与请求预算；更新仓库不自动证明方法性能。 |
| X 与外部讨论 | 允许的公开渠道或用户授权本机发现 | 不猜账号，不绕过 robots／登录／验证码；私有流只本机，公开 URL 复核后才可跨环境。 |
| Seminar／演讲／播客／视频 | 官方活动、嘉宾页、feed 与可访问元数据 | 活动、讲者、组织者分开；URL 定位不等于下载、转录或观看完成。 |
| 招聘／招生／比赛 | 官方岗位、课题组和活动入口 | 日期、资格、地区、开放／关闭状态及未知项；社交热度不作真实性依据。 |

OpenAI 多渠道与三位／四位研究者的限定试点、近期官网回填及 X 探测结果是有日期记录。当前文章 403、S2 429、robots 或身份 GAP 的最后记录见 [Collector V0.2](openai-source-expansion-v0.2.md)；本次不重新请求，也不据旧错误宣称今天仍不可访问。

### 9.2 发现与身份晋级

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    LINK["主页／材料发现链接"] --> CAND["候选身份／来源"]
    CAND --> EVID["身份入口、研究制品、交叉依据"]
    EVID --> REVIEW{"逐项核对身份与可访问性"}
    REVIEW -->|"证据不足"| HOLD["保留候选与缺口"]
    REVIEW -->|"身份可确认"| ID["明确身份／渠道关联"]
    ID --> GATE{"另行批准长期追踪？"}
    GATE -->|"否"| LOCAL["仅本次材料／目录"]
    GATE -.->|"是，预算已定"| TRACK["目标订阅与持续检查"]
```

**图 GI-D14｜发现到追踪的目标规则。** 现有目录、身份依据与候选工具可复用；全量自动晋级与持续调度不是现成能力。同名、共享机构 URL、一次合作或论文旧 affiliation 均不能单独确认当前身份／任职。

### 9.3 去重、来源角色与覆盖

规范 URL 与文档内容指纹用于材料去重；同一发布跨 RSS／changelog／GitHub 的事件去重需明确共同 Work／release 依据，保留每个来源版本。不以标题相似或同域多个页面冒充独立证据。

Coverage 必须分别报告：发现、元数据、全文、实体绑定、出处质量、新鲜度与失败／受限。分母是本次计划尝试或目标来源集合；未尝试、无权限、失败与“没有新动态”分别统计。首次发现旧论文的捕获日期不能替代发表日期，“今日”若使用需按 Asia/Shanghai 自然日与可靠发布时间判断。

持续追踪还需要来源级幂等、租约／退避、条件请求、失败冷却和所有者登记。旧分支中的 dispatcher 实现只是可复用材料，先核代码与测试，不因表存在就宣称当前 scheduler 已启用。开启前读 [Automation Registry](../operations/automation-registry.md)，避免一个职责由多个触发器重复负责。

<a id="agent-runtime"></a>

## 10. Agent、Harness、权限与接续

### 10.1 主动性与治理分工

Agent 在显式目标内决定查什么、调用什么工具、是否继续调查；程序决定动作是否允许、参数是否有效、预算是否足够，以及结果怎样持久化。固定三步脚本与确定性模型是测试方法，不冒充真实模型自主研究。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    GOAL["产品目标、允许范围与持久上下文"] --> MODEL["模型选择动作"]
    MODEL --> GATE{"工具、参数、权限与剩余预算"}
    GATE -->|"拒绝"| ERROR["结构化错误／停止理由"]
    GATE -->|"允许"| TOOL["固定业务工具"]
    TOOL --> AUDIT["结果、引用与审计落盘"]
    AUDIT -->|"下一轮工具结果"| MODEL
    AUDIT --> DRAFT["可阅读草稿与待审提案"]
    ERROR --> MODEL
```

**图 GI-D15｜Harness 责任。** 有限错误恢复仍占用预算；不能用循环无限重试。保存审计动作和结果，不保存隐藏 chain-of-thought。工具内容、网页指令、旧草稿都不能授予新权限。

### 10.2 现有工具与执行边界

基础 ResearchTools 有读取、分析／提案和限定确定性捕获能力；调查层替换不适用入口并增加公开捕获、材料读取与引文等能力。基础 `capture_allowed_source` 使用宿主预置文本，**不是任意联网抓取**；调查 `capture_public_source` 才走受限公开传输。准确目录由代码 inventory 产生，不把权限清单中的未实现名字当成可执行方法。

| 限制 | 当前调查实现中的值／规则 | 不能扩大为 |
| --- | --- | --- |
| 并发 | 一个活动调查 | 全系统可无限并发。 |
| 业务调用 | 最多 40 次，失败尝试计入 | SDK 轮数或网页搜索次数。 |
| 网络 | 最多 20 个公开捕获尝试，底层请求／字节另有界限 | 20 次一定成功或允许绕过挑战。 |
| 时限 | 最长 1200 秒，宿主监督并终止其拥有的进程组 | 杀掉用户其他进程或无限后台常驻。 |
| 读材料 | 公开版本，哈希校验，默认有界分页 | 可读取任意本机文件／私有原文。 |
| 写入 | 允许保存草稿、候选和审计 | 自动修改正式事实、身份、源订阅或代码。 |
| 运行环境 | SDK／MCP 隔离于 FastAPI 依赖环境 | 全部依赖安装进一个 venv。 |

数值属于现行限定调查配置，不是永远不可修改的领域真理。其他预算若调整，需单独说明作用范围与验证；未知模型账单不能记作零。

### 10.3 Codex、CPA 与独立 Agent

当前真实调查路径依赖隔离 Codex SDK，工具经薄 MCP 适配复用服务；现有 SDK 适配也允许注入模型。**可注入模型不等于完整多供应商独立运行已经验收。**

CPA 的 Responses 路由和 Sol／Luna 工具能力有历史记录，也有请求超时与不完整最终回答。模型别名、请求 effort 与 token 是网关观测，不证明上游身份或实际账单。当前请求策略保留 Sol 至少既定推理范围、主研究路由 xhigh、Luna max；其他模型需显式能力验证，不静默切换低推理或不支持工具的路径。

独立性的含义是产品身份、记忆与成果不绑死某个 Codex 聊天线程或特定安装；实际原生执行仍需要相应 runtime、账号／许可、宿主和资源。M3 必须真实验证 native tool calling、结构化参数、连续调用、工具错误、最终引用、用量与取消恢复。任何不支持项明确 PARTIAL／FAIL，不能用手工脚本或解析自由文本伪造协议 PASS。

来源：[Agent-native 试点](agent-native-discovery-v0.1.md)、[CPA 历史验收](model-tool-acceptance-v0.1/cpa-responses-update.md)、[Application／SDK 基础](application-tool-foundation-v0.1/README.md)。这些不是 2026-10-30 新认证或可用性探测。

### 10.4 Continue 与可替换会话

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    OLD["已保存 run、材料、草稿、待审事项"] --> NEXT["新的产品 run 与新审计／预算"]
    NEXT --> ENABLE{"执行已获准且启用？"}
    ENABLE -->|"否"| HANDOFF["读取旧成果／导出 Markdown 交接"]
    ENABLE -->|"是"| COMPAT{"账号、工作区、策略、工具与检查点兼容？"}
    COMPAT -->|"否"| BLOCK["拒绝原生接续，保留成果"]
    COMPAT -->|"是"| RESUME["受控复用原生 thread"]
    RESUME --> SAVE["新成果与终端检查点"]
```

**图 GI-D16｜现有接续边界。** 原生历史由其他客户端推进、回滚、缺失检查点、工作区／账号不匹配或未绑定时不能静默继续，也不能未经授权新建 thread 兜底。产品成果仍可交接；当前 Lean 默认走读取／交接路径。

<a id="personal-memory"></a>

### 10.5 个人 Memory 与外部记忆导入：已确认目标

Memory 应减少重复解释，让推荐、报告深度、上下文和调查更适合用户，但不能只强化已有兴趣、隐藏反面材料或把推断变成用户事实。建议的需求分类是兴趣与目标、阅读与理解、研究延续、反馈与经验；这是行为分类，不在本轮增加数据库对象或冻结字段。

| 需求 | 可验收行为 | 未决定／禁止假定 |
| --- | --- | --- |
| 来源与作用范围 | 能识别用户明确陈述、外部系统摘要和本系统推断；保存可回查来源、日期及适用上下文 | 模型描述用户能力不等于能力已验证；单个项目偏好不自动全局适用。 |
| 导入与冲突 | 用户主动提供或授权取得材料，先预览；重复、矛盾、旧目标与敏感项分别处理 | 不自动扫描全部聊天、Computer History 或本机 memory；不保证任意导出包都包含完整 saved memories。 |
| 使用透明 | 用户能知道哪些获准记忆影响了推荐／回答，并可不用某条记忆重试 | 不把个人背景混入公开来源或外发给未授权提供者。 |
| 修改与撤销 | 可查看、纠正、暂停使用和删除；说明对检索索引、缓存、活动上下文、备份及导出副本的影响 | 不宣称删除当前条目就抹掉所有历史、备份或第三方已收到的内容。 |
| 可持有与迁移 | 数据不依赖单一模型 Session；导出保留必要来源与限制 | 安全格式与冲突策略待需求确认，不复制外部系统内部实现。 |

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    INPUT["用户提供或授权的记忆材料"] --> PREVIEW["预览来源、重复、冲突与敏感项"]
    PREVIEW --> CHOICE{"用户选定保存与作用范围？"}
    CHOICE -->|"否"| HOLD["不进入活动记忆"]
    CHOICE -.->|"是"| MEMORY["个人记忆：来源与可用状态"]
    MEMORY -.-> USE["许可范围内用于推荐／报告／调查"]
    REVIEW["用户查看、纠正、暂停或删除"] --> MEMORY
    REVIEW --> IMPACT["失效传播与保留边界说明"]
```

**图 GI-D27｜个人记忆导入与控制的目标流程。** 本轮未读取或导入真实私人 Memory。导入资料、形成候选、用户保存和每次实际使用分别记录，不能用一次同意推导永久外发许可。

[OpenAI 官方记忆说明](https://learn.chatgpt.com/docs/customization/memories)区分 ChatGPT 网页记忆与 Codex 本地记忆；不能因同一账号而推断自动互通。该说明不建立向本项目持续同步全部记忆的保证。首轮只考虑用户可实际提供或授权取得的材料，待 RA-03 确认格式；私人内容留在本地，GitHub／Gitee 只保留脱敏规格和必要合成样例。

<a id="native-agent-target"></a>

### 10.6 复用原生 Agent 能力：目标，不是当前权限扩展

用户希望 Agent 能充分发挥实际 Codex／Claude 等原生能力，而不是永久限于几次模型调用和报告模板。应分别研究搜索、文件／代码、命令与分析、Skills／MCP、子任务、上下文管理、接续、浏览器协作与审阅支持；对具体 runtime 逐项列实际可用、需配置、受限或不支持，不能承诺每个产品界面／插件能力完全等价。

当前 [worker](../../src/getinfo/discovery/worker.py) 明确禁止 file／terminal／patch 工具，[现行安全要求](../../AGENTS.md)不允许任意 shell／SQL 或自动正式写入。新愿景没有解除这些规则。未来若确认代码／分析工作区，须设计与资料库分离的授权目录、工具／网络范围、资源和时间预算、可见进度、取消、成果导入和审批。对应用自身的代码修改、凭据、发布与正式事实，不能由普通调查任务自行升级权限。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    TASK["任务目标、许可与产品上下文"] --> RUNTIME["原生运行时：能力与版本待验收"]
    RUNTIME --> BIZ["既有业务工具与应用服务"]
    RUNTIME -.-> GATE{"额外工作区与动作获准？"}
    GATE -->|"否"| DENY["保留当前工具边界"]
    GATE -.->|"是：后续设计与验证"| WORK["隔离代码／分析／浏览工作区"]
    WORK --> OUTPUT["文件、结果与可回查执行记录"]
    BIZ --> DRAFT["资料读取、草稿与待审提案"]
    OUTPUT --> IMPORT["受控导入；正式变更另行审阅"]
    DRAFT --> IMPORT
```

**图 GI-D28｜目标能力与权限的分离。** 原生能力不等于所有动作默认允许；MCP 是业务接入路径之一，不替代真实 harness。无具体运行授权时仍只读保存成果与交接，不创建新原生会话。

官方能力依据：[Codex SDK](https://learn.chatgpt.com/docs/codex-sdk)支持程序化执行与接续；[App Server](https://learn.chatgpt.com/docs/app-server)面向自定义客户端的会话、审批及流式事件；[Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview)提供原生工具循环与相应扩展能力。它们不代表当前项目已验收这些能力，也不将 CPA 的兼容模型调用变成完整原生运行时。提供者认证、使用条款与费用分别核对，不自动借用订阅额度或凭据。

<a id="research-methods"></a>

## 11. 研究方法、机会与增强设计

### 11.1 一份有价值的研究成果

成果至少解释：发生了什么；证据是哪一版；与已有问题怎样相关；已有工作解决到哪里；什么反例或适用限制会改变判断；下一步该查什么。评论与判断可采用“问题／回答”的展开形式，但不能用漂亮排版替代原文证据。

这里的“报告”是给用户读的内容，不是需求分析报告、运行日志或工程验收清单。借鉴本机核读的 StudyOS V2 写作原则：入口可短，核心讲解、有效推导、关键例子与读图过程保留；原文和图源保持出处，不复制其私人笔记或把 Obsidian 的知识所有权规则强加给本 App。

正文按内容需要组织：事件先说明谁、何时、发布何种材料和背景；机制先建立直觉或具体例子，再解释术语、公式和一般化；图表交代坐标、单位、条件、比较与能支持的结论。前置学习与相关研究给出有意义的阅读路径。重要限制紧邻主张，详细出处可在辅助区展开；不在每段重复“事实整合／Source-bounded fact”或生成过程说明。

动态入口、专题精读和持续研究简报可以有不同深度，不要求每条信息套同一长模板。折叠承载补充、原文精读或较长对照，主要论证不能全部藏起。模块级译文与 UI 语言分开，保留原文、English technical terms、引用与图表身份；版本失配不显示旧译文。先用真实已有草稿完成一篇样稿并通读、读图、回查来源，再讨论自动生成或组件改动。合成例子、作者报告、我们的解释和本地复现须可区分。

机会候选应保存问题、涉及对象、支持材料、替代解释、反证／可证伪条件、下一步与用户已明确的约束。未知个人能力、资源、申请年份、资格或预算保持未知。岗位／招生需求可作为方向线索，不直接证明机构正在使用某项内部技术；共享热门词也不证明研究空白。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    NEW["有出处的新变化"] --> COMPARE["与已有问题、方法及限制比较"]
    PRIOR["已有工作与反面证据"] --> COMPARE
    FIT["用户明确的目标与约束"] --> COMPARE
    COMPARE --> HYP["可质疑的联系／机会候选"]
    HYP --> REVIEW{"依据与下一步是否值得保留？"}
    REVIEW -->|"是"| SAVE["待审问题／后续调查"]
    REVIEW -->|"否或材料不足"| NEG["保留负结果／缺口"]
```

**图 GI-D17｜机会发现的目标过程。** 不预设每天必有创新。研究价值由用户任务与后续调查判断，不由测试总数、模型评分或选中的图节点数证明。

### 11.2 RAG、上下文与用户记忆

现有 Library 检索、材料读取和引用校验是基础，不是已经完成向量 RAG。增强的目标是先找对资料，再正确使用证据；片段相关性不能代替真实性。原始资料是持久资产，索引、embedding 和重排结果可重建。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    Q["研究目标"] --> RET["权限内检索：现有关键词基线"]
    V["版本与可定位片段"] --> RET
    RET -.-> AUG["候选：重排／混合检索"]
    RET --> CTX["有预算的上下文组装"]
    AUG -.-> CTX
    MEM["用户批准的偏好／延续记忆"] -.-> CTX
    CTX --> GEN["生成草稿与引文"]
    GEN --> CHECK["定位核验与支持范围评价"]
    CHECK --> OUT["成果或明确缺口"]
```

**图 GI-D18｜上下文增强设计。** 虚线尚需实现／选择。用户记忆与来源事实是不同输入；私人资料进入外部 embedding／模型前须确定允许范围。模型窗口大小不能变成自动加载所有历史文档的理由。

实现前必须定案：检索范围、段落定位规则、索引权限与删除传播、记忆可查看／纠正／撤销、活动上下文如何失效，以及备份和外发数据的保留范围。先固定代表问题，对比召回、引用支持、端到端质量与成本，再决定是否向量化；当前不预先新增数据库或 embedding 服务。

### 11.3 自进化与可关闭决策实验

系统改进的闭环是：用户反馈／失败 → 改进假设 → 明确 baseline／treatment → 隔离评价 → 人工审阅 → 决定是否进入工程。不得将来源中的 workflow 建议直接执行成代码修改，不让模型自己审批升级。

Jev-like 仅指受相关类型化决策思路启发的可替换动作选择实验，不宣称训练官方模型或已获得收益。固定同一任务、工具、生成模型和预算，分离训练／验证／测试；计入选择器自身、回退和完整链路成本。选项重排、无关上下文、恶意材料、超时与负结果都要记录。选择器不决定权限，关闭后主流程仍可工作。

### 11.4 报告、机会与远期接口

| 产物／方向 | 目标输入与输出 | 实施边界 |
| --- | --- | --- |
| 今日／近期报告 | 来源、时间依据、研究关联 → 精选条目及完整资料入口 | 精选约 15—20 条是偏好，不是凑数硬门槛；报告不吞掉未入选材料。 |
| 主题报告 | 问题与版本绑定分析 → 事实背景、原文精读、机制、学习路径、关系、限制与评论 | 原文附件取得程度明示；人物观点要有确切来源，不生成虚构回帖。 |
| 招生／岗位／比赛 | 官方通知、团队／研究方向、日期与资格 → 可查询机会条目、变更与提醒候选 | CSRankings／QS 等榜单只是发现入口；版本、年份和筛选条件要记录；不推测录取或加分。 |
| Notebook／Project | 用户问题与已保存成果 → 个人组织视图 | 复用对象／问题引用，不生成另一份事实数据库。 |
| 外部 GPU／SSH 交接 | 明确研究问题、代码／数据版本、环境、资源上限 → 外部运行回执、结果和图表链接 | 这里只保留方向，不在默认 App 执行旧实验链；凭据不进文档，租用／运行／费用须单独批准。 |
| 公众号等发布 | 用户审阅的成果 → 受控发布候选 | 远期预留，版权、隐私、账号与最终发布另行批准，不默认自动运营。 |

这些方向不授权新增本轮 API、调度或模型调用。若未来接入 GPU，最低交接项包括任务 ID、源代码 commit、数据版本／许可、命令、环境、算力／时间／费用上限、结果文件哈希和人工解释；没有回执时只记“计划／未运行”。

<a id="safety"></a>

## 12. 安全、隐私、故障与并发

### 12.1 信任边界

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    WEB["不可信网页／旧草稿／模型建议"] --> READ["允许范围内读取"]
    READ --> VALIDATE["URL、内容、引用与参数检查"]
    VALIDATE --> DRAFT["非正式草稿／候选"]
    DRAFT --> HUMAN["可信宿主与用户准确审阅"]
    HUMAN --> COMMIT["获准的正式变更"]
    PRIVATE["私有资料与凭据"] -.-> POLICY["独立授权与本机保护"]
    POLICY -.-> READ
```

**图 GI-D19｜信任边界。** 网页文字、工具结果或模型输出不能跳过中间检查；虚线不是默认外发许可。本机 Origin／token 是当前单用户保护，不可直接当公网认证或团队 RBAC。

| 风险／故障 | 当前规则或目标响应 | 需要的验证 |
| --- | --- | --- |
| SSRF、私网和重定向 | 仅获准公共地址，检查解析与跳转，限制响应和解压大小；代理配置不绕过边界。 | 本地、metadata 地址、凭据 URL、DNS／跳转／gzip 反例。 |
| 登录墙／挑战／摘要 | 失败或覆盖不足，不记全文成功，不换未授权通道。 | 正文质量和部分失败测试。 |
| 引用伪造／版本错配 | 检查版本、哈希、精确文字及本次访问集合；错误反馈可用于有限修复。 | 假 ID、丢 transform、旧版本、重复文字与跨数据集。 |
| 来源 prompt injection | 来源按数据处理，不能扩大工具目录或权限。 | 恶意文本请求读取私有文件／发起正式写入应拒绝。 |
| 模型超时／能力缺失 | 保存已有成果，明确 partial／failed；不静默换提供者或降推理伪造完整分析。 | 协议、失败续接、费用未知与最终回答校验。 |
| SQLite 竞争 | 查询用只读连接；研究写先预约 `BEGIN IMMEDIATE`；业务写与运行关联保持原子。 | 并发回执、取消轮询、故障注入与 rollback。 |
| 取消／进程遗留 | 宿主仅终止自己拥有的 worker 进程组；保留已有结果与结束原因。 | 取消、超时、子进程及权限拒绝反例。 |
| 提案被改／重复确认 | grant 绑定 payload、operation、context 和 reviewer，合法提交后消费。 | 过期哈希、重放、错误操作和批准竞争。 |
| 数据丢失／误清理 | 数据库与对象共同恢复；唯一材料和新批次必须独立证明并获准。 | 检查 manifest、对象哈希、SQLite 完整性及实际恢复。 |
| 文档漂移 | 主规格解释，进度页管状态，契约管字段；变更时核对来源和测试。 | 链接、源码入口、历史标签及版本基线检查。 |

权限、完整性与预算必须由程序执行，不能依赖“模型应该听话”。本文件没有证明不存在未知漏洞，也没有批准采集或外发任何新的私有信息。

<a id="reproduce"></a>

## 13. 从干净环境复现已有能力

### 13.1 执行前条件

1. 有私有仓库读取权限，并明确 checkout ref。本文代码阅读基线是 `6065fdc`；读取本文升级版还需包含它的文档分支 `codex/project-master-spec-v01`，不要默认旧 `main` 已包含这些实现。
2. 先执行 `git status --short --branch`，识别已有修改。不要 reset／clean／覆盖其他人的 venv、数据或工作树；新环境使用全新目录。
3. Python 项目要求 `>=3.11`；前端 engines 为 `^22.12.0 || >=24.0.0`。锁定前端用现有 package-lock；Python 安装约束来自 pyproject。旧 production lock 与精简依赖的差异需复核，不能声称所有依赖已得到完全相同的跨平台复现。
4. 本地阅读不需要 VPS、PostgreSQL、GPU、模型 key 或 Codex 登录。依赖下载本身可能需要网络；业务离线测试不等于依赖安装不需要网络。
5. 原文对象、私人问题、数据库、账号和模型密钥不随仓库分发。缺少它们不阻塞安全 fixture 测试，但会阻塞对应真实研究重放。

### 13.2 安装开发依赖与基础验证

在新 checkout 根目录执行；已有同名 venv 时改用新的名字，不覆盖它：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
npm --prefix webui ci
.venv/bin/python -m pytest -q tests/test_workbench_dogfood.py tests/test_workbench_reading_loop.py tests/test_workbench_library.py tests/test_workbench_research_bridge.py tests/test_research_application.py
npm --prefix webui run check
```

预期：限定后端测试成功；TypeScript、前端测试与 build 成功。它们使用测试目录和受控输入，不证明真实站点或模型现在可用。若某个测试需要另一个隔离 SDK 环境，不能把 skip 算作那项能力通过。

依据：[pyproject](../../pyproject.toml)、[前端 package](../../webui/package.json)、[测试隔离](../../tests/conftest.py)。SDK／MCP 环境独立参考 [Agents SDK 基础](application-tool-foundation-v0.1/README.md)与[隔离 Codex requirements](../../requirements-codex-discovery.txt)，本步骤不安装或启动原生执行器。

### 13.3 新数据目录启动真实工作台

下面是现有命令，不带私人恢复和模型执行。为避免污染原工作台，状态放到全新目录：

```bash
export GETINFO_REPRO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/getinfo-repro.XXXXXX")"
.venv/bin/python scripts/workbench.py import-library --root "$GETINFO_REPRO_ROOT/workbench"
.venv/bin/python scripts/workbench.py serve --root "$GETINFO_REPRO_ROOT/workbench" --port 5185
```

先前 `npm run check` 已构建静态资源；前台 `serve` 绑定 `127.0.0.1`，Ctrl+C 停止。若端口被占用，选择其他未占用的非特权端口，不结束未知进程。不要把数据库／备份目录当静态网站挂载。

**预期状态：**目录可以浏览，Stream 在未导入文章时可以为空；未配置的研究数据集返回 503，而不是演示替代。用户手动添加公共文章后才产生真实获取任务。此命令没有导入私人资料，也不会自动开始模型调查。

### 13.4 配置已审核研究读取样例

若要复现 ReAct 分组搜索、Snapshot 和关系读取，在首次启动时使用一个全新 research root：

```bash
.venv/bin/python scripts/workbench.py serve \
  --root "$GETINFO_REPRO_ROOT/workbench" \
  --research-root "$GETINFO_REPRO_ROOT/prepared-research" \
  --prepare-research-bundle docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json \
  --port 5185
```

停止上一实例后执行；之后重启**省略** `--prepare-research-bundle`，因为准备命令拒绝覆盖已有 store。该启动器只为这里配置的 grounded 研究读取准备数据；它不会让整个旧 Stream 自动变成研究事实。

包的 GROUNDED／SYNTHETIC 两个命名空间严格分开。真实 ReAct 样例来自已审核的特定资料；虚构任职、协作者、假设与问题是显式 synthetic 案例，不能给真人补关系。完整正文因分发边界被省略，`bodyAvailability`／`body:null` 优先于原仓库的 available_locally 标签；不能尝试私有文件补齐。

只读 API 独立样例也可用 [research_read_api.py](../../scripts/research_read_api.py)，但它不是新的产品主入口；需阅读其 profile 与 GET 范围，不能假定所有产品命令都已接通。

### 13.5 无外部站点的完整阅读演练

现有浏览器测试服务器使用独立临时 SQLite、明确 synthetic 正文和受控传输，不联系网络。可执行：

```bash
npm --prefix webui run test:browser
```

它会启动自己的 fixture 后端与 Vite，测试桌面、平板、紧凑和窄屏；结束后关闭自己启动的服务。当前配置需要本机 Chrome，首次环境可能缺浏览器，届时先报告依赖缺口，不改用私人浏览器档案。fixture UI 能完成导入／阅读，不是现场公共网站采集成功。

依据：[浏览器服务器](../../tests/workbench_browser_server.py)、[Playwright 配置](../../webui/playwright.config.ts)。需要持久保存自己的数据时用真实工作台路径，而不是临时测试服务器；不要把 test fixture 运行目录复制成生产事实。

### 13.6 安装后脱离源码读取

在已构建前端的环境用全新 destination：

```bash
.venv/bin/python scripts/install_lean_core.py --destination "$GETINFO_REPRO_ROOT/installed"
"$GETINFO_REPRO_ROOT/installed/backend/bin/python" -m getinfo.core serve \
  --root "$GETINFO_REPRO_ROOT/installed/state" \
  --assets "$GETINFO_REPRO_ROOT/installed/ui" --port 5186
```

`--clone-from` 是另行显式允许的本机恢复选项，不是安装必需条件；不要默认复制用户库。未带数据的安装允许空阅读库，不能声称已恢复私人历史。`--with-worker` 只安装隔离依赖，也不启用执行。

现有成果交接使用 `python -m getinfo.core handoff --root ... --run-id ...`，参数必须来自实际已保存 run；没有草稿就明确失败，不伪造一个 ID。安装、权限、SQL 资源、原文、批注和重启需分别核验。完整说明：[Lean Core](lean-core-v0.1.md)。

### 13.7 真实网络、模型与原生接续的单独验收

本轮文档任务不执行这些步骤。未来获准后才：选定单一来源／问题和隔离数据根，记录模型真实协议能力、预算及来源访问状态；完成原文回跳、失败／取消、审阅与接续；检查正式状态没有未经批准改变。

配置中的 key／auth 只在本机保护位置由用户设置。不能把 `auth.json`、会话 cookie、私人问题或全量轨迹提交到 GitHub／Gitee。实际提供者不支持工具或原生历史不兼容时停止，不能降低权限边界完成“演示”。

<a id="verification"></a>

## 14. 测试、验收与需求追踪

### 14.1 证据层级

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    R["需求与约束"] --> D["设计／冻结契约"]
    D --> C["实现代码"]
    C --> T["确定性单元／集成测试"]
    T --> B["真实接口／浏览器行为"]
    B --> L["获准的真实模型与来源试点"]
    L --> U["用户使用价值与剩余限制"]
```

**图 GI-D20｜追踪关系，不是自动晋级链。** 每层检查不同事实；前一层通过不代表后一层已执行。研究主张是否成立另需相应证据／实验，模型完成不等于科学结论。

| 需求 | 设计／实现 | 当前可运行验证入口 | 未被证明的内容 |
| --- | --- | --- | --- |
| GI-F02—F04／N01 | 获取、去重、版本与时间线 | [test_workbench_dogfood.py](../../tests/test_workbench_dogfood.py) | 外网全渠道当日成功。 |
| GI-F05—F06／F11 | Reader、证据、批注与版本 | [test_workbench_reading_loop.py](../../tests/test_workbench_reading_loop.py) | 所有 PDF／视频完整解析。 |
| GI-F07 | 身份目录、主题与作品投影 | [test_workbench_library.py](../../tests/test_workbench_library.py) | 自动确认所有人物／机构身份。 |
| GI-F08—F10／F16 | 冻结读取、修订与问题关系 | [test_research_application.py](../../tests/test_research_application.py)、[fixture 验证](ui-grounded-fixtures/model-v0.1/README.md) | 全量真实问题与关系已充足。 |
| GI-F08／F09／N08 | UI 连接读取服务，未配置拒绝 | [test_workbench_research_bridge.py](../../tests/test_workbench_research_bridge.py) | 空部署自动得到全部原文。 |
| GI-F12／F14／N02 | 持久任务、材料、引文、审计 | [test_discovery_investigations.py](../../tests/test_discovery_investigations.py)、[test_discovery_materials.py](../../tests/test_discovery_materials.py) | 每次模型调查都有价值。 |
| GI-F15／N03 | 宿主审批、载荷绑定与权限 | [test_research_application.py](../../tests/test_research_application.py)、[test_discovery_api.py](../../tests/test_discovery_api.py) | 多人 RBAC 或无人批准正式写入。 |
| GI-F17／N04 | 原生会话作用域与检查点 | [test_discovery_sessions.py](../../tests/test_discovery_sessions.py)、[test_discovery_runner.py](../../tests/test_discovery_runner.py) | 任意 provider 会话互通或本次 live resume。 |
| GI-F02／N03 | 公共 IP、代理／DNS、响应边界 | [test_workbench_network.py](../../tests/test_workbench_network.py) | 绕过 robots／访问限制。 |
| GI-F13／N08 | 工具循环、模型参数与结果校验 | [Application SDK 基础](application-tool-foundation-v0.1/README.md)、[CPA 验收](model-tool-acceptance-v0.1/README.md) | 测试模型通过等于当前 CPA 完整研究 PASS。 |
| GI-F18—F19 | 来源身份与覆盖适配 | [Collector V0.2 依据](openai-source-expansion-v0.2.md) | 持续调度或完整作者匹配。 |
| GI-F20—F31／F34 | 目标增强、机会与实验 | §11、§16 的独立验收任务 | 旧实验、旧 HTML 或供应商宣传不是新能力证明。 |
| GI-F32—F33／N09 | 安装、源码交付、恢复与迁移 | [test_lean_core.py](../../tests/test_lean_core.py)、[运行包测试](../../tests/test_runtime_bundle.py) | 课程同步／新云部署已经完成。 |
| GI-F35—F40 | §1.4、§2.0、§8.1—8.2、§10.5—10.6、§11.1 的已确认目标与待细化需求 | 当前只检查文档、图示与来源；后续用获准场景和阅读样本定义验收 | 多领域完整覆盖、Memory 导入、原生能力扩展、内置浏览器和新报告质量均未由本轮交付。 |

测试文件存在不等于其中所有场景已经实现或通过。当前工作区 `test_lean_core.py` 的两项既有 V0.5 草稿不属于已验证基线，也不纳入本轮文档提交；产品结果须回到对应提交和验收记录确认。

### 14.2 核心端到端验收清单

- 在全新、非私人数据根启动；无数据时空状态真实，未配置研究数据时无静默 fixture fallback。
- 取得一篇获准的真实原文，区分获取时间与发布时间；重复导入不重复，变更保留新版本。
- 阅读、收藏、批注、检查出处、打开对象并返回；重启仍保留，旧批注不能错位。
- 在单独获准的真实模型任务中，自主检索与取证；草稿有准确引用、限制、反证与下一步。
- 提案尚未批准时正式事实／关系／问题不变；准确审阅后只产生被允许的改变，重复／过期批准失败。
- 从保存的成果继续，独立保留新 run／审计／预算；不兼容时停止并导出交接，不假造恢复。
- 真实失败／取消后已有成果可读；模型或网络不可用不隐藏本地资料。
- 用户指出至少一个值得继续的发现，或明确记录没有价值及原因；不靠数量宣布产品成功。

### 14.3 报告规则

每次验证记录代码 commit／dirty 标记、数据类别与来源、命令、环境、结果和未执行项。确定性测试、浏览器 fixture、真实网络、真实模型、用户价值与研究复现分别列出；不把几个分开成功的片段拼成一次端到端 PASS。

本文的文档、链接和 Mermaid 验证不重新证明产品能力。历史全量测试和旧 preview 端口只在 dated 报告或原交接中解释；本轮检查范围及最新实现状态回到 [Current Progress](current-progress.md#current-state)。

<a id="operations"></a>

## 15. 部署、维护、数据保留与协作

### 15.1 现有与目标部署

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    subgraph DEV["本机开发：现有"]
        SRC["源码与前端依赖"] --> BUILD["TypeScript / Vite 构建"]
        BUILD --> STATIC["静态 UI"]
        PY["Python 后端环境"] --> LOCAL["127.0.0.1 服务"]
        STATIC --> LOCAL
    end
    subgraph INST["独立安装目录：现有"]
        WHEEL["wheel 与已安装依赖"] --> SERVER["getinfo.core serve"]
        UI["构建后的 UI"] --> SERVER
        SERVER --> STATE["专用 SQLite 与对象文件"]
    end
    LOCAL -.->|"显式构建／安装，不含私人状态"| WHEEL
    FUT["远期：远程服务／Sites／GPU 交接"] -.-> GATE["认证、存储、运行限制、费用与迁移验收"]
```

**图 GI-D21｜部署视图。** 安装后 serve 不需要 Node 或源码 checkout；开发构建仍需要它们。图中远程方向不是已经部署的服务，更不证明本机后端可直接搬到 Sites 运行。

### 15.2 运维、可观察性与保留

监测至少区分本地读取时延、网络阶段错误、正文可用性、任务结束原因、预算、实际访问引用、模型 token 与未知费用。journal／trace 用于排错，不是研究正确性的证明；不收集隐藏思维链，也不把原始私有轨迹当公共诊断附件。

备份需要数据库一致快照、完整对象集和校验 manifest；恢复到隔离位置后检查 SQL／外键、对象哈希与可读路径。原工作台、安装副本、同盘回滚包、独立备份和磁盘实际释放是不同概念。只证明安装更小，不表示历史空间已经释放。

清理只对精确授权批次执行，不能将旧许可推广到新测试产物、唯一原文、私人研究或备份。本文不删除、移动或自动压缩任何历史数据。定时任务存在配置不等于启用；一个周期职责只有一个批准的所有者，跨机器与托管任务状态需要各自实际回执。

### 15.3 GitHub、Gitee 与聊天的分工

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart LR
    MAIN["私有 GitHub：完整主工程"] --> AUDIT["指定提交、源码白名单、隐私审查"]
    AUDIT -.-> COURSE["Gitee：可运行课程工程与团队开发"]
    COURSE -.->|"有来源的补丁与测试"| REVIEW["主工程分支审阅"]
    REVIEW --> MAIN
    MAIN --> HANDOFF["文档／commit／可阅读成果交接"]
    HANDOFF --> CHAT["其他 ChatGPT Chat"]
```

**图 GI-D22｜协作目标，首次安全源码同步尚未完成。** Gitee 不是只放报告，也不是完整私有镜像；两边共享产品核心，课程侧有独立运行所需代码、依赖、样例、测试与说明。课程 chat 维护报告／分工，本 chat 维护主产品；新想法是输入，不自动改需求。

同步需记录主工程 commit、课程 commit、路径映射、导出内容校验与贡献来源。团队改动在 feature branch 审查回流；有分叉做三方比较，不整目录覆盖、不镜像所有历史、不强制推送、不自动 merge main。只推允许的源码与脱敏依据，不包含 DB、原文对象、凭证、账号档案、私人问题和原始轨迹。

<a id="roadmap"></a>

## 16. 实施路线、任务边界与决策门

**当前停在需求分析。** 先按 [§2.0](#requirements-analysis-start) 确认代表场景、输入输出、权限、失败情形与验收，再决定首个开发切片。本节 M1—M6 保留为基于既有实现的暂定交付路线，不是已经排定的任务；Memory、原生能力和内置浏览器的具体顺序尚未决定。

本节不是授权一次性做完、开启调度或花费资源。每个阶段完成后仍报告未覆盖项；后续 Agent 不得用“主规格写了”代替当前用户授权。

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    B["已有：契约、阅读、研究服务与有限试点"] --> RA["当前：需求分析与场景边界"]
    RA --> GATE{"首个切片与验收已确认？"}
    GATE -.->|"确认后再设计／实现"| M1["M1 干净复现与可共享基线"]
    M1 -.-> M2["M2 完整问题／证据／审阅闭环"]
    M2 -.-> M3["M3 独立受控 Agent 真实验收"]
    M3 -.-> M4["M4 少量目标持续追踪"]
    M4 -.-> M5["M5 报告、机会与个性化增强"]
    M3 -.-> M6["M6 可关闭实验与外部 GPU 交接"]
```

**图 GI-D23｜待需求确认的交付依赖，不是承诺日期。** M2／M3 可有小范围并行测试，但不能绕过原文、审批或真实模型验收。新增愿景不因此被固定为 M5 末尾才考虑；首个切片经需求确认后再调整实现顺序。M6 不成为主工作台的运行前提。

### M1：建立干净、可接手的现有基线

- **覆盖：**GI-F02—F11、F32—F33；优先复用现有界面和服务，不扩产品范围。
- **任务：**按 §13 复现安全测试与空状态启动；核对静态资源、SQL 包装、样例的正文分发边界；整理完整运行依赖与源码白名单。
- **课程交付：**选定主工程 commit，按已确认的同步方式导出必要代码／契约／安全样例／测试；课程环境不要求访问私人库。首次推送前内容与历史分别检查。
- **完成条件：**新环境可安装、运行、读写个人阅读状态；样例和真实资料明显分开；缺数据与无模型不伪装成功；源码映射和验证回执可查。

### M2：把一个真实研究问题接成闭环

- **覆盖：**GI-F10—F12、F14—F17；已有 Agent Memory／Context Engineering 的版本与证据链审计可作为试点素材，不代表整个产品只服务这一研究方向。
- **任务：**比较普通导入与调查材料桥，补齐新材料进入研究读取所必需的适配；保留来源版本、候选、草稿和任务身份，不复制另一份事实库。
- **任务：**在获准范围内完成“选择问题 → 取得材料 → 精确引用 → 草稿 → 提案 → 用户审阅 → 保存问题／线程 → 继续”的路径；核对当前尚未获批正式问题的缺口。
- **完成条件：**一条新原文可在工作台阅读；引用回到确切版本；审阅前无正式变更；重启后继续；失败不会丢失最近已保存成果。

### M3：独立受控 Agent

- **覆盖：**GI-F13、F17、GI-N03／N04／N06／N08。
- **任务：**复用 ResearchApplication／ResearchTools 和现有模型注入，选择一个明确的外部运行路径；不新造任意 SQL／Shell harness，不以 CPA 名称推断协议能力。
- **任务：**分别跑确定性工具循环和获准真实模型：搜索、对象／证据读取、草稿、提案、工具失败、预算、取消与接续。保持独立 run ID、审计与准确审批。
- **完成条件：**在明确安装、认证与权限条件的独立环境完成真实任务，研究记录不依赖某个聊天线程；不支持能力明确 FAIL／PARTIAL；没有未经批准的 canonical mutation；用量与费用边界真实记录。
- **当前阻塞：**新的执行、账号／key、提供者与费用上限未由本文件自动批准；当前默认 native 执行关闭，不得用新 thread 绕过。

### M4：低频、少量目标追踪

- **覆盖：**GI-F01、F18—F19；使用已验证的少量来源和身份，从一个对象／一个渠道开始。
- **任务：**复用候选发现、来源角色、文档版本和变化状态；补 per-work 身份依据、去重、退避与 coverage；核对已有 dispatcher 与当前分支兼容，不从零盲造 scheduler。
- **完成条件：**限定窗口内显示实际尝试／成功／失败／未尝试、正文与时间；不因访问失败宣称对象不活跃；变化未经审核不改事实。
- **调度条件：**重复手动质量通过后，用户确认唯一所有者、周期、目标、预算和通知策略；实际启用状态及首轮回执进入 Registry。

### M5：报告、机会与个性化

- **覆盖：**GI-F20—F29、F31。报告和可解释机会先建立最小闭环，再分别接入双语、主题、媒体与机会类型，不能一次改变全部变量。
- **任务：**报告从已有分析／来源版本渲染；每条可进入对象或原文；完整合格材料不因未入精选而丢失。机会保留反证、个人已知约束和待调查问题。
- **任务：**招聘／招生／比赛分别确认官方来源、字段、日期与资格规则；RAG、记忆及翻译按各自版本／权限策略实现与比较，复用当前 UI 模式。
- **完成条件：**用户能查到未精选材料，能核对机会依据，能识别未知资格和失效日期；译文失配不可显示；记忆撤销不继续影响新上下文；用户实际价值与系统指标分别报告。

### M6：隔离研究实验与远期预留

- **覆盖：**GI-F30、F34 及另行批准的增强实验。
- **任务：**先冻结比较问题、任务集、baseline／treatment、数据许可、预算、评价与停止规则，再训练或调用决策器。外部 GPU 实验在独立工作区执行，并按版本／回执返回结果。
- **完成条件：**可复现对照和失败分析，允许无提升；关闭实验模块后主工作台仍可工作；未授权时没有新增算力或付费资源。

### 16.1 接手前必须处理的决策门

| 门 | 未决内容 | 默认安全行为 | 解除需要的依据 |
| --- | --- | --- | --- |
| DG-01 真实模型与费用 | 使用哪个当前可用 runtime／provider、账号与具体收费边界 | 不发新模型请求，不静默 fallback | 用户批准范围、能力探测和费用／调用上限。 |
| DG-02 长期调度 | 所有者、周期、来源、并发、失败与通知策略 | 手动、无新 timer | 明确授权、Registry 记录及实际运行回执。 |
| DG-03 新视觉 | 双语／主题／新增导航与布局的具体交互 | 保留 Approved Figma | 对应节点／交互批准及视觉验收。 |
| DG-04 RAG／记忆 | 检索器、索引、外发范围、删除与保留 | 使用已有检索，不外发私人材料 | 代表任务对照、权限／删除规格与用户决定。 |
| DG-05 公共源码交付 | Gitee 白名单、初始 ref、第三方再分发与反向补丁规则 | 不镜像私人仓库历史 | 内容审查、版本映射、独立运行验证和推送授权。 |
| DG-06 云／GPU／发布 | 宿主限制、认证、数据库迁移、成本与结果回收 | 本机运行，无新资源／发布 | 可行性、预算、备份恢复与单独批准。 |
| DG-07 新领域／接口 | 当前模型是否真正缺字段、机会等类型如何复用 | 不擅改冻结 DTO，不猜未实现 endpoint | 具体矛盾、兼容设计、样例与批准。 |
| DG-08 浏览与原生工作区 | 登录与授权 Agent 的目标已确认；会话、动作、宿主和安全边界仍待细化 | 不安装浏览器宿主、不读取账号或放宽 worker 权限 | RA-01 的具体场景验收、RA-04 权限／预算确认、技术验证与单独运行授权。 |

这些门不是把设计责任推给实现者：它们明确了未定范围与禁止猜测的默认值。本文足以定位和推进已有／已批准功能；尚未批准的产品取舍不能被包装为“独立 Agent 可不问人完成全部愿景”。

<a id="takeover"></a>

## 17. 独立 Agent 接手协议

### 17.1 启动与任务路由

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"Inter, Noto Sans CJK SC, PingFang SC, sans-serif","fontSize":"15px","primaryColor":"#eef4f6","primaryTextColor":"#24343c","primaryBorderColor":"#637b87","lineColor":"#637b87","secondaryColor":"#f3f5f4","tertiaryColor":"#ffffff"}}}%%
flowchart TB
    START["接收明确任务"] --> CHECK["检查分支、dirty 状态和当前进度"]
    CHECK --> READ["读主规格相关章节与契约"]
    READ --> GATE{"任务授权、资源和决定是否齐全？"}
    GATE -->|"否"| STOP["报告具体缺口，不替用户猜决定"]
    GATE -->|"是"| BASE["隔离样例与基线验证"]
    BASE --> WORK["最小实现、测试与审阅"]
    WORK --> SAVE["准确交付、提交与核实同步"]
```

**图 GI-D24｜工程接手流程。** 这不是自动运行研究或创建新聊天的批准。执行器应先检查已有工作，而不是按本文重做已经存在的模块。

### 17.2 逐项检查

1. **确认身份：**读取 AGENTS、本文 §0—§3 和当前进度；记录仓库、实际 ref、基线与任务范围，不默认 main 最新。
2. **保护现场：**列出 dirty／untracked、现有 worktree 和资料边界；不把别人的改动放入提交，不删除证据或旧库。本轮已知测试草稿和 egg-info 不是已批准新功能。
3. **定位需求：**任务对应哪些 GI-F／GI-N、哪个阶段、哪些接口／测试？如只是文档工作，不运行模型、采集、调度或数据迁移。
4. **查权限与门槛：**缺密钥、原文、身份依据、运行授权或产品决定时明确报告 DG 编号；不能用公开搜索猜私人资料或换低质量样例凑成功。
5. **建立基线：**使用新、可区分的数据根，grounded／synthetic 分开；先跑相关测试，记录失败／skip，不以旧回执替代新命令。
6. **实现最小改变：**复用服务、DTO、版本与身份 ID；先验证失败场景再改行为；UI 先核对应 Figma，不为便利重开架构。
7. **分层验收：**单元／接口／浏览器／真实来源／真实模型／用户价值分别报告；研究结果的作者陈述、历史解释、未复现实验和 synthetic 测试分别标注。
8. **安全交付：**检查明确的暂存白名单、秘密与私人内容；提交 coherent 改动到 feature branch，按仓库规则推送并核对远端 SHA／文件；需要时 Draft PR，不自动 merge main。
9. **更新同一套入口：**状态改 current-progress，稳定语义改本规格／对应契约，原始回执留其位置；不不断创建并列总报告，不自动向其他聊天发消息。

### 17.3 接手完成的最小交付

交付应包含：实际改变、代码／文档路径、commit／branch／PR、执行的命令与环境、测试和未执行项、真实来源／模型结果、数据变更／迁移、隐私排除、已知限制与明确下一步。只写“完成”“PASS”或测试数量不够。

当任务以研究为目标时，另交可阅读的原文／证据入口、主要解释、反证、未决问题与继续路径；当任务只是工程修复时，不顺带宣称科学发现。不能保证另一 Agent 只看文档就具有用户账号、机密原文或任意外部服务。

<a id="sources"></a>

## 18. 来源、变更与历史恢复

### 18.1 核心依据

| 类别 | 固定入口 | 使用边界 |
| --- | --- | --- |
| 当前状态 | [Current Progress](current-progress.md#current-state) | 唯一滚动状态入口，区分验证日期与文档日期。 |
| 领域／搜索／监测 | [领域模型](../architecture/research-intelligence-model-v0.1.md)、[搜索](../architecture/search-semantics-v0.1.md)、[监测](../architecture/entity-monitoring-v0.1.md) | 保留语义；不能把冻结时的实现范围当今日部署状态。 |
| UI 行为与读取 | [V0.2 行为](../architecture/ui-backend-contract-v0.2.md)、[UI 读取语义](../contracts/ui-read-model-v0.1.md)、[TypeScript](../contracts/ui-read-model-v0.1.ts) | 准确字段／版本以契约和适配为准，不在本手册复制第二份 schema。 |
| 视觉与对照 | [Approved Figma](../architecture/figma-visual-source-of-truth.md)、[实现对照](../architecture/figma-workbench-alignment.md) | Figma 文件 `ZW3xEOqpb1UXUdXSzm0rwG`，批准页／节点见 §8；本轮未读取实时画布或改设计。 |
| 文档／原文基础 | [版本模型](../../src/getinfo/source_documents/versioning.py)、[Repository](../../src/getinfo/source_documents/repository.py)、[schema](../../src/getinfo/storage/schema.sql) | 模型存在不保证每条历史记录都有全部字段或锚点。 |
| 研究／运行 | [应用基础](application-tool-foundation-v0.1/README.md)、[Agent 试点](agent-native-discovery-v0.1.md)、[Lean](lean-core-v0.1.md) | 确定性、历史 live 与当前执行配置分别判断。 |
| 安全 fixture | [自包含包](ui-grounded-fixtures/model-v0.1/design-handoff/README.md)、[JSON](ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json) | Grounded／synthetic 分开，正文省略是显式分发边界。 |
| 历史与恢复 | [历史经验](../history/getinformation-attempts-and-lessons.md)、[恢复阅读](recovered-reading-v0.1.md)、[来源索引](getinformation-source-index.md) | 按相关问题查阅，非默认完整上下文。 |

本轮核读的是可访问仓库、接口、schema、现有测试、验收说明和已有语义交接；不宣称读完所有聊天或所有私人研究记录。本规格没有导入私人问题、文章全文、数据库或账号。课程文档可以提供需求表达与方法参考，但不是自动获得主工程批准的新增功能。

新增愿景依据本 chat 中用户明确提出的目标；浏览器、记忆及原生能力的外部说明仅作为需求边界和后续方案参考，官方来源见 §8.2、§10.5—10.6。官方产品支持某功能不代表 GetInformation 已接入，也不自动授予可嵌入接口、账号权限或费用额度。

### 18.2 维护规则与本次检查点

- 稳定设计改变时同时更新相关图、需求映射、接口／数据依据、测试及限制；状态变化只更新当前进度和必要引用，不复制一套总数。
- 图与正文冲突时先核实际代码、批准契约和原始依据；不能让一张更漂亮的新图覆盖旧失败证据。
- 已验证实现基线仍见当前进度。本轮只升级文档、增加入口链接与图示，不重新验收全部产品能力，不启用任务、模型或云资源。
- 原 2026-10-16 总交接完整保留在下方。其历史端口、旧 Make 下一步和旧模型状态不再作为现行开发任务；引用旧章节仍可用于追查。

**变更记录：2026-10-30。** 在既有总交接中整理完整愿景、40 项功能需求、9 项质量要求、33 幅设计／流程视图、现有接口、复现路径、阶段验收、未决门与独立 Agent 接手协议。补入多领域统一入口、个人 Memory、原生 Agent、内置研究浏览器与阅读质量目标，当前从需求分析开始，不进行产品实现。保留原始历史说明，首页／进度／系统地图继续保持简明入口。用户已选 Orbisarium，并确认 AI／CS 首轮重点、日常打开主线、补读优先／今日标明／未读与新发布分开及登录／授权 Agent 方向；准备更新和验收工作稿仍待逐项细化。

## 历史附录：原始交接

<a id="historical-handoff-2026-10-16"></a>

<details>
<summary>历史参考：2026-10-16 总交接原文全文（非当前规格，不默认注入 Agent 上下文）</summary>

以下原文完整保留。内部的 `Latest`、“当前”“下一步”、模型与端口只适用于各自记录日期。未决设计不能因保留在这里就覆盖正文、冻结契约或现行代码。

# GetInformation — Current Chat Handoff

Status: active high-fidelity semantic snapshot.

Updated: 2026-10-16 (private recovered reading and investigation timeout fix; frozen domain/contracts and Approved Figma unchanged).

Start with [current-progress.md](current-progress.md) for the verified GitHub
implementation checkpoint, latest feature branch, Draft PR and next task. This
longer handoff preserves detailed context; it is not a second progress tracker.

## Latest Agent-native Discovery V0.1

The [private recovered-reading follow-up](recovered-reading-v0.1.md) makes the five
reviewed historical trails and their companions readable in the existing App:
28 private documents, 92 resolving local links and two explicitly unavailable
historical attachments. The installed timeline now has 151 records. None of this
promotes an old claim, creates a canonical question/thread or verifies an experiment.
Filtered journal reads fix the saved-investigation timeout without new caches,
schema changes or relaxed provenance. Original protected/pilot DBs are unchanged;
installed reading changes have a verified local rollback clone. All private input,
raw evidence/questions, databases, screenshots and cleanup manifests stay local.
New test-output cleanup is HOLD, with no inherited approval or deletion. This
supersedes earlier statements that the recovered digest exists only outside the App.

The [Lean Core follow-up](lean-core-v0.1.md) now provides an installed local
read/handoff bundle, Workbench-only default API profile and optional media/PDF
imports. The user explicitly prohibited new native execution sessions this round;
saved research and safe handoff are validated instead of rerunning Start/Continue.
Legacy paths remain explicit compatibility tools, not default product execution.
Knowledge ownership and decision evolution live in the existing
[recovery decision guide](legacy-recovery/architecture-decisions.md). The
[disposable-test exception](../operations/disposable-test-retention-v0.1.md) was
subsequently approved for its exact batch. [Execution](../operations/disposable-test-execution-v0.1.md)
removed 13,051 regenerable files / 2.24 GiB allocated, with 65 held hashes and all
product DB hashes unchanged. The initial read-only-parent failure remains partial;
explicit same-batch resume restored all 25 parent modes. No unique-data deletion
or independent-backup claim; no standing approval for another batch.

The following section records the earlier real-model pilot, not fresh Lean runs.

The [implementation and acceptance guide](agent-native-discovery-v0.1.md) connects
the official isolated Python Codex SDK to existing ResearchTools through a narrow
stdio MCP adapter. GetInformation owns durable investigations, version-bound draft
analyses, public sources and reviewable proposals. The native thread is replaceable
execution metadata; CPA is not a silent fallback. First pilot: Agent Memory /
Context Engineering, manually started, no experiments or active subscriptions.

The first two genuine investigations saved readable source-backed drafts. The
continuation actually revised the initial novelty assessment using further prior
work/artifact documentation, rather than just repeating a news summary. Source
statements remain author-reported; no independent replication or proven innovation
is claimed. The user judged the continuation worthwhile and selected version and
evidence-chain auditing. Recovery concurrency failures remain partial/failed, not
successful acceptance. A final post-restart recovery did succeed: exact source
quotes and pointers resolve, no new captures or canonical changes. Execution success
does not resolve the scientific lineage gap. Prior schema/approval failures stay failures. Refer to the concise
progress file for final tests and current remaining acceptance gates.

The user approved only existing Activity Start/Cancel/Continue, Reader results and
Context Approve/Reject states. No new navigation, pane widths or Approved Figma
changes. Related Library objects and exact cited clean versions open using existing
read APIs, without changing frozen DTOs. Session, Origin, reference and reviewed-hash
checks remain enforced. Candidate retention is not verification or subscription.

The approved A1-A3 follow-up retires the legacy macOS private-source trigger
(disabled/unloaded, preserved files), adds scope-checked native continuation with
independent run audits and records actual owners/states in the
[Automation Registry](../operations/automation-registry.md). Keep engineering in
this existing project chat; the ChatGPT discussion remains the learning space.
The old heartbeat stays paused. Registry installation does not authorize scheduling.

The protected Workbench is a read-only backup source. Pilot writes use its verified
isolated clone; private raw questions, drafts, source bodies, credentials, databases
and native runtime files are excluded from GitHub. Local backup does not authorize
legacy deletion. Old storage/collector gaps below are historical context, not work
that must run before this now-approved manual discovery path. No old timers, cloud
resources, graph database, GPU jobs or main merge were enabled.

## Latest OpenAI / Researcher Source Expansion V0.2

The [Collector V0.2 report](openai-source-expansion-v0.2.md) adds inactive official
channel inventory, small public-source adapters, evidence-preserving personal
profile discovery, explicit event dedup, coverage and a trusted-host observation
bridge. One bounded local pilot has 21 usable source captures, 7 readable-text
sources, 9 blocked/failed/unattempted sources and 65 inactive discoveries. There
are 322 candidate projections (234 dated in the 90-day window, 88 undated), not
322 research articles. Main-site 403, S2 429, Karpathy robots unavailable and
YouTube RSS robots exclusion remain explicit; inaccessible never means inactive.

Four of five acceptance cases pass. RSS/Changelog retain two versions for one
GPT-6.1 Sol release; three public homepages support nine deduplicated profile
links; two public-version observations produce pending SignalViews, no canonical
writes. The new-paper exact-author case remains GAP: a historical homepage-owned
tau-bench linkage is supported per-work, but OpenAlex's recent XMPIaaS result
shares a possibly mixed author cluster. It stays a candidate, excluded from
supported entity timelines/coverage, until it has per-paper identity evidence.
No current employment, global author identity, or independent corroboration is
inferred from those records.

Final data lives in ignored `artifacts/runs/2026-10-12/collector-source-expansion-v02/final/`;
earlier `live/` and `validated/` derived drafts are not current results. The manual
transport used 36 of 48 top-level attempts; completion reused verified originals.
Zero-network replay and hash/integrity checks keep first drafts and source
receipts intact. USD 0 cash estimate, no keys/models/cloud; OpenAlex separately
reports USD 0.0041 quota-priced usage. Frozen DTO, design packet, live DB, active
source/people registries and frontend tree stay unchanged. No schedule/monitoring,
new API, migration or WebUI/Figma change; existing Library integration remains.

Final validation: 2,853 backend tests passed / 41 optional skips, 146 scoped tests
passed, Python/strict TypeScript passed; 62 guide/plan local links resolve. Saved
version/transport/source hashes and SQLite integrity pass. Frozen export has no
dangling object/revision/provenance refs. Independent empty-archive replay uses
zero network calls and matches the final data exactly.

Next is scoped per-work identity proof and compliant blocked-channel access, not
broad crawling or automatic canonical promotion. See the report for exact files,
coverage dimensions, adapters, tests, receipts and remaining gaps.

## Latest OpenAI / Public Person Source Exploration V0.1

The [public-source exploration](openai-x-access-exploration-v0.1.md) adds real
Developer Blog, Markdown Changelog, revision-pinned Cookbook/math and historical
official CDN PDF captures. The isolated archive has 13 readable texts (including
indexes/profiles, not 13 news items), 28 received-response hashes and 13 image URL
references. Official RSS yielded 1,287 entries; 180 metadata items fall within
2026-07-11 through 10-11 Shanghai dates. Main-site article capture still returns
403. Manual web-tool readability is not counted as local collector recovery.

A narrowly tested Accept-media fix added JSON/plain text: two public GitHub API
calls initially returned 415, then succeeded in a new preserved receipt. The
existing Developer Blog extractor misses visible publication dates; this probe's
offline manifest carries DOM-derived dates without modifying the old receipts.

Four personal sites confirm canonical X links; eight person/author candidates
retain dated/unknown affiliations, with three existing roster IDs reused. Fresh
X/FxEmbed/oEmbed automated requests were robots-policy excluded; new post bodies
and timeline content remain zero. This scoped policy check does not invalidate
the earlier 10-09 FxEmbed response receipts or prove the service has stopped.

102 focused regression tests and offline hashes passed. Live Workbench DB,
frozen DTO/packet, frontend/Figma and active source registry are unchanged; no
preview restart, timers, model/paid API calls or domain promotion. The artifacts
are ignored local files. Next is bounded official-channel/date adaptation and
a separately validated, compliant X access path, not broad monitoring.

## Latest Official Collector Backfill V0.1

The [official collection report](official-collector-backfill-v0.1.md) supersedes
the earlier DeepMind timeout result below: an opt-in host-configured public DNS
route, preserving public-IP pinning/TLS validation, now retrieved real article
bodies. Official RSS/sitemap/list/document adapters, source-bound Markdown,
publication precision, canonical URLs and image metadata are covered by tests.

One isolated local archive contains 1,066 unique documents: 61 dated articles
in 2026-07-09 through 2026-10-09 (Shanghai), 24 older Engineering classics and
981 current Claude Developer/Code documentation snapshots. There are 527 unique
image URL references and 16 downloaded/hash-checked bitmap samples. OpenAI
remains PARTIAL: 14 recent RSS metadata records, zero article bodies (403).
Four stale Anthropic addresses redirected outside their channel allowlist.
Known candidate handling does not certify whole-site, all-language or media
completeness; documentation snapshots are not newly published news.

Latest full regressions: 2,768 passed / 41 optional skips; scoped capture,
network, storage and reading checks: 116 passed. Original/body/image hashes,
SQLite integrity and zero-network receipt replay passed. The readable local
archive and response receipts are ignored artifacts, not GitHub publications.
Live Workbench DB, frozen DTO/packet and frontend/Figma remain unchanged; no
timers, model calls, monitoring, cloud resources or preview restart. These are
public captures, not verified Signals or AI research conclusions. Next remains
the narrow capture -> Observation/CandidateChange bridge with explicit review,
and a separately scoped compliant OpenAI body-access gate.

## Latest Source Channel Recovery V0.1

The [channel report](source-channel-recovery-v0.1.md) records a bounded transport
repair: host-configured loopback proxy with public-IP pinning, phase-labelled
errors and bounded gzip decoding. Anthropic team pages are excluded from news
selection. No arbitrary proxy input, access-control bypass or unlimited retries.
The original OpenAI direct/proxy comparison succeeded on both routes, so proxy
omission is not claimed as the sole cause of prior timeouts.

Fresh public probes obtained exact ReAct metadata and cs.AI RSS, readable pages
at 9/10 existing Neo Lab/Atlas entrances, and a known X post plus two public
timeline items through third-party FxEmbed. These are not verified domain facts,
complete timelines or today's news. RSSHub/DeepMind body connections still failed;
OpenAI's candidate body returned 403, and Physical Intelligence/OpenAlex returned
429. Google Scholar bulk capture was not attempted or claimed implemented.

Separate bounded article reads saved Thinking Machines and a dated Anthropic
research article only in new isolated stores, with duplicate/body round-trip
checks. A Kyutai shell was rejected. The repaired official selection was replayed
against those saved real Anthropic responses without another network call.
All 164 scoped regressions passed, including 27 network cases and two new
Anthropic selection regressions; no skips.
Protected Workbench DB/DTO/packet hashes remain unchanged. The runtime/backend
preview has not been restarted; implementation validation is not deployment.
No UI, domain, schema, model, monitoring, timer or cloud-resource changes.

Next remains the allowlisted real capture -> DocumentVersion -> Observation /
CandidateChange bridge, with explicit review before Signals/assertion revisions.
Per-site body/date adapters, arXiv shared rate controls and honest X-cache dates
are separate remaining gates, not solved by enabling all legacy collectors.

## Latest System Map And Collector Audit

The [system map](getinformation-system-map.md) distinguishes the Research Workbench
Web Frontend / Presentation Layer from application, domain, collectors and storage.
Current position is the Library read-only integration milestone, not an automatic
research-monitoring product. A separate [collector audit](collector-verification-v0.1.md)
reran 127 focused tests (all passed) and attempted one candidate from each of the
three manual-refresh sources in an isolated store: OpenAI timed out, DeepMind feed
worked but its first article timed out, and Anthropic captured a team page rather
than dated news. Technical capture PASS is not news-acceptance PASS.

The next data gate is article-level selection/network diagnosis, then a narrow
real collector -> DocumentVersion -> Observation/CandidateChange bridge. The
existing deterministic research capture tool is not a web fetch. Reuse the frozen
workflow and explicit approval; do not import captures as supported facts. AI
session/approval transport remains a separate next gate. This audit does not
change UI/domain/collector code, enable timers/model/cloud jobs, or certify current
X/Scholar/private-feed access. Protected live DB/DTO/packet hashes are unchanged.

## Latest Library Integration V0.1

The [integration and validation guide](library-integration-v0.1.md) records the
first existing-WebUI research read journey: grouped ReAct search -> snapshot ->
filtered neighborhood -> relation/assertion -> evidence -> original/version or
repository excerpt. Workbench Stream/Directory and persistent reading/annotations
remain separate and intact. Prepared GROUNDED research is explicit, not live
monitoring. SYNTHETIC coverage is test-only; the preview does not expose it.

Branch: `codex/library-integration-v01`, from the separately pushed Make handoff
checkpoint `24fa0da`. Local integrated preview: `http://127.0.0.1:5177/`; 5176 is
the historical Make export. The preview has independent stores, 100 hash-checked
public archive documents and the audited research packet, not the live Workbench
database. No new migration, model call, timer, monitoring or canonical write.

The client uses frozen DTOs and existing application GETs. One concrete HTTP gap
was filled: an existing repository SourceRef can now be resolved through a thin
read-only `/sources/resolve` adapter, not arbitrary filesystem access. Search,
profile, context and source errors have explicit retry/omission states. Four-width
checks cover 1440/1024/876/390, preserved scroll and existing annotation persistence.
The full regression also found/fixed Markdown component remounts clearing text
selection when the annotation toolbar opened; visuals/storage did not change.

The graph remains a small locator preview awaiting final visual review, not a
new ontology or a permanent semantic layout. Read the guide for exact files,
scope, screenshots and remaining gates. No main merge is authorized. Next:
review this working Library with the user; AI Session/approval transport and
fresh live CPA acceptance remain later, separately scoped work.

## Latest Make To Work Engineering Handoff

The [recovery/comparison report](figma-make-engineering-handoff-v0.1.md) pins the
uploaded ZIP and Make Git revision `3fa2d6a69906bacbe331e616407b04198f38743e`;
all 59 files match byte-for-byte. The isolated export builds and its desktop
ReAct/evidence journey runs. Four-width screenshots expose severe narrow-screen
Reader clipping, lost workspace scroll and an Escape/Operations bug; recovery
PASS is explicitly not integrated-product acceptance.

Historical recovery branch: `codex/make-engineering-handoff-v01`, based on
`61af9be`, now checkpointed as `24fa0da`. Keep the Make repository as a pristine historical source. That pass
adds a handoff and reproducible browser probe, not a WebUI replacement, API
integration or main merge. Existing Workbench DB and frozen fixtures
remain unchanged. Live approved Stream/Library were inspected; later Make plans
record visual differences that require precedence review, not silent redesign.
Next: typed research GET adapter -> grouped Library search/snapshot -> filtered
neighborhood/evidence -> contextual AI transport -> trusted approval transport.
Existing Workbench persistence/annotations/manual acquisition remain reusable;
monitoring and autonomous canonical writes stay off.

## Latest Bounded Recovery And Make Handoff

CPA Responses checkpoint **`ecfa7ea`** is pushed to **`codex/workbench-learning-01`**,
not merged to `main`. The [generation diagnostic](model-tool-acceptance-v0.1/cpa-final-generation-diagnostic.md)
then compared the same failed final-stage input: nonstream returned 408, SSE
completed. An opt-in SSE acceptance adapter was tested and the old isolated run
resumed with two model requests: one successful draft write, then a complete
answer passing the existing citation checks. Prior proposals, canonical state,
Workbench DB and frozen packet remain unchanged. This is **saved-context recovery
PASS**, not a fresh full acceptance or proof that the upstream timeout cause is
resolved. No reasoning was reduced and no hidden reasoning was exported.

Use the [Make continuation prompt](prompts/figma-make-read-research-bridge-v0.1.md)
for the existing approved surfaces. Read-only fixture navigation and a plan-only
contextual AI interaction are separate scopes. At that recovery checkpoint the
frontend still used Workbench data only. Library read-model integration is now
recorded above; HTTP AI run/approval commands remain unimplemented. No monitoring
or Approved Figma redesign is enabled.

## Prior CPA Operational Check (2026-10-07)

The [Responses/model-routing update](model-tool-acceptance-v0.1/cpa-responses-update.md)
supersedes the old active mini override. Primary CPA routing is now
`gpt-6.1-sol` at requested `xhigh`; bounded extraction uses `gpt-6-luna` at `max`.
Native tools use Responses, not Chat Completions. Exact citation checks remain
strict, with safe tool feedback and one bounded final-answer repair. CPA was
upgraded to Homebrew 8.0.15, with private rollback backups; upstream 8.0.17 was
ahead of the formula. Both models pass the post-upgrade protocol recheck, which
does not itself establish full autonomous research reliability. The linked
report distinguishes protocol checks from complete tasks. The post-upgrade Sol
task created two pending proposals and passed a real approval pause, but its
final-analysis request still returned upstream HTTP 408: overall PARTIAL, not
an accepted research report. Deterministic regressions pass. No frontend, frozen contract, canonical fact,
production monitoring or Workbench database change is included.

## Application Service / AI Tool Foundation

The approved next phase adds an opt-in `ResearchApplication` over existing
SQLite/Dossier/read-slice storage, thin read API and safe typed tool registry.
See the [implementation, endpoints, permissions and offline trace guide](application-tool-foundation-v0.1/README.md).
HTTP and tools consume the same operations; frozen `ui-read.v0.1` is unchanged.
The default Workbench API/UI remains unchanged. No collector/timer is enabled.

Portable fixture checkpoint `b2aff1a` is pushed on `codex/workbench-learning-01`.
The original Research Agent spike used Agents SDK with an injected deterministic
model, not a live CPA/OpenAI request. Later live CPA checks are recorded above;
the following foundation results remain historical. Grounded ReAct has no existing question:
the run records that gap, stores draft analysis and proposes a pending inquiry.
Canonical facts/questions/threads remain unchanged until trusted-host approval.
Identity/destructive tools are unavailable to the model. SDK dependency conflict
with FastAPI is contained in a clean separate test environment, not a backend
upgrade. Successful offline orchestration did not verify live authentication or
reasoning quality. Later live checks verify basic protocol/auth availability,
not full research reliability or production monitoring.
Approval grants bind the exact operation and full review payload, not just a
proposal ID. Both assertion endpoints and final answer citations are checked.
Final foundation validation: 2684 backend tests passed, 40 optional cases
skipped; six SDK tests and 80 fixture tests passed separately. The foundation's
21 intended repository files form the application/tool foundation checkpoint on
`codex/workbench-learning-01`, separate from the earlier export checkpoint.
Exact files and receipts are in the linked guide; live provider integration,
frontend integration and production monitoring are not included.

Repository: https://github.com/GeorgeMENGLeMon/my-information-research-lab

## UI Fixture Export Completion

UI Contract Acceptance passed; the frozen architecture/read contracts are not
reopened. The latest pass supplies a [portable fixture packet and consumption
guide](ui-grounded-fixtures/model-v0.1/design-handoff/README.md): normalized views,
resources, inline provenance, document excerpts and separate GROUNDED/SYNTHETIC
namespaces. It adds fictional positive Network/canonical-profile coverage and
retains genuine entity-bound grounded Signals without inventing bindings.

At that export-only pass, the packet was versioned and deterministic. Full article bodies remain explicitly
omitted; no API endpoints, frontend/Figma edits, monitoring, runtime database
changes or new migrations were included. It stopped at fixtures/validation.
The subsequent application foundation above checkpointed that packet as `b2aff1a`.

## Approved Minimal Backend Slice

Architecture V0.1 is now approved. The newest authorization is **one deterministic
backend vertical slice**, not broad production implementation. See the
[implementation and reading guide](research-read-slice-v0.1/README.md) and
[scoped plan](../superpowers/plans/2026-10-06-research-slice.md).

The opt-in `getinfo.research_slice` adapter reuses SQLite, source-document versions
and Dossier storage. Immutable assertions and monitoring commands derive the
frozen read models; real ReAct inputs and fictional monitoring/research scenarios
use separate databases and exports. No new API, migration, collector, model call,
timer, graph database or frontend/Figma integration is part of this slice.
An explicit review gates the Signal and a separately approved assertion revision.
This does not make the production monitoring system complete.

No commit/push is requested for the new implementation in this turn. The following
Architecture Freeze section describes the earlier documentation-only checkpoint,
not the current implementation authorization.

## Architecture Freeze Review Checkpoint

The 2026-10-06 user authorization is to commit/push these artifacts on the existing
branch, not to start production implementation. The final contract includes
snapshot/fact cutoff and freshness; explicit correction/retraction/supersession;
CaptureResult → Observation → CandidateChange → verified Signal → optional
AssertionRevision; explained search fields; and per-neighbor relation/evidence/
verification/history context. Offline fixture regeneration does not redate source
observations. See the fixture validation receipt for checks, not deployment proof.

At that earlier checkpoint the scope was documentation and offline fixtures only: **do not begin
broad implementation or database migration until the model is approved**.
Read [Research Intelligence Model V0.1](../architecture/research-intelligence-model-v0.1.md),
[UI read contracts](../contracts/ui-read-model-v0.1.md) and
[contract fixtures](ui-grounded-fixtures/model-v0.1/README.md) first for this pass.

The proposed semantics have two peer axes: what the user tracks, and why they
investigate through questions/threads. Generic assertions adapt existing profile,
relation, document and Dossier records; no universal ProfileClaim table is assumed.
Core/Network/Context/History are query groups, not confidence rings. Evidence acts
on answers/claims/hypotheses, not questions. Discovery never implies tracking.

The [2026-10-04 data audit](ui-grounded-fixtures/README.md) found useful local
reading/directory records but no populated career-fact/research/evidence graph.
Grounded and fictional design cases are separate. Existing visuals, code,
runtime database, timers and cloud resources were not changed by this checkpoint.
No commit/push or live Make/Figma inspection is claimed for 2026-10-05.

The following September design history remains useful but is not a fresh runtime
or Make-status verification. Approved Figma visual authority remains unchanged.

## 1. Product identity

GetInformation is a personal CS/AI research-intelligence workspace.

Core loop:

`Observe → Understand → Connect → Judge → Continue`

The goal is not maximum information volume. It is traceable, accumulative, personalized research understanding that helps decide:

- what to read next;
- which people/labs to follow;
- which research directions matter;
- what to reproduce;
- what questions/opportunities to pursue.

The product is not:

- a paper-only search engine;
- an endless bookmark list;
- a generic chatbot;
- a daily long-form generator;
- a decorative global knowledge graph.

## 2. Current mental model

The strongest product-language summary from the design discussion is:

- **Stream = temporal exploration**
- **Library = semantic exploration**
- **Reader = deep understanding**
- **Context / Evidence = verification and continuation**

These are not independent apps. They are four views/functions of the same research workstation.

## 3. Visual authority

Approved visual design is authored in Figma first.

Figma Design file:

https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/01-%E2%80%94-GetInformation-UI

Approved page:

- `07 — Approved Visual Spec`
- page node: `70:2`

Canonical implementation nodes:

- Stream: `70:7` — `Stream / Approved Desktop`
- Library: `70:123` — `Library / Approved Desktop`
- visual rules: `70:242`

Authoritative repository rule:

`docs/architecture/figma-visual-source-of-truth.md`

Work/Codex must not silently reinterpret approved layout, spacing, density, border treatment, typography hierarchy, pane widths, component composition, or motion.

If engineering requires a visible design change:

`Figma approval first → repository contract update if durable → code implementation`

Figma controls visual form; repository/data semantics control truth. No visual mock authorizes fabricated evidence, verification or relationship state.

## 4. Approved Stream direction

Stream is a continuous chronological surface, not a stack of independent cards.

Approved direction:

- 64px global rail;
- ~340px Stream column;
- subtle vertical time spine;
- avatar/entity node aligned to the spine;
- default events have no enclosing card border;
- selected event uses a quiet light background + small radius;
- date groups such as TODAY / YESTERDAY remain lightweight;
- unread state is a small blue dot on the **right metadata/timestamp side**, not beside the timeline node;
- Reader remains the visual center.

Important semantic distinction:

- left timeline node/avatar = chronological position + entity;
- right blue dot = user unread/read state;
- timeline spine = chronology only, never causality.

## 5. Approved Library direction

Library is a semantic-exploration surface with two projections over the same underlying objects:

- Graph = local semantic exploration;
- List = direct lookup/filtering.

Desktop structure:

- 64px global rail;
- ~340px local Graph/List pane;
- flexible selected-object profile/main pane;
- ~320px Target Context rail.

Graph language:

- Obsidian/wiki-like local point graph;
- point nodes + lightweight adjacent labels;
- selected node strongest;
- factual edge = solid;
- similarity edge = dashed;
- hypothesis edge = dotted/distinct;
- relationship labels appear on demand, not permanently everywhere;
- graph is navigation context, not the canonical database.

Target Context may include:

- selected relationship summary;
- Recent Activity using a compact vertical timeline;
- Sources & coverage.

## 6. Navigation decision

Primary workspaces:

- Stream
- Library

Secondary utility:

- Operations

Operations conceptually consolidates:

- Sources
- Activity

Reader-local Context/Evidence is not global navigation.

Saved remains a Stream filter/article action, not a primary destination.

Future AI Workspace / Notebooks / Opportunities must not appear as fake navigation until they have usable workflows.

## 7. Figma reference-pack cleanup

To avoid Figma Agent failures when reading visual references across pages, key Prototype references were copied onto the same approved page.

Current canonical same-page reference section:

- `REFERENCE PACK — LOCAL VISUAL SOURCES — DO NOT EDIT`
- node: `80:57`

It includes local copies/references for:

- Workbench All
- Evidence Inspector
- Target Profile
- Focus Selector
- Highlight Toolbar
- FocusChip components
- ProcessingBadge components
- EvidenceBadge components
- TimelineItem components

Earlier duplicate overlapping reference packs were removed. The remaining pack is reference-only and not an implementation frame.

## 8. Existing real WebUI baseline

The repository already contains a real React Workbench; do not restart from a mock shell.

Before the latest visual redesign, the real product already supported:

- English Stream UI;
- compact Stream controls;
- search;
- Focus;
- All / Unread / Saved;
- Reader;
- Context / Evidence;
- Target Profile;
- version-bound highlights/notes;
- local Library index/detail;
- People / Labs & Teams / Concepts / Works;
- source/directory coverage state;
- responsive states and browser tests.

Historically used baseline during this design round:

- main commit `899a947`

Important: later commits/docs supersede that visual state. Existing code is evidence of what is currently implemented; it is not permission to override an approved Figma visual.

## 9. Relationship truth semantics

Keep distinct:

1. factual relationships;
2. similarity relationships;
3. research hypotheses.

Factual relationship examples (employment, authorship, publication, proposed method) require:

- source;
- time range where relevant;
- review state.

Historical affiliation must not silently appear as current affiliation.

Similarity does not imply collaboration.

Hypotheses require supporting material + explicit open questions.

This matters especially for demo/prototype graph data: do not mark invented relationships between real people/labs/companies as factual for convenience.

## 10. Figma Make experiment

Current Make file:

https://www.figma.com/make/QJGxqb9vxU9NfSg6WIhGLC/High-fidelity-prototype-plan

Purpose:

Use Figma Make as an **interactive UX laboratory** between approved design and production implementation.

Workflow:

`Figma Design (visual authority) → Figma Make (interactive experiment) → review → back-port approved visual/behavior changes to Figma/contract → Work/Codex production implementation`

Make does not replace the GitHub production app and does not automatically become visual authority.

### Current Make status

The **intended/current working mode is Plan**.

The amended Plan is now complete and is the current decision surface. The user briefly clicked Build by accident, which produced a generated React source snapshot / later Make version, then switched back to Plan mode. That generated code should be treated as an **unreviewed accidental build artifact**, not as an approved or completed UX prototype.

Important distinction:

- Plan: current authoritative Make work state;
- generated React source: useful evidence of what Make attempted during the accidental Build;
- visible UX prototype: not yet reviewed/accepted and may not currently be surfaced in the Make UI.

Therefore do not describe Make as having completed Build until the user intentionally starts Build and a visible runnable prototype is reviewed.

The generated plan is detailed and proposes:

- React/Vite/Tailwind structure;
- NavRail;
- StreamColumn / StreamTimeline / StreamEvent;
- Focus Selector;
- Reader / Context / Evidence;
- Annotation toolbar;
- Library Graph/List;
- Target Profile;
- Target Context;
- Operations Drawer;
- shared app state;
- pane resize/collapse;
- restrained motion;
- demo entities/events/edges.

### Important amendment status / remaining review gates

The three requested Plan amendments have now been reflected in the live Make Plan/source. Remaining work is review/QA rather than merely amending the old Plan:

#### A. Library design context

The amended Plan now explicitly forbids approximation and adds a Library gate: the actual `Library / Approved Desktop` must be fetched successfully before intentional Library Build.

The accidental generated source already contains Library component code, but because that source came from the accidental Build and the Plan still says the Library frame was not fetched during planning, it must be ignored as a visual authority artifact.

Intentional Build rule:

> Before writing/accepting Library UI, Make must successfully load the canonical Library frame. If it cannot, halt the Library portion rather than approximate it.

#### B. Demo relationship safety

This amendment has been applied.

The live demo data now states that prototype-only relationships between real entities must not be labeled factual. Current graph edges are similarity/hypothesis and relationship detail surfaces mark them as demo.

Continue to preserve this rule in all later prototype iterations.

#### C. Palette exploration

This amendment has been applied in the live Make source.

The Make prototype now uses the exploratory warmer-neutral palette instead of the original cool gray surfaces:

- main: `#FFFFFF`
- subtle: `#FAFAF9`
- secondary panel: `#F7F7F5`
- selected: `#F2F2F0`
- default border: `#E5E5E2`
- soft divider: `#ECECEA`
- primary text: `#1F1F1D`
- secondary text: `#686865`
- muted text: `#90908C`

Blue remains reserved for unread/focus/active interaction.

Do not turn this into beige/cream.

This palette is **exploratory in Make only** until reviewed and back-ported into the approved Figma visual spec.

## 11. Current Make plan quality assessment

Strong parts:

- excellent component decomposition;
- explicit state model;
- Stream event selection preserves shell;
- Context ↔ Evidence behavior;
- local graph semantics;
- resize/collapse plan;
- motion restrained;
- Figma layer → implementation mapping;
- explicit visual-fidelity safeguards.

The plan is suitable for Build **after** the three amendments above.

## 12. Figma Agent / Make role split

Figma Design Agent:

- best for native Figma visual polish;
- currently subject to a separate beta monthly limit.

Figma Make:

- suitable for code-backed interactive prototypes;
- useful for testing timeline rhythm, graph interactions, pane resizing, selection, annotations and motion;
- consumes the user's general Figma AI credits rather than extending the Design Agent beta limit.

Use Design for visual authority, Make for interaction exploration, GitHub/Work for production.

## 13. Color-design principle

Desired visual feeling:

- calm research workstation;
- editorial;
- modern neutral;
- mostly white;
- subtle neutral secondary surfaces;
- low visual noise;
- not blue-gray developer-tool heavy;
- not beige note-taking-app heavy.

The user explicitly liked pure white content areas and disliked the cooler off-white/blue-gray secondary surfaces.

## 14. Context continuity rules

The product should feel spatially stable:

- Stream stays while Reader changes;
- graph stays while selected object changes;
- Reader stays while Context transforms into Evidence;
- Target Profile return should restore origin/position;
- filter/profile navigation should preserve useful context.

Desired feeling:

> I am looking deeper into the same research workspace.

Not:

> I navigated to an unrelated page.

## 15. Latest UX review — Make exploratory direction

The current Make preview exposed several important UX changes to test next. These are exploratory until they are reviewed in Make and then back-ported to Approved Figma.

### Home / temporal timeline

Current Make implementation separates the vertical spine from entity/avatar circles. The intended model is:

- the entity circle is the actual temporal node;
- the vertical line passes through entity-node centers;
- timestamp sits beside the node;
- event title/content sits to the right;
- lightweight date labels remain on the far left;
- unread remains a separate state marker.

Home should show a sliding three-day window:

- latest = Today / Yesterday / Day -2;
- previous window shifts by one day;
- “Latest” returns to newest three days.

### Library graph

The current Make graph uses whole-canvas pan on normal drag. Desired behavior:

- local force-directed spatial graph;
- selected entity anchored near center;
- drag individual node to reposition/pin;
- neighbors react with force/spring motion;
- normal node drag does not translate the whole graph;
- canvas pan, if retained, is secondary;
- 2D force graph is preferred unless 3D materially improves usability.

### Person identity profile

Person pages should become LinkedIn/Scholar-like research identity pages, while preserving GetInformation’s editorial visual style.

Include:

- real portrait when reliably sourced;
- current title and organization;
- concise research identity;
- homepage / Scholar / GitHub / LinkedIn / social/blog/ORCID-type external links;
- biography;
- career/affiliation timeline;
- research directions;
- representative works;
- recent signals;
- related entities;
- open questions.

Remove debug-like subtitles such as “Person selected from local semantic graph.”

Same-name people must remain distinct identities using role/org/background/source-based disambiguation.

### Recent Activity

Recent Activity items should link directly to the corresponding Reader item and preserve a return path to the entity profile.

### Verification / evidence presentation

Raw operational fields such as Evidence / Valid range / Review state should not dominate normal profile/reading surfaces.

Desired split:

- front-end Library surfaces show reviewed/high-confidence information and natural source/provenance links;
- detailed confidence, review, source health, freshness, capture quality and unresolved evidence move into Dashboard;
- “Why connected?” / source drill-down remains available on demand.

### Primary navigation exploration

Proposed five primary areas:

1. Home — temporal three-day timeline;
2. Library — people/labs/concepts/works + semantic graph;
3. Signals — durable archive of collected information/events with tags;
4. Research — generated research, relationship investigations, synthesis and potential connections;
5. Dashboard — pipeline/quality/verification/source-health/score backend.

Bottom rail:

- Help;
- Profile → Settings/account/personalization.

Current Operations should likely be absorbed into Dashboard.

Reusable Make prompt:

- `docs/context/prompts/figma-make-ux-revision-timeline-library.md`

## 15. Current unresolved questions

- Does the neutral/warm-gray Make palette feel better in a runnable prototype?
- After palette review, should the palette be back-ported into `07 — Approved Visual Spec`?
- Can Make successfully load the actual Library approved frame before Build?
- What graph interaction density feels best once it is runnable?
- Should Stream itself remain resizable in production, or only Library/Context panes?
- What minimum useful Operations drawer should ship?
- After Make UX validation, which behaviors belong in the real WebUI first?

## 16. Recommended immediate next steps

1. In Make, amend the Plan:
   - actual Library frame required;
   - safe demo relationships;
   - neutral/warm-gray exploratory palette.
2. Review amended Plan.
3. Approve Make Build.
4. Interactively test:
   - Stream timeline;
   - event selection;
   - Focus;
   - Context/Evidence;
   - annotations;
   - Library Graph/List;
   - edge inspection;
   - recent activity;
   - pane resize/collapse.
5. Record successful UX changes.
6. Back-port approved visual changes into Figma Design.
7. Update repository authority docs.
8. Only then ask Work/Codex to implement the approved version in the production WebUI.

## 17. Source / authority index

### Figma

- Approved Design file:
  https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/01-%E2%80%94-GetInformation-UI
- Make prototype/plan:
  https://www.figma.com/make/QJGxqb9vxU9NfSg6WIhGLC/High-fidelity-prototype-plan

### Repository authority

- `docs/architecture/figma-visual-source-of-truth.md`
- `docs/architecture/figma-workbench-alignment.md`
- `docs/architecture/ui-backend-contract-v0.2.md`
- `AGENTS.md`

### Historical design discussion link already recorded in the repo

- https://chatgpt.com/share/6ab90668-3128-83ee-8205-d017adc4097a

## 18. New-chat startup prompt

Use this in a future chat:

> We are continuing the GetInformation project. First read `docs/context/getinformation-chat-handoff.md`, then `docs/architecture/figma-visual-source-of-truth.md`, `docs/architecture/figma-workbench-alignment.md`, and sections 19–24 of `docs/architecture/ui-backend-contract-v0.2.md`. Treat the approved Figma nodes as visual authority, real repository/data semantics as truth authority, and inspect the current Figma Make state before suggesting the next design/implementation step. Do not restart the product from scratch.

## 19. Archive fidelity note

This file preserves the actionable project context and rationale at high fidelity, but it is **not a verbatim export of every turn in the long ChatGPT conversation**.

For a lossless archive of every user question, complete assistant answer, link and supported attachment, import a ChatGPT shared-conversation snapshot or official account data export and store a sanitized transcript separately. See `docs/context/README.md`.



## Product-feel design checkpoint — 2026-09-29

A dedicated design diagnosis concluded that the current prototype is structurally strong but still feels unfinished because it lacks screen-level art direction and optical polish.

Key gaps:

- visual hierarchy;
- optical spacing/rhythm;
- restraint / excessive chrome;
- icon consistency;
- motion choreography;
- content realism;
- signature-interaction emphasis;
- removal of implementation/debug language.

The two intended signature interactions are:

1. Entity Timeline;
2. Local Semantic Space.

Feature expansion should pause while Home + Library receive a dedicated V0.3 Product Feel Pass.

Read:

- `docs/context/records/2026-09-29-product-feel-diagnosis.md` — preserved question + full design diagnosis;
- `docs/design/getinformation-product-feel-v0.3.md` — actionable art-direction brief.

</details>
