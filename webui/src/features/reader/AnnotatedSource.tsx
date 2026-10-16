import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Check, Copy, Highlighter, StickyNote, X } from "lucide-react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import type {
  AnnotationInput,
  AnnotationList,
  ReaderEntry,
  WorkbenchClient,
} from "../../api/workbench";

type Pending = Pick<
  AnnotationInput,
  "blockId" | "startOffset" | "endOffset" | "quoteText"
> & { x: number; y: number };
type Rect = {
  id: string;
  left: number;
  top: number;
  width: number;
  height: number;
};

function offsetInBlock(block: Element, node: Node, offset: number) {
  const prefix = document.createRange();
  prefix.selectNodeContents(block);
  prefix.setEnd(node, offset);
  return prefix.toString().length;
}

function rangeFor(block: Element, start: number, end: number): Range | null {
  const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  let seen = 0;
  let started = false;
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const length = node.textContent?.length || 0;
    if (!started && start >= seen && start <= seen + length) {
      range.setStart(node, start - seen);
      started = true;
    }
    if (started && end <= seen + length) {
      range.setEnd(node, end - seen);
      return range;
    }
    seen += length;
  }
  return null;
}

function annotatable(tag: "p" | "h2" | "h3") {
  return ({ node, children, ...props }: any) => {
    const id = node?.position?.start?.line;
    const TagName = tag;
    return (
      <TagName {...props} data-annotation-block={id ? `line:${id}` : undefined}>
        {children}
      </TagName>
    );
  };
}

// Stable component identities keep the browser selection attached during toolbar updates.
const sourceComponents: Components = {
  p: annotatable("p"),
  h2: annotatable("h2"),
  h3: annotatable("h3"),
  a: (props) => <a {...props} target="_blank" rel="noreferrer" />,
  img: ({ alt, src }) => (
    <span className="image-reference">
      {alt || "Source illustration"}
      {src?.startsWith("http") && (
        <>
          {" "}
          ·{" "}
          <a href={src} target="_blank" rel="noreferrer">
            View image
          </a>
        </>
      )}
    </span>
  ),
};

