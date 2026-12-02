import { useEffect, useMemo, useState } from "react";
import { EventBanner, EventGallery } from "./EventMedia";
import { Agenda } from "./Schedule";
import { AnnounceModal } from "./forms";
import { CalendarPlus, Check, ClipboardList, Copy, Download, KeyRound, Megaphone, Pencil, Plus, RefreshCw, Search, Sparkles, Trash2, UserCheck, UserPlus, Wallet, X } from "lucide-react";
import { toDataURL } from "qrcode";
import { invitePayload } from "./qr";
import { InviteQr } from "./TicketQr";
import {
  api, downloadCsv, downloadIcs, errText, moneyFormat, shortDate, ticketLabel, timeLabel, timing, whenLabel, type Attendee, type EventItem, type Insight, type Overview, type Venue,
} from "./api";
import { Empty, EventRow, Fill, StatusTag } from "./ui";

export type Ctx = {
  events: EventItem[]; attendees: Attendee[]; overview: Overview | null; loaded: boolean;
  openEvent: (id: number) => void; newEvent: () => void; editEvent: (e: EventItem) => void; deleteEvent: (e: EventItem) => void;
  addAttendee: (eventId?: number) => void; editAttendee: (a: Attendee) => void; reload: () => Promise<void>; say: (text: string, tone?: "ok" | "error") => void; toggleCheckIn: (a: Attendee) => void; removeAttendee: (a: Attendee) => void;
  setStatus: (eventId: number, status: string) => void; ask: (text: string) => void; go: (p: string) => void;
  monitor: (eventId: number) => void; monitorId: number | null;
  budget: (eventId: number) => void; budgetId: number | null;
  team: (eventId: number) => void; teamId: number | null; // the Team page and the event it opens on
  venues: Venue[]; // saved venues, archived ones included
  currency: string; // the site's one currency, for venue rental costs
};

/* ---------------- Today ---------------- */
function InsightRow({ item, ctx }: { item: Insight; ctx: Ctx }) {
  const first = item.event_ids[0];
  const sr = { high: "Urgent", medium: "Needs attention", low: "Worth a look", info: "Live" }[item.severity];
  return (
    <li className={`insight ${item.severity}`}>
      <div className="insight-text">
        <b><span className="sr">{sr}: </span>{item.title}</b>
        <span>{item.detail}</span>
      </div>
      <div className="insight-actions">
        {item.fix && <button className="btn small primary" onClick={() => ctx.setStatus(item.fix!.event_id, item.fix!.status)}>{item.fix.label}</button>}
        {item.ask && <button className="btn small" onClick={() => ctx.ask(item.ask!)}><Sparkles size={14} /> Ask assistant</button>}
        {first !== undefined && (item.kind === "live" || item.kind === "low_attendance")
          && <button className="btn small ghost" onClick={() => ctx.monitor(first)}>Monitor attendance</button>}
        {first !== undefined && item.kind === "over_budget"
          && <button className="btn small ghost" onClick={() => ctx.budget(first)}>View budget</button>}
        {first !== undefined && /^(team_|no_team)/.test(item.kind)
          && <button className="btn small ghost" onClick={() => ctx.team(first)}>View team plan</button>}
        {first !== undefined && !["live", "low_attendance", "over_budget"].includes(item.kind) && !/^(team_|no_team)/.test(item.kind)
          && <button className="btn small ghost" onClick={() => ctx.openEvent(first)}>Open event</button>}
      </div>
    </li>
  );
}

