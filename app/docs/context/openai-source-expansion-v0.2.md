# OpenAI Organization + Researcher Source Expansion V0.2

核查日期：2026-10-12，Asia/Shanghai。**实现与完整性验证完成；现场验收 PARTIAL，
五项中四项通过。近期论文的精确人物关联仍有缺口。** 这是来源覆盖与采集工程报告，
不是正式研究结论、完整新闻报告或生产监控上线。

## 本轮位置与边界

在 [V0.1 探索](openai-x-access-exploration-v0.1.md)之上增加可复用的来源发现、版本化
保存、保守跨源去重、覆盖报告和 host-only Observation/待审 Signal 桥接。复用现有
安全网络、SourceDocument/DocumentVersion、Dossier journal 和 ResearchApplication；
不替换旧 collectors，不修改领域模型、冻结 DTO、数据库迁移、Application GET/AI tools。

所有新来源都是 **candidate / manual-only**。没有 cron、timer、云服务、模型调用、
付费 API、Cookie 导出或权限绕过。本次不改 Figma/WebUI；已经完成的
[Library 只读接入](library-integration-v0.1.md)保持原样，采集档案不自动灌入其运行库。

```text
已核主页 / 官方入口
  -> 来源候选（不订阅、不自动扩爬）
  -> 公开请求 + robots / 地址 / 重定向 / 时间 / 大小门禁
  -> 原始 SourceDocument / 不可变 DocumentVersion
  -> 来源观察 + 保守事件投影 + coverage
  -> host-approved Observation -> 待审候选 SignalView
  -> 停在 approval_required；不写 verified Signal / Assertion
```

初次观察没有可信 before 版本，明确标 `insufficient_history`。已有候选人物不会因为
采到主页而变为 resolved、tracked 或当前在职。正常桥接默认要求已解决身份；此次
host 显式允许既有 candidate 身份，只生成待审材料。

## 现场范围与计数

一次手动 pilot：OpenAI + Noam Brown、Shunyu Yao、Lilian Weng、Andrej Karpathy；
发表日期窗口 **2026-07-14 至 2026-10-12**。另保留用于身份核验的历史论文、当前文档
快照和无可靠日期的元数据，不把它们算成近期发布。

- 12 个固定 OpenAI 渠道；加人物主页、作者 API、个人 feed 和有限跟进后，coverage
  分母为 **30 个明确来源**。
- **21 个可用捕获 / 9 个受限、失败或未继续请求的来源**；21 份原始 DocumentVersion。
- **21/30 元数据可用、7/30 可读文本可用、12/30 有人物/组织关联的观察**。
- **65 个发现候选**，均未接入活动采集配置；3 个可读人物主页支持 9 个去重 profile
  入口。Noam 的两种 Scholar view URL 只计一个 profile，原链接证据都保留。
- **322 个候选事件投影**：234 个具有窗口内日期，88 个日期未知。它们混有新闻、
  工程目录、视频条目和文档记录，**不是 322 篇研究文章或 verified Signals**。
- **2 个待审 SignalView、0 个新 verified Signals、0 次 canonical fact mutation**。
- 总计 **36 次顶层 HTTP 尝试**，包括 robots，低于原定 48 次；补证只增加 2 次
  OpenAlex 请求，已完成来源没有重新全量采集。请求串行、间隔至少 1.5 秒。
- 保存及接收量约 **4.1 MB**，预算 30 MB。早期被拒绝的 robots HTML 已计入当时
  接收量，但没有保存为 usable payload；旧 transport 的累计持久计数不含这部分，
  所以不把它写成精确的全程带宽测量。可核对的有效传输原件为 29 份。
- 使用用户侧明确选择的 Google 公共 DNS 模式；内部 DNS-over-HTTPS 请求没有单独
  计数。因此 36 是顶层采集尝试，**不是所有线上的 HTTP/DNS 请求总数**。

