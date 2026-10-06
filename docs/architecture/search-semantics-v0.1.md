# Search Semantics V0.1

Status: frozen search contract; no search implementation changed.
Prepared: 2026-10-05; final amendment: 2026-10-06. See [domain model](research-intelligence-model-v0.1.md) and [read contract](../contracts/ui-read-model-v0.1.md). Production implementation is not authorized.

## Intent and Scope

| Intent | Searchable objects | Primary action | Body search |
|---|---|---|---|
| `graph_find` | Person, institution/team, Work, Concept within the selected graph/library scope | Select object and recenter without altering stored relations | Disabled |
| `library` | Identity, aliases, titles, structured relations and curated concepts; recommendations retain their basis | Open object/profile/work; optionally recenter | Optional explicit Mentioned in group, never mixed into object matches |
| `global` | Above plus signals, source documents, questions and threads | Open the corresponding object, source passage or thread | Separate Mentioned in group; future scope, not a shipped search capability |

The current Library performs a case-normalized substring filter over name, rationale and topic labels and sorts alphabetically. Its implementation in [library.py](../../src/getinfo/workbench/library.py) is not this ranked/grouped contract. Current generic graph routes also do not expose a completed search backend.

## Groups and Ranking

Each result has one primary group. The same object appears once in a response with its strongest applicable explanation; secondary match reasons may be retained. A document mentioning an object remains a document result, not a newly resolved entity.

| Order | Match basis | Group | Requirement |
|---|---|---|---|
| 1 | `exact_canonical_name` | Matches | Case/whitespace normalization only, with entity type preserved |
| 2 | `alias` | Matches | Alias has a documented source or explicitly curated basis; provenance describes which |
| 3 | `exact_title` | Matches | Work/document title, not a generated summary title |
| 4 | `structured_relation` | Related | Resolved endpoints, declared relation category/state and reason |
| 5 | `curated_topic` | Related | Recorded catalogue assignment; does not prove contribution or authorship |
| 6 | `semantic_relation` | Related | Explained comparison and evidence; embedding recall alone is insufficient |
| 7 | `full_text_mention` | Mentioned in | Exact source passage or repository-text locator, with ambiguous matches qualified |

For a non-exact query, prefix/partial name and title matches remain in Matches after exact names/aliases/titles, with `matchKind=prefix|partial` and `matchedField`. Do not relabel them exact. Within Matches, exact canonical names, aliases and exact titles precede prefix/partial hits; within the same tier use match kind (exact before prefix before partial), exact case, then stable label/ID ordering. Related and Mentioned in retain their separate group ordering. Personal recency/preferences may break remaining ties without moving a full-text mention ahead of an exact object.

Explicit filters and intent apply before ranking. A query such as "papers by X" can request a structured-author view; V0.1 plain text does not promise a natural-language parser. Same-name people remain separate candidates with supported disambiguators; unknown organizations/roles stay blank. Never use a shared homepage as the sole identity merge evidence.

`ReAct` and the JavaScript library `React` can collide after case folding. Preserve the entered spelling and object type, prefer exact-case matches within a tier, and explain collisions. Do not silently equate a method, paper and software framework.

## SearchResult and SearchResponse

Every result exposes: `group`, `object` typed reference, `label`, `matchReason`, `matchedField`, `matchKind`, `rankTier`, optional source-bound `snippet`, safe navigation `action`, and provenance. `rankTier` is an ordering explanation, not confidence or an opaque probability.

Final freeze amendment (2026-10-06): `matchReason` is a nonempty, human-readable explanation of why this object matched; `matchedField` names the actual field searched. A rank alone, a numeric reason, or an empty explanation is not a valid result. These fields were already present in V0.1 and are now covered by explicit negative contract tests.

The response includes contract version, query, intent, scope, optional knowledge cutoff, three ordered groups, per-group total/cursor/truncation and unavailable reasons. An empty group means no results in that scope; a failed group has an explicit issue. Count/truncation must not imply that all repository or web content has been searched.

Navigation actions are declarative: `recenter`, `open_object`, `open_signal`, `open_question`, `open_thread`, `open_document`, `open_source`, or `open_repository`. Make can resolve local fixture references without calling production APIs. Unknown object IDs do not generate guessed production endpoints.

## ReAct Fixture

Data: [grounded.json](../context/ui-grounded-fixtures/model-v0.1/grounded.json), scenario `search-react`.

- Matches: the fixture-only Concept `ReAct` and original paper. The concept label and paper metadata come from the existing [reference index](../research/sources.md#react) and the [original arXiv record](https://arxiv.org/abs/2210.03629). The concept/work fixture IDs do not assert that runtime records have already been imported.
- Related: Shunyu Yao because the stored registry watch reason explicitly names ReAct, plus the existing agents direction. This is a documented research-interest/catalogue connection. Author text on the paper is not automatically resolved into an identity relationship by name alone.
- Mentioned in: repository reference/topic documents with text locators. The scanned local Reader companion has no exact-case `ReAct` occurrence, so it supplies no fabricated captured signal/document mention.

The factual `describes_method` relation links the paper to its named method; it is supported by the primary metadata/abstract at a bounded scope. It does not independently verify reported benchmark performance. The ReAct source was checked on 2026-10-05 without importing it into the runtime database.

## Acceptance Cases

Exact names precede body mentions; partial matches explain their field; same-name candidates remain distinct; Graph Find contains no document-body hits; a semantic link does not become authorship; unavailable source text is not summarized as though read; one object is not duplicated across groups; relevance remains explainable without a score. The offline validator checks fixture ordering/references; live search implementation and UI acceptance remain future work.
