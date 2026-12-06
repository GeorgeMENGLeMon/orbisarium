import { useEffect, useState } from "react";
import { ArrowLeft, ExternalLink } from "lucide-react";
import {
  dateLabel,
  type ConceptRef,
  type LibraryWork,
  type TargetProfile as Profile,
  type WorkbenchClient,
} from "../../api/workbench";

export function TargetProfile({
  entityId,
  client,
  onReturn,
  onSelectEvent,
  onConcept,
  onWork,
  onReady,
  returnLabel = "Back to article",
}: {
  entityId: string;
  client: WorkbenchClient;
  onReturn: () => void;
  onSelectEvent: (id: string) => void;
  onConcept?: (concept: ConceptRef) => void;
  onWork?: (work: LibraryWork) => void;
  onReady?: () => void;
  returnLabel?: string;
}) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setProfile(null);
    setError("");
    client
      .targetProfile(entityId)
      .then((result) => {
        if (!cancelled) setProfile(result);
      })
      .catch((reason) => {
        if (!cancelled) setError(String(reason));
      });
    return () => {
      cancelled = true;
    };
  }, [client, entityId, retry]);
  useEffect(() => {
    if (profile) onReady?.();
  }, [profile, onReady]);
  return (
    <section className="target-profile" aria-label="Target profile">
      <button className="text-button profile-return" onClick={onReturn}>
        <ArrowLeft size={15} /> {returnLabel}
      </button>
      {error && (
        <p className="status-note" role="alert">
          Profile unavailable: {error}{" "}
          <button
            className="text-button"
            onClick={() => setRetry((v) => v + 1)}
          >
            Retry profile
          </button>
        </p>
      )}
      {!error && !profile && (
        <p className="status-note">Loading target profile…</p>
      )}
      {profile && (
        <>
          <header className="profile-header">
            <span className="avatar" aria-hidden="true">
              {profile.identity.name.slice(0, 1)}
            </span>
            <div>
              <h1>{profile.identity.name}</h1>
              <p className="muted">
                {typeLabel(profile.identity.kind)} ·{" "}
                {profile.directory?.records.length
                  ? "Directory profile"
                  : "Partial profile"}
              </p>
            </div>
          </header>
          <div className="profile-grid">
            <div>
              <section className="profile-section">
                <h2>Identity & research</h2>
                {profile.identity.canonicalUrl && (
                  <a
                    href={profile.identity.canonicalUrl}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Identity page <ExternalLink size={13} />
                  </a>
                )}
                {profile.topics.length > 0 && (
                  <p>{profile.topics.join(" · ")}</p>
                )}
                {profile.concepts.length > 0 ? (
                  <>
                    <p className="muted">Directory research directions</p>
                    <div className="concept-links">
                      {profile.concepts.map((concept) =>
                        onConcept ? (
                          <button
                            className="text-button"
                            key={concept.id}
                            onClick={() => onConcept(concept)}
                          >
                            {concept.name}
                          </button>
                        ) : (
                          <span key={concept.id}>{concept.name}</span>
                        ),
                      )}
                    </div>
                  </>
                ) : (
                  !profile.topics.length && (
                    <p className="muted">
                      Research directions have not been catalogued.
                    </p>
                  )
                )}
              </section>
              <section className="profile-section">
                <h2>Why follow</h2>
                <p>
                  {profile.whyTracked ||
                    "Tracking rationale has not been documented yet."}
                </p>
              </section>
              <section className="profile-section">
                <h2>Recommended reading</h2>
                {profile.works.length ? (
                  <>
                    <p className="muted">
                      Directory recommendations; authorship is not implied.
                    </p>
                    <ul className="profile-activity">
                      {profile.works.map((work) => (
                        <li key={work.id}>
                          {onWork ? (
                            <button onClick={() => onWork(work)}>
                              {work.name}
                            </button>
                          ) : work.eventId ? (
                            <button
                              onClick={() => onSelectEvent(work.eventId!)}
                            >
                              {work.name}
                            </button>
                          ) : (
                            <a href={work.url} target="_blank" rel="noreferrer">
                              {work.name} <ExternalLink size={12} />
                            </a>
                          )}
                          <small>
                            {work.workType} ·{" "}
                            {work.eventId
                              ? "Local article available"
                              : "External original"}
                          </small>
                          {work.reviews.map((review) => (
                            <p key={review.recordId}>{review.text}</p>
                          ))}
                        </li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <p className="muted">No recommended works recorded yet.</p>
                )}
              </section>
              <section className="profile-section">
                <h2>Local activity</h2>
                {profile.activity.length ? (
                  <ul className="profile-activity">
                    {profile.activity.map((item) => (
                      <li key={item.id}>
                        <button onClick={() => onSelectEvent(item.id)}>
                          {item.title}
                        </button>
                        <small>
                          {item.publishedAt ? "Published" : "Captured"}{" "}
                          {dateLabel(item.publishedAt || item.capturedAt)} ·{" "}
                          {item.sourceLabel}
                        </small>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted">
                    No linked local events. This directory has not started
                    collection.
                  </p>
                )}
              </section>
            </div>
            <aside className="profile-side">
              {profile.directory && (
                <section>
                  <h2>Directory review</h2>
                  <p>
                    {profile.directory.reviewStatus === "deep_reviewed"
                      ? "Source review recorded"
                      : "Candidate / needs review"}
                    <small>
                      Last checked: {dateLabel(profile.directory.checkedOn)}
                    </small>
                  </p>
                  <p>Automated capture: unverified</p>
                  {profile.directory.classificationNotes.map((note) => (
                    <p key={note}>{note}</p>
                  ))}
                </section>
              )}
              <section>
                <h2>Source channels</h2>
                {profile.channels.length ? (
                  profile.channels.map((channel) => (
                    <p key={channel.type + ":" + channel.url}>
                      <a href={channel.url} target="_blank" rel="noreferrer">
                        {typeLabel(channel.type)} <ExternalLink size={12} />
                      </a>
                      <small>
                        {channel.status === "tracked_source"
                          ? "Linked to local articles"
                          : "Not capture-verified"}
                      </small>
                      <small>
                        Last successful fetch:{" "}
                        {channel.lastSuccess
                          ? dateLabel(channel.lastSuccess)
                          : "Not recorded"}
                      </small>
                    </p>
                  ))
                ) : (
                  <p className="muted">No confirmed channels recorded.</p>
                )}
                {profile.directory &&
                  profile.directory.missingChannels.length > 0 && (
                    <p className="muted">
                      Not recorded:{" "}
                      {profile.directory.missingChannels
                        .map(typeLabel)
                        .join(", ")}
                    </p>
                  )}
              </section>
              <section>
                <h2>Gaps & questions</h2>
                <ul>
                  {[
                    ...profile.gaps,
                    ...(profile.directory?.questions || []),
                  ].map((gap, i) => (
                    <li key={i}>{gap}</li>
                  ))}
                </ul>
              </section>
              {profile.directory && (
                <section>
                  <h2>Directory provenance</h2>
                  {profile.directory.records.map((record) => (
                    <div className="directory-record" key={record.id}>
                      <p>
                        {record.origin || "Local directory"}
                        <small>{record.id}</small>
                      </p>
                      {record.discovery_path && <p>{record.discovery_path}</p>}
                      {record.activity && (
                        <p>
                          Last visible update:{" "}
                          {dateLabel(record.activity.last_visible_update)}
                          <small>Automated access: not tested</small>
                        </p>
                      )}
                    </div>
                  ))}
                </section>
              )}
            </aside>
          </div>
        </>
      )}
    </section>
  );
}

export function typeLabel(kind: string) {
  const labels: Record<string, string> = {
    person: "Person",
    lab: "Lab",
    team: "Team",
    research_group: "Research group",
    organization: "Organization",
    institute: "Institute",
    department: "Department",
    community: "Community",
    seminar: "Seminar",
    project: "Project",
    x: "X",
    github: "GitHub",
  };
  return (
    labels[kind] ||
    kind.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase())
  );
}
