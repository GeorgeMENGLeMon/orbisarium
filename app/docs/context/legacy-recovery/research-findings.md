# Recovered Research Findings

## 找回了资料，不是自动找回了可信结论

Azure dump 中的 97 个分析产物、19 个假设、106 次实验和 104 个评估，说明
历史系统确实留下了研究过程。它们的状态、来源事件 ID 和创建时间已经
恢复到本机私有索引，便于以后按问题挑选，而不是重新跑全部旧管线。

但这些数字没有回答“结论是否正确”。本轮没有逐条重读原论文、重新执行
实验或补齐原始来源，所以不会把旧模型输出叫作已验证事实。

## 最有价值的一个纠错案例

公开 dossier `dossier_0e093fbc1e09444a832388329058d8ea` 的标题是
`1-day typed-provenance replay canary`，maturity 为 `experiment_canary`，
status 为 `candidate`；其版本 11 的最后更新时间是 2026-07-29。

历史库中另有同类 `evidence_integrity_accuracy` 评估记录，把 0.25 和 1.0
当作 baseline/candidate 分数，并贴上 `research_outcome` 标签。然而列出的
workload 是完整证据、缺 URL、hash 不匹配、未绑定 evidence ID 四类审计情形。
这类量测能帮助检查实现，不足以证明某个领域的方法、模型或研究假设有效。

**借鉴：**完整保留这个测试、量测与反例，作为工程质量案例；后续要保存
真正的研究结论，需另核任务数据、baseline/treatment、领域指标、假设绑定、
可证伪条件和执行制品。本轮不重分类原数据库，也不声称重新复现了该结果。

出处见 [index.json](index.json) 的 `legacy-provenance-canary`。本文关于标签和
workload 的描述来自重新恢复的记录；“不足以证明领域收益”是本轮的审查判断。

## 私有问题怎样继续使用

16 个旧问题的状态中有 `answered`，但它们都属于私有 dossier；本轮仅在
忽略目录中保留 question ID、dossier、原始问题、状态、版本、evidence ID
和记录时间，不上传正文，不自动填充当前 ResearchQuestionView。

未来选择一个问题时，应依次确认其原件、版本和 evidence refs 能取回，再
看旧答案的支持/反对材料。不完整的答案仍是历史解释，不是可靠回答。

## 暂不下结论的部分

旧领域执行请求中仍有 `blocked` 记录，另有很多 `planned` 实验。计划数与
执行数不同；`executed_passed` 也不自动意味着有领域研究贡献。没有核对
domain-specific dataset 和原始制品的项目，继续保留为历史待查线索。
