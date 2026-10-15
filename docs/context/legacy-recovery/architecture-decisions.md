# Recovered Architecture Decisions

## Current Product Decisions And Their Evolution

Reviewed 2026-10-15 against current code, tests, accessible handoff and recovered
source records, not an assumed complete chat archive.

**D1: Independent research state, replaceable investigator.** Earlier plans coupled
daily collection to a large expert/experiment sequence. Execution receipts did not
reliably establish domain research outcomes. The current choice is a small research
workbench: capture, read, investigate, retain questions and candidate opportunities.
Actual GPU experiments move to explicit external workspaces: data, validators,
hardware, cost and interpretation are separate requirements. Keep novelty checks,
counterevidence and falsification; retire the mandatory execution chain. See
[current handoff](../getinformation-chat-handoff.md) and
[the canary correction](research-sample-v0.2.md).

**D2: Continuity is a product record, not native chat memory.** Product run IDs,
source versions, drafts and proposal audits remain independent of a native thread.
Continue requires matching workspace/account/policy/tools, history checkpoints
and latest-lineage ownership. Each run gets fresh limits and audit. Moving a
directory changes scope; use explicit handoff, never silent session creation.
Lean acceptance starts no native session. Code:
[session selection](../../../src/getinfo/discovery/sessions.py),
[tests](../../../tests/test_discovery_sessions.py).

**D3: Opportunity is a revisable hypothesis.** A relation proposal or research
question can be saved without asserting innovation, affiliation or personal fit.
Formal fact/question promotion still requires review; `answered` means an answer
exists, not that the problem is solved. Deep derivations, courses and personal
understanding belong in StudyOS. GetInformation owns source versions, investigation
continuity and links, not a second learning-note system.

## Engineering Playbooks

**P1: SQLite pollers must not become competing writers.** The real pilot exposed
deferred read-to-write upgrade contention while receipts were being saved. Read
projections now use `mode=ro`; writers reserve `BEGIN IMMEDIATE` before journal
reads. Keep transactions short and approval/run links atomic. A busy timeout alone
does not repair a deadlocking upgrade pattern. See
[WorkspaceResearch](../../../src/getinfo/discovery/materials.py) and
[storage regressions](../../../tests/test_discovery_materials.py).

**P2: Packaging must be tested outside the repository.** Editable installs hide
missing SQL resources and accidental imports. The Lean wheel includes schema and
migrations; Workbench loads source/profile/research reads while old control-plane
imports are lazy. PDF and Pillow no longer load on HTML startup. Test installed
code from an unrelated directory, then exercise real versions and annotations,
not just health. See [Lean acceptance](../lean-core-v0.1.md) and
[import-boundary tests](../../../tests/test_lean_core.py).

**P3: A small recovered distinction can be more valuable than a large trace.**
A-SR supports routing distinct feedback but has no local experiment results;
AV-AIVAT separates faster screening from exact certification; the GQA-labelled
canary measures four engineered provenance cases. Preserve those distinctions
and exact source-version pointers. Do not migrate old `research_outcome` labels
as knowledge. [Public summaries](research-sample-v0.2.md) and the private digest
carry evidence and open questions; they do not establish independent replication.

Ownership: this document owns product decisions and engineering lessons;
[Collector lessons](collector-lessons.md) owns source access/version recovery;
[research summaries](research-sample-v0.2.md) own historical interpretations.
The progress file reports implementation, not scientific truth. Raw chat and
private-question text are not copied here.

## 保留什么，不复活什么

旧部署积累了来源覆盖、原文版本、Dossier、研究动作和实验执行的代码。
它们值得作为实现材料，但不等于应该再次部署整条旧 Azure 实验链。
本轮只恢复知识与出处，不重开服务或定时器。

最应继续保留的是三个边界：

- **原文与分析不同。** `SourceDocumentRepository` 用内容 SHA-256 和不可变
  DocumentVersion 保存原件；clean representation 是有版本关系的派生物，
  不能因为已经有 Markdown 就删除唯一原件。
- **记录与真相不同。** Dossier 和旧 `analysis_artifacts` 存有历史解释，
  迁移需隔离、去重和审查，不能直接转为今天的 canonical assertion。
- **备份与可恢复不同。** manifest、成员校验、完整恢复、数据库检查和具体
  审批仍是清理门槛。今天的单个 PostgreSQL restore 不替代整个 runtime 的
  V2 bundle 证明，也不证明存在第二块独立介质。

这些边界复用当前的[冻结模型](../../architecture/research-intelligence-model-v0.1.md)、
[恢复规则](../../operations/runtime-retention.md)和
[对象 Repository](../../../src/getinfo/source_documents/repository.py)，不另造模型。

## 一个容易遗漏的旧实现

当前分支保留 migration 0027 的 `source_dispatch_state`，字段包括 ETag、
Last-Modified、最后成功、失败次数、冷却时间和租约。但真正的
`sources/dispatcher.py` 与 `capture_policy.py` 在 archive/dossier 分支
`975b3dc061577f2ad4c7c80ff0cbb98970700140` 中，不在当前工作分支。

它已经实现抢占租约、活动/失败平滑统计、间隔调整、Retry-After 和失败退避。
因此下一轮应先比较并移植必要部分，而不是把本轮的小模拟器变成第二个
生产 scheduler。旧 dispatcher 的完成分支还会无条件更新返回的 validators；
移植前必须补失败内容不能覆盖有效 ETag/hash 的测试。

出处：该 archive 分支的 `src/getinfo/sources/dispatcher.py`，特别是
`complete` 更新路径；当前 [migration 0027](../../../src/getinfo/storage/migrations/0027_adaptive_source_dispatch.sql)。
这是代码审查发现的风险，不是本轮新发现的线上事故。

## 不能清掉的工程历史

原 `getinformation-codex` 仍有未提交的 registry 和测试修改，并有两个注册
工作树；Azure 退出目录中也有当前仓库的两个注册 archive 工作树。
不能用删除目录的方式“清理旧代码”。先保护独有修改、核对 Git refs 和
恢复点，再走各自的 worktree 退役流程。本轮没有改动这些历史工作树。