export function Today({ ctx }: { ctx: Ctx }) {
  const { overview, events, loaded } = ctx;
  const items = overview?.insights ?? [];
  const attention = items.filter((i) => i.severity !== "info").length;
  const hello = new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
  return (
    <>
      <header className="page-head">
        <div>
          <h1>Today</h1>
          <p className="sub">{hello}</p>
        </div>
        <button className="btn primary" onClick={ctx.newEvent}><Plus size={16} /> New event</button>
      </header>

      {loaded && !events.length ? (
        <Empty title="No events yet" action={<div className="row-actions"><button className="btn primary" onClick={ctx.newEvent}>Create your first event</button>
          <button className="btn" onClick={() => ctx.ask("Help me set up my first event. Ask me what you need to know.")}><Sparkles size={14} /> Set one up with the assistant</button></div>}>
          Gather will watch your events and flag problems, like double-booked venues or events that aren't filling up.
        </Empty>
      ) : (
        <>
          <section aria-labelledby="att">
            <h2 id="att">{!loaded ? "Checking your events…" : attention ? `${attention} thing${attention === 1 ? "" : "s"} to deal with` : "Nothing needs your attention"}</h2>
            {loaded && !attention && <p className="sub">No double bookings, no stalled sign-ups, no missing details. Gather checks again every time you make a change.</p>}
            {items.length > 0 && <ul className="insights">{items.map((i) => <InsightRow key={i.id} item={i} ctx={ctx} />)}</ul>}
          </section>

          <section aria-labelledby="next">
            <div className="section-head">
              <h2 id="next">Coming up</h2>
              <button className="text-btn" onClick={() => ctx.go("events")}>All events</button>
            </div>
            <div className="rows">
              {(overview?.events ?? []).length === 0 && <p className="sub pad">Nothing scheduled. Create an event or ask the assistant to plan one.</p>}
              {(overview?.events ?? []).slice(0, 4).map((e) => <EventRow key={e.id} event={e} onOpen={() => ctx.openEvent(e.id)} />)}
            </div>
            {overview && <p className="totals">{overview.total_events} event{overview.total_events === 1 ? "" : "s"}, {overview.total_attendees} registration{overview.total_attendees === 1 ? "" : "s"}, {overview.checked_in} checked in</p>}
          </section>
        </>
      )}
    </>
  );
}

/* ---------------- Events ---------------- */
type Filter = "all" | "upcoming" | "drafts" | "past";
export function Events({ ctx }: { ctx: Ctx }) {
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<Filter>("upcoming");
  const list = useMemo(() => ctx.events.filter((e) => {
    const t = timing(e);
    const done = e.status === "Completed" || e.status === "Cancelled" || t === "ended";
    const inFilter = filter === "all" || (filter === "upcoming" && !done && e.status !== "Draft")
      || (filter === "drafts" && e.status === "Draft") || (filter === "past" && done);
    return inFilter && `${e.title} ${e.category} ${e.venue}`.toLowerCase().includes(q.toLowerCase());
  }), [ctx.events, q, filter]);
  const tabs: [Filter, string][] = [["upcoming", "Upcoming"], ["drafts", "Drafts"], ["past", "Past"], ["all", "All"]];
  return (
    <>
      <header className="page-head">
        <div><h1>Events</h1><p className="sub">{ctx.events.length} in total</p></div>
        <button className="btn primary" onClick={ctx.newEvent}><Plus size={16} /> New event</button>
      </header>
      <div className="toolbar">
        <div className="seg" role="tablist" aria-label="Filter events">
          {tabs.map(([k, label]) => <button key={k} role="tab" aria-selected={filter === k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{label}</button>)}
        </div>
        <label className="search"><Search size={16} /><input aria-label="Search events" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, category or venue" /></label>
      </div>
      <div className="rows">
        {list.map((e) => <EventRow key={e.id} event={e} onOpen={() => ctx.openEvent(e.id)} />)}
        {!list.length && (
          <Empty title={ctx.events.length ? "No events match" : "No events yet"}
            action={ctx.events.length && (q || filter !== "all") ? <button className="btn" onClick={() => { setQ(""); setFilter("all"); }}>Show all events</button>
              : <button className="btn primary" onClick={ctx.newEvent}>Create an event</button>}>
            {ctx.events.length ? "Try another search or filter." : "Create one to start taking registrations."}
          </Empty>
        )}
      </div>
    </>
  );
}

/* ---------------- shared attendee bits ---------------- */
function CheckButton({ a, ctx }: { a: Attendee; ctx: Ctx }) {
  if (a.status === "waitlisted") return <span className="tag draft">Waitlist</span>;
  return (
    <button className={`check ${a.checked_in ? "on" : ""}`} onClick={() => ctx.toggleCheckIn(a)} aria-pressed={a.checked_in}>
      {a.checked_in ? <><Check size={14} /> Checked in</> : "Check in"}
    </button>
  );
}
const csvHead = ["Name", "Email", "Phone", "Notes", "Event", "Status", "Ticket", "Registered", "Checked in", "Checked in at"];
const csvRow = (a: Attendee, event: string) =>
  [a.full_name, a.email, a.phone, a.notes, event, a.status, ticketLabel(a.ticket_code), a.registered_at, a.checked_in ? "Yes" : "No", a.checked_in_at ?? ""];

function CodeCheckIn({ event, ctx }: { event: EventItem; ctx: Ctx }) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    try {
      const a = await api<Attendee>(`/events/${event.id}/check-in`, { method: "POST", body: JSON.stringify({ code: code.trim() }) });
      setCode(""); ctx.say(`${a.full_name} is checked in.`); await ctx.reload();
    } catch (err) { ctx.say(errText(err), "error"); }
    finally { setBusy(false); }
  };
  return (
    <form className="code-form" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <input aria-label="Ticket code" placeholder="Ticket code, e.g. AB3D-9KQ2" value={code} maxLength={20} onChange={(e) => setCode(e.target.value)} />
      <button className="btn" type="submit" disabled={busy || code.trim().length < 4}>Check in by code</button>
    </form>
  );
}

