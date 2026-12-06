# Shared authoring and acceptance workflow

This is the only common authoring loop. It applies to the current requested work, not automatic vault-wide audits, old-figure redraws, or theme changes. Use plain text, an existing source figure, a list, or a table when that answers the question; there is no diagram or component quota.

## [Establish the input](../Visual_Authoring.zh-CN.md#信息就绪)

Read the actual content and necessary sources. Identify the reader's question, objects, relationships, conditions, source version/location, target host, and deliverables. Reuse verified inputs. Resolve routine research gaps directly; ask only about unresolved facts or scope that materially change the work.

For a discovery request or a consequential unfamiliar design choice, identify the reader task or what makes a work worth revisiting on an open-ended visit. Consult [scenario selection](reference-library.md). Use the [reference library](../examples/index.html) as a starting point. Read the relevant creator feed or archive, then follow an independent route such as a conference program, publication index, bibliography, or component maintainer's examples. Search by the design problem across media, even when the user supplied a video. The [feed reader](../scripts/discover.py) lists candidates from the registered RSS/Atom sources; a feed covers its published window. Use author archives for older work and record failed sources separately. Keep the source route, work identity, and direct link so another chat can repeat the search. A known-item recovery tests retrieval; it cannot establish discovery of unseen creators.

Inspect the original and compare two treatments of the same reader task. Trace an action to a visible consequence, name the trade-off and a case where the alternative wins. Identify original work, reconstruction, implementation, and test fixture; distinguish played, operated, source-inspected, and metadata-only evidence. Keep an uninspected video as a lead. Recommend works with a concrete design observation or a reason to revisit; a scan may produce none. Keep confirmed user choices separate from editorial recommendations. When the user prefers one treatment, retain the reason and scope with the case, then test it on different material before promoting it. Run discovery on task demand or on a user-authorized schedule. Routine figure repairs can use established precedents.

Preserve useful explanations, derivations, formulas, code, examples, and provenance. Edit transitions, repetition, and confirmed errors only as needed. Distinguish faithful reproduction, a new composition based on prose, and a design proposal. Keep unknown relationships unknown; do not invent connections for symmetry. Respect the requested language, representation, and user-controlled overall zoom.

## [Decide before implementation](../Visual_Authoring.zh-CN.md#动手前完成判断)

During modeling and selection, settle a short internal **Figure Decision Brief**: reader question; whether text, a formula or an existing figure suffices; sourced objects/relations/states/values; essential detail and omissions; reading path; structure; and reasons for the style and medium at the target size. Decide structure, style and carrier separately. Reuse established choices; do not generate a user-facing report per figure.

Anticipate the likely failures of the chosen structure while arranging it. For a connected mechanism, reserve ports, labels, return paths and arrow approaches. For an architecture, verify group membership and source-supported connectivity before packing boxes. For an inset, match the selected instance and straight zoom guides before fixing the frames. Apply the relevant specialist guidance and carry these constraints into the first draft.

## [One loop](../Visual_Authoring.zh-CN.md#一次共同循环)

1. **Model the explanation.** Define a question the finished output must answer. Extract objects, actions, directions, conditions, values, and boundaries. Independently work through a representative example or calculation when needed. Organize the complete explanation before choosing its display.
2. **Select structure and medium.** Use lists/trees for simple ownership and tables for comparison. Use a diagram for relevant flow, time, state, space, or quantity. Select style for the reading task and tools for editability and the target host. Reuse a mature source and validate one useful small sample first.
3. **Create an editable version.** Keep semantic identity and provenance independent of layout. Preserve native prose, math, code, and tables. Source, derived output, and embedding must refer to the same revision. Respect resource licenses. Make a useful static explanation before adding interaction that improves understanding.
4. **Check meaning.** Verify names, ownership, directions, conditions, units, formulas, indices, values, legends, and sources. Distinguish measured results, synthetic teaching data, and unquantified schematic marks. Appearance is not mechanism or calculation evidence.
5. **Inspect the actual rendering.** In the intended host, inspect normal reading width and required narrow widths, both overview and native-size detail. Check baselines, long labels, subscripts, type ratios, groups, icons, spacing, centering, complete arrow tips and both wings, incoming shafts, bends, label ownership, clipping, and scrolling. Resolve crowding by layout, grouping, direction, or focused views rather than shrinking selected text.
6. **Exercise behavior and exports.** Operate actual links and controls; check keyboard access, cancellation, reset, and relevant parameter boundaries. Independently open requested exports and check that their expected content actually renders; valid dimensions or partial output are not completion. Recheck the final revision and its embedding after a change. Mark unavailable hosts, devices, and export chains as unverified.
7. **Read the whole explanation again.** Answer the acceptance question by following the displayed path. Ensure figure, prose, caption, and provenance support one another; essential information must not exist only on hover. Report results and material limits, retain a proportionate recovery point, and keep production-process panels out of the knowledge prose. Incorporate confirmed reusable lessons under [maintenance](evolution.md).

