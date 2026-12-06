# GetInformation：历史尝试与经验

**HISTORICAL / NON-NORMATIVE / NOT CURRENT AUTHORITY**

整理日期：2026-10-16，Asia/Shanghai。历史核读基线：`859b033d8f9825e5ca6d73d07c44c346ec9c3574`。

这是一份说明“试过什么、实际发生了什么、为什么改变方向”的历史记录，不是开发计划、运行手册或验收授权。当前用户要求、有效代码、批准契约及现行决策优先；当前实现状态见[进度入口](../context/current-progress.md)，领域与界面边界见[现行仓库约定](../../AGENTS.md)。被引用的旧文档可能仍有祈使句、未来计划或当时的“current”措辞，它们不因被引用而重新生效。

正常开发不需要阅读全文。它只适合相关先例、故障调查或刻意比较；旧方法的适用性需要重新判断，不应自动注入后续 Agent 的上下文。本文不更改任何旧记录，也不把历史解释晋级为正式事实。

## 阅读地图

- [演变主线](#evolution)：产品方向为什么从日报与实验链转向工作台。
- [产品与知识组织](#product)：人物、机会、时间事实、搜索与原型的尝试。
- [采集与证据](#collection)：通道恢复、身份与版本、归档实现的经验。
- [Agent 与研究连续性](#agents)：CPA、工具、原生执行器和记忆研究。
- [五条恢复研究线](#research)：机制、来源报告、未复现实验与误标。
- [工程与数据恢复](#engineering)：实际故障、修复和清理边界。
- [未决问题](#unresolved)与[来源范围](#sources)：知道什么，以及没有查明什么。

### 状态口径

| 标签 | 在本文中的含义 |
| --- | --- |
| `TRIED` | 有实际实现或执行尝试的依据；仅写过方案不算执行 |
| `OBSERVED` | 在指明版本、材料或运行中观察到的结果；不自动意味着因果成立或科学验证 |
| `FAILED` | 对应尝试未达到其具体目标；不抹掉已保存的部分成果 |
| `PARTIAL` | 部分环节有结果，完整目标或关键条件仍未满足 |
| `SUPERSEDED` | 某种旧定位、解释或默认路径后来被替代；不表示原件已删除 |
| `UNVERIFIED` | 缺少足够核查、执行或归属依据，包括只有设计的设想与未独立复现的主张 |
| `RETAINED_AS_REFERENCE` | 作为条件明确的参考保留，不形成当前任务或强制方法 |

一个尝试可同时有多个标签，例如工程执行 `OBSERVED`、研究效果 `UNVERIFIED`。论文作者报告、历史模型解释、确定性测试与本地真实运行在下文分别说明，不用单个“通过”代替这些区别。

<a id="evolution"></a>
## 1. 演变主线：能力不是同一时刻全部出现的

| 历史阶段 | 当时希望解决的问题 | 后来改变的理解 |
| --- | --- | --- |
| 旧 Azure 日报与 Research Institute | 广泛采集、专家分析、提出实验，再输出正式报告 | 链条很长、步骤很多，不等于最终产物有可核研究结果 |
| 人物／Lab Radar 与来源地图 | 不只看 paper，把文章、代码、演讲、招聘和机会放回对象档案 | 名册、渠道发现、正文可得性、身份和长期采集是不同完成状态 |
| 本地 Workbench 与 Figma 设计 | 从报告文件转向能阅读、检索、批注和认识对象的 App | 原型交互、真实 API、持久化和视觉验收不能互相替代 |
| 冻结契约与离线纵向切片 | 让来源、事实历史、研究问题和 UI 共享可解释语义 | 先验证小闭环，不能把虚构状态变化混入真实人物资料 |
| 受控 Agent 与 Lean Core | Agent 主动调查，产品保留资料、问题和继续研究所需状态 | 执行器可替换；原生会话不是产品记忆，安装成功也不是研究价值通过 |

这些阶段相互重叠，不是每一阶段全部完成后才进入下一阶段。Git 提交日期也不是论文发布日期、云部署日期或完整功能验收日期。原始迁移背景见[Azure 退出记录](../operations/azure-exit-20260909.md)；后期转折见[Agent-native 实现记录](../context/agent-native-discovery-v0.1.md)和[Lean 记录](../context/lean-core-v0.1.md)。

<a id="product"></a>
## 2. 产品与知识组织

### H01：把一条新闻扩展为完整研究链

**状态：`TRIED` / `PARTIAL` / `SUPERSEDED`。**

**历史目标与方法。** 旧系统希望避免“新闻摘要即研究”，把事件关联到作者、Lab、论文谱系、机制、反证、研究假说与实验。Adaptive Intelligence Graph 使用信息节点、传播和探索分支组织这些联系；Expert Lens 使用公开作品派生的检索视角与 debate，而不是只模仿名人的语气。

**实际实现与结果。** 旧文档、配置及归档代码保留了 analysis-first 渲染、专家语料、研究扩展与实验 backlog。可见 Work 对话曾报告外层运行和 depth loops 通过，但最后分析仍为部分质量失败、正式产物缺失；这是对话报告，本轮没有重新恢复该特定生产运行的完整回执。它不能独立认证整条生产链成功。旧 Expert Lens 文档的 9.5 分也只是其任务 rubric，不是独立科学质量分。

**限制与纠正。** 研究深度被部分地转化为必须经过多少 lane、必须产出多少假说及实验字段，导致来源、执行和最终研究目标混在一起。后来的默认路径不再要求每条信息走完旧实验链；原文、解释、假说与可选实验分开保留。这里的 `SUPERSEDED` 指默认编排，不表示全部旧模块都无价值或可以删除。

**可选参考。** 在目标与材料确实需要时，证据回跳、反证和机制比较仍有参考意义；旧角色数量、分数和固定步骤不构成采用理由。

**依据。** [旧图设计](../architecture/adaptive-intelligence-graph-v2.md)、[Expert Lens](../architecture/expert-lens-rag-debate-harness.md)、[归档 analysis-first 文档](https://github.com/GeorgeMENGLeMon/my-information-research-lab/blob/54ae587a4778b3d1a713a11c43ca9a5cfdddb1f6/docs/architecture/analysis-first-render-harness.md)、[后期决策回顾](../context/legacy-recovery/architecture-decisions.md)。

### H02：从日报精选走向人物、Lab 与机会档案

**状态：`TRIED` / `PARTIAL` / `RETAINED_AS_REFERENCE`；广泛持续监测 `UNVERIFIED`。**

**历史目标与方法。** 人物与具体团队成为追踪中心，文章、X、论文、代码、演讲和招聘提供不同角色的来源。招生、岗位和比赛既可作为个人机会，也可能透露研究需求；“潜在联系”不只等于共同关键词。日报只是资料的一种选择视图，而不是未入选资料的删除规则。

**实际实现与结果。** 后来的本地 Library 能接入既有目录；一次集成记录了 137 个新增目录项、3 个复用身份。Source Atlas 有 100 个对象，其中 40 个精核档案、60 个候选；精核程度从技术正文到摘要不等。它明确把所有对象的自动采集标为未验证。历史上的 18 条人物名册记录也不能无条件称为 18 位已核实研究者，其中有组织误分类。

**限制与纠正。** 来源地图不是采集覆盖率；有主页不代表所有平台已核验，目录标签不能直接成为作者、成员或当前任职关系。招聘信号也不足以单独推断整个行业的方向。2026-09 的 Radar 设计仍是设计草案，不是招生、比赛、全量回帖和每日精选全部上线的清单。

**可选参考。** 对象导向的资料组织和有出处的需求线索可以参考，但任何“机会”仍只是范围有限、可修订的判断。

**依据。** [Lab Radar 早期设计](../superpowers/specs/2026-08-27-lab-radar-workflow-evolution-design.md)、[Research Radar 草案](../superpowers/specs/2026-09-24-research-radar-core-design.md)、[Source Atlas](../research/source-atlas/README.md)、[Library 集成](../context/library-integration-v0.1.md)。

### H03：时间事实、可解释搜索与局部关系

**状态：`TRIED` / `OBSERVED` / `PARTIAL`。**

**历史目标与方法。** 避免把旧任职当当前、把候选关系当假说、把文本提及当精确对象匹配。冻结模型把事实写成可修订且保留历史的 assertion；搜索分为 Matches、Related、Mentioned in；局部图解释每个节点为何纳入。

**实际实现与结果。** 2026-10-06 的离线切片使用既有 SQLite、Dossier 和文档版本，执行 capture、observation、candidate、显式 review 与 assertion revision，再导出 snapshot、question、thread 等视图。ReAct 在小型来源限定索引中返回 2／2／2 三组结果。虚构任职变化单独放在 synthetic 数据库，没有改真实人物事实。

**限制与纠正。** 未知结束日期不等于确认当前；新版断言不删除旧版。Core／Network／Context／History 是读取分组，不是新的本体类别。离线 reviewer 的显式判断不是自动语义验证；小索引不是全库语义搜索，原型的 freshness 窗口也不是普适的任职政策。

**可选参考。** 这些边界说明了为什么图和搜索需要可解释的来源，但历史测试结果不能替代新数据上的身份或事实复核。

**依据。** [模型说明](../architecture/research-intelligence-model-v0.1.md)、[离线切片](../context/research-read-slice-v0.1/README.md)、[切片测试](../../tests/test_research_read_slice.py)；修订 `920ed89`、`4efd423`。[版本表](#revisions)

### H04：契约支持，不等于导出包足够使用

**状态：`TRIED` / `OBSERVED` / `RETAINED_AS_REFERENCE`。**

**历史目标与方法。** 前端与 Make 需要自包含、可重放的数据，不应解析隐藏的本机文件或直接依赖生产 API。

**实际实现与结果。** 最初契约可表达 UI 所需语义，但导出的 neighborhood 缺少部分被引用对象，外部 profile 与 Network 正例也稀疏。后续打包加入资源闭包、版本引用和显式 fictional 例子；固定时间与排序使相同输入可生成相同 JSON。

**限制与纠正。** 真实数据不足时使用标明 SYNTHETIC 的人物、任职和协作者，而不是给真实人物补关系。正文因分发边界而省略，与“引用无法解析”是两种缺口；本地曾有全文不意味着导出包携带全文。自包含设计 fixture 也不是新持久化模型或生产导入许可。

**可选参考。** 稀疏、历史、缺失和同名等边界例子有助于检查呈现；fixture 的完整性不证明实际资料库完整。

**依据。** [Portable UI Export](../context/ui-grounded-fixtures/model-v0.1/design-handoff/README.md)、[导出验证器](../context/ui-grounded-fixtures/model-v0.1/validate_ui_export.py)，修订 `b2aff1a`。

### H05：从设计原型到可阅读的本地应用

**状态：`TRIED` / `OBSERVED` / `PARTIAL`；直接替换 WebUI 的路径 `SUPERSEDED`。**

**历史目标与方法。** Figma 表达视觉与交互，Make 用于体验探索，Work 接真实数据、持久化和测试；早期教学把 CSS Grid、时间线组件和选中状态留给学习者，练习采用合成数据。改做本地可用产品后，这些练习的断言纳入产品测试，教学转为结合实际代码讲解。现行范围见 [WebUI 工作约定](../../webui/AGENTS.md)。

**实际实现与结果。** 本地 Workbench 获得手动获取、收藏、版本绑定批注和 Library。Make 导出的 59 个文件与其固定 Git 版本逐字节对应，能安装构建并运行已实现交互；但它仍主要使用内存与 fixture。后来 Library 接真实只读 API，保留生产 Reader、批注和任务能力，没有整目录覆盖。

**限制与纠正。** Make 在窄屏可能把正文压到极小宽度，即使页面没有横向滚动也不可读；Escape 会误开 Operations，离开再返回会丢阅读位置。图的 fallback 还会绕过弱关系筛选。生产侧一次测试发现 Markdown 组件重新挂载导致选区丢失，稳定组件身份才修复了批注路径。原型可点击、类型通过和真实持久化不是同一个结果。

**可选参考。** 已恢复原型可解释设计取舍；它不取代 Approved Figma，也不证明后来每个计划功能均已实现。

**依据。** [Make 恢复与差异](../context/figma-make-engineering-handoff-v0.1.md)、[真实 Library 集成](../context/library-integration-v0.1.md)、[视觉权威边界](../architecture/figma-visual-source-of-truth.md)；Make 固定版本 `3fa2d6a69906bacbe331e616407b04198f38743e`，生产修订 `4a1b91b`、`24fa0da`、`6c2dffe`。

<a id="collection"></a>
## 3. 采集、身份与版本证据

### H06：修复传输与网站适配，而不是把一次可读当长期通道

**状态：`TRIED` / `OBSERVED` / `PARTIAL`；部分请求 `FAILED`。**

**历史目标与方法。** 早期超时促使实现显式代理／DNS 路由、公开 IP 固定、Host／SNI／TLS 检查、限额解压及分阶段错误，并按 RSS、sitemap、HTML、Markdown、文档包分别处理。

**实际实现与结果。** 2026-10-09 的回溯保存 1,066 份去重文章／文档：61 篇窗口内文章、24 篇历史 Engineering 文章、981 份开发文档快照；另有 OpenAI RSS 元数据，但主站正文仍为 403。DeepMind 对照显示所选公开 DNS 路径能取得正文，不能由此解释所有网站超时。GitHub API 曾因 Accept 类型不匹配返回 415，窄范围修复后新的请求成功，旧失败保留。

**限制与纠正。** 团队页、登录墙和站点框架不是文章；文档快照不是新发表消息；527 个图片 URL 不等于全部图片字节已下载，当时只有 16 个去重样本。一次 X 第三方响应也不证明完整时间线长期可得，后续受限请求不能被旧缓存冒充成功。403、robots 不可用与明确 robots 排除是不同状态。

**可选参考。** 按网站与内容类型记录质量、时间和访问条件有参考价值；历史成功／失败不能直接当作今天的可用性结论，更不授权绕过限制。

**依据。** [通道恢复](../context/source-channel-recovery-v0.1.md)、[官方回溯](../context/official-collector-backfill-v0.1.md)、[OpenAI／X 探索](../context/openai-x-access-exploration-v0.1.md)、[安全传输测试](../../tests/test_workbench_network.py)；修订 `fa74b6a`。

### H07：多来源去重与人物身份，没有共享一个“成功”标签

**状态：`TRIED` / `OBSERVED` / `PARTIAL`。**

**历史目标与方法。** OpenAI 与少数研究者试点按主页实际链接发现 profile，按作品标识核对作者，保留所有原始版本，把同一发布的不同渠道投影成一个候选事件。

**实际实现与结果。** 2026-10-12 试点的 30 个明确来源中，21 个捕获可用、7 个具有可读文本；发现的 65 个渠道没有自动订阅。RSS 与 Changelog 的同一模型发布可以保留两个来源版本、一个事件投影。三个可读主页支持九个去重 profile 入口，但不是九个平台都已独立核验。

**限制与纠正。** 一篇历史作品可按主页与精确论文标识建立来源限定作者联系，不表示 provider author cluster 的所有新作品都属于此人。一个近期候选仍缺逐篇身份依据，因此五项验收只有四项通过。多份官方稿不等于独立佐证，历史主页任职文字也不等于当前 employment。322 个候选投影不是 322 篇研究文章或已验证 Signal。

**可选参考。** 分别衡量发现、元数据、正文、身份、provenance 和 freshness 能解释缺口；单一“覆盖率”容易掩盖这些差别。

**依据。** [Collector V0.2](../context/openai-source-expansion-v0.2.md)、[身份适配](../../src/getinfo/collectors/person_source_discovery.py)、[身份测试](../../tests/test_person_source_discovery.py)、[候选桥接](../../src/getinfo/application/collector_bridge.py)；修订 `e393a0c`。

### H08：旧调度器已有实现，但归档存在不等于当前启用

**状态：`TRIED` / `RETAINED_AS_REFERENCE`；现行调度移植及线上缺陷归因 `UNVERIFIED`。**

**历史目标与方法。** 旧 adaptive dispatcher 按活动、成本与失败调节间隔，并保存租约、ETag、Last-Modified、Retry-After 和冷却状态，以减少无效重复抓取。

**实际实现与结果。** 在归档 dossier 分支能看到 `claim_due`、`complete` 及相应 schema；当前分支保留 migration 0027，但不能据此宣称已运行该 dispatcher。恢复阶段另写过零网络的 synthetic 策略模拟，证明的是固定输入的控制流，不是生产补采效果。

**限制与纠正。** 归档 `complete` 的失败路径保留最后成功时间，却仍把 outcome 提供的 validators／hash 写入 COALESCE 更新。它是静态审查发现的边界风险，本轮没有证明发生过线上污染，也没有把代码移回当前产品。304 的检查成功、正文更新和事实更新不能混算。

**可选参考。** 这段历史说明已有实现值得先比较，但不构成移植任务、采集调度授权或新的 scheduler 设计。

**依据。** [归档 dispatcher](https://github.com/GeorgeMENGLeMon/my-information-research-lab/blob/975b3dc061577f2ad4c7c80ff0cbb98970700140/src/getinfo/sources/dispatcher.py)、[既有迁移](../../src/getinfo/storage/migrations/0027_adaptive_source_dispatch.sql)、[恢复教训](../context/legacy-recovery/collector-lessons.md)、[离线模拟](../../scripts/simulate_collector_recovery.py)。

<a id="agents"></a>
## 4. Agent、工具与研究连续性

### H09：从“能调用模型”到真实工具循环

**状态：`TRIED` / `OBSERVED` / `PARTIAL`；早期若干调用 `FAILED`。**

**历史目标与方法。** 共享 ResearchApplication 给 HTTP 与受控 Tools 使用，模型提出业务调用，宿主执行、记录和审批；不是给模型任意 SQL、文件或终端权限。确定性 Agents SDK 测试先验证调用结构，再分别验收真实 CPA 路径。

**实际实现与结果。** 初期本地环境实际选择已不可路由的 mini，返回 502；另一个显式 Sol 参考可以发原生工具调用，但完整 ReAct 研究在后续 EOF／超时处停止。之后更新模型路由和 Responses 适配，Sol／Luna 协议检查可通过，Sol 也生成两个待审提案并触发 approval-required；最终分析请求仍曾返回 408。

**限制与纠正。** 端点 OpenAI-compatible 不证明多轮工具、错误恢复或最终产物可用；协议通过不能拼接成端到端研究通过。模型曾遗漏 source pointer 的 transform，准确引用校验拒绝了写入；错误反馈帮助其修复参数，而不是宿主悄悄改引文。网关返回的模型名、用量与请求强度也不是对上游实际执行或账单的独立认证。

**可选参考。** provider-neutral 业务边界与逐项 capability 验收仍有参考意义；本文记录的旧模型、CPA 版本和地址不是当前安装指引。

**依据。** [Application／Tool Foundation](../context/application-tool-foundation-v0.1/README.md)、[最初 CPA 验收](../context/model-tool-acceptance-v0.1/README.md)、[Responses 更新与剩余失败](../context/model-tool-acceptance-v0.1/cpa-responses-update.md)；修订 `f0c8ab5`、`ecfa7ea`。

### H10：成功恢复一份答案，不等于重新完成整条调查

**状态：`TRIED` / `OBSERVED` / `PARTIAL`。**

**历史目标与方法。** 在保留成功工具调用和提案的前提下，查明最终生成为什么没有完成，避免重新采集或凭宿主文字补答案。

**实际实现与结果。** 后续显式 SSE 诊断只把 `response.completed` 且状态 completed 的响应视为完成。一次保存上下文的恢复由模型调用 `store_analysis`，再返回经引用校验的最终 JSON；两个既有提案未被重建或批准。

**限制与纠正。** 这次证明了特定保存上下文的继续生成，不是从空白开始的新研究验收，也不意味着所有非流式／流式请求都稳定。缺失 completion、incomplete、错误与 deadline 仍失败关闭。隐藏推理与加密 continuation 未写入导出回执；失败请求费用未知，不能用成功响应的用量推算完整成本。

**可选参考。** 明确完成事件和区分恢复范围，有助于解释部分成果；不是把一次恢复推广为服务可用率保证。

**依据。** [最终生成恢复报告](../context/model-tool-acceptance-v0.1/cpa-final-generation-diagnostic.md)、[对应脱敏回执](../context/model-tool-acceptance-v0.1/cpa-final-generation-diagnostic.json)，修订 `61af9be`。

### H11：Agent 成为参与者，产品状态不再依附会话

**状态：`TRIED` / `OBSERVED` / `PARTIAL`。**

**历史目标与方法。** Codex 作为可替换执行器，自主选择检索和业务工具；GetInformation 保留问题、运行、来源版本、草稿、提案与审批。官方 SDK 放在独立 Worker 环境，避免破坏后端依赖。

**实际实现与结果。** 真实手动调查保存了公开全文、准确引文与研究草稿；后续调查收窄了此前对机会与新颖性的判断。受控续查实测两轮使用一个原生 session、不同产品 run 和新 MCP 绑定。另有 schema、approval-policy、数据库并发导致的失败／部分运行，原始状态没有被后来的成功覆盖。

**限制与纠正。** 目录、账号、模型、工具或权限范围变化，以及历史由其他客户端推进，都会使旧 session 不再兼容。Continue 不是从任意 native ID 恢复，也不能偷偷新建会话补救。原生用量是累计计数时，逐轮相加会重复计算。实际 canary 只是限定运行环境中的能力检查，不是对任意 SDK 或本机同用户攻击的形式化证明。

**可选参考。** 产品记忆与执行会话分离能支持替换和交接；不意味着 ChatGPT Chat、Work 与 App 自动共享记忆或审批。

**依据。** [Agent-native 实现与实际限制](../context/agent-native-discovery-v0.1.md)、[session selector](../../src/getinfo/discovery/sessions.py)、[兼容性测试](../../tests/test_discovery_sessions.py)；修订 `f58443a`、`aa6b9d1`。

### H12：记忆研究从“值得组合”收窄到“能否比较”

**状态：文档调查 `OBSERVED`，组合效用及历史实现归属 `UNVERIFIED`。**

**历史目标与方法。** Agent Memory／Context Engineering 调查比较了证据完整性、当前适用性和持久纠错，随后补读已有协议及反证，而不预先要求产出创新点。

**实际实现与结果。** 第一轮把 EPGM／GraphMemory、PACMI 和 StateWise 联系起来；第二轮发现时间、知识更新、失效传播及持久修复已有相当覆盖，因此撤回宽泛新颖性表述。保存的 StateWise availability review 还披露：部分历史 fingerprints 没有 baseline builder，修订实现与论文历史结果的归属不能直接对应。

**限制与纠正。** 这些是对已保存来源的调查和解释，不是独立代码审计或论文复现。execution 的 feeds／read／write 边不自动成为语义 supports；时间 scope 不等于操作权限 scope；当前 release hash 不认证历史实验源码。既不能由来源缺口断言论文结果错误，也不能用修正版替旧比较背书。第二轮待审提案不是已成立的 ResearchQuestion。

**可选参考。** 此案例保留的是“证据促使问题收窄”的过程，不是一项已验证新方法或未来 benchmark 任务。

**依据。** [脱敏运行回顾](../context/agent-native-discovery-v0.1.md)、本机已保存草稿及其 public-source 引用。公开定位：[StateWise review](https://github.com/butterbeerpyy/statewise_/blob/main/data_availability_review.md)、[GraphMemory contracts](https://github.com/xiaoqi-7/GraphMemory/blob/main/docs/20-contracts/data-contracts.md)。这些 main 链接是可变定位；本机保存版本不等于已核实远端 commit。私人草稿正文与问题不在本文发布。

<a id="research"></a>
## 5. 五条恢复研究线：恢复知识不等于补出实验

这部分使用恢复材料解释研究尝试的边界，不公布私人问题、笔记或原文正文。以下机制描述是脱敏概括，原始核读与实验记录仍在本机；[公开恢复摘要](../context/legacy-recovery/research-sample-v0.2.md)提供安全入口。

### H13：Kernel Agent 的可验证优化过程

**状态：文献与方案调查 `TRIED` / `RETAINED_AS_REFERENCE`，领域执行 `PARTIAL`，收益 `UNVERIFIED`。**

**历史目标与方法。** 比较生成候选、独立正确性验证和性能反馈，区分任务 Definition、Workload、正确性 reference 与性能 baseline。

**实际结果与限制。** 恢复的通用工作流文档能说明 candidate 的 keep／revise／reject 过程，却不包含具体工作负载、私有 evaluator 和比赛 benchmark 日志。相应 blueprint validation 缺少可执行输入、输出、独立 validator 等条件而被阻挡，不能得到 GPU speedup。旧分析的 `pass` 与 action 完成状态也不一致，不能把规划数字或晋级阈值当观察效果。

**纠正与可选参考。** 可以保留任务语义、验证与性能分开的思路；比赛归属、显存规划和本地收益不能凭来源文章或仓库存在确认。它不是恢复 GPU 实验链的指令。

**依据。** [脱敏 KDA 摘要](../context/legacy-recovery/research-sample-v0.2.md)、[公开工作流仓库](https://github.com/mit-han-lab/kernel-design-agents)、本机恢复摘要及受阻验证记录。

### H14：A-SR 的角色、过程反馈与记忆路由

**状态：方法核读 `OBSERVED` / `RETAINED_AS_REFERENCE`，本地效果 `UNVERIFIED`。**

**历史目标与方法。** A-SR 针对 symbolic regression，把可执行性、参数失败、改进和复杂度等反馈分别暴露给不同角色。运行内改变 utility、调度与 memory view，不更新 backbone；运行间的 LoRA distillation 是另一过程。

**实际结果与限制。** 已存 v2 方法与消融描述了 elite／failure／motif 等记忆，并给出作者报告的比较；部分 NMSE 指标并非动态版本更好。相应本地分析的 experiment count 全为零。恢复中还发现：记录已含全文 method／table 片段，planner 却称只有摘要，这是输入投影或诊断不一致的证据，具体根因没有在恢复任务中定位。

**纠正与可选参考。** “更多角色必然更强”与“模型已训练自进化”都不是这些记录支持的结论。条件匹配时，区分失败反馈与上下文视图可能有参考意义，但没有在 GetInformation 上测得收益，也没有证明论文收益只来自路由而非预算等因素。

**依据。** [公开摘要](../context/legacy-recovery/research-sample-v0.2.md)、[A-SR v2](https://arxiv.org/abs/2608.04872v2)，已恢复方法片段与 analysis 的 selected fields；未上传其正文或私人研究计划。

### H15：AV-AIVAT 的样本效率与统计保证

**状态：文本对应恢复 `OBSERVED`，理论与实验复现 `UNVERIFIED`，方法 `RETAINED_AS_REFERENCE`。**

**历史目标与方法。** 以 variance correction 和 confidence sequence 降低昂贵游戏 Agent 评估的成本，区分 exact bounded-stream 与 asymptotic 保证。

**实际结果与限制。** 来源报告约 74 倍的 AsympCS stopping ratio，与更有限的 EB-CS descriptive comparison 属于不同条件。本地没有认证实现、官方 trajectories 和逐次更新等完整复现输入；对应计划被阻挡。17 个旧 chunk hash 前缀可从归档文本重放，三处 PG 文本差异是 NUL 转 replacement character 的投影问题；原 PDF 字节仍未恢复。

**纠正与可选参考。** 重放存储 hash 证明的是文本对应，不是定理正确或“74 倍精确认证”。停止规则、数据泄漏和 corrected-payoff bound 的区分可供未来评价设计比较，但 Poker estimator 不能直接等同新闻排序或个人学习效果。

**依据。** [公开恢复摘要](../context/legacy-recovery/research-sample-v0.2.md)、[AV-AIVAT v1](https://arxiv.org/abs/2608.06362v1)、本机 projection-recovery proof；未再次执行旧实验。

### H16：可审计科研产物是否提高效率

**状态：历史解释与实验设想 `UNVERIFIED` / `RETAINED_AS_REFERENCE`。**

**历史目标与方法。** 旧系统把 AI 科研协作拆成候选生成、执行检查与知识留存，试图讨论持续产物相对自由聊天的价值。调查材料包括 OpenAI 报告 [AI as a Scientific Collaborator, January 2026](https://cdn.openai.com/pdf/f4b4a5da-b2de-418d-9fcd-6b293e9dc157/oai_ai-as-a-scientific-collaborator_jan-2026.pdf) 的已存引言片段；这里的月份来自题名，不是本轮新核查的发布日期。

**实际结果与限制。** 对相关官方报告仅恢复了少量引言片段，不是全文精读；平台使用统计不是因果生产率证据。历史记录中有问题、假说和回答，但没有足够任务结果、盲审、耗时或完整执行来支持效率结论。部分回答重复或无实质内容，`answered` 只是存储状态。

**纠正与可选参考。** 证据回跳、恢复率、纠错与审阅成本是有意义的观察维度，但本地没有据此证明科研效率提高。私人问题及比较设计不在此重述，也不形成新实验任务。

**依据。** [恢复范围说明](../context/legacy-recovery/research-sample-v0.2.md)、本机原来源片段与两份历史 Brief；公开可读不等于原报告已完整核验。

### H17：标题是 GQA／MoE，实际是 provenance canary

**状态：受控工程观察 `TRIED` / `OBSERVED`，研究成果解释 `SUPERSEDED`。**

**历史目标与方法。** 旧 dossier 名称暗示领域语义实验，但实际 metric 检查 evidence ID、document、chunk、URL 与 hash 的绑定；数据只有一个完整案例与三个受控变异。

**实际结果与限制。** 保存样本的均值从 0.25 到 1.0，重复次数为一，没有 attention 输入输出、CUDA／Triton 执行或性能计时。另一运行的成功度量是 blueprint executability，也不是其文字中设想的领域任务。四个构造案例不能证明泛化，旧 normal interval 的概率解释也有问题。

**纠正与可选参考。** 这些记录可解释 checker 的回归边界，却不能作为 GQA／MoE 正确性或研究效果。旧 `research_outcome` 标签的含义被纠正，但原始记录没有删除或改写；小型失败样本仍有审计价值。

**依据。** [旧实验分类](../context/legacy-recovery/experiments-and-results.md)、[恢复阅读边界](../context/recovered-reading-v0.1.md)、本机 exact experiment／evaluation 对应记录。仅在本机核读数值与任务含义，未重新执行程序。

<a id="engineering"></a>
## 6. 工程故障、恢复与真实可用性

### H18：SQLite 并发与调查详情超时是两种故障

**状态：`TRIED` / `OBSERVED`；早期执行 `FAILED` / `PARTIAL`。**

**历史目标与方法。** 同时保存工具回执、轮询状态并继续调查；后期还要能快速打开已有完整草稿。

**实际结果与限制。** 真实调查曾触发 deferred read-to-write upgrade 的竞争。修复把读投影用只读连接打开，写入先 `BEGIN IMMEDIATE`，并使业务记录和审计链接原子提交；单加 busy timeout 不足以解决升级模式。另一次详情分析花 18.82 秒、重复进行 303 次完整 journal 读取，SQL 按 dossier／type／key 过滤后，既存三份调查的重复 HTTP 检查约为 0.12–0.29 秒。

**纠正与可选参考。** 后一个改动没有引入 cache、迁移或放宽引用校验，也没有使旧研究结论更正确。并发修复和查询提速都只在记录的测试／本地语料范围内成立，不是无限规模承诺。

**依据。** [并发故障回顾](../context/agent-native-discovery-v0.1.md)、[超时剖析](../context/recovered-reading-v0.1.md)、[journal 实现](../../src/getinfo/research_slice/journal.py)、[回归测试](../../tests/test_research_journal_reads.py)；修订 `f58443a`、`dfe8cb2`。

### H19：Lean 安装把产品体积与历史工程分开

**状态：`TRIED` / `OBSERVED` / `PARTIAL`。**

**历史目标与方法。** 证明日常阅读不必加载全部旧实验与运维依赖，从 wheel、新虚拟环境和构建后的 UI 在源码目录外运行。

**实际结果与限制。** 初期实际安装约 471.5 MiB，包含后端、独立 Worker、UI 和本地状态；之后私人阅读接入后的记录为约 475.8 MiB。SQL schema／migrations 纳入 package，HTML 启动不再强依赖 PDF／Pillow；默认 API 不加载旧实验／运维路由。共享 Python、OS 库和账号认证仍在安装包外。

**纠正与可选参考。** 安装变小没有自动释放历史工程空间；保存有 Worker 也没有自动开启模型。该轮 Lean 验收明确关闭新原生执行，只检查阅读、批注和交接，不能借用更早 Agent pilot 的成功宣称 Lean 新 Start／Continue 已通过。它仍不是全系统生产完成。

**依据。** [Lean 记录](../context/lean-core-v0.1.md)、[安装器](../../scripts/install_lean_core.py)、[入口与隔离测试](../../tests/test_lean_core.py)；修订 `44cd4ee`、`cf7a78b`。

### H20：从“备份里有”到“在 Reader 中读得到”

**状态：`TRIED` / `OBSERVED` / `PARTIAL`。**

**历史目标与方法。** 保存 Azure 退出资料，并从旧研究库恢复能阅读、有出处且不过度晋级的知识，而非只列出表名。

**实际结果与限制。** 隔离 PG 恢复核对了 142 张表的计数；五条研究线的 bounded sample 核读过四份分析、两份 Brief 和七个来源文档的65个片段，但不是全部97份分析均深读。旧 SQLite intake 的4,946条记录中，491个版本只是校验后的计划目标，3,841个路径未解析、8个hash冲突不等于文件已丢失或可跳过。后来 Reader 接入28份明确私人文档，记录数123→151，92个本地链接解析；两份缺失的历史附件仍显示不可用。

**纠正与可选参考。** raw bytes、派生阅读文本和原记录 provenance 分开；没有创建事实、任职、正式问题或 verified Signal。唯一原件、私有问题、数据库与归档仍在本机，Markdown 摘要不替代它们。恢复计数、文本hash、可阅读性和研究正确性是不同证据。

**依据。** [Azure 退出](../operations/azure-exit-20260909.md)、[存储与恢复审计](../operations/storage-and-legacy-recovery-v0.1.md)、[研究恢复](../context/legacy-recovery/research-sample-v0.2.md)、[私人阅读接入](../context/recovered-reading-v0.1.md)；修订 `864d05d`、`4803484`、`859b033`。

### H21：清理从审批清单走到部分失败与精确恢复

**状态：指定旧批次 `TRIED` / `OBSERVED`，首次执行 `PARTIAL`；后来批次仍 `UNVERIFIED`。**

**历史目标与方法。** 缓解历史工程膨胀，但保留唯一资料、失败样本、私人数据和恢复能力。早期清单并未执行；后来用户批准了可再生测试产物的精确策略例外与批次，两者不能合并成长期删除权限。

**实际结果与限制。** 指定批次共13,051个文件，实际移除约2.24 GiB分配空间；项目净减约2.22 GiB，整段操作观察到卷可用空间增加约2.18 GiB。第一次在8,825个文件后因只读测试目录停止；核对剩余4,226个文件后，在同一审批下显式恢复，25个目录原权限全部还原，65个保留样本hash未变。首次失败没有被改写为成功。

**纠正与可选参考。** 文件分配、项目净变化和APFS卷可用空间不是同一指标。本机clone证明rollback，不证明独立介质备份。后续4,641个条件候选约99.12 MiB仍缺精确再生与新审批，不能沿用旧授权。该经验解释了精确范围和可恢复失败的价值，不授权本轮或未来删除。

**依据。** [执行与失败恢复](../operations/disposable-test-execution-v0.1.md)、[当时保留规则](../operations/disposable-test-retention-v0.1.md)、[后续 HOLD](../context/recovered-reading-v0.1.md)；修订 `08aa0ec`、`9fb5d65`、`53f720b`。

### H22：保留调度定义，没有证明调度状态

**状态：定向退役 `TRIED` / `OBSERVED`，更广平台状态 `UNVERIFIED`。**

**历史目标与方法。** 防止旧 macOS、Codex heartbeat、systemd 与托管任务重叠推进已经改变范围的工作。

**实际结果与限制。** 2026-10-15 的定向检查发现旧 macOS private-source trigger，按批准禁用并卸载，配置、脚本和日志保留；旧 heartbeat 记录为暂停。Automation Registry 区分执行 owner、保留定义和实际观察。它没有重新查询所有远端服务、所有系统 daemon 或托管账号任务。

**纠正与可选参考。** 配置写着间隔、存在 timer 文件、或对话可见，都不证明任务正在运行或最近运行成功。登记表本身不启用调度，也不能授予持续执行权。此处仅记录当时的状态，不是2026-10-16之后的实时巡检。

**依据。** [有时间截点的 Automation Registry](../operations/automation-registry.md)、[A1–A3 回顾](../context/agent-native-discovery-v0.1.md)；修订 `f58443a`、`aa6b9d1`。

<a id="unresolved"></a>
## 7. 尚未解决的历史问题

这些是历史缺口，不是开发待办或新立项，也没有自动创建 ResearchQuestion。

| 问题 | 现有依据能说明什么 | 仍不能说明什么 |
| --- | --- | --- |
| 旧生产重验最终是否满足全部研究门槛？ | 可见对话报告过局部通过与最后分析受阻 | 没有在本轮重放那次完整生产回执，不能认证最终结果 |
| 专家视角、角色路由究竟带来多少收益？ | 有实现／论文消融和历史解释 | 缺GetInformation中匹配材料与预算的本地比较 |
| A-SR planner 为什么把全文当摘要？ | 保存上下文与诊断存在矛盾 | 不能仅由恢复摘要确定具体lane输入、截断位置或根因 |
| StateWise历史比较使用了哪版baseline builder？ | 保存的作者说明披露来源缺口 | 未唯一恢复历史源码归属；修订版与数字正确性均不能替旧版认证 |
| 完整证据、有效时间、权限scope与历史可回答性能否联合复用？ | 已有工作覆盖多项组成部分，草稿已收窄新颖性判断 | 没有完成全部实际schema、标签、scorer与预算兼容性核查 |
| 受限网站与同名作者能否长期可靠接入？ | 有日期限定的公开通道和候选身份结果 | 没有全站完整性、长期可用率或所有新作品的身份保证 |
| 所有历史资料是否已经恢复？ | PG计数、bounded深读与28份阅读接入有记录 | 仍有路径／hash冲突、缺PDF字节与附件，未深读全部记录 |
| 独立安装版是否已完成日常研究闭环？ | 阅读、批注、保存草稿和安全交接已检查 | 该轮新执行被明确关闭；更早pilot与后续计划不替代新的验收 |

中断后提出的 V0.5 新运行、隐私投影及问题继续流程在本整理开始时仍属于计划，另有未完成测试草稿；它们不是本文的已实现历史结果。本轮历史整合也不执行这些计划。

<a id="sources"></a>
## 8. 来源范围、修订与恢复入口

### 本轮实际审阅范围

这是主题化、有边界的核读，不是所有 Git 对象、聊天或研究记录的穷尽审计。

| 来源组 | 实际核读内容 | 证据边界 |
| --- | --- | --- |
| 历史设计 | 图V2、Expert Lens的目标／流程；Lab Radar、Research Radar草案的目标与边界 | 说明当时意图；不把设计全文视为功能清单，不逐条重新核验其参考论文 |
| 实现与验收报告 | 离线slice、UI export、Application／Tools、CPA各阶段、Make恢复、Library、Collector、Agent-native、Lean、阅读恢复、清理与Registry的相关段落 | 本文转述的是有日期的工程记录，不是本轮重新跑了那些测试 |
| Git／归档 | 当前历史log；两个archive固定修订；旧analysis-first文档及dispatcher的claim／complete实现 | 归档源码存在不表示当前产品启用；未修改或清理工作树 |
| PR | GitHub Draft PR #1–#4的正文、状态及base／head关系 | PR描述与本地测试不是独立CI、review或合并证明 |
| 私人恢复 | 既有五线digest，A-SR方法片段与selected experiment fields，恢复报告／证据入口 | 不上传私有原文、问题或计划；深读样本不代表全库深读 |
| 保存调查 | Agent-native脱敏回顾与本机最终交接草稿；可见本Work对话的历史报告 | 不复制私人草稿，不把执行success或用户认为值得继续当科学验证 |
| 对话与交接 | 本Work可见上下文及现有chat handoff／source index | handoff是语义摘要，不是逐字档案；未声称打开全部外部ChatGPT历史、Figma会话或账号导出 |

本轮未重抓网页、重跑实验、启动原生会话、查询Azure账单或恢复调度。外部链接主要是历史材料给出的定位；文章与仓库当时的访问情况不等于当前可用性。没有重新独立审查A-SR／AV-AIVAT的科学结论，也没有为缺失原始版本补造时间或hash。

### 来源入口

- 当前定位：[progress](../context/current-progress.md)、[chat handoff](../context/getinformation-chat-handoff.md)、[source index](../context/getinformation-source-index.md)。这些是当前入口，不要求因此读取本文。
- 历史知识恢复：[公开研究摘要](../context/legacy-recovery/research-sample-v0.2.md)、[实验分类](../context/legacy-recovery/experiments-and-results.md)、[决策与工程回顾](../context/legacy-recovery/architecture-decisions.md)、[采集教训](../context/legacy-recovery/collector-lessons.md)。其中旧建议仍有各自范围，不通过本文件晋级。
- 私人底稿入口见[阅读接入说明](../context/recovered-reading-v0.1.md)及[恢复位置说明](../context/legacy-recovery/research-sample-v0.2.md)。其路径指向既有ignored本机资料，不是GitHub下载；本文不挂载数据库、源码备份或private目录。
- PR范围：[Collector #1](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/1)、[Recovery #2](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/2)、[Agent #3](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/3)、[Lean #4](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/4)。核对时均为Draft／未合并；#1还依赖早于它的Library分支，不能把四个PR当作全部main差异。

<a id="revisions"></a>
### 关键修订定位

短SHA是本仓库可解析的提交定位；链接固定到该修订，不表示该次提交完成了所有产品目标。相对文件链接便于阅读，遇到后续改写时以对应Git版本和当时回执为准。

| 修订 | 历史范围 |
| --- | --- |
| [54ae587](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/54ae587a4778b3d1a713a11c43ca9a5cfdddb1f6) | Azure production归档 |
| [975b3dc](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/975b3dc061577f2ad4c7c80ff0cbb98970700140) | dossier归档及旧dispatcher |
| [4a1b91b](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/4a1b91b) | 本地dogfood／阅读循环 |
| [920ed89](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/920ed89) | 架构与读取契约freeze |
| [4efd423](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/4efd423) | 离线研究读取slice |
| [b2aff1a](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/b2aff1a) | 自包含UI export |
| [f0c8ab5](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/f0c8ab5) | Application／AI Tool基础 |
| [ecfa7ea](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/ecfa7ea)、[61af9be](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/61af9be) | CPA Responses与限定恢复 |
| [24fa0da](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/24fa0da)、[6c2dffe](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/6c2dffe) | Make交接与真实Library读取 |
| [fa74b6a](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/fa74b6a)、[e393a0c](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/e393a0c) | 采集通道与人物来源扩展 |
| [864d05d](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/864d05d) | 有界知识恢复／清理审查 |
| [f58443a](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/f58443a)、[aa6b9d1](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/aa6b9d1) | Agent-native、受控继续与交接 |
| [44cd4ee](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/44cd4ee)、[cf7a78b](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/cf7a78b) | Lean安装与验收边界 |
| [08aa0ec](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/08aa0ec)、[9fb5d65](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/9fb5d65)、[53f720b](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/53f720b) | 指定清理、安全恢复与测量 |
| [dfe8cb2](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/dfe8cb2)、[4803484](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/4803484)、[859b033](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/859b033d8f9825e5ca6d73d07c44c346ec9c3574) | 查询过滤、私人阅读与本次核读基线 |

## 维护说明

2026-10-16：首次主题整合，保留原文档、私有资料、数据库与历史工作树。后续若修正本文，变更应说明历史依据或理解发生了什么变化，而不是把旧设想升级为默认任务。当前权威与历史参考始终分开。

<a id="retired-entrypoints"></a>
## 已退役的重复入口〔2026-11-02 整理〕

本次只收拢两个过时入口，原文逐字保留在下方，固定版本也可从
[整理前提交 2846448](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/2846448fc0fae222f7a086e09cd79e22c6e1a6a2)
恢复。原路径是 `plan-Codex-Only-Implementation.md` 与
`docs/context/source-index.md`；核对时未发现受版本控制的文件引用这两个路径。
它们的旧部署／Make 状态已被现行交接取代，不是新的实施要求。
来源索引现统一使用[现行索引](../context/getinformation-source-index.md)，运行状态使用[进度页](../context/current-progress.md)。
没有删除原始研究证据、数据库、私有材料或历史工作树。

<details>
<summary>SUPERSEDED / RETAINED_AS_REFERENCE：旧 Codex-only VPS 实施入口原文</summary>

以下 `Active`、PostgreSQL 主存储和执行顺序均为当时的历史表述，不是现行权威。

# Codex-Only GetInformation Implementation Entry

Status: Active
Type: VPS Codex Execution Entry

This repository implements the Codex-only plan:

- No OpenClaw runtime dependency.
- Python + systemd own long-running execution.
- Postgres is the primary runtime store.
- SQLite, JSONL, and Markdown/HTML keep runs replayable and readable.
- Codex is invoked through `codex exec --json` or SDK only for judgment, writing, repair, and review.
- Codex Automations are optional audit helpers.

First implementation order:

1. `feat/00-runtime-harness`
2. `feat/01-storage`
3. `feat/02-source-manager`
4. `feat/03-x-chain`
5. `feat/04-people-graph`
6. `feat/05-collectors`
7. `feat/06-routing-quality`
8. `feat/07-reporting`
9. `feat/08-codex-supervisor`
10. `feat/09-skill-factory`

Minimum local verification:

```bash
python scripts/preflight.py --contract contracts/daily.yaml
python scripts/run_contract.py --contract contracts/daily.yaml --dry-run
pytest
```

</details>

<details>
<summary>SUPERSEDED / RETAINED_AS_REFERENCE：2026-09-29 旧来源索引原文</summary>

下方 Make 状态仅指 2026-09-29；不是当前原型或 WebUI 的状态。

# GetInformation — Source and Link Index

Updated: 2026-09-29.

## Project

- GitHub: https://github.com/GeorgeMENGLeMon/my-information-research-lab

## Figma Design

- Main file: https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/01-%E2%80%94-GetInformation-UI
- Approved page: `07 — Approved Visual Spec` / node `70:2`
- Stream approved: node `70:7`
- Library approved: node `70:123`
- Visual rules: node `70:242`
- Same-page local visual reference pack: node `80:57`

## Figma Make

- https://www.figma.com/make/QJGxqb9vxU9NfSg6WIhGLC/High-fidelity-prototype-plan

Current status at 2026-09-29: detailed Plan generated; production-like prototype Build not yet implemented.

## Chat / discussion references

- Historical design-flow share already used in architecture docs:
  https://chatgpt.com/share/6ab90668-3128-83ee-8205-d017adc4097a

## Repository authority docs

- `docs/architecture/figma-visual-source-of-truth.md`
- `docs/architecture/figma-workbench-alignment.md`
- `docs/architecture/ui-backend-contract-v0.2.md`
- `AGENTS.md`

## Exact conversation archive

A future exact/sanitized raw transcript should be sourced from:

- an updated ChatGPT shared conversation snapshot; or
- an official ChatGPT account data export.

Store exact snapshots under a dated transcript path rather than overwriting the semantic handoff.

</details>
