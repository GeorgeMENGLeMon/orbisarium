# `app/docs/archive/` 历史文档归档

> **状态声明**：本目录下全部文件均为 **历史记录 / 非现行规范（HISTORICAL / NON-NORMATIVE）**。
> 当前开发规范、架构与进度请以根 [AGENTS.md](../../../AGENTS.md)、[HANDOFF.md](../../../HANDOFF.md)、[开发速查指南](../../../docs/DEVELOPMENT.md) 和 [app/docs/README.md](../README.md) 为准。
> **不要**把本目录内容默认注入 Agent 上下文，也**不要**根据历史计划中的“下一步”自动启动任务或部署云资源。

## 归档分区

| 子目录 | 原位置 | 内容与归档原因 |
| --- | --- | --- |
| [cloud-vps-ops/](cloud-vps-ops/) | `app/docs/operations/`（28 份） | 2026-06 至 2026-09 的 Azure Student、VPS、PostgreSQL 主库、VSCode 数据库连线及旧版实验运行时运维记录；当前默认产品为本地只读工作库投影 + 旁路 overlay，不再依赖云主机或外部数据库。 |
| [figma-make-prompts/](figma-make-prompts/) | `app/docs/context/prompts/` & `app/docs/prompts/`（5 份） | 早期 Figma Make 原型迭代提示词与旧版采集器里程碑提示词；Make 原型已退役，现行 UI 位于 `app/webui/`。 |
| [superpowers-2026/](superpowers-2026/) | `app/docs/superpowers/`（14 份） | 2026-07 至 2026-10 的历史实现计划与设计草案（Plans / Specs），已完成或已被当前 Reading Stream + Observatory 架构取代。 |
| [goals-2026/](goals-2026/) | `app/docs/goals/`（3 份） | 早期 Goal Loop 探索文档，已被当前 Observatory + Living Library 验收夹具替代。 |
| [ui-previews/](ui-previews/) · [ui-previews-v2/](ui-previews-v2/) | `app/docs/ui-previews*` | 早期多模型静态 HTML 界面对比原型；对应截图脚本 `app/scripts/capture_ui_previews*.mjs` 已同步更新路径。 |
