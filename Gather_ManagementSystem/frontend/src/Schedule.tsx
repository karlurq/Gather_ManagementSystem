import { useCallback, useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Pencil, Plus, Trash2 } from "lucide-react";
import { api, dateLabel, errText, fromInput, timeLabel, toInput, type EventItem, type Session } from "./api";
import type { Ctx } from "./pages";
import { Confirm, Empty, EventRow, Modal, type ConfirmState } from "./ui";

/** The programme of one event, grouped by day. Used read-only by attendees. */
export function SessionList({ sessions, actions }: { sessions: Session[]; actions?: (s: Session) => React.ReactNode }) {
  const ordered = [...sessions].sort((a, b) => a.starts_at.localeCompare(b.starts_at));
  const multiDay = new Set(ordered.map((s) => dateLabel(s.starts_at))).size > 1;
  return (
    <ul className="agenda">
      {ordered.map((s) => (
        <li key={s.id}>
          <span className="agenda-time">
            {multiDay && <small>{dateLabel(s.starts_at)}</small>}
            {timeLabel(s.starts_at)} to {timeLabel(s.ends_at)}
          </span>
          <span className="who"><b>{s.title}</b><small>{[s.speaker, s.room].filter(Boolean).join(" · ")}</small></span>
          {actions?.(s)}
        </li>
      ))}
    </ul>
  );
}

export function Agenda({ event, onError }: { event: EventItem; onError: (message: string) => void }) {
  const [sessions, setSessions] = useState<Session[] | null>(null);
  const [editing, setEditing] = useState<{ session: Session | null } | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const load = useCallback(async () => {
    try { setSessions(await api<Session[]>(`/events/${event.id}/sessions`)); }
    catch (err) { onError(errText(err)); }
  }, [event.id]); // eslint-disable-line react-hooks/exhaustive-deps
  // Reload when the event moves, because its sessions move with it.
  useEffect(() => { load(); }, [load, event.starts_at, event.ends_at]);

  const remove = (s: Session) => setConfirm({
    title: "Remove this session?", confirm: "Remove", danger: true, body: `“${s.title}” will be removed from the agenda.`,
    run: async () => {
      try { await api(`/sessions/${s.id}`, { method: "DELETE" }); await load(); }
      catch (err) { onError(errText(err)); }
    },
  });

  return (
    <div>
      <div className="section-head">
        <h3>Agenda</h3>
        <button className="text-btn" onClick={() => setEditing({ session: null })}><Plus size={14} /> Add session</button>
      </div>
      {sessions && !sessions.length && <p className="sub">No sessions yet. Add talks, breaks or workshops to build the schedule.</p>}
      {!!sessions?.length && (
        <SessionList sessions={sessions} actions={(s) => (
          <>
            <button className="icon-btn" onClick={() => setEditing({ session: s })} aria-label={`Edit ${s.title}`}><Pencil size={15} /></button>
            <button className="icon-btn" onClick={() => remove(s)} aria-label={`Remove ${s.title}`}><Trash2 size={15} /></button>
          </>
        )} />
      )}
      {editing && (
        <SessionModal event={event} session={editing.session} last={sessions?.[sessions.length - 1]}
          onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }} />
      )}
      {confirm && <Confirm state={confirm} onClose={() => setConfirm(null)} />}
    </div>
  );
}

function SessionModal({ event, session, last, onClose, onSaved }: {
  event: EventItem; session: Session | null; last?: Session; onClose: () => void; onSaved: () => void;
}) {
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  // A new session starts where the previous one ended.
  const start = session?.starts_at ?? last?.ends_at ?? event.starts_at;
  const hourLater = new Date(new Date(start).getTime() + 3600 * 1000);
  const end = session?.ends_at ?? (event.ends_at && new Date(event.ends_at) < hourLater ? event.ends_at : hourLater.toISOString());
  const submit = async (form: HTMLFormElement) => {
    const fd = new FormData(form);
    setError(""); setSaving(true);
    try {
      await api(session ? `/sessions/${session.id}` : `/events/${event.id}/sessions`, {
        method: session ? "PUT" : "POST",
        body: JSON.stringify({
          title: String(fd.get("title")), speaker: String(fd.get("speaker")), room: String(fd.get("room")),
          starts_at: fromInput(String(fd.get("starts_at"))), ends_at: fromInput(String(fd.get("ends_at"))),
        }),
      });
      onSaved();
    } catch (err) { setError(errText(err, "Couldn't save the session.")); }
    finally { setSaving(false); }
  };
  return (
    <Modal title={session ? "Edit session" : "Add session"} onClose={onClose} wide>
      <form onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }}>
        <div className="form-grid">
          <label className="span2">Session title<input name="title" required minLength={2} maxLength={180} defaultValue={session?.title} placeholder="Opening keynote" /></label>
          <label>Starts<input type="datetime-local" name="starts_at" required defaultValue={toInput(start)} /></label>
          <label>Ends<input type="datetime-local" name="ends_at" required defaultValue={toInput(end)} /></label>
          <label><span>Speaker <span className="hint">optional</span></span><input name="speaker" maxLength={160} defaultValue={session?.speaker} /></label>
          <label><span>Room <span className="hint">optional</span></span><input name="room" maxLength={120} defaultValue={session?.room} /></label>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save session"}</button>
        </div>
      </form>
    </Modal>
  );
}

