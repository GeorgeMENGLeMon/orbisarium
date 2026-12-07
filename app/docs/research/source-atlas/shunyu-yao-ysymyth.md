# 姚顺雨 Shunyu Yao 的语言智能体与评估研究

**姚顺雨，Shunyu Yao，ysymyth** 的研究主线是让语言模型通过推理、工具和环境交互完成任务，并建立衡量真实效用的评估方式。他是 ReAct、Tree of Thoughts 的第一署名作者，也是 CoALA、SWE-bench、SWE-agent、tau-bench 等工作的共同作者。对 Orbisarium 而言，这条线直接关联 Agent 轨迹、工具接口、上下文利用与任务结果的核验。

核查日期：2026-11-02。沿用现有人物 ID `person_shunyu_yao`，与[物理转 AI 的姚顺宇 alfredyao](shunyu-yao-alfred.md)分开。

## 当前身份与来源时间

[腾讯 2026-06-05 官方文章](https://www.tencent.com/en-us/articles/2202350.html)明确称姚顺雨为 Tencent Chief Scientist for AI，并记录其与汤道生讨论 AI 下一阶段及模型与产品协同。

他的[个人主页](https://ysymyth.github.io/)仍写 OpenAI，但页脚标明最后更新于 2025 年 2 月。因此，OpenAI 身份与 CUA、Deep Research 等项目经历保留为历史材料，当前人物卡采用较新的腾讯机构来源。主页列出某项目，不代表项目全部成果都由他个人完成。

## 论文怎样连成一条线

| 作品 | 它推进了什么 | 阅读时检查什么 |
| --- | --- | --- |
| [WebShop](https://arxiv.org/abs/2207.01206)，2022 | 语言智能体在具体网页任务中交互 | 指令、环境动作、反馈和完成条件怎样定义。 |
| [ReAct](https://arxiv.org/abs/2210.03629)，2022 年预印本、ICLR 2023 | 把推理与行动交替进行 | 新观察如何改变计划，推理文字和实际工具结果是否一致。 |
| [Tree of Thoughts](https://arxiv.org/abs/2305.10601)，2023 | 在中间推理步骤上进行搜索、评估和回溯 | 状态怎样表示、候选如何评价，以及搜索预算。 |
| [CoALA](https://arxiv.org/abs/2309.02427)，2023 年预印本、TMLR 2024 | 用认知架构组织记忆、动作与决策 | 它提供的是比较框架，各模块并非任意任务都必须实现。 |
| [SWE-bench](https://arxiv.org/abs/2310.06770)与 [SWE-agent](https://arxiv.org/abs/2405.15793)，2023 至 2024 | 分别建立真实代码问题评估和更适合 Agent 的计算机接口 | 基准定义与解题系统分开读；检查定位、编辑、测试的接口设计。 |
| [tau-bench](https://arxiv.org/abs/2406.12045)，2024 年预印本、ICLR 2025 | 把用户交互、工具与业务规则放在同一任务中评估 | 最终数据库状态是否正确，以及重复执行是否可靠。 |
| [CL-bench](https://arxiv.org/abs/2602.03587)，2026 | 检验模型能否从上下文学习新规则、知识和程序并应用 | 答案是否真的需要使用新上下文，任务 rubric 是否充分。 |
| [CL-bench Life](https://arxiv.org/abs/2604.27043)，2026 | 把上下文学习延伸到碎片化生活记录 | 多人对话、笔记修订和行为记录之间的信息如何整合，评判器是否可靠。 |

ReAct 的关键是把观察放回决策闭环。ToT 则把推理扩展成搜索；SWE-agent 进一步研究工具接口会怎样影响行动。这些方法需要用环境结果验证，流畅的推理轨迹本身不能证明任务已经完成。[ReAct](https://arxiv.org/abs/2210.03629)｜[ToT](https://arxiv.org/abs/2305.10601)｜[SWE-agent](https://arxiv.org/abs/2405.15793)

tau-bench 值得重点读：它不只看客服回答听起来是否合理，还比较最终数据库状态与任务目标，并考察重复试验的可靠性。这与“多试几次至少成功一次”的评估目标不同。[论文摘要](https://arxiv.org/abs/2406.12045)

## 从评估到上下文学习

2025 年的 [The Second Half](https://ysymyth.github.io/The-Second-Half/)提出，应更多关注值得解决的问题、真实世界效用和评估设定。文中具体质疑了把任务完全独立运行、缺少持续用户交互等常见设定。这是一份作者观点与研究议程，不能解释成训练算法已经没有研究价值。

2026 年 [Context Research](https://www.clbench.com/)与 CL-bench 系列延续了这个问题：真实任务需要模型从新给出的规则、记录和材料中学习，再正确应用。项目也强调模型和 harness 共同改善上下文获取、管理与利用。

这里需要区分三件事：检索到一句相关话、理解并应用上下文中的新规则，以及跨任务持久保留学到的东西。CL-bench 的任务主要检验推理时的上下文学习，不能仅凭表现推断模型已经更新权重或具有可靠的长期记忆。[CL-bench](https://arxiv.org/abs/2602.03587)｜[CL-bench Life](https://arxiv.org/abs/2604.27043)

[官方仓库](https://github.com/Tencent-Hunyuan/CL-bench)说明，任务要通过全部相关 rubrics 才计为解决，并使用模型评判器。比较结果时，应保留评判器、推理设置、任务版本与重复次数。作者报告的成绩不等于独立复核。

## 相关页面与代码

- [个人主页](https://ysymyth.github.io/)与 [GitHub](https://github.com/ysymyth)：历史研究导航、论文与代码链接；主页任职信息存在时间滞后。
- [博士论文入口](https://ysymyth.github.io/papers/Dissertation-finalized.pdf)：Language Agents: From Next-Token Prediction to Digital Automation。本轮网页读取器因文件过大未读正文，不据标题推断全部内容。
- [ReAct 项目](https://react-lm.github.io/)与[代码](https://github.com/ysymyth/ReAct)：理解早期推理与行动范式。
- [CoALA 相关研究目录](https://github.com/ysymyth/awesome-language-agents)：按架构理解其他智能体工作。
- [tau-bench 代码](https://github.com/sierra-research/tau-bench)：用户、工具、规则及状态评估的具体实现入口。
- [The Second Half](https://ysymyth.github.io/The-Second-Half/)：作者对研究方向的解释。
- [Context Research](https://www.clbench.com/)与 [CL-bench 仓库](https://github.com/Tencent-Hunyuan/CL-bench)：近期评估项目、数据与协议入口。
- [腾讯混元研究博客](https://hy.tencent.com/research)：项目链接的官方更新渠道；本轮直接网页读取无正文，未宣称已读其动态文章。
- [腾讯机构文章](https://www.tencent.com/en-us/articles/2202350.html)：更新身份与机构表述的依据。

这些入口中，已有登记保留，不重复新增。代码链接只表示来源定位，未克隆运行或做环境验收。本轮主要核读论文摘要、作者名单、作者文章，以及 CL-bench 官方 README。

## 建议阅读顺序

先读 ReAct，画出动作与观察怎样交替；再读 CoALA，用它整理记忆与决策；随后读 SWE-agent，观察工具接口的作用。之后用 tau-bench 学习如何定义完成状态和可靠性，再读 The Second Half、CL-bench 与 CL-bench Life，追问评估是否接近真实使用。

一个贴近当前项目的阅读练习是：选几条公开上下文任务，记录任务需要的新知识、必须遵守的规则、最终可检查的结果，以及 rubric 可能遗漏的错误。这只是候选研究练习，不表示改变现有产品契约或已经完成新验收。

对后续成果，重点看模型与 harness 的贡献是否被分别评估、上下文修订和跨任务积累是否得到检验、结果能否被独立评判器与重复试验支持。与 Gabriel Wu 的监控研究可以形成主题互补，但本轮没有建立两人的直接合作关系。

## 收录记录

已补全现有人物的中文别名、身份区分、腾讯任职依据和阅读档案，新增 5 个来源候选。此前 OpenAI 与历史论文来源保留。自动采集未验证，未启动新订阅或实验。分析与访问记录保存在本机 `artifacts/runs/2026-11-02/two_shunyu_yao_manual_20261102/`。
