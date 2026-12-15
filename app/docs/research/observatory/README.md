# Observatory + Library · Cloud 开发交接包

本目录为云端 Coding Agent（Cloud）提供自包含、已脱敏的 **Observatory + Library** 研究素材与公开元数据基线，使云端无需访问本机 `~/.local/share/getinformation/` 即可继续推进 Observatory + Library 研发与自动化测试。

## 目录清单

| 文件 | 内容 | 用途 |
| --- | --- | --- |
| [handoff-2026-12-02.md](handoff-2026-12-02.md) | 原 `Observatory-Handoff.md` 完整副本（2026-08-04 至 2026-12-02 共 11 轮实质性回复） | 定义 Observatory 5 项核心验收方向（同名消歧、可解释研究关系、发现/采集/核验状态分离、周报事件去重与日期拆分、证据/反例演示样本）及全部研究正文 |
| [issue-01-2026-11-23.md](issue-01-2026-11-23.md) | Orbisarium 观察简报 第一期（2026-11-23 至 11-29）独立稿 | 作为 Observatory 周报/事件去重/反例与覆盖盲区 UI 的固定参考样本（未执行文末建议的 PR 回放） |
| [local-public-snapshot.json](local-public-snapshot.json) | 本机工作库只读导出的**纯公开元数据快照**（140 实体、70 信源、10 条 `event_entities`、123 条公开文章元数据与指纹、8 个初始关注档案） | 供 Cloud 构造真实实体 ID、消歧 fixture、关系边与 Library 单元测试 |
| [../source-atlas/](../source-atlas/README.md) | 100 条机读对象目录（`catalog.jsonl`）+ **11 篇人物/机构深研档案**（新增 [song-han.md](../source-atlas/song-han.md) 与 [yang-gao.md](../source-atlas/yang-gao.md)，连同既有 9 篇） | 已通过 `workspace_reading_stream.py` 自动投影为 Library 档案与 Reader 可读报告 |

## 安全与隐私排除边界（严格遵守）

本交接包在生成与入库前已做确定性过滤，**严禁将下列本地内容补入 Git 仓库**：

- 全部 28 条 `privacy_scope="private"` / `historical_recovery` 本机私有恢复记录；
- 全部第三方抓取原文正文（`data/source-objects/**/clean.md`）——快照中仅保留公开 URL、SHA-256 指纹与字节数，不再分发第三方受版权保护全文；
- 全部本机 `.sqlite` / `.db` 二进制库、`.env.local`、密钥、`auth.json`、CLIProxyAPI 备份与 `/Users/...` 本机路径。

## 给 Cloud 接手者的建议顺序

遵循 [handoff-2026-12-02.md](handoff-2026-12-02.md) 的工程约束，先为以下 4 条各建最小可回归 fixture，再改数据层与 UI：

1. **同名消歧**：`姚顺宇 (alfredyao)` vs `姚顺雨 (ysymyth)` 独立身份、独立论文与带日期/出处的机构简介；
2. **可解释研究关系**：区分 `thematic_contrast`（高阳 ATM/General Flow ↔ Yann LeCun JEPA）、`talk_host`（Dayi Fan ↔ Julian Shun）与 `co_author` / `official_source`，边上保留出处与推断标签；
3. **来源状态三分离**：分别建模 `source_role`（博客/机构页/Atom/讲座/提取器）、`capture_status`（`unverified` / `rss_verified` / `rate_limited` / `manual_only`）与 `verification_status`；
4. **周报事件去重与日期拆分**：区分 `event_date`、`published_date`、`verified_date`，以 [issue-01-2026-11-23.md](issue-01-2026-11-23.md) 的 E1–E6 与“自动修复 vs 自动批准”反例问题作为固定演示与测试样本（不得标注“已跑通过 PR 回放”）。
