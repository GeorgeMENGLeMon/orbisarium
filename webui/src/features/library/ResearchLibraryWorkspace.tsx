import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowLeft, ExternalLink, FileSearch, Search, X } from "lucide-react";
import Markdown from "react-markdown";
import {
  safeExternalUrl,
  type ResearchClient,
  type EntitySnapshot,
  type LocalNeighborhood,
  type AssertionView,
  type EvidenceReference,
  type KnownDate,
  type NavigationAction,
  type SearchResult,
  type SourceRef,
} from "../../api/research";
import { typeLabel } from "../targets/TargetProfile";
import { EntityGraphEntry, GraphReturn, versionedUrl } from "../graph/entry-context";

function useRead<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
) {
  const loader = useRef(load);
  loader.current = load;
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<{
    key: string;
    data?: T;
    error?: string;
  } | null>(null);
  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    let cancelled = false;
    setState(null);
    loader.current(controller.signal).then(
      (data) => {
        if (!cancelled) setState({ key, data });
      },
      (error) => {
        if (!cancelled)
          setState({ key, error: String(error.message || error) });
      },
    );
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [key, attempt]);
  return {
    data: state?.key === key ? state.data : undefined,
    error: state?.key === key ? state.error : undefined,
    retry: () => setAttempt((value) => value + 1),
  };
}
function LoadState({
  error,
  retry,
  text = "Loading…",
}: {
  error?: string;
  retry: () => void;
  text?: string;
}) {
  return error ? (
    <div className="status-note" role="alert">
      <p>{error}</p>
      <button className="text-button" onClick={retry}>
        Retry
      </button>
    </div>
  ) : (
    <p className="muted" role="status">
      {text}
    </p>
  );
}
export function knownDate(date: KnownDate | undefined) {
  return date ? `${date.value} (${date.precision})` : "Unknown";
}
function Link({
  url,
  children,
}: {
  url?: string | null;
  children: React.ReactNode;
}) {
  const href = safeExternalUrl(url);
  return href ? (
    <a href={href} target="_blank" rel="noreferrer">
      {children} <ExternalLink size={12} />
    </a>
  ) : null;
}
function Provenance({ refs }: { refs: SourceRef[] }) {
  if (!refs.length) return null;
  return (
    <details className="source-details">
      <summary>Provenance</summary>
      <ul>
        {refs.map((ref, i) => (
          <li className="hash" key={i}>
            {ref.record} <span>{ref.path || "/"}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
type SourceSelection =
  | { kind: "document"; id: string; title: string; url?: string | null }
  | { kind: "repository"; id: string; title: string };
const groups = [
  ["matches", "Matches"],
  ["related", "Related"],
  ["mentioned_in", "Mentioned in"],
] as const;
const layers = [
  ["core", "Core"],
  ["network", "Network"],
  ["context", "Context"],
  ["history", "History"],
] as const;

export function ResearchLibraryWorkspace({
  client,
  active,
  onDirectory,
  openRequest,
}: {
  client: ResearchClient;
  active: boolean;
  onDirectory: () => void;
  openRequest?: {id: string; sequence: number} | null;
}) {
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"list" | "graph">("list");
  const [selected, setSelected] = useState<string | null>(null);
  const [history, setHistory] = useState(false);
  const [relationId, setRelationId] = useState<string | null>(null);
  const [evidenceId, setEvidenceId] = useState<string | null>(null);
  const [source, setSource] = useState<SourceSelection | null>(null);
  const [actionError, setActionError] = useState("");
  const [showContext, setShowContext] = useState(
    () => window.matchMedia?.("(min-width: 1300px)").matches || false,
  );
  const [visited, setVisited] = useState(active);
  const profileScroll = useRef<HTMLDivElement>(null);
  const indexScroll = useRef<HTMLDivElement>(null);
  const profilePosition = useRef(0);
  const indexPosition = useRef(0);
  const actionSequence = useRef(0);
  const context = useRef<HTMLElement>(null);
  const contextTrigger = useRef<HTMLButtonElement>(null);
  const focusContext = useRef(false);
  useEffect(() => {
    if (active) setVisited(true);
  }, [active]);
  useEffect(() => {
    const timer = setTimeout(() => setQuery(q.trim()), 150);
    return () => clearTimeout(timer);
  }, [q]);
  const search = useRead(
    query && visited ? `${client.dataset}:${mode}:${query}` : null,
    (signal) =>
      client.search(query, mode === "graph" ? "graph_find" : "library", signal),
  );
  const profile = useRead(
    selected ? `${client.dataset}:${selected}` : null,
    (signal) => client.snapshot(selected!, signal),
  );
  const neighborhood = useRead(
    selected ? `${client.dataset}:${selected}:${history}` : null,
    (signal) => client.neighborhood(selected!, history, signal),
  );
  const companions = useRead(
    neighborhood.data
      ? `${client.dataset}:${neighborhood.data.id}:${JSON.stringify(neighborhood.data.nodes.map((n) => n.object))}`
      : null,
    async (signal) => {
      const snapshots = await Promise.all(
        neighborhood.data!.nodes.map((n) =>
          client.snapshot(n.object.id, signal),
        ),
      );
      return Object.fromEntries(snapshots.map((s) => [s.ref.id, s]));
    },
  );
  useLayoutEffect(() => {
    if (active && !source && profileScroll.current)
      profileScroll.current.scrollTop = profilePosition.current;
    if (active && indexScroll.current)
      indexScroll.current.scrollTop = indexPosition.current;
  }, [active, source, profile.data, search.data]);
  useLayoutEffect(() => {
    if (profile.data && !window.matchMedia?.("(min-width: 761px)").matches)
      profileScroll.current
        ?.querySelector<HTMLHeadingElement>("h1")
        ?.focus({ preventScroll: true });
  }, [profile.data]);
  useLayoutEffect(() => {
    if (active && showContext && focusContext.current) {
      context.current
        ?.querySelector<HTMLButtonElement>("button")
        ?.focus({ preventScroll: true });
      focusContext.current = false;
    }
  }, [active, showContext, relationId, evidenceId]);
  function closeContext() {
    setShowContext(false);
    contextTrigger.current?.focus({ preventScroll: true });
  }
  function openContext() {
    focusContext.current = true;
    setShowContext(true);
  }
  function openEntity(id: string) {
    actionSequence.current += 1;
    if (id !== selected) profilePosition.current = 0;
    setSelected(id);
    setSource(null);
    setRelationId(null);
    setEvidenceId(null);
    setActionError("");
    setShowContext(window.matchMedia?.("(min-width: 1300px)").matches || false);
  }
  useEffect(() => {
    if (active && openRequest) openEntity(openRequest.id);
    // A new navigation request selects once; switching workspaces restores state.
  }, [openRequest]);
  function openSource(next: SourceSelection) {
    profilePosition.current = profileScroll.current?.scrollTop || 0;
    setSource(next);
    if (!window.matchMedia?.("(min-width: 1300px)").matches)
      setShowContext(false);
  }
  async function navigate(action: NavigationAction, label: string) {
    setActionError("");
    const sequence = ++actionSequence.current;
    if (["open_object", "recenter"].includes(action.type))
      openEntity(action.target.id);
    else if (action.type === "open_repository")
      openSource({ kind: "repository", id: action.target.id, title: label });
    else if (action.type === "open_document")
      openSource({
        kind: "document",
        id: action.target.id,
        title: label,
        url: action.href,
      });
    else if (action.type === "open_signal") {
      try {
        const signal = await client.signal(action.target.id);
        if (sequence !== actionSequence.current) return;
        if (signal.documentVersionId)
          openSource({
            kind: "document",
            id: signal.documentVersionId,
            title: signal.title,
            url: signal.sourceUrl,
          });
        else
          setActionError(
            "This Signal has no captured document version. Its source remains external.",
          );
      } catch (e) {
        if (sequence === actionSequence.current) setActionError(String(e));
      }
    } else
      setActionError(
        "This destination is not part of the current read-only Library slice.",
      );
  }
  function inspectRelation(id: string) {
    setRelationId(id);
    setEvidenceId(null);
    openContext();
  }
  function inspectEvidence(id: string) {
    setEvidenceId(id);
    openContext();
  }
  const scopeLabel =
    client.dataset === "synthetic"
      ? "SYNTHETIC · Fictional validation data"
      : "GROUNDED · Prepared public records · Not live monitoring";
  return (
    <section
      hidden={!active}
      className={`library-workspace research-library ${selected || source ? "show-detail" : ""} ${showContext ? "show-inspector" : ""}`}
      aria-label="Research Library workspace"
      data-dataset={client.dataset}
    >
      <section className="library-index" aria-label="Research Library index">
        <header className="library-heading">
          <h1>Library</h1>
          <button className="text-button" onClick={onDirectory}>
            Directory
          </button>
        </header>
        <p className="research-scope">{scopeLabel}</p>
        <div className="view-tabs" role="group" aria-label="Library projection">
          <button
            aria-pressed={mode === "list"}
            onClick={() => setMode("list")}
          >
            List
          </button>
          <button
            aria-pressed={mode === "graph"}
            onClick={() => setMode("graph")}
          >
            Graph
          </button>
        </div>
        <label className="search-field">
          <Search size={15} aria-hidden="true" />
          <input
            aria-label={
              mode === "graph"
                ? "Find in Library graph"
                : "Search research Library"
            }
            placeholder={
              mode === "graph"
                ? "Find / jump to an object"
                : "Search people, works, concepts"
            }
            value={q}
            maxLength={512}
            onChange={(e) => {
              setQ(e.target.value);
              indexPosition.current = 0;
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.stopPropagation();
                setQ("");
              }
            }}
          />
          <button
            className="icon-button"
            title="Clear research search"
            aria-label="Clear research search"
            disabled={!q}
            onClick={() => setQ("")}
          >
            <X size={14} />
          </button>
        </label>
        <div
          className="library-list"
          ref={indexScroll}
          onScroll={(e) => {
            if (active && e.currentTarget.clientHeight)
              indexPosition.current = e.currentTarget.scrollTop;
          }}
        >
          {actionError && (
            <p role="alert" className="status-note">
              {actionError}
            </p>
          )}
          {query ? (
            search.data && query === q.trim() ? (
              <>
                {groups.map(([id, label]) => (
                  <section
                    className="research-search-group"
                    key={id}
                    aria-label={label}
                  >
                    <h2>
                      {label} <small>{search.data!.groups[id].total}</small>
                    </h2>
                    {search.data!.groups[id].items.map((item) => (
                      <SearchRow
                        key={item.id}
                        item={item}
                        selected={selected === item.object.id}
                        onNavigate={navigate}
                        onEntity={openEntity}
                      />
                    ))}
                    {!search.data!.groups[id].items.length && (
                      <p className="muted">No {label.toLowerCase()}.</p>
                    )}
                    {search.data!.groups[id].truncated && (
                      <p className="muted">Results limited to this page.</p>
                    )}
                    {search.data!.groups[id].issues.map((issue) => (
                      <p className="muted" key={issue.code}>
                        {issue.detail}
                      </p>
                    ))}
                  </section>
                ))}
                <p className="muted research-scope">{search.data.scope}</p>
                {search.data.issues.map((issue) => (
                  <p className="muted" key={issue.code}>
                    {issue.detail}
                  </p>
                ))}
              </>
            ) : (
              <LoadState
                error={search.error}
                retry={search.retry}
                text="Searching Library…"
              />
            )
          ) : (
            <p className="empty-state">
              Search for a person, lab, work or concept.
            </p>
          )}
          {mode === "graph" &&
            selected &&
            neighborhood.data &&
            companions.data && (
              <PointNeighborhood
                client={client}
                data={neighborhood.data}
                snapshots={companions.data}
                onSelect={openEntity}
              />
            )}
        </div>
      </section>
      <div className="research-main">
        <div
          className="library-detail research-profile-scroll"
          ref={profileScroll}
          hidden={Boolean(source)}
          aria-label="Entity profile"
          onScroll={(e) => {
            if (active && !source && e.currentTarget.clientHeight)
              profilePosition.current = e.currentTarget.scrollTop;
          }}
        >
          {!selected ? (
            <div className="empty-state">
              <h2>No entity selected</h2>
            </div>
          ) : (
            <>
              <div className="research-detail-actions">
                <GraphReturn />
                <button
                  className="text-button"
                  onClick={() => {
                    setSelected(null);
                    setShowContext(false);
                  }}
                >
                  {" "}
                  <ArrowLeft size={14} /> Back to results
                </button>
                <button
                  ref={contextTrigger}
                  className="icon-button"
                  title="Target context"
                  aria-label="Target context"
                  aria-expanded={showContext}
                  onClick={() => (showContext ? closeContext() : openContext())}
                >
                  <FileSearch size={17} />
                </button>
              </div>
              {profile.data ? (
                <Snapshot
                  snapshot={profile.data}
                  client={client}
                  onEntity={openEntity}
                  onEvidence={inspectEvidence}
                  onSource={openSource}
                />
              ) : (
                <LoadState error={profile.error} retry={profile.retry} />
              )}
            </>
          )}
        </div>
        {source && (
          <ResearchSource
            key={`${source.kind}:${source.id}`}
            active={active}
            client={client}
            selection={source}
            backLabel={selected ? "Back to entity" : "Back to results"}
            onBack={() => {
              actionSequence.current += 1;
              setSource(null);
            }}
          />
        )}
      </div>
      {selected && (
        <aside
          ref={context}
          className="research-context"
          aria-label="Research context"
          hidden={!showContext}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.stopPropagation();
              closeContext();
            }
            if (
              e.key === "Tab" &&
              !window.matchMedia?.("(min-width: 1300px)").matches
            ) {
              const items = [
                ...e.currentTarget.querySelectorAll<HTMLElement>(
                  "button:not(:disabled), a[href], input:not(:disabled), summary",
                ),
              ].filter((el) => el.getClientRects().length);
              const next = e.shiftKey ? items.at(-1) : items[0];
              if (
                document.activeElement ===
                (e.shiftKey ? items[0] : items.at(-1))
              ) {
                e.preventDefault();
                next?.focus({ preventScroll: true });
              }
            }
          }}
        >
          <header className="panel-heading">
            <h2>{evidenceId ? "Evidence Inspector" : "Target Context"}</h2>
            <button
              className="icon-button"
              title="Close research context"
              aria-label="Close research context"
              onClick={closeContext}
            >
              <X size={16} />
            </button>
          </header>
          {evidenceId ? (
            <ResearchEvidence
              id={evidenceId}
              client={client}
              onBack={() => setEvidenceId(null)}
              onSource={openSource}
            />
          ) : relationId ? (
            <RelationInspector
              id={relationId}
              client={client}
              onBack={() => setRelationId(null)}
              onEntity={openEntity}
              onEvidence={inspectEvidence}
            />
          ) : (
            <>
              <label className="research-history">
                <input
                  type="checkbox"
                  checked={history}
                  onChange={(e) => setHistory(e.target.checked)}
                />{" "}
                Include history
              </label>
              {neighborhood.data ? (
                <Neighborhood
                  data={neighborhood.data}
                  snapshots={companions.data || {}}
                  onSelect={openEntity}
                  onRelation={inspectRelation}
                />
              ) : (
                <LoadState
                  error={neighborhood.error}
                  retry={neighborhood.retry}
                  text="Loading neighborhood…"
                />
              )}
              {companions.error && (
                <LoadState error={companions.error} retry={companions.retry} />
              )}
            </>
          )}
        </aside>
      )}
    </section>
  );
}

function SearchRow({
  item,
  selected,
  onNavigate,
  onEntity,
}: {
  item: SearchResult;
  selected: boolean;
  onNavigate: (action: NavigationAction, label: string) => void;
  onEntity: (id: string) => void;
}) {
  return (
    <div
      className={`research-result ${selected ? "selected" : ""}`}
      data-object-id={item.object.id}
    >
      {item.action.type === "open_source" ? (
        <>
          <Link url={item.action.href}>{item.label}</Link>
          <button
            className="text-button"
            onClick={() => onEntity(item.object.id)}
          >
            View {typeLabel(item.object.kind).toLowerCase()} profile
          </button>
        </>
      ) : (
        <button
          className="research-result-title"
          onClick={() => onNavigate(item.action, item.label)}
        >
          {item.label}
        </button>
      )}
      <small>
        {typeLabel(item.object.kind)} · {item.matchKind} ·{" "}
        {item.action.type.replaceAll("_", " ")}
      </small>
      <p>{item.matchReason}</p>
      <small>Matched: {item.matchedField}</small>
      {item.snippet && <blockquote>{item.snippet.text}</blockquote>}
      <Provenance refs={item.sourceRefs} />
    </div>
  );
}

export function Snapshot({
  snapshot: s,
  client,
  onEntity,
  onEvidence,
  onSource,
}: {
  snapshot: EntitySnapshot;
  client: ResearchClient;
  onEntity: (id: string) => void;
  onEvidence: (id: string) => void;
  onSource: (source: SourceSelection) => void;
}) {
  const facts = useRead(
    `${client.dataset}:${s.ref.id}:${JSON.stringify(s.currentFactRefs)}`,
    (signal) =>
      Promise.all(
        s.currentFactRefs.map((ref) =>
          client.assertion(ref.id, ref.revision, signal),
        ),
      ),
  );
  const related = useRead(
    `${client.dataset}:${s.ref.id}:related`,
    async (signal) => {
      const refs = [...s.researchDirectionRefs, ...s.recommendedWorkRefs];
      const objects = await Promise.all(
        refs.map((ref) => client.snapshot(ref.id, signal)),
      );
      return Object.fromEntries(objects.map((value) => [value.ref.id, value]));
    },
  );
  const signals = useRead(`${client.dataset}:${s.ref.id}:signals`, (signal) =>
    client.signals(s.ref.id, signal),
  );
  return (
    <article className="research-snapshot" data-entity-id={s.ref.id}>
      <header className="library-detail-heading">
        <h1 tabIndex={-1}>{s.displayName}</h1>
        <EntityGraphEntry snapshot={s} client={client} />
        <p className="muted">
          {typeLabel(s.ref.kind)} · Identity {s.identityState} · Tracking{" "}
          {s.tracking}
        </p>
      </header>
      <dl className="research-freshness">
        <dt>As of</dt>
        <dd>{knownDate(s.asOf)}</dd>
        <dt>Freshness</dt>
        <dd>{s.freshness.replaceAll("_", " ")}</dd>
      </dl>
      {s.aliases.length > 0 && (
        <p className="muted">Also known as {s.aliases.join(" · ")}</p>
      )}
      <Link url={s.canonicalUrl}>Canonical profile</Link>
      {s.directory?.rationale && (
        <section className="profile-section">
          <h2>Why follow</h2>
          <p>{s.directory.rationale}</p>
          <small>
            Directory reviewed {knownDate(s.directory.checkedOn)} ·{" "}
            {s.directory.reviewStatus}
          </small>
        </section>
      )}
      <section className="profile-section">
        <h2>Current facts</h2>
        {!facts.data ? (
          <LoadState error={facts.error} retry={facts.retry} />
        ) : facts.data.length ? (
          facts.data.map((fact) => (
            <Fact
              key={`${fact.id}@${fact.revision}`}
              fact={fact}
              client={client}
              onEvidence={onEvidence}
            />
          ))
        ) : (
          <p className="muted">No confirmed current facts in this snapshot.</p>
        )}
        {s.historyAvailable && (
          <p className="muted">
            Historical assertions are separate. Enable history in Target Context
            to inspect them.
          </p>
        )}
      </section>
      {s.workMetadata && (
        <section className="profile-section">
          <h2>Work metadata</h2>
          <p>{s.workMetadata.workType}</p>
          <p>
            {s.workMetadata.authorNames?.join(" · ") ||
              "Authors not verified in this record"}
          </p>
          <p>Published {knownDate(s.workMetadata.publishedAt)}</p>
          <p className="muted">{s.workMetadata.publicationDateBasis}</p>
        </section>
      )}
      {[
        ["Research directions", s.researchDirectionRefs],
        ["Recommended reading", s.recommendedWorkRefs],
      ].map(([label, refs]) => (
        <section className="profile-section" key={label as string}>
          <h2>{label as string}</h2>
          {(refs as EntitySnapshot["researchDirectionRefs"]).length ? (
            related.data ? (
              <ul className="library-related">
                {(refs as EntitySnapshot["researchDirectionRefs"]).map(
                  (ref) => (
                    <li key={ref.id}>
                      <button
                        className="text-button"
                        onClick={() => onEntity(ref.id)}
                      >
                        {related.data?.[ref.id]?.displayName || ref.id}
                      </button>
                      <small>
                        {typeLabel(ref.kind)} · Directory association, not an
                        authorship or collaboration claim
                      </small>
                    </li>
                  ),
                )}
              </ul>
            ) : (
              <LoadState error={related.error} retry={related.retry} />
            )
          ) : (
            <p className="muted">None recorded.</p>
          )}
        </section>
      ))}
      <section className="profile-section">
        <h2>Recent signals</h2>
        {signals.data ? (
          signals.data.length ? (
            <ul className="library-related">
              {signals.data.map((signal) => (
                <li key={signal.id}>
                  {signal.documentVersionId ? (
                    <button
                      className="text-button"
                      onClick={() =>
                        onSource({
                          kind: "document",
                          id: signal.documentVersionId!,
                          title: signal.title,
                          url: signal.sourceUrl,
                        })
                      }
                    >
                      {signal.title}
                    </button>
                  ) : (
                    <span>{signal.title}</span>
                  )}
                  <small>
                    {signal.state} · {signal.timeBasis}{" "}
                    {knownDate(
                      signal.timeBasis === "published"
                        ? signal.publishedAt
                        : signal.timeBasis === "occurred"
                          ? signal.occurredAt
                          : signal.observedAt,
                    )}
                  </small>
                  <Link url={signal.sourceUrl}>Original source</Link>
                  {signal.evidenceIds.map((id) => (
                    <button
                      className="text-button"
                      key={id}
                      onClick={() => onEvidence(id)}
                    >
                      Inspect evidence {id}
                    </button>
                  ))}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">
              No entity-bound signals in this prepared dataset.
            </p>
          )
        ) : (
          <LoadState error={signals.error} retry={signals.retry} />
        )}
      </section>
      <section className="profile-section">
        <h2>Profiles & source channels</h2>
        {s.sourceChannels.length ? (
          <ul className="library-related">
            {s.sourceChannels.map((channel, i) => (
              <li key={i}>
                <Link url={channel.url}>{channel.type}</Link>
                <small>
                  Capture {channel.captureStatus} · Last success{" "}
                  {knownDate(channel.lastSuccess)}
                </small>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">No canonical external channels recorded.</p>
        )}
      </section>
      <section className="profile-section">
        <h2>Gaps & open checks</h2>
        <ul>
          {s.gaps.map((gap) => (
            <li key={gap.code}>{gap.detail}</li>
          ))}
          {s.directory?.missingChannels.map((value, i) => (
            <li key={`missing${i}`}>Missing channel: {value}</li>
          ))}
          {s.directory?.questions.map((value, i) => (
            <li key={`question${i}`}>{value}</li>
          ))}
        </ul>
        {!s.gaps.length && !s.directory?.questions.length && (
          <p className="muted">
            No additional gaps recorded; this does not imply completeness.
          </p>
        )}
      </section>
      <Provenance refs={Object.values(s.provenance).flat()} />
    </article>
  );
}

function Fact({
  fact: f,
  client,
  onEvidence,
}: {
  fact: AssertionView;
  client: ResearchClient;
  onEvidence: (id: string) => void;
}) {
  const objectRef = f.object.kind === "reference" ? f.object.ref : null;
  const object = useRead(
    objectRef ? `${client.dataset}:${objectRef.id}` : null,
    (signal) => client.snapshot(objectRef!.id, signal),
  );
  return (
    <div className="research-fact">
      <p>
        <strong>{f.predicate.replaceAll("_", " ")}</strong> ·{" "}
        {f.object.kind === "value"
          ? String(f.object.value)
          : object.data?.displayName || f.object.ref.id}
      </p>
      {object.error && <LoadState error={object.error} retry={object.retry} />}
      <p className="muted">
        {f.epistemicCategory} · {f.verification.state} ·{" "}
        {f.verification.basis.replaceAll("_", " ")}
      </p>
      <p className="muted">
        Valid from {knownDate(f.validFrom)} · Valid to {knownDate(f.validTo)}
        {!f.validTo && " — unknown end is not proof of current affiliation"}
      </p>
      <p className="muted">
        As of {knownDate(f.asOf)} · {f.freshness.replaceAll("_", " ")} ·
        Revision {f.revision} ({f.revisionAction})
      </p>
      {f.revisionReason && <p>{f.revisionReason}</p>}
      {f.evidenceIds.map((id) => (
        <button className="text-button" key={id} onClick={() => onEvidence(id)}>
          Inspect evidence
        </button>
      ))}
      {!f.evidenceIds.length && <small>No evidence reference attached.</small>}
      <Provenance refs={Object.values(f.provenance).flat()} />
    </div>
  );
}

function Neighborhood({
  data,
  snapshots,
  onSelect,
  onRelation,
}: {
  data: LocalNeighborhood;
  snapshots: Record<string, EntitySnapshot>;
  onSelect: (id: string) => void;
  onRelation: (id: string) => void;
}) {
  return (
    <section aria-label="Local neighborhood">
      <p className="muted">
        {data.nodes.length} nodes · {data.query.maxHops} hop · Candidates and
        hypotheses excluded
      </p>
      {layers.map(([id, label]) => (
        <section className="research-layer" aria-label={label} key={id}>
          <h3>{label}</h3>
          {data.nodes
            .filter((node) => node.memberships.includes(id))
            .map((node) => (
              <div className="research-neighbor" key={node.object.id}>
                <button
                  className="text-button"
                  onClick={() => onSelect(node.object.id)}
                >
                  {snapshots[node.object.id]?.displayName || node.object.id}
                </button>
                <p className="muted">{node.inclusionReason}</p>
                {node.relationContext.map((context) => (
                  <div key={context.relationId}>
                    <button
                      className="text-button"
                      onClick={() => onRelation(context.relationId)}
                    >
                      Inspect relation
                    </button>
                    <small>
                      {context.epistemicCategory || "Category not supplied"} ·{" "}
                      {context.verification.state} · {context.temporalStatus} ·{" "}
                      {context.evidenceIds.length} evidence refs
                    </small>
                    <details>
                      <summary>Relation reference</summary>
                      <p className="hash">
                        {context.relationId} · {context.assertion.id}@
                        {context.assertion.revision}
                      </p>
                    </details>
                  </div>
                ))}
              </div>
            ))}
          {!data.nodes.some((node) => node.memberships.includes(id)) && (
            <p className="muted">No included {label.toLowerCase()} objects.</p>
          )}
        </section>
      ))}
      {data.truncated && (
        <p className="status-note">
          Neighborhood truncated at {data.query.nodeLimit} nodes.
        </p>
      )}
      {data.issues.map((issue) => (
        <p className="muted" key={issue.code}>
          {issue.detail}
        </p>
      ))}
      <details className="source-details">
        <summary>Excluded items</summary>
        <ul>
          {data.excluded.map((entry, i) => (
            <li key={i}>
              {entry.reason} · {entry.count ?? "Count unknown"}
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}

function PointNeighborhood({
  client,
  data,
  snapshots,
  onSelect,
}: {
  client: ResearchClient;
  data: LocalNeighborhood;
  snapshots: Record<string, EntitySnapshot>;
  onSelect: (id: string) => void;
}) {
  // Query groups do not determine radius or confidence; this is a small locator preview.
  const nodes = data.nodes.slice(0, 12);
  const relations = useRead(
    `${client.dataset}:${data.id}:${data.relationIds.join(",")}`,
    (signal) =>
      Promise.all(data.relationIds.map((id) => client.relation(id, signal))),
  );
  const position = new Map(
    nodes.map((node, i) => [node.object.id, 24 + i * 44]),
  );
  return (
    <div
      className="point-neighborhood"
      aria-label="Local graph preview"
      data-center={data.center.id}
      data-node-ids={nodes.map((n) => n.object.id).join(",")}
    >
      <svg
        viewBox={`0 0 280 ${Math.max(160, nodes.length * 44)}`}
        role="group"
        aria-label="Graph nodes"
      >
        {relations.data
          ?.filter((r) => position.has(r.from.id) && position.has(r.to.id))
          .map((r) => (
            <line
              key={r.id}
              data-relation-id={r.id}
              x1="20"
              y1={position.get(r.from.id)}
              x2="20"
              y2={position.get(r.to.id)}
              stroke="var(--gi-border)"
              strokeDasharray={
                r.epistemicCategory === "semantic"
                  ? "5 4"
                  : r.epistemicCategory === "research_hypothesis"
                    ? "1 4"
                    : undefined
              }
            />
          ))}
        {nodes.map((node, i) => (
          <g key={node.object.id}>
            <g
              role="button"
              tabIndex={0}
              aria-label={`Jump to ${snapshots[node.object.id]?.displayName || node.object.id}`}
              onClick={() => onSelect(node.object.id)}
              onKeyDown={(e) => {
                if (["Enter", " "].includes(e.key)) {
                  e.preventDefault();
                  onSelect(node.object.id);
                }
              }}
            >
              <title>
                {snapshots[node.object.id]?.displayName || node.object.id} ·{" "}
                {node.inclusionReason}
              </title>
              <circle
                cx="20"
                cy={24 + i * 44}
                r={node.object.id === data.center.id ? 6 : 4}
                fill={
                  node.object.id === data.center.id
                    ? "var(--gi-accent)"
                    : "var(--gi-text-secondary)"
                }
              />
              <text x="36" y={28 + i * 44}>
                {shortLabel(
                  snapshots[node.object.id]?.displayName || node.object.id,
                )}
              </text>
            </g>
          </g>
        ))}
      </svg>
      {relations.error && (
        <LoadState error={relations.error} retry={relations.retry} />
      )}
      {data.nodes.length > nodes.length && (
        <p className="muted">
          First {nodes.length} nodes shown. Full neighborhood in Target Context.
        </p>
      )}
    </div>
  );
}
function shortLabel(value: string) {
  return value.length > 32 ? value.slice(0, 29) + "…" : value;
}

export function RelationInspector({
  id,
  client,
  onBack,
  onEntity,
  onEvidence,
}: {
  id: string;
  client: ResearchClient;
  onBack: () => void;
  onEntity: (id: string) => void;
  onEvidence: (id: string) => void;
}) {
  const resource = useRead(`${client.dataset}:${id}`, async (signal) => {
    const relation = await client.relation(id, signal);
    const [assertion, from, to] = await Promise.all([
      client.assertion(
        relation.assertion.id,
        relation.assertion.revision,
        signal,
      ),
      client.snapshot(relation.from.id, signal),
      client.snapshot(relation.to.id, signal),
    ]);
    return { relation, assertion, from, to };
  });
  const data = resource.data;
  return (
    <>
      <button className="text-button" onClick={onBack}>
        <ArrowLeft size={14} /> Back to neighborhood
      </button>
      {!data ? (
        <LoadState error={resource.error} retry={resource.retry} />
      ) : (
        <section className="research-layer">
          <h3>{data.relation.label}</h3>
          <p>
            <button
              className="text-button"
              onClick={() => onEntity(data.from.ref.id)}
            >
              {data.from.displayName}
            </button>{" "}
            →{" "}
            <button
              className="text-button"
              onClick={() => onEntity(data.to.ref.id)}
            >
              {data.to.displayName}
            </button>
          </p>
          <p>{data.relation.explanation}</p>
          <p>
            {data.relation.epistemicCategory} ·{" "}
            {data.relation.verification.state}
          </p>
          <p className="muted">{data.relation.verification.rationale}</p>
          <p className="muted">
            Independent corroboration:{" "}
            {data.relation.verification.independentCorroboration.replaceAll(
              "_",
              " ",
            )}
          </p>
          <Fact fact={data.assertion} client={client} onEvidence={onEvidence} />
          {data.relation.evidenceIds
            .filter((id) => !data.assertion.evidenceIds.includes(id))
            .map((id) => (
              <button
                key={id}
                className="text-button"
                onClick={() => onEvidence(id)}
              >
                Inspect relation evidence
              </button>
            ))}
        </section>
      )}
    </>
  );
}

export function ResearchEvidence({
  id,
  client,
  onBack,
  onSource,
}: {
  id: string;
  client: ResearchClient;
  onBack: () => void;
  onSource: (source: SourceSelection) => void;
}) {
  const resource = useRead(`${client.dataset}:${id}`, (signal) =>
    client.evidence(id, signal),
  );
  const evidence = resource.data;
  return (
    <>
      <button className="text-button" onClick={onBack}>
        <ArrowLeft size={14} /> Back to context
      </button>
      {!evidence ? (
        <LoadState error={resource.error} retry={resource.retry} />
      ) : (
        <section className="research-layer">
          <p className="hash">{evidence.id}</p>
          {evidence.quote && <blockquote>{evidence.quote}</blockquote>}
          <p>{evidence.scope}</p>
          <EvidenceSource evidence={evidence} onSource={onSource} />
          <h3>Evidence use</h3>
          {evidence.uses.map((use, i) => (
            <p key={i}>
              {use.polarity} {use.target.kind} {use.target.id}@
              {use.target.revision} · {use.scope}
            </p>
          ))}
          <h3>Limits</h3>
          <ul>
            {evidence.limitations.map((value, i) => (
              <li key={i}>{value}</li>
            ))}
          </ul>
          <Provenance refs={Object.values(evidence.provenance).flat()} />
        </section>
      )}
    </>
  );
}
function EvidenceSource({
  evidence,
  onSource,
}: {
  evidence: EvidenceReference;
  onSource: (source: SourceSelection) => void;
}) {
  const source = evidence.source;
  if (source.kind === "external_source")
    return (
      <>
        <Link url={versionedUrl(source.url, source.versionLabel)}>Open original source</Link>
        <p className="muted">
          {source.versionLabel} · {source.locator} · Checked{" "}
          {knownDate(source.checkedOn)}
        </p>
        <p className="muted">
          External primary source; not a captured local document version.
        </p>
      </>
    );
  if (source.kind === "document_version")
    return (
      <>
        <button
          className="text-button"
          onClick={() =>
            onSource({
              kind: "document",
              id: source.versionId,
              title: "Evidence source version",
            })
          }
        >
          Read document version
        </button>
        <p className="hash">
          {source.versionId} · {source.contentHash}
        </p>
      </>
    );
  if (source.kind === "repository")
    return (
      <p className="hash">
        Repository {source.path} · lines {source.startLine}–{source.endLine} ·{" "}
        {source.sha256}
      </p>
    );
  return <p className="status-note">Fictional evidence · {source.caseId}</p>;
}

export function ResearchSource({
  selection,
  client,
  onBack,
  active,
  backLabel,
}: {
  selection: SourceSelection;
  client: ResearchClient;
  onBack: () => void;
  active: boolean;
  backLabel: string;
}) {
  const scroll = useRef<HTMLDivElement>(null);
  const position = useRef(0);
  const resource = useRead(
    `${client.dataset}:${selection.kind}:${selection.id}`,
    async (signal) => {
      if (selection.kind === "document") {
        const document = await client.document(selection.id, signal);
        return {
          text: document.body ?? document.excerpt ?? null,
          full: document.body !== null,
          sourceUrl: document.sourceUrl || selection.url,
          version: document.id,
          hash: document.contentHash,
          refs: document.provenance || [],
          omission: document.omissionReason,
        };
      }
      const ref = await client.repository(selection.id, signal);
      const resolved = await client.source(ref, signal);
      return {
        text: typeof resolved.value === "string" ? resolved.value : null,
        full: false,
        sourceUrl: null,
        version: selection.id,
        hash: null,
        refs: [ref],
        omission: "Repository reference section, not a captured article",
      };
    },
  );
  useLayoutEffect(() => {
    if (active && scroll.current) scroll.current.scrollTop = position.current;
  }, [active, resource.data]);
  return (
    <div
      className="library-detail research-source-reader"
      ref={scroll}
      onScroll={(e) => {
        if (active && e.currentTarget.clientHeight)
          position.current = e.currentTarget.scrollTop;
      }}
      aria-label="Research source reader"
    >
      <button className="text-button" onClick={onBack}>
        <ArrowLeft size={14} /> {backLabel}
      </button>
      <h1>{selection.title}</h1>
      {!resource.data ? (
        <LoadState error={resource.error} retry={resource.retry} />
      ) : (
        <>
          <p className="status-note">
            {resource.data.full
              ? "Captured source version"
              : "Audited excerpt only — full body is not included in this prepared dataset."}
          </p>
          <p className="muted">{resource.data.omission}</p>
          <Link url={resource.data.sourceUrl}>Open original source</Link>
          <details className="source-details">
            <summary>Version details</summary>
            <p className="hash">{resource.data.version}</p>
            <p className="hash">
              {resource.data.hash ||
                "Repository reference; no captured-body fingerprint"}
            </p>
          </details>
          {resource.data.text ? (
            <div className="research-source-text">
              <Markdown
                components={{
                  img: ({ src }) => <Link url={src}>Source image</Link>,
                  a: ({ href, children }) => <Link url={href}>{children}</Link>,
                }}
              >
                {resource.data.text}
              </Markdown>
            </div>
          ) : (
            <p className="status-note">
              No readable body or excerpt available.
            </p>
          )}
          <Provenance refs={resource.data.refs} />
        </>
      )}
    </div>
  );
}
