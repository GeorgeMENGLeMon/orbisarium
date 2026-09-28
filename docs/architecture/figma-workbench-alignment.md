# Figma 与 Workbench 实现对照

核查日期：2026-09-28。用途：连接设计 chat、Figma 和工程实现，不代替长期产品约定。

## 先看结论

这是同一个 GetInformation 项目，不是分别开发一个 Figma demo 和另一个 WebUI。
Figma 中的 baseline、design、prototype 分别用于保留起点、确定视觉结构、验证操作，
这里的 React 工作台负责把它们接到真实资料和持久化状态上。

首版 Dogfood 已能本地读资料、收藏、继续阅读和手动获取；本轮补上证据检查、
完整目标档案和版本绑定的高亮/笔记。它仍不是自动研究系统：新增资料不会自动生成分析，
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

- 导航只放已实现功能：资料、收藏、来源、任务。没有工作的图谱、设置、导出按钮不装成可用。
- 搜索、未读和收藏是 Dogfood 新增操作；相较原型，时间线上方占用更多高度。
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

## 设计与工程怎么配合

1. 设计 chat + Figma 讨论并验证布局、组件和交互；为确定的修改附具体节点链接。
2. 影响行为或数据的决定更新同一份 [V0.2 约定](ui-backend-contract-v0.2.md)；纯视觉变化更新节点和本表，不反复创建相互竞争的规格。
3. Work 读取节点、截图和现有代码，在原有数据/API 上实现；若为可用性暂时偏离设计，列明原因与差异。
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

下一轮再讨论中英切换、反馈、关系图与自动研究；本轮继续把真实使用中发现的阅读问题记回此表。
