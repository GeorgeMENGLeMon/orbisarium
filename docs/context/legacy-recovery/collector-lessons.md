# Recovered Collector Lessons

## 路径失效不是内容消失的证明

对旧本地 SQLite 做了一次原样的 document intake dry-run：扫描 4,946 条，
找到 1,105 个 payload，其中 1,097 个 hash 可核对；606 条是重复 payload，
计划导入 491 个版本。另有 **3,841 个路径未解析，8 个 hash 冲突**。

这不是“已经导入 491 篇”，也不是“丢失 3,841 篇”。部分旧绝对路径、VPS
路径或 artifact URI 需要检查备份与受限的根路径映射；找到文件也必须与
旧 hash 回执一致。8 个冲突先隔离，不能忽略校验来凑完整率。

本轮复用 [intake 脚本](../../../scripts/intake_legacy_source_documents.py)，
源连接是只读，目标是临时预览库，object root 是隔离空目录，没有写当前
Workbench。报告中的 URL、旧 ID、路径和错误保持本机私有。

## 分开保留抓取、身份和分析质量

- HTTP 403/429、robots 不可用、登录墙不是“该研究者没有动态”。
- 原文抓到不等于 exact-person identity 已确认；共同姓名、旧任职和一次
  合作不能自动绑定后续作品或当前机构。
- 元数据成功不等于全文成功；全文成功不等于论断有独立佐证。
- 最近尝试不能覆盖最近成功；缓存正文要保留自己的发布时间和版本。

这些界限在当前 [Collector V0.2 报告](../openai-source-expansion-v0.2.md)中已有
真实案例。本轮没有重抓这些来源，引用的是那次有日期的验证。

## 旧 adaptive dispatcher 值得复用，但先补边界测试

archive/dossier 分支已有 interval、lease、backoff、ETag 和 Retry-After
实现；当前分支主要保留 schema 与 coverage，并没有启用该 scheduler。
移植时必须区分 304 的有效检查与新正文捕获，并确保失败不更新有效
validator、cursor 或事实。

[本轮离线模拟](../../../scripts/simulate_collector_recovery.py)用相同 state
字段名演示失败与补查建议，完全 SYNTHETIC、零网络、零数据库写入。它不是
另一个生产 Collector，也不会因为 Mac 合盖而继续执行。
