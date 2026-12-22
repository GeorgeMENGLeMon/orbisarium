import GeoBoardView from "./GeoBoardView";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ArrowUpRight, Building2, Check, Compass, FileText, Network, Plus, Radio, RotateCw, Rss, Search, Sparkles, UserRound, X } from "lucide-react";
import { publicationDay } from "../reader/sourceMarkupPolicy";
import { addLibraryProfile, getLibrary, type LibraryCatalog, type LibraryProfile, type StreamData, type StreamItem } from "./client";
import EntityGraphCanvas from "./EntityGraphCanvas";
import ObservatoryBriefView from "./ObservatoryBriefView";
import ObservatoryDraftPanel from "./ObservatoryDraftPanel";
import StreamLibraryProfile from "./StreamLibraryProfile";
import lilianWengAvatar from "./lilian-weng-speaker.png";
import "./StreamLibrary.css";

const reviewedPortraits = new Map([["person_lilian_weng", lilianWengAvatar]]);

export type StreamLibraryProps = {
  data: StreamData;
  initialProfileId?: string;
  initialViewMode?: "directory" | "graph" | "brief";
  initialGraphCenterId?: string;
  onOpen: (itemId: string, section?: string, version?: string, quote?: string) => unknown;
  onClose: () => void;
};

type GraphNode = StreamData["graph"]["nodes"][number];
type EntityKind = "organization" | "person" | "channel" | "publisher";
const entityLabels: Record<EntityKind, string> = {
  organization: "Organization", person: "Person", channel: "Channel", publisher: "Publisher",
};
const itemLabels: Record<StreamItem["kind"], string> = {
  original: "Original", paper: "Paper", report: "Report", idea: "Editorial hypothesis",
};

function entityKind(node: GraphNode): EntityKind | null {
  if (node.entityType === "organization") return "organization";
  return Object.hasOwn(entityLabels, node.kind) ? node.kind as EntityKind : null;
}

function capturedLogo(url: string | null | undefined) {
  return url && /^\/api\/v1\/workbench\/reading-stream\/logos\/[\w-]+$/.test(url) ? url : null;
}

function focusOnMount(element: HTMLElement | null) { element?.focus(); }

function EntityAvatar({kind, url}: {kind: EntityKind; url: string | null}) {
  const [failed, setFailed] = useState<string>();
  const Icon = kind === "person" ? UserRound : kind === "channel" ? Radio : Building2;
  return <span className="rs-library-avatar" aria-hidden="true">
    {url && url !== failed
      ? <img src={url} alt="" referrerPolicy="no-referrer" onError={() => setFailed(url)}/>
      : <Icon size={20}/>}
  </span>;
}

