# GetInformation WebUI First Vertical Slice V0.1

Status: local reading/manual acquisition, evidence/target views, and version-bound annotations implemented; automated research pending.

Updated: 2026-09-28.

## Reading-loop checkpoint (2026-09-28)

Evidence Inspector now uses the current source version and shows an explicit gap
when no source-bound claim can be checked. A person/Lab opens a full local profile
without replacing the selected event; returning restores its reading position.
Highlight and optional Note persist in local SQLite with document version, body
fingerprint, block, UTF-16 selection range, and exact quote. Old-version notes
remain marked for review rather than silently moving. Cross-block selections are
explicitly unsupported. The [Figma implementation map](figma-workbench-alignment.md)
links nodes to components and data; none of this adds automatic analysis or collection.

## Dogfood checkpoint (2026-09-27)

The user superseded the teaching-first assignment with implementation-first dogfood.
See [Workbench Dogfood v0.1](workbench-dogfood-v0.1.md) for the delivered local
reading, persistence, safe intake, and verification scope. Synthetic lesson
fixtures remain test-only; their interaction checks now run in the normal suite.
Highlight/Note persistence arrived in the following reading-loop checkpoint; AI research remains outside the delivered subset.
See the [Figma implementation map](figma-workbench-alignment.md) for exact node
references, implemented Focus/Context behavior, and remaining design differences.
The original teaching checkpoint below records the earlier decision, not current
implementation instructions.

## Teaching checkpoint (2026-09-27)

[Session 01](../../webui/README.md) prepares an isolated React/TypeScript/Vite
environment, synthetic fixtures, and separate starter/lesson checks. The user
chose to implement the CSS Grid layout, TimelineItem, and selectedEventId flow
themselves. These exercises are intentionally unfinished; the starter is not
interaction parity with Figma and does not complete this vertical slice.
No backend routes, collection jobs, model calls, or cloud resources are changed.

## Goal

Turn the validated Figma workbench into one real end-to-end research-reading loop using existing GetInformation data.

The slice should prove:

`real event → timeline → Reader → Context/Evidence → Target Profile → user annotation persistence`

without attempting to implement the full long-term control console.

## Existing architecture alignment

The repository already plans a React/TypeScript/Vite WebUI consuming FastAPI under `/api/v1`.

This slice should reuse that direction rather than introduce a second frontend stack.

Long-term pages such as Dossiers, Paper Atlas, Foresight, Operations, and the full research control console remain outside this first slice.

## Scope

### In

- desktop workbench shell;
- chronological timeline projection;
- Focus Lens entity filtering;
- active Event selection;
- Reader document projection;
- Context Rail;
- Evidence Inspector;
- Target Profile;
- text-range Highlight;
- optional Note on a highlight;
- one persisted annotation path;
- basic read/unread state;
- loading / analyzing / missing-evidence states.

### Out

- Saved Lens packs;
- multi-tab Reader Working Set;
- Compare mode;
- Split View;
- PDF reader;
- OCR pipeline;
- graph-first navigation;
- final branding/theme;
- AI-generated explainer figures;
- mobile-first layout.

## Product acceptance scenario

A user can:

1. open the Workbench;
2. see real current/recent Events;
3. focus the stream on one or more Entities;
4. select an Event and read its synthesized/structured Reader view;
5. inspect provenance/evidence without leaving the Reader;
6. open the associated Target Profile;
7. return to the Event;
8. select an arbitrary text range;
9. create a pale-yellow Highlight;
10. optionally attach a Note;
11. refresh/reopen and see that annotation persist.

If any step depends on fixture-only fake data, the slice is not complete.

## Frontend structure

Suggested initial files:

```text
webui/src/
  app/
    App.tsx
    router.tsx
  pages/
    WorkbenchPage.tsx
    TargetProfilePage.tsx
  features/
    timeline/
      Timeline.tsx
      TimelineItem.tsx
      FocusLens.tsx
      FocusSelector.tsx
    reader/
      Reader.tsx
      ReaderBlock.tsx
      ContextRail.tsx
      EvidenceInspector.tsx
    annotations/
      SelectionToolbar.tsx
      HighlightLayer.tsx
      NotePopover.tsx
    targets/
      TargetProfile.tsx
  api/
    client.ts
    types.ts
  styles/
    tokens.css
    global.css
```

Prefer feature boundaries over page-specific duplicated components.

## API projection targets

Endpoint names are suggestions; response semantics matter more than exact paths.

### Timeline

`GET /api/v1/workbench/timeline`

Inputs may include:

- entity IDs;
- time window;
- unread-only later.

Returns `TimelineItemView[]`.

Minimum logical fields:

