# 研究者与技术作者

先读一件具体作品，再决定是否订阅一个人。研究者本人、所在实验室和其共同署名论文是三种不同关系；一次合作不代表现任关系。以下 15 位是本轮精核，核查于 2026-09-24，自动采集均未验证。渠道缺口见 [目录](catalog.jsonl)。

### Tri Dao

[身份与论文](https://tridao.me/) · [先读 FlashAttention-3](https://tridao.me/blog/2024/flash3/)。如果只看模型参数而不看 GPU 的片上内存、异步执行和数据移动，就很难解释推理/训练成本。FlashAttention-3 的技术文解释了 Hopper 上怎样重叠计算与访存；它的速度数字来自作者场景，不代表任意设备。读完可以追问：哪些收益属于算法，哪些依赖特定硬件？当前任职待复查。

### Nathan Lambert

[身份](https://natolambert.com/) · [先读 RLHF Book](https://rlhfbook.com/)。它把偏好数据、策略优化和评估串起来，适合从零建立后训练地图。它是持续更新的教材，不是一项固定实验；可先用它明确术语，再回到各方法的原论文验证效果。文章观点与团队实验应分开记录。

### Danqi Chen

[身份](https://www.cs.princeton.edu/~danqic/) · [先读 BRIGHT](https://arxiv.org/abs/2407.12883)。通常的检索基准偏向语义匹配，BRIGHT 把需要推理才能定位相关文档的查询单列出来，因此正好能检验我们的研究搜索。当前 arXiv 版本与某些旧列表的查询数量不一致，引用时须标版本；评分也不能直接外推到所有研究任务。她的个人档案与下方 Princeton 课题组共享这篇论文，不是两份佐证。

### Song Han

[身份](https://hanlab.mit.edu/songhan) · [先读 TinyChat 2.0](https://hanlab.mit.edu/blog/tinychat20)。它讨论边缘设备上预填充与解码的不同瓶颈，具体到低精度矩阵计算和 KV-cache 复用。适合推敲“模型够小就会快吗”；官方时延结果仍需相同设备、输入长度和基线条件。MIT HAN 的总入口已经在旧种子中，新增的是人物视角。

### Hao Zhang (UC San Diego)

[身份](https://haozhang.ai/) · [先读 DistServe](https://arxiv.org/abs/2401.09670)。预填充与解码分离让服务系统能按不同阶段调度算力，核心指标是给定延迟约束下的吞吐。不同网络、负载和 GPU 价格会改变选择；不要把一个部署架构写成普适答案。这个姓名有同名风险，后续关系绑定要连同 UCSD 与论文核对；其课题组在另一页单列。

### Sayash Kapoor

[身份](https://www.cs.princeton.edu/~sayashk/) · [先读 AI Agents That Matter](https://agents.cs.princeton.edu/)。它提醒我们比较 Agent 不能只看一个成功率，还要看成本、可复现性和实际任务定义。对自动研究系统尤其有用：漂亮的单次演示不足以证明稳定工作。该页面是研究立场与框架，具体任务结论仍要看论文版本和实验设计。

### Chip Huyen

[身份](https://huyenchip.com/) · [先读开源 AI 工具调查](https://huyenchip.com/2024/03/14/ai-oss.html)。她的工程写作帮助识别数据、部署和产品接口之间的取舍。那份调查基于特定时间和可见 GitHub 项目，不能把热度当研究质量，也不能当作 2026 年生态普查。

### Chelsea Finn

[身份](https://ai.stanford.edu/~cbfinn/) · [先读 BridgeData V2](https://proceedings.mlr.press/v229/walke23a.html)。它把机器人数据规模、采集设置和策略泛化放在同一张桌上讨论。适合作为世界模型/机器人报道的现实校验：数据覆盖了哪些动作与硬件，没覆盖哪些？论文作者众多，不能把数据集归为个人独作。

### Tim Dettmers

[身份](https://timdettmers.com/) · [先读 QLoRA](https://arxiv.org/abs/2305.14314)。它说明量化和低秩更新如何降低微调显存，对以后租用 GPU 做基线实验有直接意义。省显存不等于所有任务都零损失，需核对量化设置、任务、基线与实际硬件。当前所属实验室待复核。

### Emma Strubell

[身份](https://strubell.github.io/) · [先读 Energy and Policy Considerations](https://arxiv.org/abs/1906.02243)。她提供“一个研究结果耗掉多少资源”的评价维度，避免只追模型分数。这是早期 NLP 训练成本估计，不能直接套到今天的硬件、能源结构或云价格；可作为询问方法和口径的起点。

### Stella Biderman

[身份](https://stellabiderman.ai/) · [先看 Pythia 代码与检查点](https://github.com/EleutherAI/pythia)。Pythia 公开训练过程中的多个检查点，适合研究能力如何出现，而非只看最终模型。个人贡献、项目团队与 EleutherAI 组织须分开；公开代码也不表示我们已跑通复现。

### Yejin Choi

[现任身份](https://profiles.stanford.edu/yejin-choi) · [先读 COMET](https://arxiv.org/abs/1906.05317)。它用语言模型扩展常识图谱，能帮助思考“生成了看似合理的知识”与“发现了可证事实”之间的差别。旧 Washington/Ai2 页面属于历史线索，不应自动写为当前任职；COMET 亦在 Antoine Bosselut 的档案引用，是同一研究制品。

### Jason Wei

[身份](https://www.jasonwei.net/) · [先读 Chain-of-Thought Prompting](https://arxiv.org/abs/2201.11903)。这篇论文提供推理提示的经典入口，重点读模型规模、少样本示例与任务选择，不要把单一提示技巧泛化为“会推理”。个人主页的现任机构信息可能变化，关系入库前再核日期。

### Antoine Bosselut

[EPFL 身份](https://personnes.epfl.ch/antoine.bosselut?lang=en) · [先读 COMET](https://arxiv.org/abs/1906.05317)。从他的角度，重点是显式知识结构如何与语言模型互补；从 Yejin Choi 档案读的是常识评估语境。同一篇合著论文只算一次证据。继续深入应补一篇近期论文，并核对 EPFL NLP 团队成员关系。

### Zhiyuan Liu

[清华身份](https://nlp.csai.tsinghua.edu.cn/~lzy/) · [先读合著 CPM 报告](https://arxiv.org/abs/2012.00413)。它是中文生成式预训练的重要历史制品，可用来认识中文语料、开放发布与评测问题；它不是 2026 年模型能力的代表。后续应跟具体新论文和 OpenBMB 项目，而非沿用旧网页的招生通知。

## 继续找人

[候选索引](candidates.md#研究者与技术作者)还有青年作者、系统研究者和亚洲团队成员。优先给每位补一项独立于其主页的原始制品，再核现任机构；不能因同一团队名册上同时出现，就自动生成合作关系。
