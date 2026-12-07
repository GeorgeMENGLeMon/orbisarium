# Dayi Fan 的并行算法研究与 MIT CSAIL 讲座

这场[MIT CSAIL 讲座](https://www.csail.mit.edu/event/massive-parallelization-irregular-computations-parallel-algorithm-design-and-hardware)提供了一个值得继续关注的研究者入口：**Dayi Fan，范达熠**。他研究并行计算、算法工程与可扩展数据系统，尤其关注图和树等不规则计算怎样在多核 CPU、GPU 上高效执行。

[个人主页](https://dayifan.com/)目前自述为俄亥俄州立大学计算机科学与工程博士生，导师是 Xiaodong Zhang；主页明确写出中文名，并链接 GitHub 身份 Davis-Fan。Julian Shun 是这场 MIT 讲座的 host，不是页面所述的博士导师，也不能据此把讲者记作 MIT 任职人员。

核查日期：2026-11-12。活动日期为 2026-08-31，是过去的讲座介绍，不是近期预告。

## 为什么这个方向值得看

不规则计算的困难往往不是运算数量一个问题。不同节点的任务量可能差很多，访存位置不连续，某些计算还必须等待其他结果；即使有很多处理器，也不一定有足够可同时执行的工作。

例如，在图上搜索时，一个节点可能只有两条边，另一个却有很多边，把节点平均分给线程未必能均衡工作量。这只是理解负载不均的例子；具体论文还需处理各自算法的依赖与正确性。

这条研究线值得学习的共同思路，是先找出和重组计算依赖，再研究同步、内存与硬件映射，而不是直接把顺序代码搬到更多线程上。

## 三项工作分别解决什么

| 工作与原论文 | 研究问题 | 摘要层面的主要思路 |
| --- | --- | --- |
| [X-TED](https://www.vldb.org/pvldb/vol17/p1683-fan.pdf)，2024 | 树编辑距离：通过允许的节点编辑，把一棵树变成另一棵树需要多大代价？ | 从树结构推导动态规划表之间的依赖，将可独立计算的表分批并行处理。 |
| [X-Blossom](https://www.vldb.org/pvldb/vol18/p3339-fan.pdf)，2025 | 一般图最大匹配：在边不共享端点的条件下，尽可能配出更多对。 | 用无递归的形式和路径表示，减少动态收缩等结构依赖，暴露更多增广路搜索并行性。 |
| [X-Wim](https://dayifan.com/assets/papers/p2643-fan.pdf)，2026 | 二分图最大权完美匹配：满足覆盖要求，并使所选边的总权重最大。 | 将 Hungarian 算法中的路径搜索与标号更新解耦，减少协调并支持更多并发搜索。 |

这三类问题不能混称为同一个“匹配算法”：树编辑距离比较层次结构；一般图最大匹配关心配对数量；带权完美匹配还关心权重和覆盖约束。“最大”也不等于仅达到局部无法再加边的“极大”。

前两篇作者是 Dayi Fan、Rubao Lee、Xiaodong Zhang；X-Wim 还包括 Simon Zhang 和 Hanqi Guo。[作者论文目录](https://dayifan.com/publications/)与原论文可互相核对。该目录另列有 RDMA 与 gRPC 的合作工作，说明其研究并不局限于这三种算法。

## 代码与阅读材料

- [X-TED](https://github.com/Davis-Fan/X-TED)：默认分支是 `release_code`，README 明确列出 CPU、GPU 两种版本。
- [X-Blossom](https://github.com/Davis-Fan/X-Blossom)：已核读的说明给出多线程原生代码使用方式，以及 CSR 图输入与匹配结果的含义。
- [X-Wim](https://github.com/Davis-Fan/X-Wim)：已核读的说明使用带权边列表和线程数参数。不能仅凭讲座标题将其写成已核验的 GPU 实现。
- [论文与视频目录](https://dayifan.com/publications/)：三篇论文分别有视频链接；这些链接不等于该 MIT 讲座的完整录播。

研究代码公开并不意味着已完成独立复现。作者报告的加速比涉及不同算法、基线、数据与硬件，不能把几个最大值直接横向比较，更不能解释成在自己的机器上必然获得同样收益。

## 从哪里开始学

若目前偏动态规划与 GPU，可以先选 X-TED：先理解树编辑操作，再读依赖组织，最后对照实现。若更喜欢图算法，先补匹配、增广路与奇环，再读 X-Blossom；X-Wim 还需要 Hungarian 算法和标号的背景。

一个以后可做的小练习，是先对很小的输入写出独立可核对的正确答案，再考虑线程扩展性。匹配有效性、最优目标和输入格式应先于性能检查。此处只是学习建议，没有编译、安装或启动实验。

还有两个相关入口值得保留：Julian Shun 的 [MIT 6.506 Algorithm Engineering](https://jshun.csail.mit.edu/6506-f26/)将算法理论与实现性能结合，是有先修要求的研究型课程；[Fastcode Seminar](https://fastcode.org/events/fastcode-seminar/)则提供性能工程讲座。旧 [MIT Fast Code 页面](https://fast-code.csail.mit.edu/)已明确指向新站，不能把旧列表末尾日期当成整个系列停更，也不能据此认定本次讲座属于该系列。

## 收录范围

人物已加入本地来源列表，关联个人主页、论文目录、主页提供的 Scholar 身份、GitHub、活动页与三个代码仓库。Scholar 的具体论文列表和引用数未直接核读。

本轮读到三篇论文的摘要、首页介绍与署名，以及仓库说明；没有完整审查算法证明、目视核对论文图表、观看视频或复现实验。自动采集未验证，未订阅邮件、创建日历活动或改变运行库状态。
