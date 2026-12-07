# 姚顺宇 Shunyu Yao 的物理与 AI 研究

用户提供的 [Google Scholar 主页](https://scholar.google.com/citations?user=i4kyLbwAAAAJ)对应 **姚顺宇，Shunyu Yao，alfredyao**。他的[个人 CV](https://alfredyao.github.io/Shunyu_Yao_CV.pdf)直接列出这一 Scholar ID，[清华物理系校友报道](https://www.phys.tsinghua.edu.cn/info/1289/6816.htm)确认中文名与物理学背景。他与研究 ReAct 的[姚顺雨 ysymyth](shunyu-yao-ysymyth.md)是不同的人。

核查日期：2026-11-02。人物 ID：`person_shunyu_yao_alfred`。Scholar 本轮返回 429，故没有记录实时引用数、h-index 或引用排序。

## 背景与当前方向

[主页](https://alfredyao.github.io/)目前自述任 Google DeepMind Senior Staff Research Scientist，关注大规模强化学习。CV 记录清华物理本科、斯坦福理论与数学物理博士，以及 Douglas Stanford、Stephen Shenker 的指导背景。公开研究从非厄米拓扑转向量子混沌、量子引力，随后进入工业 AI。

[从物理转向 AI 的自述](https://alfredyao.github.io/posts/2025-10-06.html)报告自己于 2024 年加入 Anthropic，2025 年 9 月加入 Google DeepMind。它还解释了作者为什么看重能够通过系统实验检验、快速迭代的研究环境。关于不同领域和机构的评价属于作者观点；具体模型成果归属仍应查技术材料。

CV 中 DeepMind 任职一栏还标注 expected，体现其较早的写作状态；确认加入这件事时，应优先采用后来的自述。简历、主页和个人文章可以互相补充，但不是三次独立实验验证。

## 代表论文与阅读路线

| 作品 | 研究问题与读法 |
| --- | --- |
| [Edge states and topological invariants of non-Hermitian systems](https://arxiv.org/abs/1803.01876)，2018 | 与 Zhong Wang 合作。研究非厄米系统中传统体边对应为什么失效，使用广义布里渊区与非 Bloch 绕数重新描述边界零模。先补线性代数、SSH 模型与 Bloch 理论。 |
| [Scramblon loops](https://arxiv.org/abs/2311.12121)，2023 年预印本、2024 年 JHEP | 与 Douglas Stanford、Shreya Vardhan 合作。研究 SYK 类量子混沌模型中 scramblon 的自相互作用，以及涨落何时让领先阶近似失效。需要大 N、OTOC 与量子多体基础。 |
| [Notes on solvable models of many-body quantum chaos](https://arxiv.org/abs/2408.11123)，2024 | 单作者笔记。利用对称性把部分量子动力学映射为经典随机过程，研究算符增长等问题。适合作为进入其量子混沌工作的阅读入口。 |
| [Physics3D](https://arxiv.org/abs/2406.04338)，2024 | 合作研究，用视频扩散模型的物理先验与材料模拟学习 3D 物体的物理属性。它为物理背景与视觉生成研究提供具体连接，但不能据共同署名推定每位作者的具体贡献。 |

非厄米工作最值得抓住的直觉是：边界条件可以强烈改变系统。某些模型中，大量本征态向边界聚集，依据周期边界得到的普通能带拓扑就可能无法正确预测开放边界的性质。论文通过广义布里渊区和非 Bloch 不变量处理这一问题；其适用范围需要连同模型假设一起读。[论文原文入口](https://arxiv.org/abs/1803.01876)

量子混沌工作则关注信息扰动如何传播，以及近似什么时候不再可靠。可以把“检查假设、寻找近似失效的区域、设计系统实验”当成研究方法上的启发；本轮没有证据把非厄米趋肤效应或 scramblon 直接等同于语言模型训练机制。

本次主要核读论文摘要、作者列表和 CV 对应条目，未完成全文方法审查或数值复现。

## 相关来源与继续探索

- [个人主页](https://alfredyao.github.io/)：当前自述方向、公开写作和工作概览。
- [CV](https://alfredyao.github.io/Shunyu_Yao_CV.pdf)：身份、教育、物理论文目录和准确 Scholar ID。
- [从物理转向 AI 的文章](https://alfredyao.github.io/posts/2025-10-06.html)：适合先读，了解作者怎样看待工业 AI 的实验研究。
- [清华物理系报道](https://www.phys.tsinghua.edu.cn/info/1289/6816.htm)：确认中文名及本科研究背景。该页前一位人物是罗迪，QuanTA 与 L²M 的段落属于罗迪，不能归到姚顺宇。
- [Scholar](https://scholar.google.com/citations?user=i4kyLbwAAAAJ)：论文发现入口；实时指标待能正常读取时再保存日期快照。

若以 AI 为主要兴趣，先读转型文章，再读 Physics3D，之后按兴趣选择非厄米物理或量子混沌。若希望学习一个可控的数学例子，可以后续构造有限长度的非对称链，对比开放与周期边界的谱和本征态分布；需先读清论文参数约定，本次没有运行实验。

后续跟踪重点是明确署名的 AI 技术材料、系统实验与方法说明。其公开物理论文积累与当前工业 AI 兴趣可能有不同的发布节奏，不能仅依靠历史引用量判断当前方向。

## 收录记录

已单独建立人物与 5 个来源候选，并与 `person_shunyu_yao` 添加显式区分关系。自动采集未验证，未启动订阅、模型训练或运行数据库写入。分析与原始访问记录保存在本机 `artifacts/runs/2026-11-02/two_shunyu_yao_manual_20261102/`。
