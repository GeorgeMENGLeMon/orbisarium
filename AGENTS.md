# Orbisarium Agent Working Agreement (Local + Cloud)

本文件位于仓库根目录，供**本机 Agent**与**云端 Coding Agent**共同读取。开始任何任务前，先读本文件与 [HANDOFF.md](HANDOFF.md)；涉及 `app/` 内部细节时同步读取 [app/AGENTS.md](app/AGENTS.md)。

## 1. 产品定位与单一真源

Orbisarium 是独立的个人研究工作台：观察世界变化、跨领域核查新旧资料、保留原文版本与依据链、记录判断修订。Agent 协助查找材料、核对反例与推进调查；研究状态归应用而非某个模型会话，未经审阅的推断不能自动变成正式事实。

| 关注对象 | 唯一真源路径 | 说明 |
| --- | --- | --- |
| 产品愿景与总规格 | [Orbisarium.md](Orbisarium.md) | 完整愿景、多信息融合案例、需求边界、系统架构与演进路线。 |
| 工程现状与验证依据 | [工程参考书 §0.4](app/docs/context/getinformation-chat-handoff.md#book-current-state) · [进度速览](app/docs/context/current-progress.md#current-state) | 用实际分支和代码核对实现。修改 §0.4 后在根目录运行 `python3 app/scripts/sync_reference_book.py`，再以 `--check` 验证。速览由脚本生成。 |
| 本次接力 | [HANDOFF.md](HANDOFF.md) · [工程接手协议](app/docs/context/getinformation-chat-handoff.md#takeover) | 里程碑和接手入口留在 HANDOFF。任务的实际分支、基线、变更、验证与下一步写在对应 PR 中。 |
| 跨平台启动入口 | [orbi-run](orbi-run) · `启动 Orbisarium.command` / `.bat` | 本机一键启动与自检入口（`./orbi-run --check`）。 |
| 可视化与绘图规范 | [docs/visual-authoring/SKILL.md](docs/visual-authoring/SKILL.md) | 绘制或修改架构图/机制图前先读。 |

## 2. 工程诚实性与状态边界

1. **严格区分四类状态**：所有文档、界面文案与测试结论都必须清晰区分 **目标设计 / 已实现 / 自动化实测 / 待独立用户验收**。
   - Ion 显示「已核对 2 个版本」只是材料身份与版本回执，不等于跨文研究完成；
   - 本地双文资料笺（`modelUsed=false`）属于确定性原文摘录，不等于模型分析；
   - 云端代跑、多端同步与远期边缘检索仍属目标架构，不得写成已上线功能；
   - **严禁编造**实测数据、用户反馈或未运行的验证结果。
2. **核心不可变原则**：
   - 不可变原文版本库（D1）与追加式研究记录（D2）严格解耦；
   - 阅读位置与批注必须严格绑定精确版本与内容指纹，过期写入返回 `409`，不得静默覆盖；
   - 受控工具调用与付费外发必须经由确定性前置检查与失败关闭预算账本，未经人审阅的推断不得自动晋级为正式事实。

## 3. 安全与仓库边界

- **严禁提交**：`.env`、`.env.local`、`.env.*.local`、`auth.json`、私钥、数据库（`*.sqlite` / `*.db`）、`.runtime/`、`output/`、`artifacts/`、`node_modules/`、`.venv/`。
- **远端职责分离**：
  - **GitHub (`origin`)**：`https://github.com/GeorgeMENGLeMon/orbisarium.git` — **唯一日常产品主开发仓**（`main` 仅维护产品代码与文档；软工交课快照冻结在标签 `swe-2026-submission`，更早历史归档于 `legacy/archive-20261206` 与 `legacy/main-before-20261206`）。
  - **Gitee (`gitee`)**：`git@gitee.com:zhinengruanjiangongcheng/hust-software-engineering-2026.git` — **已冻结的课程归档仓**（停留在封面脱敏、0 密钥的最终交课状态供课程评阅期访问，日常产品研发**不再**推送至 Gitee）。

## 4. 本机 ↔ Cloud 异步接力协议

- **适合在 Cloud 做的事**：前后端功能迭代、算法与数据层演进、补齐 `pytest` / `vitest` / `tsc` 自动化测试、文档更新与架构演进，优先开独立分支（`cloud/YYYYMMDD-<topic>`）提 PR。
- **适合在本机 Mac 做的事**：连接本地私有 `.env.local` 做真实 OpenAI Agents API 端到端联调、本机浏览器视觉验收、`./orbi-run` 真机启动验证与合并发布。
- **本机与 Cloud 沿同一条任务分支交接。**
  1. 用 `git status --short --branch`、`git worktree list`、`git rev-parse HEAD` 核对工作区、上游和提交。交接已有任务时，对照 PR 的目标分支和最新提交，保留其他人的工作。
  2. 在确认过的基线上开独立分支，或继续指定的任务分支。仅提交任务内的文件，推送后核对远端 SHA，用 PR 交接已验证和待验证的内容。里程碑变更时才更新根目录交接摘要。
  3. 换设备后可先 `git fetch origin`，确认目标分支和工作区再接手。更新本地 `main` 时，先核对已处于干净的 `main` 且能快进。不要在任务分支盲拉 `main`，不要自动合并或强推。
