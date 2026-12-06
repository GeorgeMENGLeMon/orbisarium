# Design Record — Why GetInformation Still Feels Like a Prototype

Date: 2026-09-29  
Status: preserved conversation record  
Scope: product feel, visual hierarchy, motion, optical polish, signature interactions

## User question

> 上面这个 reply 很好，就我觉得真的能回答到我，真的能启发到我，原来是这些的问题。这能不能记录到我们的 GitHub Record 里？就是把上面这整个回答以及问题，就是这整个。

The preserved question that triggered the design diagnosis was:

> 然后就是我总感觉我们的，无论是动画效果交互，还是就看着很多可能，就是和像是 Readvice 的 main page，然后和 ChatGPT 的这个设计，和 Notion，和 Airship，就就是有感觉有点不一样。就感觉配色好像都是这样吧，但是，就无论是怎么说，就就是有点不一样的感觉，好吧？就感觉，就不管是那种 Balance，就，就怎么说呢，就感觉没那种味儿。你理解我意思吗？就我不知道该怎么形容，就是那种一看就，哇，很舒服，很优雅，很有设计。但我目前这一看就很感觉像半成品一样，是吗？是什么原因呢，具体就是。

## Assistant response

我非常理解你说的那个“味儿”。你现在觉得它像**功能都摆对了，但还是像半成品 / internal tool / prototype**，这个判断是有具体原因的，而且**主要不是配色问题**。

现在这版已经具备正确的功能结构，但离 ChatGPT、Notion、Readwise 这类成熟产品那种“第一眼就舒服”的感觉，还差一层我会叫做：

> **product-level art direction + optical polish + interaction choreography**

也就是说，我们已经在“把 UI 做出来”，但还没有完全进入“设计一个成熟产品”的阶段。

### 最核心的判断

现在 GetInformation 大约是：

> **architecture 很完整，component 也基本齐了，但缺少 screen-level composition。**

Make 当前的实现是典型的：

```text
先 NavRail
再 Stream
再 Reader
再 Context
再 Library
再 Graph
...
```

这种方法很容易得到：

> 每个组件单独看都“没错”，  
> 但整个 screen 合起来没有一种整体的呼吸感。

这就是现在看到的感觉。

### 1. 最大问题：边框太多，空间太少

成熟产品通常更多依赖：

- whitespace
- alignment
- typography
- subtle background
- proximity

来表达层级。

而当前 GetInformation 大量组件依赖：

```text
border
radius
background
```

这种 UI 在结构上非常清楚，但视觉语言更接近：

> **prototype / admin panel**

而不是：

> **finished knowledge product**

下一版可能需要删掉 50–70% 的 visible borders。

### 2. 什么东西都差不多重要

成熟 UI 有强烈的：

> **visual hierarchy**

一眼能分出：

```text
Primary
Secondary
Tertiary
Background
```

当前大量控件却使用近似的字号、边框、圆角和灰度，所以眼睛得到的是：

> “每个东西都在要求我注意它。”

成熟产品往往是：

> **80% 的 UI 几乎消失，20% 的 UI 才真正出现。**

### 3. Typography 正确，但缺少 optical tuning

现在字体和字号并不错误，但仍然像“developer 按 spec 放了字号”，而不是“designer 调到眼睛舒服”。

缺少的包括：

- line length tuning
- baseline rhythm
- section spacing rhythm
- paragraph measure
- headline/body contrast

字体层级最好收敛成更稳定的角色，例如：

```text
Display
Title
Heading
Body
Small
Meta
```

### 4. Mono font 使用过多

Geist Mono 很适合：

- Dashboard
- debug
- source metadata
- timestamps

但如果大量出现在：

- Reader
- Person Profile
- Home

会自然产生 developer tool / inspector / terminal 气质。

更合适的区分是：

- Editorial surfaces → Geist Sans 为主
- Operational surfaces → Geist Mono 可以更多

### 5. Motion 现在是 animation collection，不是 choreography

当前的 motion duration 单独看没有错，但还不是一套空间逻辑。

成熟产品不是“到处加动画”，而是：

> 用户能感受到 object 从哪里来、到哪里去。

例如：

Home → Reader：

```text
selected event
↓
slight emphasis
↓
Reader content changes
↓
Reader scroll resets/fades
```

Library node：

```text
click node
↓
node becomes center
↓
neighbors reflow
↓
profile changes
↓
right rail updates
```

这叫：

> **motion choreography**

而不是一组彼此无关的 CSS transitions。