export function AnnotatedSource({
  entry,
  client,
  onError,
  onOpenEvent,
}: {
  entry: ReaderEntry;
  client: WorkbenchClient;
  onError: (reason: unknown) => void;
  onOpenEvent?: (id: string) => void;
}) {
  const openEvent = useRef(onOpenEvent);
  openEvent.current = onOpenEvent;
  const components = useMemo<Components>(() => ({
    ...sourceComponents,
    a: ({ href, children, ...props }) => {
      const event = /^\?event=([A-Za-z0-9_-]{1,128})$/.exec(href || "")?.[1];
      return event ? <a {...props} href={href} onClick={(e) => {
        if (openEvent.current && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
          e.preventDefault();
          openEvent.current(event);
        }
      }}>{children}</a> : <a {...props} href={href} target="_blank" rel="noreferrer">{children}</a>;
    },
  }), []);
  const surface = useRef<HTMLDivElement>(null);
  const [list, setList] = useState<AnnotationList>({
    active: [],
    stale: [],
    staleCount: 0,
  });
  const [pending, setPending] = useState<Pending | null>(null);
  const [noteOpen, setNoteOpen] = useState(false);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [selectionMessage, setSelectionMessage] = useState("");
  const [rects, setRects] = useState<Rect[]>([]);
  const key = `${entry.id}:${entry.versionId}:${entry.bodyHash}`;
  const activeKey = useRef(key);

  const reload = useCallback(() => {
    const expected = key;
    client
      .annotations(entry.id)
      .then((result) => {
        if (activeKey.current === expected) setList(result);
      })
      .catch((reason) => {
        if (activeKey.current === expected) onError(reason);
      });
  }, [client, entry.id, key, onError]);
  useLayoutEffect(() => {
    activeKey.current = key;
    setList({ active: [], stale: [], staleCount: 0 });
    setPending(null);
    setNoteOpen(false);
    setSelectionMessage("");
    reload();
  }, [key, reload]);

  const redraw = useCallback(() => {
    const root = surface.current;
    if (!root) return;
    const base = root.getBoundingClientRect();
    const next: Rect[] = [];
    for (const annotation of list.active) {
      const block = [...root.querySelectorAll("[data-annotation-block]")].find(
        (element) =>
          element.getAttribute("data-annotation-block") === annotation.blockId,
      );
      if (!block) continue;
      const range = rangeFor(
        block,
        annotation.startOffset,
        annotation.endOffset,
      );
      if (!range || range.toString() !== annotation.quoteText) continue;
      for (const rect of range.getClientRects?.() || []) {
        next.push({
          id: annotation.id,
          left: rect.left - base.left,
          top: rect.top - base.top,
          width: rect.width,
          height: rect.height,
        });
      }
    }
    setRects(next);
  }, [list.active]);
  useLayoutEffect(() => {
    redraw();
    const scroller = surface.current?.closest(".reader-scroll");
    window.addEventListener("resize", redraw);
    scroller?.addEventListener("scroll", redraw);
    return () => {
      window.removeEventListener("resize", redraw);
      scroller?.removeEventListener("scroll", redraw);
    };
  }, [redraw, entry.body]);

  function capture() {
    if (!entry.bodyHash) return;
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed || !selection.rangeCount) return;
    const range = selection.getRangeAt(0);
    const root = surface.current;
    if (!root?.contains(range.commonAncestorContainer)) return;
    const start = (
      range.startContainer.nodeType === Node.ELEMENT_NODE
        ? (range.startContainer as Element)
        : range.startContainer.parentElement
    )?.closest("[data-annotation-block]");
    const end = (
      range.endContainer.nodeType === Node.ELEMENT_NODE
        ? (range.endContainer as Element)
        : range.endContainer.parentElement
    )?.closest("[data-annotation-block]");
    if (!start || start !== end) {
      setPending(null);
      setSelectionMessage(
        "Select text within a single paragraph or heading. Cross-block selections are not supported.",
      );
      return;
    }
    const blockId = start.getAttribute("data-annotation-block");
    if (!blockId) return;
    const startOffset = offsetInBlock(
      start,
      range.startContainer,
      range.startOffset,
    );
    const endOffset = offsetInBlock(start, range.endContainer, range.endOffset);
    const quoteText = range.toString();
    if (
      !quoteText.trim() ||
      endOffset <= startOffset ||
      quoteText.length > 5000
    )
      return;
    setSelectionMessage("");
    const selectionRect =
      range.getBoundingClientRect?.() || start.getBoundingClientRect();
    const rootRect = root.getBoundingClientRect();
    setPending({
      blockId,
      startOffset,
      endOffset,
      quoteText,
      x: Math.max(0, selectionRect.left - rootRect.left),
      y: Math.max(0, selectionRect.bottom - rootRect.top + 7),
    });
    setNoteOpen(false);
  }

  async function save(value: string | null) {
    if (!pending || !entry.bodyHash) return;
    setSaving(true);
    try {
      await client.createAnnotation(entry.id, {
        versionId: entry.versionId,
        bodyHash: entry.bodyHash,
        blockId: pending.blockId,
        startOffset: pending.startOffset,
        endOffset: pending.endOffset,
        quoteText: pending.quoteText,
        note: value,
      });
      window.getSelection()?.removeAllRanges();
      setPending(null);
      setNoteOpen(false);
      setNote("");
      reload();
    } catch (reason) {
      onError(reason);
    } finally {
      setSaving(false);
    }
  }
  async function copy() {
    if (!pending) return;
    try {
      await navigator.clipboard.writeText(pending.quoteText);
      setPending(null);
    } catch (reason) {
      onError(reason);
    }
  }

  return (
    <div
      className="annotation-surface"
      ref={surface}
      onMouseUp={capture}
      onKeyUp={capture}
    >
      <div className="annotation-status" aria-live="polite">
        {selectionMessage && <span>{selectionMessage}</span>}
        {list.active.length > 0 && (
          <span>{list.active.length} saved highlights</span>
        )}
        {list.staleCount > 0 && (
          <span>
            {list.staleCount} annotations on older versions need review
          </span>
        )}
      </div>
      <div className="annotation-highlight-layer" aria-hidden="true">
        {rects.map((rect, index) => (
          <span
            key={`${rect.id}:${index}`}
            className="annotation-highlight"
            style={{
              left: rect.left,
              top: rect.top,
              width: rect.width,
              height: rect.height,
            }}
          />
        ))}
      </div>
      <div className="prose">
        <Markdown remarkPlugins={[remarkGfm]} components={components}>
          {entry.body}
        </Markdown>
      </div>
      {pending && (
        <div
          className="annotation-toolbar"
          role="toolbar"
          aria-label="Text annotations"
          style={{ left: pending.x, top: pending.y }}
        >
          {!noteOpen ? (
            <>
              <button
                disabled={saving}
                aria-label="Highlight selection"
                title="Highlight selection"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => void save(null)}
              >
                <Highlighter size={15} /> Highlight
              </button>
              <button
                disabled={saving}
                aria-label="Add note to selection"
                title="Add note"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => setNoteOpen(true)}
              >
                <StickyNote size={15} /> Note
              </button>
              <button
                aria-label="Copy selection"
                title="Copy"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => void copy()}
              >
                <Copy size={15} />
              </button>
            </>
          ) : (
            <div className="annotation-note-form">
              <textarea
                aria-label="Note text"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                maxLength={4000}
                placeholder="Write your thoughts"
                autoFocus
              />
              <div>
                <button disabled={saving} onClick={() => void save(note)}>
                  <Check size={14} /> Save
                </button>
                <button
                  aria-label="Cancel note"
                  onClick={() => setNoteOpen(false)}
                >
                  <X size={14} />
                </button>
              </div>
            </div>
          )}
        </div>
      )}
      {list.active.some((annotation) => annotation.note) && (
        <section className="saved-notes" aria-label="My notes">
          <h3>My notes</h3>
          {list.active
            .filter((annotation) => annotation.note)
            .map((annotation) => (
              <blockquote key={annotation.id}>
                <small>{annotation.quoteText}</small>
                <p>{annotation.note}</p>
                <button
                  onClick={() =>
                    client
                      .deleteAnnotation(annotation.id)
                      .then(reload)
                      .catch(onError)
                  }
                >
                  Delete note and highlight
                </button>
              </blockquote>
            ))}
        </section>
      )}
    </div>
  );
}
