# 阅读体验与呈现

[返回主导读](../README.md) · [来源索引](../sources.md)

## The Question

你之前说的并不是“内容越短越好”，而是信息应该充足、语序通顺、先把事情讲明白。一次失败的改版，可能删掉了细节，却留下许多“本报告将会……”之类的说明，结果更短但更难读。

本章整理阅读目标与设计参照。品牌网站不是设计系统规范；下面针对 GetInformation 的排列与交互，都是我们的设计建议，不伪装成品牌官方原则。

## Reading and Operating

读研究报告与检查系统状态，是两个不同任务。正文应先回答是谁、什么时候、做了什么、背景是什么、结果支持什么。来源故障、运行轮数、内部诊断可以有入口，但不必反复出现在叙述中央。

这是我们需要保留的一条边界：**阅读层可以平静，证据层不能消失。** 主题名称、原始链接和关键限定要看得见；更长的材料、机制、学习路线和核验细节可以分层组织。折叠是为了选择阅读深度，不是为了藏住不确定性。

这一点与 [Science One 的证据讨论](research-agents.md#science-one)相连，但具体版式并不是那篇论文提出的。

## Useful References

**Readwise Reader。** 官方外观文档是字体与阅读设置的直接参考。[外观文档](../sources.md#readwise-appearance) 对我们更重要的是稳定的阅读位置、低干扰操作和原文对照，而不是复制某一种背景色。

**Notion 与 Typora。** 保留为知识导航、块结构和 Markdown 阅读的参照。[Notion](../sources.md#notion) · [Typora](../sources.md#typora) 我们可以借鉴内容组织，但这不要求把每个段落装进卡片，也不代表已经核查它们全部交互规范。

**Apple。** 按钮与 disclosure 的官方指南用于核对控制元素应有的状态和操作含义。[Buttons](../sources.md#apple-buttons) · [Disclosure controls](../sources.md#apple-disclosure) 精致动画只是细节，清楚的选中态、焦点与减少动态效果支持更重要。

**Anthropic、OpenAI 与 Nature。** 这些是已讨论过的文章/网站视觉参照，不是授权复制的完整主题规范。[Anthropic](../sources.md#anthropic-design) · [OpenAI](../sources.md#openai-design) · [Nature](../sources.md#nature-design) 可以比较标题层级、段落节奏、图文关系；不要把“换成衬线字体”误认成已经实现 Nature 的信息组织。

**Fluent 与 Material。** 保留用于状态、按钮和交互反馈的细节核对。[Fluent Button](../sources.md#fluent-button) · [Material States](../sources.md#material-states) 这些参考不意味着需要引入它们的前端框架。

其他旧 WebUI 参照，如 Linear、GitHub、Figma、Stripe、Vercel、Cloudflare、Supabase、Datadog、Grafana、Sentry、Slack、Retool，也保留在[设计来源目录](../sources.md#design)。它们更适合运行控制台、列表、检查器或日志，不全部混进长文阅读主题。

还有一类与主题颜色不同的参照：解释本身怎样展开。早期计划提到 [Lilian Weng](../sources.md#lilian-weng)、[Jay Alammar](../sources.md#jay-alammar)、[Chip Huyen](../sources.md#chip-huyen)、[Christopher Olah](../sources.md#colah)与 [Distill](../sources.md#distill)。本轮保留这些作者或平台入口，没有把未选定的文章冒充已读资料。之后可以挑一篇具体文章，看它怎样先建立问题，再让图示承担解释工作，而不是给已有文字配装饰图。

## The Article Shape

以下是从你的历史反馈整理出的阅读方向，**不是本轮已经修改的页面**：

1. 可点击的事件标题，尽量指向最直接、最权威的来源。
2. 原帖链接或组件独立可见；不把组件藏进逐句精读中。
3. 连贯的事实与背景：交代主体、日期、动机、过程和结果，少写重复的小标签。
4. 原文精读单独组织，原句与中文解释对应，不能以一小段冒充全文。
5. 图、表、视频等附件保留出处与说明，按叙述需要出现。
6. 机制、前置学习、人物观点和后续研究按深度分层。
7. 评论与判断放在事实之后，允许使用“问题 + 回答”的形式展开，区分推论与已证实内容。

这个顺序仍可迭代。主导读解决“从哪里开始”，事件报告解决“这件事是什么”，专题研究解决“为什么、如何、接下来怎么验证”。它们不该共用一套僵硬的模板。

## Translation and Themes

逐条翻译的目标是快速阅读与英语学习并存：保留原文、技术名词、链接与操作名称；切换时说明当前语言。历史上选择过 EN / 中 的紧凑分段形式，但那是特定报告的设计决策，不是所有文档必须使用的控件。

字体与主题选择应该帮助预见阅读效果。选项可用对应字体、颜色作小预览；控件本身不要抢过文章。主题切换、展开和翻译都不应遮盖正文，也不应该让用户读到一半丢失位置。

本库使用普通 Markdown，不复刻网页主题开关，不新建临时 HTML 或截图画廊。旧报告与预览仍是独立产物。

## How to Compare

**怎样开始读：**只选两个参照，拿同一段真实研究材料比较。先看能否找到作者、时间、主要事实与原文，再看长段落和图表是否好读，最后才挑颜色。

检查“每个品牌各取一点”是否反而造成不一致。安静的界面不等于内容稀薄，细致的证据也不等于正文像审计日志。把事实写顺，比给不顺的句子增加更多折叠层更有效。

**下次继续的问题：**找一段你读着别扭的内容，指出是缺背景、主语不明、推论过早，还是单纯字体问题。先解决对应问题，再决定是否需要改布局。
