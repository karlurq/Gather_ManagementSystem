import { useCallback, useEffect, useRef, useState } from "react";
import { Check, Send } from "lucide-react";
import { api, errText, shortDate, timeLabel, whenLabel } from "./api";
import { Empty, Modal } from "./ui";
import { shift } from "./Team";
import { ASSIGNMENT_TAG, lines, TASK_STATUS, type MyDuties, type TaskStatus } from "./teamApi";

type Ask = { title: string; label: string; required: boolean; confirm: string; run: (text: string) => Promise<void> } | null;

/** What the signed-in person has been asked to do. `refreshKey` changes when a notification arrives. */
export function Duties({ refreshKey, title = "My duties" }: { refreshKey: number; title?: string }) {
  const [data, setData] = useState<MyDuties | null>(null);
  const [error, setError] = useState("");
  const [ask, setAsk] = useState<Ask>(null);
  const [code, setCode] = useState("");
  const [joined, setJoined] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef(0);

  const load = useCallback(async () => {
    const mine = ++request.current;
    try {
      const next = await api<MyDuties>("/my/duties");
      if (mine === request.current) { setData(next); setError(""); }
    } catch (err) { if (mine === request.current) setError(errText(err)); }
  }, []);
  useEffect(() => { load(); }, [load, refreshKey]);

  const change = async (path: string, body: unknown) => {
    try { const next = await api<MyDuties>(path, { method: "PUT", body: JSON.stringify(body) }); request.current++; setData(next); setError(""); }
    catch (err) { await load(); setError(errText(err)); }
  };
  /** Submit to the organization: they get a notification and an email with a snapshot of this person's progress. */
  const submit = async (eventId: number, organizer: string, note: string) => {
    try {
      const next = await api<MyDuties>(`/my/duties/${eventId}/submit`, { method: "POST", body: JSON.stringify({ note }) });
      request.current++; setData(next); setError(""); setJoined(`Submitted. ${organizer} has been notified.`);
    } catch (err) { await load(); setError(errText(err)); }
  };
  const join = async () => {
    setBusy(true); setError(""); setJoined("");
    try {
      const r = await api<{ message: string }>("/my/duties/join", { method: "POST", body: JSON.stringify({ code: code.trim() }) });
      setCode(""); setJoined(r.message); await load();
    } catch (err) { setError(errText(err)); }
    finally { setBusy(false); }
  };

  const current = data?.events.filter((e) => e.open || e.tasks.some((t) => t.status !== "done" && e.event.status !== "Cancelled")) ?? [];
  const past = data?.events.filter((e) => !current.includes(e)) ?? [];
  const waiting = current.flatMap((e) => (e.open ? e.duties : [])).filter((d) => d.status === "pending").length;

  const card = (entry: MyDuties["events"][number]) => (
    <article key={entry.event.id} className="duty-event" aria-label={entry.event.title}>
      <header>
        <h2>{entry.event.title} {entry.event.status === "Cancelled" && <span className="tag cancelled">Cancelled</span>}</h2>
        <p className="sub">{whenLabel(entry.event)}{entry.event.venue ? ` at ${entry.event.venue}` : ""}{entry.event.venue_address ? ` (${entry.event.venue_address})` : ""} · organized by {entry.event.organizer}</p>
      </header>
      {entry.duties.map((d) => (
        <div key={d.assignment_id} className={`duty-card ${d.status}`}>
          <div className="tm-role-head">
            <h3>{d.role}{d.duty === "backup" ? " (backup)" : ""}</h3>
            <span className={`tag ${ASSIGNMENT_TAG[d.status][1]}`}>{ASSIGNMENT_TAG[d.status][0]}</span>
          </div>
          <p className="tm-meta">Your shift: {shift(d)}{d.location && ` · Post: ${d.location}`}</p>
          <p className="tm-meta">Reports to: {d.reports_to ?? "the organizer"}
            {d.reports_to_contacts.length > 0 && ` (${d.reports_to_contacts.map((c) => [c.name, c.phone].filter(Boolean).join(" ")).join(", ")})`}</p>
          {d.responsibilities && <ul className="tm-duties">{lines(d.responsibilities).map((l, i) => <li key={i}>{l}</li>)}</ul>}
          {entry.open && (
            <div className="row-actions">
              {d.status !== "confirmed" && <button className="btn small primary" onClick={() => change(`/my/assignments/${d.assignment_id}`, { status: "confirmed" })}><Check size={14} /> {d.status === "declined" ? "I can do it after all" : "Confirm"}</button>}
              {d.status !== "declined" && <button className="btn small" onClick={() => setAsk({
                title: `Decline ${d.role}?`, label: "Reason (the organizer sees this)", required: false, confirm: "Decline duty",
                run: (reason) => change(`/my/assignments/${d.assignment_id}`, { status: "declined", reason }),
              })}>{d.status === "confirmed" ? "I can no longer make it" : "Decline"}</button>}
            </div>
          )}
        </div>
      ))}
      {entry.tasks.length > 0 && (
        <>
          <h3 className="duty-sub">My tasks</h3>
          <ul className="tm-tasks">
            {entry.tasks.map((t) => (
              <li key={t.id} className={t.status === "done" ? "done" : ""}>
                <div className="tm-task-text">
                  <b>{t.title} {t.overdue && <span className="tag cancelled">Overdue</span>}</b>
                  <small>{t.member ? "Yours" : `Shared by ${t.role}`}{t.due_at && ` · due ${shortDate(t.due_at)}, ${timeLabel(t.due_at)}`}</small>
                  {t.details && <small>{t.details}</small>}
                  {t.status_note && <small className={t.status === "blocked" ? "bad-text" : ""}>{t.status_note}</small>}
                </div>
                <select className={`tm-status ${t.status}`} aria-label={`Status of ${t.title}`} value={t.status} disabled={entry.event.status === "Cancelled"}
                  onChange={(e) => {
                    const status = e.target.value as TaskStatus;
                    if (status === "blocked") setAsk({ title: "What is blocking it?", label: "Tell the organizer", required: true, confirm: "Mark blocked",
                      run: (note) => change(`/my/tasks/${t.id}`, { status, note }) });
                    else change(`/my/tasks/${t.id}`, { status });
                  }}>
                  {TASK_STATUS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                </select>
              </li>
            ))}
          </ul>
        </>
      )}
      {entry.event.status !== "Cancelled" && (
        <section className="submit-panel" aria-label="Submit to the organization">
          <div>
            <h3 className="duty-sub">Submit to {entry.event.organizer}</h3>
            <p className="tm-meta">
              {entry.submission
                ? `Last submitted ${shortDate(entry.submission.submitted_at)}, ${timeLabel(entry.submission.submitted_at)}: ${entry.submission.roles_confirmed} role${entry.submission.roles_confirmed === 1 ? "" : "s"} confirmed, ${entry.submission.tasks_done} of ${entry.submission.tasks_total} tasks finished.`
                : "Tell the organization your part is ready. They get a notification and an email."}
            </p>
            {!entry.can_submit && entry.submit_hint && <p className="tm-meta warn-text">{entry.submit_hint}</p>}
          </div>
          <button className="btn primary" disabled={!entry.can_submit} onClick={() => setAsk({
            title: `Submit to ${entry.event.organizer}`, label: "Note for the organizer (optional)", required: false,
            confirm: entry.submission ? "Submit again" : "Submit",
            run: (note) => submit(entry.event.id, entry.event.organizer, note),
          })}><Send size={15} /> {entry.submission ? "Submit again" : "Submit"}</button>
        </section>
      )}
      {entry.team.length > 0 && (
        <details><summary>Who else is on this event ({entry.team.length})</summary>
          <ul className="tm-contacts">{entry.team.map((p, i) => <li key={i}><b>{p.role}</b> {p.name}{p.duty === "backup" ? " (backup)" : ""}{p.phone && ` · ${p.phone}`}{p.status === "pending" ? " · not yet confirmed" : ""}</li>)}</ul>
        </details>
      )}
      {entry.agenda.length > 0 && (
        <details><summary>Agenda</summary>
          <ul className="tm-contacts">{entry.agenda.map((s, i) => <li key={i}><b>{timeLabel(s.starts_at)} to {timeLabel(s.ends_at)}</b> {s.title}{[s.speaker, s.room].filter(Boolean).length ? ` · ${[s.speaker, s.room].filter(Boolean).join(", ")}` : ""}</li>)}</ul>
        </details>
      )}
    </article>
  );

  return (
    <>
      <header className="page-head"><div><h1>{title}</h1>
        <p className="sub">{data === null ? "Loading…" : waiting ? `${waiting} waiting for your reply` : data.teams.length ? `On ${data.teams.map((t) => `${t.organizer}'s team`).join(", ")}` : "Roles and tasks organizers give you appear here."}</p></div></header>
      {error && <div className="banner flat" role="alert"><span>{error}</span><button className="btn small" onClick={load}>Reload</button></div>}
      {joined && <p className="notice att-notice" role="status">{joined}</p>}
      {data && !current.length && <Empty title={data.teams.length ? "Nothing assigned right now" : "Join a team"}>
        {data.teams.length ? "You'll be notified when you're given a role or task." : "Ask your organizer for your invite code and enter it below."}</Empty>}
      {current.map(card)}
      {past.length > 0 && <details className="duty-past"><summary>Past and cancelled ({past.length})</summary>{past.map(card)}</details>}
      {data && (
        <form className="join-form" onSubmit={(e) => { e.preventDefault(); join(); }}>
          <label htmlFor="invite">Have an invite code?</label>
          <div className="code-form">
            <input id="invite" value={code} maxLength={24} placeholder="10-character code" onChange={(e) => setCode(e.target.value)} />
            <button className="btn" type="submit" disabled={busy || code.trim().length < 6}>{busy ? "Joining…" : "Join team"}</button>
          </div>
        </form>
      )}
      {ask && <AskModal ask={ask} onClose={() => setAsk(null)} />}
    </>
  );
}

function AskModal({ ask, onClose }: { ask: NonNullable<Ask>; onClose: () => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Modal title={ask.title} onClose={onClose}>
      <form onSubmit={async (e) => { e.preventDefault(); setBusy(true); await ask.run(text.trim()); onClose(); }}>
        <div className="form-grid one"><label>{ask.label}<input value={text} maxLength={300} required={ask.required} onChange={(e) => setText(e.target.value)} /></label></div>
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={busy || (ask.required && !text.trim())}>{ask.confirm}</button>
        </div>
      </form>
    </Modal>
  );
}