This is an iterative loop, not a fixed approval waterfall. Repair semantic errors at the source, composition errors in layout, appearance errors in the local profile, and host errors in the corresponding adapter. Valid source, passing diagnostics, screenshots, exports, and actual reader comprehension are different evidence.

## [Review before the first handoff](../Visual_Authoring.zh-CN.md#首轮交付前主动自查)

Apply these questions to the rendered draft during the loop. Give meaning, overall composition and fine geometry separate attention so success in one does not conceal a defect in another. Solve routine design problems autonomously using the sources and accepted preferences. Ask the user when a material fact, scope choice, or new visual tradeoff remains unresolved.

| Review question | Inspect and act |
| --- | --- |
| Can a new reader answer the acceptance question by following what is visible? | Trace one concrete input through decisions, execution and the relevant result or return. Investigate an isolated necessary node, missing direction or ambiguous junction. |
| Does the picture suggest a fact the source does not support? | Check physical placement, unit counts, scheduling, timing and storage metaphors. Distinguish containment, connectivity, sequence and magnification. |
| Can each label, color and repeated object be matched without guessing? | Follow the complete edge under each label. Compare names, indices, color roles and selected instances across views. |
| Is the emphasis serving the reader's task? | Check the main path, framing, space and icon legibility. Read the rendered figure, interface and adjacent prose. Try the task without a secondary heading, caption or README-style instruction. Delete authored copy if its removal preserves what readers can identify, understand or do, including recovery from errors. Compare several entries in a collection and state shared context once. Keep figure numbers, attribution and limits where readers need them. |
| Can the required detail fit at the chosen type scale? | Reserve ports, edge labels, arrow approaches and both wings before packing nodes. Adjust spacing, alignment or the overview/detail split when crowded. |
| Does the delivered revision still work at its actual viewing sizes? | Inspect both the embedded figure and requested export. At narrow widths, check local scrolling and the path from a selected object to its detail. |

For each discovered issue, identify the visible symptom, its likely cause, a specific change and the part to recheck. Render the repaired revision again, then revisit affected paths and any displaced labels or ports in the actual output. Continue while a concrete defect remains and an in-scope repair is available. Stop when the reader question is answerable, known defects are addressed and relevant display/export checks have passed or have an explicit access limit. Additional aesthetic variants need a meaningful unresolved choice. Do not manufacture more rounds to satisfy a count.

Keep review reasoning brief and distinguish three outcomes, rather than one overall green status:

| Gate | Evidence and limit |
| --- | --- |
| **Semantic Correctness** | Sourced objects, conditions, directions and quantities; independently trace the worked example. Geometry cannot establish this. |
| **Visual Legibility** | Inspect complete final rendering, main path and required detail at the actual reading sizes. A source-only or diagnostic-only inspection leaves this unverified. |
| **Teaching Effectiveness** | The author can check the visible answer path; actual comprehension or learning benefit remains unverified without reader evidence. |

These are outcomes within the same loop, not three additional workflows or automatic certificates.

## [Completion](../Visual_Authoring.zh-CN.md#完成条件)

The affected content and behavior have been checked; discovered defects are repaired and rechecked; editable sources and final delivery agree. User visual approval, physical touch, printing, learning outcomes, and untested environments retain separate statuses. Shared changes receive representative regression of known affected consumers; routine local edits do not trigger unrelated full-suite work.

Do not try to enumerate every future defect. Add a newly demonstrated issue to the appropriate existing check or example, and broaden a rule only when cross-case evidence supports it.
