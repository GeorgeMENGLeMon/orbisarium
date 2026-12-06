import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  ArrowLeft,
  BookOpen,
  ChevronRight,
  ExternalLink,
  Library,
  Search,
  X,
} from "lucide-react";
import {
  countLabel,
  type ConceptRef,
  type LibraryItem,
  type LibraryResult,
  type LibraryTarget,
  type LibraryWork,
  type WorkbenchClient,
} from "../../api/workbench";
import { TargetProfile, typeLabel } from "../targets/TargetProfile";

const categories = [
  ["all", "All"],
  ["people", "People"],
  ["labs", "Labs & Teams"],
  ["concepts", "Concepts"],
  ["works", "Works"],
];
type Detail =
  | { kind: "target" | "concept"; id: string; name: string }
  | { kind: "work"; id: string; name: string; work: LibraryWork };
const empty: LibraryResult = {
  items: [],
  total: 0,
  nextOffset: null,
  kinds: [],
  concepts: [],
};

export function LibraryWorkspace({
  client,
  active,
  onSelectEvent,
  requestedConcept,
  onResearch,
}: {
  client: WorkbenchClient;
  active: boolean;
  onSelectEvent: (id: string) => void;
  requestedConcept?: ConceptRef | null;
  onResearch?: () => void;
}) {
  const [category, setCategory] = useState("all");
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const [concept, setConcept] = useState("");
  const [result, setResult] = useState(empty);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [related, setRelated] = useState<{
    targets: LibraryTarget[];
    works: LibraryWork[];
  } | null>(null);
  const [detailError, setDetailError] = useState("");
  const [detailRetry, setDetailRetry] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const detailElement = useRef<HTMLDivElement>(null);
  const listElement = useRef<HTMLDivElement>(null);
  const history = useRef<{ detail: Detail | null; position: number }[]>([]);
  const restorePosition = useRef(0);
  const listPosition = useRef(0);
  const generation = useRef(0);
  const [visited, setVisited] = useState(active);
  const lastRequestedConcept = useRef<ConceptRef | null>(null);
  useEffect(() => {
    if (active) setVisited(true);
  }, [active]);

  const navigate = useCallback(
    (next: Detail) => {
      history.current.push({
        detail,
        position: detailElement.current?.scrollTop || 0,
      });
      restorePosition.current = 0;
      setDetail(next);
    },
    [detail],
  );
  useEffect(() => {
    if (requestedConcept && requestedConcept !== lastRequestedConcept.current) {
      lastRequestedConcept.current = requestedConcept;
      navigate({ ...requestedConcept, kind: "concept" });
    }
  }, [requestedConcept, navigate]);
  useEffect(() => {
    if (!visited) return;
    let cancelled = false;
    generation.current += 1;
    setLoading(true);
    setError("");
    const timer = setTimeout(() => {
      client
        .library(new URLSearchParams({ category, q, kind, concept }))
        .then((value) => {
          if (!cancelled) setResult(value);
        })
        .catch((reason) => {
          if (!cancelled)
            setError(reason instanceof Error ? reason.message : String(reason));
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 120);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [client, category, q, kind, concept, retry, visited]);

  useEffect(() => {
    setRelated(null);
    setDetailError("");
    if (!detail || detail.kind === "target") return;
    let cancelled = false;
    async function loadRelated() {
      if (!detail) return;
      const targets: LibraryTarget[] = [],
        works: LibraryWork[] = [];
      // Follow pagination instead of quietly hiding catalogue associations.
      for (const category of detail.kind === "concept"
        ? ["all", "works"]
        : ["all"]) {
        let offset: number | null = 0;
        do {
          const filters = new URLSearchParams({
            category,
            limit: "200",
            offset: String(offset),
          });
          if (detail.kind === "concept") filters.set("concept", detail.id);
          const page = await client.library(filters);
          if (cancelled) return;
          if (category === "all")
            targets.push(...(page.items as LibraryTarget[]));
          else works.push(...(page.items as LibraryWork[]));
          offset = page.nextOffset;
        } while (offset !== null);
      }
      setRelated({
        targets:
          detail.kind === "work"
            ? targets.filter((t) => detail.work.targetIds.includes(t.id))
            : targets,
        works,
      });
    }
    void loadRelated().catch((reason) => {
      if (!cancelled) setDetailError(String(reason));
    });
    return () => {
      cancelled = true;
    };
  }, [client, detail, detailRetry]);

  const restore = useCallback(() => {
    if (detailElement.current && active)
      detailElement.current.scrollTop = restorePosition.current;
  }, [active]);
  useLayoutEffect(restore, [restore, detail, related]);
  useLayoutEffect(() => {
    if (active && listElement.current)
      listElement.current.scrollTop = listPosition.current;
  }, [active, result]);

  function back() {
    const previous = history.current.pop();
    restorePosition.current = previous?.position || 0;
    setDetail(previous?.detail || null);
  }
  function open(item: LibraryItem) {
    if ("relation" in item)
      navigate({ kind: "work", id: item.id, name: item.name, work: item });
    else
      navigate({
        kind: "basis" in item ? "concept" : "target",
        id: item.id,
        name: item.name,
      });
  }
  function read(id: string) {
    restorePosition.current = detailElement.current?.scrollTop || 0;
    onSelectEvent(id);
  }
  async function more() {
    if (loadingMore || result.nextOffset === null) return;
    const requestGeneration = generation.current;
    setLoadingMore(true);
    try {
      const next = await client.library(
        new URLSearchParams({
          category,
          q,
          kind,
          concept,
          offset: String(result.nextOffset),
        }),
      );
      if (requestGeneration === generation.current)
        setResult((previous) => ({
          ...next,
          items: [
            ...previous.items,
            ...next.items.filter(
              (item) => !previous.items.some((old) => old.id === item.id),
            ),
          ],
        }));
    } catch (reason) {
      setError(String(reason));
    } finally {
      setLoadingMore(false);
    }
  }
  const targets = related?.targets || [];
  return (
    <section
      className={`library-workspace ${detail ? "show-detail" : ""}`}
      aria-label="Library workspace"
      hidden={!active}
    >
      <section className="library-index" aria-label="Library index">
        <header className="library-heading">
          <h1>Library</h1>
          {onResearch ? <button className="text-button" onClick={onResearch}>Research</button> : <Library size={18} aria-hidden="true" />}
        </header>
        <div
          className="library-categories"
          role="group"
          aria-label="Library categories"
        >
          {categories.map(([id, label]) => (
            <button
              key={id}
              aria-pressed={category === id}
              onClick={() => {
                setCategory(id);
                setKind("");
                setConcept("");
                listPosition.current = 0;
              }}
            >
              {label}
            </button>
          ))}
        </div>
        <label className="search-field">
          <Search size={15} />
          <input
            aria-label="Search Library"
            placeholder="Search Library"
            value={q}
            onChange={(event) => {
              setQ(event.target.value);
              listPosition.current = 0;
            }}
          />
          {q && (
            <button
              className="icon-button"
              aria-label="Clear Library search"
              title="Clear search"
              onClick={() => setQ("")}
            >
              <X size={14} />
            </button>
          )}
        </label>
        <div className="library-filters">
          {category === "all" && (
            <select
              aria-label="Object type"
              value={kind}
              onChange={(event) => {
                setKind(event.target.value);
                listPosition.current = 0;
              }}
            >
              <option value="">All types</option>
              {result.kinds.map((value) => (
                <option key={value} value={value}>
                  {typeLabel(value)}
                </option>
              ))}
            </select>
          )}
          {category !== "concepts" && (
            <select
              aria-label="Research direction"
              value={concept}
              onChange={(event) => {
                setConcept(event.target.value);
                listPosition.current = 0;
              }}
            >
              <option value="">All directions</option>
              {result.concepts.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="library-count" aria-live="polite">
          {loading ? "Loading…" : countLabel(result.total, "entry", "entries")}
        </div>
        <div
          className="library-list"
          ref={listElement}
          aria-busy={loading}
          onScroll={(event) => {
            if (active && event.currentTarget.clientHeight > 0)
              listPosition.current = event.currentTarget.scrollTop;
          }}
        >
          {error && (
            <div className="status-note" role="alert">
              <p>{error}</p>
              <button
                className="text-button"
                onClick={() => setRetry((v) => v + 1)}
              >
                Retry Library
              </button>
            </div>
          )}
          {!loading && !error && !result.items.length && (
            <p className="empty-state">No matching entries.</p>
          )}
          {!error &&
            result.items.map((item) => (
              <button
                className={`library-item ${detail?.id === item.id ? "selected" : ""}`}
                key={item.id}
                onClick={() => open(item)}
                aria-pressed={detail?.id === item.id}
              >
                <span className="library-item-heading">
                  <strong>{item.name}</strong>
                  <ChevronRight size={14} />
                </span>
                <small>{itemDescription(item)}</small>
                {"concepts" in item && (
                  <span className="library-item-topics">
                    {item.concepts.map((c) => c.name).join(" · ") ||
                      "Research directions not recorded"}
                  </span>
                )}
              </button>
            ))}
          {result.nextOffset !== null && !error && (
            <button
              className="text-button"
              disabled={loading || loadingMore}
              onClick={() => void more()}
            >
              {loadingMore ? "Loading…" : "Load more entries"}
            </button>
          )}
        </div>
      </section>
      <div
        className="library-detail"
        ref={detailElement}
        aria-label="Library detail"
        onScroll={(event) => {
          if (active && event.currentTarget.clientHeight > 0)
            restorePosition.current = event.currentTarget.scrollTop;
        }}
      >
        {!detail ? (
          <div className="empty-state">
            <Library size={25} />
            <h2>No entry selected</h2>
          </div>
        ) : detail.kind === "target" ? (
          <TargetProfile
            key={detail.id}
            entityId={detail.id}
            client={client}
            onReturn={back}
            returnLabel="Back to Library"
            onSelectEvent={read}
            onReady={restore}
            onConcept={(c) =>
              navigate({ kind: "concept", id: c.id, name: c.name })
            }
            onWork={(w) =>
              navigate({ kind: "work", id: w.id, name: w.name, work: w })
            }
          />
        ) : (
          <>
            <button className="text-button profile-return" onClick={back}>
              <ArrowLeft size={15} /> Back to Library
            </button>
            <header className="library-detail-heading">
              <span className="eyebrow">
                {detail.kind === "concept"
                  ? "RESEARCH DIRECTION"
                  : "RECOMMENDED READING"}
              </span>
              <h1>{detail.name}</h1>
            </header>
            {detail.kind === "concept" ? (
              <p className="muted">
                Directory-curated direction. Shared labels do not establish
                collaboration or an evidence-backed relationship.
              </p>
            ) : (
              detail.kind === "work" && (
                <section className="profile-section">
                  <p className="muted">
                    {detail.work.workType} · Recommended reading, not an
                    authorship claim.
                  </p>
                  {detail.work.eventId && (
                    <button
                      className="command-button"
                      onClick={() => read(detail.work.eventId!)}
                    >
                      <BookOpen size={15} /> Read local article
                    </button>
                  )}
                  <a
                    className="original-link"
                    href={detail.work.url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    External original <ExternalLink size={13} />
                  </a>
                  {!detail.work.eventId && (
                    <p className="muted">No matching readable local article.</p>
                  )}
                  {detail.work.reviews.map((review) => (
                    <p key={review.recordId}>{review.text}</p>
                  ))}
                </section>
              )
            )}
            {detailError ? (
              <div className="status-note" role="alert">
                {detailError}
                <button
                  className="text-button"
                  onClick={() => setDetailRetry((v) => v + 1)}
                >
                  Retry related entries
                </button>
              </div>
            ) : !related ? (
              <p className="muted">Loading related entries…</p>
            ) : (
              <>
                <section className="profile-section">
                  <h2>
                    {detail.kind === "concept"
                      ? "People, labs & organizations"
                      : "Recommended in these profiles"}
                  </h2>
                  {targets.length ? (
                    <ul className="library-related">
                      {targets.map((target) => (
                        <li key={target.id}>
                          <button
                            className="text-button"
                            onClick={() => open(target)}
                          >
                            {target.name}
                          </button>
                          <small>{typeLabel(target.kind)}</small>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="muted">No linked profiles.</p>
                  )}
                </section>
                {detail.kind === "concept" && (
                  <section className="profile-section">
                    <h2>Recommended works</h2>
                    <p className="muted">
                      Associated through directory profiles, not independently
                      topic-classified.
                    </p>
                    {related.works.length ? (
                      <ul className="library-related">
                        {related.works.map((work) => (
                          <li key={work.id}>
                            <button
                              className="text-button"
                              onClick={() => open(work)}
                            >
                              {work.name}
                            </button>
                            <small>
                              {work.eventId
                                ? "Local article"
                                : "External original"}
                            </small>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="muted">
                        No recommended works recorded for this direction.
                      </p>
                    )}
                  </section>
                )}
              </>
            )}
          </>
        )}
      </div>
    </section>
  );
}

function itemDescription(item: LibraryItem) {
  if ("basis" in item)
    return `${countLabel(item.targetCount, "target")} · Directory direction`;
  if ("relation" in item)
    return `${item.workType} · ${item.eventId ? "Local article" : "External original"}`;
  return `${typeLabel(item.kind)} · ${countLabel(item.activityCount, "local event")}`;
}
