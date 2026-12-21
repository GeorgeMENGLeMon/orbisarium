# Orbisarium WebUI Engineering Rules（`app/webui/`）

本文件补充根目录 [AGENTS.md](../../AGENTS.md) 与 [app/AGENTS.md](../AGENTS.md) 在前端工程中的具体约束。

## 1. 视觉体系与双语/无障碍边界

- 沿用现有 Reading Stream CSS 变量体系（`--rs-*`）与深/浅色主题兼容，避免硬编码单主题颜色。
- **既有测试锁定的英文无障碍标签与键盘顺序不可破坏**：
  - `StreamLibrary.test.tsx` 依赖以下精确无障碍名称与焦点顺序：打开 Library 时焦点在 `Close Library`，`Shift+Tab` 必须落到 `Add`；进入 `Add profile` 后按 `Tab` 必须落到第一个候选人按钮；区域标题保留 `Channels`、`Indexed activity`、`Relationship graph`、`Evidence for ...`、`User-linked`、`Unlink ...`；
  - `StreamLibrary.test.tsx` 显式断言 Library 内**不得出现**含 `follow` 或 `subscribe` 字样的按钮文案；
  - `EntityGraphCanvas.test.tsx` 依赖 `Entity graph`、`Graph details`、`Include exploratory links`、`Full graph` 等无障碍标签。
- **新增研究工作台文案**：Observatory 建档草案、观察简报与 Living Library 深研档案新增模块可使用清晰中文文案，同时保持明确语义角色与 `data-testid`；原文引文、外部来源标题与用户笔记一律保留原语言。

## 2. 模块解耦与单测兼容

- 既有前端单测多通过 `vi.mock("./client", ...)` 局部 Mock 基础 API；新增 Observatory 扩展接口请放在 [observatoryClient.ts](src/features/reading-stream/observatoryClient.ts)，不要破坏既有 `./client` Mock 契约。
- 不在浏览器端静默触发网络抓取、后台轮询或跳过人工审阅直接提交建档草案。
- 合成测试夹具须清晰标注，不把测试样例或历史截屏引用数伪装为实时数据。

## 3. 修改前端后的必跑交付链

每次修改 `src/features/reading-stream/` 后，提交前必须依次完成：

```bash
npm --prefix app/webui run typecheck
npm --prefix app/webui test
npm --prefix app/webui run build:reading-stream
```

`build:reading-stream` 会把 `reading-stream.html` 重编至 `app/src/getinfo/workbench/demo_webui/` 并清理旧哈希产物，确保 `./orbi-run` 无需 Node 即可加载最新界面。