/* ---------------- Event detail (drawer) ---------------- */
/** The event's place. For a saved venue it also shows the address, size, contact and cost. */
function Where({ event, ctx }: { event: EventItem; ctx: Ctx }) {
  const venue = event.venue_id !== null ? ctx.venues.find((v) => v.id === event.venue_id) : undefined;
  const [busy, setBusy] = useState(false);
  if (!venue) return <>{event.venue}</>;
  const where = [venue.address, venue.city].filter(Boolean).join(", ");
  const addRental = async () => {
    setBusy(true);
    try {
      await api(`/events/${event.id}/venue/budget`, { method: "POST" });
      ctx.say("Venue rental added to the budget.");
    } catch (err) { ctx.say(errText(err), "error"); }
    finally { setBusy(false); }
  };
  return (
    <>
      <b>{venue.name}</b>
      {where && <small className="block">{where}</small>}
      {venue.capacity !== null && <small className="block">Holds {venue.capacity} people{event.capacity > venue.capacity ? ` (this event allows ${event.capacity})` : ""}</small>}
      {(venue.contact_name || venue.contact_phone) && <small className="block">Contact: {[venue.contact_name, venue.contact_phone].filter(Boolean).join(", ")}</small>}
      {venue.rental !== null && venue.rental > 0 && (
        <small className="block">
          Rental {moneyFormat(ctx.currency, venue.rental)}{" "}
          <button className="text-btn" disabled={busy} onClick={addRental}><Wallet size={13} /> {busy ? "Adding…" : "Add to budget"}</button>
        </small>
      )}
    </>
  );
}

/** The invitation code and QR code of an exclusive event, ready to copy, download or print for invitations. */
function AccessPanel({ event, code, ctx }: { event: EventItem; code: string; ctx: Ctx }) {
  const [busy, setBusy] = useState(false);
  const label = `${code.slice(0, 4)}-${code.slice(4)}`;
  const copy = async () => {
    try { await navigator.clipboard.writeText(label); ctx.say("Invitation code copied."); }
    catch { ctx.say("Couldn't copy. Select the code and copy it by hand.", "error"); }
  };
  const download = async () => {
    try {
      const url = await toDataURL(invitePayload(code), { width: 800, margin: 3, errorCorrectionLevel: "M" });
      const a = document.createElement("a");
      a.href = url; a.download = `${event.title.replace(/[^\w]+/g, "-").replace(/^-|-$/g, "") || "event"}-invitation-qr.png`;
      document.body.appendChild(a); a.click(); a.remove();
    } catch { ctx.say("Couldn't make the QR image.", "error"); }
  };
  const renew = async () => {
    if (!window.confirm("Make a new invitation code? The current code and QR code stop working for new joiners. People already registered keep their tickets.")) return;
    setBusy(true);
    try { await api(`/events/${event.id}/access-code`, { method: "POST" }); await ctx.reload(); ctx.say("New invitation code ready. Share the new QR code."); }
    catch (err) { ctx.say(errText(err), "error"); }
    finally { setBusy(false); }
  };
  return (
    <section className="access-panel" aria-label="Invitation code">
      <div className="access-qr"><InviteQr code={code} size={168} label={`${event.title} invitation`} /></div>
      <div className="access-info">
        <h3><KeyRound size={16} /> Invitation code</h3>
        <b className="code" aria-label={`Invitation code ${label}`}>{label}</b>
        <p className="muted">Only people with this code or QR can see and join this event. Joiners scan it from the <b>Scan</b> tab, or type the code.</p>
        <div className="row-actions">
          <button className="btn small" onClick={copy}><Copy size={14} /> Copy code</button>
          <button className="btn small" onClick={download}><Download size={14} /> QR image</button>
          <button className="btn small" onClick={renew} disabled={busy}><RefreshCw size={14} /> {busy ? "Making…" : "New code"}</button>
        </div>
      </div>
    </section>
  );
}

