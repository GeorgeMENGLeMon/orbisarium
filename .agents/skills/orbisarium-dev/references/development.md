# 开发入口与可选依赖

盘点基线为本地 `6ea57a0`。资源均按目标环境核实。后续从当前分支重新核实。参考目录沿用各自的 AGENTS.md，仅按本次任务范围阅读。

## 规则和技能

| 入口 | 用途 |
| --- | --- |
| `HANDOFF.md`、`Orbisarium.md`、`app/docs/context/getinformation-chat-handoff.md` | 分支接力、产品意图、带日期的工程底稿。生成的 current-progress.md 和旧路径需要与调用方对照。旧报告指令提及的 getinfo-analysis-first-writer 在本地分支未找到，仅在恢复旧报告任务时再处理。 |

**按任务选择 Skill**

- Web 平台能力用 `modern-web-guidance`。已试过检索 “animate list items” 并取回 group-element-transitions、dynamic-sort。适合浏览器兼容、动态排序、焦点与减少动效。[上游](https://github.com/GoogleChrome/modern-web-guidance) 可查原始指南。[Vite](https://vite.dev/guide/) 负责编译与开发服务，[React](https://react.dev/reference/react) 的组件行为另查对应文档。
- 设计探索可选 `frontend-design` 或 `impeccable`，交互审查可用 `web-design-guidelines`、`animate`、`product-design:audit`，还原获批稿用 `figma-implement-design`，浏览器回归用 `playwright` 或 `playwright-interactive`。需要画机制图时遵守项目绘图规则。
- 文档与知识用 `obsidian-markdown`、`obsidian-bases`、`json-canvas`、`defuddle`、`pdf`，算法实验可用 `jupyter-notebook`。开发 Agent 可查 `openai-docs` 和 `openai-developers:agents`。定位故障可选 `superpowers:systematic-debugging`。
- 可补充 [Vercel React Best Practices](https://skills.sh/vercel-labs/agent-skills/vercel-react-best-practices)。目录显示约 100 万安装，[上游](https://github.com/vercel-labs/agent-skills) 本轮约 3.6 万星。优先参考渲染、资源加载和包体规则，跳过与当前 Vite 客户端无关的服务端规则。本轮未安装。若需要项目级安装，先审版本及脚本，再从仓库根用 `npx skills add https://github.com/vercel-labs/agent-skills --skill vercel-react-best-practices` 选择项目范围。

候选技术库见 [技术登记](../../../../Reference/Technology.md)。

## 前端选型

当前 `app/webui/package.json` 声明的依赖版本请以目标分支为准，原基线为 React 19.3.0、Vite 8.3.1。已有 Lucide、Markdown 与清洗链、Testing Library、Vitest、Playwright。先看 `app/webui/src/features/reading-stream/` 与 `features/reader/`。下列第三方库仅作候选。

| 需要解决的行为 | 可复用入口 | 引入条件和验收 |
| --- | --- | --- |
| 人物搜索、键盘选项、同名消歧 | StreamLibrary.tsx、[React Aria ComboBox](https://react-aria.adobe.com/ComboBox) | 优先试一个无样式组合框，测中文输入法、方向键、Esc 返回及读屏。主要需求是弹层与焦点管理时比较 [Radix](https://www.radix-ui.com/primitives/docs/overview/introduction)。只选一套。 |
| 新材料出现、旧行移位 | ArrivalList.tsx、ArrivalList.css、ArrivalList.test.tsx | 已有滚动锚点、焦点转移、减少动效。原生 CSS 或局部 View Transition 先做小样。需要跨组件共享布局时再试 [Motion](https://motion.dev/docs/react-accessibility)。减少动效、快速切换、阅读中刷新都要验。 |
| 长列表 | ReadingStream.tsx、StreamLibrary.tsx | 先量 1k、10k 混合高度行的交互延迟和内存。渲染确为瓶颈时试 [TanStack Virtual](https://tanstack.com/virtual/latest/docs/introduction)，复验回跳定位、键盘焦点和屏内锚点。避免对虚拟化列表做全量转场。 |
| 一跳图与关系导航 | EntityGraphCanvas.tsx、entityGraphLayout.ts、EntityGraphViewport.tsx | 现有布局先测节点遮挡、缩放、空图和证据跳转。需要更大交互网络再比较 [Cytoscape.js](https://js.cytoscape.org/)。 |

## 可复现的离线检查

在 Mac 仓库根运行。首次准备时仅为缺失的环境执行对应两行，使用已有 Python 3.12 与 uv。保留启动器管理的 app/.venv。前端依赖按 app/webui/package-lock.json 维护。

```sh
uv venv --python app/.venv/bin/python app/output/workbench-dev-venv
uv pip install --python app/output/workbench-dev-venv/bin/python --only-binary :all: -r app/pyproject.toml --extra dev
uv venv --python app/.venv/bin/python app/output/research-agent-sdk-venv
uv pip install --python app/output/research-agent-sdk-venv/bin/python --only-binary :all: -r app/requirements-research-agent-spike.txt
python3 .agents/skills/orbisarium-dev/scripts/check.py --test
npm --prefix app/webui run typecheck
```

工作台测试使用独立 dev 环境。测试需 pytest。SDK 已装版本的元数据要求 Starlette ≥1.3.1，工作台 dev 环境的 FastAPI 要求 Starlette ≥0.40 且 <0.47。保持两个独立进程。检查器覆盖部分回归，真实浏览器、预编译阅读入口、发布构建与付费协议另验。
