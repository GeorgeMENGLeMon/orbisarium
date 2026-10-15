# Legacy Knowledge Recovery

## Start With Recovered Research

2026-10-15: [Product decision evolution and engineering playbooks](architecture-decisions.md)
now connect the recovered findings to the current Lean Core. A private, short
continuation guide is at `artifacts/recovery/lean-core-v01/research-continuity.private.zh.md`;
it is not a new knowledge database or a canonical claim import.

The earlier eight entries are engineering lessons, not a sufficient research
recovery deliverable. [V0.2 research sample](research-sample-v0.2.md) now leads to
three public-reference mechanism summaries and a **private local five-item digest**,
source reading companions and two restored Briefs. Private question text and
personal research proposals are not in Git. The new [public source index](research-sample-v0.2.json)
is separate from the engineering index below; neither is a canonical Library import.

核查日期：2026-10-13。这里是旧系统知识的导读，不是新 Library 的批量导入。

## 先看什么

1. [存储与恢复报告](../../operations/storage-and-legacy-recovery-v0.1.md)：空间主要花在哪里，哪些能优先处理。
2. [研究发现与边界](research-findings.md)：历史结果里哪些值得继续，哪些只是模型解释或测试。
3. [Collector 经验](collector-lessons.md)：来源失败、失效路径、身份和版本怎样影响恢复。
4. [可复用资产](reusable-assets.md)：以后实现时直接从哪些已有代码开始。

[机器可读索引](index.json)给每个条目一个稳定 ID，记录出处、记录 ID、
时间依据、解释类型和限制。它不是 domain schema，也没有写入当前数据库。

## 实际检查范围

- 当前工程及原 `getinformation-codex`，两个旧工作树，Azure 退出目录、
  `_safety` 和受保护的本地 Workbench；没有扫描其他项目或个人文件。
- 重新将 `getinformation.pgdump` 恢复到隔离 PostgreSQL 18，142 张表的
  行数逐项匹配历史源端回执。临时服务器已关闭，其临时集群已移除。
- 该 dump 有 26,145 份旧文档、97 个分析产物、17 个 dossier、16 个问题、
  19 个假设、106 次实验、104 个评估和 80 个报告输出。这些是**记录数量**，
  不是验证过的论文、发现或成功实验数量。
- 另一个旧本地 SQLite 有 4,946 份文档、200 个分析产物、646 次实验记录。
  它不是 Azure dump 的可删除副本。Azure SQLite 历史回执的 26,079 份文档
  也不等于 PostgreSQL 的 26,145 份；本轮未找到已展开的那份 SQLite。
- 新恢复保留了全部 16 个问题的本地索引，但它们都属于 `private` dossier；
  正文和记录 ID 不上传 GitHub。公开索引只收录 12 个公开 dossier 中的
  代表性测试案例及工程经验；没有把私有问题改写成公开内容。

## 怎么理解这些材料

**恢复成功**证明文件能读、数据库能恢复，不证明旧结论正确。
`answered`、`passed`、`research_outcome` 是旧记录的标签，不能自动成为今天
的核验结果。原件、实验条件和出处缺失时，仍需重新审查。

本轮没有完整复核所有 97 个分析、104 个评估或全部 26,145 份正文，也没有
比较所有历史归档的每个成员。源码、两份数据库摘要、迁移预览和代表案例
已经检查；其余保持有出处的历史资料，不宣称全面科研验收。

## 本机私有入口

精细文件清单、重复组、数据库恢复与迁移预览位于当前工程的
`artifacts/recovery/storage-legacy-v01/`，被 Git 忽略。关键文件：

- `measurement.json`、`audit-details.json`：只读空间测量与窄范围重复证明。
- `legacy-restored-probe-complete.json`：重新恢复的表计数、私有问题和公开案例。
- `legacy-dossier-dry-run.json`、`legacy-document-dry-run.json`：**未应用**的迁移预览。
- `collector-simulation.json`：单独标记 SYNTHETIC 的离线策略示例。

GitHub 只保存这套精简导读、索引和小型离线工具；没有备份、凭证、数据库、
私有问题正文或下载的文章。原历史材料没有删除、移动或批量导入。
