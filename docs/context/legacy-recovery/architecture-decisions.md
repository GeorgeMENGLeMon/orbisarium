# Recovered Architecture Decisions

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
