# Density and Edge Cases

All metrics refer to the 2026-10-04 local snapshot, not live internet totals. Full measurements and IDs: [density-audit.json](density-audit.json). Lengths below are Unicode code points, **not pixel widths or UTF-16 annotation offsets**.

## Strings and identity

| Case | Measured value | Design-validation implication, not an approved design change |
|---|---|---|
| Longest entity name | 48 characters: `Tsinghua NLP and Social Humanistic Computing Lab` | Exercise full profile heading and compact graph label separately. Keep full name accessible when a label is shortened; do not shorten stored identity. |
| Other long identities | HKUST Brain Language and Computation Lab (40), NVIDIA Learning and Perception Research (39) | Test 300px list and minimum-width inspector with real names, not only short personal names. |
| Longest event title | 202 characters: Imagine Cup title with Facebook/Twitter/privacy-control text | This is an extraction-quality defect as well as a wrapping stress case. Do not silently “polish” the stored title in the fixture. |
| Long legitimate-looking titles | Two 119-character entries: TRIBE v2 and Gemini CLI | Multi-line row titles should not collide with timestamps/unread marker. “Legitimate-looking” is not content verification. |
| Longest source label | 71 characters: `Tree of Thoughts: Deliberate Problem Solving with Large Language Models` | A source may be named after a paper, not a short brand. Full value belongs in accessible detail, even if compact metadata clips. |
| Long relationship labels | 28: `Directory research direction`; 36: `Recommended reading (not authorship)` | These are the fixture's semantic labels, **not observed DB edge labels**, because the edge table is empty. Exercise the inspector/tooltip and don't force every label onto the graph. |
| Duplicate normalized names | 0 exact collisions among 140 canonical entities | No honest two-person same-name success fixture can be delivered from this snapshot. Do not manufacture a second Hao Zhang. |
| Shared identity URLs | 5 URL groups involve 15 entities | URL equality must not merge a person with their lab, or multiple people using a faculty directory. |

Real identity collision trap: `atlas_person_hao_zhang_ucsd` and `atlas_uni_ucsd_hao_ai` share `https://haozhang.ai`, but one is a person and the other a research group. The same-name warning in the person record is useful for a caution state, not evidence of two resolved people. Other shared URLs include Stanford faculty, EPFL DLAB, Tsinghua KEG and NVIDIA DAIR.

The directory also preserves a legacy `person_dair_ai` identifier for an **organization**. Render `kind`, not a type inferred from an ID prefix. Parent institutions, specific teams and seminars must retain their different kinds.

## Profile density

| Person | Channels | Directions | Recommended links | Sourced career / education | Local activity |
|---|---:|---:|---:|---:|---:|
| Tri Dao | 4 | 2 | 3 | 0 / 0 | 0 |
| Percy Liang | 1 | 1 | 0 | 0 / 0 | 0 |
| Lilian Weng | 1 | 0 | 0 | 0 / 0 | 0 |
| Hao Zhang (UC San Diego) | 4 | 2 | 3 | 0 / 0 | 0 |
| Shunyu Yao | 1 | 0 | 0 | 0 / 0 | 0 |

These are directory-rich/medium/sparse cases, not a claim that a rich LinkedIn/Scholar-style biography has already been collected. Across the full directory, 40 targets lack topics, 100 lack recommended works and 18 lack a canonical identity URL. An X channel can exist without a canonical identity page. Section omission/empty states must preserve the distinction between missing information and a person having no career or works.

## Graph density

The full derived association set has **260** edges. It connects targets to explicit directory topics and recommended links, with a maximum direct degree of **5**. There are no factual collaboration/employment edges in the local DB.

| Fixture | Nodes | Edges | Hop budget | Expected test |
|---|---:|---:|---:|---|
| Small, Tri Dao | 6 | 5 | 1 | Sparse local space, long URL labels for some recommended links, no invented inner factual ring. |
| Medium, AI infra | 15 | 14 | 2 | Person/team/concept/work differentiation; explicit truncated-neighbour state. |
| Denser, AI infra | 22 | 23 | 3 | Shared works and extra topic connections; label priorities under tighter space. |

The denser case is **more nodes**, not a high-degree social graph. It cannot validate a 50-neighbour collaboration hub. Retain that as a coverage gap rather than multiplying relationships. A selected Concept is valid; no person/lab must be fabricated to serve as the graph centre. A shared recommended work does not prove coauthorship.

## Reader size and extraction quality

Current cleaned bodies span **216–378,626 characters**. The maximum is the captured Fei-Fei Li Stanford profile, which is much larger than a typical news article. A single universal “short article” scroll test would miss this distribution.

Delivered local Reader cases:

- **249 characters**, Stanford SAIL announcement, `norm_9f6b67e54f883e07`.
- **50,745 characters**, Project Swap, `norm_wb_c4f6b71acc4936ffd81d9a07`.
- **216 characters**, Copilot SDK for Java, `norm_3b194bb0d8131b6d`: the body is an author biography rather than the titled article.

Each current original and representation passed a checksum comparison. The third case demonstrates why checksum integrity is not extraction completeness. Longer pages can also include navigation, bibliographies or repeated content; this audit does not certify all 110 bodies editorially.

The shared fixture excerpt limit is **240 characters**, so the shared payload by itself is not a long-document rendering test. Use the local-only body companion for that check. Avoid treating Markdown links/images/HTML as executable content. Fetching referenced media is outside this audit and should not happen automatically during fixture import.

## Timeline time, binding and status

- Capture dates in **Asia/Shanghai**: 99 entries on **2026-08-12**, 11 on **2026-09-27**. Grouping raw UTC string prefixes would incorrectly label the first group August 11.
- No captures fall in **2026-10-02 through 2026-10-04**. An honest current three-day Home is empty. The archive scenario exposes 22 actual entries across two day groups; dates are never shifted to make Home look active.
- 89 entries lack publication timestamps; 96 lack authors. Display capture time as capture time. Don't interpret directory review dates as event dates.
- Only the 10 new Anthropic-linked entries have event entity bindings; 100 archived/other entries do not. Use an explicit unbound-source fallback, not a guessed researcher portrait or organization link.
- Registered capture sources are not all healthy. Of the 3 manually refreshable source health rows: Anthropic recorded success, OpenAI and Google DeepMind recorded failure on September 27. This is historical health, not a live uptime check.

## Responsive validation recommendations

No widths, fonts, spacing or layout were changed. These are inputs to the existing design's QA:

1. Reuse Approved Figma dimensions and the current Make minimum widths as test conditions, not as newly approved specs.
2. Current Make discussion claims Graph minimum **520px** plus Inspector **360–440px**. With a nav rail and dividers, both cannot fit a narrow viewport. Validate existing collapse/return behaviour before interpreting overflow as a data problem.
3. Exercise 48-character identities, 71-character source labels and 119/202-character titles at the minimum pane sizes. Measure text in the actual chosen font; character counts do not prove a safe pixel minimum.
4. Require wrapping/breaking for long URLs in work names. Do not replace missing work titles with invented paper names to make a row prettier.
5. Ensure hover/source revelation, unknown timestamps and optional profile sections do not shift controls or hide the reading content.
6. Recompute annotation offsets from the chosen text renderer's semantic block, never from the excerpt's code-point range or screen coordinates. Evidence-success and existing-annotation-success visual states remain untested with real records.

Rendered desktop/mobile screenshot acceptance was intentionally **not performed**: this is data/contract delivery and no fixtures were wired into an application. These measured cases are ready for that next, separately scoped check.
