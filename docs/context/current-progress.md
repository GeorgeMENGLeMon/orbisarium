# Current Progress

[项目首页](../../README.md) · [系统地图](getinformation-system-map.md#current-map)

<a id="current-state"></a>

## 当前状态

**2026-11-06｜两仓协作整理：**[主工程／课程版地图](../collaboration/repositories.md)记录默认 `main` 与工作分支的差距、课程独立原型和报告入口、149 个源文件的导出基线及隐私／回流规则。课程侧在独立检出中新增团队导航与只读共享快照检查，提交 `46e8e9b`，Gitee 写入认证待完成，未记作远端发布；未刷新产品／课程核心、未合并主线、未夹带原目录的报告与研究草稿。已按用户确认将 GitHub 仓库更名为 `GeorgeMENGLeMon/orbisarium`，保持私有、默认分支与本地包名不变；Gitee 名称不变。

**2026-11-06｜文档创作约定：**已将[文字独立完整、组件化编排与 SVG／PNG 嵌入 Markdown](getinformation-chat-handoff.md#document-visual-authoring)加入现有总交接及 `AGENTS.md`。后续主动使用有助理解的图文表达，保留可编辑原稿与静态兼容层；这不是全库重绘、已有文档批量导出或 App 能力新增。

**2026-11-06｜完整讨论与原生富文本检查点：**[架构讨论记录](records/2026-11-06-world-intelligence-architecture/README.md)保留本次提供回答的十四节、最终建议及完整原始导出，新增[组件化阅读稿](records/2026-11-06-world-intelligence-architecture/reading.html)：实际图标、卡片、分栏、连接图、纵向步骤、代码复制与图表展开；完整 Markdown 和 Mermaid 图源继续保留。这是文档呈现，不是 App 前端改版。九份 PNG 附件映射到五张不改动的校对原图。总交接新增[来源入口与边界](getinformation-chat-handoff.md#architecture-chat-record)。文档分支 `codex/architecture-chat-record-v01` 从既有愿景文档头 `e3b583d04bd4e7913f3deb0f18c776c75b327435` 接续；这是记录复原，不批准新架构、运行时、调度、迁移、费用或主线合并，也不宣称恢复未提供的其他 Chat 消息。

**2026-11-06｜叙事与需求同步：**[项目首页](../../README.md)与主规格已采用用户指定的完整叙事、使命、愿景和产品定义原文，并可直达[完整愿景](getinformation-chat-handoff.md#vision-narrative)。主规格补齐[实体关注与关注组合](getinformation-chat-handoff.md#entity-centered-following)、[轻量资料管理候选](getinformation-chat-handoff.md#lightweight-library-options)、[主动研究的行为规约](getinformation-chat-handoff.md#inquiry-behavior)及[待运行验收](getinformation-chat-handoff.md#inquiry-acceptance)，覆盖多信息融合、竞争解释、取证、影响复查和实际价值比较。文档继续在[愿景与发现叙事草稿](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/11)中维护，基于下方真实阅读实现。Markdown 主源、关注组合、提醒、预测和执行器适配分别保留其候选或待验证状态。

**2026-11-05｜真实采集与阅读 MVP（有限实测）**：[Quick Start](../../README.md) · [公开预设和来源边界](../operations/public-preset-discovery.md) · [Draft PR #10](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/10)，分支 `codex/real-reading-mvp-v01`，叠加在 #9。干净工作区首启一次有界回填，以后手动刷新。来源发现健康、正文质量和作者／时间依据分别呈现。开发实例 166 条去重记录、10 篇全文；干净安装首次受 TLS／超时影响仅 4 篇全文，随后有界手动刷新至 8 篇，不以重试覆盖首次 PARTIAL。真实长文高亮与笔记重启保留；49 项前端测试、类型和构建通过。实现检查点 [`736c40e`](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/736c40ed5a10633936d951d720034544c035b6a5) 包含传输错误退避、窄屏 Reader 入口修复及独立采集验收记录。本次文档同步沿用这些有日期的结果。

课程版仍默认离线；单独的公开核心分支已本地验证，Gitee 写入认证未就绪，不记作已发布。人物多渠道身份关联与内置登录浏览器仍待单独验收。Reader 的来源链接不是内置浏览器；没有启动监控、模型或新的正式研究调查。下方 11-02 及更早记录保留其原有时间范围。

**已有可运行的本地阅读与查证工作台，研究调查完成过有限真实试点；尚未完成稳定、独立、持续运行的研究闭环。**

下列需求与历史基线记录整理于 2026-11-02（Asia/Shanghai），按其各自日期阅读；最新实现与文档检查点见上方。测试结果、网络实测和文档检查分别记录。

**产品名：Orbisarium〔用户已确认〕。** [命名决定与工程兼容边界](getinformation-chat-handoff.md#product-name)已记录；GetInformation／`getinfo` 是现有工程标识。完整愿景持续细化，产品按有界实现与逐项验收推进。

### 代码与验证基线

- **历史实现检查点（2026-10-16）：**[`4803484`](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/4803484705716223fc9a88326064a473c5b60d8a)，包含私有恢复阅读接入；详细结果记录于 [2026-10-16 快照](#verification-2026-10-16)。最新公开阅读实现见本页顶部。
- **历史实现交付分支／PR：**`codex/lean-core-consolidation-v01` / [Draft PR #4](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/4)。其后的历史整理提交 `0ccd517` 没有新增产品能力；当前使用范围按本页顶部的后续检查点判断。
- **入口整理前序：**`codex/docs-entrypoints-v01` 从 `0ccd517` 接续，只整理三个现有入口。后续文档提交不重置产品验收日期。
- **当前文档分支／检查点（2026-10-31）：**`codex/project-master-spec-v01` 从文档基线 `6065fdc` 接续，升级[项目主规格与交接](getinformation-chat-handoff.md#master-start)，补齐愿景、需求、可视化设计、复现与验收追踪；原交接全文保留。新增多领域统一入口、个人 Memory、原生 Agent 与内置研究浏览器目标，当前从需求分析开始。只变更文档，不改变上述实现 SHA、运行限制或产品能力。
- **文档清理分支（2026-11-02）：**`codex/docs-artifact-cleanup-v01` 从上述分支的 `2846448` 接续。两个过时入口原文[并入现有历史文档](../history/getinformation-attempts-and-lessons.md#retired-entrypoints)，[上下文入口](README.md)只保留现行导航。40 处可再生缓存、401 个文件（9.34 MiB 分配块）已可恢复移入本机回收站，逐项哈希核对；不是永久删除或物理空间回收。含链接的旧测试目录与较大运行副本保持原位；未复用旧清理审批。数据库、备份、私有研究、旧人物改动、冻结契约与 Figma 保留，无产品能力变更。

### 能力与限制

**需求检查点（2026-11-02）：**`codex/scholar-related-research-acceptance-v01` 从 PR #8 的 `84cab579b1b948648bf8787add6c05129588b0e1` 接续，叠加 PR #7，不合并 `main`。[真实 Scholar 样例](getinformation-chat-handoff.md#scholar-related-research-acceptance)已人工核对邮件推荐语义、公开有序作者、年份精度、作者稿与访问缺口；[18 项脱敏验收用例](ui-grounded-fixtures/scholar-related-research-acceptance-v0.1.json)全部为 `NOT_RUN`。非本人署名仍可推荐，但算法关联不等于作者关系，模型实例缓存不等于 KV Cache。仅需求／样例变更，无监控、原生执行、数据库写入／迁移或产品能力新增；私有证据留本地，上述实现 SHA 不变。

| 能力 | 已有依据 | 尚未完成／当前限制 |
| --- | --- | --- |
| 本地阅读与批注 | 原文、收藏、阅读位置、版本绑定批注及安装包已实现并验收过 | 资料可能缺失正文；未重新检查本机服务是否在线。[运行说明](lean-core-v0.1.md) |
| Library 与研究读取 | 分组搜索、EntitySnapshot、局部关系和 Evidence 已接入 | 导入目录和研究子集并不等于全量、实时知识网络。[集成记录](library-integration-v0.1.md) |
| 手动获取与 Collector | 公开 HTML 导入、限定刷新及多源适配有实现和限定试点 | 部分站点访问、论文作者身份与渠道覆盖仍有缺口；未启用全量自动追踪。[采集记录](openai-source-expansion-v0.2.md) |
| 调查、草稿与提案 | 历史真实 Agent 调查、接续和恢复留下可回查成果 | 当前 Lean 安装禁用新执行；通用独立 Agent 未完成。试点没有获批的正式问题／线程。[调查记录](agent-native-discovery-v0.1.md) |
| 历史知识阅读 | 五条研究线和相关材料已接入 Reader | 历史解释不是验证事实；缺失附件如实显示不可用。[恢复阅读](recovered-reading-v0.1.md) |
| 正式状态与安全 | 有版本、引用校验、宿主审批及运行审计 | 已有边界不等于所有新场景都通过；没有授权自动晋级事实、身份或订阅。 |
| 新愿景：多领域／Memory／原生能力／浏览器 | 已录入总交接的目标与场景，区分已有能力和未来需求 | 本轮未导入记忆、接入浏览器或扩展 worker 权限；不宣称完整覆盖多领域或全部原生工具。 |

**本次文档／样例验证：**344 处本地链接／锚点检查、35 幅 Mermaid 渲染及新增图目视复查、45 次样例内部引用解析、4 份本机来源哈希／元数据比对、67 项既有契约样例测试及严格 TypeScript 检查通过。原 Workbench DB、冻结契约／schema 和既有未提交测试草稿哈希未变；这不是 18 项新产品场景的运行通过记录。

### 接下来与未来方向

**2026-11-02 需求规划记录。** AI／CS 首轮、多领域方向、时间语义、C 与 [Timeline 详细阅读](getinformation-chat-handoff.md#timeline-briefing)已确认。外部进展、自己的研究／项目进度与新旧资料都属于[全局主动研究](getinformation-chat-handoff.md#proactive-exploration)范围。[范围、停止与重要发现](getinformation-chat-handoff.md#proactive-investigation-requirements)保留为需求工作稿，[数据结构与图谱说明](getinformation-chat-handoff.md#research-state-data-design)区分存储基础和待补能力。后续真实阅读实现及本轮讨论同步见顶部，各项运行与产品验收分别记录。

已有 Agent Memory / Context Engineering 版本与证据链审计保留为可继续的研究试点，不缩减多领域产品愿景，也不是这次自动启动的任务。

**本轮需求补充：**用户愿意为启发、灵光一闪与未知好奇的发现打断阅读；重申[人物／研究员与 Lab 长期追踪](getinformation-chat-handoff.md#target-following-requirements)是原始主线，不限于文档或已知项目关联。具体提醒方式与持续运行仍未批准，无新采集或产品实现。

- **需要单独确认与授权：**独立模型运行路径和新真实调查验收；当前“不新增原生执行”的限制不因本页计划解除。
- **核心稳定后再分期：**少量目标持续追踪、可靠报告与机会发现，以及招生／岗位／比赛流程；不把旧流水线视为当前默认实现。
- **已确认目标、待细化实现：**可管理的个人 Memory、原生 Agent 授权工作区、内置研究浏览与多领域信息入口；检索增强和可关闭的 Jev-like 决策器仍属候选或实验。
- **关联交付：**Gitee 已有独立合成阅读课程版。新增公开采集核心在本地课程分支完成验证，远端写入仍待认证；成熟课程版与新增同步分别核对。[课程版交付记录](https://gitee.com/zhinengruanjiangongcheng/hust-software-engineering-2026/tree/3f7cdc57a7f1120f5e1dbb5ebc1f3f6a207c7e62/implementation/orbisarium-reader)

### 保持不变的边界

当前默认阅读与交接，不自动恢复定时器、新建原生会话、启用云／GPU任务或批准正式事实。
清理审批不能沿用到新批次；私有材料、数据库、凭证和原始轨迹留本地。无产品架构、冻结契约或 Approved Figma 变更。

### 历史记录从哪里查

需要具体测试、容量、清理或恢复证据时，展开下面的完整快照；更多报告从[来源索引](getinformation-source-index.md)按需进入。
历史测试计数只证明当时的对象与环境，不是今天的整体通过率，也不能代替研究价值判断。

<a id="verification-2026-10-16"></a>

<details>
<summary>历史验收：2026-10-16 进度原文（含测试、容量、清理及恢复证据）</summary>

以下原文完整保留。其“当前”“下一步”和分支均指 2026-10-16；今天的阅读入口与建议以上方为准，既有审批限制仍有效。

# Current Progress

Updated: 2026-10-16. Repository is private; receiving chats need authorized access.

## Checkpoint

- **Phase:** Lean Core plus private recovered-reading intake delivered; investigation read timeout fixed. Earlier approved cleanup is complete; no new cleanup executed.
- **Branch:** `codex/lean-core-consolidation-v01`, from PR #3 `aa6b9d1`, not old main.
- **Verified implementation:** [`4803484705716223fc9a88326064a473c5b60d8a`](https://github.com/GeorgeMENGLeMon/my-information-research-lab/commit/4803484705716223fc9a88326064a473c5b60d8a), pushed and remote-ref verified. Journal performance fix: `dfe8cb2`; earlier cleanup: `9fb5d65`. Following documentation commits are visible in the PR head.
- **PR:** [Draft #4](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/4), stacked on [Draft #3](https://github.com/GeorgeMENGLeMon/my-information-research-lab/pull/3) → #2 → #1. No main merge.

## Delivered

- A fresh wheel/venvs/static-UI bundle starts outside the repository without Node, VPS or database server. SQL schema + 28 migrations packaged; no new migrations.
- Workbench-only API profile excludes legacy experiment/operations/control-plane routes. Explicit old tooling remains compatible; not all legacy source is proven removable.
- HTML reading no longer loads mandatory PDF/Pillow; optional extras preserve those facilities.
- Actual verified data clone retained 122 records/243 document objects; one genuine 2023 HTML article made 123. Now **151 records** after 28 explicitly private recovered-reading documents, not 151 recent news items.
- Five historical research trails, original stored companions, model analyses, old reports, canary records and recovery proofs open in the existing Reader. Ninety-two local links resolve; two absent historical attachments are labeled unavailable. Raw bytes/hashes, record provenance and epistemic limits are retained; no old conclusion becomes a fact or verified Signal.
- Full investigation reads previously took 18.82 seconds, repeatedly decoding the entire audit journal. SQL type/key filtering now returns the three saved investigations in approximately 0.12-0.29 seconds over repeated installed HTTP checks, preserving history and approval semantics.
- Reader/source/evidence navigation, saved version-bound annotation and server-restart persistence checked. Four analyses and three evidence-bound question proposals preserved; no approved formal question/thread exists in this pilot.
- Saved-draft Markdown handoff uses the existing application service. User prohibited new native sessions: executor disabled, Start returns 503, unbound continuation fails closed. **Fresh live Start/Continue NOT RUN**, not falsely passed.
- Product decisions/engineering lessons consolidated in existing recovery guides; a private short research-continuity digest explains useful mechanisms and limitations. No private question text, raw articles or DBs uploaded.
- Direct user policy/batch approval was executed: **13,051 files / 2,400,550,912 allocated bytes removed**. Sixty-five held fixtures retain their hashes. First execution stopped after 8,825 files on frozen test permissions; an explicit same-batch resume removed the remaining 4,226 and restored all 25 parent modes. Original partial failure remains in the private audit, not rewritten as success.
- Operator-only cleanup pins the actual approval/window and exact batch; full preflight, durable intents, visible-consumer checks and explicit execution/resume flags remain separate from App/AI tools. No standing permission for another batch.

## Measurements And Verification

- Initial clean runtime: **493,125,632 allocated bytes (~470.3 MiB)**; after capture/acceptance **482,784 KiB (~471.5 MiB)**, including backend, isolated SDK/native binary, UI and state.
- Initial source checkpoint (including legacy compatibility): 391 files / 7,065,344 logical bytes / 7,933,952 allocated bytes; subsequent operator code is small and not part of the active App import path. Developer frontend dependencies: 196,236 KiB, unnecessary to serve.
- At the earlier cleanup: project parent **23,949,924 → 21,617,936 KiB**, net reduction **2,387,955,712 bytes (2.22 GiB)**. Removed file allocation: **2.24 GiB**; observed volume-free gain: **2.18 GiB**, not exclusive APFS attribution. The then-measured historical parent was 20.62 GiB. Current separate installed bundle after private intake/update: **487,232 KiB (475.8 MiB)**. Local rollback/proof packets add storage, not reclamation; shared Python/OS/account state is external.
- Final recovered-reader backend: **2,999 passed /44 optional skips**, including **17 focused journal/intake tests**. Existing 3 warnings remain. Earlier post-cleanup checkpoint: 2,982/44 and 43 cleanup-safety checks; these remain historical, not new deletion acceptance.
- Separate Codex worker: **29 passed**. Fresh deterministic SDK regeneration from exact historical Git ref: **34 passed**, zero skipped/provider/native sessions. Earlier wrong-interpreter skips remain failed diagnostics.
- Frontend **43 passed**, TypeScript/build pass; browser **24 passed** at four widths. Actual recovery guide -> trail -> stored source -> reload checked without a new tab; 1440/390 screenshots show no page overflow. Existing missing favicon 404 only.
- Original protected and pilot DB hashes remain unchanged. The installed reading DB intentionally gained 28 documents; its verified rollback clone, canonical research-state hash and existing annotation are preserved. Native execution and scheduling remain disabled. The earlier cleanup's absent-path/restored-mode/65-held-hash proofs remain separate.
- Changed-guide local links, explicit source staging allowlist and Gitleaks pass. Frozen contracts, Figma, active registries, schema and Automation Registry unchanged.

## Limits / Next

1. The [approved batch is complete](../operations/disposable-test-execution-v0.1.md). Do not extend/reuse that approval. Unique backups/private state and dirty worktrees still need independent recovery/preservation plus separate approval before reclamation.
2. Read the five trails in the installed Reader, then choose which historic question/source deserves further review. Continue the existing version/evidence audit from saved drafts; no new native session, scheduling, cloud/GPU work or canonical promotion is authorized.
3. The earlier real-model pilot remains documented, but the new runtime intentionally validates safe handoff only. Current work does not resolve Collector V0.2's authorship/access gaps or make the entire historical system production-complete.
4. Unrelated pre-existing `src/getinformation_codex.egg-info/`, local environments, DBs, source bodies, private digests, traces and proof packets stay uncommitted.
5. New test-output readiness is HOLD: 4,641 conditional files /99.12 MiB; exact regeneration and fresh approval are missing, so execution-ready/approved/reclaimed bytes remain zero. Private manifests are local, not an executable continuation of the completed batch.

## Read Next

Historical-document checkpoint, 2026-10-16: [attempts and lessons](../history/getinformation-attempts-and-lessons.md) consolidates bounded source-reviewed history on `codex/historical-knowledge-consolidation-v01`. HISTORICAL / NON-NORMATIVE, optional reference only; no product capability or implementation checkpoint changed.

- [Recovered reading: private intake, source/evidence navigation, timeout fix and new cleanup HOLD](recovered-reading-v0.1.md)
- [Actual cleanup, volume/project deltas and explicit failure recovery](../operations/disposable-test-execution-v0.1.md)
- [Lean runtime, actual outcomes, footprint and retirement boundaries](lean-core-v0.1.md)
- [Product decision evolution and engineering playbooks](legacy-recovery/architecture-decisions.md)
- [Historical research summaries and private reading locations](legacy-recovery/research-sample-v0.2.md)
- [Automation Registry](../operations/automation-registry.md), [detailed handoff](getinformation-chat-handoff.md), [source index](getinformation-source-index.md)

</details>
