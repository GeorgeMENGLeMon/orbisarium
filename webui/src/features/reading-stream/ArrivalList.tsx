import { Component, createRef, useId, useState, type ReactNode } from "react";
import { ArrowDown, Newspaper } from "lucide-react";
import type { StreamItem } from "./client";
import "./ArrivalList.css";

type Arrival = Pick<StreamItem, "id" | "publisher" | "avatarUrl">;
type Props = {
  /** Server-confirmed pending articles; use null outside the all-articles view. */
  pending: readonly Arrival[] | null;
  busy: boolean;
  /** Commit the reveal state only. Never select a row or change the reader. */
  onReveal: () => Promise<unknown>;
  children: ReactNode;
};

function logoPath(item: Arrival) {
  return item.avatarUrl && /^\/api\/v1\/workbench\/reading-stream\/logos\/[\w-]+$/.test(item.avatarUrl)
    ? item.avatarUrl : null;
}

function SourceCircle({ source }: { source: Arrival }) {
  const path = logoPath(source);
  const [broken, setBroken] = useState<string | null>(null);
  return <span className="rs-arrival-circle" title={source.publisher}>
    {path && broken !== path ? <img src={path} alt="" referrerPolicy="no-referrer" onError={() => setBroken(path)} />
      : Array.from(source.publisher.trim())[0]?.toUpperCase() || <Newspaper size={15} />}
  </span>;
}

function ArrivalButton({ pending, working, busy, onClick, buttonRef, listId }: {
  pending: readonly Arrival[]; working: boolean; busy: boolean; onClick: () => void;
  buttonRef: React.RefObject<HTMLButtonElement | null>; listId: string;
}) {
  const description = useId();
  const sources = new Map<string, Arrival>();
  for (const item of pending) {
    const previous = sources.get(item.publisher);
    if (!previous || (!logoPath(previous) && logoPath(item))) sources.set(item.publisher, item);
  }
  const publishers = [...sources.keys()].join("、");
  return <div className="rs-arrival-bar">
    <button type="button" className="rs-arrival-trigger" data-testid="stream-arrivals" ref={buttonRef}
      aria-controls={listId} aria-describedby={description} aria-disabled={busy || working} aria-busy={working}
      onMouseDown={event => {
        // A pointer reveal is not a request to leave a focused note, tab, or row.
        if (document.activeElement && document.activeElement !== document.body) event.preventDefault();
      }} onClick={onClick}>
      <span className="rs-arrival-circles" aria-hidden="true" title={publishers}>
        {[...sources.values()].slice(0, 3).map(source => <SourceCircle source={source} key={source.publisher} />)}
        {sources.size > 3 && <span className="rs-arrival-circle rs-arrival-extra">+{sources.size - 3}</span>}
      </span>
      <span>{working ? "正在展开…" : `展开 ${pending.length} 篇`}</span><ArrowDown size={16} aria-hidden="true" />
    </button>
    <span id={description} className="rs-arrival-sr">来源：{publishers}</span>
  </div>;
}

type Snapshot = {
  removed: Set<string>;
  before: Map<HTMLElement, DOMRect>;
  anchor?: HTMLElement;
  transferFocus: boolean;
};

function rowElements(list: HTMLElement) {
  return Array.from(list.querySelectorAll<HTMLElement>(":scope > [data-arrival-id]"));
}

// A commit snapshot sees the *latest* scroll and focus, even after a slow reveal.
class ArrivalViewport extends Component<Props & { listId: string }, { working: boolean; message: string }, Snapshot | null> {
  state = { working: false, message: "" };
  private list = createRef<HTMLDivElement>();
  private button = createRef<HTMLButtonElement>();
  private requested: Set<string> | null = null;

  private finishMotion = (event: AnimationEvent) => {
    if (event.animationName !== "rs-arrival-drop" && event.animationName !== "rs-arrival-shift") return;
    const row = event.target as HTMLElement;
    delete row.dataset.arrivalMotion;
    row.style.removeProperty("--rs-arrival-offset");
    row.style.removeProperty("--rs-arrival-delay");
  };