/* ---------------- month calendar ---------------- */
const dayKey = (d: Date) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;

export function Schedule({ ctx }: { ctx: Ctx }) {
  const today = new Date();
  const [month, setMonth] = useState(new Date(today.getFullYear(), today.getMonth(), 1));
  const [picked, setPicked] = useState<Date>(today);
  // Every day an event covers (capped, in case of a very long one).
  const byDay = new Map<string, EventItem[]>();
  for (const e of ctx.events) {
    const first = new Date(new Date(e.starts_at).toDateString());
    const last = new Date(e.ends_at ?? e.starts_at);
    const d = new Date(first);
    for (let i = 0; i < 62 && (i === 0 || d < last); i++, d.setDate(d.getDate() + 1))
      byDay.set(dayKey(d), [...(byDay.get(dayKey(d)) ?? []), e]);
  }
  const offset = month.getDay();
  const length = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  const cells = Array.from({ length: Math.ceil((offset + length) / 7) * 7 }, (_, i) =>
    i >= offset && i < offset + length ? new Date(month.getFullYear(), month.getMonth(), i - offset + 1) : null);
  const move = (by: number) => {
    const next = new Date(month.getFullYear(), month.getMonth() + by, 1);
    setMonth(next); setPicked(next);
  };
  const dayEvents = byDay.get(dayKey(picked)) ?? [];
  return (
    <>
      <header className="page-head">
        <div><h1>Schedule</h1><p className="sub">See when everything happens. Select a day for details.</p></div>
        <button className="btn primary" onClick={ctx.newEvent}><Plus size={16} /> New event</button>
      </header>
      <div className="cal-head">
        <h2>{month.toLocaleDateString(undefined, { month: "long", year: "numeric" })}</h2>
        <div className="row-actions">
          <button className="btn small" onClick={() => move(-1)} aria-label="Previous month"><ChevronLeft size={16} /></button>
          <button className="btn small" onClick={() => { setMonth(new Date(today.getFullYear(), today.getMonth(), 1)); setPicked(today); }}>Today</button>
          <button className="btn small" onClick={() => move(1)} aria-label="Next month"><ChevronRight size={16} /></button>
        </div>
      </div>
      <div className="calendar">
        {["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((d) => <span key={d} className="cal-dow">{d}</span>)}
        {cells.map((d, i) => {
          if (!d) return <span key={i} className="cal-blank" />;
          const list = byDay.get(dayKey(d)) ?? [];
          return (
            <button key={i} onClick={() => setPicked(d)} aria-pressed={dayKey(d) === dayKey(picked)}
              aria-label={`${d.toDateString()}, ${list.length} event${list.length === 1 ? "" : "s"}`}
              className={`cal-day ${dayKey(d) === dayKey(today) ? "today" : ""} ${dayKey(d) === dayKey(picked) ? "on" : ""}`}>
              <b>{d.getDate()}</b>
              {list.slice(0, 2).map((e) => <span key={e.id} className={`cal-event ${e.status === "Cancelled" ? "off" : ""}`}>{e.title}</span>)}
              {list.length > 2 && <small>+{list.length - 2} more</small>}
              {list.length > 0 && <i className="cal-dot" />}
            </button>
          );
        })}
      </div>
      <h3 className="cal-picked">{picked.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })}</h3>
      <div className="rows">
        {dayEvents.map((e) => <EventRow key={e.id} event={e} onOpen={() => ctx.openEvent(e.id)} />)}
        {!dayEvents.length && <Empty title="Nothing scheduled this day" />}
      </div>
    </>
  );
}
