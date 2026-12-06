# Composition, icons, and style selection

## [Purpose before appearance](../Visual_Authoring.zh-CN.md#先区分图的目的)

Faithful reproduction preserves source objects, ownership, relative placement, notation, direction, color identity, and necessary numbering. An explanatory redesign may rearrange these, but preserves facts and identifies abstraction or proposals. An exploratory canvas separates the course/source model from a user-edited draft.

| Reader's question | Prefer | Avoid |
| --- | --- | --- |
| Classification or single-parent ownership | Native list or text tree | Turning ownership into execution order |
| Modules, deployment, system boundaries | Layers or nested groups | Treating a lower layer as a guaranteed runtime call |
| How data is processed | A clear main data path | Omitting feedback, returns, or bypasses |
| Conditional choice, denial, fallback | Tree or DAG for one-way branches. Use a directed flow or state diagram when a decision can be revisited | Losing conditions, negation, or return destinations |
| Who communicates when; what runs concurrently | Sequence, swimlane, or stage view | Implying measured hardware timing from abstract stages |
| Shared prerequisites, convergence, alternatives | Converging DAG | Confusing crossings with joins, or conjunction with alternatives |
| Values, methods, or responsibilities compared | Table, matrix, or small multiples | Comparing different conditions or scales without disclosure |
| Tensors, storage, and indexing | Matrix, slots, or focused detail | Losing dimensions, direction, or object identity |
| Compression, transformation, state change | Before/after of the same object or storyboard | Changing objects/layout in ways that conceal the actual change |
| Numeric change or magnitude | Quantitative chart or small table under the quantitative branch | Encoding values with arbitrary decorative lengths or inventing a breakdown |
| More than one abstraction level is necessary | Linked overview/detail or separate figures | Forcing incompatible levels into one crowded picture |
| Many-to-many relationships | Sparse network or relation matrix | Filling the canvas with an unreadable dense network |

**Figures in written technical reports.** Read the paragraph beside the figure. Which detail does the reader need to follow? In a transfer, a debit can succeed and still be undone. Put the successful updates on one path and let each failure after the transaction starts join the route to ROLLBACK. Leave room on the failure branch for the condition. A reader should be able to point to the debit, choose a failure, and find what happens to that debit.

For a calculation, follow an operand. In scaled dot-product attention, Q and K meet at the dot product. Give V a separate path to the final weighted sum. Connecting V to the first operator would change the calculation. Use a quantitative plot when the paragraph asks how much a measured result changed.

To check a replacement, place both figures on copies of the same report page at the original width. Keep the figure number, caption and adjacent paragraph in place. If the caption itself needs editing, review it separately. For a first proof around 150 mm wide, try 10–12 pt for operation names, 9–10 pt for conditions and 1–1.3 pt for the main stroke, all measured **after placement**. Open the PDF at its intended print size and trace an exception or a secondary input. If its label runs into a bend, lengthen the segment. Keep the condition legible alongside the body copy. Open the standalone export as well.

## [Style families and specialist representations](../Visual_Authoring.zh-CN.md#两套主风格与三类专用表达)

Two useful explanatory families and three specialist treatments are available. They share one workflow, not five separate production systems or mandatory templates.

