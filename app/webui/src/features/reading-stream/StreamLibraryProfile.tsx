import { useId, useRef, useState, type ReactNode } from "react";
import { ArrowUpRight, AtSign, BookOpen, FileText, GitBranch, Globe, GraduationCap, Link2, Plus, RotateCcw, RotateCw, Rss, Unlink2 } from "lucide-react";
import { RequestError } from "../../api/workbench";
import { publicationDay, publicSourceUrl } from "../reader/sourceMarkupPolicy";
import { addLibraryChannel, refreshLibraryProfile, removeLibraryChannel, resetLibraryReplay, type LibraryChannelKind, type LibraryProfile, type LibraryRefresh } from "./client";

const channelLabels: Record<LibraryChannelKind, string> = {
  website: "Website", blog: "Blog", x: "X", scholar: "Google Scholar", github: "GitHub", rss: "RSS", other: "Other",
};
const channelIcons = {
  website: Globe, blog: BookOpen, x: AtSign, scholar: GraduationCap, github: GitBranch, rss: Rss, other: Link2,
};
const localDay = new Intl.DateTimeFormat("en-CA", {year: "numeric", month: "2-digit", day: "2-digit"});

function SourceLink({url, label, accessibleName}: {url: string; label: string; accessibleName?: string}) {
  const href = publicSourceUrl(url, null);
  return href ? <a className="rs-library-link" href={href} target="_blank" rel="noreferrer" aria-label={accessibleName}>
    <span>{label}</span><ArrowUpRight size={14} aria-hidden="true"/>
  </a> : <span>{label}</span>;
}

function focusOnMount(element: HTMLElement | null) { element?.focus(); }

