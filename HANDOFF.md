# Orbisarium 跨设备接力状态（HANDOFF）

> 本文件随每次重要里程碑滚动更新，供本机工作台与云端 Agent 随时无损接手。
> 最后更新：**2026-12-07**（课程交付完成，主仓全面回归 Orbisarium 产品研发）。

## 1. 当前阶段与里程碑

- **已完成（冻结归档）**：华中科技大学《软件工程》（2026）课程项目交付已全部完成。
  - GitHub 冻结交课标签：**`swe-2026-submission`**（基于终版 `5e4b3be`，公开报告封面学号已脱敏）；
  - Gitee 课程归档仓（`hust-software-engineering-2026`）：已同步冻结于 **`be0991c`**（0 密钥、封面脱敏，评阅期保持不动）；
  - 本机未脱敏完整个人原档：保存于 `~/Resources/hust-software-engineering/final-submission-2026/`。
- **当前主线（回归产品本身）**：`main` 已移除课程专属目录（`swe-report/`、`demo/`、`submission/`、`MANIFEST.json`），聚焦 `app/` 主工程与 `Orbisarium.md` 的真实个人研究闭环演进。

## 2. 当前产品工程基线（`app/`）

- **前端（`app/webui/`）**：React 19 + TypeScript + Vite，统一阅读工作台与预编译便携阅读流（`app/src/getinfo/workbench/demo_webui/reading-stream.html`），包含多标签原文阅读、UTF-16 版本绑定批注、分屏 Ion（多模型/离线双模式）、一跳可拖动局部实体关系图（`EntityGraphCanvas`）与设置页（换版 V1→V2 演示、五维价值分层与预算状态）。
- **后端（`app/src/getinfo/`）**：FastAPI + SQLite 三轴存储模型、同源会话鉴权中间件、UTF-16 锚点校验、双文幂等摘录（`modelUsed=false`）、Kernel 五维评分（`kernel_scoring.py`）、受控工具白名单与失败关闭单行预算账本（`agent_tools.py` / `reading_agent_budget.py`）、可选可插拔 `OpenAIAgentsApiRuntime`。
- **一键自检入口**：`./orbi-run --check`（零密钥离线可运行；本机配置 `app/.env.local` 后自动启用可选 OpenAI Agents API）。

## 3. 下一阶段产品研发重点（候选项）

1. **真实个人资料库与持续采集闭环**：从公开演示样本进一步过渡到日常个人关注源（RSS / 官网公告 / arXiv / GitHub）的稳定抓取、去重、换版追踪与增量观察流。
2. **跨文研究与判断修订工作流（D1/D2 完整闭环）**：在真实多源案例上打通“保存开放问题 → 新材料到达对照旧问题 → 受控 Ion 核查反例 → 人工审阅修订研究笺并保留旧判断依据链”。
3. **局部关系图与实体档案深化**：完善多渠道身份归并、缺失渠道显式标注（`missingChannels`）、可审核的 `Candidate` / `Hypothesis` 边流转与跨跳探索。
4. **独立用户试用与真实场景压测**：基于真实的日常研究任务验证阅读连续性、信息分层唤醒效果与大资料库下的 SQLite / FTS5 查询性能。

## 4. 常用开发命令

```bash
# 启动便携阅读台（或自检）
./orbi-run
./orbi-run --check

# 运行主工程核心后端测试
app/.venv/bin/python -m pytest app/tests/test_agent_runtime.py app/tests/test_reading_graph_entities.py

# 前端构建与测试（修改 app/webui 后需同步更新预编译 reading-stream.html）
npm --prefix app/webui run typecheck
npm --prefix app/webui test
```
