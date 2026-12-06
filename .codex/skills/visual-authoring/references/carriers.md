# Media selection and host-specific checks

[中文](../Visual_Authoring.zh-CN.md#制作载体与宿主检查)

Reuse the current project. One figure does not require twelve production routes or a complete toolbox installation. Authoring medium and delivery host may differ; verify both.

| Medium | Useful for | Additional checks |
| --- | --- | --- |
| Markdown with existing CSS | Prose, resource entries, people, steps, tables | Native content, links, short/long text, captions, host light/dark and narrow columns |
| Mermaid | Regular, frequently edited flow, dependency, sequence, state | Host/version, actual shape intersections, long labels, arrow wings, theme/rerender lifecycle; CSS alone does not prove matching geometry |
| SVG | Precise layout, arrows, groups, indices, formulas | Font measurement, transforms, IDs/references, complete arrow wings, clipping, actual exports; editable text and paths |
| Matplotlib or appropriate charting | Scientific data or explicit functions | Data, units, axes, precision, uncertainty, legends, Chinese font support, final size |
| HTML with SVG/native charts | Parameters, steps, focus that improve understanding | Shared semantics, static explanation, keyboard, reset, narrow layout, offline dependencies |
| Presentations/PPTX | Presentations and editable handoff | Native text/shapes, connectors after movement, actual slideshow and requested exports; scoped native-app authorization |
| draw.io/Figma | Manual editing or collaborative design | Native layers, anchors, fonts, groups, requested exports; an SVG import is not proof of native construction |
| Canvas/Excalidraw | Exploring relationships or hand-drawn explanation | Native nodes, bound connections, reachable resources; provisional relations remain marked |
| TikZ | TeX manuscripts or formal mathematical layout | Compile and inspect the actual PDF, formulas, text, final insertion size |
| Image generation | Concept illustration, visual cues, suitable raster work | Text/fact deviations; do not claim editable semantic paths or a precise architecture source |

When the user or existing workflow selects a host, use its supported native route. Do not change the deliverable because of renderer preference. Mark missing tools, unopened editors, and untested export chains separately; rendering in another application is not a substitute.

For shared CSS, renderer, or export-chain changes, regress the relevant figure types, themes, widths, zoom, and load lifecycle of known affected consumers. Do not automatically restyle all existing works.
