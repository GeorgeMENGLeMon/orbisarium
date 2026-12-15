# Storage and Legacy Recovery V0.1

核查日期：2026-10-13，Asia/Shanghai。范围：GetInformation 工程、旧部署、
备份与受保护的本地 Workbench。**没有删除既有文件、移动正文、修改当前
数据库、恢复调度、调用研究模型或创建云资源。**

## 结论

目前优先处理可重建测试产物，不为节省空间迁移关系型数据库。
保留 Mac + SQLite + 现有内容寻址对象目录；未来首选可独立恢复的外置 SSD，
如确有跨设备需要再增加私有 Blob，且不能把学生账户当唯一备份。

- 开始盘点时本机可用 **31.12 GiB**，Data volume 显示 93% 已用。
- 收尾前复测可用约 **80.0 GiB**；系统空闲空间会动态变化，本轮没有执行
  既有数据清理，不能把差额归为本任务的回收量。
- GetInformation 工程合计 `du` 约 **19.61 GiB**；外部 Workbench 约 61 MiB。
- 六组可重建测试文件候选约 **2.24 GiB**；尚未审批，实际回收 **0 bytes**。
- 窄范围 SHA-256 检查确认 27 组额外字节副本，约 **4.11 MiB**；不是全盘
  去重。大归档、凭证、cookie 和私有浏览器内容未读取或散列。
- **没有证实第二份独立介质/异地主备份。** 可读的旧备份仍应保护。

## 空间分布

下表 `du` 是分配块估计，不是独占 APFS extent。mtime 只是最后修改时间，
本轮不以 access time 判断最近使用。父子目录不能相加。

| 目录/用途 | 大小 | 分类与行动 |
| --- | ---: | --- |
| `_private-backups/azure-exit-20260909` | 6.25 GiB | PROTECTED / ARCHIVE_OFFSITE；唯一性和独立恢复未证实 |
| `getinformation-codex` 整棵旧树 | 6.46 GiB | 混合源码、证据、DB、工作树；禁止整目录清理 |
| `_safety` | 2.98 GiB | PROTECTED；历史恢复归档，不能当重复删除 |
| 当前 repo 的 `output` | 2.41 GiB | 其中约 2.24 GiB 是六组测试候选；含仍需核对的环境 |
| 旧 `.worktrees` | 2.78 GiB | 两个注册工作树，保留独有修改和 refs |
| 旧 `artifacts` | 2.30 GiB | EXTRACT_AND_COMPACT；真实运行证据与测试混合 |
| 当前 `artifacts` | 1.24 GiB | 捕获、prepared Library、Make 参考、运行回执；不可按年龄清空 |
| 旧 `data/runtime.sqlite` | 文件逻辑 891 MiB | PROTECTED；与 Azure/当前 Workbench 数据不同 |
| 当前 repo `webui` | 200 MiB | 大头为依赖；不先拆掉日用/验证环境 |
| 当前 Workbench | 61 MiB | KEEP_ACTIVE；数据库、原件、阅读表示、导入记录 |

Metadata-only 扫描：140,048 个 regular file、2,315 个 symlink、54 个 opaque
受保护目录；无遍历错误。文件逻辑总量 20,526,589,523 bytes，分配块
20,915,310,592 bytes，均不含 opaque 内容与目录元数据。`du` 的工程控制
总量含这些目录的大小，故与扫描数不同。没跟随 symlink，也没递归扫描
其他项目或个人目录；详细路径只在忽略的本机 manifest 中。
最终测量工具使用逐级 no-follow directory descriptors 和 anchored fwalk，
拒绝 `..`，并检测 root 替换；初始大范围快照的数值不是删除 manifest。

文件后缀统计含测试副本：1,060 个 SQLite 约 4.64 GiB 分配块、6,824 个
JSONL 约 932 MiB、1,720 个 HTML 约 347 MiB；图片/PDF 相比大归档与测试 DB
不是主要空间来源。这些统计不代表独有科研资料数量。

## 历史恢复与知识价值

