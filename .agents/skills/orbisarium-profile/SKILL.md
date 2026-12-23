---
name: orbisarium-profile
description: Prepare a reviewable Orbisarium Library profile draft for a person, organization, lab, team or research concept. Use for identity disambiguation, first-hand channel and guest appearance discovery, directed evidence links, hook plans or updating a draft. Does not enroll sources or write canonical records.
---

# Orbisarium 实体建档

在仓库根先读 HANDOFF.md、适用的 AGENTS.md 与 [产品约定](../../../Reference/Profiles/Brief.md)。交付给用户的是**可审阅的档案草案、直接来源与缺口、关系证据、建议的更新检查**。不因发现账号而自动关注、授权外发、触发计时器或发布。通过应用提交需另行明确授权与人工审核。

## 先判断对象是否同一个

从用户提供的 URL、标识和上下文开始。查已有 Source Atlas、Observatory 与本分支的档案。若任务允许公开研究，先核对一手入口与回链，再查独立的发布者记录。保留不同语言、名字变体、机构和时间。同名不同人分别列出。身份不明时给最小区分问题或多份候选，不做静默合并。

- 人物优先本人主页、机构名录、作者标识和公开账号。补搜“别人的频道、本人说话”，包括活动议程、节目单、视频、播客与逐字稿。核对嘉宾角色。只有节目页时记录出场线索和日期，不能捏造语段、时间码或观看状态。
- 头像另行核对并记录出处。先查本人职业照、机构名录、讲者资料和公开真人头像，缺失再用其常用插画或首字母。组织优先官方标志。保留手选，不按照片自动归并身份。见 [身份素材](../../../Reference/Profiles/UI-Study.md)。
- 组织区分机构、院系、实验室、公司和团队。稳定身份可以独立建页，关系和任职需要带日期的证据。多重归属允许并存。域名、提及和共同参与活动都不能证明隶属。
- 概念给一句范围、纳入与排除条件、反例及重启问题。把作者、作品版本、主题解释分开。保留更宽和更窄方向。太泛时先列导航候选。

## 生成草案

按 [草案约定](references/draft.md) 与 [合成样例](../../../Reference/Profiles/Example.draft.json) 生成。逐条说明亲述、机构声明、第三方转述与推断。每条方向性关系要能说清谁对谁做了什么，缺证据时只记录缺口。和既有草案比较时给可审计差异，保留旧版本及冲突。

按新意、独立性、影响和行动期限给一两行动态。把同一事件的转载折叠到出处。保留有条件的短回复；未经核实的机会标出待查条款。为每条适合的渠道写检查计划，明确人工检查或未来的授权方式。失败不能推断“没有更新”。

将新的工作草案写入 `Reference/Local/drafts/` 的独立文件，除非任务指定其他位置。用 `python3 .agents/skills/orbisarium-profile/scripts/check_draft.py <草案.json>` 离线校验，报告哪些来源看过、哪些被挡住、哪些尚未获取原版。校验不访问外网、判真或导入。给出下一步最值得核实的一项。