| Family or treatment | Typical task | Visual language |
| --- | --- | --- |
| **Mechanism overview** | Responsibilities, agent loops, permissions, tool collaboration, a few key entities | Short complete labels, selected black icons, colored outlines, white interior, open-V arrows; prefer the paper-handwritten font for this class |
| **Textbook detail** | Algorithms, hardware, tensors, indices, dependencies, synchronization | Stable alignment, role fills, necessary annotations, type suited to label density (see [Typography](#typography)), mathematical typesetting |
| **Quantitative scientific figure** | Measured or explicitly synthetic values, distributions, experiments | Units, axes, uncertainty, and valid numerical encoding take priority over mechanism styling |
| **Editorial rich text** | Knowledge explanations, people, course/resource entries, comparisons | Natural paragraphs, stable hierarchy, restrained image/text layouts, native editable math/code/tables |
| **Faithful reproduction or professional notation** | Source paper/course reconstruction, UML, circuits, established notation | Source or domain conventions take priority; do not replace meaningful symbols to impose handwritten type, colored frames, or open-V arrows |

The two explanatory families share semantic identity and do not depend on one application. Respect the active project's chosen style. Absolute coordinates, line widths, fill ratios, and example-specific fonts are not universal constants.

Interaction is a capability. Trees, DAGs, sequences, swimlanes, matrices, and storyboards are structures. SVG, Mermaid, and PPTX are media. Classic Paper C is a palette. Choose the reader question, then structure, style, and medium. A task may combine treatments while preserving an object's name, color identity, and necessary icon. No diagram is needed when brief prose suffices.

## [Node proportions and interiors](../Visual_Authoring.zh-CN.md#节点比例与框内布局)

Lay out the original-size label and icon before sizing the container. A short name with a recognizable icon, such as Tools, can use a near-square rounded node with the name above the icon. A responsibility-bearing name, such as App Server or Execution Environment, often suits a horizontal node with text encountered first along the main reading direction. Reconsider the order for reversed or vertical paths.

Choose framing and icons independently within the selected visual language. Base each choice on what the reader must recognize and what the boundary means.

| Reading need | Container treatment | Recognition cue |
| --- | --- | --- |
| A few components with distinct responsibilities | Compact entity frames when they clarify identity or provide connection anchors | A recognizable icon with a short name |
| Dense internals, operands, indices or ports | Role-filled shapes and light groups, sized around the real connections | Precise labels and domain symbols, with an optional group icon |
| An external participant | Name and silhouette together on the surface | A participant-specific symbol, visibly separate from a system component |
| A result, state annotation or edge condition | Plain text or a compact symbol near its owning path/object | A concise word or domain symbol, with a frame when a distinct state/entity needs it |
| Peer settings or a responsibility group | Equal-height compact inputs or one light membership boundary | Labels and alignment, with a group icon if it helps |

An aligned chain of unframed terms can explain simple actions when words and arrows establish ownership. A framed node can contain only a label when an icon adds little. Preserve domain symbols and source-specific boundaries. Keep anchor points on straight edges away from corners. Reserve enough height for multiple side connections or width for multiple top/bottom connections. Repeated objects retain names, icons, and colors across views.

Position the name and icon as one group. Check the white space on both sides of the visible shapes, especially around an asymmetric tool or loop icon. A group outline should sit outside its children's arrows. If a horizontal line nearly runs along that outline, move one of them so the reader can follow the connection through the gap. In explanatory overviews, a title may be sufficient. Keep a short phrase or a few terms separated by middle dots when they help identify the object. Reserve circled numbers such as ① and ② for a meaningful reading order or a reference to nearby prose. Put detailed explanations in that prose and keep essential conditions visible where the reader needs them.

## [Overview and detail](../Visual_Authoring.zh-CN.md#总览与详图)

Use an inset when the reader needs both the system context and one object's internals. Mark the selected object and detail with the same identity and a restrained matching outline. For independently composed explanatory insets, use straight, arrowless magnification guides, typically diagonal, attached visibly to corresponding boundary locations. If a guide is obstructed, reposition the inset or selection so correspondence remains direct. Check endpoints after changing either frame, and give guides a distinguishable treatment from control or execution edges. A guide explains correspondence. A data or control relation still needs its own sourced connection.

Repeat a necessary name or cue inside the detail so it remains understandable when read separately. Use an ellipsis for omitted repeated peers when the number is schematic. Keep exact counts and coordinates when they are part of the explanation. On a narrow screen, preserve an accessible route between the selected object and its detail. See [hardware explanations](hardware.md) for registers, repeated compute units and logical-to-hardware mappings.

## [Arrows and labels](../Visual_Authoring.zh-CN.md#箭头与标签)

Start at the receiving port. A normal directed link ends in an open V made from two wings and a shaft. Place the tip at its intended port or next to an unframed result. Leave a short visible approach between the last bend and the arrowhead. In the permission example, the question leaves the decision at one point, and the answer returns at a second point. Trace both directions with a finger. Each should lead to a single destination. Keep the source's markers in faithful reconstructions and the discipline's symbols in professional diagrams.

Put the condition on a straight stretch of its own line. A label just above a horizontal shaft usually reads well. When two paths run close together, center the label on its shaft and give it a small backing in the local surface color. Keep the backing clear of other lines, arrow wings, nodes and junctions. If the words fill the entire segment, move the receiving box to make room. Check the remaining shaft at final size.

Route feedback where the reader can follow it, often around the outside. A dot marks a real join when two paths meet. Leave space or reroute where independent paths cross. For a rounded orthogonal bend, shape the centerline itself and limit the radius by the shorter adjacent straight. After reversing or shortening a route, check the tip, both wings and the straight segment entering the port. Keep sharp corners where the source or notation gives them meaning.

## [Icon density and meaning](../Visual_Authoring.zh-CN.md#图标密度与语义)

Which objects might someone confuse? In the permission figure, a person marks the human reviewer and a chip marks the optional classifier. A shield identifies the gate that decides. A check mark on the gate could suggest permission had already been granted. Keep a short name beside each symbol. When several small inputs belong to one group, a single icon on the group can be enough. In an attention diagram, Q, K and V already identify their inputs.

Judge the icons together at the size they will print. Temporarily cover their names. Can you still tell a person from a chip, or a crossed hammer and wrench from a screwdriver and wrench? Look at the black shape and its openings. A solid symbol can dominate a fine outline of the same height. Adjust the visible size or stroke, simplify cramped interior detail, or choose a better silhouette. Restore the names and compare how the icons sit beside the lettering. Once an icon identifies an object, use the same one in its detail view. Use text alone if an icon would suggest the wrong mechanism.

Preserve an SVG icon's viewBox, fill, stroke width, caps and joins when embedding it. Scale uniformly. An open line drawing can become a solid patch if its fill is lost. Inspect the smallest instance in the final page or export. For an SVG inserted into HTML, also check that its namespaced elements actually render. Use icons with a known source and permission for the intended use.

## [Color, weight, and scale](../Visual_Authoring.zh-CN.md#配色字重与尺度)

Choose the page theme, category colors and numerical scales separately. In a mechanism figure, use black type. Give the few names that mark a reading path enough weight to find at a glance. In the transfer figure, the operation names and COMMIT / ROLLBACK stand out. The balance condition and return codes stay at regular weight. Preserve mathematical bold where it identifies a vector or matrix. Keep the type hierarchy when zooming. In a narrow column, offer an overview, a full-figure link and a way to scroll at native size.

A named palette must resolve to declared source values or recorded derivatives in the actual figure source. A document label such as “Classic Paper C” alone does not establish palette use. Keep the source identity/hash and role mapping with a portable snapshot when needed; do not create a second palette authority or force a different hue for every node.

Color represents stable identity or emphasis, not a different hue for every rectangle. Groups may be white or restrained pale cool colors that let internal objects remain prominent. Express hierarchy through ownership, separators, alignment and whitespace before adding a large tint. If a layer band spans independent entities, check that it does not merge their boundaries or overpower data-field colors; local partitions may communicate the same correspondence more clearly. Source-defined continuous bands or intentional swimlanes can remain valid. Record original and derived values separately. Select quantitative scales under the specialist guidance; never assemble a heatmap from unrelated categorical colors.

Within a figure family, retain a role's hue across overview, detail and repeated examples. Use a declared lighter derivative when an interface, background or subordinate instance needs less emphasis. White interiors are useful when the outline, grouping and label already establish identity. Review an unexpected white block for a missing role assignment before recoloring it. Judge the whole composition at reading size, including the visual weight of filled icons and repeated labels.

<a id="可选字体不改变内容与比例"></a>
## [Typography](../Visual_Authoring.zh-CN.md#字体优先级与备选)

Declare a baseline font system for each figure and coordinated figure family. It covers the figure title, node titles, explanatory copy, field/property labels, arrow/edge labels, legends, captions and notes. Figure text without a declared exception inherits that baseline; smaller size, an edge-label class or a field name is not a reason to switch faces. Size and weight can establish hierarchy within the same family. Adjacent article prose and interface controls remain separate targets.

A purposeful multi-font design is valid when each exception has a semantic role, scope and reason: for example, literal code, mathematical/scientific notation, faithful source typography, or fallback for unsupported CJK/symbol glyphs. A field/property label is not automatically code. Preserve current user choices, established project rules and professional/source conventions; this consistency requirement neither selects one universal font nor authorizes old-figure batch restyling.

For **new icon-and-colored-outline mechanism diagrams**, the approved preference is **Chalkboard SE**, called paper-handwritten in the examples. Other fonts are alternatives. An explicit current request, established project typography, or faithful-reproduction requirement takes precedence. This preference does not restyle scientific values, code, or mathematical symbols. The earlier local mechanism pilot used Chalkboard SE; that does not identify the original paper author's font.

For **short-label conceptual teaching diagrams** within textbook detail, such as the CPU/GPU resource comparison, the user prefers **Chalkboard SE → Georgia → Avenir Next → the baseline sans-serif** (Arial in that comparison). Keep repeated resource labels such as Compute, Control, and cache levels at regular weight. Check legibility in the target host before choosing a face. Dense hardware datapaths, scientific figures, code, and formulas follow their own typography.

| Font | Use | Caution |
| --- | --- | --- |
| Chalkboard SE, preferred for this mechanism class | Few entities, short labels, black pictograms | Maintain precise geometry; avoid dense numerical or code typography |
| System sans-serif or Arial | Compact technical structures, dense labels, cross-tool editing | Verify the actual destination fallback |
| Avenir Next | Rounded pictograms and modern system overviews | Remeasure label widths and interior space |
| Georgia | Concept figures or a book-like appearance | Inspect small serifs; equations keep a mathematical font |
| Comic Neue, separately obtainable | An open handwritten candidate for portable distribution | Respect the upstream OFL; it is not identical to Chalkboard SE |

The gallery offers five local-font presets, preferring the handwritten preset in its first three mechanism scenes. No proprietary font is distributed or installed. Missing fonts follow the declared stack. See the [Comic Neue source and license](https://github.com/crozynski/comicneue) and [Apple's font list](https://developer.apple.com/fonts/system-fonts/); these examples are not journal-prescribed typography.

Changing a font preserves wording, object relationships, and type ratios. Check actual text bounds, baselines, interior clearance, icon gaps, and caption backings. Adjust spacing, wrapping, or container size before reducing selected text or squeezing it with textLength. A current-font SVG export records the family but embeds no font; verify licensing and rendering when transferring it. Preview choices do not rewrite the baseline sources.

After a font change, inspect every applicable text role, especially copy, fields, edge labels and notes rather than titles alone. Check inheritance and declared exceptions. A CSS family or `fonts.ready` does not establish the glyph supplier: use platform-font diagnostics when available and inspect actual characters, including mixed scripts, symbols and subscripts. Exercise unsupported-glyph fallback and check changed widths, baselines, interior/icon clearance and edge-label backings at the actual reading size. Keep content, viewport and type ratios comparable in Before/After evidence; automated findings and visual acceptance remain separate.

Check the paths readers actually use. In an interactive gallery, inspect redraw and the static view. Open each delivered export independently (for example SVG, PNG or PDF) and inspect the embedded figure in its intended host. Mark an unavailable host unverified. A PNG preserves its rendered glyphs; an SVG without embedded fonts still depends on the destination's fonts. Report that portability limit rather than claiming cross-system parity. In-bounds geometry does not certify the font system or comfortable spacing. The [typography-role fixture](../examples/08-type-roles.svg) and `tests/typography.test.mjs` reproduce a correct title with unintended copy/field/edge/note inheritance, and accept explicitly scoped code, math and CJK exceptions. They inspect actual glyph suppliers in the tested browser, not universal font suitability or every host.