export function EventDrawer({ event, ctx, onClose }: { event: EventItem; ctx: Ctx; onClose: () => void }) {
  const people = ctx.attendees.filter((a) => a.event_id === event.id);
  const left = event.capacity - event.registered;
  const [announcing, setAnnouncing] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !document.querySelector(".backdrop")) onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="drawer-wrap" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={event.title}>
        <div className="drawer-head">
          <div>
            <h2>{event.title}</h2>
            <p className="sub">{event.category} <StatusTag event={event} />
              <span className="tag done">{event.is_free ? "Free" : event.price_cents ? moneyFormat(ctx.currency, event.price_cents / 100) : "Paid"}</span>
              {event.is_exclusive && <span className="tag draft">Exclusive</span>}</p>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>
        <div className="drawer-body">
          <EventBanner url={event.banner_url} title={event.title} />
          <dl className="facts">
            <div><dt>When</dt><dd>{whenLabel(event)}</dd></div>
            <div><dt>Where</dt><dd>{event.venue ? <Where event={event} ctx={ctx} /> : <span className="warn-text">No venue yet</span>}</dd></div>
            <div><dt>About</dt><dd>{event.description || <span className="warn-text">No description yet</span>}</dd></div>
          </dl>

          <EventGallery images={event.gallery} />

          <div className="fill-block">
            <div><b>{event.registered}</b> of {event.capacity} registered <span className="muted">{left > 0 ? `${left} left` : "full"}</span></div>
            <Fill value={event.registered} max={event.capacity} />
            <div className="muted">{event.checked_in} checked in{event.waitlisted > 0 ? `, ${event.waitlisted} on the waitlist` : ""}</div>
          </div>

          {event.is_exclusive && event.access_code && <AccessPanel event={event} code={event.access_code} ctx={ctx} />}

          <div className="row-actions">
            <button className="btn" onClick={() => ctx.editEvent(event)}><Pencil size={14} /> Edit</button>
            <button className="btn" onClick={() => ctx.addAttendee(event.id)} disabled={event.status === "Cancelled"}><UserPlus size={14} /> Register someone</button>
            <button className="btn" onClick={() => ctx.monitor(event.id)} disabled={event.status === "Draft" || event.status === "Cancelled"}><UserCheck size={14} /> Monitor attendance</button>
            <button className="btn" onClick={() => ctx.team(event.id)}><ClipboardList size={14} /> Team &amp; roles</button>
            <button className="btn" onClick={() => ctx.budget(event.id)}><Wallet size={14} /> Budget</button>
            <button className="btn" onClick={() => setAnnouncing(true)} disabled={!people.length}><Megaphone size={14} /> Message attendees</button>
            <button className="btn" onClick={() => ctx.ask(`Review "${event.title}" and tell me what I should do next to make it a success.`)}><Sparkles size={14} /> Ask assistant</button>
            <button className="btn" onClick={() => downloadIcs(event)}><CalendarPlus size={14} /> Calendar file</button>
            <button className="btn danger-text" onClick={() => ctx.deleteEvent(event)}><Trash2 size={14} /> Delete</button>
          </div>

          <Agenda event={event} onError={(m) => ctx.say(m, "error")} />

          <div className="section-head">
            <h3>Attendees</h3>
            {people.length > 0 && <button className="text-btn" onClick={() => downloadCsv(`${event.title}-attendees.csv`,
              [csvHead, ...people.map((a) => csvRow(a, event.title))])}><Download size={14} /> Export CSV</button>}
          </div>
          {people.length > 0 && event.status !== "Cancelled" && <CodeCheckIn event={event} ctx={ctx} />}
          {!people.length ? <p className="sub">Nobody has registered yet.</p> : (
            <ul className="people">
              {people.map((a) => (
                <li key={a.id}>
                  <span className="who"><b>{a.full_name}</b><small>{a.email}</small><small>Ticket {ticketLabel(a.ticket_code)}{a.notes ? ` · ${a.notes}` : ""}</small></span>
                  <CheckButton a={a} ctx={ctx} />
                  <button className="icon-btn" onClick={() => ctx.editAttendee(a)} aria-label={`Edit ${a.full_name}`}><Pencil size={15} /></button>
                  <button className="icon-btn" onClick={() => ctx.removeAttendee(a)} aria-label={`Remove ${a.full_name}`}><Trash2 size={15} /></button>
                </li>
              ))}
            </ul>
          )}
          {announcing && <AnnounceModal event={event} people={people} onClose={() => setAnnouncing(false)}
            onSent={(message) => { setAnnouncing(false); ctx.say(message); }} />}
        </div>
      </aside>
    </div>
  );
}