export default function StreamLibrary({data, initialProfileId, initialViewMode = "directory", initialGraphCenterId, onOpen, onClose}: StreamLibraryProps) {
  const [query, setQuery] = useState("");
  const [viewMode, setViewMode] = useState<"directory" | "graph" | "brief">(initialViewMode);
  const [graphCenterId, setGraphCenterId] = useState<string | undefined>(initialGraphCenterId);
  const [selectedId, setSelectedId] = useState<string | null>(initialProfileId ? `profile:${initialProfileId}` : null);
  const [catalog, setCatalog] = useState<LibraryCatalog | "loading" | "failed">("loading");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [addMode, setAddMode] = useState<"choose" | "manual" | "draft" | null>(null);
  const [candidateQuery, setCandidateQuery] = useState("");
  const [candidateFilter, setCandidateFilter] = useState<"all" | "deep_reviewed" | "notes">("all");
  const [savingProfile, setSavingProfile] = useState(false);
  const [addError, setAddError] = useState("");
  const [editingChannel, setEditingChannel] = useState(false);
  const addButton = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const focusSavedProfile = useRef(Boolean(initialProfileId));
  const group = useId();
  useEffect(() => { closeButton.current?.focus(); }, []);
  useEffect(() => {
    let current = true;
    getLibrary().then(result => {
      if (current) setCatalog(result);
    }, () => {
      if (current) setCatalog("failed");
    });
    return () => {current = false;};
  }, [loadAttempt]);
  const profileHeading = useCallback((heading: HTMLHeadingElement | null) => {
    if (heading && focusSavedProfile.current) {
      focusSavedProfile.current = false;
      heading.focus();
    }
  }, []);

  function updateProfile(profile: LibraryProfile, candidateId?: string) {
    setCatalog(previous => typeof previous === "string" ? previous : {
      ...previous,
      profiles: previous.profiles.some(item => item.id === profile.id)
        ? previous.profiles.map(item => item.id === profile.id ? profile : item)
        : [...previous.profiles, profile],
      candidates: previous.candidates.filter(item => item.id !== candidateId && item.id !== profile.id),
    });
  }

  async function saveProfile(input: Parameters<typeof addLibraryProfile>[0]) {
    setAddError("");
    setSavingProfile(true);
    try {
      const profile = await addLibraryProfile(input);
      updateProfile(profile, "candidateId" in input ? input.candidateId : undefined);
      focusSavedProfile.current = true;
      setQuery("");
      setSelectedId(`profile:${profile.id}`);
      setAddMode(null);
    } catch {
      setAddError("Could not save this profile. Try again.");
    } finally {
      setSavingProfile(false);
    }
  }

  async function editChannel(request: () => Promise<LibraryProfile>) {
    setEditingChannel(true);
    try {
      updateProfile(await request());
    } finally {
      setEditingChannel(false);
    }
  }

  function cancelAdd() {
    setAddMode(null);
    addButton.current?.focus();
  }

  function retryCatalog() {
    setCatalog("loading");
    setLoadAttempt(attempt => attempt + 1);
  }

  const nodes = new Map(data.graph.nodes.map(node => [node.id, node]));
  const items = new Map(data.items.map(item => [item.id, item]));
  const streamEntities = data.graph.nodes.flatMap(node => {
    const kind = entityKind(node);
    if (!kind) return [];
    const edges = data.graph.edges.filter(edge => edge.source === node.id || edge.target === node.id);
    const linkedIds = new Set(edges.map(edge => edge.source === node.id ? edge.target : edge.source));
    const articles = data.items.filter(item => linkedIds.has(item.id) || item.sourceOrganizationId === node.id);
    // An article avatar belongs to its publisher, not to every entity mentioned in it.
    const publisherItems = kind === "publisher" || kind === "organization" ? articles.filter(item =>
      item.sourceOrganizationId === node.id || edges.some(edge =>
        edge.kind === "published" && edge.source === node.id && edge.target === item.id)) : [];
    const avatar = capturedLogo(node.avatarUrl) ?? publisherItems.map(item => capturedLogo(item.avatarUrl)).find(Boolean) ?? null;
    return [{type: "stream" as const, id: `stream:${node.id}`, name: node.label, url: node.url, node, kind, edges, articles, avatar}];
  });
  const profiles = typeof catalog === "string" ? [] : catalog.profiles;
  const replay = typeof catalog !== "string" && catalog.replay === true;
  const candidates = typeof catalog === "string" ? [] : catalog.candidates.filter(candidate =>
    !profiles.some(profile => profile.id === candidate.id));
  const entities = [...profiles.map(profile => ({
    type: "profile" as const, id: `profile:${profile.id}`, name: profile.name, url: undefined,
    kind: profile.kind, avatar: reviewedPortraits.get(profile.id) ?? null, profile,
  })), ...streamEntities];
  const terms = query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const visible = entities.filter(entity => {
    const identity = entity.type === "stream"
      ? `${entity.node.id} ${entity.url ?? ""}`
      : `${entity.profile.id} ${(entity.profile.dossier?.aliases ?? []).join(" ")} ${entity.profile.dossier?.scholarId ?? ""} ${entity.profile.channels.map(channel => channel.url).join(" ")}`;
    const text = `${entity.name} ${identity} ${entityLabels[entity.kind]}`.toLocaleLowerCase();
    return terms.every(term => text.includes(term));
  });
  const activeEntity = visible.find(entity => entity.id === selectedId) ?? visible[0];
  const selected = activeEntity?.type === "stream" ? activeEntity : undefined;
  const entityIds = new Set(streamEntities.map(entity => entity.node.id));
  const label = (id: string) => nodes.get(id)?.label ?? items.get(id)?.title ?? id;
  const articleCount = (count: number) => `${count} ${count === 1 ? "article" : "articles"}`;

  function jumpToProfile(profileId: string) {
    const found = entities.find(entity => (entity.type === "profile" ? entity.profile.id : entity.node.id) === profileId);
    if (found) {
      focusSavedProfile.current = found.type === "profile";
      setEditingChannel(false);
      setQuery("");
      setSelectedId(found.id);
      setAddMode(null);
      setViewMode("directory");
      return;
    }
    const candidate = candidates.find(c => c.id === profileId);
    if (candidate) {
      setViewMode("directory");
      setCandidateFilter("all");
      setCandidateQuery(candidate.name);
      setAddError("");
      setAddMode("choose");
    }
  }

  return <section className="rs-library" data-view-mode={viewMode} lang="en" aria-labelledby={group + "title"} onKeyDown={event => {
    if (event.key !== "Escape" || event.nativeEvent.isComposing) return;
    event.preventDefault(); event.stopPropagation();
    if (addMode) { if (!savingProfile) cancelAdd(); }
    else onClose();
  }}>
    <header className="rs-library-header">
      <h2 id={group + "title"}>Library</h2>
      {viewMode === "directory" && <span className="rs-library-count" role="status">
        {terms.length ? `${visible.length} of ${entities.length} entities` : `${entities.length} ${entities.length === 1 ? "entity" : "entities"}`}
      </span>}
      <div className="rs-library-view-switch" role="group" aria-label="Library 视图切换">
        <button type="button" aria-pressed={viewMode === "directory"} onClick={() => setViewMode("directory")}>档案列表</button>
        <button type="button" data-testid="library-graph-tab" aria-pressed={viewMode === "graph"} onClick={() => {
          const derived = activeEntity?.type === "stream" ? activeEntity.node.id
            : activeEntity?.type === "profile" ? activeEntity.profile.id : undefined;
          if (derived) setGraphCenterId(derived);
          setAddMode(null);
          setViewMode("graph");
        }}><Network size={14} aria-hidden="true" />关系图谱</button>
        <button type="button" data-testid="library-brief-tab" aria-pressed={viewMode === "brief"} onClick={() => {
          setAddMode(null);
          setViewMode("brief");
        }}><Compass size={14} aria-hidden="true" />观察简报</button>
      </div>
      <button ref={addButton} type="button" className="rs-library-action rs-library-header-add"
        aria-expanded={Boolean(addMode)} disabled={savingProfile} onClick={() => {
          setViewMode("directory");
          if (addMode) cancelAdd();
          else {if (activeEntity) setSelectedId(activeEntity.id); setAddError(""); setAddMode("choose");}
        }}><Plus size={16} aria-hidden="true"/>Add</button>
      <button ref={closeButton} className="rs-library-close" type="button" onClick={onClose} title="Close Library" aria-label="Close Library"><X size={20}/></button>
    </header>
    {replay && <div className="rs-library-replay"><Rss size={15} aria-hidden="true"/>
      <strong>RSS replay</strong><span>Historical posts · simulated failure</span>
    </div>}
    {viewMode === "brief" ? <div className="rs-library-brief-stage">
      <GeoBoardView />
      <details><summary>查看历史观察简报</summary><ObservatoryBriefView /></details>
    </div> : viewMode === "graph" ? <div className="rs-library-graph-stage">
      <EntityGraphCanvas
        initialCenterId={graphCenterId}
        items={data.items}
        profileIds={new Set([...entities.map(entity => entity.type === "profile" ? entity.profile.id : entity.node.id), ...candidates.map(c => c.id)])}
        onOpenProfile={jumpToProfile}
        onOpenArticle={(itemId, sectionId, versionId, quote) => { onOpen(itemId, sectionId, versionId, quote); }}
      />
    </div> : <div className="rs-library-body" data-adding={Boolean(addMode)} data-profile={activeEntity?.type === "profile"}>
      <div className="rs-library-directory">
        <label className="rs-library-search">
          <Search size={17} aria-hidden="true"/>
          <input type="search" value={query} onChange={event => setQuery(event.target.value)}
            aria-label="Search entities" placeholder="Search entities"/>
        </label>
        <nav aria-label="Library entities">
          <ul className="rs-library-entities">{visible.map(entity => <li key={entity.id}>
            <button type="button" className="rs-library-entity" aria-label={entity.name} disabled={savingProfile}
              aria-pressed={!addMode && entity.id === activeEntity?.id}
              aria-controls={addMode ? undefined : group + "details"}
              onClick={() => {
                if (entity.type === "profile") {
                  if (!addMode && entity.id === activeEntity?.id) document.getElementById(group + "profile-name")?.focus();
                  else focusSavedProfile.current = true;
                }
                setSelectedId(entity.id);
                setAddMode(null);
              }}>
              <EntityAvatar kind={entity.kind} url={entity.avatar}/>
              <span className="rs-library-entity-text">
                <strong>{entity.name}</strong>
                <span className="rs-library-meta"><span>{entityLabels[entity.kind]}</span><span>{entity.type === "stream"
                  ? articleCount(entity.articles.length)
                  : entity.profile.origin === "observatory" ? "Observatory" : "Manual profile"}</span></span>
                {entities.some(other => other.id !== entity.id && other.name === entity.name) &&
                  <small>{entity.type === "stream" ? entity.url ?? entity.node.id : entity.profile.id}</small>}
              </span>
            </button>
          </li>)}</ul>
        </nav>
        {!visible.length && <p className="rs-library-empty">{entities.length ? "No matching entities." : "No recorded entities."}</p>}
        {!addMode && catalog === "failed" && <p className="rs-library-empty">Saved profiles unavailable.</p>}
      </div>
      {addMode && <section className="rs-library-details" aria-labelledby={group + "add-title"}>
        <header className="rs-library-profile">
          <div><h3 id={group + "add-title"} ref={focusOnMount} tabIndex={-1}>Add profile</h3></div>
        </header>
        {addMode === "draft" ? <ObservatoryDraftPanel
          onCommitted={profile => {
            updateProfile(profile);
            focusSavedProfile.current = true;
            setQuery("");
            setSelectedId(`profile:${profile.id}`);
            setAddMode(null);
          }}
          onOpenExisting={jumpToProfile}
          onCancel={cancelAdd}
        /> : addMode === "manual" ? <form className="rs-library-form" onSubmit={event => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          const name = String(values.get("name") ?? "").trim();
          if (!name) {setAddError("Enter a name."); return;}
          void saveProfile({name, kind: values.get("kind") === "organization" ? "organization" : "person"});
        }}>
          <label>Name<input ref={focusOnMount} name="name" required disabled={savingProfile}/></label>
          <label>Profile type<select name="kind" disabled={savingProfile}>
            <option value="person">Person</option><option value="organization">Organization</option>
          </select></label>
          <div className="rs-library-actions">
            <button className="rs-library-action" type="submit" disabled={savingProfile}><Check size={16} aria-hidden="true"/>Save profile</button>
            <button className="rs-library-action" type="button" onClick={cancelAdd} disabled={savingProfile}>Cancel</button>
          </div>
        </form> : <>
          {catalog === "loading" ? <p className="rs-library-empty" role="status">Loading profiles...</p>
            : catalog === "failed" ? <>
              <p className="rs-library-empty" role="alert">Could not load profiles.</p>
              <button type="button" className="rs-library-action" onClick={retryCatalog}><RotateCw size={16} aria-hidden="true"/>Retry loading profiles</button>
            </> : <section className="rs-library-section" aria-labelledby={group + "candidates"}>
              <h4 id={group + "candidates"}>Observatory candidates <span className="rs-library-count">{candidates.length}</span></h4>
              {candidates.length > 6 && <div className="rs-library-candidate-tools">
                <label className="rs-library-search rs-library-candidate-search">
                  <Search size={15} aria-hidden="true" />
                  <input type="search" value={candidateQuery} onChange={e => setCandidateQuery(e.target.value)}
                    aria-label="Filter Observatory candidates" placeholder="Search Source Atlas objects, topics, Shunyu Yao…" />
                </label>
                <div className="rs-library-candidate-pills" role="group" aria-label="Candidate filter">
                  {([["all", "All"], ["deep_reviewed", "Deep reviewed"], ["notes", "With notes"]] as const).map(([key, text]) => (
                    <button key={key} type="button" aria-pressed={candidateFilter === key} onClick={() => setCandidateFilter(key)}>{text}</button>
                  ))}
                </div>
              </div>}
              {(() => {
                const cTerms = candidateQuery.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
                const filteredCandidates = candidates.filter(c => {
                  if (candidateFilter === "deep_reviewed" && c.status !== "deep_reviewed") return false;
                  if (candidateFilter === "notes" && !c.linkedNoteItemId) return false;
                  if (!cTerms.length) return true;
                  const hay = `${c.name} ${c.id} ${(c.dossier?.aliases ?? []).join(" ")} ${c.dossier?.scholarId ?? ""} ${c.why ?? ""} ${(c.topics ?? []).join(" ")}`.toLocaleLowerCase();
                  return cTerms.every(t => hay.includes(t));
                });
                return filteredCandidates.length ? <ul className="rs-library-entities rs-library-candidates">
                  {filteredCandidates.slice(0, 80).map(candidate => <li key={candidate.id}>
                    <button type="button" className="rs-library-entity" aria-label={candidate.name} disabled={savingProfile}
                      onClick={() => void saveProfile({candidateId: candidate.id})}>
                      <EntityAvatar kind={candidate.kind} url={reviewedPortraits.get(candidate.id) ?? null}/>
                      <span className="rs-library-entity-text"><strong>{candidate.name}</strong>
                        <span className="rs-library-meta">
                          <span>{entityLabels[candidate.kind]}</span>
                          {candidate.status === "deep_reviewed" && <span>Deep reviewed</span>}
                          {candidate.linkedNoteItemId && <span>Dossier note</span>}
                        </span>
                        {candidate.why && <small>{candidate.why}</small>}
                      </span>
                      <Plus size={16} aria-hidden="true"/>
                    </button>
                  </li>)}
                </ul> : <p className="rs-library-empty">{candidates.length ? "No matching Observatory candidates." : "No Observatory candidates to add."}</p>;
              })()}
            </section>}
          <div className="rs-library-actions">
            {typeof catalog !== "string" && <button type="button" className="rs-library-action" data-testid="open-observatory-draft" disabled={savingProfile}
              onClick={() => {setAddError(""); setAddMode("draft");}}><Sparkles size={15} aria-hidden="true"/>+ Observatory 建档</button>}
            {typeof catalog !== "string" && <button type="button" className="rs-library-action" disabled={savingProfile}
              onClick={() => {setAddError(""); setAddMode("manual");}}><Plus size={16} aria-hidden="true"/>Add manually</button>}
            <button className="rs-library-action" type="button" onClick={cancelAdd} disabled={savingProfile}>Cancel</button>
          </div>
        </>}
        {savingProfile && <p className="rs-library-empty" role="status">Saving profile...</p>}
        {addError && <p className="rs-library-error" role="alert">{addError}</p>}
      </section>}
      {!addMode && activeEntity?.type === "profile" && <section className="rs-library-details" id={group + "details"}
        aria-label="Entity details" key={activeEntity.id}>
        <header className="rs-library-profile">
          <EntityAvatar kind={activeEntity.kind} url={activeEntity.avatar}/>
          <div><span className="rs-library-meta"><span>{entityLabels[activeEntity.kind]}</span>
            <span>{activeEntity.profile.origin === "observatory" ? "Observatory" : "Manual profile"}</span></span>
            <h3 id={group + "profile-name"} tabIndex={-1} ref={profileHeading}>{activeEntity.name}</h3>
            {publicationDay(activeEntity.profile.checkedOn) && <p className="rs-library-meta">
              Sources checked <time dateTime={activeEntity.profile.checkedOn!}>{publicationDay(activeEntity.profile.checkedOn)}</time></p>}
          </div>
        </header>
        <StreamLibraryProfile profile={activeEntity.profile} editing={editingChannel} replay={replay}
          graphAvatar={activeEntity.avatar && <EntityAvatar kind={activeEntity.kind} url={activeEntity.avatar}/>}
          onOpenNote={noteId => onOpen(noteId)}
          onSelectProfile={jumpToProfile}
          onOpenInGraph={centerId => {
            setGraphCenterId(centerId);
            setAddMode(null);
            setViewMode("graph");
          }}
          onEdit={editChannel} onRefresh={updateProfile}/>
      </section>}
      {!addMode && selected && <section className="rs-library-details" id={group + "details"} aria-label="Entity details" key={selected.id}>
        <header className="rs-library-profile">
          <EntityAvatar kind={selected.kind} url={selected.avatar}/>
          <div><span className="rs-library-meta">{entityLabels[selected.kind]}</span><h3>{selected.node.label}</h3>
            {selected.node.url && <p className="rs-library-meta">{selected.node.url}</p>}
          </div>
        </header>
        <section className="rs-library-section" aria-labelledby={group + "articles"}>
          <h4 id={group + "articles"}>Linked articles <span className="rs-library-count">{selected.articles.length}</span></h4>
          {selected.articles.length ? <ul className="rs-library-articles" aria-label="Linked articles">
            {selected.articles.map(item => <li key={JSON.stringify([item.id, item.versionId])}>
              <button type="button" className="rs-library-article" aria-label={`Open article: ${item.title}`}
                title={`${item.title} (${item.versionId})`}
                onClick={() => onOpen(item.id, undefined, item.versionId)}>
                <FileText size={17} aria-hidden="true"/>
                <span><strong>{item.title}</strong><span className="rs-library-meta">
                  <span>{item.publisher}</span><span>{itemLabels[item.kind]}</span>
                  {item.versionLabel ? <span>{item.versionLabel}</span> : publicationDay(item.publishedAt) &&
                    <time dateTime={item.publishedAt!}>{publicationDay(item.publishedAt)}</time>}
                </span></span>
                <ArrowUpRight size={16} aria-hidden="true"/>
              </button>
            </li>)}
          </ul> : <p className="rs-library-empty">No linked articles.</p>}
        </section>
        <section className="rs-library-section" aria-labelledby={group + "relationships"}>
          <h4 id={group + "relationships"}>Recorded relationships <span className="rs-library-count">{selected.edges.length}</span></h4>
          {selected.edges.length ? <ul className="rs-library-relations" aria-label="Recorded relationships">
            {selected.edges.map((edge, index) => {
              const otherId = edge.source === selected.node.id ? edge.target : edge.source;
              const otherItem = items.get(otherId);
              const citation = edge.citation;
              const citedItem = citation && data.items.find(item => item.id === citation.itemId && item.versionId === citation.versionId);
              const citationAvailable = citedItem && citedItem.sections.some(section => section.id === citation?.sectionId);
              return <li key={index}>
                <div className="rs-library-relation-title"><strong>{edge.label}</strong><span className="rs-library-meta">{edge.kind}</span></div>
                <p className="rs-library-direction">{label(edge.source)} → {label(edge.target)}</p>
                {entityIds.has(otherId)
                  ? <button type="button" className="rs-library-link" aria-label={`View entity: ${label(otherId)}`}
                    onClick={() => {setQuery(""); setSelectedId(`stream:${otherId}`);}}>{label(otherId)}<ArrowUpRight size={14} aria-hidden="true"/></button>
                  : otherItem && <button type="button" className="rs-library-link" aria-label={`Open related article: ${otherItem.title}`}
                    title={`${otherItem.title} (${otherItem.versionId})`}
                    onClick={() => onOpen(otherItem.id, undefined, otherItem.versionId)}>{otherItem.title}<ArrowUpRight size={14} aria-hidden="true"/></button>}
                {citation && <div className="rs-library-evidence">
                  <blockquote>{citation.quote}</blockquote>
                  {citationAvailable ? <button type="button" className="rs-library-link" aria-label={`Open citation: ${citation.label}`}
                    title={`${citation.versionId} (${citation.sectionId})`}
                    onClick={() => onOpen(citation.itemId, citation.sectionId, citation.versionId)}>{citation.label}<ArrowUpRight size={14} aria-hidden="true"/></button>
                    : <><span>{citation.label}</span><p className="rs-library-meta">{citedItem ? "Citation section unavailable." : "Citation version unavailable."}</p></>}
                </div>}
              </li>;
            })}
          </ul> : <p className="rs-library-empty">No recorded relationships.</p>}
        </section>
      </section>}
    </div>}
  </section>;
}
