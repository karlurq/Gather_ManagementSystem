import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ChevronDown, ChevronUp, Download, Minus, Printer, RefreshCw } from "lucide-react";
import {
  api, downloadCsv, errText, shortDate, userTimezone,
  type AnalyticsChange, type AnalyticsEventRow, type AnalyticsGroup, type AnalyticsHighlight, type AnalyticsRange,
  type AnalyticsReport, type AnalyticsTotals,
} from "./api";
import { CountUp } from "./brand";
import { Empty, Fill } from "./ui";
import type { Ctx } from "./pages";

const RANGES: [AnalyticsRange, string][] = [["30d", "30 days"], ["90d", "90 days"], ["365d", "1 year"], ["all", "All time"]];
const ROWS_SHOWN = 10;

const pct = (v: number | null) => (v === null ? "—" : `${v}%`);
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
/** The server sends sign-up days as plain calendar dates ("2030-01-31"), already in the viewer's time zone. */
const calendarDay = (ymd: string) => { const [y, m, d] = ymd.split("-").map(Number); return new Date(y, m - 1, d); };
const dayLabel = (ymd: string, weekly = false) =>
  `${weekly ? "Week of " : ""}${calendarDay(ymd).toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;
const showUpTone = (v: number | null) => (v === null ? undefined : v >= 80 ? "good" : v >= 60 ? "warn" : "bad") as "good" | "warn" | "bad" | undefined;

function Kpi({ label, value, note, tone }: { label: string; value: string | number; note?: string; tone?: "good" | "warn" | "bad" }) {
  return (
    <div className={`stat ${tone ?? ""}`}>
      <span>{label}</span>
      <CountUp value={value} />
      {note && <small>{note}</small>}
    </div>
  );
}

/** A percentage with a bar under it, or `empty` (why there is no number) when there is none. */
function Meter({ value, empty }: { value: number | null; empty: string }) {
  if (value === null) return <span className="muted">{empty}</span>;
  return (
    <div className="meter">
      <div className="fill" role="img" aria-label={`${value}%`}><i style={{ width: `${Math.min(100, value)}%` }} /></div>
      <span>{value}%</span>
    </div>
  );
}

function Delta({ m }: { m: AnalyticsChange }) {
  if (m.change === null) return <span className="delta" title="Nothing in the previous period to compare with">—</span>;
  const dir = m.change > 0 ? "up" : m.change < 0 ? "down" : "";
  const Icon = m.change > 0 ? ArrowUp : m.change < 0 ? ArrowDown : Minus;
  const text = `${m.change > 0 ? "+" : ""}${m.change}${m.unit === "points" ? " pts" : "%"}`;
  return (
    <span className={`delta ${dir}`}>
      <Icon size={13} aria-hidden="true" />
      <span className="sr">{m.change > 0 ? "Up " : m.change < 0 ? "Down " : "No change "}</span>{text}
    </span>
  );
}

const shownValue = (m: AnalyticsChange, v: number | null) =>
  v === null ? "—" : m.key === "show_up_rate" || m.key === "fill_rate" ? `${v}%` : m.key === "avg_attendance" ? v.toFixed(1) : String(v);

function Comparison({ report }: { report: AnalyticsReport }) {
  const c = report.comparison;
  if (!c) return null;
  return (
    <section aria-labelledby="cmp">
      <h2 id="cmp">Compared with {c.label}</h2>
      <p className="sub">Only events that have already finished, so events still taking sign-ups don&rsquo;t skew it.</p>
      {!c.has_previous ? (
        <p className="sub">No finished events in {c.label}, so there is nothing to compare with yet.</p>
      ) : (
        <div className="compare">
          {c.metrics.map((m) => (
            <div key={m.key}>
              <span className="muted">{m.label}</span>
              <b>{shownValue(m, m.current)}</b>
              <small className="muted">was {shownValue(m, m.previous)}</small>
              <Delta m={m} />
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function SignupsChart({ data }: { data: AnalyticsReport["signups"] }) {
  const pts = data.points;
  if (!pts.length) return <p className="sub">Sign-ups appear here as people register.</p>;
  const weekly = data.bucket === "week";
  const W = 600, H = 150, base = H - 6, n = pts.length, slot = W / n, bar = Math.min(28, Math.max(1.5, slot * 0.72));
  const maxCount = Math.max(...pts.map((p) => p.count), 1), maxTotal = Math.max(...pts.map((p) => p.total), 1);
  const y = (v: number, max: number) => base - (v / max) * (H - 14);
  const line = pts.map((p, i) => `${((i + 0.5) * slot).toFixed(1)},${y(p.total, maxTotal).toFixed(1)}`).join(" ");
  const first = pts[0], last = pts[n - 1];
  return (
    <div>
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img"
        aria-label={`Sign-ups per ${weekly ? "week" : "day"}: ${data.total} in total between ${dayLabel(first.at)} and ${dayLabel(last.at)}${data.peak ? `, busiest ${weekly ? "week" : "day"} ${dayLabel(data.peak.at, weekly)} with ${data.peak.count}` : ""}`}>
        <line x1="0" y1={base} x2={W} y2={base} className="axis" />
        {pts.map((p, i) => p.count > 0 && (
          <rect key={p.at} className="bar" x={(i + 0.5) * slot - bar / 2} y={y(p.count, maxCount)} width={bar} height={base - y(p.count, maxCount)} rx="1.5">
            <title>{`${dayLabel(p.at, weekly)}: ${plural(p.count, "sign-up")}, ${p.total} in total`}</title>
          </rect>
        ))}
        <polyline className="trend" points={line} />
      </svg>
      <div className="arrivals-axis"><span>{dayLabel(first.at, weekly)}</span><span>{data.peak ? `Busiest: ${dayLabel(data.peak.at, weekly)} (${data.peak.count})` : ""}</span><span>{dayLabel(last.at, weekly)}</span></div>
      <p className="muted legend"><i className="key" /> Sign-ups per {weekly ? "week" : "day"} <i className="key line" /> Running total ({data.total})</p>
    </div>
  );
}

function ArrivalChart({ data }: { data: AnalyticsReport["arrivals"] }) {
  if (!data.total) return <p className="sub">Arrival times appear here once people are checked in at finished events.</p>;
  const tone = (k: string) => (k === "late" ? "near" : k === "very_late" ? "full" : "");
  return (
    <>
      <ul className="hbars">
        {data.buckets.map((b) => (
          <li key={b.key}>
            <span>{b.label}</span>
            <span><b>{b.count}</b> <small className="muted">{pct(b.share)}</small></span>
            <div className="fill big" role="img" aria-label={`${b.label}: ${b.count} of ${data.total}`}><i className={tone(b.key)} style={{ width: `${b.share ?? 0}%` }} /></div>
          </li>
        ))}
      </ul>
      <p className="muted legend">Measured from each event&rsquo;s scheduled start, across finished events.</p>
    </>
  );
}

function Groups({ rows, label }: { rows: AnalyticsGroup[]; label: string }) {
  if (!rows.length) return <p className="sub">Nothing to show yet.</p>;
  return (
    <div className="table-wrap">
      <table className="report">
        <thead><tr><th>{label}</th><th>Events</th><th>Registered</th><th>Filled</th><th>Show-up</th></tr></thead>
        <tbody>
          {rows.map((g) => (
            <tr key={g.name}>
              <td><b>{g.name}</b></td>
              <td>{g.events}</td>
              <td>{g.registered}{g.waitlisted > 0 && <small>+{g.waitlisted} waiting</small>}</td>
              <td>{pct(g.fill_rate)}</td>
              <td>{g.held_events ? pct(g.show_up_rate) : <span className="muted">—</span>}{g.held_events > 0 && <small>{plural(g.held_events, "event")} held</small>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Sessions({ rows }: { rows: AnalyticsReport["sessions"] }) {
  if (!rows.length) return null;
  const list = (items: AnalyticsReport["sessions"]) => (
    <ul className="hbars">
      {items.map((s) => (
        <li key={s.id}>
          <span><b>{s.title}</b> <small className="muted">{s.event_title}</small></span>
          <span><b>{s.present}</b><small className="muted">/{s.expected}</small> <small className="muted">{s.rate}%</small></span>
          <div className="fill big" role="img" aria-label={`${s.present} of ${s.expected} present`}><i style={{ width: `${Math.min(100, s.rate)}%` }} /></div>
        </li>
      ))}
    </ul>
  );
  const split = rows.length > 6;
  return (
    <section aria-labelledby="ses">
      <h2 id="ses">Session turnout</h2>
      <p className="sub">Share of registered people marked present at each finished agenda session.</p>
      {split ? (
        <div className="panel-grid">
          <div><h3>Best attended</h3>{list(rows.slice(0, 5))}</div>
          <div><h3>Least attended</h3>{list([...rows].reverse().slice(0, 5))}</div>
        </div>
      ) : list(rows)}
    </section>
  );
}

function Highlights({ h, open }: { h: AnalyticsReport["highlights"]; open: (id: number) => void }) {
  const link = (x: NonNullable<AnalyticsHighlight>) => <button className="link" onClick={() => open(x.id)}>{x.title}</button>;
  const items: ReactNode[] = [];
  if (h.best_filled) items.push(<li key="f"><span className="muted">Best filled</span>{link(h.best_filled)}<span>{h.best_filled.value}% of spots taken.</span></li>);
  if (h.lowest_show_up) items.push(<li key="s"><span className="muted">Lowest show-up</span>{link(h.lowest_show_up)}<span>Only {h.lowest_show_up.value}% of registered people came.</span></li>);
  if (h.most_waitlisted) items.push(<li key="w"><span className="muted">Most people waiting</span>{link(h.most_waitlisted)}<span>{h.most_waitlisted.value} on the waitlist. It may be worth a bigger venue or a second date.</span></li>);
  if (!items.length) return null;
  return <section aria-labelledby="hl"><h2 id="hl">Worth knowing</h2><ul className="facts">{items}</ul></section>;
}

type SortKey = "starts_at" | "title" | "registered" | "fill_rate" | "show_up_rate";
const phaseText = (e: AnalyticsEventRow) => (e.phase === "live" ? "Happening now" : e.phase === "before" ? "Upcoming" : e.phase === "cancelled" ? "Cancelled" : "Finished");

function EventsTable({ rows, open }: { rows: AnalyticsEventRow[]; open: (id: number) => void }) {
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "starts_at", dir: -1 });
  const [all, setAll] = useState(false);
  const sorted = useMemo(() => [...rows].sort((a, b) => {
    const x = a[sort.key], y = b[sort.key];
    if (x === null && y === null) return a.id - b.id;
    if (x === null) return 1; // people without a value always go last, whichever way it is sorted
    if (y === null) return -1;
    const c = typeof x === "string" ? x.localeCompare(y as string) : (x as number) - (y as number);
    return c * sort.dir || a.id - b.id;
  }), [rows, sort]);
  const shown = all ? sorted : sorted.slice(0, ROWS_SHOWN);
  const head = (key: SortKey, label: string) => {
    const on = sort.key === key;
    return (
      <th aria-sort={on ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
        <button className="sortbtn" onClick={() => setSort({ key, dir: on ? (sort.dir === 1 ? -1 : 1) : key === "title" ? 1 : -1 })}>
          {label}{on && (sort.dir === 1 ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />)}
        </button>
      </th>
    );
  };
  return (
    <>
      <div className="table-wrap">
        <table className="report">
          <thead><tr>{head("title", "Event")}{head("starts_at", "Date")}{head("registered", "Registered")}{head("fill_rate", "Filled")}{head("show_up_rate", "Show-up")}</tr></thead>
          <tbody>
            {shown.map((e) => (
              <tr key={e.id}>
                <td><button className="link" onClick={() => open(e.id)}>{e.title}</button><small>{e.category}{e.venue ? ` · ${e.venue}` : ""}</small></td>
                <td>{shortDate(e.starts_at)}<small>{phaseText(e)}</small></td>
                <td>{e.registered}/{e.capacity}{e.waitlisted > 0 && <small>+{e.waitlisted} waiting</small>}</td>
                <td>{e.fill_rate === null ? <span className="muted">{e.status === "Draft" ? "Draft" : "—"}</span> : <div className="meter"><Fill value={e.registered} max={e.capacity} /><span>{e.fill_rate}%</span></div>}</td>
                <td>
                  <Meter value={e.show_up_rate} empty={e.phase === "cancelled" ? "Cancelled" : e.phase === "ended" ? "No registrations" : "Not finished yet"} />
                  {e.show_up_rate !== null && <small>{e.checked_in} came, {e.no_shows} didn&rsquo;t{e.late > 0 ? `, ${e.late} late` : ""}</small>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {sorted.length > ROWS_SHOWN && (
        <p className="more"><button className="btn small" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${sorted.length}`}</button></p>
      )}
    </>
  );
}

