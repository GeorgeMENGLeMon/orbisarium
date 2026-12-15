# Orbisarium Agent Working Agreement (Local + Cloud)

本文件位于仓库根目录，供**本机 Agent**与**云端 Coding Agent**共同读取。开始任何任务前，先读本文件与 [HANDOFF.md](HANDOFF.md)；动手开发前查阅 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)，涉及 `app/` 或 `app/webui/` 细则时同步读取 [app/AGENTS.md](app/AGENTS.md) 与 [app/webui/AGENTS.md](app/webui/AGENTS.md)。

## 1. 产品定位与单一真源

Orbisarium 是独立的个人研究工作台：观察世界变化、跨领域核查新旧资料、保留原文版本与依据链、记录判断修订。Agent 协助查找材料、核对反例与推进调查；研究状态归应用而非某个模型会话，未经审阅的推断不能自动变成正式事实。

| 关注对象 | 唯一真源路径 | 说明 |
| --- | --- | --- |
| 产品愿景与总规格 | [Orbisarium.md](Orbisarium.md) | 完整愿景、多信息融合案例、需求边界、系统架构与演进路线。 |
| 当前里程碑与验收状态 | [HANDOFF.md](HANDOFF.md) | 最新跨设备研发进度，严格区分已实现 / 自动化实测 / 待真机与真人验收。 |
| 开发速查与源码地图 | [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | 活跃代码结构、前后端运行/测试/打包命令与回归红线。 |
| `app/` 文档与归档导航 | [app/docs/README.md](app/docs/README.md) | 清晰区分现行活跃文档、受保护参考书与只读历史归档（`app/docs/archive/` 严禁默认注入上下文）。 |
| 跨平台启动入口 | [orbi-run](orbi-run) · `启动 Orbisarium.command` / `.bat` | 本机一键启动与自检入口（`./orbi-run --check` / `./orbi-run --demo --check`）。 |
| 可视化与绘图规范 | [docs/visual-authoring/SKILL.md](docs/visual-authoring/SKILL.md) | 绘制或修改架构图/机制图前先读。 |

## 2. 工程诚实性与状态边界

1. **严格区分四类状态**：所有文档、界面文案与测试结论都必须清晰区分 **目标设计 / 已实现 / 自动化实测 / 待独立用户验收**。
   - Ion 显示「已核对 2 个版本」只是材料身份与版本回执，不等于跨文研究完成；
   - 本地双文资料笺（`modelUsed=false`）与离线建档草案（`pending_review`）属于确定性原文摘录或模板草案，不等于模型分析或人工审阅通过；
   - 不把共现或讲座主持写成合作/共同作者，不把历史人事或引用截面写成当前事实，不给未验证的抓取标绿勾；
   - 第一期观察简报中建议的「5 个公开 PR 观察模式对照」在真实执行前必须保持 **`not_executed`（未执行）**；
   - 云端代跑、多端同步与远期边缘检索仍属目标架构，不得写成已上线功能；
   - **严禁编造**实测数据、用户反馈或未运行的验证结果。
2. **核心不可变原则**：
   - 不可变原文版本库（D1，`mode=ro`）与追加式旁路研究记录（D2，overlay）严格解耦；
   - `privacy_scope="private"` 条目外部模型调用必须硬返回 HTTP `403`，绝不外发；
   - 阅读位置与批注必须严格绑定精确版本与 UTF-16 内容指纹，过期写入返回 `409`，不得静默覆盖；
   - 受控工具调用与付费外发必须经由确定性前置检查与失败关闭预算账本，未经人审阅的推断不得自动晋级为正式事实；不启用后台定时器，不静默订阅未审渠道。

## 3. 安全与仓库边界

- **严禁提交**：`.env`、`.env.local`、`.env.*.local`、`auth.json`、私钥、数据库（`*.sqlite` / `*.db`）、`.runtime/`、`output/`、`artifacts/`、`node_modules/`、`.venv/`。
- **远端职责分离**：
  - **GitHub (`origin`)**：`https://github.com/GeorgeMENGLeMon/orbisarium.git` — **唯一日常产品主开发仓**（`main` 仅维护产品代码与文档；软工交课快照冻结在标签 `swe-2026-submission`，更早历史归档于 `legacy/archive-20261206` 与 `legacy/main-before-20261206`）。
  - **Gitee (`gitee`)**：`git@gitee.com:zhinengruanjiangongcheng/hust-software-engineering-2026.git` — **已冻结的课程归档仓**（停留在封面脱敏、0 密钥的最终交课状态供课程评阅期访问，日常产品研发**不再**推送至 Gitee）。

## 4. 本机 ↔ Cloud 异步接力协议

- **适合在 Cloud 做的事**：前后端功能迭代、算法与数据层演进、补齐 `pytest` / `vitest` / `tsc` 自动化测试、文档整理与架构演进，优先开独立分支（`cloud/YYYYMMDD-<topic>`）提 PR。
- **适合在本机 Mac 做的事**：连接本地私有 `.env.local` 做真实 OpenAI Agents API 端到端联调、挂载真实工作库做浏览器视觉与多日试用验收、`./orbi-run` 真机启动验证与合并发布。
- **分支与防冲突纪律**：
  1. 接手前先核对 `git status`、当前分支、远端未合并 PR 与正确基线分支（不要盲目在特性分支上直接拉取旧 `main`）；
  2. 本机收工前提交并推送最新改动至 `origin`，更新 [HANDOFF.md](HANDOFF.md)；
  3. Cloud 接手时优先从指定基线切出独立分支提 PR（**不要自动合并 `main`**），并在结束时同步更新 [HANDOFF.md](HANDOFF.md)。
