# Official Collector Backfill V0.1

核查：2026-10-09，Asia/Shanghai。分支 `codex/library-integration-v01`，
基线 `6c2dffe1c2ac4ffa4bab56986d2b316bfca26af3`。
本轮是采集器更新和一次实际公开资料回溯，不是自动监控、研究分析或前端部署。

## 实际结果

**总体 PARTIAL：DeepMind、Anthropic 和 Claude 已取得正文；OpenAI 正文仍为 403。**
回溯窗口为 **2026-07-09 至 2026-10-09，Asia/Shanghai**。日期范围包含两端。
按 URL/正文身份去重后，本地共有 **1,066 份唯一正文或文档**：
61 篇窗口内文章、24 篇额外保留的经典 Engineering 文章，以及 981 份当前开发文档快照。
另外保存 OpenAI 的 14 条窗口内 RSS 元数据，**不计入正文成功数**。

| 渠道 | 唯一正文/文档 | 日期与覆盖边界 |
|---|---:|---|
| OpenAI Research / Engineering / 发布 RSS | 0 | 14 条近期 RSS 元数据；研究列表和两个正文请求返回 403，随后停止该 host 的正文尝试 |
| Google DeepMind Blog | 27 | 窗口内文章；43 个成功候选包含旧域名/重定向别名，不算 43 篇独立文章 |
| Anthropic Research | 24 | 窗口内文章；165 个候选中另有 138 个窗口外结果、3 个跨频道重定向缺口 |
| Anthropic Engineering | 24 | 额外启用经典文章保留，均在窗口外；另有 1 个跨频道重定向缺口 |
| Claude Articles / claude.dev | 10 | 窗口内文章；另有 5 个已判定为窗口外的候选 |
| Claude Developer Documentation | 760 | 官方完整文档包中的英文页面，当前快照，不是 760 篇近期新文章 |
| Claude Code Documentation | 221 | 官方完整文档包中的英文页面，当前快照，不是 221 篇近期新文章 |

“已处理本次发现的候选”不等于“全站所有内容已取得”。发现范围、分页上限、
排除项和失败都在回执中；所有渠道的 `whole_site_complete` 均保持 `false`。
文章标题、作者和日期来自原始资料，采集成功不验证文章本身的研究结论。

## 阅读与出处

本机 [阅读入口](../../artifacts/runs/2026-10-09/official-backfill/live/README.md)
按七个频道列出文章、原始 URL 和日期，附六篇起步材料。
这是 Markdown 资料目录，不是新 WebUI，也不是 AI 生成的研究报告。

- [Manifest](../../artifacts/runs/2026-10-09/official-backfill/live/manifest.json)：正文位置、来源 URL、日期精度、图片/链接、原件和正文校验值、采集范围及缺口。
- [请求回执](../../artifacts/runs/2026-10-09/official-backfill/live/receipt.json)：真实 HTTP 结果、候选状态、原始响应路径、失败和离线重放记录。
- [Claude 开发入门](../../artifacts/runs/2026-10-09/official-backfill/live/documents/558c50b1abc54ee71ae74971de0dda28d148949364166c9263184eae9a3d1b9a.md)。
- [Claude 工具调用指南](../../artifacts/runs/2026-10-09/official-backfill/live/documents/82747c62f33e4f204a358a0fe73da4f149e16724f02fad620930fb0f2aae80af.md)。
- [Claude Code 概览](../../artifacts/runs/2026-10-09/official-backfill/live/documents/c23f3e7cbb0eb40f23d19dc78d052553e89acbec876e4a3bd41cd7f33f89940f.md)。

链接指向本机被 Git 忽略的归档，**不是 GitHub 上的可下载副本**。
本轮不提交数据库、网页原件、文档全文或图片；来源的版权和再发布许可仍需分别检查。
包括历史原件和清洗版本，当前归档约 0.80 GB。

## URL、图片与非文本内容

实际保留 **527 个去重图片 URL**，包括文章内图、图表、封面、alt、caption 和可识别的图片变体。
本次每频道至多下载 4 个样本，总共 **16 个唯一位图文件**；
逐个验证 SHA-256、实际图片格式和尺寸，并视觉检查了两张图。
不是所有 527 个 URL 都已下载，也不能把不同尺寸的 URL 当成不同研究图表。

- [已下载的 DeepMind/Google 基准图](../../artifacts/runs/2026-10-09/official-backfill/live/images/7a1e935204e97a9166b8442a334e721bc55f20803d455e81ae2088347f4a18c1.webp)。
- [已下载的 Anthropic 图像](../../artifacts/runs/2026-10-09/official-backfill/live/images/b1a6cb404329e0b31ba2772c4fa58359c31c0e7232dfe135100db129511d4169.png)。

正文中的论文、代码、视频、音频和其他附件 URL 保留为链接，
本轮没有宣称下载了 PDF/视频/音频全文。内联 SVG 和动态内容保留在原始响应中，
不会执行网页脚本，也不宣称已还原所有交互图表。

## 这轮更新了什么

1. **发现入口。** [确定性适配器](../../src/getinfo/collectors/official_discovery.py)
   分别解析 RSS/Atom、sitemap、官方列表和文档索引。OpenAI feed 必须有明确的
   research/publication/engineering/release 分类；客户故事或分类缺失项不混算研究文章。
   Anthropic team 页不是新闻。Claude 的官方迁移到 `claude.dev` 的技术博客路径单列。
