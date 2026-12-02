import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { EmptyArt } from "./brand";
import { dayParts, hiddenReason, relative, timeLabel, timing, type EventItem } from "./api";

export function Fill({ value, max, label }: { value: number; max: number; label?: string }) {
  const pct = max ? Math.min(100, Math.round((value / max) * 100)) : 0;
  const tone = pct >= 100 ? "full" : pct >= 90 ? "near" : "";
  return (
    <div className="fill" role="img" aria-label={label ?? `${value} of ${max}`}>
      <i className={tone} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function StatusTag({ event }: { event: EventItem }) {
  const t = timing(event);
  const text = event.status === "Cancelled" || event.status === "Completed" ? event.status
    : t === "live" ? "Live" : t === "ended" ? "Ended" : event.status === "Draft" ? "Draft" : "Open";
  const tone = text === "Live" ? "live" : text === "Draft" ? "draft" : text === "Cancelled" ? "cancelled" : text === "Open" ? "open" : "done";
  return <span className={`tag ${tone}`}>{text}</span>;
}

export function EventRow({ event, onOpen }: { event: EventItem; onOpen: () => void }) {
  const d = dayParts(event.starts_at);
  const t = timing(event);
  return (
    <button className="event-row" onClick={onOpen} aria-label={`Open ${event.title}`}>
      <span className="date-block"><small>{d.weekday}</small><b>{d.day}</b><small>{d.month}</small></span>
      <span className="event-main">
        <span className="event-title">{event.title} <StatusTag event={event} /></span>
        <span className="event-sub">
          {t === "ended" ? "Ended" : relative(event)}, {timeLabel(event.starts_at)}
          {event.venue ? <> at {event.venue}</> : <span className="warn-text"> No venue yet</span>}
        </span>
        {hiddenReason(event) && t !== "ended" && event.status !== "Cancelled" && event.status !== "Completed"
          && <span className="warn-text">Not visible to attendees: {hiddenReason(event)}.</span>}
      </span>
      <span className="event-fill">
        <span><b>{event.registered}</b> of {event.capacity}</span>
        <Fill value={event.registered} max={event.capacity} label={`${event.registered} of ${event.capacity} spots filled`} />
      </span>
    </button>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <EmptyArt />
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

export function Modal({ title, onClose, children, wide, className, portal }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean; className?: string; portal?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose; // keeps focus where the person is typing when the parent re-renders
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const first = ref.current?.querySelector<HTMLElement>("input, select, textarea, button.primary");
    first?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") close.current(); };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); prev?.focus?.(); };
  }, []);
  const node = (
    <div className="backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className={`modal ${wide ? "wide" : ""} ${className ?? ""}`} role="dialog" aria-modal="true" aria-label={title} ref={ref}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>
        {children}
      </div>
    </div>
  );
  // portal: render into <body> so the animated page wrapper can't trap the fixed overlay (used by the Venues forms)
  return portal ? createPortal(node, document.body) : node;
}

export type ConfirmState = { title: string; body: string; confirm: string; danger?: boolean; run: () => void | Promise<void> } | null;
export function Confirm({ state, onClose }: { state: NonNullable<ConfirmState>; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const started = useRef(false); // a double click must not delete twice
  const confirm = async () => {
    if (started.current) return;
    started.current = true; setBusy(true);
    try { await state.run(); } finally { onClose(); }
  };
  return (
    <Modal title={state.title} onClose={onClose}>
      <p className="confirm-body">{state.body}</p>
      <div className="modal-actions">
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className={`btn primary ${state.danger ? "danger" : ""}`} disabled={busy} onClick={confirm}>{state.confirm}</button>
      </div>
    </Modal>
  );
}

/** Minimal, safe markdown for assistant replies: paragraphs, lists, **bold**, `code`. No HTML injection. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean).map((part, i) =>
    part.startsWith("**") ? <strong key={i}>{part.slice(2, -2)}</strong>
      : part.startsWith("`") ? <code key={i}>{part.slice(1, -1)}</code> : <span key={i}>{part}</span>);
}
export function Markdown({ text }: { text: string }) {
  const blocks = text.replace(/\r/g, "").split(/\n{2,}/);
  return (
    <div className="md">
      {blocks.map((block, i) => {
        const lines = block.split("\n").filter((l) => l.trim());
        if (!lines.length) return null;
        if (lines.every((l) => /^\s*[-*•]\s+/.test(l)))
          return <ul key={i}>{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*[-*•]\s+/, ""))}</li>)}</ul>;
        if (lines.every((l) => /^\s*\d+[.)]\s+/.test(l)))
          return <ol key={i}>{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*\d+[.)]\s+/, ""))}</li>)}</ol>;
        return <p key={i}>{lines.map((l, j) => <span key={j}>{j > 0 && <br />}{inline(l.replace(/^#{1,4}\s+/, ""))}</span>)}</p>;
      })}
    </div>
  );
}