| 资产 | 文件大小/范围 | 本轮证据 | 仍缺什么 |
| --- | --- | --- | --- |
| September private file archive | 4,940,010,182 bytes | 历史完整 listing/selective extraction 回执可读 | 含凭证；不读取、散列或删除；非完整 V2/off-host proof |
| August safety bundle | 3,186,809,562 bytes | 保留其历史恢复回执 | 不能由日期或 gzip hash 判断已被 September 覆盖 |
| July cloud archive | 1,323,588,692 bytes | 历史 cloud size/MD5/SHA 回执可读 | 当前异地副本已不在 Azure；未重做全成员恢复 |
| Azure `getinformation.pgdump` | 105,536,189 bytes | **新隔离恢复成功，142 表 counts 与源端回执逐项一致** | 不等于整个 runtime 已恢复或独立备份成立 |
| `sub2api.pgdump`、globals、private Git bundle | 保留本机 | 仅元数据；未读取 auth/service dump 和凭证值 | 单独保护，不作为普通去重或知识导入对象 |
| Azure SQLite | 历史回执 `af2c00…`，26,079 documents | 历史 integrity/hash receipt 存在 | 本轮未找到展开的 DB；不把旧回执当今日重新验证 |
| 原本地 SQLite | 934,006,784 bytes | quick_check ok；4,946 documents、200 analyses、646 experiments | 旧正文绝对路径与 hash 缺口；不是可删除重复 DB |

最新重新验证的**逻辑恢复点**是 September dump；最新历史退出/迁移回执
为 2026-09-09。本轮重新验证了它，但所有已核对副本仍在同一 Mac，未发现
可确认独立的备份目标。挂载的 `/Volumes/Recovery` 是 internal，不计为
外置备份。两个旧 SQLite 的 freelist 均为零，没有凭空可回收的空闲页收益。

完整 private/safety archive 的展开需求未测定；不能因为压缩包只有几 GiB
就认为全部恢复能装进当前剩余空间。本轮只做有容量预检的单个 PG 恢复，
不复制或展开整套 archive；完整 runtime proof 优先在独立/扩容目标执行。

旧 main、dossier 和 Shunyu 工作树均有未提交内容；其中 dossier 和 Shunyu
还有大量 untracked 文件。部分可能已进入 archive commit，但本轮没有逐个
证明所有修改均被包含。三棵树均保持原样，不能按“旧部署开销”整目录删除。

[Legacy Knowledge Index](../context/legacy-recovery/README.md)提炼了八个条目：
版本保护、canary 误标、公开测试、迁移预览、正文路径、旧 dispatcher、
access/identity 边界及恢复门槛。私有问题全文仍只保存在本机。

## 当前资料保护与迁移预览

受保护的 `~/.local/share/getinformation/workbench/data/runtime.sqlite`：
110 items，111 DocumentVersions，111 representations，1 个 Saved，当前
此库 annotation 数为 0。全部原件/表示存在且 SHA-256 一致，item/version
和 annotation/version orphan 为 0。此计数不是其他数据库或 UI 会话的总量。
DB 与 frozen DTO/design packet hash 在本轮前后核对，保持不变。

旧库 Dossier dry-run：29 个计划 dossier、6,017 条计划接入、3,766 条计划
跳过、538 条隔离、0 失败、0 实际导入。Document dry-run：4,946 条扫描，
1,105 个 payload 找到，1,097 个 hash 可核对，606 重复、491 计划版本，
**3,841 路径缺口、8 hash 冲突**；因此返回非零验收状态，不能整体迁移。
两个命令仅初始化隔离预览库/空 object root；不存在 apply target DB。

## 清理候选与审批

以下大小来自逐文件快照，**仅限非 secret 的 regular 文件**，不包括 opaque
profile/secret 子树和 symlink。不允许对这些父目录直接 `rm -rf`。

