# FAI Seminar 中文基础 AI 研讨班来源档案

[FAI-Seminar](https://www.fai-seminar.ac.cn/index.html)，全称 International Seminar on Foundational Artificial Intelligence，是以机器学习理论为主、兼有应用研究的线上中文研讨班。它适合从一场研究者讲座进入一个问题，再延伸到讲者、论文、代码和后续工作。

核查日期：2026-11-02。项目已有 `community_fai_seminar` 社区种子与 `src_fai_seminar` 来源，本次补全入口和阅读说明，不重复新建。

## 组织方式与内容

官网列出多位研究者作为组织者，包括滕佳烨、王博涵、温凯越、张博航、马鉴昊等。[基础信息](https://www.fai-seminar.ac.cn/FAI/logistic.html)描述了研究者自荐、贡献者提名和投票确定邀请名单的机制；[讲者须知](https://www.fai-seminar.ac.cn/FAI/speaker.html)建议优先分享近一年完成或正在推进的工作，并提供论文或项目链接。

题目涵盖泛化、优化器、训练动力学、scaling laws、推理、长上下文、生成模型、强化学习和形式化证明。它比通用 AI 资讯更需要线性代数、概率和优化基础；具体门槛仍取决于某场讲座。

常规时间是北京时间周五 10:00–11:00，通常分享 45–60 分钟并交流提问，会议投稿期、会议周与节假日前后会休息。当前可见 2026 年排期最新明确日期为 08-28；这不是网页更新日期，也不能单凭它判断活动停止。要参加下一场，应核对具体公告。[活动手册](https://www.fai-seminar.ac.cn/FAI/logistic.html)｜[往期目录](https://www.fai-seminar.ac.cn/FAI/previous.html)

## 值得从哪些方向进入

| 方向与讲座 | 论文入口 | 阅读时抓住什么 |
| --- | --- | --- |
| 2026-03-13 刘勇，统一理解神经 scaling laws | [Effective Frontiers](https://arxiv.org/abs/2602.02593) | 用长尾模式覆盖解释容量、数据与计算瓶颈；先看它的抽象假设。 |
| 2026-05-08 马鉴昊，Muon 的谱正交化 | [Preconditioning Benefits of Spectral Orthogonalization in Muon](https://arxiv.org/abs/2601.13474) | 预条件效应怎样出现；论文分析简化算法和特定模型，结论范围需保留。 |
| 2026-06-26 刘方辉，Lean 4 与统计学习理论 | [AI4SLT](https://arxiv.org/abs/2602.02285) | 人类设计证明策略、AI 辅助构造证明与形式化检查怎样配合，哪些数学假设因此被明确。 |
| 2026-08-14 孙卓，世界模型中的扩散策略优化 | [Scaling World-Model Reinforcement Learning Through Diffusion Policy Optimization](https://arxiv.org/abs/2605.26282) | 搜索轨迹、策略与价值学习如何衔接，可连接此前 LeCun、高阳的世界模型阅读线。 |

这些条目从官网讲座记录进入，本轮另核读了对应论文摘要和作者名单，没有观看录播、审查完整证明或复现实验。讲者可能是共同作者，不能因为出场分享就自动记作第一作者。

## 与 Frontiers 和 Ahead of AI 的分工

| 来源 | 主要作用 | 合适的阅读方式 |
| --- | --- | --- |
| Frontiers | 学术出版与论文发现 | 按期刊、主题和文章类型检查具体研究证据。 |
| Ahead of AI | 专家筛选、技术解释与实现学习 | 用图解和代码进入主题，再追原论文和参考实现。 |
| FAI Seminar | 研究者分享、问答与研究网络发现 | 带着问题听一场，再回原论文核对，并发现值得继续关注的作者。 |

FAI 的讲者邀请机制属于学术交流选择，不等于期刊同行评审。研究者讲解有助于理解动机和直觉，结论是否成立仍要看假设、证明和实验。相应地，同一篇论文、它的讲座和一篇讲解文章可以互相补充，但不能直接计为三次独立验证。[前两类来源的详细比较](frontiers-and-ahead-of-ai.md)

## 官方渠道怎样用

- [官网首页](https://www.fai-seminar.ac.cn/index.html)与[往期讲座](https://www.fai-seminar.ac.cn/FAI/previous.html)：查题目、讲者、论文与录播链接。个别视频链接在两页显示不同，选定后需逐项确认。
- [Bilibili 官方账号](https://space.bilibili.com/3493277124790919)：官网明确指向的录播入口。直接获取返回 412，本轮未验证播放和字幕。
- 微信公众号“人工智能基础研究”：官网说明关注后回复 FAI 可获取入群方式，临时通知和腾讯会议链接在群内发布。[观众须知](https://www.fai-seminar.ac.cn/FAI/audience.html)
- [Oscholar FAI 官号](https://oscholar.cn/authors/8054)：官网指向的讨论入口，手册说明登录后可进入群聊。本次没有登录或加入。
- [基础信息](https://www.fai-seminar.ac.cn/FAI/logistic.html)与[讲者须知](https://www.fai-seminar.ac.cn/FAI/speaker.html)：理解活动安排、分享要求和社区参与方式。

## 适合我们的收集方式

把一场讲座作为研究入口，保存讲座日期、题目、讲者、对应论文和待解决的问题。遇到值得关注的人，再核对其主页、机构资料与论文署名；讲座当时的学校标签应保留时间，不能直接变成当前任职。

建议先选与当前问题直接相关的一场：训练机制选 scaling laws 或 Muon，形式化证明选 AI4SLT，世界模型选扩散策略优化。先读摘要，写下两三个不理解的问题，再看录播和原文；比按时间把整个目录刷完更容易形成自己的研究积累。

本次已补全现有社区记录中的官方 Bilibili URL、Oscholar 和活动手册入口，保留采集未验证状态。未新增讲者人物、未启用定时器、未加入群聊或启动模型实验。分析和访问轨迹保存在本机 `artifacts/runs/2026-11-02/fai_seminar_manual_20261102/`。
