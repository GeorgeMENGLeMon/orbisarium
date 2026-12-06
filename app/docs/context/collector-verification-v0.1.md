# Collector Verification V0.1

核查：2026-10-09。分支 `codex/library-integration-v01`，基线 `6c2dffe`。
现场运行时间为 Asia/Shanghai 19:20:45–19:21:19。
结论：**fixture / local regressions PASS；三家官网的限定现场获取 PARTIAL；
“可靠取得今日新闻”的产品验收尚未通过。** 本轮不改采集实现。

同日后续的 [网络修复与多通道现场核查](source-channel-recovery-v0.1.md) 已另行完成。
本文件保留第一次审计的原始结果；后续实现变更、成功与未恢复入口见新报告。

## Scope

先运行 fixture 测试，再运行现有 `refresh_source` 的第一个候选。
每来源最多尝试 1 个候选，最多 3 次 fetch，单响应上限 5 MB、fetch deadline 30 秒；
现有 socket 阶段超时可更早发生。实际 3 来源共 6 次 fetch，无额外重试。

成功返回内容仅写入全新的 isolated Workbench，验证版本保存、读取和重复导入。
不写原使用数据库或集成预览；不读取私人浏览器、cookie 或 auth；
不调用模型，不启动全量 Target Radar、scheduler 或实验链。

本次测的是首个候选和单次通路，**不是来源覆盖率、全天可用率或所有文章都失败的证明**。

## Fresh Results

| 来源 | 实际链路 | 结果与正确解释 |
|---|---|---|
| OpenAI Research | `/news/rss.xml` 超时 10.016s；fallback `/research/` 超时 10.010s | 未获得正文；不能说 OpenAI 今天无动态，也不能从这里断言站点永久不可用 |
| Anthropic Research | research 列表可读；第一个 `/research/team/alignment` 可读 | 保存 2,467 字符正文，18 个段落；重复导入为 duplicate，读取一致；**选到了团队页，不是 dated article** |
| Google DeepMind | `/blog/rss.xml` 可读；首个候选正文超时 10.767s | 发现阶段可用、正文捕获未成功；不能把 feed 成功等同全文采集成功 |

Anthropic `publishedAt = null`、`analysis = null`。这份公开团队材料可以作为背景来源，
但不得称为今日研究新闻。HTTP/正文抓取在技术上成功，不代表文章类型与新闻目标合格。
成功页没有进入原资料库，也没有产生 Signal、Assertion 或 AI 结论。

原使用库的 source health 仍是历史记录：Anthropic 最后成功为 2026-09-27；
OpenAI / DeepMind 的旧失败同样是 2026-09-27。历史 success 不用于覆盖本轮结果。

## Concrete Gaps

| 优先级 | 代码依据 / 观察 | 接入前应完成什么 |
|---|---|---|
| P0 | `workbench/ingest.py::refresh_source` 的 HTML fallback 用路径前缀选链接，未排除 `/research/team/...`；本轮确实选中了该路径 | article / team / index 分类；发布时间与候选排序；团队页另作背景，不报成新动态 |
| P0 | `workbench/network.py::fetch` 的现场错误只有 `timed out`；feed/正文阶段结果不同 | 标明失败阶段和请求上下文，再诊断路由/IP/TLS/服务限制；当前根因尚未确认 |
| P0 | `ResearchApplication.capture_allowed_source` 当前消耗宿主登记的 deterministic pages，无真实 web request | 建一个 allowlisted collector → DocumentVersion → Observation 适配；不放开任意 URL / SQL |
| P1 | 旧 `x_sources.py::_cached_items` 在缺发布时间时回填 `raw_events.fetched_at` 到 `published_at` | 保留 unknown published time 与 captured time 区别；缓存保持缓存身份，不能当今日发布或本次新获取 |
| P1 | 旧 X / paper / official collectors 写 legacy events，部分也写候选实体/边；并非新的 Assertion journal | 逐条映射来源角色、证据、身份与 epistemic state，再接 frozen research workflow |

