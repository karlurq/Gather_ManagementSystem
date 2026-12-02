import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Check, Download, QrCode, RefreshCw, Search } from "lucide-react";
import {
  api, downloadCsv, endOf, errText, relative, relativeAgo, ticketLabel, timeLabel, whenLabel,
  type AttendanceReport, type AttendanceRow, type EventItem,
} from "./api";
import { CountUp } from "./brand";
import { Empty, StatusTag } from "./ui";
import { Scanner, type ScanResult } from "./Scanner";
import type { Ctx } from "./pages";

const REFRESH_MS = 15000;
type Filter = "all" | "missing" | "present" | "late" | "waitlist";
const ENTRANCE = "event";

/** The event to show first: the one passed in, else one happening now, else the next one, else the latest past one. */
function pickEvent(events: EventItem[], wanted: number | null): number | null {
  const usable = events.filter((e) => e.status !== "Draft");
  if (wanted !== null && usable.some((e) => e.id === wanted)) return wanted;
  const now = Date.now();
  const live = usable.find((e) => e.status !== "Cancelled" && e.status !== "Completed" && new Date(e.starts_at).getTime() <= now && endOf(e) >= now);
  if (live) return live.id;
  const next = usable.filter((e) => e.status !== "Cancelled" && new Date(e.starts_at).getTime() > now)
    .sort((a, b) => +new Date(a.starts_at) - +new Date(b.starts_at))[0];
  if (next) return next.id;
  return [...usable].sort((a, b) => +new Date(b.starts_at) - +new Date(a.starts_at))[0]?.id ?? null;
}

function Stat({ label, value, note, tone }: { label: string; value: string | number; note?: string; tone?: "good" | "warn" | "bad" }) {
  return (
    <div className={`stat ${tone ?? ""}`}>
      <span>{label}</span>
      <CountUp value={value} />
      {note && <small>{note}</small>}
    </div>
  );
}

function Arrivals({ report }: { report: AttendanceReport }) {
  const { timeline } = report;
  if (!timeline.length) return <p className="sub">Arrival times appear here as people check in.</p>;
  const peak = Math.max(...timeline.map((t) => t.count), 1);
  const lateFrom = new Date(report.event.starts_at).getTime() + 15 * 60000;
  const first = timeline[0], last = timeline[timeline.length - 1];
  return (
    <div>
      <div className="arrivals" role="img"
        aria-label={`Arrivals over time: ${last.total} people checked in between ${timeLabel(first.at)} and ${timeLabel(last.at)}`}>
        {timeline.map((t) => (
          <i key={t.at} className={new Date(t.at).getTime() >= lateFrom ? "late" : ""} style={{ height: `${Math.max(4, (t.count / peak) * 100)}%` }}
            title={`${timeLabel(t.at)}: ${t.count} arrived, ${t.total} in total`} />
        ))}
      </div>
      <div className="arrivals-axis"><span>{timeLabel(first.at)}</span><span>Start {timeLabel(report.event.starts_at)}</span><span>{timeLabel(last.at)}</span></div>
      <p className="muted legend"><i className="key" /> On time <i className="key late" /> More than 15 minutes after the start</p>
    </div>
  );
}