| 候选 ID / 当前 repo 内路径 | 分配块 bytes | 用途/恢复途径 | 状态 |
| --- | ---: | --- | --- |
| T1 `output/application-foundation-final-pytest/` | 2,237,157,376 | 旧全套 pytest 临时 DB/运行；从固定代码和测试重建 | REGENERABLE；先完善 fixture-scope manifest，不自动降级 runtime_state 保护 |
| T2 `output/pytest-research-regression-oct08/` | 63,426,560 | 研究回归测试输出；固定 ref 重跑相关测试 | REGENERABLE，待完整 file allowlist/proof |
| T3 `output/pytest-cpa-checkpoint-oct08/` | 28,110,848 | deterministic CPA 测试，不需 live auth | REGENERABLE，待审批 |
| T4 `output/pytest-cpa-sse-final-oct08/` | 28,110,848 | buffered SSE fixtures | REGENERABLE，待审批 |
| T5 `output/pytest-cpa-sse-green-oct08/` | 28,110,848 | 同一套测试的历史输出，不宣称字节相同 | REGENERABLE，待审批 |
| T6 `output/pytest-research-reads-oct08/` | 18,530,304 | 只读 API fixture DB | REGENERABLE，待审批 |

合计 **2,403,446,784 bytes**。另有约 177 MiB 的两个 Python 环境和约
200 MiB 前端依赖/构建目录可重建，但需先确认运行依赖；不是第一批清理对象。
确认的 4.11 MiB 副本主要是 Collector final/replay archive 和选定媒体，完整
组列表在本机。保留 final 原始证据和 replay 证明，不把 duplicate 当无引用。

这些不是 executor 可直接使用的 action IDs，也不是审批回执。最大的 T1
在当前 retention 分类中不一定自动被识别为 ephemeral；需要保留原分类，
增加有来源的 fixture-scope 复核，再进入**原有** planner，而不是修改 JSON
绕过保护。之后仍需 complete manifest -> V2 bundle/full restore proof ->
具体 action IDs、manifest SHA 和两小时审批 -> 二次 execute。测试证明可
再生也不授权删除数据库、唯一证据、profile 或 credentials。

当前批准回收为 0。进一步外置归档的**迁移上限候选**约 9.2 GiB（Azure
退出目录 + `_safety`），不是已经安全可删除的 9.2 GiB：私有 archive 含
凭证、不同日期状态和独有材料，需分别审批、加密保护、独立复制与恢复。
已知必须保护的备份、旧 DB 和 Workbench 合计至少约 10 GiB；无法给出
全范围“唯一内容”精确总量，opaque、归档成员及 APFS 共享块未完整比较。

审阅标签不覆盖原 retention_class：KEEP_ACTIVE 是当前数据；EXTRACT_AND_COMPACT
是旧知识/回执；ARCHIVE_OFFSITE 是待独立保存的备份；REGENERABLE 是测试/
依赖；DUPLICATE_VERIFIED 仅表示所测字节相同；QUARANTINE_UNKNOWN 包括
缺路径/hash 冲突；PROTECTED 包括凭证、profile、唯一状态与被引证据。

## Azure 可行性与费用

只读实测：Azure for Students，Enabled，spending limit On，资源列表 **0**，
没有后续分页。没有调整限额、续订、PAYG、资源注册或创建资源。余额查询
未取得可用数据（subscription balance route 404，旧 credit route 也未成功）；
**当前 credit 和到期日未知**，不能把账户 Enabled 当作余额/首年额度仍充足。
历史账单不发布到 GitHub，也不当作今日余额；历史已产生费用仍可能入账。