这些是有代码或现场证据的缺口，不是要求推翻现有架构。
X 日期回填问题是代码审计发现，本轮没有对真实 X 动态做网络验证。

## Reusable Collector Inventory

| 模块 | 已核查 / 可复用 | 本轮没有证明的能力 |
|---|---|---|
| Workbench HTML / 三源刷新 | HTML extraction、任务队列、版本去重、权限、防内部地址、失败状态；三源首候选现场探测 | 持续最新内容、精确文章类型、完整多媒体支持 |
| Official plan / Source coverage | 登录墙、challenge、shell、截断、错误页不升为合格捕获；RSS 分类、dated listings；CSAIL / FAI fixtures | 网站当前持续可达、当前 Seminar 全量覆盖 |
| X public collector / X bridge | RSS / Fx 路径、作者过滤、回复时间排序、长 note、live-before-cache；public/private 边界有代码 | RSS/Fx 服务当前有效、用户 following 当前完整、X 登录已恢复 |
| Papers | arXiv / RSS / OpenAlex fallback；exact paper ID、不同文字作者、重复身份检查 | 最新 provider/auth/限额、实时全文下载、所有 Scholar 页面可读 |
| GitHub / community | README、release 和 Stack Exchange fixtures | 现场 API quota / auth / 全部项目最近动态 |
| Private browser feeds | 本地授权资料存储与测试边界 | 真实登录态、验证码成功、后台自动化稳定性 |
| Target Radar orchestration | 按 governed target/source IDs 限定；空目标不 fallback 全库 | 新前端里的全目标连续监控，或空 lane `pass` 意味着有采集成果 |

没有运行那些旧 collector 的 `dry_run` 来替代测试：一些入口在判断 dry-run 前
会同步旧人物/来源表。复用时要检查实际写入行为，而不是只看参数名称。

## Tests Actually Rerun

```sh
python3 -m pytest tests/test_workbench_dogfood.py tests/test_target_radar_collector.py tests/test_secondary_collectors.py tests/test_official_source_promotion_gate.py tests/test_source_collection_strategy.py tests/sources/test_document_versioning.py tests/sources/test_identity_resolution.py tests/test_workbench_research_bridge.py tests/test_research_read_slice.py -q --junitxml=artifacts/runs/2026-10-09/system-map-collector-verification/tests.xml
```

结果：**127 passed，0 failed / error / skipped，91.40 秒**。

| 文件 | 用例数 |
|---|---:|
| Workbench dogfood | 26 |
| Target Radar collector | 2 |
| Secondary collectors | 32 |
| Official promotion gates | 11 |
| Source collection strategy | 2 |
| Document versioning | 9 |
| Identity resolution | 5 |
| Workbench / prepared research bridge | 4 |
| Offline research read slice | 36 |

Fixture 网络响应不是真实抓取证明；36 项 slice 测试证明确定性状态转换，不证明监控已经部署。
本轮不改前端，未重跑其 build / 视觉测试；上一轮结果见 [Library 验收](library-integration-v0.1.md)。

## Receipts And Protection

本机、ignored：

- `artifacts/runs/2026-10-09/system-map-collector-verification/tests.xml`
- `artifacts/runs/2026-10-09/system-map-collector-verification/live-probe/receipt.json`
- `artifacts/runs/2026-10-09/system-map-collector-verification/metadata.json`
- `live-probe/isolated-workbench/` 仅含这次公开团队页试抓及隔离存储。

原 Workbench DB 前后 SHA-256：
`c28d94bae388fd8050bd97ed672d3b2770f970c0f5c66a94b4a64feb2e6649f2`。
冻结 DTO / packet hash 也不变。无 schema、collector implementation、运行配置更改。
未访问 VPS，未验证云资源或旧定时器全局状态。

下一步顺序见 [系统地图](getinformation-system-map.md#6-下一步按能验收的闭环推进)。