function headline(t: AnalyticsTotals): string {
  const first = `${plural(t.events, "event")}, ${t.registrations} ${t.registrations === 1 ? "person" : "people"} registered${t.fill_rate !== null ? `, ${t.fill_rate}% of spots filled` : ""}.`;
  return t.show_up_rate === null ? first : `${first} At events that have finished, ${t.show_up_rate}% of registered people showed up.`;
}

/** Fetches the report. The screen itself is AnalyticsView, which only draws what it is given. */
export function Analytics({ ctx }: { ctx: Ctx }) {
  const [range, setRange] = useState<AnalyticsRange>("90d");
  const [report, setReport] = useState<AnalyticsReport | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const request = useRef(0); // ignore an answer that arrives after the person picked another period

  const load = useCallback(async () => {
    const mine = ++request.current;
    setLoading(true);
    try {
      const data = await api<AnalyticsReport>(`/analytics?range=${range}&tz=${encodeURIComponent(userTimezone())}`);
      if (mine === request.current) { setReport(data); setError(""); }
    } catch (err) {
      if (mine === request.current) setError(errText(err));
    } finally {
      if (mine === request.current) setLoading(false);
    }
  }, [range]);
  // Reload when the period changes, and whenever the app reloads its events (a sign-up, a check-in, an edit).
  useEffect(() => { load(); }, [load, ctx.events, ctx.attendees]);

  return <AnalyticsView ctx={ctx} report={report} range={range} onRange={setRange} loading={loading} error={error} onReload={load} />;
}

