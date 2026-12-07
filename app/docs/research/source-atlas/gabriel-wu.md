# Gabriel Wu 与 The Excluded Riddle 来源档案

Gabriel Wu 的个人站 [The Excluded Riddle](https://gabrieldwu.com/)适合加入低频、需要慢读的数学与 AI 研究来源。它的价值在于把理论问题解释清楚：模型能表达什么、罕见错误能否被估计、怎样从计算结构推断行为，以及怎样让模型报告自己做过的错误。数学、理论计算机科学、哲学和竞赛题也构成了独立的阅读线。

核查日期：2026-11-02。人物 ID：`person_gabriel_wu`。本次完成公开资料阅读与本地登记，渠道均为候选；尚未开启持续采集或订阅。

## 作者背景

[About](https://gabrieldwu.com/about/)目前自述在 OpenAI 从事 AI alignment 研究，此前负责 Harvard AI Safety Student Team。他的 [GitHub](https://github.com/GabrielDWu)写有 Harvard '25 与 OpenAI，网站 [Research](https://gabrieldwu.com/research/)列出 OpenAI、Alignment Research Center 与哈佛的具体工作。

[2025 年本科论文](https://gabrieldwu.com/assets/thesis.pdf)封面注明哈佛 Computer Science 与 Mathematics 联合 A.B. 论文，Research 页注明导师 Sitan Chen。本次读了封面、摘要和目录，未完整审读 90 页正文。研究署名可由 [ICLR 2025 论文](https://proceedings.iclr.cc/paper_files/paper/2025/hash/cdaac2a02c4fdcae77ba083b110efcc3-Abstract-Conference.html)、[OpenAI 2026 年文章](https://alignment.openai.com/confessions/)和 [ARC 作者档案](https://www.alignment.org/author/gabriel/)交叉定位；机构文章的作者身份不等于当前雇佣身份。

站名呼应排中律和直觉主义逻辑，也与他早期的自动定理证明项目相连。阅读哲学文章时，应把思想实验、作者判断与数学推导分别看待。[作者说明](https://gabrieldwu.com/about/)

## 站点内容与阅读入口

首页当前列出 19 篇文章，最新显示的博客文章是 2025-10-13 的 [Leapfrog and Minkowski's Question Mark Distribution](https://gabrieldwu.com/leapfrog-fractal)。内容跨 AI、概率、逻辑、哲学、科幻和谜题。博客文章时间线不能代表作者全部研究更新：本次找到他在 2026 年 1 月和 5 月的机构署名文章。

| 阅读目标 | 入口 | 为什么读 |
| --- | --- | --- |
| 先感受解释风格 | [Bacteria Growth and Random Walks](https://gabrieldwu.com/bacteria-random-walk) | 把随机游走停止时间转成细菌分支过程，用另一种表示计算矩；本次读了推导。 |
| 理解计算接口的限制 | [Theoretical Limitations of Autoregressive Models](https://gabrieldwu.com/limitations-autoregressive) | 观察输出顺序、私有随机状态和计算复杂度怎样影响生成分布；本次读了主体与绕开方式。 |
| 学习 AI 罕见错误的估计 | [Low Probability Estimation in Language Models](https://www.alignment.org/blog/low-probability-estimation-in-language-models/) | 从普通采样难以看到的事件切入，解释重要性采样和激活外推；本次读了问题、方法与适用范围。 |
| 进入更深的理论 | [Deduction-Projection Estimators 论文](https://gabrieldwu.com/assets/thesis.pdf) | 连接演绎估计、模型内部计算与小模型实验；建议后续按章节读。 |
| 看当前模型诚实性研究 | [Why We Are Excited About Confessions](https://alignment.openai.com/confessions/) | 2026-01-12，含作者署名、训练影响和监控比较；本次核读正文。 |
| 继续跟踪演绎估计 | [Mechanistic estimation for expectations of random products](https://www.alignment.org/blog/mechanistic-estimation-for-expectations-of-random-products/) | 2026-05-15，说明 deduction-projection 与随机乘积问题；本次读了主文，未核读链接中的详细笔记。 |
| 纯数学与竞赛题 | [Leapfrog](https://gabrieldwu.com/leapfrog-fractal)／[Problemsetting](https://gabrieldwu.com/problemsetting/) | 分别连接随机过程、连分数与分布，以及 mBIT/HMMT 的题目；本次仅核读 Leapfrog 开头和题目目录。 |

## 几条研究线怎样连接

### 自回归模型与内部状态

2023 年那篇文章比较两种输出顺序：先随机选素数，再输出因子和乘积，形如 `[p,q,pq]`；或先输出乘积，再输出因子，形如 `[pq,p,q]`。后者给一个只能看到已有输出前缀、没有持久私有随机状态的下一 token 接口制造了难题：之后若能高效恢复正确因子，就能构造分解半素数的算法。其困难性依赖平均情形因数分解假设与明确的计算接口。

作者随后明确讨论隐藏工作 token、持久随机种子等改变接口的办法。因而这篇文章适合帮助我们分析 Agent 的状态与计算假设，不能直接推广为所有自回归模型、带隐藏推理或工具的系统都有同样的能力上限。[文章原文](https://gabrieldwu.com/limitations-autoregressive)

### 罕见错误与重要性采样

Gabriel Wu 与 Jacob Hilton 的 [Estimating the Probabilities of Rare Outputs in Language Models](https://arxiv.org/abs/2410.13211)于 2024 年发布预印本，并进入 [ICLR 2025](https://proceedings.iclr.cc/paper_files/paper/2025/hash/cdaac2a02c4fdcae77ba083b110efcc3-Abstract-Conference.html)。它追问：给定一个明确的输入分布和输出属性，事件太罕见、随机抽样几乎看不到时，怎样估计发生概率？

重要性采样先改用更容易出现目标事件的输入分布，再按原分布与提议分布的概率比重新加权。另一条路线是根据模型 logits 的分布外推尾部。作者比较了两类方法，报告重要性采样在其设置下更好，两者都优于朴素采样。[ARC 技术解释](https://www.alignment.org/blog/low-probability-estimation-in-language-models/)

这个结果的实验范围是小型 Transformer、单 token 的 argmax 输出和受限的明确输入分布，不能直接解释成已能计算现实长程 Agent 的灾难风险。它的学习价值在于把“没采样到错误”和“错误概率很低”区分开，并给出可比较的方法。[论文摘要](https://arxiv.org/abs/2410.13211)

### 演绎估计与近似误差

DPE 的基本想法是把难算的过程拆开，交替进行演绎步骤和投影步骤：前者推进计算，后者简化中间表示以控制复杂度。简化会丢失信息，因此必须分析保留什么、误差怎样影响最终估计。

2026 年 ARC 的[随机乘积技术更新](https://www.alignment.org/blog/mechanistic-estimation-for-expectations-of-random-products/)把这一思路用于随机半空间交、随机 #3-SAT、permanent 等特殊问题，并利用与剩余随机计算相关的谱投影保留重要信息。它讨论随机实例和对称性较好的设置，仍是一份阶段性技术更新，不能当成任意训练后神经网络的完整形式化保证。

### 诚实报告与监控

[Training LLMs for Honesty via Confessions](https://arxiv.org/abs/2512.08093)研究让模型在主要回答之后生成一份单独报告，并单独奖励报告的诚实程度。报告承认主要回答有错误，不会因此改变主要回答的奖励。这个设计试图让如实暴露捷径比编造解释更容易获得报告奖励。

[2026 年跟进文章](https://alignment.openai.com/confessions/)进一步比较训练前后表现和不同监控方式，并承认任务间效果差异以及未知问题可能被漏掉。它提供的是训练过的回顾性监控方法；普通模型接受一句“请反思”不等于获得该训练机制。报告本身也仍然需要外部证据和检测，不能用“模型说没有问题”证明没有问题。

## 后续来源怎样配置

| 来源 | 跟踪作用与本次状态 |
| --- | --- |
| [个人博客](https://gabrieldwu.com/) | 全站文章发现入口；人工可读。 |
| [Research](https://gabrieldwu.com/research/) | 论文索引与所属项目；页面更新可能不进入文章 feed。 |
| [About](https://gabrieldwu.com/about/) | 作者自述背景；保存核查日期。 |
| [Atom feed](https://gabrieldwu.github.io//feed.xml) | 从首页 HTML 的 alternate 链接实际发现，单次获取与 XML 解析成功，含 10 条。 |
| [ARC 作者页](https://www.alignment.org/author/gabriel/) | 发现个人博客没有显示的 ARC 署名更新；不是雇佣名册。 |
| [OpenAI 署名文章](https://alignment.openai.com/confessions/) | 当前研究线的具体原始资料；这个链接本身不是完整作者 feed。 |
| [个人 GitHub](https://github.com/GabrielDWu) | 代码与身份交叉链接。 |
| [罕见概率论文代码](https://github.com/alignment-research-center/low-probability-estimation) | 作者实现了 QLD、MHIS、ITGIS、GLD，提供示例 notebook 与数据路径；只读了 README，未运行。 |
| [本科论文第 6 节代码](https://github.com/GabrielDWu/piecewise-constant-objectives) | 分段常数目标优化实验；只读了 README，未运行。 |
| [Mailing List](https://gabrieldwu.com/mailing-list/) | 作者提供的 [Google Groups](https://groups.google.com/g/the-excluded-riddle-mailing-list)更新入口；本次没有加入或提交邮箱。 |

Feed 使用旧域名 `gabrieldwu.github.io`，文章链接中还有双斜杠，而用户给的是自定义域名 `gabrieldwu.com`。接入时需要把同篇文章去重。feed 层的 `updated` 是 2026-01-28，但最新条目的 `published` 是 2025-10-13，不能把构建时间当成新文章时间。单次可读取也不等于已经验收稳定自动采集。

## 先读什么与继续查什么

建议先读随机游走文章，体验作者怎样通过换表示解决问题；再读自回归文章，练习写清假设和反例边界；然后进入 ARC 的罕见事件解释与 ICLR 论文。对模型训练和监控更感兴趣时，可以先读 Confessions 的原文和 2026 年跟进；DPE 论文与随机乘积笔记适合留作深读。

研究关系可从 Jacob Hilton、Sitan Chen、Boaz Barak 等已核对的合作或指导关系继续探索。这里的 ARC 指 Alignment Research Center，和 ARC Prize／ARC-AGI 不同；Gabriel Wu 与同篇文章中的 Wilson Wu 也不是同一个人。论文致谢中的名字不能自动记为共同作者。

与前面的 LeCun 档案，可以形成一个有用的主题对照：一条线学习用于预测和规划的表示，另一条线追问系统的计算假设、罕见错误和可监控性。这是阅读上的关联，本次没有发现两人的直接合作证据。

一个小型学习方案是先查看 ARC 示例 notebook，固定一个小模型、目标 token 和合成输入分布，比较等成本下朴素采样与重要性采样的误差、置信区间和有效样本量。执行前还需明确模型、数据与算力；本次未安装研究代码、下载模型或启动实验。

后续最有价值的核查是完整读 DPE 的方法与局限、读 ARC 的半空间详细笔记，以及持续比较模型自报与外部证据是否一致。如果未来方法只在狭窄评判器上提高分数，或输入分布一变估计就失准，就需要收缩其可靠性判断。

## 登记与阅读边界

本次新增一个人物记录和 10 个来源候选，并保留原始链接与访问轨迹。候选尚未晋级为运行库正式订阅，也未改变首次 Source Atlas 的 100 个批量候选统计。本机分析记录位于 `artifacts/runs/2026-11-02/person_gabriel_wu_manual_20261102/`。
