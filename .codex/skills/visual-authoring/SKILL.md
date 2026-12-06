---
name: visual-authoring
description: >-
  Create or refine source-grounded technical diagrams, scientific data figures,
  editable rich text, and interactive explanations. Select a suitable representation,
  compose it, and verify its meaning and actual output. Use for substantive visual
  authoring, visual QA, or discovering original paper figures, websites, publications,
  components and preview experiences, including open-ended design exploration; honor plain-text requests and existing project styles.
  Not a general statistical-analysis, branding, or full-book reconstruction workflow.
metadata:
  short-description: Local visual authoring across projects
  origin: local-user
  status: experimental
  scope: workflow
---

# Visual Authoring

What should the reader be able to do with this figure? Start with the paragraph, code or data they are reading. If they need to follow a request and its reply, draw those two paths first. Size the boxes after you know where the paths enter. For a short answer that reads well as prose, keep the prose.

Follow the user's brief and the destination project's conventions. For production or review, use [the common workflow](references/workflow.md) once. Keep source-defined notation and check the rendered result where the reader will see it. Fix concrete defects before delivery. The English guides are the working originals. The [Chinese edition](Visual_Authoring.zh-CN.md#技能入口与按需读取) follows the same decisions. Both work independently of a vault or proprietary app.

Choose the guide that answers your next question.

| Task | Read next |
| --- | --- |
| Discover original works, browse websites, compare two designs or choose a preview | [Design references and scenario selection](references/reference-library.md) |
| Written report figures, layout, nodes, arrows, icons or visual style | [Composition](references/composition.md) |
| Paper/course mechanisms, tensors, dependencies or state transitions | [Technical mechanisms](references/technical.md) |
| Hardware architecture, repeated units, registers or overview/detail correspondence | [Hardware explanations](references/hardware.md), alongside technical mechanisms |
| Data, experimental curves, distributions or quantitative scales | [Quantitative figures](references/quantitative.md) |
| Markdown, figures/captions, tables or interactive explanation | [Rich text and interaction](references/rich-interactive.md) |
| Choosing SVG, Mermaid, charting, slides or an editor | [Carriers and host checks](references/carriers.md) |
| Shared capability changes or promotion after feedback | [Evolution](references/evolution.md) |

Use the native tool for the deliverable. For example, keep an editable slide in the presentation workflow and consult Composition for its diagram. The technical guide also works through the existing `source-guided-learning-visuals` entry or on its own.

When looking for references, go straight to the relevant reader task. Use the bound personal collection for saved choices and the [originals gallery](examples/index.html) for published work. If you are making a figure, [check the input](references/workflow.md#establish-the-input) before choosing a treatment. [Editable exercises](examples/fixtures.html) show how to build and test a particular treatment. Pick a [palette](assets/palettes.json), [profile](assets/profiles.json) or [icon](assets/icons/manifest.json) when it fits the current figure.

Before handing over an SVG, use `scripts/inspect-svg.mjs` to locate geometry that needs a closer look. Check unfamiliar shapes, arrows and text in the final output yourself. Keep the editable source, show the result and say where you verified it. Keep implementation notes out of the reader's explanation. Changes to global themes or old figures, software installation and publication each need their own scope. [Checker usage and limits](README.md)

Read the installed guides at the start of a new task. For a confirmed reusable preference or a repaired defect, verify the figure in the project that uses it, then send the evidence to the authorized maintainer. The maintainer decides which guidance to revise. [Cross-project feedback](references/evolution.md#cross-project-feedback)
