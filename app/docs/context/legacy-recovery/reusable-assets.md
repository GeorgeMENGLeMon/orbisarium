# Reusable Assets

| 需求 | 复用入口 | 当前边界 |
| --- | --- | --- |
| 原件/版本/清洁正文 | [SourceDocumentRepository](../../../src/getinfo/source_documents/repository.py) | content-addressed 本地对象，尚无 Blob hydration |
| 阅读、收藏、批注 | [WorkbenchStore](../../../src/getinfo/workbench/store.py) | version/body hash/块/范围绑定，不能只迁 SQLite |
| 研究只读查询与受控工具 | [Application foundation](../application-tool-foundation-v0.1/README.md) | 不由 Agent 直接改 SQL 或自动晋级事实 |
| 旧研究状态接入 | [Dossier migration](../../../scripts/migrate_legacy_research_state.py) | 本次 dry-run：29 个 dossier、6,017 条计划接入、538 条隔离；没有 apply |
| 旧文章接入 | [Document intake](../../../scripts/intake_legacy_source_documents.py) | 3,841 个路径缺口、8 个 hash 冲突，尚不宜批量接入 |
| 原始恢复 inventory | [Recovery manifest](../../../scripts/build_recovery_manifest.py) | 完整 hash/secret exclusion，不用测量表代替 |
| 提出与批准清理 | [Retention plan](../../../scripts/retention_plan.py)、[approval](../../../scripts/create_retention_approval.py) | manifest SHA、指定 action ID、两小时有效批准 |
| 验证与执行 | [Bundle verifier](../../../scripts/verify_recovery_bundle.py)、[executor](../../../scripts/retention_execute.py) | 完整恢复和二次 execute；本轮未执行 |
| 容量保护 | [Storage guard](../../../src/getinfo/runtime/storage_guard.py) | Mac 使用适当 free floor；不套 VPS 单磁盘规则 |
| 来源调度 | archive/dossier `975b3dc` 的 `sources/dispatcher.py` | 先比较移植，禁止复活旧全量实验链 |

本轮新加的 [metadata measurement](../../../scripts/audit_local_storage.py)只测
显式目录，不读取文件内容、不跟随 symlink、不遍历 secret/browser profiles。
它记录 logical bytes 和文件分配块，**不是** recovery manifest、去重真相或
删除许可。APFS 共享 extent、快照和目录元数据使预计大小不等于实际释放量。

以后迁到 SSD/对象存储，先在 SourceDocumentRepository 下做必要适配，不另建
实体、事件或证据系统。文档 ID、version ID、content hash 和原来的 provenance
关系继续保持稳定。正式切换前需验证 Reader、收藏、批注和离线行为。
