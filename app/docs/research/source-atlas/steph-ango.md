# Steph Ango 的知识工具理念与 GitHub 项目

[Steph Ango](https://stephango.com/)也叫 **kepano**，是 Obsidian 现任 CEO、设计者、创业者和技术工具作者。他适合作为知识管理、软件设计与个人研究工作流的长期参考：文章提出原则，笔记模板和开源项目让这些原则变得可以检查和尝试。

对我们的信息收集，最值得关注的是他如何连接三个问题：资料怎样长期归自己所有，笔记怎样形成可复用的理解，工具怎样服务思考而不接管判断。这里以文章和项目为主，不把人物档案强行整理成学术论文清单。

核查日期：2026-11-03。

## 从社区贡献者到 Obsidian CEO

[个人简介](https://stephango.com/about)与[公司团队页](https://obsidian.md/about)共同确认了他的身份。2023 年 2 月 6 日的[就任公告](https://obsidian.md/blog/kepano-ceo/)说明，他从 2020 年起使用 Obsidian、开发主题与插件，随后全职担任 CEO。Obsidian 最初的共同创始人是 Shida Li 和 Erica Xu，不应把 Steph 写成其最初创始人。

此前他共同创办了 Lumi 和 Inkodye，涉及包装制造协作与感光染料。其[项目目录](https://stephango.com/projects)还包括实体产品、播客、配色与编辑工具。这种跨领域经历，使他的网站不只是 Obsidian 使用教程，也讨论设计取舍、写作、学习与工具所有权。

## 值得先读的文章

### File over app

[File over app](https://stephango.com/file-over-app)讨论的是资料寿命应长于应用寿命：未来编辑器可以更换，自己的内容仍应能取出、读懂和继续使用。

可以用一个具体问题理解它：如果明天停止使用当前笔记软件，研究笔记、图片、引用和内部链接还能否被读懂？这比“是否用了 Markdown”更严格。专有插件语法、遗漏附件或失效链接，也会削弱迁移能力。对研究工作台而言，保留来源与可导出内容很有价值，但这并不要求放弃数据库或结构化关系。

### How I use Obsidian

[个人工作流说明](https://stephango.com/vault)与[公开模板库](https://github.com/kepano/kepano-obsidian)适合一起看。他用链接、属性和类别组织内容，让结构逐渐形成，而不是每次写作前先决定唯一的文件夹位置。

其中一个实用区分是：自己写的想法、对外部对象的记录，以及他人的原文摘录，不混作同一种材料。公开示例中的 `People.base` 按 People 类别筛选记录，再以表格展示人物属性。这说明“文件在哪里”和“从哪个视角看见文件”可以分开。

他的少文件夹方式是个人方案，文章也明确邀请读者只取适合自己的部分。课程、教材和证明通常需要保留原始顺序；对这类材料，更合适的借鉴可能是增加跨主题入口，而不是取消章节主线。

### Evergreen notes 与理解的责任

[Evergreen notes](https://stephango.com/evergreen-notes)把较小、可组合的想法写成独立笔记，让复杂推理可以借助外部记录推进。作者明确把这一术语归于 Andy Matuschak，而不是声称自己发明了整个方法。

例如，“网页正文提取”和“来源真实性核查”可以各自成为一个清楚的概念，再共同支撑“为什么抓到正文不等于完成研究”的解释。重要的不是把笔记拆得越小越好，而是每个想法仍有足够的上下文和依据。

[Concise explanations accelerate progress](https://stephango.com/concise)强调清楚的解释便于交流和继续构建；[Don't delegate understanding](https://stephango.com/understand)提醒读者不要把判断能力完全交给外部服务。前者不意味着删掉必要推导，后者也不能简单解释成反对所有 AI 辅助。它们更适合用来追问：工具替我省下了整理劳动，还是让我失去了理解和核查的机会？

## 个人 GitHub 仓库

官网指向的账号是 [github.com/kepano](https://github.com/kepano)。先看以下六个，能覆盖笔记组织、资料获取、Agent 协作和阅读界面。

| 仓库 | 解决什么问题 | 阅读重点 |
| --- | --- | --- |
| [kepano-obsidian](https://github.com/kepano/kepano-obsidian) | 公开的个人笔记库模板 | 对照 Categories、Templates、Bases 和示例笔记，看属性与链接怎样共同组织内容；不是作者的完整私人库。 |
| [defuddle](https://github.com/kepano/defuddle) | 提取网页主要内容与元数据，输出清理后的 HTML 或 Markdown | 理解正文提取与后续分析的边界。项目最初服务于 Web Clipper，也能单独使用。 |
| [clipper-templates](https://github.com/kepano/clipper-templates) | 为不同网站配置网页摘录模板 | 具体看 arXiv 模板如何提取标题、作者、网址、日期等字段；其触发路径是 arXiv HTML 页面，不是 PDF 通用解析器。 |
| [obsidian-skills](https://github.com/kepano/obsidian-skills) | 向兼容 Agent 提供格式和工具操作规范 | 覆盖 Markdown、Bases、JSON Canvas、Obsidian CLI、Defuddle、Knap；它不是独立知识库，也不自动保证事实正确。 |
| [obsidian-minimal](https://github.com/kepano/obsidian-minimal) | Obsidian 阅读与写作界面主题 | 区分主题、Minimal Theme Settings 等配套插件和实际内容结构，不把外观配置当成知识组织方法。 |
| [flexoki](https://github.com/kepano/flexoki) | 面向文字与代码的配色体系 | 看色彩如何在编辑器、终端和网页之间复用；各平台移植包含社区贡献。 |

这些仓库在本次 GitHub 元数据快照中均未归档，但这不等于每个项目都高频发布。`pushed_at` 是仓库推送时间，不应直接当成发行版日期或维护质量评分。Defuddle 的维护者文件列出 kepano 与 lishid；个人命名空间也不代表所有代码由他独自完成。

旧 [defuddle-cli](https://github.com/kepano/defuddle-cli) 已归档，说明已迁入 `defuddle` 主仓库。寻找当前命令行入口时，应从主仓库文档开始。

其他可按需查看的项目包括 [40-questions](https://github.com/kepano/40-questions)、[Hider](https://github.com/kepano/obsidian-hider)、[Permalink Opener](https://github.com/kepano/obsidian-permalink-opener) 和 [Minimal Theme Settings](https://github.com/kepano/obsidian-minimal-settings)。它们分别偏复盘问题、界面控制和发布辅助，不必一次全部配置。

## 组织名下的相关项目

下列项目与他的官网及上述工具有明确关联，但仓库属于 **obsidianmd** 组织，应和个人仓库区分。

| 项目 | 作用与关联 | 对研究工具的启发 |
| --- | --- | --- |
| [Obsidian Web Clipper](https://github.com/obsidianmd/obsidian-clipper) | 官方浏览器扩展，把网页保存为 Markdown；README 列出 Defuddle 作为正文提取依赖。 | 获取正文、保存来源、整理字段，是可以分别核查的环节。 |
| [Knap](https://github.com/obsidianmd/knap) | 把数据按变量、过滤器和逻辑渲染成 Markdown；作者[项目页](https://stephango.com/knap)介绍其与 Clipper、Importer 的关系。 | 把结构化数据与最终阅读文本分开；README 说明其解释模板而非执行任意 JavaScript，宿主仍需限制可用能力。 |
| [Pele](https://github.com/obsidianmd/pele) | 将 Mermaid 文本渲染为 SVG，作者[项目页](https://stephango.com/pele)有明确代码入口。 | 图的文字定义可以独立于显示工具保存；画出来不等于图中的关系已被验证。 |

可以把这些工具理解为不同分工：Web Clipper 处理浏览器中的收集，Defuddle 处理正文提取，模板配置决定字段，Knap 处理数据到文本，Pele 处理图示显示。它们并非都必须同时使用，也不自动组成一个已经接入我们的工作流。

## 对我们的阅读与收集有什么用

最值得保留的不是某一套外观，而是三种区分：**原始资料与自己的解释，持久内容与可替换的应用，整理辅助与研究判断。** 这是跨文章和项目形成的阅读归纳，不是作者公开的内部产品路线图。

可以先读 File over app，再把 vault 说明与模板库对照着看。随后检查一份 arXiv 摘录模板：它保存了哪些来源信息，哪些字段可能提取错误，哪些判断仍需人工完成。最后按具体需求看 Defuddle、Agent skills 或界面项目，避免先堆工具再寻找用途。

如果以后评估接入，最小验证应比较少量获准页面中的正文遗漏、公式与代码保留、作者和日期准确性、来源链接、版本及去重，而不只是确认生成了一个 Markdown 文件。

## 更新入口与阅读范围

官网提供[文章更新 feed](https://stephango.com/feed)，其 Atom 自引用地址为 [feed.xml](https://stephango.com/feed.xml)。本次可单次获取并通过 XML 校验；持续采集仍未验证。首页与 feed 最新列出的文章日期为 2025-10-20，而项目页另列有 2026 年项目，不能仅据文章日期判断全部活动停更，也不能把 feed 的构建时间当成新文章发布时间。

本次核读了个人与公司身份页、上述短文及工作流说明、主要项目 README、仓库元数据，以及实际的 People.base 和 arXiv 模板。项目介绍不等于完整代码审计或运行验收。列表已新增一个人物与十二个来源候选，未开启订阅、安装项目或改变现有笔记设置。