export function Attendance({ ctx }: { ctx: Ctx }) {
  const [eventId, setEventId] = useState<number | null>(() => pickEvent(ctx.events, ctx.monitorId));
  const [report, setReport] = useState<AttendanceReport | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const [scope, setScope] = useState<string>(ENTRANCE); // "event" = the entrance, otherwise a session id
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [scanning, setScanning] = useState(false);
  const request = useRef(0); // ignore answers that arrive after the person switched event
  const { say, reload } = ctx;

  // Choose an event once events have loaded (and again if the chosen one disappears).
  useEffect(() => {
    if (eventId === null || !ctx.events.some((e) => e.id === eventId)) setEventId(pickEvent(ctx.events, ctx.monitorId));
  }, [ctx.events, ctx.monitorId, eventId]);

  const load = useCallback(async (quiet = false) => {
    if (eventId === null) { setReport(null); return; }
    const mine = ++request.current;
    if (!quiet) setLoading(true);
    try {
      const data = await api<AttendanceReport>(`/events/${eventId}/attendance`);
      if (mine === request.current) { setReport(data); setError(""); }
    } catch (err) {
      if (mine === request.current) setError(errText(err));
    } finally {
      if (mine === request.current) setLoading(false);
    }
  }, [eventId]);

  useEffect(() => { setReport(null); setScope(ENTRANCE); setFilter("all"); setQ(""); setCode(""); setScanning(false); load(); }, [load]);

  // While an event is live, keep the numbers fresh without anyone pressing refresh.
  const live = report?.phase === "live";
  useEffect(() => {
    if (!live) return;
    const tick = () => { if (!document.hidden) load(true); };
    const timer = setInterval(tick, REFRESH_MS);
    document.addEventListener("visibilitychange", tick);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", tick); };
  }, [live, load]);

  const session = report?.sessions.find((s) => String(s.id) === scope) ?? null;
  useEffect(() => { if (scope !== ENTRANCE && report && !session) setScope(ENTRANCE); }, [scope, session, report]);

  const here = (r: AttendanceRow) => (session ? r.session_ids.includes(session.id) : r.checked_in);
  const rows = useMemo(() => {
    if (!report) return [];
    const needle = q.trim().toLowerCase();
    return report.roster.filter((r) => {
      const ok = filter === "all" ? true
        : filter === "waitlist" ? r.status === "waitlisted"
        : r.status !== "confirmed" ? false
        : filter === "missing" ? !here(r)
        : filter === "present" ? here(r)
        : r.late;
      return ok && (!needle || `${r.full_name} ${r.email} ${r.ticket_code} ${ticketLabel(r.ticket_code)}`.toLowerCase().includes(needle));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [report, filter, q, session]);

  const act = async (fn: () => Promise<unknown>, ok?: string) => {
    setBusy(true);
    try { await fn(); if (ok) say(ok); await Promise.all([load(true), reload()]); }
    catch (err) { say(errText(err), "error"); await load(true); }
    finally { setBusy(false); }
  };
  const toggle = (r: AttendanceRow) => act(() => {
    if (!session) return api(`/attendees/${r.id}/attendance`, { method: "PATCH" });
    return r.session_ids.includes(session.id)
      ? api(`/sessions/${session.id}/check-in/${r.id}`, { method: "DELETE" })
      : api(`/sessions/${session.id}/check-in`, { method: "POST", body: JSON.stringify({ attendee_id: r.id }) });
  });
  const submitCode = () => act(async () => {
    const body = JSON.stringify({ code: code.trim() });
    const result = session
      ? await api<{ full_name: string }>(`/sessions/${session.id}/check-in`, { method: "POST", body })
      : await api<{ full_name: string }>(`/events/${eventId}/check-in`, { method: "POST", body });
    setCode("");
    say(`${result.full_name} is ${session ? `marked present for “${session.title}”` : "checked in"}.`);
  });

  /** One scanned QR code. Reports back to the scanner instead of toasting, so a queue can be scanned without noise. */
  const scanCode = async (scanned: string): Promise<ScanResult> => {
    try {
      const body = JSON.stringify({ code: scanned });
      const result = session
        ? await api<{ full_name: string }>(`/sessions/${session.id}/check-in`, { method: "POST", body })
        : await api<{ full_name: string }>(`/events/${eventId}/check-in`, { method: "POST", body });
      await Promise.all([load(true), reload()]);
      return { ok: true, text: `${result.full_name} ${session ? `is present at “${session.title}”` : "is checked in"}.` };
    } catch (err) { return { ok: false, text: errText(err) }; }
  };

  const exportCsv = () => {
    if (!report) return;
    const titles = new Map(report.sessions.map((s) => [s.id, s.title]));
    const label = { present: "Present", not_arrived: "Not arrived", no_show: "No-show", waitlisted: "Waitlist" } as const;
    downloadCsv(`${report.event.title}-attendance.csv`, [
      ["Name", "Email", "Phone", "Ticket", "Attendance", "Checked in at", "Late", "Sessions attended"],
      ...report.roster.map((r) => [r.full_name, r.email, r.phone, ticketLabel(r.ticket_code), label[r.state], r.checked_in_at ?? "",
        r.late ? "Yes" : "", r.session_ids.map((id) => titles.get(id) ?? "").filter(Boolean).join("; ")]),
    ]);
  };

  const choices = ctx.events.filter((e) => e.status !== "Draft");
  const event = ctx.events.find((e) => e.id === eventId) ?? null;

  if (ctx.loaded && !choices.length) {
    return (
      <>
        <header className="page-head"><div><h1>Attendance</h1><p className="sub">See who has arrived, who is missing and how each session is doing.</p></div></header>
        <Empty title="Nothing to monitor yet" action={<button className="btn primary" onClick={ctx.newEvent}>Create an event</button>}>
          Attendance appears here once you have an event that is not a draft.
        </Empty>
      </>
    );
  }

  const missingLabel = report?.phase === "ended" ? "No-shows" : "Not arrived";
  const missingCount = report ? (report.phase === "ended" ? report.no_shows : report.not_arrived) : 0;
  const phaseText = !report ? "" : report.phase === "live" ? "Live now" : report.phase === "ended" ? "Ended"
    : report.phase === "cancelled" ? "Cancelled" : event ? relative(event) : "Upcoming";
  const rowFilters: [Filter, string][] = [["all", "Everyone"], ["missing", report?.phase === "ended" ? "No-shows" : "Not here yet"],
    ["present", session ? "Present here" : "Checked in"], ...(session ? [] : [["late", "Late"] as [Filter, string]]), ["waitlist", "Waitlist"]];

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Attendance</h1>
          <p className="sub">See who has arrived, who is missing and how each session is doing.</p>
        </div>
        <div className="row-actions">
          <button className="btn" onClick={() => load()} disabled={loading || eventId === null}><RefreshCw size={15} /> Refresh</button>
          <button className="btn" onClick={exportCsv} disabled={!report || !report.roster.length}><Download size={16} /> Export CSV</button>
        </div>
      </header>

      <div className="toolbar">
        <select aria-label="Event" value={eventId ?? ""} onChange={(e) => setEventId(Number(e.target.value))}>
          {choices.map((e) => <option key={e.id} value={e.id}>{e.title}</option>)}
        </select>
        {event && <span className="att-when">{event.status !== "Cancelled" && <StatusTag event={event} />} {whenLabel(event)}</span>}
      </div>

      {error && <div className="banner flat" role="alert"><span>{error}</span><button className="btn small" onClick={() => load()}>Try again</button></div>}
      {!report && !error && <p className="sub">Loading attendance…</p>}

      {report && (
        <>
          {report.phase === "cancelled" && <p className="notice att-notice">This event is cancelled, so nobody can be checked in.</p>}
          <div className="stats">
            <Stat label="Expected" value={report.expected} note={report.waitlisted ? `+ ${report.waitlisted} on the waitlist` : "confirmed spots"} />
            <Stat label="Present" value={report.present} note={`${report.rate}% of expected`} tone="good" />
            <Stat label={missingLabel} value={missingCount} note={report.phase === "ended" ? "never checked in" : "still to arrive"}
              tone={report.phase === "ended" && missingCount ? "bad" : missingCount ? "warn" : undefined} />
            <Stat label="Late" value={report.late} note={report.present ? `${report.on_time} on time` : "arrived 15+ min after start"} tone={report.late ? "warn" : undefined} />
          </div>
          <div className="att-bar">
            <div className="fill big" role="img" aria-label={`${report.present} of ${report.expected} present`}><i style={{ width: `${report.rate}%` }} /></div>
            <span className="muted">
              {phaseText}
              {report.generated_at && <> · updated {relativeAgo(report.generated_at)}{live ? ", refreshes automatically" : ""}</>}
              {report.untimed > 0 && <> · {report.untimed} checked in before arrival times were recorded</>}
            </span>
          </div>

          <section aria-labelledby="arr">
            <h2 id="arr">Arrivals</h2>
            <Arrivals report={report} />
          </section>

          <section aria-labelledby="ses">
            <h2 id="ses">By session</h2>
            {!report.sessions.length ? (
              <p className="sub">This event has no agenda yet. Add sessions in the event&rsquo;s agenda to track attendance room by room.</p>
            ) : (
              <div className="table-wrap">
                <table className="report">
                  <thead><tr><th>Session</th><th>When</th><th>Present</th><th><span className="sr">Action</span></th></tr></thead>
                  <tbody>
                    {report.sessions.map((s) => (
                      <tr key={s.id} className={String(s.id) === scope ? "picked" : ""}>
                        <td><b>{s.title}</b><small>{[s.speaker, s.room].filter(Boolean).join(" · ") || "No speaker or room"}</small></td>
                        <td className="col-time">{timeLabel(s.starts_at)} to {timeLabel(s.ends_at)}<small>{s.state === "live" ? "Happening now" : s.state === "done" ? "Finished" : "Upcoming"}</small></td>
                        <td><div className="meter"><div className="fill"><i style={{ width: `${s.rate}%` }} /></div><span>{s.present}/{s.expected}, {s.rate}%</span></div></td>
                        <td className="end">
                          <button className={`btn small ${String(s.id) === scope ? "primary" : ""}`} onClick={() => setScope(String(s.id) === scope ? ENTRANCE : String(s.id))}>
                            {String(s.id) === scope ? "Done" : "Take attendance"}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section aria-labelledby="who">
            <div className="section-head">
              <h2 id="who">{session ? `Present at “${session.title}”` : "Roster"}</h2>
              {session && <button className="text-btn" onClick={() => setScope(ENTRANCE)}>Back to the entrance</button>}
            </div>
            {report.phase !== "cancelled" && (
              <div className="scan-bar">
                <button className={`btn ${scanning ? "" : "primary"}`} onClick={() => setScanning((on) => !on)}>
                  <QrCode size={16} /> {scanning ? "Stop scanning" : "Scan QR codes"}
                </button>
                <span className="muted">Uses this device&rsquo;s camera, or a USB or Bluetooth scanner in the box below.</span>
              </div>
            )}
            {scanning && report.phase !== "cancelled" && (
              <Scanner target={session ? `“${session.title}”` : "the entrance"} onScan={scanCode} onClose={() => setScanning(false)} />
            )}
            {report.phase !== "cancelled" && (
              <form className="code-form att-code" onSubmit={(e) => { e.preventDefault(); if (code.trim().length >= 4) submitCode(); }}>
                <input aria-label="Ticket code" placeholder={session ? "Type or scan a ticket code for this session" : "Type or scan a ticket code at the entrance"}
                  value={code} maxLength={20} onChange={(e) => setCode(e.target.value)} />
                <button className="btn" type="submit" disabled={busy || code.trim().length < 4}>{session ? "Mark present" : "Check in"}</button>
              </form>
            )}
            <div className="toolbar">
              <div className="seg" role="tablist" aria-label="Filter roster">
                {rowFilters.map(([k, label]) => <button key={k} role="tab" aria-selected={filter === k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{label}</button>)}
              </div>
              <label className="search"><Search size={16} /><input aria-label="Search the roster" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, email or ticket" /></label>
            </div>
            {rows.length ? (
              <ul className="people roster">
                {rows.map((r) => (
                  <li key={r.id}>
                    <span className="who">
                      <b>{r.full_name} {r.late && <span className="tag draft">Late</span>} {r.state === "no_show" && <span className="tag cancelled">No-show</span>}</b>
                      <small>
                        {r.email} · Ticket {ticketLabel(r.ticket_code)}
                        {r.checked_in_at ? ` · arrived ${timeLabel(r.checked_in_at)}` : ""}
                        {report.sessions.length > 0 && r.status === "confirmed" ? ` · ${r.session_ids.length}/${report.sessions.length} sessions` : ""}
                      </small>
                    </span>
                    {r.status === "waitlisted" ? <span className="tag draft">Waitlist</span> : (
                      <button className={`check ${here(r) ? "on" : ""}`} aria-pressed={here(r)} disabled={busy || report.phase === "cancelled"} onClick={() => toggle(r)}>
                        {here(r) ? <><Check size={14} /> {session ? "Present" : "Checked in"}</> : session ? "Mark present" : "Check in"}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <Empty title={report.roster.length ? "No one matches" : "No registrations yet"}>
                {report.roster.length ? "Try another search or filter." : "Register people for this event, then check them in here."}
              </Empty>
            )}
          </section>
        </>
      )}
    </>
  );
}
