import { dateLabel, type Entity, type Entry } from "../../api/workbench";

export type TimelineItemProps = {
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
}: TimelineItemProps) {
  const entity = item.entities[0];
  const identity = (
    <>
      <span className="avatar" aria-hidden="true">
        {(entity?.name || item.sourceLabel).slice(0, 1)}
      </span>
      <span>{entity?.name || item.sourceLabel}</span>
      {!item.state.read && <span className="unread-dot" title="未读" />}
    </>
  );
  return (
    <article className={`timeline-item ${selected ? "selected" : ""}`}>
      <div className="item-meta">
        {entity && onTarget ? (
          <button
            className="entity-name entity-link"
            title={`查看 ${entity.name} 的档案`}
            aria-label={`查看 ${entity.name} 的档案`}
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
          title={`${item.publishedAt ? "发布于" : "获取于"} ${dateLabel(item.publishedAt || item.capturedAt)}`}
        >
          {!item.publishedAt && "获取 "}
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
        <span className="item-footer">
          <span className="item-source">{item.sourceLabel}</span>
          <span className="item-state">
            {item.dataKind === "demo"
              ? "示例"
              : item.origin === "archive"
                ? "历史资料"
                : item.analysis
                  ? "已有分析"
                  : "未分析"}
          </span>
        </span>
      </button>
    </article>
  );
}