学生 $100 是首 12 个月 credit，不是月月重发。
[官方 offer](https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0170p/)
SQL free offer 提供每库 100,000 vCore-seconds/月和 32 GB data/backup，最多
10 个；vCore 用量重置，32 GB 不是每月新加容量。选用完暂停；付费继续不可
逆，Starter 不兼容。本订阅类型不是 Starter，但尚未验证账户的 Apply Offer。
[SQL offer](https://learn.microsoft.com/en-us/azure/azure-sql/database/free-offer?view=azuresql)、
[FAQ](https://learn.microsoft.com/en-us/azure/azure-sql/database/free-offer-faq?view=azuresql)

学生服务页列 PostgreSQL 首年 B1MS 750 小时/月及 32 GB storage/backup；
本次页面中未找到 Blob 专属免费额度。本订阅的免费储存用量、首年剩余期限
和已用配额均未确认，估算**不扣免费量**，不沿用旧“5 GB 免费”的假设。
[学生服务](https://azure.microsoft.com/en-us/free/students/)
SQL Server 与当前 SQLite/PostgreSQL 不同，不能为这项额度引入第三套实现。

East US、USD、General Block Blob v2、LRS、第一容量档官方零售 API，本轮
重新查询；不是用户账单、不是税后报价，也不保证其他地区同价。
[Retail Prices API](https://prices.azure.com/api/retail/prices)、
[API 说明](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices)

| tier | USD/计费 GB/月 | 20 GB 月/年 | 50 GB 月/年 | 100 GB 月/年 | 250 GB 月/年 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hot | 0.0208 | 0.416 / 4.992 | 1.04 / 12.48 | 2.08 / 24.96 | 5.20 / 62.40 |
| Cool | 0.0152 | 0.304 / 3.648 | 0.76 / 9.12 | 1.52 / 18.24 | 3.80 / 45.60 |
| Cold | 0.0036 | 0.072 / 0.864 | 0.18 / 2.16 | 0.36 / 4.32 | 0.90 / 10.80 |
| Archive | 0.00099 | 0.0198 / 0.2376 | 0.0495 / 0.594 | 0.099 / 1.188 | 0.2475 / 2.97 |

这是容量费，不含读写、取回、egress、soft-delete/version 增长和恢复副本。
Hot 每 10k 写/读约 $0.05/$0.004；Cool 取回 $0.01/GB、Cold $0.03/GB、
Archive 标准取回 $0.02/GB、10k 读 $5；优先取回明显更贵。
20 GB Hot + 每月 10k 写/读约 **$0.47/月，$5.64/年**，另加适用 egress。

Cool/Cold/Archive 最低计费保留 30/90/180 天；Archive 离线，通常需先恢复，
可能长达 15 小时。soft-delete 数据继续计费。低成本储存不等于低成本读取。
[访问层级](https://learn.microsoft.com/en-us/azure/storage/blobs/access-tiers-overview)、
[Soft delete](https://learn.microsoft.com/en-us/azure/storage/blobs/soft-delete-blob-overview)
互联网出站前 100 GB/月一般免费，North America 下一档 $0.087/GB；与 retrieval
分开计算。跨区流量另算。[Bandwidth](https://azure.microsoft.com/en-us/pricing/details/bandwidth/)

选择对比：A 本地有界对象缓存无新增云费；B SSD 无月度云费，硬件成本未
报价；C Blob 有上述容量/操作费且订阅风险；**D SSD/独立备份 + 可选 Blob**
更可靠；E PostgreSQL 留给多写者/跨设备需求，账户免费资格未证实；F SQL
free offer 可作另项 PoC，不是本系统的空间方案。今天不创建任何一种资源。

## 最小存储增量计划

1. 先给现有 object root 加可验证的本地/SSD location resolution；不改
   DocumentVersion、evidence ID、canonical URL 或内容 hash。
2. 再在 Repository 下面评估可选 Blob adapter。object key 沿用 SHA 路径，
   DB 不存 SAS/token；凭证独立保管。不能仅修改绝对根路径而移动证据。
3. hydrate 进入临时文件 -> 校验原 SHA -> atomic admit -> Reader；错误、
   unavailable、offline/not-cached 必须可区分，不伪装成空正文。
4. 仅清退**已证实可恢复**且未 pin/annotation/evidence 引用的 cache；唯一
   原件不因 TTL 到期丢失。恢复测试覆盖 original + representation + DB +
   annotations/body-hash/ranges，失败时保持旧 location。
5. 加可观测 budget 和 manifest proposal；用户批准后迁一个小型公开子集，
   Reader/批注/引用通过再扩大。**本轮未实现存储适配或移动对象。**

## 候选 retention budget

数值用于后续本机试点，不修改当前配置，不套用 VPS 的 75%/单磁盘规则。
使用已有 Storage Guard，建议 soft free floor 15 GiB、hard floor 10 GiB。
触底停止大写入并提出原有 retention proposal，绝不自动删除唯一内容。

| 类别 | 候选本地预算/期限 | 保护条件 |
| --- | --- | --- |
| Metadata/SQLite | 1 GiB 预警，长期 | DB-aware backup；不 TTL 删除事实/批注 |
| 原件 | 热工作集 2 GiB，冷内容另定 | 可恢复原件 + hash；未归档不淘汰 |
| clean Markdown | 1 GiB；未引用按需重建 | cleaner version、anchor、原件必须保留 |
| pin/annotation/evidence | 长期；超预算归档提案 | 不因日期/缓存配额删除 |
| 未选媒体 | URL/尺寸元数据优先；缩略图 256 MiB | 不全量下载视频；必要图像不视为垃圾 |
| cache | 2 GiB，按需/LRU 候选 | 唯一原件不得标作可丢 cache |
| browser captures | 256 MiB，7 天候选 | 私有/重要失败样本/被引证据除外；不遍历 profile |
| debug logs | 256 MiB，14 天候选 | rotate/compact；不是正式审计 |
| compact audits | 512 MiB，长期必要 refs/hash | 保留行动与审批，避免存 hidden reasoning |
| disposable tests | 256 MiB，任务后评审 | synthetic/replay 确认 + 既有审批门槛 |
| recovery bundles | 不强定数量优先删旧 | 独立恢复点、secret 隔离、完整 proof |

## Collector 失败与补查

复用 `config/capture-policy.yaml` 的按源间隔；它是历史策略，**不代表启用**。
当前 schema 0027 与旧 dispatcher 是接入起点；`wb_source_health` 可作为 UI
投影，但不能混淆成功检查、成功捕获和成功分析。

本轮 [offline probe](../../scripts/simulate_collector_recovery.py)采用既有 state
字段，只返回建议，无网络、DB、事实写入和定时器。七种示例分别证明：

| 示例 | 输出 |
| --- | --- |
| 成功新正文 | 更新 capture/hash；仅 candidate Signal |
| 重复 | 不生成第二条 Signal |
| 403 | 保留旧成功与 validator；open/manual review |
| 429 | Retry-After 可超过本地 backoff cap，不能提前重试 |
| 离线后恢复 | 每次最多 3 请求、72 小时回看、保留 cursor，历史截断显式报 gap |
| 304 | 更新 check，不伪装成新正文 capture |
| 新重要来源 | 最多 5 个 inactive discovery，待 identity/access/预算审批 |

补充测试覆盖 HTTP-date Retry-After、quality 拒绝、storage pressure、6 次
服务器失败停止自动重试、目录替换、离线不缩短限流 deadline、validator
绑定、超大 Retry-After 安全暂停和确定性。离线次数不触发服务器失败熔断。
生产接入还需持久 event GUID/version 去重、
host-wide rate-limit/cursor、跨进程 lease 和源历史分页；128 个内存 hash
只是模拟用的上限，不能声称长期零重复。Mac 睡眠时不运行；醒来限量补查，
无法从截短的 Feed 保证零遗漏。无源授权/robots/质量/容量许可就不发关联请求。
已知 minor：固定 fixture 的 discovery 输出为 5，但输入 set/sort 尚不是
流式有界处理；本轮不接生产输入，复用前须补输入上限，不能称作生产-ready。

## 验收与下一步

最终 backend **2,878 passed / 41 optional skips**；100 项相关回归和 25 项
helper 测试通过，Python 编译、frontend TypeScript 检查、85 个内部链接及
synthetic fixture 确定性重放通过。跳过包括 PostgreSQL test URL、未提供的
冻结 HotpotQA 数据和两项 collection skip；不宣称这些条件已验收。Ruff
在本机不可用，未为本轮安装依赖。四项独立复查问题均以复现测试转绿；
唯一 deferred minor 是 fixed-fixture discovery 输入的内存上限。

本轮输出是 inventory、知识导读、cost/retention 计划和离线模拟，不是清理
执行或云部署。完整测试与远端 checkpoint 更新在
[current-progress](../context/current-progress.md)。当前 live DB、冻结模型和
UI 未修改，历史库/工作树未被清理；临时恢复集群已停止并移除。

下一步顺序：先复核 T1-T6 的 fixture 范围与再生/恢复证明并请求具体批准；
再找独立 SSD/离站目标保护历史状态；单独修复旧正文路径/hash 冲突；之后
才为一个公开来源接回已有 dispatcher 与 storage guard。没有批准前继续
暂停清理、cloud provisioning 和生产定时器。
