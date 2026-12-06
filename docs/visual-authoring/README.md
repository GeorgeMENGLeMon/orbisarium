# Visual Authoring 0.2.20

A local, experimental capability for source-grounded technical diagrams, trustworthy quantitative figures, editable rich text, and useful interaction. One package owns the shared rules; destination-project constraints remain in the project. This is neither a general drawing engine nor a full data-analysis framework.

## [Use and discovery](Visual_Authoring.zh-CN.md#使用与发现)

- In a new local Codex chat, invoke `$visual-authoring` with the source, reader question, and deliverable. For example, “Use $visual-authoring to revise the diagram at [path]. Readers need to follow the approval and return paths. Deliver editable SVG and preserve the project's colors.” Explicit invocation makes the intended skill clear.
- On another client supporting local skills, extract the package into a stable directory. From that directory, run `mkdir -p "$HOME/.agents/skills"` and `ln -s "$PWD" "$HOME/.agents/skills/visual-authoring"`. Inspect an existing same-name entry before changing it. Refresh the skill list or reopen the client if needed. Other agents may read the complete package directly; this registration mechanism is optional outside Codex.
- The retained `source-guided-learning-visuals` name adds technical specialization to the same workflow. This portable package does not require that alias, the original vault, or an installed plugin.
- The [reference index](examples/index.html) opens with a selection of works. Browse original paper figures, whole sites and products, or choose a preview by reader task. Rebuild after editing the [catalog](examples/reference-library.json) with `python3 examples/build_reference_library.py`. Catalog notes, selected previews and the comparison work offline; external originals open at their source. For discovery, start at the [source routes and comparison exercises](examples/index.html#discover). From the package, run `python3 scripts/discover.py > ../scan-first.json`. On a later run, use `python3 scripts/discover.py --since ../scan-first.json > ../scan-next.json`. Keep input and output paths distinct. The JSON preserves first-seen links, all current items, and failed sources. Reports are local input for review. Use the [offline exercises](examples/fixtures.html) to try the implementation patterns below.

| What to study | Where to look |
| --- | --- |
| Follow a mechanism | 01 groups a pipeline, 02 separates a request from its return, and 03 traces an authorization decision back from a user prompt. |
| Explain a result | In [04](examples/04-quantitative.svg), find the longest request, then read across its row to identify the most costly stage. In [06](examples/06-interactive.html), change the causal mask and follow one query through weights to output. |
| Try a presentation or check | [05](examples/05-rich-text.html) compares two table styles with identical content. [07](examples/07-components.html) lets you vary size and rate in a single-link transmission example. [08](examples/08-type-roles.svg) is a font regression specimen for titles, edge labels, notes and exceptions. |

Edit the [sample inputs](examples/cases.json) and run `python3 examples/build_examples.py` to rebuild. The three mechanism previews allow local [font comparisons](references/composition.md#typography). For actual glyph and fallback checks, run `node tests/typography.test.mjs` in the browser setup below.

## [SVG diagnostics](Visual_Authoring.zh-CN.md#svg-检查)

Run `node scripts/inspect-svg.mjs path/to/figure.svg --out report.json`.

Use modern Node, Playwright, and Chromium. `VISUAL_PLAYWRIGHT_MODULE` may point to an existing module; `VISUAL_BROWSER_EXECUTABLE` may point to an existing browser. Otherwise normal module resolution and the Playwright browser are tried. The checker installs nothing, blocks network access, disables input scripts, and never edits the source SVG. A requested font family is not proof of the font actually used.

Diagnostics cover duplicate IDs and references, transformed text bounds, declared `path`/`line`/`polyline` edges, captions, and measurable open-V arrow wings. Optional caption metadata uses `g[data-edge-label="edge-id"]` containing text and `rect[data-label-backdrop]`; the edge has a stable ID, optionally inside `g[data-edge]`. An opaque backing may mask its own shaft; it may not obscure an unrelated edge, node, tip, or wing. Transparent colors and unknown paint are not assumed opaque. Unassigned nearby labels, unfamiliar markers, external images, filters, and other unmeasurable geometry require review. The tool does not establish factual correctness or detect every possible collision.

General node-to-node collision checks, node-port correctness and zoom-guide endpoint matching are not implemented by this checker. Review them in the actual figure. Supported markup and geometry determine diagnostic coverage.

Reports are JSON only. The checker refuses the source path, an inode alias of the source, or an unrelated existing output. Exit 0 means no recognized errors, potentially with review items; 1 means detected errors; 2 means input or dependency failure. Visual and semantic review remain necessary.

## [Maintenance and export](Visual_Authoring.zh-CN.md#维护与导出命令)

Consumer projects proactively return material problem/repair feedback to the user-authorized maintenance chat after local verification. The [feedback procedure](references/evolution.md#cross-project-feedback) owns the concise report, verified authorization, single-writer boundary and unavailable-tool fallback. Machine-local routing is stored outside this portable package in `~/.config/visual-authoring/feedback.json`. Existing chats must read the updated skill; this is task-driven behavior, not background monitoring or automatic acceptance of every suggestion.

Update the relevant existing rules when a reusable decision is confirmed or a repeatable defect is fixed. Follow [maintenance](references/evolution.md), including same-task Chinese synchronization.

- `python3 scripts/docs.py --check`: detect missing, duplicate, or stale Chinese sections against the current English sources. It does not translate or certify meaning.
- After actually updating and reviewing the Chinese prose, run `python3 scripts/docs.py --stamp-reviewed` to record the reviewed English hashes. Never use it to hide an untranslated change.
- `python3 scripts/package.py --check`: compare the working files with the manifest, including documentation synchronization. A stale result is read-only and exits nonzero.
- `python3 scripts/package.py --out /path/to/visual-authoring-latest.zip`: create a bounded, self-contained package with a version, checksums, licenses, and relative references. Export refuses stale translations. Read back the archive after creation.

For museum changes, run `node tests/reference-library.test.mjs` with the same Playwright settings as the SVG checker. It exercises each reader route, image comparison, search, return navigation and offline fallback. Rebuild affected examples before exporting. Unpack anywhere for offline reading. Palette data is a traceable derivative, not a competing source catalog; refresh it from its declared owner. Third-party resources retain their own licenses. No proprietary fonts, source papers, private knowledge prose, application installers, or host-theme replacements are included. External copies are snapshots and must be explicitly refreshed. Provenance and extraction boundaries are recorded [here](references/provenance.md).