coverage 的 `as_of` 为最后一份保存回执时间，不是运行开始时间，也不是文章发表时间。

## 官方来源覆盖矩阵

| 渠道 | 本次结果 | 内容边界 / 分类 |
|---|---|---|
| [News RSS](https://openai.com/news/rss.xml) | 原 feed 1,287 项，预算内解析 250 项，明确 truncated | 日期/category/URL 元数据；research、product、organization 分开；没有这些文章全文 |
| [Research Index](https://openai.com/research/index/) | HTTP 403 | `access_denied`，不是“OpenAI 没有研究更新” |
| [Developer Blog](https://developers.openai.com/blog) | 36 个索引项，跟进 2 篇正文成功 | engineering；正文、可见日期、署名、链接与 3 个唯一图片原链保留，图片未下载 |
| [API Changelog](https://developers.openai.com/api/docs/changelog.md) | 179 个明确日期条目，全文快照保存 | product/API update；条目日期不借用抓取日期，条目身份不依赖易变位置序号 |
| [GitHub organization](https://api.github.com/orgs/openai/repos?per_page=5&sort=updated) | 5 个 repository 候选 | 精确 owner `openai`；分页受限，仓库/commit 更新时间不是发布日 |
| [Cookbook](https://github.com/openai/openai-cookbook) | 固定本次 commit 的 registry；323 个目录项中保留 250 个 | engineering metadata；不是执行 notebook，也不是抓完全部正文 |
| Cookbook commits / releases | 2 个 commit；releases 是合法空数组 | commit 不计为论文发布；空 release 查询不是全组织无活动 |
| [Math repository](https://github.com/openai/math) | README 正文可读 | research artifact snapshot；主分支快照有 hash，无新研究发布日或复现声明 |
| [Product Release Notes](https://help.openai.com/en/articles/6825453-chatgpt-release-notes) | HTTP 403 | product，明确缺失正文 |
| [Official Podcast](https://openai.com/podcast/) | 同主机拒绝后未继续请求 | `not_attempted_after_denial`；不推断 podcast 为空或已停更 |
| [Official YouTube page](https://www.youtube.com/@OpenAI) | 公开页面中的 channel ID 与 53 个视频元数据项可解析 | people/talks；逐项检查 byline channel ID，未确认 owner 的条目不绑定 OpenAI。相对时间标签保留原样，`published_at=null`；没有视频/字幕下载 |
| 页面声明的 YouTube RSS | robots 排除 | `robots_excluded`；URL 从实际 channel ID 产生，不猜 ID、不绕过门禁 |

不宣称最近三个月全站覆盖：RSS/Cookbook 受 item limit，GitHub/作者 API 受分页，
Developer Blog 只跟进两篇。页面的人工可读性、HTTP 成功、元数据成功和正文成功分开。

## 人物与身份结果

| 人物 | 本次可核的个人入口 | 身份 / 时间边界 |
|---|---|---|
| Noam Brown | 主页 -> Scholar `RLDbLcUAAAAJ`、X `polynoamial`、LinkedIn `noam-brown-8b785b62` | 复用候选上下文，无新 canonical entity ID；只证明主页链接这些 profile，没抓 LinkedIn/Scholar 或确认当前雇主 |
| Shunyu Yao | 主页 -> Scholar `qJBXk9cAAAAJ`、GitHub `ysymyth`、X `shunyuyao12`；8 项带本人署名的 selected work；4 个 Atom 项 | 复用 `person_shunyu_yao`；主页 last updated Feb 2025，任职文字不能当作 2026 年当前事实 |
| Lilian Weng | Lil’Log -> X `lilianweng`、Scholar `dCa-pW8AAAAJ`、GitHub `lilianweng`；53 个 RSS 项 | 复用 `person_lilian_weng`；feed 中的旧文章保留原日期，不把全文历史抓取或当前雇主说成已完成 |
| Andrej Karpathy | 此次主页 robots 返回非政策 HTML，fail-closed | `robots_unavailable`；不是已证实的 robots 禁止，也不是“不活跃”。10-11 的旧主页回执仍是历史材料，未冒充本次成功 |

9 个 profile 是 **homepage-link-supported**，不是所有平台都已独立访问/交叉验证的
resolved identity。Scholar、LinkedIn、X 只存公开链接，**请求数为零**。不猜社交账号，
不按姓名合并，不推断 publication affiliation 为当前 employment。

OpenAlex 返回 Noam 3、Shunyu 3、Lilian 2 个作者候选；姓名搜索结果均未晋级。
Semantic Scholar 第一项返回 429 后停止该主机，其他姓名/论文请求明确未继续。

### 论文关联为什么仍未完全通过

Shunyu 主页明确列出 [τ-bench, arXiv:2406.12045](https://arxiv.org/abs/2406.12045)，
OpenAlex 的对应作品具有相同精确标识和唯一 Shunyu Yao byline。这支持**这一篇
2024 年作品的来源限定关联**，不自动验证 OpenAlex 整个作者 cluster 或其 ORCID。

按该 provider ID 查询 90 天内作品，返回 **XMPIaaS**（2026-09-15）。这个未在已核
主页作品中出现的论文只保留为 `candidate`、
`provider_author_cluster_requires_per_paper_confirmation`，不进入人物的已支持事件
关联或 coverage 成功数。研究方向不同不是同名的证明；同一个 provider ID 也不是
同人的证明。需要另一个针对这篇作品的权威身份依据，不能仅凭其姓名或 cluster。

因此，“近期新论文正确关联精确作者身份”仍为 **GAP**，不把 τ-bench 换日期或把
XMPIaaS 强行指派给 tracked person 来凑验收。显式冲突 ORCID 优先阻止匹配；可疑
location DOI 不能覆写作品的 primary DOI。所有原始 bibliographic 元数据保持不变。

## 五项验收

| 要求 | 结果 | 具体证据 |
|---|---|---|
| 同一官方发布，多源归一个事件 | PASS | GPT-6.1 Sol：RSS `feed.entry[23]` + Changelog `markdown.entry[6]`，两份版本、hash、原日期与 org-statement 角色均保留；Sol/Astra 比较文字不会生成第二个发布主体 |
| 人物有多个 canonical profile 入口 | PASS，范围限定 | 上述 3 个主页各有 3 个可证明的 own-profile links；平台独立核验与自动采集仍未验证 |
| 新论文关联精确作者 | GAP | 历史 τ-bench 已关联；唯一近期 provider-cluster 结果缺逐篇身份依据，仍是 candidate |
| 受阻不等于无活动 | PASS | 403、429、robots unavailable/excluded、同主机拒绝后未尝试分别展示；没有 inactive 推断 |
| 新观察 -> 候选 Signal，不改 canonical facts | PASS | Shunyu/Lilian 2 个 host-approved public-version Observation，待审 SignalView 保留 document/version/hash，带 approval_required、identity_pending、insufficient_history |

事件 ID 是稳定的 **collector 候选投影**，不是已提升的领域事实。官方稿、个人陈述、
第三方解释、独立证据分别标 role；两份官方声明并不自动成为两个独立佐证。历史
任职、未知 valid_to、候选 factual relation 与 research hypothesis 的既有契约未改变。

## Adapter 与接入清单

新增模块是现有基础设施上的小适配器：

- RSS/Atom 与 YouTube Atom：日期、author/category、metadata-only。
- 官方 HTML index/article：链接发现、可见日期/作者、正文与图片 URL；错误/登录/空壳
  不计全文成功。公开 YouTube JSON 数据只解析，不执行页面脚本。
- GitHub repositories/commits/releases：结构化 owner、revision、URL、release 日期及分页。
- Cookbook registry / Markdown / 静态 PDF：只保存和解析，PDF 有页数门禁；不执行代码。
- OpenAlex author/works 与 Semantic Scholar author/paper/papers：原始标识、byline、日期、
  分页与 errors envelope；姓名匹配不提升身份，cluster 不能向新论文传播支持状态。
- user_material：明确用户提供的 HTML/Markdown/plaintext；不是伪造网络回执。
- verified person_homepage：own profiles、owned works、talks、候选链接及精确 DOM/hash
  证据。推荐列表、合作者 footer、GitHub project 不是本人 profile/作品。

PDF、user-provided material、ORCID 正向消歧等有确定性测试；本次并未重新现场抓取
PDF、ORCID profile 或执行 LinkedIn/X 获取。不以测试用例替代可获得性验证。

新发现的来源进入 `discovery-queue.json`：URL、角色、来自哪些 source、每个来源的
version/hash/locator/identity evidence 都保留。同一个发现 URL 不覆盖先前的 provenance。
队列本身**不授权下一跳**；只有此次明确预算的 Developer Blog、个人 feed、YouTube
feed 和论文 API 子步骤会尝试，其他候选均未自动抓取。

## 回执、重放与费用

本机可检查：

- [最终 manifest](../../artifacts/runs/2026-10-12/collector-source-expansion-v02/final/manifest.json)
- [Coverage matrix](../../artifacts/runs/2026-10-12/collector-source-expansion-v02/final/coverage.json)
- [人物与渠道证据](../../artifacts/runs/2026-10-12/collector-source-expansion-v02/final/person-profiles.json)
- [未接入的发现队列](../../artifacts/runs/2026-10-12/collector-source-expansion-v02/final/discovery-queue.json)
- [原始 transport 回执](../../artifacts/runs/2026-10-12/collector-source-expansion-v02/live/transport/receipt.json)
- [完整性与五项验收](../../artifacts/runs/2026-10-12/collector-source-expansion-v02/final/validation.json)
- [受保护状态 hash](../../artifacts/runs/2026-10-12/collector-source-expansion-v02/final/protected-state.json)

`live/` 是第一次推导草稿，`validated/` 是补证时的中间推导；**它们不是最终答案**。
原件及旧推导没有删除。`final/` 的数据从同一批 verified receipts 离线生成；另做
独立空库重放，确认同一数据和来源日期可重复、零网络、原 transport receipt 不变。
JSON/数据库/全文只留 ignored artifacts，不纳入 Git；没有公开再发布整站或个人数据。

手动命令示例（重放不会采集）：

```sh
python3 scripts/collect_source_expansion.py \
  --output artifacts/runs/2026-10-12/collector-source-expansion-v02/live \
  --derived-output artifacts/runs/2026-10-12/collector-source-expansion-v02/replay-review \
  --end 2026-10-12 --lookback-days 90 --max-requests 48 \
  --max-bytes 30000000 --dns-mode google --replay
python3 scripts/validate_source_expansion.py \
  artifacts/runs/2026-10-12/collector-source-expansion-v02/final \
  --transport artifacts/runs/2026-10-12/collector-source-expansion-v02/live/transport \
  --receipt artifacts/runs/2026-10-12/collector-source-expansion-v02/final/validation.json
```

现金 API 成本估计 **USD 0**：无凭证、无付费 API、无模型或 Azure/GPU 资源。OpenAlex
五次数据响应的 `meta.cost_usd` 合计 **0.0041**，是 provider 报告的用量/配额计价字段，
不能隐去，也不能自动当作本次现金扣款。后续接 key 或增量预算需另外确认。
[OpenAlex authentication](https://help.openalex.org/api/authentication/)和
[pricing](https://help.openalex.org/access/pricing/)说明其基本访问与免费配额；author
查询应以有依据的 ID 而非姓名作为后续筛选依据，但 ID 仍需防混并。
[官方 filtering 文档](https://help.openalex.org/api/filtering/)、
[authorships](https://help.openalex.org/data/authorships/)。

## 验证与已修复边界

验证包括本轮 RED -> GREEN 回归、完整后端回归、Python 编译、冻结 fixture/type
验证、文档链接、SQLite integrity、原件 hash、事件/Signal/source-record 引用及独立
零网络重放。完整性验证已核 **29 份 transport 原件、21 个 DocumentVersion、838 个
provenance record**，无 canonical writes。

最终验证结果：

- 全部后端回归：**2,853 passed / 41 skipped**（可选 PostgreSQL / 冻结外部数据等未配置条件）。
- Collector、网络、桥接、Application/Tools 定向回归：**146 passed**。
- Python compilation、strict TypeScript frozen-packet check：PASS。
- 冻结 export：**329 provenance pointers / 185 object refs / 100 revision refs**，无 unresolved refs。
- 本轮四份 guide/plan：**62 个本地 Markdown 链接目标**存在。
- 独立空库 replay：数据与 `final/manifest.json` 的 `data` 部分逐值一致，网络调用 0；
  原始 transport receipt 和 protected hashes 未改变。

回归覆盖：跨 origin robots、重定向前门禁、持续总预算、失败原因重放、read-only
receipt、XML/JSON 错误 envelope、空 HTML、同名/ORCID 冲突、推荐作品、主页第三方
链接、主 DOI 优先、候选绑定排除、单模型/联合发布去重、Changelog 位置变化、
grounded/synthetic 不交叉、未知日期、旧版保留和审批前不写事实。

## 下一步（本轮不执行）

1. 优先补证近期论文的作者身份，而不是恢复 S2 批量请求或根据单一作者 cluster
   自动晋级。加可解释的 per-work identity evidence，与候选映射和 canonical identity 分开。
2. 对 Research Index、Release Notes、Podcast、X 明确另设合规入口/授权验收；不能
   用 RSS、oEmbed、搜索摘要或旁路代理冒充主站全文和本人时间线。
3. 经你确认后，从 65 个候选中挑小批公开高价值源接入；扩深度仍需单独预算与回执。
4. Library 数据接入用现有 Application Services/read models 与审批边界；不把本次
   capture success 自动提升为 Evidence/verified Signal，不改变 Approved Figma。

## Exact Changed Files

本轮新增或定向编辑如下，包含必要测试和上下文。初次交付尚未提交；后续 GitHub
checkpoint、工作分支与 Draft PR 以 [current-progress](current-progress.md) 为准：

```text
config/collector-source-expansion-v0.2.json
docs/context/openai-source-expansion-v0.2.md
docs/context/getinformation-chat-handoff.md
docs/context/getinformation-source-index.md
docs/superpowers/plans/2026-10-12-collector-source-expansion-v02.md
scripts/collect_source_expansion.py
scripts/validate_source_expansion.py
src/getinfo/application/collector_bridge.py
src/getinfo/collectors/person_source_discovery.py
src/getinfo/collectors/source_expansion.py
src/getinfo/collectors/source_expansion_adapters.py
src/getinfo/collectors/source_expansion_inventory.py
src/getinfo/collectors/source_expansion_pilot.py
src/getinfo/workbench/network.py
tests/test_collector_application_bridge.py
tests/test_collector_source_expansion.py
tests/test_person_source_discovery.py
tests/test_source_expansion_adapters.py
tests/test_source_expansion_pilot.py
tests/test_workbench_network.py
```

`network.py` 只加可选 host-only redirect policy，先于下一跳请求检查；默认调用行为
不变。该文件原有 Accept/JSON、proxy/DNS 改动以及 ingest/store/dogfood、旧 V0.1
collectors/docs/tests 等均是进入本轮前的未提交改动，已保留；不计作本轮新实现。

本轮无 migrations、新 dependencies、graph database、后台任务、API endpoint 或
frontend 文件变更。运行库、冻结契约/设计 packet、活动 sources/people 注册表及
frontend source tree 的前后 hash 一致。