type ViewProps = {
  ctx: Pick<Ctx, "openEvent" | "newEvent">; report: AnalyticsReport | null; range: AnalyticsRange; onRange: (r: AnalyticsRange) => void;
  loading: boolean; error: string; onReload: () => void;
};

export function AnalyticsView({ ctx, report, range, onRange, loading, error, onReload }: ViewProps) {
  const exportEvents = () => report && downloadCsv(`event-report-${range}.csv`, [
    ["Event", "Category", "Venue", "Status", "Starts (UTC)", "Capacity", "Registered", "Waitlisted", "Fill %", "Checked in", "Show-up %", "No-shows", "Late", "Sessions"],
    ...report.events.map((e) => [e.title, e.category, e.venue, e.status, e.starts_at, e.capacity, e.registered, e.waitlisted, e.fill_rate ?? "", e.checked_in, e.show_up_rate ?? "", e.no_shows, e.late, e.sessions]),
  ]);
  const exportSignups = () => report && downloadCsv(`signups-${range}.csv`, [
    [report.signups.bucket === "week" ? "Week starting" : "Date", "Sign-ups", "Running total"],
    ...report.signups.points.map((p) => [p.at, p.count, p.total]),
  ]);

  const t = report?.totals;
  const warnings = report?.notes.filter((n) => n.kind === "no_attendance" || n.kind === "not_completed") ?? [];
  const info = report?.notes.filter((n) => n.kind !== "no_attendance" && n.kind !== "not_completed") ?? [];
  const periodName = RANGES.find(([k]) => k === range)?.[1].toLowerCase() ?? "";

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Reports &amp; analytics</h1>
          <p className="sub">How full your events are, how many people actually show up, and how sign-ups build over time.</p>
        </div>
        <div className="row-actions no-print">
          <button className="btn" onClick={onReload} disabled={loading}><RefreshCw size={15} /> Refresh</button>
          <button className="btn" onClick={exportEvents} disabled={!report || !report.events.length}><Download size={16} /> Events CSV</button>
          <button className="btn" onClick={exportSignups} disabled={!report || !report.signups.points.length}><Download size={16} /> Sign-ups CSV</button>
          <button className="btn" onClick={() => window.print()} disabled={!report}><Printer size={16} /> Print</button>
        </div>
      </header>

      <div className="range-row no-print">
        <div className="seg" role="group" aria-label="Period">
          {RANGES.map(([k, label]) => <button key={k} className={range === k ? "on" : ""} aria-pressed={range === k} onClick={() => onRange(k)}>{label}</button>)}
        </div>
        <span className="muted">{range === "all" ? "Every event" : `Events starting in the last ${periodName}, and upcoming ones`}</span>
      </div>

      {error && <div className="banner flat" role="alert"><span>{error}</span><button className="btn small" onClick={onReload}>Try again</button></div>}
      {!report && !error && <p className="sub">Loading report…</p>}

      {report && t && (
        report.events_total === 0 ? (
          <Empty title={range === "all" ? "Nothing to report yet" : `No events in the last ${periodName}`}
            action={range === "all" ? <button className="btn primary" onClick={ctx.newEvent}>Create an event</button> : <button className="btn" onClick={() => onRange("all")}>Show all time</button>}>
            {range === "all" ? "Reports appear once you have events and registrations." : "Try a longer period to see older events."}
          </Empty>
        ) : (
          <div aria-busy={loading} className={`report-body ${loading ? "busy" : ""}`}>
            <p className="totals big">{headline(t)}</p>
            {warnings.map((n) => <p key={n.kind} className="notice att-notice">{n.text}</p>)}

            <div className="stats">
              <Kpi label="Events" value={t.events} note={`${t.held_events} finished${t.by_status.Cancelled ? `, ${t.by_status.Cancelled} cancelled` : ""}`} />
              <Kpi label="Registered" value={t.registrations} note={t.waitlisted ? `+ ${t.waitlisted} on waitlists` : "confirmed spots"} />
              <Kpi label="Fill rate" value={pct(t.fill_rate)} note={t.capacity ? `of ${t.capacity} spots` : "no open events"} />
              <Kpi label="With a waitlist" value={t.events_with_waitlist} note={t.events_with_waitlist === 1 ? "event" : "events"} tone={t.events_with_waitlist ? "warn" : undefined} />
              <Kpi label="People attended" value={t.attended} note={t.avg_attendance !== null ? `${t.avg_attendance} per event` : "no finished events"} />
              <Kpi label="Show-up rate" value={pct(t.show_up_rate)} note={t.held_events ? `${t.no_shows} no-show${t.no_shows === 1 ? "" : "s"}` : "no finished events"} tone={showUpTone(t.show_up_rate)} />
              <Kpi label="Late arrivals" value={pct(t.late_rate)} note="came 15+ min after the start" tone={t.late_rate !== null && t.late_rate > 25 ? "warn" : undefined} />
              <Kpi label="Signed up themselves" value={pct(t.self_service_rate)} note="rather than added by you" />
            </div>

            <Comparison report={report} />

            <section aria-labelledby="trend">
              <h2 id="trend">Sign-ups over time</h2>
              <SignupsChart data={report.signups} />
            </section>

            <div className="panel-grid">
              <section aria-labelledby="arr">
                <h2 id="arr">When people arrive</h2>
                <ArrivalChart data={report.arrivals} />
              </section>
              <Highlights h={report.highlights} open={ctx.openEvent} />
            </div>

            <section aria-labelledby="cat">
              <h2 id="cat">By category</h2>
              <Groups rows={report.categories} label="Category" />
            </section>
            {report.venues.length > 0 && (
              <section aria-labelledby="ven">
                <h2 id="ven">By venue</h2>
                <Groups rows={report.venues} label="Venue" />
              </section>
            )}

            <Sessions rows={report.sessions} />

            <section aria-labelledby="all">
              <h2 id="all">All events</h2>
              <EventsTable rows={report.events} open={ctx.openEvent} />
              {report.events_total > report.events.length && <p className="muted">Showing the latest {report.events.length} of {report.events_total} events.</p>}
            </section>

            <details className="notes no-print">
              <summary>About these numbers</summary>
              <ul>
                <li><b>Fill rate</b> is registered people divided by capacity, for events open to sign-ups (not drafts or cancelled events).</li>
                <li><b>Show-up rate</b> is checked-in people divided by registered people, for finished events only.</li>
                <li><b>Late</b> means checked in more than 15 minutes after the scheduled start, the same rule as the Attendance page.</li>
                {info.map((n) => <li key={n.kind}>{n.text}</li>)}
              </ul>
            </details>
          </div>
        )
      )}
    </>
  );
}