/* ---------------- People ---------------- */
export function People({ ctx }: { ctx: Ctx }) {
  const [q, setQ] = useState("");
  const [eventId, setEventId] = useState("all");
  const [state, setState] = useState("all");
  const titles = useMemo(() => new Map(ctx.events.map((e) => [e.id, e.title])), [ctx.events]);
  const rows = ctx.attendees.filter((a) => (eventId === "all" || a.event_id === Number(eventId))
    && (state === "all" || (state === "waitlisted" ? a.status === "waitlisted"
      : a.status === "confirmed" && a.checked_in === (state === "in")))
    && `${a.full_name} ${a.email} ${a.ticket_code} ${ticketLabel(a.ticket_code)}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <>
      <header className="page-head">
        <div><h1>People</h1><p className="sub">{ctx.attendees.length} registration{ctx.attendees.length === 1 ? "" : "s"}</p></div>
        <div className="row-actions">
          <button className="btn" disabled={!rows.length} onClick={() => downloadCsv("attendees.csv",
            [csvHead, ...rows.map((a) => csvRow(a, titles.get(a.event_id) ?? ""))])}><Download size={16} /> Export CSV</button>
          <button className="btn primary" onClick={() => ctx.addAttendee()} disabled={!ctx.events.length}><Plus size={16} /> Register someone</button>
        </div>
      </header>
      <div className="toolbar">
        <select aria-label="Filter by event" value={eventId} onChange={(e) => setEventId(e.target.value)}>
          <option value="all">All events</option>
          {ctx.events.map((e) => <option key={e.id} value={e.id}>{e.title}</option>)}
        </select>
        <select aria-label="Filter by status" value={state} onChange={(e) => setState(e.target.value)}>
          <option value="all">Any status</option>
          <option value="out">Not checked in</option>
          <option value="in">Checked in</option>
          <option value="waitlisted">Waitlist</option>
        </select>
        <label className="search"><Search size={16} /><input aria-label="Search people" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, email or ticket" /></label>
      </div>
      {rows.length ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>Name</th><th>Event</th><th>Registered</th><th>Check-in</th><th><span className="sr">Actions</span></th></tr></thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.id}>
                  <td><b>{a.full_name}</b><small>{a.email}</small></td>
                  <td className="col-text">{titles.get(a.event_id) ?? "Deleted event"}</td>
                  <td>{shortDate(a.registered_at)}</td>
                  <td><CheckButton a={a} ctx={ctx} />{a.checked_in && a.checked_in_at && <small>at {timeLabel(a.checked_in_at)}</small>}</td>
                  <td className="end"><button className="icon-btn" onClick={() => ctx.editAttendee(a)} aria-label={`Edit ${a.full_name}`}><Pencil size={15} /></button><button className="icon-btn" onClick={() => ctx.removeAttendee(a)} aria-label={`Remove ${a.full_name}`}><Trash2 size={15} /></button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty title={ctx.attendees.length ? "No one matches" : "No registrations yet"}
          action={!ctx.attendees.length && ctx.events.length ? <button className="btn primary" onClick={() => ctx.addAttendee()}>Register someone</button> : undefined}>
          {ctx.attendees.length ? "Try another search or filter." : ctx.events.length ? "Register the first person for one of your events." : "Create an event first, then register people for it."}
        </Empty>
      )}
    </>
  );
}
