# 草案契约 1

这是供人和开发 Agent 交换信息的中间格式。工作台尚未直接消费此格式。与 Cloud #29 的 profiles.json 和 Observatory 提交接口分别处理，禁止把校验结果当成 humanReviewed。

- `schema` 固定为 1，`status` 固定为 draft，`humanReviewed` 固定为 false。entity 为局部稳定 ID、kind、name、aliases 和 scope。三类 kind 为 person、organization、concept。组织另给 subtype，概念另给 include、exclude 与 question。
- sources 每行保留 id、role、url、checked、access、basis。role 取 self、institution、appearance、work、index、secondary。access 取 inspected、blocked、lead。checked 为此次检查日期，lead 也只表示发现时间。basis 明确实际看到了什么、缺哪一步。仅保存公开入口，去掉跟踪参数和私人令牌。若已有 D1 版本，另附 versionId、fingerprint 与 locator 整组。未取得时保留 URL 层级。
- relations 每行保留 from、to、predicate、evidence、status 和 note。至少一端是本对象；另一端可用可读的局部标识。status 取 candidate 或 source_claim。evidence 引用实际检查过的 source ID。following 还要给平台 platform 和观察日 observed，且必须能指出直接证据；互关分别举证。提及与出场、主题解读与署名分别表达。
- signals 为一两行候选动态，带 summary、reason、published、evidence。时间未知使用 null。直接原话须另存原版定位；公开 URL 草案优先用自己的概括。用同一事件的多个来源 ID 合并转载，不能以多条链接证明独立性。
- hooks 每项保留 source、mode、match、dedupe、enabled=false。mode 可为 manual、rss、api、appearance_search，全部为待批准的计划。保留 gaps 说明未覆盖范围。不要在草案中放 API key、私人数据、执行指令或全文。

校验只检查格式、引用、部分局部约束与禁用状态。域名是否可信、证据内容、完整授权、实际费用和身份一致性须由应用与人工审核。