export default function StreamLibraryProfile({profile, editing, replay, graphAvatar, onOpenNote, onEdit, onRefresh}: {
  profile: LibraryProfile;
  editing: boolean;
  replay: boolean;
  graphAvatar?: ReactNode;
  onOpenNote?: (itemId: string) => unknown;
  onEdit: (request: () => Promise<LibraryProfile>) => Promise<void>;
  onRefresh: (profile: LibraryProfile) => void;
}) {
  const group = useId();
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<"refresh" | "reset" | null>(null);
  const [receipt, setReceipt] = useState<LibraryRefresh | null>(null);
  const [refreshError, setRefreshError] = useState("");
  const locked = editing || pending !== null;
  const add = useRef<HTMLButtonElement>(null);
  const channelName = (id: string) => {
    const channel = profile.channels.find(candidate => candidate.id === id);
    return channel ? channelLabels[channel.kind] : "Channel unavailable";
  };
  const activity = [...profile.activity].sort((a, b) => b.publishedAt.localeCompare(a.publishedAt));
  const fresh = new Set(receipt?.newUrls);
  const focusRow = (id: string) => document.getElementById(id)?.focus();

  function closeForm() {
    setAdding(false);
    setError("");
    add.current?.focus();
  }

  async function linkChannel(kind: LibraryChannelKind, url: string) {
    if (!publicSourceUrl(url, null)) {setError("Enter an HTTP or HTTPS URL without credentials."); return;}
    setError("");
    try {
      await onEdit(() => addLibraryChannel(profile.id, {kind, url}));
      closeForm();
    } catch (error) {
      setError(error instanceof RequestError && error.status === 409 ? error.message
        : error instanceof RequestError && error.status === 422 ? `Check the ${channelLabels[kind]} URL.`
        : "Could not link this channel. Try again.");
    }
  }

  async function unlinkChannel(id: string) {
    setError("");
    try {
      await onEdit(() => removeLibraryChannel(profile.id, id));
      add.current?.focus();
    } catch {
      setError("Could not unlink this channel. Try again.");
    }
  }

  const isLilian = profile.id === "person_lilian_weng";
  const feedLabel = isLilian ? "Lil'Log RSS" : `${profile.name} RSS`;

  async function refresh() {
    setPending("refresh");
    setRefreshError("");
    try {
      const result = await refreshLibraryProfile(profile.id);
      onRefresh(result.profile);
      setReceipt(result);
    } catch (error) {
      setRefreshError(error instanceof RequestError && (error.status === 502 || error.status === 409) ? error.message
        : `Could not check ${feedLabel}. Saved activity is unchanged.`);
    } finally {
      setPending(null);
    }
  }

  async function resetReplay() {
    setPending("reset");
    setRefreshError("");
    try {
      onRefresh(await resetLibraryReplay());
      setReceipt(null);
    } catch {
      setRefreshError("Could not reset the replay. Saved activity is unchanged.");
    } finally {
      setPending(null);
    }
  }

  return <div className="rs-library-profile-content">
    <div className="rs-library-profile-records">
    {(profile.why || profile.linkedNoteItemId || profile.autoCapture === "unverified" || (profile.topics?.length ?? 0) > 0) && (
      <section className="rs-library-section rs-library-atlas-summary" aria-label="Source Atlas summary">
        {profile.why && <p className="rs-library-meta">{profile.why}</p>}
        <div className="rs-library-meta">
          {profile.status && <span>Status: {profile.status}</span>}
          {profile.autoCapture && <span>Auto-capture: {profile.autoCapture}</span>}
          {(profile.topics?.length ?? 0) > 0 && <span>Topics: {profile.topics!.join(", ")}</span>}
        </div>
        {profile.linkedNoteItemId && onOpenNote && <div className="rs-library-actions">
          <button type="button" className="rs-library-action" data-testid="open-atlas-note"
            onClick={() => onOpenNote(profile.linkedNoteItemId!)}>
            <BookOpen size={15} aria-hidden="true" />阅读 Source Atlas 深研档案
          </button>
        </div>}
      </section>
    )}
    <section className="rs-library-section" aria-labelledby={group + "channels"}>
      <div className="rs-library-section-bar">
        <h4 id={group + "channels"}>Channels</h4>
        <button ref={add} type="button" className="rs-library-action" aria-disabled={locked} aria-expanded={adding}
          onClick={() => {
            if (locked) return;
            if (adding) closeForm();
            else {setError(""); setAdding(true);}
          }}><Plus size={16} aria-hidden="true"/>Add channel</button>
      </div>
      {adding && <form className="rs-library-form rs-library-channel-form" onKeyDown={event => {
        if (event.key !== "Escape" || event.nativeEvent.isComposing) return;
        event.preventDefault(); event.stopPropagation();
        if (!editing) closeForm();
      }} onSubmit={event => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        void linkChannel(values.get("kind") as LibraryChannelKind, String(values.get("url") ?? "").trim());
      }}>
        <label>Channel type<select ref={focusOnMount} name="kind" disabled={editing}>
          {Object.entries(channelLabels).map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}
        </select></label>
        <label>Channel URL<input name="url" type="url" placeholder="https://" required disabled={editing}/></label>
        <div className="rs-library-actions">
          <button type="submit" className="rs-library-action" disabled={editing}><Link2 size={16} aria-hidden="true"/>Link channel</button>
          <button type="button" className="rs-library-action" disabled={editing} onClick={closeForm}>Cancel</button>
        </div>
      </form>}
      {editing && <p className="rs-library-empty" role="status">Updating channels...</p>}
      {error && <p className="rs-library-error" role="alert">{error}</p>}
      {profile.channels.length ? <ul className="rs-library-profile-rows" aria-label="Channels">
        {profile.channels.map((channel, index) => {
          const label = channelLabels[channel.kind];
          const Icon = channelIcons[channel.kind];
          const unlinkLabel = profile.channels.filter(other => other.kind === channel.kind && other.evidenceUrl === null).length > 1
            ? `Unlink ${label}: ${channel.url}` : `Unlink ${label}`;
          return <li key={channel.id} id={group + "channel-" + index} tabIndex={-1} className="rs-library-channel-row">
            <Icon size={17} aria-hidden="true"/>
            <div>
              <div className="rs-library-channel-links">
                <SourceLink url={channel.url} label={label}/>
                {channel.evidenceUrl !== null &&
                  <SourceLink url={channel.evidenceUrl} label="Evidence" accessibleName={`Evidence for ${label}`}/>}
              </div>
              <p className="rs-library-meta">{channel.url}</p>
              {channel.evidenceUrl === null && <p className="rs-library-meta">User-linked</p>}
            </div>
            {channel.evidenceUrl === null && <button type="button" className="rs-library-action rs-library-icon-action" disabled={locked}
              onClick={() => void unlinkChannel(channel.id)} aria-label={unlinkLabel} title={unlinkLabel}>
              <Unlink2 size={17} aria-hidden="true"/>
            </button>}
          </li>;
        })}
      </ul> : <p className="rs-library-empty">No linked channels.</p>}
    </section>
    <section className="rs-library-section" aria-labelledby={group + "activity"}>
      <div className="rs-library-section-bar">
        <h4 id={group + "activity"}>Indexed activity</h4>
        {profile.refreshFeedUrl && <div className="rs-library-refresh-actions">
          {replay && <button type="button" className="rs-library-action rs-library-icon-action"
            aria-label="Reset replay" title="Reset replay" aria-disabled={locked || adding}
            onClick={() => {if (!locked && !adding) void resetReplay();}}><RotateCcw size={16} aria-hidden="true"/></button>}
          <button type="button" className="rs-library-action"
            aria-label={`Refresh ${feedLabel}`} title={profile.refreshFeedUrl} aria-disabled={locked || adding}
            onClick={() => {if (!locked && !adding) void refresh();}}><RotateCw size={16} aria-hidden="true"/>Refresh RSS</button>
        </div>}
      </div>
      {refreshError ? <p role="alert" className="rs-library-error">{refreshError}</p>
        : (pending || receipt) && <p role="status" className="rs-library-meta">
          {pending === "reset" ? "Resetting replay..." : pending === "refresh" ? `Checking ${feedLabel}...`
            : receipt?.status === "unchanged" ? "No new posts."
            : `${fresh.size} new ${fresh.size === 1 ? "post" : "posts"}.`}
        </p>}
      {activity.length ? <ul className="rs-library-profile-rows" aria-label="Indexed activity">
        {activity.map((item, index) => <li key={item.url} id={group + "activity-" + index} tabIndex={-1} className="rs-library-activity-row">
          <div className="rs-library-meta">
            {publicationDay(item.publishedAt) && <time dateTime={item.publishedAt}>{publicationDay(item.publishedAt)}</time>}
            <span>{channelName(item.channelId)}</span>
            {fresh.has(item.url) ? <strong className="rs-library-new">New</strong>
              : item.discoveredAt && <span>{replay ? "Replayed" : "Added"}{" "}
                <time dateTime={item.discoveredAt}>{localDay.format(new Date(item.discoveredAt))}</time></span>}
          </div>
          <div className="rs-library-activity-links">
            <SourceLink url={item.url} label={item.title}/>
            <SourceLink url={item.sourceUrl} label="Source" accessibleName={`Source for ${item.title}`}/>
          </div>
        </li>)}
      </ul> : <p className="rs-library-empty">No indexed activity.</p>}
    </section>
    </div>
    <section className="rs-library-section" aria-labelledby={group + "graph"}>
      <h4 id={group + "graph"}>Relationship graph</h4>
      {profile.channels.length ? <div className="rs-library-graph">
        <strong className="rs-library-graph-root">{graphAvatar}{profile.name}</strong>
        <ul aria-label={`Connected channels for ${profile.name}`}>
          {profile.channels.map((channel, index) => {
            const label = channelLabels[channel.kind];
            const Icon = channelIcons[channel.kind];
            const matches = activity.flatMap((item, itemIndex) => item.channelId === channel.id ? [{item, itemIndex}] : []);
            return <li key={channel.id}>
              <button type="button" className="rs-library-graph-node" aria-label={`View channel: ${label}`}
                onClick={() => focusRow(group + "channel-" + index)}>
                <Icon size={16} aria-hidden="true"/><span>{label}<small>{publicSourceUrl(channel.url, null) && new URL(channel.url).hostname}</small></span>
              </button>
              {matches.length > 0 && <ul aria-label={`Indexed activity from ${label}`}>
                {matches.map(({item, itemIndex}) => <li key={itemIndex}>
                  <button type="button" className="rs-library-graph-node" aria-label={`View activity: ${item.title}`}
                    onClick={() => focusRow(group + "activity-" + itemIndex)}>
                    <FileText size={16} aria-hidden="true"/><span>{item.title}</span>
                  </button>
                </li>)}
              </ul>}
            </li>;
          })}
        </ul>
      </div> : <p className="rs-library-empty">No connected channels.</p>}
    </section>
  </div>;
}
