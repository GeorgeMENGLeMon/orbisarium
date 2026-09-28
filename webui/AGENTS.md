# Workbench Dogfood

The user explicitly changed the division of work: implement a usable local product
first, then teach from working code. The earlier learner-owned exercises below
are historical, not a restriction on implementation. Promote their assertions to
normal product tests. The approved Library iteration uses English UI and
accessibility labels. Preserve source documents, user notes, directory text and
unrelated existing edits in their original languages.
Real local data is the default; fixtures must remain explicitly synthetic.
Backend and isolated local database changes are authorized for dogfood. No cloud,
scheduled jobs, external models, or private browser access are authorized.

## Historical Teaching Boundary (Superseded)

- Own the environment, fixtures, tests, explanations, and review.
- The user owns the CSS Grid exercise, TimelineItem implementation, and
  selectedEventId interaction in App. Do not complete these just to turn the
  lesson tests green unless the user explicitly changes the division of work.
- Explain one concept, let the user try, run the narrow check, then review.
- `npm run check` verifies the starter infrastructure, not product acceptance.
- `npm run test:lesson` is an explicit exercise gate. It starts red; do not skip,
  weaken, mark expected-failure, or silently exclude its assertions to claim success.
- Keep new data visibly synthetic. No current dates, verified badges, invented
  sources, authenticated collectors, or external model calls.
- Keep browser-tool dependencies at the repo root separate from this app.
- Follow README.md for learning status and the canonical Figma references.
- No backend, database, scheduled job, cloud deployment, or billing changes.
