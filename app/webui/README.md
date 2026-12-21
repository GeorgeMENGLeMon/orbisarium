# Orbisarium WebUI（`app/webui/`）

React 19 + TypeScript + Vite 8 + Vitest 5（`jsdom`）前端工程。开发规范见 [AGENTS.md](AGENTS.md)，全栈架构见 [docs/DEVELOPMENT.md](../../docs/DEVELOPMENT.md)。

## 两个构建入口

| 入口文件 | 产出目录 | 用途与构建命令 |
| --- | --- | --- |
| `reading-stream.html` | `../src/getinfo/workbench/demo_webui/` | **当前主界面**：Reading Stream 阅读台、Living Library 深研档案、Observatory 建档草案与观察简报、可拖拽实体图谱及分屏 Ion。执行 `npm run build:reading-stream`（`./orbi-run` 直接托管该静态包，运行期不依赖 Node）。 |
| `index.html` | `dist/` | 早期三栏统一 Workbench 界面，用于 `getinfo.core serve --collection` 模式。执行 `npm run build`。 |

## 常用开发命令

在仓库根目录或 `app/webui/` 下执行：

```bash
# 安装依赖（Node 22+）
npm --prefix app/webui ci

# 类型检查与全部 Vitest 单测
npm --prefix app/webui run typecheck
npm --prefix app/webui test

# 修改 Reading Stream / Library / Observatory 后重编预编译静态包
npm --prefix app/webui run build:reading-stream

# 本地 Vite 热更新开发（配合后端 ./orbi-run --no-browser --port 8173）
WORKBENCH_API_URL=http://127.0.0.1:8173 npm --prefix app/webui run dev
```

## 核心目录结构（`src/features/reading-stream/`）

| 文件 | 职责 |
| --- | --- |
| [ReadingStream.tsx](src/features/reading-stream/ReadingStream.tsx) | 阅读流主壳层、筛选与隐私徽章（「仅本地」）、导航栏（含 Library / 图谱 / Observatory 观察简报入口）与 URL 路由参数（`?view=observatory`）。 |
| [StreamLibrary.tsx](src/features/reading-stream/StreamLibrary.tsx) | Library 实体列表、别名/Scholar ID 检索、`档案列表 / 关系图谱 / 观察简报` 三视图切换、`Add profile` 候选与 `+ Observatory 建档` 入口。 |
| [StreamLibraryProfile.tsx](src/features/reading-stream/StreamLibraryProfile.tsx) | Living Library Dossier：同名消歧与互跳、来源+核查日机构记录、研究主线、可勾选并持久化至 overlay 的推荐阅读顺序、历史 Scholar 截面、渠道三态芯片与跨对象关系。 |
| [ObservatoryDraftPanel.tsx](src/features/reading-stream/ObservatoryDraftPanel.tsx) | 离线确定性建档草案（`modelUsed=false`）、同名/已有档案提示、默认未勾选的候选渠道审阅与人工确认硬门槛。 |
| [ObservatoryBriefView.tsx](src/features/reading-stream/ObservatoryBriefView.tsx) | Observatory 观察简报视图（首期挂载 `issue-01-2026-11-23.md`：E1–E6 事件去重、三日期拆分、四类主张证据标签、`not_executed` 5-PR 对照框与覆盖盲区）。 |
| [EntityGraphCanvas.tsx](src/features/reading-stream/EntityGraphCanvas.tsx) · [EntityGraphViewport.tsx](src/features/reading-stream/EntityGraphViewport.tsx) | 一跳/全图实体画布，区分 `supported` 与 `inference` 边样式，展示关系类型、原文出处、核查日与节点渠道三态。 |
| [client.ts](src/features/reading-stream/client.ts) · [observatoryClient.ts](src/features/reading-stream/observatoryClient.ts) | 分别封装基础 Reading Stream API 与 Observatory 扩展 API（拆分文件以兼容既有单测对 `./client` 的局部 Mock）。 |

## 测试与无障碍契约注意事项

- 修改 `src/features/reading-stream/` 后务必同时跑通 `StreamLibrary.test.tsx`、`ReadingStream.test.tsx`、`EntityGraphCanvas.test.tsx` 与 `ObservatoryLibrary.test.tsx`。
- `StreamLibrary.test.tsx` 锁定了部分英文无障碍标签与键盘焦点顺序（如 `Close Library`、`Add`、`Channels`、`Indexed activity`、`Relationship graph`，且 Library 按钮文案禁用 `follow` / `subscribe`），重构时请保留兼容。
- 视觉与主题色值统一复用现有 `--rs-*` CSS 变量，避免硬编码浅/深色背景导致主题断层。
