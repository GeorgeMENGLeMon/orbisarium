# 挑选与评测

一个例子能区分四种决策。你搜索一篇论文，系统要先找对版本。十家媒体转述了它，选读应该让出位置给原始评测。原始评测和论文的条件不同，调查要找能够解释差异的材料。只有差异影响了你正在做的决定，才考虑提醒。

## 当前实现与候选方法

以下代码路径以 `app/src/getinfo/` 为根。候选方法均未接入默认产品。

| 决策 | 可复用实现 | 下一组可比较的方法 | 怎样评判 |
| --- | --- | --- | --- |
| 按线索找资料 | `workbench/stream_tools.py` 的 StreamSearchTool。已有字段加权、中文双字、日期与歧义处理。 | [SQLite FTS5](https://www.sqlite.org/fts5.html) 先在隔离索引中比较 BM25。保留中文双字基准，单独测一两个字的人名、缩写与混合文本。拼写候选可试 [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz)，禁止按相似度直接合并身份。 | 正确版本 Recall@10、首个正确结果排名、错误直达率、歧义时是否要求选择、p95 延迟。 |
| 此刻先读哪几篇 | `workbench/kernel_scoring.py` 的 score_stream_items。观察独立性、相关性、分歧提示、桥接和代价。API 的 probability 是固定权重分数，不能解释成已校准的概率。 | 先按来源链识别转载，再用 [MMR](https://www.cs.cmu.edu/afs/cs/Web/People/jgc/publication/MMR_DiversityBased_Reranking_SIGIR_1998.pdf) 对前 K 条做相关性与冗余权衡。基线相似度用 [TF-IDF](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html)。多个独立检索排序都有增益时再试 [RRF](https://www.elastic.co/docs/reference/elasticsearch/rest-apis/reciprocal-rank-fusion)。 | 有分级人工标注后算 [nDCG@10](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.ndcg_score.html)，另报同一事件重复占位数、独立来源覆盖和反例保留率。 |
| 下一步调查什么、何时停 | `investigation/planner.py`、`evidence_gain.py`、`loop.py`。可查 QuestionPlanner、calculate_evidence_gain、InvestigationLoop 与回执。当前阅读入口是否调用要单独验证。 | 比较“继续搜相同关键词”和“找能排除一个竞争解释的材料”。用新增证据、独立来源、未决矛盾及成本决定继续、暂停或请求审核。重复转述不能消除矛盾。 | 固定工具步数和成本，对照每步新增可核验证据、无增益重复率、错误停止率，以及是否保留重启条件。 |
| 是否打扰用户 | 现有 reheatCandidate 表示可重看。 | 先离线回放旧问题的重启条件，比较仅记入待阅和提示建议。记录什么条件改变、影响哪个决定、何时失效。 | 用户标注“值得现在看”的比例、错过的关键期限、每周打扰次数。未标注前只报案例，不自动开启提醒。 |

### 第一个可复现实验

1. 使用 `app/docs/research/observatory/` 的 Issue 1 和 Source Atlas 构造小型固定题集。包含同名异人、论文与同源报道、作者声明与独立反例、旧判断出现新版本、无发布日期和无答案。用 `app/tests/test_stream_tools.py` 与 `app/tests/investigation/test_evidence_gain.py` 的现有例子检查边界。对每题分别记录“可直接打开的版本”“需用户区分的候选”和“何种材料会改变判断”。
2. 按观察时间切分，只向每次回放提供当时已可见的版本。同一事件的转载保留在同一组。先跑现有排序，再只改变去重，再只增加 MMR。记录每题前后变化和被挤掉的反例。标题相似本身不足以证明来源相同。
3. 本轮 publicItems 中 123 条均带版本，101 条缺 publishedAt，13 条缺 sourceId。现有 Kernel 给缺日期项分配 30 天年龄。把这一项与“日期未知，单独报告”对照，不能把 capturedAt 当发布日期。快照无正文或逐题相关性标签，只能做元数据检查，不能据此声称全文召回或用户偏好提升。
4. 真实材料只能在授权范围内本地验证。对比前先固定查询、版本、参考日期和参数。记录在同等阅读成本下真正改变结论的材料，并保留负结果。

### 可读源码

- [rank_bm25](https://github.com/dorianbrown/rank_bm25) 用作小样本排序公式对照。[BEIR](https://github.com/beir-cellar/beir) 可参考查询、语料、相关性标注的组织方法。
- [Sentence Transformers](https://github.com/huggingface/sentence-transformers) 可在确有跨语种漏召回时研究重排。先量本地推理开销、模型许可和隐私，避免未经允许下载模型或发送向量。
- [NetworkX](https://github.com/networkx/networkx) 可离线研究图结构。图相近只产生调查线索，任职、合作和招募仍按原始证据审核。
