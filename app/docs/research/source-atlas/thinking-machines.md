# Thinking Machines Lab 的研究与产品来源地图

[Thinking Machines Lab](https://thinkingmachines.ai/)是一家 AI 研究与产品公司。它值得关注的地方，是把后训练方法、推理系统、模型定制与人机协作连接到具体文章、工具和模型，而不只是发布愿景。对我们的学习，优先入口是 Connectionism 技术博客，其次是 Tinker 文档与代码。

公司在[2026 年 3 月的官方公告](https://thinkingmachines.ai/news/nvidia-partnership/)中将 Mira Murati 标为联合创始人兼 CEO。技术文章还能提供研究者发现线索，但文章当年的署名不应直接变成今天的任职名单。

核查日期：2026-11-04。本次补全来源地图中的已有组织，保留原始 100 个对象统计。

## 网站的几类入口

| 入口 | 应当用来了解什么 | 阅读边界 |
| --- | --- | --- |
| [Connectionism](https://thinkingmachines.ai/blog/) | 训练方法、系统机制、研究方向与作者 | 包含技术结果，也有观点与愿景文章；逐篇判断证据。 |
| [News](https://thinkingmachines.ai/news/) | 带日期的产品发布、合作和项目公告 | 公司或客户报告的成绩不是独立复现。 |
| [Tinker](https://thinkingmachines.ai/tinker/) | 模型训练平台及应用案例 | 产品页介绍服务与案例，具体能力以文档和版本为准。 |
| [Tinker 文档](https://tinker-docs.thinkingmachines.ai/) | SDK、训练原语、支持模型和示例 | 阅读文档不需要运行任务；实际调用涉及账号、权限和算力预算。 |
| [Inkling](https://thinkingmachines.ai/inkling/) | 开放权重模型家族与模型卡 | 模型能力、部署条件与实时交互研究应分别核对。 |

可见 News 最新条目为 2026-10-15，Connectionism 最新条目为 2026-07-31。这是两个索引各自的日期，不是网站整体更新时间，也不表示此后所有项目停止活动。

## 三篇值得优先学习的技术文章

### LoRA Without Regret

[John Schulman 等人的文章](https://thinkingmachines.ai/blog/lora/)追问：在什么条件下，低秩适配 LoRA 可以接近全量微调？LoRA 保留原始权重，学习较小的矩阵更新；更新容量、作用层、学习率和 batch size 都可能影响比较。

它的价值不在于给出一个万能参数，而在于展示怎样设计公平对照。读时尤其留意 attention-only 与覆盖 MLP 等层的差异，以及数据量变大、适配容量不足或 batch 选择不同时出现的落差。作者的结论针对所测试的后训练设置，不能简化成 LoRA 永远等价于全量微调。

### On Policy Distillation

[Kevin Lu 等人的文章](https://thinkingmachines.ai/blog/on-policy-distillation/)讨论一种反馈组合：让学生模型生成自己的轨迹，再用教师在相同前缀下的 token 概率指导训练。

这样既针对学生实际会遇到的状态，又比只在最后给一个对错奖励提供更密集的信号。阅读时应分清三个角色：谁生成轨迹，谁给出概率，谁接受更新。教师概率描述的是教师偏好，不是每一步事实正确性的证明；接近教师分布，也不保证修复教师本身的错误。

### Defeating Nondeterminism in LLM Inference

[Horace He 等人的文章](https://thinkingmachines.ai/blog/defeating-nondeterminism-in-llm-inference/)很适合作为 AI Systems 阅读材料：为什么温度设为 0，结果仍可能不同？

它研究的一条机制是：批大小改变，内核的归约方式可能改变；浮点累加顺序影响数值，微小 logits 差异再影响后续 token。由此需要区分“相同完整输入重复运行是否确定”和“某个请求放进不同批次时是否不变”。文章给出 batch-invariant 内核与 vLLM 概念验证，也记录了性能代价。它不是对所有设备、内核和服务的确定性保证。

这三篇可以形成一条学习线：更新多少参数，使用什么训练反馈，以及底层数值实现怎样影响训练和推理的一致性。

## Tinker 是训练平台

[官方文档](https://tinker-docs.thinkingmachines.ai/)把边界说得很清楚：用户在本地写数据处理与训练循环，平台处理远端 GPU 工作。它不只提供生成回答的接口，还提供采样、前后向计算、优化器更新和状态保存等训练原语。

例如，研究者可以用监督微调、强化学习或蒸馏更新支持的模型，也可以从 cookbook 的任务示例进入。但模型、操作和部署方式都受服务支持范围约束，不能理解成任意训练栈都能无条件迁入。

尤其要区分：**开源 SDK 和示例代码，不等于训练后台完整开源，也不等于算力免费或已在本机运行。** 如果以后要使用，应先确定模型、数据权限、预算、评估与停止条件。

## Inkling 与 Interaction Models 不要混淆

[Inkling 与 Inkling-Small](https://thinkingmachines.ai/inkling/)是开放权重模型家族。[Inkling 模型卡](https://thinkingmachines.ai/model-card/inkling/)说明其支持文本、图像和音频输入，输出为文本，并列出模型性质、分发方式、硬件条件和局限。

开放权重不代表全部训练数据与训练流程都已公开，也不代表适合轻量本机部署。Small 是该家族中的相对称呼；部署前仍需检查具体 checkpoint 和硬件要求，而非仅凭名字判断。

[Interaction Models](https://thinkingmachines.ai/blog/interaction-models/)则是另一项研究预览，研究持续接收与产生信息的实时交互。文章介绍时间对齐的微轮次输入输出，以及负责较长推理任务的异步后台模型。它试图让人在 AI 工作期间继续纠正、补充和参与，而非只能等待完整回答。

这是人机协作方向的有用参考，但不能把演示中的实时语音、视频交互能力直接归到 Inkling 的模型卡，也不能把研究预览当成已可用的通用产品。

## 代码怎样对照着看

| 仓库 | 主要作用 | 合适的阅读问题 |
| --- | --- | --- |
| [tinker](https://github.com/thinking-machines-lab/tinker) | Python SDK 与训练 API 客户端 | 本地程序发出了什么请求，哪些工作由远端完成？ |
| [tinker-cookbook](https://github.com/thinking-machines-lab/tinker-cookbook) | 后训练示例与抽象，含 SFT、RL、蒸馏、工具使用等路线 | 从样本、奖励、更新到评估，数据如何流动？ |
| [batch_invariant_ops](https://github.com/thinking-machines-lab/batch_invariant_ops) | 确定性推理文章的配套内核与概念验证 | 怎样固定归约行为，获得一致性需要付出哪些代价？ |
| [Inkling 权重集合](https://huggingface.co/collections/thinkingmachines/inkling) | 官网链接的模型分发入口 | 精确版本、权重格式、模型卡与许可是否匹配？ |

仓库名下的 SDK、recipes 与内核是不同层次的制品，不等于公司的完整基础设施。代码与文章能互相解释，但它们仍出自同一组织，不能算成独立实验佐证。

## 对我们的价值与阅读顺序

我的判断是，这个站适合列为 AI 后训练与系统方向的重点学习来源：它允许从一个清楚的问题进入方法，再追到实现。看过文章后，也可以沿具体署名找到研究者，而不是只关注公司发布节奏。

若当前偏 AI Systems，先读确定性推理，再追对应内核；若正在学习模型训练，先读 LoRA，再读 on-policy distillation，最后对照 cookbook。对研究助手的交互感兴趣时，再读 Interaction Models，关注响应、打断、反馈与任务质量如何共同评估。

与前面的 Steph Ango 可以形成一个主题对照：工具如何增强人的能力，而不把人的判断挤出工作流程。这是阅读上的关联，不是两者存在合作的证据，也不是对当前研究工作台架构的修改。

本次核读了官网、公开文档、上述技术文的核心机制与部分局限、模型卡、仓库 README 和元数据。未观看嵌入视频、目视验证交互图表或复现实验。现有组织已补全十个来源候选，自动采集仍未验证；未注册付费服务、运行训练或下载模型。
