# `app/docs/operations/` 现行运维与边界说明

本目录仅保留仍与当前产品边界或运行时代码直接关联的运维文档；2026 年中已退役的 Azure / VPS / PostgreSQL 与旧实验运维记录已统一归档至 [../archive/cloud-vps-ops/](../archive/cloud-vps-ops/)。

| 文件 | 保留原因 |
| --- | --- |
| [automation-registry.md](automation-registry.md) | 定时任务与自动化权限边界登记表（任何新增定时调度前必查；当前默认不启用后台定时器）。 |
| [public-preset-discovery.md](public-preset-discovery.md) | 公开信源预设（`public-presets.json`）发现口径、有界刷新与网络边界说明。 |
| [portable-runtime-runbook.md](portable-runtime-runbook.md) | 本地便携运行时说明（被 `app/src/getinfo/runtime/atlas_handoff.py` 引用）。 |
| [disposable-test-retention-v0.1.md](disposable-test-retention-v0.1.md) | 临时测试产物保留策略（被 `app/scripts/execute_disposable_tests.py` 引用）。 |
| [azure-student-atlas-deployment-report-2026-06-12.md](azure-student-atlas-deployment-report-2026-06-12.md) | 历史部署报告（路径仍被 `app/src/getinfo/runtime/atlas_handoff.py` 引用，按只读历史记录保留）。 |
| [fixtures/collector-recovery-v0.1.json](fixtures/collector-recovery-v0.1.json) | 合成采集恢复夹具数据。 |
