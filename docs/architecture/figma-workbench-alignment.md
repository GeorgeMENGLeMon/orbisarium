# Figma 与 Workbench 实现对照

核查日期：Figma 基线 2026-09-28；本地 Library 验收 2026-09-29。用途：连接设计 chat、Figma 和工程实现，不代替长期产品约定。

## 先看结论

这是同一个 GetInformation 项目，不是分别开发一个 Figma demo 和另一个 WebUI。
Figma 中的 baseline、design、prototype 分别用于保留起点、确定视觉结构、验证操作，
这里的 React 工作台负责把它们接到真实资料和持久化状态上。

首版 Dogfood 已能本地读资料、收藏、继续阅读、手动获取、证据检查及版本绑定的高亮/笔记。
最新一轮补上英文界面、紧凑 Stream 和本地 Library。它仍不是自动研究系统：新增资料不会自动生成分析，
证据不足时也不会显示原型中的 `Grounded` 等标记。

## 共同依据

- [Figma 项目目录](https://www.figma.com/files/team/1646873043359175199/folder/660352576?fuid=1644602663449549495)：通过 Figma 连接核对，包含 `00 — Product Map`（FigJam）与 `01 — GetInformation UI`（设计文件）两个文件。
- [01 — GetInformation UI](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/01--GetInformation-UI?node-id=3-203)：已通过 Figma 连接读取页面结构及关键节点的设计上下文与截图。
- [Figma原型设计流程](https://chatgpt.com/share/6ab90668-3128-83ee-8205-d017adc4097a)：设计与学习讨论。此轮读取的是对应对话可访问的最近内容，不声称扫描了全部历史。
- [GitHub 仓库](https://github.com/GeorgeMENGLeMon/my-information-research-lab)：保存设计约定、代码及验证说明。
- [UI / Backend Contract V0.2](ui-backend-contract-v0.2.md)：交互语义与长期数据边界。
- [首个端到端流程](webui-first-vertical-slice-v0.1.md)：包括尚未完成的 Evidence、Target 和批注。
- [Dogfood 范围与回执](workbench-dogfood-v0.1.md)：真实已交付子集，而不是整个原型的完成证明。

当前文件中有两个同名 `01 — Screens` 页面，不能只凭页面名挑选实现基准。
本轮未修改、移动或删除任何 Figma 节点。以下以节点 ID 定位：

| 层次 | 节点 | 如何使用 |
|---|---|---|
| Baseline | [4:4](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=4-4) | 历史起点，不覆盖后续设计 |
| Design | [7:4 Workbench / V0.2](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=7-4) | 阅读区、信息层级、Context 的完整设计参考 |
| Prototype 页面 | [3:203](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=3-203) | 是页面，不是一个屏幕的尺寸或实现规格 |
| All / Focused | [20:39](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=20-39)、[20:185](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=20-185) | 工作台与筛选状态 |
| Focus Selector | [20:572](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=20-572) | 锚定浮层、搜索、多选、应用与取消 |
| Evidence Inspector | [20:404](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=20-404) | 右侧证据检查与返回 Context；证据数量由本地真实记录决定 |
| Target Profile | [20:484](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=20-484) | 主区域完整档案与返回原阅读位置 |
| Highlight Toolbar | [20:628](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=20-628) | 原文块内选区、高亮、笔记与复制 |

本轮获取了 7:4、20:39、20:572、20:404、20:484 的设计上下文与截图，
其余节点通过页面结构确认；未宣称重新播放并验收了所有原型连线。
短流程原型中省略的内容，不自动视为已取消完整设计中的对应模块。

## 本轮修正及仍有差异的地方

| 区域 | 当前实现 | 代码入口 |
|---|---|---|
| 桌面骨架 | 1440px 下导航 64、时间线 340、Reader 外边距 32、Context 220、间距 24；Context 默认可见 | [布局样式](../../webui/src/styles/workbench.css)、[tokens](../../webui/src/styles/tokens.css) |
| 字体与阅读层级 | 本地打包 Geist / Geist Mono / Inter；标题 28px、正文 14px / 1.6；中文保留系统字体回退 | [main](../../webui/src/main.tsx)、[样式](../../webui/src/styles/workbench.css) |
| 时间线 | 人物、日期在顶部；来源、状态在底部；单击事件切换正文；人物点击与事件点击分离 | [TimelineItem](../../webui/src/features/timeline/TimelineItem.tsx) |
| Focus Lens | All / chips / overflow / Add；搜索、多个目标、应用、取消、Escape、外部点击关闭；不替换 Reader | [FocusLens](../../webui/src/features/timeline/FocusLens.tsx) |
| 多目标数据查询 | 复用现有实体 ID；多个 `entity_id` 取并集，并与搜索、已读/收藏过滤组合；同一事件不重复 | [本地接口](../../src/getinfo/workbench/app.py)、[store](../../src/getinfo/workbench/store.py) |
| Context | 目标、出处、获取时间、真实正文状态与分析状态；默认展示；可关闭 | [ContextPanel](../../webui/src/features/reader/ContextPanel.tsx) |
| 人物 / Lab 操作 | 点击打开主区域档案；Shift-click 直接切换 Focus 成员；返回保留原文章及滚动位置 | [App](../../webui/src/app/App.tsx)、[TargetProfile](../../webui/src/features/targets/TargetProfile.tsx) |
| 阅读连续性 | 筛选和打开档案保持所选正文与滚动位置；选择新事件按其版本恢复位置 | [App](../../webui/src/app/App.tsx) |
| 证据检查 | 只将右侧 Context 切换为 Evidence Inspector；同版原文中找不到引用则不展示，缺少 claim 明示缺口 | [EvidencePanel](../../webui/src/features/reader/EvidencePanel.tsx)、[证据接口](../../src/getinfo/workbench/app.py)、[关联规则](../../src/getinfo/workbench/store.py) |
| 目标档案 | 复用 `entities`、`entity_profiles_v2`、来源渠道及本地事件；资料不全显示缺口，不另建身份 | [TargetProfile](../../webui/src/features/targets/TargetProfile.tsx)、[目标投影](../../src/getinfo/workbench/store.py) |
| 高亮与笔记 | 只允许单个语义块；SQLite 保存原文版本、正文指纹、块与选区；旧版批注待核对，不自动搬移 | [AnnotatedSource](../../webui/src/features/reader/AnnotatedSource.tsx)、[批注存储](../../src/getinfo/workbench/store.py) |

以下差异是明确保留的当前范围，不是已完成的设计还原：

- 导航只放已实现功能：Stream、Library，底部 Sources、Activity；Saved 只保留在 Stream 筛选和文章操作中。没有工作的图谱、设置、聊天按钮不装成可用。
- 搜索、未读和收藏是 Dogfood 新增操作。搜索现在替换标题行，Focus 压成固定一行；默认列表起点以不超过 144px 为目标，而非继续累加控件高度。
- 数据采用实际日期和来源状态。原型的 `Verified`、相对时间、实验数值不复制为真实证据。
- 原文及已有证据绑定分析可读，但尚无新的自动 Summary / Evidence 综合。证据侧栏展示的是同版来源绑定，不代表独立复核。
- 目标档案是可读的第一版，不包含原型中尚无本地资料支撑的关系图和自动补全画像。
- 1150px 及以下默认收起 Context，按需置于阅读区下方；760px 及以下切换列表和正文。
  这是避免挤压正文的工程适配，不宣称有对应已批准的 Figma 移动稿。
- 图片仍链接到原始出处，不自动载入外站图片；避免后台追踪和不受控外部请求。
- 高亮/笔记目前覆盖 Markdown 段落与二、三级标题，跨块选区拒绝保存；导出、Reader Focus Mode、固定阅读标签仍属后续范围。

## 阅读闭环的数据路径

| Figma 节点 | React 操作 | 本地数据来源 |
|---|---|---|
| 20:39 / 20:185 | 时间线选事件，正文和右栏保持同一事件 | `GET /api/v1/workbench/timeline`、`GET /api/v1/workbench/events/{id}`；`wb_items` 与文档版本存储 |
| 20:404 | Evidence 图标打开右侧证据检查，返回 Context | `GET /api/v1/workbench/events/{id}/evidence`；原文版本与严格同版 `evidence_spans` |
| 20:484 | 人物/Lab 名称打开完整档案，返回原文章 | `GET /api/v1/workbench/targets/{entity_id}`；现有实体、档案、渠道、本地事件 |
| 20:628 | 选原文字段，保存高亮/笔记或复制 | `GET/POST /api/v1/workbench/events/{id}/annotations`；本地 `wb_annotations` |

批注写入仍受本机会话与同源校验；只有正文版本和指纹同时匹配才作为当前高亮恢复。
在新版本中只报告旧批注数量，不猜测新位置。页面不会执行外部 HTML，也不自动请求外部图片。


## Visual authority update — 2026-09-29

From this point forward, approved Figma design is the **visual source of truth** for WebUI implementation. The running WebUI remains the factual record of what is currently shipped, but Work/Codex must not use the existing implementation as permission to visually override an approved Figma state.

Approved implementation page:

- `07 — Approved Visual Spec` — page node `70:2`
- Stream canonical node: `70:7` — `Stream / Approved Desktop`
- Library canonical node: `70:123` — `Library / Approved Desktop`
- visual rules node: `70:242` — `Approved Visual Rules`

See [Figma Visual Source of Truth](figma-visual-source-of-truth.md) for the implementation-fidelity protocol.

The latest approved visual changes are:

- Stream becomes a continuous chronological timeline with a light vertical spine through avatar/event nodes; normal events lose enclosing card borders and selected state uses subtle background instead.
- Library uses an Obsidian-like local point graph for semantic exploration, with Graph/List as alternate projections over the same objects.
- Library Target Context rail is widened to 320px and contains relationship context plus a compact Recent Activity event timeline.
- Sources + Activity are consolidated under one Operations utility entry; Stream and Library remain the two primary workspaces.

`05 — Current Product` remains an implementation snapshot/comparison surface and `06 — Library Exploration` remains exploration history. `07` is the visual implementation authority.

## 设计与工程怎么配合

1. 设计 chat + Figma 讨论并验证布局、组件和交互；为确定的修改附具体节点链接。
2. 影响行为或数据的决定更新同一份 [V0.2 约定](ui-backend-contract-v0.2.md)；纯视觉变化更新节点和本表，不反复创建相互竞争的规格。
3. Work 读取批准 Figma 节点、截图和现有代码，在原有数据/API 上实现；视觉不得自行偏离批准节点。若工程约束要求可见改动，必须先回 Figma 更新/批准，再实现。
4. 测试行为，再比较同宽截图；区分设计一致性、受控测试通过、真实外网获取成功。
5. 提交并同步到 GitHub 后，另一个 chat 才能从仓库读到这一轮代码。Figma、聊天和本地 Git 不会自动相互同步。

本地分支为 `codex/workbench-learning-01`。阅读闭环实现已提交并快进推送到远端 `main`；
本机工作台继续使用同一代码目录和独立的本地 SQLite，Figma 文件本身未因 Git 推送而自动改动。
“先用真实产品、之后再学”已取代之前的“你先写核心练习”，并不意味着放弃已讨论的设计。

## 验证与下一步

本轮相关后端与既有 API 59 项、前端 24 项、桌面/紧凑/窄屏浏览器 9 项已通过，类型检查和生产构建通过。
浏览器测试包括证据缺口、档案返回、批注刷新、键盘、阅读位置、收藏、任务失败及无横向溢出。
截图在 `webui/test-results/`，内容明确标为合成测试资料。另用 2026-09-27 获取的
Anthropic Research 本地文章检查了 13,983 字正文、真实来源链接、无 claim 的证据缺口与
Anthropic 档案的 10 条关联动态。真实数据检查不等于外网采集成功或研究结论已核实。
本轮未启动新的采集、模型调用、云服务或定时任务。

## 最新增量：英文界面、Stream 与 Library

这轮依据用户确认的计划，不重新绘制 Figma；下面是相对 20:39 / 20:484 的
明确产品变更，不能描述为新 Figma 节点的逐像素还原。

| 区域 | 已实现变更 | 代码 / 数据 |
|---|---|---|
| Stream 顶部 | 同行标题/搜索、32px Focus、All / Unread / Saved；非空搜索保持可见，空搜索可用 Escape 收起 | [App](../../webui/src/app/App.tsx)、[FocusLens](../../webui/src/features/timeline/FocusLens.tsx) |
| 界面语言 | 控件、状态、日期、无障碍名称统一英文，文档语言为 en；原文/笔记/目录说明不翻写 | [API 类型与日期](../../webui/src/api/workbench.ts)、Reader 组件 |
| Library 导航 | People、Labs & Teams、Concepts、Works；All 可筛 Seminar 等类型；独立搜索和方向筛选 | [LibraryWorkspace](../../webui/src/features/library/LibraryWorkspace.tsx) |
| 档案 | 身份、推荐理由、方向、推荐阅读、已有动态、渠道与缺口、目录出处 | [TargetProfile](../../webui/src/features/targets/TargetProfile.tsx) |
| 名册接入 | 18 人物名册记录 + 22 P0 Lab 种子 + 100 Atlas 记录，映射到现有 entities | [library.py](../../src/getinfo/workbench/library.py) |
| 两条探索路径 | 人物/团队 → 方向 → 其他对象/作品；方向 → 对象 → 原始材料。可读本地作品打开 Reader，否则外部原文 | `GET /api/v1/workbench/library`、`/library/concepts`、`/library/works`、既有 targets 接口 |
| 上下文保留 | 两个入口保留各自筛选/列表位置，Library 内有详情返回历史，进入原文后能回 Library | [Library 浏览器测试](../../webui/tests/browser/library.spec.ts) |

### 本地接入记录

- 导入前已有 3 个规范机构实体、110 条文章；目录导入新增 137、复用 3、冲突 0。
- 第二次导入新增 0、复用 140。最终 140 个对象、111 个目录方向、113 项 URL 去重的推荐阅读。
- 52 个 Person；85 个 Lab/Team/Group/Organization/Institute/Department；其余为 Seminar、Community、Project。DAIR.AI 沿用旧 ID，但显示为 Organization。
- 所有 140 条输入都至少存在一个未记录渠道，不会显示全覆盖；40 条 Atlas 精核记录仍与自动采集未验证状态分开。
- 原 110 条文章、70 条含历史来源的数据库记录、2 个获取任务不因目录导入而增加；配置、定时器、云服务和模型均未动。
- 本地备份及逐条 receipt 位于运行目录 `library-imports/430128e2da8842b7b24d4a5d9031cd2a/`，SQLite 完整性检查为 `ok`。它不是远端灾备演练。

这轮后端及既有 API 68 项、前端 27 项、浏览器 12 项通过；浏览器覆盖
1440、876、390 三种宽度以及已读/收藏、证据、笔记、失败重试、分页、双向探索和位置保持。
界面截图位于 `webui/test-results/`，测试资料仍清楚标为合成内容。另在实际运行库
走通 Tri Dao → AI infra → 相关人物/团队及阅读目录，三种宽度的 Stream 列表
起点均为 136px、无横向溢出和页面异常；真实截图及回执位于
`output/workbench-library-qa/`，可用 `webui/scripts/verify-local-library.mjs` 重新检查。
该检查只读取本机页面，不点击刷新、导入或外部原文；不属于实时采集成功证明。
独立审查发现的缺失身份网址误复用与切换入口丢失分页问题，均已补回归测试并修复；
缺少正向身份匹配的改名进入冲突清单，已加载的目录分页随入口切换保留。
当前改动验收与 Git 同步状态以本轮交付消息和提交记录为准，不由旧版验证数字推断。

完整关系图、自动身份/概念发现、AI Workspace、Notebooks / Projects、Opportunities
仅写入 [同一份产品约定第 19–21 节](ui-backend-contract-v0.2.md#19-stream--library-dogfood-increment)。
不显示占位导航，不把推荐关联冒充任职/合作事实，不预先选定聊天服务商。