  componentDidMount() {
    this.list.current?.addEventListener("animationend", this.finishMotion);
    this.list.current?.addEventListener("animationcancel", this.finishMotion);
  }

  componentWillUnmount() {
    this.list.current?.removeEventListener("animationend", this.finishMotion);
    this.list.current?.removeEventListener("animationcancel", this.finishMotion);
  }

  private reveal = async () => {
    const { pending, busy, onReveal } = this.props;
    if (!pending?.length || busy || this.requested) return;
    this.requested = new Set(pending.map(item => item.id));
    this.setState({ working: true, message: "" });
    try {
      await onReveal();
    } catch {
      // The mutation owner reports its persistence error; the batch remains retryable.
    } finally {
      this.setState({ working: false }, () => { this.requested = null; });
    }
  };

  getSnapshotBeforeUpdate(prev: Props): Snapshot | null {
    const list = this.list.current;
    if (!list || this.props.pending === null) return null;
    const pending = new Set(this.props.pending.map(item => item.id));
    const removed = new Set(prev.pending?.filter(item => this.requested?.has(item.id) && !pending.has(item.id)).map(item => item.id));
    if (!removed.size && !!prev.pending?.length === !!pending.size) return null;
    const before = new Map(rowElements(list).map(row => [row, row.getBoundingClientRect()]));
    const bounds = list.getBoundingClientRect();
    const anchor = list.scrollTop > 0 ? [...before].find(([, box]) => box.bottom > bounds.top && box.top < bounds.bottom)?.[0] : undefined;
    return { removed, before, anchor, transferFocus: !!this.button.current && this.button.current === document.activeElement && !pending.size };
  }

  componentDidUpdate(_: Props, __: unknown, snapshot: Snapshot | null) {
    const list = this.list.current;
    if (!snapshot || !list) return;
    const { before, anchor, removed, transferFocus } = snapshot;
    if (anchor && list.contains(anchor)) list.scrollTop += anchor.getBoundingClientRect().top - before.get(anchor)!.top;
    if (transferFocus && document.activeElement === document.body) list.focus({ preventScroll: true });
    if (!removed.size) return;
    const rows = rowElements(list);
    const entering = rows.filter(row => !before.has(row) && removed.has(row.dataset.arrivalId!));
    if (!entering.length) return;
    this.setState({ message: `已展开 ${entering.length} 篇文章` });
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;

    // Lay out once, then open each run of inserted rows from its own timeline slot.
    // Stable rows slide out of the way only at the top; a scrolled reading anchor stays still.
    const entered = new Set(entering);
    const positions = rows.map(row => row.getBoundingClientRect());
    let runTop: number | undefined;
    let runIndex = 0;
    rows.forEach((row, index) => {
      const box = positions[index];
      if (entered.has(row)) {
        runTop ??= box.top;
        const drop = Math.min(160, box.top - runTop + Math.max(32, box.height * .72));
        row.style.setProperty("--rs-arrival-offset", `-${drop}px`);
        row.style.setProperty("--rs-arrival-delay", `${Math.min(3, runIndex++) * 24}ms`);
        row.dataset.arrivalMotion = "enter";
      } else {
        runTop = undefined;
        runIndex = 0;
        const prior = before.get(row);
        if (!prior || anchor || !box.height || Math.abs(prior.top - box.top) < 1) return;
        row.style.setProperty("--rs-arrival-offset", `${prior.top - box.top}px`);
        row.dataset.arrivalMotion = "move";
      }
    });
  }

  render() {
    const { pending, busy, children, listId } = this.props;
    return <>
      {!!pending?.length && <ArrivalButton pending={pending} busy={busy} working={this.state.working}
        buttonRef={this.button} onClick={this.reveal} listId={listId} />}
      <div className="rs-list-scroll rs-arrival-list" id={listId} ref={this.list} tabIndex={-1}
        role="group" aria-label="文章条目">{children}</div>
      <span className="rs-arrival-sr" role="status">{this.state.message}</span>
    </>;
  }
}

/** Wrap the existing keyed rows; put data-arrival-id={item.id} on each direct row. */
export function ArrivalList(props: Props) {
  return <ArrivalViewport {...props} listId={useId()} />;
}
