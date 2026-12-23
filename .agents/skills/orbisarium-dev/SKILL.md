---
name: orbisarium-dev
description: Locate Orbisarium’s active implementation, reusable local references and offline checks when choosing WebUI components or motion, designing retrieval or research selection, or connecting agents to tools. Use for development preparation and architecture review in this repository.
---

# Orbisarium 开发导航

按当前分支读取根规则、HANDOFF.md 和目标子目录的 AGENTS.md。先确认用户入口，再沿调用方找实现和测试。路径均以仓库根目录为准。用户本机资料只作按需参考，Cloud 使用仓库中脱敏的样本。不同分支的功能分别核对。

| 任务 | 选读 |
| --- | --- |
| 准备人物、组织或方向的档案与一手来源 | [建档 Skill](../orbisarium-profile/SKILL.md) · [设计交接](../../../Reference/Profiles/UI-Study.md) |
| 定位本机 Skills、设计与知识库，检查 React 构建、交互或动效 | [开发与界面](references/development.md) |
| 区分查找、选读、选调查动作与提醒，挑选算法与评测样本 | [挑选与评测](references/selection.md) |
| 选择开发 Agent、工作台运行时、SDK、工具与权限路径 | [Agent 与 Tools](references/agents.md) |

从仓库根运行 `python3 .agents/skills/orbisarium-dev/scripts/check.py` 查看本地依赖、工具声明及公开样本缺项。加 `--test` 运行选定离线用例，需已准备好两个独立环境和前端依赖。检查器不安装软件或加载真实工作库。用例与环境见[开发与界面](references/development.md)。

交付时说明复用了哪条路径、还缺哪一段、用什么用户行为验证。区分源码存在、模拟通过、真实调用通过和用户接受。
