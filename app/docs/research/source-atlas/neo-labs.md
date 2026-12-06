# Neo / 独立研究 Lab

“Neo”只指研究路径与组织形态值得另行观察，不是质量徽章。融资、名气和粉丝量不够晋级；至少先看它公开了什么、可检查到哪里。本轮八个精核对象在 2026-09-24 核对，自动采集均未验证。

### Thinking Machines Lab

[身份](https://thinkingmachines.ai/) · [先读 On-Policy Distillation](https://thinkingmachines.ai/blog/on-policy-distillation/)。这篇技术文把传统稀疏奖励与更密集的教师分布反馈对照，值得用来思考后训练的数据效率。但演示与效果由作者报告，真正比较要看任务、教师、预算与独立基线；使命宣言不等于技术结果。

### Goodfire

[身份](https://www.goodfire.com/company) · [先读 Features as Rewards](https://www.goodfire.com/research/rlfr)。它尝试把可解释特征当作训练反馈，让“看懂模型内部”连接到“改变模型行为”。报告的总改进同时包含策略变化、上下文和测试时因素，不能写成纯训练带来的增益；独立复核和公开基准仍是缺口。

### Periodic Labs

[身份](https://periodic.com/) · [先读 Nature Is Our Learning Environment](https://periodic.com/news/nature-is-our-learning-environment)。它提供模型、材料实验与专用工作流衔接的具体案例，而不只是“AI for Science”的口号。其 XRD 评测与工具链主要是内部构建、自述结果；数据可访问性与外部可复核性需要继续查。可对照我们未来的“建议实验”接口，但不可假设当前研究所拥有类似实验条件。

### Imbue

[身份](https://imbue.com/) · [先读 AI code review can make correct code worse](https://imbue.com/blog/2026-04-29-how-ai-code-review-can-make-correct-code-worse)。它提醒我们助手反馈可能改变人类判断，而不只是提升产出数量。读时关注完整评论与摘要评论的对比、参与者和真实工作流差异；这比单看 Agent 写了多少代码更贴近我们的产品风险。

### Nous Research

[身份](https://nousresearch.com/) · [先读 Hermes 4 技术报告](https://nousresearch.com/wp-content/uploads/2025/08/Hermes_4_Technical_Report.pdf)。适合检查开放模型的训练/后训练细节以及实际公开的权重、代码和数据边界。报告中的基准是团队结果，不应当作未经核对的独立排名；模型授权与发布版本要逐次确认。

### Inception Labs

[身份](https://www.inceptionlabs.ai/research) · [先读 Mercury 技术报告](https://arxiv.org/abs/2506.17298)。扩散式语言生成提供不同于常见自回归推理的架构视角。读时先分清“并行生成机制”“延迟指标”“质量指标”，再比较同等硬件与采样预算；宣传中的实时体验不能代替可复现实验。

### Runway Research

[身份与研究](https://runway.com/research/) · [先看 Gen-1](https://runway.com/research/gen-1)。它是公司内的多模态创作研究团队，放在这一组是因为研究产品路线独特，**不是独立非营利 Lab**。先看视频生成的输入、控制形式与公开制品，再追新技术报告；早期成果应标为经典背景，而非今日动态。

### EleutherAI

[身份](https://github.com/EleutherAI) · [先看 Pythia](https://github.com/EleutherAI/pythia)。它把模型检查点和训练说明开放出来，为训练动力学问题提供可以检查的材料。GitHub 组织是本轮最稳定的身份入口，独立站点与现行治理结构仍待核；项目可运行并不等于我们已经复现。Pythia 也是 Stella Biderman 档案的同一份制品。

## 下一层候选

[候选索引](candidates.md#neo--独立研究-lab)覆盖中国、欧洲、北美的模型/语音/开放研究团队。先读公开技术制品，避免把营销页面或者一个项目的 GitHub 仓库直接升级为已验证长期信息源。