### 6. Graph 暴露了 interaction semantic mismatch

Graph 视觉上在说：

> “我是知识空间。”

但如果交互只是拖动画布：

> “我是 SVG 图片。”

这种视觉语义与交互语义不一致，会让产品显得“假”。

真正需要的是：

- force-directed spatial behavior
- drag node, not canvas by default
- spring/inertia
- selected entity as center of gravity

### 7. Icon system 还是 prototype 级

当前图标并没有明显错误，但成熟产品会严格统一：

- stroke weight
- corner treatment
- optical center
- icon box
- active fill
- hover treatment

这些 1px 级别的细节很难被用户逐条指出，却会直接影响 premium feel。

### 8. 很多 last-20% 细节还没处理

例如 active/inactive state 在视觉上没有真正区分，这类细节不会影响“能不能用”，但会影响：

> “是不是一个完整产品”。

这正是 AI 初稿最容易停住的位置。

### 9. Layout 过于 panelized

现在结构上是：

```text
Nav | Stream | divider | Reader | divider | Context
```

以及：

```text
Nav | Library | divider | Profile | divider | Context
```

架构没有错，但当每个 pane 都强调：

- background
- border
- divider
- container

整体会更像 admin / Bloomberg-style software。

目标应该是：

> **结构存在，边界消失。**

### 10. 缺少 signature interaction

成熟产品有几秒钟就能识别出来的 signature：

- ChatGPT：conversation canvas + composer + sidebar
- Notion：blocks + page canvas
- Readwise Reader：feed/library/reading + annotation

GetInformation 的 signature 正在浮现：

#### Signature 1 — Entity Timeline

```text
● Anthropic
│
● OpenAI
│
● Tri Dao
```

不是普通 Feed。

#### Signature 2 — Local Semantic Space

```text
selected entity
↓
neighbors
↓
works
↓
concepts
```

真正应该重点打磨的是这两个，而不是 pills/cards/borders。

### 11. 开发过程语言泄漏到 UI

例如：

- “selected from local semantic graph”
- “Desktop pane target: 320px...”

这类实现说明一旦出现在产品 UI，马上会显得像 prototype。

Polish 很大一部分并不是 CSS，而是：

> **remove implementation-language from product copy**

### 12. Mock content 降低完成感

真实产品的内容本身也是设计元素：

- 头像
- logo
- publication venue
- paper title
- source icon
- date
- author
- thumbnail

当前许多实体仍是 initials，所以更像 skeleton。

---

## Diagnosis summary

当前 GetInformation 已经有：

```text
✅ architecture
✅ feature structure
✅ palette direction
✅ basic typography
✅ interaction model
```

但缺：

```text
❌ visual hierarchy
❌ optical spacing
❌ restraint
❌ icon consistency
❌ motion choreography
❌ content realism
❌ signature interactions
❌ screen-level art direction
```

因此现在不应该继续优先增加更多 feature。

下一阶段应是：

> **GetInformation V0.3 Product Feel Pass**

目标不是 add functionality，而是：

> **make it feel expensive**

### Suggested V0.3 principles

A. Remove chrome

- reduce visible borders substantially
- reduce pills
- use spacing instead of containers

B. Establish rhythm

Use a small spacing vocabulary, roughly:

```text
4 / 8 / 12 / 16 / 24 / 32 / 48
```

C. Establish radius hierarchy

Example:

```text
4  tiny control
8  popover/control
12 large surface
```

D. Typography roles

Keep about five roles:

```text
Display
Title
Section
Body
Meta
```

E. Motion tokens

Example:

```text
micro      90ms
control    140ms
panel      180ms
spatial    240ms
```

with consistent easing.

F. One icon family

Use one coherent icon system rather than mixed ad-hoc SVGs.

G. Remove implementation copy

Delete debug/state language from user-facing surfaces.

H. Build signature interaction first

Make the Home timeline and Library semantic graph good enough that a 10-second recording already feels distinctive.

## Closing principle

优雅通常来自：

> **克制**

AI-generated UI 很容易变成：

> 有一个状态 → 画一个 chip  
> 有一组信息 → 画一个 card  
> 有一个操作 → 画一个 button

成熟设计反而不断问：

> **这个 UI 能不能不存在？**

GetInformation 当前不是“不好看”，而是还没有经过：

> **relentless simplification + optical tuning**

下一轮最重要的变化，不是换颜色，而是：

> **少画东西、重新组织视觉权重、让动作具有空间连续性，并突出 GetInformation 自己的 timeline + semantic graph 两个 signature。**
