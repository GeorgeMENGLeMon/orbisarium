# Figma Make — V0.3 Product Feel Pass

Use this in Plan mode first.

```text
Refine GetInformation into a mature, premium research product.

This is NOT a feature-expansion pass.

Do not add new primary product areas, workflows, or capabilities in this pass.

Focus only on the current core surfaces:

1. Home / Entity Timeline
2. Library / Local Semantic Space
3. Person Profile
4. Reader + Context transitions

The goal is not merely to make every component look cleaner.
The goal is to establish a coherent product-level art direction.

Read the attached/current design and prototype as functional context, but apply the following Product Feel principles.

==================================================
1. PRODUCT FEEL TARGET
==================================================

The product should feel:

- calm
- editorial
- spatially coherent
- premium but restrained
- information-dense without feeling busy
- modern but not generic SaaS
- closer in finish quality to mature products such as ChatGPT, Notion, and Readwise Reader

Do NOT imitate another product directly.

GetInformation must develop its own recognizable signature.

==================================================
2. SIGNATURE INTERACTIONS
==================================================

The two signature interactions are:

A. Entity Timeline
B. Local Semantic Space

These should receive the highest visual and interaction quality.

If other controls compete with these signatures, reduce the controls.

==================================================
3. REMOVE CHROME
==================================================

Reduce visible UI chrome substantially.

Target:
- remove unnecessary borders;
- remove unnecessary pills;
- remove containers that can be expressed through spacing;
- avoid turning every state into a chip;
- avoid turning every information group into a card.

Use:
- whitespace;
- alignment;
- typography;
- subtle surface changes;
- proximity;
- motion.

Rule:
If an element can disappear without harming comprehension or control, remove it.

==================================================
4. VISUAL HIERARCHY
==================================================

Every screen should clearly separate:

1. primary content
2. supporting context
3. controls
4. system/background information

Only primary content and supporting context should dominate visually.

Controls should recede when idle.

System metadata should be quiet.

==================================================
5. TYPOGRAPHY
==================================================

Use Geist Sans as the primary editorial/product typeface.

Use Geist Mono sparingly for:
- timestamps
- technical metadata
- Dashboard-like operational detail

Do not let Mono dominate Home, Reader, or Person Profile.

Reduce typography to a small role system:

- Display
- Title
- Section
- Body
- Meta

Avoid creating a unique font size for every component.

Tune line-height, measure, and spacing optically rather than mechanically.

==================================================
6. SPACING RHYTHM
==================================================

Use a restrained spacing vocabulary:

4 / 8 / 12 / 16 / 24 / 32 / 48

Allow optical exceptions, but avoid arbitrary per-component spacing.

The screen should breathe.

==================================================
7. RADIUS HIERARCHY
==================================================

Do not default everything to the same radius.

Suggested hierarchy:

- 4px: tiny controls/status
- 8px: controls/popovers
- 12px: major floating surfaces

Large content areas should often need no visible rounded container at all.

==================================================
8. ICON SYSTEM
==================================================

Use one coherent icon family or one consistent icon grammar.

Normalize:

- stroke weight
- optical box
- corner geometry
- active treatment
- hover treatment

Do not mix ad-hoc SVG styles.

==================================================
9. MOTION CHOREOGRAPHY
==================================================

Do not add animation everywhere.

Motion must explain spatial continuity.

Use a coherent motion system:

- micro: ~90ms
- control: ~140ms
- panel: ~180ms
- spatial: ~240ms

Use one consistent easing family.

Important choreographies:

HOME:
event selection
→ selected node emphasis
→ Reader content transition
→ stable shell

LIBRARY:
node click
→ node becomes/reinforces center
→ neighbors settle/reflow
→ profile content updates
→ right context updates

CONTEXT:
Context ↔ Evidence
should feel like the same side rail transforming, not page navigation.

==================================================
10. ENTITY TIMELINE POLISH
==================================================

The vertical line must pass through entity nodes.

The entity node is not decorative avatar UI.
It represents:

entity @ time

The timeline should read naturally as:

At this moment, this entity published / changed / did this.

Time, entity, and event should form one visual sentence.

Avoid:
- detached spine column;
- feed-card appearance;
- excessive controls around the timeline.

The timeline must feel distinctive enough to become a GetInformation signature.

==================================================
11. LOCAL SEMANTIC SPACE POLISH
==================================================

The graph should feel spatial and alive.

Prioritize:
- selected entity as center of gravity;
- draggable nodes;
- spring/force response;
- smooth re-centering;
- quiet labels;
- semantic edges;
- graph continuity while profile changes.

Avoid:
- static diagram feeling;
- whole-canvas drag as the primary gesture;
- dense permanent edge labels;
- decorative 3D.

Do not add 3D unless it materially improves comprehension.

==================================================
12. PERSON PROFILE POLISH
==================================================

The profile should feel like a mature research identity page, not a README or database inspector.

Use:
- portrait/logo when reliable;
- name;
- role;
- organization;
- concise research identity;
- external source/profile links;
- biography;
- career timeline;
- representative work;
- recent signals;
- related entities.

Remove implementation/debug language.

Do not expose internal graph-selection wording.

==================================================
13. CONTENT REALISM
==================================================

Where possible, use realistic high-quality content structure:

- portraits/logos;
- source icons;
- publication titles;
- venue/source names;
- role/org labels;
- representative links.

Do not invent authoritative facts.

Prototype data must remain clearly non-authoritative where needed.

==================================================
14. COPY CLEANUP
==================================================

Remove any text that sounds like implementation notes or design specs, such as:

- selected from local semantic graph
- desktop pane target
- future drag range
- debug review-state explanations

User-facing copy must speak only in product/domain language.

==================================================
15. HOME + LIBRARY FIRST
==================================================

Do not polish five mediocre pages.

Make Home and Library excellent first.

Signals / Research / Dashboard can remain structurally planned but should not consume polish effort in this pass.

==================================================
16. PLAN OUTPUT
==================================================

Do not Build yet.

Return a Product Feel Plan with:

1. what UI chrome will be removed;
2. what visual hierarchy will change;
3. typography role changes;
4. spacing/radius system;
5. icon-system decision;
6. Home timeline composition changes;
7. Library graph composition/interaction changes;
8. Person Profile composition changes;
9. Reader/Context choreography;
10. motion tokens/easing;
11. specific implementation/debug copy to remove;
12. a before → after summary for Home;
13. a before → after summary for Library;
14. visual risks / tradeoffs.

Important:
Do not propose new features.
Do not expand the IA.
Do not add more cards, chips, panels, or controls unless absolutely necessary.

The intended outcome is not “more UI”.
It is a more coherent, quieter, more recognizable product.
```
