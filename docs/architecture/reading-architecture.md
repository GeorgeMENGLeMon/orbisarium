# 当前阅读与证据架构

这份说明是[项目总参考书](../context/getinformation-chat-handoff.md#architecture)的实现专题，不是新的产品规格或领域契约。核对基线为 `489c1eb` 的集成代码、文档检查点 `fa147b9` 以及 2026-11-12 可见工作树；并行 Reader 元数据与高亮修复仍未提交，不能被本文冒认为已发布版本。本轮只修改工程说明、图源与文档检查，不启动采集、模型、调查或迁移。

## 1. 真实状态与阅读范围

| 分类 | 当前依据与限制 |
| --- | --- |
| **Current Implementation** | 正式 `webui/` 已接通 Reader、安全渲染、版本化阅读位置、Local Graph 与既有 Inspector；后端有本地公开文章的只读研究投影。代码存在不等于所有资料都有关系。 |
| **Validated Prototype** | Arrival、Graph Reader、Focused Reader 的独立原型及截图仍是演变依据；不能替代正式 WebUI 验收。 |
| **Adopted Design** | Approved Figma 的 pane 约束与本轮明确批准的中性主题、紧凑阅读例外共同约束实现；本文不重画产品界面。 |
| **Proposed Future Architecture** | Agent Reading Note 的生成／审核流程、多来源综合、独立 Evidence Graph、长期 Memory 与持续监测尚不是已完成的产品路径。 |

先沿 §2 理解运行边界，再沿 §3 核对版本身份，§4 解释界面返回，§5 说明获取失败。图是静态工程解释；所有必要约束也写在正文中。图中箭头不是研究关系的可信度，也不是测量时延。

<a id="runtime-boundaries"></a>

## 2. 运行边界：相同 DTO，不等于相同数据集

浏览器中的 Stream／Reader 从 Workbench API 取得条目和正文。条目的稳定入口是 event ID，其返回值继续携带 document ID、version ID、原件 content hash 和实际展示正文的 body hash。打开 Local Graph 不改变当前条目；Graph 持有指定的 research client，不能把另一数据集的同名 ID 当成本地文章。

本地文章图走 `/api/v1/workbench/research/grounded`。`article_application` 复用 `WorkspaceResearch`，由 `ArticleJournal` 在只读连接中投影公开 `wb_items`、版本和有证据的 journal 记录。它不是导入器：不会为文章推断作者、任职或研究关系。排除的最新修订不能使旧关系重新成为当前关系；来源记录也不能覆盖服务生成的权威版本记录。

Library 另可使用显式配置的 `/api/v1/research/{dataset}`。准备过的 grounded ReAct 与 synthetic 示范必须分开；配置缺失返回不可用状态，不静默退回演示。prepared store 可以是另一个 root，也可以在明确配置下复用工作区；不是永远存在的第二台数据库。相同 `ui-read.v0.1` 只表示响应契约兼容，不表示两个命名空间已合库。

Workbench 本地持久化包括 SQLite 中的条目、阅读状态和 journal，以及文件中的原件和清洗表示。没有新增图数据库。HTTP 读接口与 ResearchTools 复用应用服务，不互相调用来模拟业务层。Agent 执行器是可选调用者，不在这条只读阅读路径上。写命令另受同源、会话 token、权限与精确审批约束；图中的只读箭头不授权写入或后台执行。

![AF-01 当前运行边界：正式 WebUI、三个显式读取入口及存储依赖](figures/reading/system-boundaries.svg)

**AF-01｜Current Implementation。** 画调用／读取依赖，响应省略；不是网络部署图。三条入口没有被画成一个自动同步的数据管道。可编辑源：[model.cjs](figures/reading/model.cjs)。

## 3. 文档、版本、正文与证据不能合成一个对象

`SourceDocument` 保存稳定文档身份与规范 URL；`DocumentVersion` 保存一次版本的原件 hash、捕获时间、隐私／权利依据及对象路径。`CleanRepresentation` 单独绑定原版本、cleaner version 与 representation hash。重跑解析器不能改写旧版本或让旧批注悄悄指向新文字。

物理 SQL 的 document→version、version→representation、version→passage anchor 约束见 migration 0003。`wb_items.document_id/version_id` 是服务维护的引用，不是此表声明的外键；`wb_annotations.event_id` 才是 Workbench schema 中声明的外键。不能为了图简洁给服务关联补造 SQL FK。

Reader 的 `bodyHash` 是返回正文字符串的 hash，不等于原始 HTML 的 `contentHash`。批注另外保存 document/version/body hash、原始 Markdown line block、UTF-16 范围与精确引文。保存前校验版本、范围和引文；不匹配就拒绝，旧批注可保留为待核状态。文本清洗和显示去重不得重写这些原始坐标。

`EvidenceReference` 是带用途的类型化引用，位于研究记录／读取契约中，不是凭空新增的一张 Evidence 表。其 `document_version` 分支必须包含 documentId、versionId、contentHash，anchorId 可空；其他分支包括带 versionLabel／locator 的外部来源、带 hash／行号的仓库材料和明确合成证据。没有本地捕获时，外部 arXiv v3 链接仍只是精确外链，不是已经保存的论文全文。

Evidence 的每个 use 指向具体 assertion／answer／hypothesis 修订，并说明 supports、contradicts 或 qualifies。关系读取模型再从主张及其证据形成解释性关系。Annotation 不自动变成 Evidence，Evidence 也不自动证明关系独立复现。研究关系可以有循环；本图的向下布局只为解释记录引用，不声明整个知识网络是 DAG。

![AF-02 文档和版本、表示、批注、证据用途及关系投影的分层模型](figures/reading/version-evidence.svg)

**AF-02｜Current Implementation + Frozen Contract。** 实线为图例标明的 SQL 外键，虚线为服务／类型化引用；未列字段及关系不代表不存在。外部来源分支用正文说明，未伪造到本地版本的连线。

## 4. 打开、探索、查证、返回：谁拥有状态

选择条目时 App 读取 ReaderEntry；在初次批注布局就绪后，才按 `(documentId, versionId, bodyHash, source-render-v1)` 恢复会话锚点。同版本优先使用块与视口相对偏移，找不到块才用保存像素位置。持久化的阅读位置另外携带 versionId，版本不符由后端拒绝；不做跨版本模糊迁移。用户主动滚动会取消待恢复动作，避免异步结果把人拉回旧位置。

打开 Graph 先保存当前阅读位置和触发按钮。Graph 单独记住中心、选中节点／边与 camera；relation、assertion、evidence 使用其固定 client 读取。Inspector 是 Graph 内的局部视图，关闭它不能更新 Reader 的 selected event。按证据分支进入确切文档版本或打开外部版本链接；后者不会假装走过本地正文 API。

关闭 Graph 还原触发焦点和当前 Reader；进入 Library 再返回则恢复原文章版本与位置。窄屏 Back to Stream 恢复条目焦点和列表锚点。图节点跳文章使用 `/documents/{document_id}/event`，不依赖当时可见／已分页的时间线。若找不到公开条目、请求失败或返回无效，Graph 保留并显示错误；不能关闭后把旧文章当新文章成功打开。

当前真实数据的两条验收必须分开：10 篇日常文章有真实中心，但没有已记录的关系边，显示空邻域；ReAct 有已核对的关系、主张和外部 v3 证据。没有据此证明“日常文章 A→Graph→另一篇本地 B”的完整正向路径。下图的版本分支是现有接口行为，不是假定每一篇文章都有可走通的证据链。

![AF-03 Reader、Graph、Inspector 与版本读取的时序以及无数据和返回边界](figures/reading/navigation-sequence.svg)

**AF-03｜Current Implementation；正向数据覆盖有限。** 纵向表示逻辑先后而非耗时。缺失关系在空状态停止；证据的本地版本与外部来源是互斥分支，不是先后必经步骤。

## 5. 获取、质量与失败恢复：不能只有一个 Success

`Collection` 是 opt-in 的公开阅读模式：启用后首次无运行记录可以有界初始化，之后手动 Refresh；本轮不启用它。它不等于旧的 `JobRunner` import/refresh 队列，也不等于长期调度器。公开请求由 `PublicSession`／既有网络边界控制协议、目标地址、robots、大小、超时与请求预算。来源能返回 RSS，只证明 discovery health，不保证每条正文可读或身份可信。

发现条目先保存元数据和访问结果。`classify_html` 分别返回 FULL_TEXT、EXCERPT_ONLY、METADATA_ONLY、BLOCKED 或 FAILED。只有实际正文通过质量检查、标题对应并保存成功，`WorkspaceResearch.save_material` 才产生 event/version 引用。受限或失败条目保留原因和原链接，不生成伪正文；重复内容复用版本，改变的原文保留新版本，不能覆盖旧证据。

每个来源的 health 与 counts、每个条目的质量及最近尝试、整个 run 的 success/partial/failed/cancelled 是不同层次。一次正文失败仍可与发现成功并存；重试失败也不应抹掉已有完整正文。Collector 的 capture success 不是研究 verification；source-bound／supported／disputed、read/unread 和 interpretationState 也不互相设置。

Collection 启动发现上次运行仍为 running 时，将其记为 interrupted，等待手动 Refresh，不声称已自动续完。旧 `wb_jobs` 路径另外由 `recover_jobs` 把 queued/running 标为 interrupted，再由受保护的 retry 命令建任务。两套实现不能在一张图里被混成同一个状态机，也不能因此重复启动定时获取。

![AF-04 公开阅读 Collection 的来源健康、正文质量、保存与中断后手动恢复](figures/reading/collection-recovery.svg)

**AF-04｜Current Implementation，需显式启用。** 箭头是本模式的处理与恢复关系；不是所有 Collector 的统一编排。失败没有通向事实晋级的捷径。

## 6. Figure Inventory：保留、补齐与不实现

| 类型 | 已有来源 | 本轮处理 |
| --- | --- | --- |
| System Context / Container | 总书 GI-D02、GI-D03；课程 TraceReader architecture Mermaid | 保留；AF-01 补当前命名空间／存储范围，不将逻辑层夸成微服务。 |
| Data Ingestion | 总书 GI-D04／05、GI-D08 | 保留；AF-04 补 Collection 的质量分岔和恢复。 |
| Document / Version / Evidence | 总书 GI-D06 概念图、GI-D07 SQL ERD；冻结 EvidenceReference | 保留；AF-02 专门区分 SQL、服务引用与证据用途。 |
| Stream / Reader / Graph / Inspector | 总书 GI-D13 信息结构、隔离原型；正式交互测试 | AF-03 新增真实时序、状态持有和失败返回。 |
| Reading & Verification State | 总书 GI-D09 获取任务、GI-D10 观察核验、GI-D12 批注 | 保留；本专题解释其独立性，不合成一个“已读即核验”状态机。 |
| Knowledge Graph Schema | 总书 §5／8.1、LocalNeighborhood DTO、ArticleJournal | 已有类型化关系；没有图数据库 schema，也没有通用 Evidence Graph UI。 |
| Agent Reading Note | Integrated Reading 的最小方案；总书 GI-D11 是既有提案／审批说明 | 仍为 Proposed。现有手动 Note 不冒充模型生成流程，不新增虚构 API 图。 |
| Failure / Recovery | 总书 §7.2／12，旧 JobRunner 状态、Collection.startup | AF-04 与 §5 分清两条路径；不实施新的自动恢复。 |

主工程现有三张 reference-book SVG／PNG（knowledge-map、research-loops、scholar-route）继续保留；其余 Mermaid 仍可编辑。课程镜像的 `tr-06-logical-architecture.mmd`、`tr-08-provenance-er.mmd` 已读取作比较；随后找到独立课程 checkout `hust-software-engineering-2026`（本次定位的 HEAD `366cbf2`），核对了 `showcase/README.md`、`showcase/source/figures.json`、`showcase/manifest.json`，以及 `visualizations/orbisarium/README.md` 和可编辑源目录。Showcase 中的 App／Agent／Shared Kernel、云运行等是目标或混合视角，不能作为正式 WebUI 已完成的依据。新图复用其白底、彩色轮廓、黑色图标、开放 V 箭头和短标题气质，具体配色／字体仍以主工程已保留的 Classic Paper C 快照和导出器为权威；不复制课程图的旧连接、不另建主题、不修改课程仓库。

<a id="figure-maintenance"></a>

## 7. 可持续更新，而不是自动画出“真相”

可编辑图源是 [model.cjs](figures/reading/model.cjs)，复用 [reference-book 图源](../context/figures/reference-book/figures.json)中的 style／icon 权威与已有导出器。图里的对象、边、说明都带 source binding；binding 指到本仓库代码／契约／测试中的可核对片段。生成的 manifest 记录本次输入与输出摘要，不含私有正文或数据库。它是导出说明，不是新业务模型或长期运行台账。

更新顺序是：先改完整说明和相关接口依据；按下表确定受影响 Figure；改相同 ID 的源；导出 SVG／PNG；检查正文到图、图到来源两个方向；实际渲染并修复几何；最后更新提交与验收记录。不因其他图的 hash 变化重绘合格旧图。静态 source binding、hash 或绿色测试不能代替人工判断语义、真实设备体验或用户理解。

<a id="figure-typography"></a>

### 字体角色与可读性

**2026-11-16 用户明确修订：**现行七张图的英文标题、说明小字、字段说明、箭头标签、图内副标题和注记均使用 Chalkboard SE。标题保持半粗，说明和关系标签使用常规字重；中文和缺失符号由 PingFang SC／系统字体回退，不伪造手写字形。技术／概念是图的用途分类，不再决定是否使用 Arial。此前只改标题／区分两种字体的方案已被本次明确选择替代；这项偏好仅限本图族，不改产品 UI、文档正文或其他项目字体。七图仍共用同一 style 源、配色、字号层级和导出器。节点标题／说明仍为 19／17px，不用缩字、`textLength` 拉压或转曲线掩盖拥挤。

字体声明不等于实际字形。检查须记录平台真正使用的字体，核对完整名称、字符回退、图标间距、上下留白、标签底衬及画布边界，并实际看图。缺少可选手写字体时也要核对后备字形；为此扩大了研究循环图的长标题节点，并微调三张概念图的内容组和端点。窄窗保持原生文字尺寸及局部横向滚动；缩小的整图只能辅助看构图，不能代替原生字号检查。SVG 不嵌入字体，跨系统字形一致性仍有边界；DPR2 PNG 固定本次渲染，可供不支持 SVG 的宿主回退。

本项目的有界检查入口是 `node scripts/check_figure_typography.cjs --screenshots`，覆盖 AF-01—04 和共用导出器的三张 reference-book 图。它检查实际文字边界、留白、图标间距、文字重叠、标签底衬；对每一处包含英文或数字的文字检查实际平台字形是否由 Chalkboard SE 提供，而非仅看 CSS 声明，箭头标签不例外。另检验 PNG 非空与尺寸，并复验原生图的窄窗嵌入和一种字体回退。阈值是本图族的回归门，不是共享制图方法的通用常数。它不能证明语义、箭头可理解性或读者体验；最终输出仍要逐张看图，历史附录和 Mermaid 不在此脚本的七图范围内。

字体对照页默认单栏、After 在前和 100% 原生字号，以 DPR2 PNG 按原图尺寸展示来固定实际字形，同时保留可编辑 SVG 链接；不嵌入或分发字体。整图缩略仅是构图辅助，不是小字验收状态；旧双栏缩略默认值在 801px 等宽度会把说明降到很小，已退出本次评阅入口。原生横向滚动仍是查看宽图的方式之一，不代表窄窗的完整研究阅读体验已经被验收。展示页控件和本文正文不套用图内手写字体。

| 变化 | 至少复核 |
| --- | --- |
| App/API 组装、工作区 root、prepared/local 读取范围或访问权限 | AF-01；总书 §3／6／12 |
| migration、DocumentVersion／Representation、bodyHash、EvidenceReference、annotation 校验 | AF-02；总书 GI-D07／12 |
| 阅读锚点、Graph client、Inspector 分支、文档跳转、焦点与失败处理 | AF-03；连续性与图谱浏览器测试 |
| Collection.startup/run/record、PublicSession、正文质量枚举或持久化路径 | AF-04；不要漏查独立的 wb_jobs 路径 |
| Agent Note 从 proposal 变成真实实现 | 先更正状态／正文；到时再补一张执行及失败图，不能复用旧审批图假装已实现 |

```sh
node scripts/export_architecture_figures.cjs --check
node scripts/export_architecture_figures.cjs --png
node scripts/export_architecture_figures.cjs --check --preview
node scripts/export_architecture_figures.cjs --check --changed-since HEAD~1
python3 -m pytest -q tests/test_architecture_figures.py
python3 -m pytest -q tests/test_figure_typography.py
node scripts/check_figure_typography.cjs --screenshots
```

`--changed-since` 只针对登记的文件报告需要人工复核的图；不启动 Agent、修改图源或自动确认新架构。代码重构、TS 类型、迁移与真实 trace 可以帮助识别变化，但不能仅从 import／外键推导完整权限、失败和调用语义。

`--preview` 在忽略的验收产物目录生成本文的 HTML 阅读版，不启动服务。窄窗口内保持图的原生字号并局部横向滚动；文字正文仍可正常换行。Markdown 默认嵌入 SVG，同行 PNG 是不支持 SVG 的宿主回退，不包含私有来源。

后续优先级：**P0** 在普通文档检查中运行这组有界校验；**P1** 让类型／迁移差异指出受影响图和契约；**P2** 将脱敏真实 trace 与 AF-03 的逻辑消息逐项比较；**P3** 再增加多宿主 SVG/Markdown 兼容与过期提示。没有配置新的 CI、持续调度、自动制图或 trace 上传。GitHub Markdown、Obsidian、Safari 等宿主没有本轮实际打开的，仍标为未验收。

## 8. 来源与验证边界

下方 11月12日和 11月15日记录是当时的技术检查，不是用户的阅读接受。11月16日用户明确指出 After 仍不满足目标，并选定说明小字和箭头标签也使用 Chalkboard SE；现行字体约定以 §7 为准。旧计数和旧配色／字体方案不能替代新导出的实际检查。

**2026-11-16 本轮字体导出：**七张图重新导出 SVG／DPR2 PNG，逐张查看，182 个文字节点记录实际字形；英文及数字检查确由 Chalkboard SE 提供，包括说明与箭头标签，常规说明记录为 `ChalkboardSE-Regular`。为新字形增加三处节点高度并调整相应端点，扩大标签顶部底衬，不缩小文字、不改字段或关系。语义投影与修订前逐项相同；27 项 Python 文档检查和 8 项 Node 图示检查通过。独立 Chromium 验证 390／700／800／801／900／1440px 的默认原生阅读、PNG 加载与缩略切换；这不等于 ChatGPT 当前标签或完整窄窗研究体验已获用户接受。新的平台字形记录、原尺寸小字／箭头 PNG 样本和前后对照保留在本机 `artifacts/runs/2026-11-16/chalkboard-all-text-v01/`；旧入口已更新，不分发字体文件、资料或产品数据库。

主要实现：[Workbench 组装](../../src/getinfo/workbench/app.py)、[本地研究投影](../../src/getinfo/workbench/research.py)、[只读路由](../../src/getinfo/workbench/research_routes.py)、[版本类型](../../src/getinfo/source_documents/versioning.py)、[Workbench 存储](../../src/getinfo/workbench/store.py)、[Collection](../../src/getinfo/workbench/collection.py)、[正文质量](../../src/getinfo/workbench/ingest.py)、[GraphModal](../../webui/src/features/graph/GraphModal.tsx)、[阅读连续性](../../webui/src/features/reader/readingContinuity.ts)、[冻结 DTO](../contracts/ui-read-model-v0.1.ts)。

已有运行验收见 [Integrated Reading](integrated-reading-v0.1.md#executed-acceptance)，并行未提交的产品化结果见其后续明确标注段落；本轮不将旧测试数当成新的全产品通过证据。图文检查、导出回放、实际渲染和本轮选跑测试在交付中分别报告。未实现跨文章关系、模型生成精读或持续监控的限制保持不变。

本轮已实际执行：四张 SVG／DPR2 PNG 导出、17 组代码／契约／测试定位检查，以及本文 HTML 阅读版在 390／900／1440px 的嵌入检查。窄窗图内可横向滚动，页面本身没有横向溢出；四张图均可加载。七项文档防回归检查连同本地公开投影、journal 读取测试共 51 项通过。几何检查与人工看图分别执行，已修复文本越框、标识重复、标签遮挡箭头、分组标题穿线及来源分支标题重叠。诊断器仍保留字体替换、语义和读者理解的人工复核项；没有据此宣称所有宿主或产品全链路已通过。

**2026-11-15 字体复验。** 从用户报告的 AF-02 出发，复核七张现行 SVG／PNG，保留修订前源与图。原生渲染确认技术标题为 Chalkboard SE Bold、英文说明由 PingFang SC 渲染；新增诊断在原图发现 12 项留白／图标间距问题。先区分技术与概念字体，再修复内容组和后备字体下的长标题空间；最终七图在本机 Chromium 的原生测量、Arial 回退及 390／700／1440px 图像嵌入检查中没有已登记的字体／留白错误，DPR2 PNG 非空且尺寸正确。语义投影逐项比较，名称、正文、来源定位、状态、关系及条件保持不变。原生截图已逐张审查；这些检查不等于全产品测试、其他宿主验收或用户阅读认可。ChatGPT 内置浏览器本轮尝试读取超时，不能声称该宿主已复验；用户截图底部的宿主浮层不属于 SVG 裁切。证据和前后对照保留于本机 `artifacts/runs/2026-11-14/figure-typography-v02/`（任务开始日目录），不包含产品数据库或私有研究正文。
