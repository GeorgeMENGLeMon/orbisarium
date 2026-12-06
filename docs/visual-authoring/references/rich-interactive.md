# Editable rich text and useful interaction

## [Rich text](../Visual_Authoring.zh-CN.md#富文本)

Keep natural prose. Do not place every paragraph in a colored card to exhibit the palette. Headings, quotations, equations, code, tables, sources, and captions stay natively editable; do not flatten a whole Markdown article into an image or unmaintainable HTML. Interface-language changes do not translate content unless requested.

Use image/text layouts or simple links for people and resource entries according to the reading task. Preserve original aspect ratios and distinguish original assets from display copies. Identify the object and scope in the figure or its adjacent editable caption. Include the figure number when the text cites it by number. For sourced figures, credit the source and link the original image when available. Long captions wrap naturally. Do not enlarge a source book cover to dominate the whole reading screen by default.

Grid tables support cell-by-cell lookup; three-line paper tables support orderly horizontal comparison. Select through the host or local styling; both can coexist without rewriting cells. Align numbers by meaning, with explicit units and precision. Visually wrapping a long identifier must not change its copied value. Wide tables use local scrolling or a clear full-table entry.

Choose horizontal viewing or visual wrapping for long code lines while preserving bytes and syntax highlighting. Ordinary code, a diff view, and editing history are different capabilities. If a host lacks a dedicated diff panel, state the difference rather than fabricate revision history. Use real math typesetting and preserve symbols, dimensions, and conditions.

## [Interaction](../Visual_Authoring.zh-CN.md#交互)

Start with a statically readable explanation. Add an operation that reveals a dependency or resolves a misunderstanding: a step, parameter change, semantic focus, or original-image comparison. Decorative content does not need Play or Reset. In the [Attention example](../examples/06-interactive.html), the static table and interactive rows use the same Q, K and V from [the example data](../examples/cases.json). With the causal mask enabled, the first query returns the first value vector. The [offline component example](../examples/07-components.html) implements object focus, steps, validated parameters, a linked chart, a checklist and editable exports in one small teaching case. Reuse a pattern when it answers the current reader question; do not add every control by default.

Maintain object identity and linked numeric/formula state. Show parameters and their real domain. Support keyboard access, visible focus, Escape cancellation, and reset. Hover information also needs focus/click access; touch cannot depend on hover. Selection, buttons, inputs, and gestures must not compete ambiguously.

For a stepwise transformation, connect the current operation, the exact fields or state that change, and the corresponding handoff or return path. Derive these cues from the same step model and retain object colors. Treat addition/removal, inspection and representation changes separately: encoding a frame as a signal does not remove its headers. Mark the relevant operand span when a formula such as PDU/SDU explains that handoff. In a state-only view without transfer, do not invent a path just to complete a highlight pattern. Check representative forward and reverse steps against the visible input/output and direction. An optional object-selection focus must remain distinguishable from the active execution step.

In narrow columns, collapse nonessential inspectors while keeping readable text. Give complex fixed figures native-size scrolling and overview. Locate the complete object needed for the answer, not just its title: a frame may need both its header and trailer, and a port relation needs its shaft and both arrow wings. If native-size scrolling cannot make that relationship readable, provide a coherent local detail and a route back. Test actual visibility after navigation; page-wide overflow checks or a tiny fit-to-width overview do not prove detail readability.

When adding motion, preserve one authoritative step while transitions and scrolling run. Cancel or supersede obsolete animations and pending callbacks on rapid stepping, cancellation, reset or view changes; an old transition must not restore an old highlight or scroll destination. Honor reduced-motion settings, including when changed during playback, and keep the final explanation equally available without motion. Exercise rapid forward/backward steps, reset and overview/detail switching before and after settling, plus the reduced-motion path. A static or immediate update does not need animation; durations and easing stay local choices.

Keep the application shell neutral and independent of artwork colors, with weak resting boundaries and clear hover/focus feedback. Remove production-process reminders from the final panel; retain states, provenance, and limitations that affect the user's choices.

Recheck actual clicks, keyboard operation, parameter boundaries, cancellation, reset, reopening, and required offline/export behavior. Desktop narrow-width tests do not establish physical touch support; working controls do not establish learning outcomes.