2. **DeepMind 网络恢复。** 在本机相同代理/TLS 路径的对照中，系统 DNS 给出的
   `blog.google` 地址连接失败，Google 公共 DNS 的地址实际取得 200 正文。
   [网络入口](../../src/getinfo/workbench/network.py) 增加宿主显式选择的公共 DNS 模式，
   仍先执行系统 DNS 的私网/mixed-address 拒绝，并固定公开 IP、Host、SNI 和证书校验。
   它不是任意解析器输入、403 绕过或全局网络配置修改。
3. **正文和日期。** [HTML/Markdown 提取](../../src/getinfo/workbench/ingest.py)
   选择实际文章而不是相关卡片，保留代码、表格、链接与图片。
   原始 URL、重定向 URL 和去掉已知追踪参数的 canonical URL 分开保留；
   路径尾斜杠不被误删，以免破坏相对资源链接。
   发布时间、更新时间、抓取时间分开；sitemap `lastmod` 不能替代发布日期。
   官方 YAML 标题优先于代码示例中的 H1，MDX 仅作文本解析、不执行。
4. **开发指引。** 两个官方完整文档包以公开 HTTP 请求取得，然后按原始 source URL
   切分英文页面。每页同时保留父文档包的 URL、payload 路径和 SHA-256；
   981 份页面不是 981 次单独网页请求，也不是逐月历史文档版本。
5. **可回放存储。** [归档 runner](../../src/getinfo/collectors/official_backfill.py)
   在新目录复用现有 SQLite、SourceDocumentVersion、clean representation 和 `media_assets`，
   没有新 migration。原件与清洗正文分别校验；`workbench-3` 清洗版本可重放。
   正文版本改变时重置旧阅读位置并清除过期分析绑定，原件和历史批注不删除。
6. **失败有边界。** 串行抓取、间隔、响应大小、图片像素和超时均有限额。
   robots 失败关闭，单 host 达到 3 次拒绝后停止；恢复只复用配置匹配且 hash 正确的响应。
   未通过质量门的登录墙、空白页和 shell 不算成功。图片实际格式可核验时，
   接受 Google CDN 的 `application/octet-stream` 位图，但不执行 HTML/SVG。

手动启动入口为 [backfill_official.py](../../scripts/backfill_official.py)。本次参数：

```sh
python3 scripts/backfill_official.py \
  --output artifacts/runs/2026-10-09/official-backfill/live \
  --start 2026-07-09 --end 2026-10-09 \
  --dns-mode google --image-limit 4 --engineering-classics
```

这是已完成运行的参数记录，不要无意重跑。已有目录须显式 `--resume`，
配置和回执校验不通过时拒绝恢复；对保存响应的离线重放验证为 **0 新网络请求**。
默认文章上限每频道 400、文档上限每频道 1,200、索引最多 4 页；这些界限仍存在。

## 尚未打通

- **OpenAI 全文。** RSS 和细分 sitemap 可读，研究列表与两个正文为 403。
  另一次独立的普通公开浏览器检查也没有取得正文；没有轮换身份、复制 cookies、
  解验证码或降低 TLS 校验。99 个未确认日期/正文的候选明确未尝试，不能算成功。
  接下来需要合规可访问的正文渠道或另一次明确授权的采集验收，不用 RSS 摘录冒充全文。
- **4 个旧地址跨频道迁移。** `research/AI-fluency-index`、
  `research/building-effective-agents`、`research/swe-bench-sonnet` 和
  `engineering/claude-code-best-practices` 跳出原频道 allowlist，被记录为缺口。
  HTTP 原始响应和重定向仍保留；其他文档频道出现相关内容不抹掉这个失败。
- **完整性。** 没有证明全站、所有语种、所有历史月份、附件正文或所有图片字节齐全。
  本轮文档范围主要是 Claude 平台和 Claude Code，不等于所有 Anthropic 产品/支持网站。
- **产品接入。** 归档未写入正在使用的 Workbench DB，也未重启预览服务。
  下一步仍应按冻结流程连接 CaptureResult → DocumentVersion → Observation/CandidateChange，
  经显式审查才能成为 Signal/Assertion revision；本轮没有自动提升研究结论。

## 验证与改动范围

- 最新全仓 Python 回归：**2,768 passed / 41 skipped，0 failure**。
  跳过项包括未提供的真实 HotpotQA 数据和未配置的 PostgreSQL 测试数据库，不能宣称这些现场集成已跑过。
- 最新采集/网络/存储/阅读相关回归：**116 passed，0 skipped**。
- 原始响应、存储原件、正文、下载图片 hash 和 SQLite `integrity_check` 全部通过。
  阅读入口和七个目录均由实际归档记录生成，不填造来源、时间或图像。
- 本轮 14 份交接/阅读目录的 1,180 个本地链接检查通过；同一保存输入重新导出后，
  manifest、首页和七个频道目录的 hash 完全一致。Python 编译和 diff 检查通过。
  完整 [验证回执](../../artifacts/runs/2026-10-09/official-backfill/validation.json) 留在本机。
- 正在使用的 Workbench DB、冻结 TypeScript DTO 和 design-handoff packet 的 SHA-256
  均与本轮前一致。没有改 frontend/Figma、domain model、migration 或 active source registry。
- 不调用模型、不开 timers/monitoring、不增加 VPS/云资源。本轮没有新的提交或推送。

本轮代码文件为 `official_discovery.py`、`official_backfill.py`、
`scripts/backfill_official.py`、Workbench 的 `ingest.py` / `network.py` / `store.py`，
以及三个新增 official collector 测试文件和两项既有 Workbench 测试补充。
交接索引只添加本轮结果；此前系统地图、通道检查和用户已有改动保留。
所有原始运行资料位于 Git 忽略的 `artifacts/runs/`，不进入生产数据库或仓库发布。
