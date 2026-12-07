# Yann LeCun 人物档案与来源地图

Yann LeCun 值得长期追踪的研究问题是：机器怎样从观察中学到对行动有用的世界表示，并用它预测、推理和规划？他的卷积网络、能量模型、自监督学习和 JEPA 工作可以沿着这个问题连接起来。对 Orbisarium 而言，这条线补充了前面高阳档案中的视频学习与机器人控制方向，也提供了一个观察基础研究如何走向独立实验室的案例。

核查日期：2026-11-02。对应现有人物 `person_yann_lecun`，不新建同名实体。相关页面分别承担身份、论文、代码、课程和评论的不同作用。

## 当前身份

他的[个人主页](http://yann.lecun.com/)标注最近更新于 2026-10-25，当前列出 AMI Labs 执行主席与 NYU Jacob T. Schwartz Professor 两项身份。[AMI Labs 官网](https://amilabs.xyz/)将目标写为理解真实世界、保持持久记忆、推理与规划，并强调在抽象表示空间预测世界及行动的后果。这些是机构的研究目标；具体能力应跟随可归属的技术发布核查。

他与 Yoshua Bengio、Geoffrey Hinton 共同获得 **2018 年 ACM 图灵奖**，宣布与颁奖发生于 2019 年。可用 [ACM SIGAI 原始公告](https://sigai.acm.org/main/2019/04/01/472/)核对年份。旧的 Meta 头衔和历史 FAIR 成果应保留时间背景，论文共同署名也不能自动证明当前雇佣关系。

## 研究主线

经典的卷积网络工作解决如何从图像学习有用特征、把识别系统联合训练；能量模型把问题推广为学习一个评价变量是否兼容的函数，再通过优化寻找合适输出。[作者的经典论文目录](http://yann.lecun.com/exdb/publis/index.html)对 1998 年文档识别论文和 2006 年能量学习教程都有具体介绍。

JEPA 把重点放在可预测的抽象表示上。例如，观察一个球运动时，位置、速度与碰撞关系可以支持规划，背景纹理的每个变化未必都需要精确复现。技术上，编码器把观察转为表示，预测器根据上下文或动作预测另一个表示；动作条件世界模型再让规划器比较候选行动序列。

这种目标有一个根本难点：如果所有输入都被编码成同一个常数，预测也可能很容易。因此，**防止表示坍塌**和**证明表示有助于行动**是两个都需要检查的问题。I-JEPA、LeJEPA 和 LeWorldModel 不能只因名字相近就当成完全相同的训练方法。[I-JEPA](https://arxiv.org/abs/2301.08243)｜[LeJEPA](https://arxiv.org/abs/2511.08544)｜[LeWorldModel 方法与局限](https://arxiv.org/html/2603.19312v3)

## 论文阅读地图

| 时间与作品 | 解决的问题 | 阅读时抓住什么 |
| --- | --- | --- |
| 1998 [Gradient-Based Learning Applied to Document Recognition](http://yann.lecun.com/exdb/publis/index.html#lecun-98) | 从图像特征到完整识别系统的联合学习 | 卷积、参数共享与端到端训练怎样连接。此处核读作者目录说明，尚未逐页审读论文。 |
| 2006 [A Tutorial on Energy-Based Learning](http://yann.lecun.com/exdb/publis/index.html#lecun-06) | 用能量函数表达兼容性与推断 | 区分训练能量函数和推断时优化输出。此处核读作者目录说明。 |
| 2022 [A Path Towards Autonomous Machine Intelligence](https://openreview.net/forum?id=BZ5a1r-kVsf) | 自主智能的整体研究路线 | 世界模型、内在目标与层次化表示如何组合。这是立场论文；本次读到作者主页概述，OpenReview 正文遇到验证页。 |
| 2023 [I-JEPA](https://arxiv.org/abs/2301.08243) | 从图像上下文预测目标区域的语义表示 | 预测目标、上下文与目标区域的遮挡策略。它本身不是带动作的机器人控制器。 |
| 2025 [V-JEPA 2](https://arxiv.org/abs/2506.09985) | 从大规模视频学习表示，再连接机器人规划 | 把无动作条件的预训练与带动作条件的 V-JEPA 2-AC 后训练分开读。论文报告了在两个实验室的 Franka 机器人上进行图像目标驱动操作。 |
| 2025 [LeJEPA](https://arxiv.org/abs/2511.08544) | 自监督表示训练的稳定性与简化 | 预测对齐加 SIGReg，后者约束表示分布以避免坍塌。理论结论需连同其假设阅读。 |
| 2025 年首稿与 2026 年修订 [VL-JEPA](https://arxiv.org/abs/2512.10942) | 在视觉语言任务中预测文本的连续表示 | 表示预测和按需文本解码分别做什么；检索、分类与开放文本生成的评估有何不同。 |
| 2026 [LeWorldModel](https://arxiv.org/html/2603.19312v3) | 从像素端到端学习可用于控制的潜在动力学 | 编码器、动作条件预测器、预测误差与高斯正则如何连接；再读短规划时域、离线数据覆盖和动作标签依赖。 |
| 2026 [V-JEPA 2.1](https://arxiv.org/abs/2603.14482) | 增强图像与视频中的细粒度空间和时间表示 | 稠密预测目标、多层自监督及图像视频联合训练怎样改善局部任务。 |

本轮对多数近期论文核读了作者与摘要，并结合官方 README；LeWorldModel 另读了训练流程、部分技术说明和作者局限。表中结果为作者报告，没有独立复现。它不是按 Scholar 引用量生成的排行。

## 相关页面各自适合看什么

| 入口 | 用途与阅读方式 |
| --- | --- |
| [个人主页](http://yann.lecun.com/) | 身份、频道、论文、讲座、课程和历史项目的导航；页面中的不同段落可能有不同年代。 |
| [Google Scholar](https://scholar.google.com/citations?hl=en&user=WLN3QrAAAAAJ) | 发现论文与引用网络；姓名、作者顺序、版本和实际署名回到论文核对。本次没有采集实时引用数。 |
| [OpenReview 作者档案](https://openreview.net/profile?id=~Yann_LeCun1) | 近期投稿和讨论入口；由主页确认链接，访问可能出现浏览器验证。 |
| [经典 Publications](http://yann.lecun.com/exdb/publis/index.html) | 经典论文与历史资料；主页明确称其收录到 2014 年，近期论文应另查。 |
| [AMI Labs](https://amilabs.xyz/) | 当前机构的研究目标、人员入口与后续发布；不能把所有 JEPA 论文都归给 AMI。 |
| [NYU CILVR](https://wp.nyu.edu/cilvr/) | 课题组与学术生态；本次由主页确认入口，直接抓取失败，团队当前成员需进一步核查。 |
| [NYU 深度学习课程](https://atcold.github.io/NYU-DLSP21/) | Yann LeCun 与 Alfredo Canziani 的 2021 年课程；包含视频、幻灯片、实践和笔记。重点选能量模型、联合嵌入、规划控制；保留为历史教学材料。 |
| [讲座幻灯片目录](https://drive.google.com/drive/folders/0BxKBnD5y2M8NUXhZaXBCNXE4QlE?resourcekey=0-WtYv0wV-8DFNsFWfRUcpsw&usp=sharing) | 主页链接的讲座材料，适合比较研究路线随时间的变化；本次未逐个读取文件。 |
| [讲座视频列表](https://www.youtube.com/playlist?list=PL80I41oVxglK--is17UhoHVosOLFEJzKQ) | 主页链接的完整讲座入口；应按日期和讲题选择，视频内容本轮未逐一核读。 |
| [V-JEPA 官方代码](https://github.com/facebookresearch/vjepa2) | 查看 V-JEPA 2、2-AC 与 2.1 的模型、评估和发布说明。 |
| [LeJEPA 作者代码](https://github.com/galilai-group/lejepa) | 从 SIGReg 与最小示例理解稳定训练；是论文链接的项目仓库。 |
| [LeWorldModel 作者代码](https://github.com/lucas-maes/le-wm) | 论文直接链接的控制实验入口；本次仅发现链接，未运行或验证环境。 |
| [I-JEPA 官方历史代码](https://github.com/facebookresearch/ijepa) | 读早期方法与实现；仓库已归档，应作为历史参考。 |
| [简历](https://docs.google.com/document/d/1mtBSxZgie86MAn1Mgoowj92hAwo8wIbCCvY9wwKih2Q/edit?usp=sharing)与[多语言简介](https://docs.google.com/document/d/1liH9utlyETxvywBQAaXWRcK-l-qV9SCFTEVG0QJLktI/edit?usp=sharing) | 本人主页链接的履历入口；本次未逐项核读文档内容。 |

研究动态还可从主页链接的 [Threads](https://www.threads.net/@yannlecun)、[LinkedIn](https://www.linkedin.com/in/yann-lecun/) 和 [Facebook](https://www.facebook.com/yann.lecun)发现，再回到论文、代码或机构原文核实。主页明确说，自 2024 年 12 月起不再在 X 撰写实质性原创内容，但仍会转发、评论和分享外链，所以只追踪 X 会漏掉内容。社交账号与幻灯片等入口在本次主要完成了链接归属核对，不能视为已读完整内容或已稳定采集。

## 与其他人物和团队怎样连接

沿作者列表继续探索时，可以从 Randall Balestriero 进入 LeJEPA 和 LeWorldModel，从 Mido Assran、Adrien Bardes、Nicolas Ballas、Michael Rabbat 进入视频表示与 V-JEPA，从 Lucas Maes、Quentin Le Lidec 进入紧凑世界模型与控制，从 Pascale Fung 进入 VL-JEPA。共同署名是可核查的关系；导师、雇佣和当前 Lab 成员关系需要各自的身份来源。

与高阳的连接是研究问题：高阳的 ATM、General Flow 把视频转换成轨迹或三维流，高阳相关工作更容易从动作监督与机器人迁移切入；LeCun 这条线则适合追问潜在表示、预测目标与规划之间的关系。本轮未建立两人的直接合作关系。可比较的问题是：在相同数据预算、相同机器人和评估条件下，显式轨迹与流、潜在动力学分别保留了什么有助于行动的信息？

## 先读哪几项

1. 先读 2022 年路线论文的作者概述，画出“观察、表示、预测、目标、动作”之间的关系；正文可访问后再补齐具体模块。
2. 读 I-JEPA，弄清预测对象与遮挡设计，再用 NYU 课程补齐能量模型和联合嵌入基础。
3. 并排读 V-JEPA 2 的预训练与 2-AC 后训练，标出视频数据、动作信号与控制器分别在哪一步出现。
4. 读 LeJEPA 与 LeWorldModel，理解防坍塌训练怎样接到动作条件预测；优先检查作者自己的局限。
5. 根据兴趣分支到 V-JEPA 2.1 的细粒度视觉表示，或 VL-JEPA 的按需文本解码。

学习实验可从作者提供的 LeJEPA 最小示例开始：在相同小数据集、模型与训练步数下比较仅预测损失和加入 SIGReg，观察表示方差、有效秩与下游小任务效果。再考虑一个 LeWorldModel 小环境，比较规划时域和离线数据覆盖的影响。这些是待实施方案，本次没有启动模型训练。

## 后续追踪问题

重点跟踪 AMI 是否发布可明确归属的论文、模型或数据，预测表示如何支持更长时域的闭环规划，以及不同场景下的失败恢复。作者主页、机构官网与代码仓库之间的相互引用可以确认来源关系，但不能充当独立实验复核。

一条可检验的判断是：短期进展会继续围绕训练稳定性、细粒度空间表示和动作条件规划展开。如果在相同数据与算力下，长时域控制和环境迁移持续改善，这个判断获得支持；如果提升仅停留在识别分数，或轻微场景变化就使规划失效，就需要收缩“通用世界模型”的判断。[LeWorldModel 作者局限](https://arxiv.org/html/2603.19312v3)为这类检查提供了具体起点。

## 收录记录

已补充现有人物登记，并在来源登记中新增 10 个候选入口。已有主页、Scholar、X 记录保留，不重复计为新人物；新增渠道自动采集均为未验证。人工分析与访问轨迹保存在本机 `artifacts/runs/2026-11-02/person_yann_lecun_manual_20261102/`。这份补充档案不改变首次 Source Atlas 的 100 个新增对象统计，也不表示已写入运行数据库或启用持续追踪。
