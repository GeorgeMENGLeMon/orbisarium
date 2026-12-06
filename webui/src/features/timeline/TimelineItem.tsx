import { dateLabel, type Entity, type Entry } from "../../api/workbench";

export type TimelineItemProps = {
  compact?: boolean;
  item: Entry;
  selected: boolean;
  onSelect: (id: string) => void;
  onTarget?: (entity: Entity, shift: boolean) => void;
};

export function TimelineItem({
  item,
  selected,
  onSelect,
  onTarget,
  compact = false,
}: TimelineItemProps) {
  const entity = item.entities[0];
  const identity = (
    <>
      <span className="avatar" aria-hidden="true">
        {(entity?.name || item.sourceLabel).slice(0, 1)}
      </span>
      <span>{entity?.name || item.sourceLabel}</span>
      {!item.state.read && <span className="unread-dot" title="Unread" />}
    </>
  );
  return (
    <article data-stream-entry={item.id} className={`timeline-item ${selected ? "selected" : ""}`}>
      <div className="item-meta">
        {entity && onTarget ? (
          <button
            className="entity-name entity-link"
            title={`View ${entity.name} profile`}
            aria-label={`View ${entity.name} profile`}
            onClick={(event) => onTarget(entity, event.shiftKey)}
          >
            {identity}
          </button>
        ) : (
          <span className="entity-name">{identity}</span>
        )}
        <time
          className="item-time"
          dateTime={item.publishedAt || item.capturedAt || undefined}
          title={`${item.publishedAt ? "Published" : "Captured"} ${dateLabel(item.publishedAt || item.capturedAt)}`}
        >
          {!item.publishedAt && "Captured "}
          {dateLabel(item.publishedAt || item.capturedAt)}
        </time>
      </div>
      <button
        type="button"
        className="item-select"
        aria-label={item.title}
        aria-pressed={selected}
        onClick={() => onSelect(item.id)}
      >
        <span className="item-title">{item.title}</span>
        {compact ? <>{((entity && item.sourceLabel !== entity.name) || item.dataKind === "demo") && <span className="item-source">{item.dataKind === "demo" ? "Demo · " : ""}{item.sourceLabel}</span>}
          {item.analysis?.versionId === item.versionId && <span className="scan-excerpt">Analysis · {item.analysis.text}</span>}</> : <span className="item-footer">
          <span className="item-source">{item.sourceLabel}</span>
          <span className="item-state">
            {item.dataKind === "demo"
              ? "Demo"
              : item.origin === "archive"
                ? "Archive"
                : item.analysis
                  ? "Existing analysis"
                  : "Not analyzed"}
          </span>
        </span>}
      </button>
    </article>
  );
}
