# 信息源 Library：从对象到研究网络

这份地图回答的是“谁值得长期关注、从哪里开始读、他们之间有什么关系”。它不是日报，也不是采集成功清单。当前目录有 **100 个对象记录**：40 个已核对身份并核读至少一项具体论文、代码或技术文章的精核档案，60 个仅确认了公开身份入口的候选。所有 100 个对象的 **自动采集状态均为未验证**。核读深度因材料而异，有的读到技术正文，有的只核读论文摘要；均不表示复现或独立验证了效果。

## 先认识这十个

1. [Tri Dao](researchers.md#tri-dao)：从 FlashAttention-3 看模型结构如何受 GPU 数据移动制约。
2. [Danqi Chen](researchers.md#danqi-chen)：BRIGHT 让“研究搜索需要推理”变成可检验的问题。
3. [Zhiyuan Liu](researchers.md#zhiyuan-liu)：补足中文 NLP 和开放模型生态，不能只看英文 X。
4. [Thinking Machines Lab](neo-labs.md#thinking-machines-lab)：把训练方法写成可读的技术解释，但需区分作者实验与独立复核。
5. [Goodfire](neo-labs.md#goodfire)：解释性特征能否反馈到训练，而不只用于事后解说。
6. [NVIDIA GEAR](big-lab-teams.md#nvidia-gear)：从世界模型、视频数据到机器人策略的具体团队。
7. [ETH Zurich SPCL](university-groups.md#eth-zurich-spcl)：AI Infra 背后的并行计算与数据流设计。
8. [Tsinghua NLP](university-groups.md#tsinghua-nlp-and-social-humanistic-computing-lab)：中文 Agent 与语言模型的具体课题组。
9. [NUS WING](university-groups.md#nus-wing)：检索、事实核查与学术阅读界面的直接参考。
10. [Epoch AI](independent-evaluation.md#epoch-ai)：为算力和前沿进展提供数据口径，不依赖发布会叙事。

## 按问题进入

| 你在追问什么 | 从哪里读 |
| --- | --- |
| 哪些作者能解释论文背后的方法和局限？ | [研究者与技术作者](researchers.md) |
| 哪些新团队有可检查的独特技术路线？ | [Neo / 独立 Lab](neo-labs.md) |
| 大公司内部到底哪个团队在做事？ | [Big Lab 具体团队](big-lab-teams.md) |
| 哪个课题组有研究、课程、Seminar 或招生入口？ | [大学具体课题组](university-groups.md) |
| 谁提供不依赖模型开发者自述的比较或反证？ | [独立评测与交流入口](independent-evaluation.md) |
| 想拓展全名单而不一次读完？ | [60 个候选索引](candidates.md) 与 [JSONL 目录](catalog.jsonl) |

AI 是主线，但目录有意识地纳入系统、算法、HCI、安全、数据库和科学应用；人物、团队、项目、论文与讨论的关系，比追踪一批机构首页更重要。这里的“关系”是研究发现路径，不是自动写入运行库的事实边。

## 核验口径

- **精核**：官方身份入口加至少一个具体原始制品。导读说明所读内容、价值及边界。论文条目的核读有些止于摘要，尚未做全文方法学审查；不称作实验复现。
- **候选**：至少有可指向对象的公开身份页或官方名册；代表研究、当前所属、公开频道和可接入性尚待逐项验证。共享名册 URL 不是重复身份，亦不是独立证据。
- **经典/低频**：重要的旧论文或不频繁更新的实验室保留，但不作为“今日活跃”的证据。
- **自动采集**：100 条均为 `unverified`。能人工打开，不等于机器人能稳定采集；缺失 X、RSS 或招聘页绝不补造。
- **日期**：`checked_on` 是本轮目录整理日期，不是来源最近更新日。`last_visible_update` 暂无可靠核查时保留空值，不能据此推断来源活跃或停更。
- **独立性**：同一作者与其课题组可链接同一论文，但这只是一份制品。机构多页面也不是独立交叉证据。

大学发现把 [CSRankings FAQ](https://csrankings.org/faq) 当方法说明，只按全球、2021–2025 完整年度及相关学科观察，2026 新成果另查。排名统计顶会论文并有学科/会议口径限制，不证明课题组质量、招生名额或研究适配度。本目录没有复制排名数据库；榜单外但有具体成果的团队同样保留。

## 与现有系统的边界

基线是当前 `config/people-registry.yaml` 的 18 行（其中 DAIR.AI 是误归到人物表的组织，待修正映射）及 `config/source-universe.yaml` 的 136 个去重种子 URL。这两个数字是**记录/URL**，不是可相加的人物与 Lab 数。已在种子中的 OpenAI、Anthropic、DeepMind、Meta、Microsoft Research、NVIDIA Research、MIT HAN、METR、FAI Seminar、Sakana、Kyutai、World Labs 等总入口不作为新实体重复计数；下钻的具体团队可作新的子对象。FAI Seminar 是已有交流入口，本轮不另造一条。

本轮提出 100 个待接入对象（精核 40、待核 60），其中精核分布为研究者 15、Neo/独立 Lab 8、Big Lab 子团队 5、大学课题组 8、独立评测入口 4；精核条目记录了 91 个非空候选渠道链接，但**没有一个新增渠道被标成已采集**。与原始名册及种子源做精确名称、规范化网址比较，没有发现完全相同的对象需要合并；实际实体合并仍需运行库 ID 复核。本目录内部没有重复 ID 或名称。五个网址被多个对象引用，是官方名册、负责人兼团队页或父子组织共用入口，见目录中的发现路径；它们不是五次独立佐证。旧分类错误只记录，不修改原配置。

目录的 `id` 是稳定的待映射键，并非已写入 `entities` 的运行 ID。将来转换时，先把对象的 `name/kind/identity_url` 对照现有实体和父子关系；再把每个实际频道分别转换为 `SourceCandidate` 的 `display_name/source_type/canonical_url`。这里的 `kind` 是人物或团队等**对象类型**，不能直接当作 `source_type`（网页、论文、X 等**来源类型**）。`identity_url` 只是身份线索，不能充当 `identity_evidence` 的独立交叉核验；`channels` 是候选渠道，不能充当 `capture_receipts`。未触碰采集、数据库、API、定时器或云资源。

## 下一批可接入性调查

优先调查：[Tri Dao](researchers.md#tri-dao) 的公开博客与论文页、[ETH SPCL](university-groups.md#eth-zurich-spcl) 的项目/出版物页、[NUS WING](university-groups.md#nus-wing) 的项目页、[Thinking Machines Lab](neo-labs.md#thinking-machines-lab) 的技术博客、[Epoch AI](independent-evaluation.md#epoch-ai) 的出版物页。这些页面研究价值高、公开入口明确，但仍须单独测试发布时间、RSS/API、robots、变更检测与去重。X、登录墙、动态招聘及招生页面不应作为唯一入口；优先找官方文章、论文、代码和公开活动页。任何接入都要另立实施与回滚验收，本轮不执行。

## 维护

权威机器目录只有 [catalog.jsonl](catalog.jsonl)。新增记录先查原人物表、来源宇宙和本目录 ID/URL，再说明比已有来源多出的视角；精核晋级必须补原始制品、所属关系出处与自动采集试验的独立回执。核查日期记录在条目中，之后的动态变化不自动沿用。首次整理：2026-09-24。

研究方法和系统设计参考仍在上级 [研究参考库](../README.md)，不要与追踪对象目录混成一个“全部必读”列表。
