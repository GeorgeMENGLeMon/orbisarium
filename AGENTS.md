# Orbisarium Agent Working Agreement (Local + Cloud)

本文件位于仓库根目录，供**本机 Agent**与**云端 Coding Agent（通勤/离线本机时接力）**共同读取。开始任何任务前，先读本文件与 [HANDOFF.md](HANDOFF.md)。

## 1. 产品定位与单一真源

Orbisarium 是独立的个人研究工作台：观察世界变化、跨领域核查新旧资料、保留原文版本与依据链、记录判断修订。Agent 协助查找材料、核对反例与推进调查；研究状态归应用而非某个模型会话，未经审阅的推断不能自动成为正式事实。

| 关注对象 | 唯一真源路径 | 说明 |
| --- | --- | --- |
| 产品愿景与总规格 | [Orbisarium.md](Orbisarium.md) | 完整愿景、多信息融合案例、需求与路线。 |
| 主工程代码与最新进度 | [app/](app/) · [app/docs/context/current-progress.md](app/docs/context/current-progress.md) | 统一阅读工作台、公开阅读模式、阅读流 / Ion Demo。 |
| 课程离线 Demo | [demo/](demo/) | 零密钥可离线运行的课程演示版（3 篇合成文章、独立隔离状态）。 |
| 软件工程团队报告 | [swe-report/Orbisarium团队项目报告.md](swe-report/Orbisarium%E5%9B%A2%E9%98%9F%E9%A1%B9%E7%9B%AE%E6%8A%A5%E5%91%8A.md) | 唯一报告编辑源；图片同级放在 `swe-report/requirements-media/` 与 `design-media/`。 |
| 评分与提交要求 | [swe-report/delivery-and-grading.md](swe-report/delivery-and-grading.md) | 评分细目与 2026-12-07 交付约束。 |
| 课程模板、大纲与范文参考 | [swe-report/references/](swe-report/references/) | 官方模板、实践大纲、规范样本与已脱敏往届范文（仅供对照结构、信息密度与评分项，严禁照抄内容）。 |
| 绘图规范 | [docs/visual-authoring/SKILL.md](docs/visual-authoring/SKILL.md) | 画新图或改图前必须先读。 |

## 2. 报告写作与证据硬约束

1. **不动已定稿段落**：第 1 章已由作者调好，未经明确要求不要重写第 1 章；第 2 章沿用同一位值班工程师（Azure Cobalt 200 / OpenAI 值班案例 / FlashAttention 对照）及现有实屏；第 3 章保留现有 7 幅图及上下承接正文。
2. **严格区分四类状态**：任何描述都必须明确区分 **目标设计 / 已实现（课程版或主工程公开版）/ 自动化实测 / 待独立用户验收**。
   - Ion 显示「已核对 2 个版本」只是材料身份与版本回执，不等于跨文研究完成；
   - 双文资料笺是本地原文摘录（`modelUsed=false`），不等于模型分析；
   - 云端代跑、跨设备同步与付费方案仅是目标假设，不是现有功能；
   - **严禁编造**用户反馈、性能数据或组员个人体会。
3. **图文与版式风格**：
   - 第 3 章起每张图上下都要有自然承接正文，正文不依赖「见图」「如下图」，图题正常保留；
   - 普通中文句子不在中英文间插空格，英文词组内部保留空格；
   - Markdown 表格使用 `Table: 表X-Y　标题` 紧贴表前，优先采用 3 列以匹配 A4 Word 排版宽度；
   - 新增/修改插图须保留可编辑 SVG 并导出 PNG 以相对路径嵌入 Markdown。

## 3. 安全与仓库边界

- **严禁提交**：`.env`、`.env.local`、`auth.json`、私钥、数据库（`*.sqlite` / `*.db`）、`.runtime/`、`output/`、`artifacts/`、`node_modules/`、`.venv/`。
- **双仓同步约定**：
  - GitHub (`origin`)：`https://github.com/GeorgeMENGLeMon/orbisarium.git`（当前 Public，`main` 为干净主分支，旧历史归档于 `legacy/archive-20261206` 与 `legacy/main-before-20261206`）。
  - Gitee (`gitee`)：`git@gitee.com:zhinengruanjiangongcheng/hust-software-engineering-2026.git`（课程协作仓，`main` 保持独立干净历史，**禁止**把 GitHub 历史私有分支推入 Gitee `main`）。
  - **提交后脱敏待办**：当前 `swe-report/Orbisarium团队项目报告.docx` 按用户明确授权暂保留真实交课封面，待 2026-12-07 完成作业提交后，再将公开仓库中的 Word/PDF 替换为脱敏封面。

## 4. 本机 ↔ Cloud 异步接力协议

- **适合在 Cloud 做的事（无需开着 Mac）**：精修 Markdown 正文、补全表格/算法/接口说明、审查文字与编号一致性、改写代码与运行 `pytest` / `tsc` / 单元测试、提交 PR 或推送到新分支（如 `cloud/<topic>`）。
- **适合回本机 Mac 做的事**：运行 `swe-report/build-tools/生成印刷插图.py`（需本地 Chrome + PyMuPDF）、生成 DOCX 后在 **WPS 中更新整个目录并导出核版 PDF**、本机真实界面截图、检查实机印刷分页、组装最终 `submission/` 交课文件夹。
- **防冲突纪律**：
  1. 本机收工前提交并推送最新改动，更新 [HANDOFF.md](HANDOFF.md)；
  2. Cloud 接手时优先开独立分支（`cloud/YYYYMMDD-<task>`）提 PR，或仅在确认本机无未推送改动时提交到 `main`，并在结束时同步更新 [HANDOFF.md](HANDOFF.md)；
  3. 回到本机继续前，先执行 `git fetch origin && git pull --rebase origin main`（或合并 Cloud 分支），再继续开发或导出最终文档。