- event ID;
- title;
- published/observed time;
- primary entity;
- source label;
- processing state;
- evidence state;
- read state.

### Reader

`GET /api/v1/events/{event_id}/reader`

Returns `ReaderEventView`.

Minimum logical fields:

- event/document IDs;
- title;
- target/source metadata;
- semantic content blocks;
- claims;
- evidence summary;
- related events/connections;
- processing/evidence state.

### Evidence

`GET /api/v1/events/{event_id}/evidence`

Returns an `EvidenceInspectorView` grouped by Claim.

### Target Profile

`GET /api/v1/targets/{target_id}`

Returns `TargetProfileView`.

### Annotation

`POST /api/v1/annotations`

`PATCH /api/v1/annotations/{annotation_id}`

`DELETE /api/v1/annotations/{annotation_id}`

`GET /api/v1/documents/{document_id}/annotations`

The first implementation should support block-text anchors only.

## Annotation V0.1 payload

Logical shape:

```json
{
  "annotation_id": "...",
  "document_id": "...",
  "block_id": "...",
  "start_offset": 17,
  "end_offset": 61,
  "quote_text": "...",
  "kind": "highlight",
  "color": "yellow",
  "note": null,
  "created_at": "..."
}
```

A Note may either update the highlight or become a sibling annotation linked to the same anchor; choose one representation after repository/schema review.

Do not reuse evidence-span rows for user annotations.

## Selection implementation direction

For semantic HTML/React Reader content:

1. use browser `Selection` / `Range`;
2. resolve the selection to stable Reader block IDs;
3. record start/end text offsets plus quoted text;
4. persist the annotation;
5. re-render the range using the annotation layer.

The first slice should reject unsupported cross-block selections if stable anchoring is not yet implemented correctly, rather than persisting ambiguous offsets.

After same-block anchoring is proven, extend to multi-block selections.

## PDF boundary

Do not add OCR to the first slice.

Future PDF behavior:

- text-layer PDF → use text selection plus page/rectangle anchors;
- image-only PDF → OCR plus coordinate mapping;
- both reuse the same higher-level annotation model.

## Initial-state experiment

Implement both UI states cheaply:

- `GuidedStart`: first/highest-priority visible Event active;
- `NeutralStart`: no Event active, quiet empty Reader.

Dogfood one as default, but keep the other as a selectable prototype/feature-flag path until the behavior is decided.

## Motion / overlay defaults

- Event selection: Instant;
- Apply Focus: ~100 ms dissolve;
- Evidence Inspector: ~180 ms ease-out transition;
- Focus Selector: anchored compact popover;
- Highlight toolbar: compact anchored transient palette.

Production positioning should be dynamic; Figma manual offsets are not implementation coordinates.

## State handling

Required visible states:

- timeline loading;
- timeline empty;
- Event selected;
- Reader loading;
- Raw;
- Analyzing;
- Complete;
- Failed;
- Evidence missing;
- independent verification incomplete;
- source unavailable/access-limited;
- neutral/no Event selected;
- annotation save error.

Never display a generic `Verified` badge when the system only knows one narrower verification dimension.

## Testing

### Component tests

Use Vitest/Testing Library for:

- Focus Lens selection/overflow;
- Timeline selected/unread states;
- Reader block rendering;
- Context ↔ Evidence Inspector switch;
- selection toolbar visibility;
- annotation reconstruction after reload.

### E2E

Use Playwright for one vertical flow:

```text
open workbench
→ focus one entity
→ select another Event
→ open Evidence Inspector
→ open Target Profile
→ return
→ highlight text
→ add Note
→ reload
→ highlight/note still present
```

Run at minimum at the primary 1440 px desktop layout before responsive expansion.

## Suggested implementation sequence

1. establish WebUI shell and API client;
2. implement real Timeline projection;
3. implement Reader projection and semantic blocks;
4. implement Context Rail;
5. implement Evidence Inspector;
6. implement Target Profile;
7. add Focus Lens filtering;
8. add block-text Highlight persistence;
9. add Note;
10. add read/unread persistence;
11. run Playwright end-to-end;
12. dogfood with one real monitored event.

## Exit criteria

The first vertical slice is accepted when:

- it renders real backend data;
- no UI layer reads the database directly;
- selecting Events keeps the workbench shell stable;
- Evidence inspection does not replace the Reader;
- Target Profile is reachable and reversible;
- user highlight/note survives refresh;
- processing/evidence/read-state semantics remain separate;
- the full path passes component and Playwright tests;
- no full-control-console feature is required to make the slice useful.

## Next after acceptance

Prototype/implement Reader Working Set:

`Preview → Pin → Multiple Tabs`

Only then evaluate:

`Compare → Split View`
