---
parent: "courses/hust-software-engineering/hust-software-engineering.md"
title: Software Engineering Delivery and Grading
type: course-note
course: Software_Engineering_HUST
status: active
source_scope: HUST-local-guidelines
---

# 1a Delivery and Grading

[← SWE · Software Engineering](hust-software-engineering.md) · [Sources](../../Library/Sources.md)

[Course Baseline](#Course%20Baseline) · [Three Grading Layers](#Three%20Grading%20Layers) · [Deadlines and Conservative Interpretation](#Deadlines%20and%20Conservative%20Interpretation) · [Artifact Chain](#Artifact%20Chain) · [Report Structure](#Report%20Structure)

[Current Gaps](#Current%20Gaps)

## Course Baseline

| Item | Confirmed requirement |
| --- | --- |
| Hours | 20 theory + 12 practice |
| Credits | 2 |
| Team size | At most 4 students |
| Individual component | 30% |
| Team component | 70% |
| Final presentation | 8 minutes per team in the eighth class |
| Public availability | Release the software for evaluators and keep it accessible for at least one month |

## Three Grading Layers

课程材料出现三组比例，它们描述的层级不同，不能直接混成一个总表：

### Individual and Team Contribution

- 个人 30%：需求分析 15%，第三次课前；项目设计报告 15%，第六次课前。
- 团队 70%：设计与开发、Gitee 过程与管理、展示、最终项目报告等团队成果；每位成员还要写个人反思。

### Project Artifact Rubric

| Artifact area | Weight | Evidence expected |
| --- | ---: | --- |
| 问题概述与需求 | 20% | 背景、目标、可行性、计划、需求模型、原型 |
| 概要与详细设计 | 35% | 架构、类/接口、数据结构、算法、数据管理 |
| 编码与测试 | 30% | 环境、代码管理、关键实现、测试与结果分析 |
| 创新 | 10% | 相对现有方案的可说明改进，且在实现中可见 |
| 用户反馈 | 5% | 真实反馈、归纳方法、改进决策 |

### Overall Course Score

报告规范给出综合成绩为“项目成绩 × 95% + 考勤 × 5%”。个人/团队 30%/70% 如何映射到这 95% 的项目成绩，现有文件没有给出唯一解释，应以课堂或平台公布的最终规则为准。

## Deadlines and Conservative Interpretation

**结课通知（2026年12月5日由学生转述，适用于最终团队课程报告）。** 报告是主要评分依据：系统设计尽可能全面、详细，实现可以集中在核心功能。须同时交纸质版和电子版。

| 交付 | 通知原意 |
| --- | --- |
| 纸质版 | 每组一份，双面打印。各班学委收齐后，于2026年12月7日15:00前送至新大楼3042，来之前先给老师发信息。 |
| 电子版 | 组长于“12月7日前”将电子报告（Word或PDF均可）、能基本正常运行的系统代码、简明安装与运行说明一起发到指定邮箱。通知没有给电子邮件单列15:00的时限，宜在12月6日完成发送。 |
| 命名与交接 | 按“选题名称+组长姓名”命名。编辑阶段保留Markdown、可编辑Word和WPS导出校核的PDF；最后只向组长交付整理好的文件夹，由组长手动压缩、发送。 |

转贴中的邮箱写作“盲se_2014@sina.com”，首字符是否为复制误差，发送前照老师的通知原件核对。

| Time | Required state |
| --- | --- |
| Before class 3 | 应完成个人需求分析的正式提交；第三次课完成选题与计划收口 |
| During class 5 | 形成架构、数据结构、算法设计和设计报告；推进可运行实现 |
| Before class 6 | 个人项目设计报告的硬截止 |
| Class 7 | 功能/性能测试、测试报告、用户指南、公开发布、反馈收集与分析 |
| Class 8 | 8 分钟公开演示与最终材料收口 |

第五次课要求形成设计报告，而个人设计报告的明确截止是第六次课前。执行时采用更安全的解释：第五次课产出完整版本并接受检查，第六次课前只做修订与正式提交；若平台或教师给出更具体日期，以最新通知为准。

迟交规则为每天扣 2 分，超过 5 天记 0 分。这里的“分”与适用作业范围仍需用教师最终通知核对，但任何关键交付都不应把缓冲建立在迟交上。

## Artifact Chain

| Decision | Minimum evidence |
| --- | --- |
| 为什么做 | 用户、场景、问题背景、目标、可行性 |
| 做什么 | 功能/非功能需求、UML/用例、完整交互原型 |
| 谁来做、何时做 | 至少 30 个任务；每人 5–10 个；负责人、依赖、Gantt |
| 系统如何工作 | 架构、模块、接口、类、数据结构、算法、数据管理 |
| 是否做对 | 功能/性能测试、预期/实测、缺陷与修复记录 |
| 用户能否使用 | 源码、可执行或在线系统、发布页、用户指南 |
| 是否产生价值 | 原始反馈、分类分析、采纳/拒绝理由与迭代结果 |
| 团队如何协作 | Gitee issue、提交、评审、里程碑、会议记录 |

## Report Structure

1. 问题定义：背景、目标、可行性、人员和进度。
2. 需求分析：系统概述、UML/用例、原型。
3. 概要与详细设计：架构、类图、数据结构、算法、数据管理。
4. 实现与测试：环境和代码管理、关键功能、测试、结果分析。
5. 用户反馈与总结。
6. 个人反思。
7. 附录：关键代码。

范文用于观察信息密度、图表和证据组织，不是内容模板。报告中的任何需求、截图、测试数据、反馈和结论都必须来自当前项目。

## Current Gaps

- 个人/团队比例与项目 rubric 的具体折算方式。
- 除上述最终团队报告通知以外，各次个人作业在教学平台上的精确提交要求。
- Gitee 仓库公开范围、分支策略和评分时的过程指标。
- 演示现场对网络、账号、设备和备用录像的要求。
