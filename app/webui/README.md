# Workbench Dogfood: Stream & Library

先使用，再结合真实代码学习。现在默认读取本地数据库，不再显示教学示例。
本轮由 Codex 完成工程实现；没有把这些代码算作你的练习成果。

## 启动与使用

**公开原文阅读 Demo（2026-12-05）**：独立入口 [本地阅读台](http://127.0.0.1:5251/)，不替换默认 WebUI。首次在仓库根目录用已装 Workbench 依赖的 Python 和 Pandoc 运行 `python3 scripts/prepare_stream_demo.py`；`--verify` 用保存的原件离线核验，`--logos` 单独准备来源标志。安装 WebUI 依赖后，运行 `python3 scripts/serve_reading_stream.py --build`；再次开启不需要 `--build`。资料位于 `~/Library/Application Support/Orbisarium/Demos/reading-stream-v1`，静态页面位于 `~/Library/Application Support/Orbisarium/DemoBuilds/reading-stream-v1/webui`，两者均与日常工作库及预测 Demo 分离。

在[本机隔离评阅版](http://127.0.0.1:5254/)中，点来源圆标串一次，待展开的条目全部进入时间线，不切走正文，也不把这些条目标为已读。打开 OpenAI 或 Azure 原文，用书本／页面图标切换同一版本的专注阅读与官网静态排版。整篇收藏与段落书签各自保存；从列表打开研究同事可以找文，从正文打开才能共读当前版本、保存草稿。此预览不调用模型。原始 HTML 与清洗后的阅读版本由 Workbench 存储；编辑的 [Report 与 Idea](../config/demos/reading-stream-editorial.json) 只引用明确的版本和原句。上游更新后需重新核对引用；演示不向正式 Library 写入事实、订阅或人物身份。

**为什么把入口放在底部？** [ChatGPT 手机新版](https://help.openai.com/en/articles/20001723-using-the-new-experience-in-the-chatgpt-mobile-app)用 Home / More 和可固定的快捷入口减少寻找常用功能的步骤；[Apple 的标签栏指南](https://developer.apple.com/design/human-interface-guidelines/tab-bars)区分了切换视图和对内容执行操作。本 Demo 借鉴的是可达性：大纲、研究同事和关系图从固定位置打开，整篇收藏也留在条目旁。左右手设置改变控件位置，不改变正文顺序。顶部同事入口与底部快捷操作共用同一个工作窗；输入、取消和候选选择的设计依据见[共读与文章找回](../docs/architecture/integrated-reading-v0.1.md#article-recall-in-the-isolated-reader)。

**统一阅读候选（供评阅）**：从同一个 `webui/` 构建进入，不启动旧 Make 或独立 Graph。先运行 `npm --prefix webui ci` 和 `npm --prefix webui run build`。需要手写研究笺时，运行 `python3 scripts/local_workpad.py --root /path/to/existing/isolated-workspace`；目录必须已有 Workbench 数据库与正文对象，不初始化或自动导入样例。启动器打印实际回环地址；Ctrl+C 停止。普通 Workbench 用 `?workspace=unified` 试同一视图，不因 URL 参数获得笔记写入权。

Stream 的书本按钮打开「继续我的研究」；窄屏从 Reader 工具栏也能进入。保存的文章、停读位置和有版本的私人草稿分开列出。点击行读原文，Graph 与证据只在需要时展开；“查看本地更新”只重读已入库列表，不抓取外网。语言按钮切换主要阅读控件，不翻译原文，也不改变正式 Library 的语言。此候选尚未替换日常安装。详见[评阅和旧入口退役范围](../docs/architecture/integrated-reading-v0.1.md#unified-review)。

在仓库根目录安装一次依赖，然后启动：

```bash
python3 -m pip install -e '.[dev]'
npm --prefix webui ci
python3 scripts/workbench.py start
```

启动命令会构建页面并返回网址。仅监听 `127.0.0.1`，默认端口 5173，
被占用时选择空闲端口，不结束其他程序。启动后可以关闭启动终端。
当前本机实例使用 **http://127.0.0.1:5175**；以启动命令实际返回的网址为准。

- `Stream` 列表选择事件；标题行的搜索图标展开搜索，不增加一行。Focus 保留多选和溢出提示；下方 `All / Unread / Saved` 只筛选列表，不替换当前正文。
- `Library` 按 People、Labs & Teams、Concepts、Works 浏览目录；All 下还能筛选 Seminar、Community 等准确类型。人物/团队的研究方向可继续进入同方向的对象和推荐作品。
- 档案和作品之间返回保留上下文；有匹配正文时可 `Read local article`，否则明确标为 `External original`。目录推荐不等于作者作品，目录精核也不等于自动采集验证。
- 顶部书签收藏文章；全部、未读、收藏视图使用同一份资料，不复制记录。
- `+` 添加公开 HTML 文章；任务完成后点击「阅读文章」。PDF、X 受限内容、音视频暂不抓取。
- 来源按钮查看 OpenAI Research、Anthropic Research、Google DeepMind Blog；手动刷新每源最多 10 个候选，串行处理。
- 任务按钮查看新增、更新、重复、失败和重试。打开页面本身不会抓取新闻。
- 桌面 Context 默认显示出处与目标；「查看证据」切换到同一位置的证据检查，缺少同版引用时明确显示缺口。
- 点击人物/Lab 打开完整本地档案；返回原文章会恢复阅读位置。Shift-click 人物直接切换 Focus 成员。窄屏按需打开上下文/证据。
- 在原文的单个段落或标题内选中文字，使用轻量工具条高亮、添加笔记或复制。刷新后恢复；原文变更时旧批注待核对，不自动错位迁移。跨段选区会提示不支持。
- 关闭或刷新后恢复选择与阅读位置；正文版本改变时重置位置，保留收藏。

界面与无障碍名称使用英语；原文、已有笔记和目录说明保持原语言。历史资料标明 `Archive`；没有可靠发布时间时显示 `Captured`，新内容明确 `Not analyzed`。
现存旧分析只有与正文的版本 ID 和哈希同时一致才能显示，不把旧日报的主题判断冒充当前原文分析。

## 数据与停止

默认本地目录：`~/.local/share/getinformation/workbench/`。
数据库在 `data/runtime.sqlite`，正文对象在 `data/source-objects/`；这些不进入 Git，
也不作为静态文件暴露。`server.json` 记录本轮服务 PID 和网址，`server.log` 记录运行日志。

需要前台运行、方便随时停止时，在已构建后使用：

```bash
python3 scripts/workbench.py serve --port 5175
```

前台服务用 `Ctrl+C` 停止。后台实例停止前，先根据 `server.json` 核对该 PID
仍是本项目的 `scripts/workbench.py serve`，再结束它；不要结束占用其他端口的程序。
同一运行目录受锁保护，不允许两个后台实例同时处理任务。服务重启时，未完成任务
标成「已中断」，不会偷偷重新获取；可从任务面板手动重试。

显式导入恢复备份（备份只读，最多 100 条合格公开记录）：

```bash
python3 scripts/workbench.py import-archive \
  --database /absolute/path/to/runtime.sqlite \
  --archive-root /absolute/path/to/restored/getinformation
```

只复制核对过哈希的正文及必要公开身份，不复制凭据或私有信息流。
成功、缺失、跳过、重复清单在运行目录的 `archive-import-receipt.json`。
重新导入同一批不会追加下一批记录。没有本地备份的新安装可以直接添加公开链接。

## 检查与边界

首次接入本地名册（只导入目录，不获取新闻）：

```bash
python3 scripts/workbench.py import-library
```

导入前 SQLite 快照与新增、复用、冲突、缺失渠道清单保存在本地运行目录
`library-imports/<run-id>/`。同一目录重复导入不会重复建立身份；有冲突时保留原身份。
输入来自 `config/people-registry.yaml`、P0 Lab 种子和
`docs/research/source-atlas/catalog.jsonl`，并非新一轮身份/网页核验。
目录只读关联不新增自动追踪任务，不写来源运行配置。

```bash
python3 -m pytest -q tests/test_workbench_dogfood.py tests/test_workbench_reading_loop.py tests/test_workbench_library.py
npm --prefix webui run check
npm --prefix webui run test:browser
```

对已启动且已导入目录的真实本地实例，可在 `webui/` 执行
`node scripts/verify-local-library.mjs`。默认检查 5175；可用 `WORKBENCH_URL`
指定其他本机端口。只访问本地页面，输出三种宽度截图和检查回执到
`output/workbench-library-qa/`；不会点击获取操作。

浏览器测试使用独立的临时 SQLite 和受控文章响应，验证完整 API/界面流程；
它不是外网成功证据。现场获取回执另存于
`artifacts/runs/2026-09-27/workbench-dogfood-v01/`。
本轮 Anthropic 文章获取成功；OpenAI 与 DeepMind 存在连接超时，不能声称三源现场全通过。

不启动云服务、定时器、模型、实验或全量 Target Radar；批注仅覆盖本地原文的单块选区，尚无知识图谱、自动分析或逐段翻译。
当前界面已按 Figma 修正桌面尺寸、Focus 浮层、Context 和字体，仍不是全部原型的功能复制。
字体随应用本地打包，中文使用系统回退。设计节点、差异及两个 chat 的协作入口见
[Figma 与 Workbench 实现对照](../docs/architecture/figma-workbench-alignment.md)。

## 按真实代码学习

| 顺序 | 入口 | 先理解什么 |
|---|---|---|
| 1. 组件与数据 | [TimelineItem](src/features/timeline/TimelineItem.tsx) | props 描述一条信息，回调把选择交回父组件 |
| 2. 状态 | [App](src/app/App.tsx) | 选择、筛选、读状态和异步请求如何协作 |
| 3. API | [前端客户端](src/api/workbench.ts)、[本地接口](../src/getinfo/workbench/app.py) | 请求、错误、同源会话与命令入口 |
| 4. 存储 | [store](../src/getinfo/workbench/store.py) | ID、版本、去重、收藏与阅读位置 |
| 5. 获取 | [ingest](../src/getinfo/workbench/ingest.py)、[network](../src/getinfo/workbench/network.py)、[jobs](../src/getinfo/workbench/jobs.py) | 安全边界、正文提取和可恢复任务 |
| 6. 阅读闭环 | [EvidencePanel](src/features/reader/EvidencePanel.tsx)、[TargetProfile](src/features/targets/TargetProfile.tsx)、[AnnotatedSource](src/features/reader/AnnotatedSource.tsx) | 证据边界、档案返回与版本绑定批注 |
| 7. Library | [LibraryWorkspace](src/features/library/LibraryWorkspace.tsx)、[目录接入](../src/getinfo/workbench/library.py) | 身份去重、只读方向/作品投影、探索路径与返回状态 |

整体实现和验收范围见 [Dogfood 说明](../docs/architecture/workbench-dogfood-v0.1.md)。
先实际阅读几篇，再记录「哪个操作打断了阅读」「哪篇正文缺失或时间不对」。这些问题优先修复。

<details>
<summary>历史：Session 01 教学方案（已被实现优先协作替代）</summary>

以下是切换到 Dogfood 之前的教学记录。其中“尚未实现”“留给你写”及旧测试计数不再描述当前状态。

## Workbench Session 01

**从这里开始。当前交付是教学环境，不是已完成的三栏工作台。**

你负责核心代码；我负责环境、样例、解释、测试与代码审查。现在页面单列排列是有意保留的起点，不是 Figma 的最终效果。事件按钮和阅读切换尚未实现。

## 现在只做这一小步

1. 打开 [App.tsx](src/app/App.tsx)，找到 `<h1>Research Stream</h1>`。
2. 将标题文字换成你喜欢的中文，例如“研究动态”；先不修改 `aria-label`。
3. 看浏览器是否自动更新，然后读下面的“页面怎样出现”。完成这一小步后，再开始排三栏。

如果页面没有运行，在这个目录的终端执行：

```bash
npm ci
npm run dev
```

依赖已安装时不用重复 `npm ci`。打开终端显示的本地网址；默认 5173 被占用时 Vite 会选择空闲端口，不要关闭其他项目。用 `Ctrl+C` 停止你在终端启动的服务。这里不需要 API Key 或数据库。

## 页面怎样出现

```text
index.html 的 #root
  → main.tsx 把 React 挂到 #root
  → App.tsx 返回页面结构
  → tokens.css / global.css 提供基础样式
  → workbench.css 由你写三栏布局
```

`App` 是一个 **component**：用函数描述一块界面。函数返回的类 HTML 写法叫 JSX。`className` 会对应 HTML 的 `class`，让 CSS 找到元素；JSX 中 `{...}` 用于放入 JavaScript 表达式。例如当前页面的条数来自 `events.length`。

TypeScript 帮我们在运行前检查数据形状。先看 [types.ts](src/data/types.ts)：`WorkbenchEvent` 像一个规定了字段的结构体；`string | null` 表示有文本，也允许确实缺失。类型本身不会请求数据，更不代表已验证来源。

## 你会修改哪些文件

| 文件 | 分工与作用 |
|---|---|
| [workbench.css](src/styles/workbench.css) | 你：三栏排版、窄屏退化 |
| [TimelineItem.tsx](src/features/timeline/TimelineItem.tsx) | 你：单条事件的显示和点击 |
| [App.tsx](src/app/App.tsx) | 你：组织事件列表、选中状态、阅读内容；我已提供语义容器 |
| [exampleEvents.ts](src/data/exampleEvents.ts) | 我：三个虚构样例；学会之后你加第四条 |
| [tokens.css](src/styles/tokens.css) | 我：Figma 参数；后续一起调整 |
| 配置、环境测试、练习测试 | 我：维护工程和验收，不替你解练习 |

## 第一课：让三个区域并排

目标：`nav-rail`、`timeline`、`reader` 从上下排列变为三栏。

在 `workbench.css` 中为父容器 `.workbench` 选择 CSS Grid。列宽参考 **64px / 340px / 剩余空间**，前两列的值已放进 CSS 变量。第三列要能够收缩：查阅 `minmax(0, 1fr)`；同时观察子区域已有的 `min-width: 0`。

先理解这两个概念：Grid 是父元素的排版规则；Flex 更适合一行按钮或标题和图标。这里先不引入 Tailwind，不需要学第二套样式语法。

窄窗口不能继续挤三个固定列。给小于 900px 的窗口一个单列退化；以后有真实导航时再设计移动端切换。修改 `nav-rail` 的间距和文字处理，让 64px 的窄栏不会把长单词挤出边界。当前顶部品牌栏只是启动骨架，可在你的布局练习中移入导航栏。

完成条件：1440px 下三个区域并排；390px 下不横向溢出。此时没有事件按钮是正常的。

## 第二课：一个事件组件

先读 `TimelineItemProps`。**props 是父组件传入的参数**：

- `item`：这条事件的内容。
- `selected`：它是否处于选中状态。
- `onSelect`：选择事件时要调用的函数；它接收事件 ID。

你来替换 `return null`。用原生 `<button type="button">` 作为事件操作，展示标题、目标名称和来源标签。可访问名称使用事件标题，`aria-pressed` 对应 `selected`；点击时把 `item.id` 交给 `onSelect`。原生按钮已支持 Enter / Space，无需自己监听这些按键。

然后在 `App.tsx` 中用数组 `map` 渲染三条事件，并使用稳定的事件 ID 作为 `key`。第一遍可以让 `onSelect` 暂时打印 ID，在浏览器 Console 中理解事件传递；下一课再接入真实状态。

组件的目标名称暂时仅是文字，不要加无效的档案链接。不要为了显示例子而给虚构来源补网址或发布日期。

```bash
npm run test:lesson -- -t 'Lesson 2'
```

这个命令检查组件的显示、选中说明、点击和键盘行为。初始文件还没有按钮，所以目前失败是准确的学习状态。

## 第三课：点击后更新 Reader

**state 是组件需要记住、变化后会影响界面的值。** 这里只需要记住 `selectedEventId`。默认取第一条事件的 ID；空数组用 `null`。

在 `App` 中引入 `useState`。根据这个 ID 从 `events` 查出当前事件，派生出 Reader 内容，而不是再保存一份重复的 `selectedEvent` state。将改变 ID 的函数传给各个 `TimelineItem`。

Reader 仍放在已有的 `<main aria-label="Reader">` 中：有选中事件时呈现标题及每个 block 的标题、正文；没有时保留“尚未选择事件”。不要随着事件变化给整个 Workbench 或 Reader 添加不同的 `key`，否则会重建区域并丢失阅读上下文。

```bash
npm run test:lesson
```

完成条件：三条事件都能往返切换，只有一个处于选中状态；键盘也可操作；空数组不会崩溃；页面外壳和原始数据不变。当前实现尚未满足这些条件。

## 检查命令怎么理解

| 命令 | 检查什么 | 初始交付状态 |
|---|---|---|
| `npm run typecheck` | TypeScript 是否有类型错误 | 通过 |
| `npm test` | 数据真实性边界和启动骨架 | 5 项通过 |
| `npm run build` | 是否能生成浏览器可用文件 | 通过 |
| `npm run check` | 上面三个环境检查 | 通过，不等于产品验收 |
| `npm run test:lesson` | 你要实现的组件及事件切换 | 4 项失败、1 项通过，练习待完成 |
| `npm run test:browser` | Chrome 中桌面/窄屏启动、无外部请求和无横向溢出 | 2 项通过，只验证当前骨架 |

浏览器检查使用已安装的 Google Chrome，启动临时独立会话，不读取你日常浏览器登录态，也不自动下载浏览器。测试端口是 4178；如占用会报错，不会接管另一进程。截图在被 Git 忽略的 `test-results/` 中。

练习测试不会被默认环境测试执行，但它们没有被跳过或伪装成成功。不要删掉断言来让练习通过。你完成各课后，我们再做真实三栏截图、正文遮挡、布局稳定性与焦点检查，并更新这个表。

## Figma 交接与设计范围

- 基准：[Workbench / All，20:39](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/01--GetInformation-UI?node-id=20-39)。2026-09-27 已读取结构化设计和截图。
- 参考画布为 1440 × 1024；导航 64、时间线 340、Reader 外边距 32、Context 220、区域间距 24。Context 留待后续；本轮不画一个无法工作的证据栏。
- 原型字体包括 Geist / Geist Mono / Inter。当前使用本机可用字体回退，不下载字体；颜色集中在 tokens.css，尚未宣称像素级还原。
- 原型中的新闻、发布时间、实验数字与 `Verified` 不作为事实素材。当前全部是虚构题材，`sourceUrl`、`publishedAt` 明确为空。
- 不加入 Focus、导出、批注和档案等无效按钮。未来接入后端时重新核对数据约定，不把教学类型直接提升为生产接口。

## 进度与下一步

- [x] 同步 GitHub 四个设计文档提交，保留现有后端和采集工具。
- [x] 独立前端依赖、锁文件、基础样式、示例数据、测试和练习说明。
- [ ] 你亲手运行和修改第一个标题。
- [ ] 你完成三栏、TimelineItem 和 selectedEventId；一起审查代码。
- [ ] 练习验收全部通过，桌面/窄屏检查真实事件切换。
- [ ] 你能解释 component / props / state，并添加第四条示例。

之后再按 Focus Lens → 一条真实事件 → Evidence / Target Profile → 持久化 Highlight / Note 推进。完整目标见[端到端流程计划](../docs/architecture/webui-first-vertical-slice-v0.1.md)和 [UI/后端约定](../docs/architecture/ui-backend-contract-v0.2.md)。本轮没有启动采集、恢复定时任务、访问 VPS 或调用模型。

### 按需阅读

每次只看当前课需要的部分，不需要先学完所有框架：

- [Vite 入门](https://vite.dev/guide/)：开发服务器与构建做什么。
- [React：你的第一个组件](https://react.dev/learn/your-first-component)：函数如何描述界面。
- [React + TypeScript](https://react.dev/learn/typescript)：props 的类型。
- [React：组件的记忆](https://react.dev/learn/state-a-components-memory)：state 和重新渲染。
- [MDN：CSS Grid 基础](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_grid_layout/Basic_concepts_of_grid_layout)：第一课的布局。
- [Vitest 入门](https://vitest.dev/guide/)：测试如何运行。

核查日期：2026-09-27。Vite / React TypeScript / Vitest 文档已核读；其余为相关官方学习入口，不代表你已经阅读。

</details>
