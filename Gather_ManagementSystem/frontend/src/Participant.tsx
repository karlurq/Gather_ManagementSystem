import { useCallback, useEffect, useState } from "react";
import { Bell, CalendarDays, CalendarPlus, LogOut, QrCode, ScanLine, Search, Ticket as TicketIcon } from "lucide-react";
import { admissionLabel, api, downloadIcs, errText, ticketLabel, timing, whenLabel, type PublicEvent, type Ticket, type User } from "./api";
import { ThemeToggle } from "./ThemeToggle";
import { Logo } from "./brand";
import { AccountButton, AccountModal } from "./Account";
import { EventBanner, EventGallery } from "./EventMedia";
import { SessionList } from "./Schedule";
import { JoinWithCode } from "./Join";
import { Recommended } from "./Recommended";
import { TicketQr } from "./TicketQr";
import { Confirm, Empty, Modal, type ConfirmState } from "./ui";
import { badgeText, isMemberNotice, Notifications, useNotifications } from "./Notifications";

// Event joiners only browse, hold tickets and read notices. Team duties live on the separate Team sign-in page (#/team).
type Tab = "browse" | "tickets" | "scan" | "notifications";
const tabFromHash = (): Tab =>
  window.location.hash === "#/tickets" ? "tickets" : window.location.hash === "#/scan" ? "scan"
    : window.location.hash === "#/notifications" ? "notifications" : "browse";
const TITLES: Record<Tab, string> = { browse: "Events", tickets: "My tickets", scan: "Scan invitation", notifications: "Notifications" };

export function Participant({ user, onSignOut, onUserChange, onDeleted }: { user: User; onSignOut: () => void; onUserChange: (u: User) => void; onDeleted: () => void }) {
  const [tab, setTab] = useState<Tab>(tabFromHash);
  const [accountOpen, setAccountOpen] = useState(false);
  const [events, setEvents] = useState<PublicEvent[] | null>(null);
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [openId, setOpenId] = useState<number | null>(null);
  const [recOpen, setRecOpen] = useState<PublicEvent | null>(null); // a suggestion that is newer than our list
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [qrFor, setQrFor] = useState<Ticket | null>(null);
  // An exclusive event the person unlocked with its invitation code (it is not in the public list).
  const [invite, setInvite] = useState<{ event: PublicEvent; code: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const [e, t] = await Promise.all([api<PublicEvent[]>("/public/events"), api<Ticket[]>("/my/registrations")]);
      setEvents(e); setTickets(t); setError("");
    } catch (err) { setError(errText(err)); }
  }, []);
  useEffect(() => {
    // New events don't send anyone a notification, so keep the list fresh ourselves:
    // every 30 seconds while the tab is visible, and again whenever the person comes back to it.
    load();
    const tick = () => { if (document.visibilityState === "visible") load(); };
    const timer = setInterval(tick, 30000);
    document.addEventListener("visibilitychange", tick);
    window.addEventListener("focus", tick);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", tick); window.removeEventListener("focus", tick); };
  }, [load]);
  const inbox = useNotifications(load); // changes the organizer made show up with the notice
  useEffect(() => {
    const onHash = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => { document.title = `${TITLES[tab]} · Gather`; }, [tab]);

  const mine = new Map(tickets.map((t) => [t.event.id, t]));
  const list = (events ?? []).filter((e) => `${e.title} ${e.category} ${e.venue} ${e.organizer}`.toLowerCase().includes(q.toLowerCase()));
  const open = (invite && invite.event.id === openId ? invite.event : null)
    ?? events?.find((e) => e.id === openId) ?? (recOpen && recOpen.id === openId ? recOpen : null);
  // Suggestions are recomputed when the open events or my registrations change, not on every 30 second refresh.
  const recKey = `${(events ?? []).map((e) => e.id).join(",")}|${tickets.map((t) => `${t.id}${t.status}`).join(",")}`;
  const cancel = (t: Ticket) => setConfirm({
    title: "Cancel your registration?", confirm: "Cancel registration", danger: true,
    body: `You will give up your ${t.status === "waitlisted" ? "place on the waitlist" : "spot"} for “${t.event.title}”.`,
    run: async () => {
      let failed = "";
      try { await api(`/my/registrations/${t.id}`, { method: "DELETE" }); } catch (err) { failed = errText(err); }
      await load();
      if (failed) setError(failed); // after load(), which clears older errors
      inbox.refresh();
    },
  });

  return (
    <div className="portal">
      <a className="skip" href="#main">Skip to content</a>
      <header className="portal-bar">
        <a href="#/browse" aria-label="Gather events"><Logo tone="on-dark" size={28} /></a>
        <nav aria-label="Main">
          <a href="#/browse" className={tab === "browse" ? "on" : ""} aria-label="Events" title="Events"><CalendarDays size={16} /> Events</a>
          <a href="#/tickets" className={tab === "tickets" ? "on" : ""} aria-label="My tickets" title="My tickets"><TicketIcon size={16} /> My tickets</a>
          <a href="#/scan" className={tab === "scan" ? "on" : ""} aria-label="Scan invitation" title="Scan invitation"><ScanLine size={16} /> Scan</a>
          <a href="#/notifications" className={tab === "notifications" ? "on" : ""} aria-label={`Notifications, ${inbox.unread} unread`}>
            <Bell size={16} /><span className="nav-label">Notifications</span>
            {inbox.unread > 0 && <em className="badge">{badgeText(inbox.unread)}</em>}
          </a>
        </nav>
        <ThemeToggle />
        <AccountButton user={user} onClick={() => setAccountOpen(true)} />
        <button className="btn small" onClick={onSignOut} title={user.email} aria-label="Sign out"><LogOut size={14} /><span className="signout-label">Sign out</span></button>
      </header>
      <main id="main" className="content">
        {error && <div className="banner flat" role="alert"><span>{error}</span><button className="btn small" onClick={load}>Try again</button></div>}
        {tab === "notifications" ? (
          <Notifications inbox={inbox} target={(n) => !isMemberNotice(n.kind) && tickets.some((t) => t.event.id === n.event_id)
            ? { label: "View my tickets", go: () => { window.location.hash = "/tickets"; } } : null} />
        ) : tab === "scan" ? (
          <JoinWithCode onUnlocked={(e, code) => { setInvite({ event: e, code }); setOpenId(e.id); }} />
        ) : tab === "browse" ? (
          <>
            <header className="page-head"><div><h1>Upcoming events</h1><p className="sub">Hello, {user.full_name}. Find something to join.</p></div></header>
            <div className="toolbar"><label className="search"><Search size={16} /><input aria-label="Search events" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search events, venues or organizers" /></label><button className="btn" onClick={load}>Refresh</button></div>
            {events && !q.trim() && <Recommended userId={user.id} refreshKey={recKey} onOpen={(e) => { setRecOpen(e); setOpenId(e.id); }} />}
            {events && !q.trim() && events.length > 0 && <h2 className="list-head">All upcoming events</h2>}
            <div className="rows">
              {list.map((e) => (
                <article key={e.id} className="listing">
                  {e.banner_url && <img className="listing-thumb" src={e.banner_url} alt="" loading="lazy" />}
                  <div className="event-main">
                    <span className="event-title">{e.title}
                      <span className="tag done">{admissionLabel(e)}</span>
                      {mine.has(e.id) && <span className="tag open">{mine.get(e.id)!.status === "waitlisted" ? "On waitlist" : "Registered"}</span>}
                    </span>
                    <span className="event-sub">{whenLabel(e)}{e.venue ? ` at ${e.venue}` : ""}</span>
                    <span className="muted">{e.category} · by {e.organizer} · {e.registered >= e.capacity ? "Full, waitlist open" : `${e.capacity - e.registered} spot${e.capacity - e.registered === 1 ? "" : "s"} left`}</span>
                  </div>
                  <button className="btn" onClick={() => setOpenId(e.id)}>View details</button>
                </article>
              ))}
              {events && !list.length && <Empty title={events.length ? "No events match" : "No upcoming events"}>{events.length ? "Try another search." : "Check back soon."}</Empty>}
            </div>
          </>
        ) : (
          <>
            <header className="page-head"><div><h1>My tickets</h1><p className="sub">Show your QR code at the door to check in.</p></div></header>
            <div className="tickets">
              {tickets.map((t) => {
                const cancelled = t.event.status === "Cancelled";
                return (
                  <article key={t.id} className="ticket">
                    <div className="event-main">
                      <span className="event-title">{t.event.title}
                        <span className={`tag ${cancelled ? "cancelled" : t.status === "waitlisted" ? "draft" : "open"}`}>
                          {cancelled ? "Event cancelled" : t.checked_in ? "Checked in" : t.status === "waitlisted" ? `Waitlist #${t.waitlist_position}`
                            : timing(t.event) === "ended" ? "Ended" : "Confirmed"}
                        </span>
                      </span>
                      <span className="event-sub">{whenLabel(t.event)}{t.event.venue ? ` at ${t.event.venue}` : ""}</span>
                      {t.event.sessions.length > 0 && <details><summary>Agenda</summary><SessionList sessions={t.event.sessions} /></details>}
                    </div>
                    <div className="ticket-side">
                      {t.status === "confirmed" && !cancelled && <><small>Ticket code</small><b className="code">{ticketLabel(t.ticket_code)}</b></>}
                      {t.status === "confirmed" && !cancelled && !t.checked_in && timing(t.event) !== "ended"
                        && <button className="btn small" onClick={() => setQrFor(t)}><QrCode size={14} /> Show QR code</button>}
                      {t.status === "confirmed" && !cancelled && <button className="text-btn" onClick={() => downloadIcs(t.event)}><CalendarPlus size={14} /> Add to calendar</button>}
                      {t.can_cancel && <button className="text-btn danger-text" onClick={() => cancel(t)}>Cancel registration</button>}
                    </div>
                  </article>
                );
              })}
              {!tickets.length && <Empty title="No registrations yet" action={<a className="btn primary" href="#/browse">Browse events</a>}>Events you register for appear here.</Empty>}
            </div>
          </>
        )}
      </main>
      {open && <Details event={open} ticket={mine.get(open.id)} accessCode={invite?.event.id === open.id ? invite.code : ""} onClose={() => setOpenId(null)}
        onDone={async () => { setOpenId(null); setInvite(null); await load(); inbox.refresh(); window.location.hash = "/tickets"; }} />}
      {confirm && <Confirm state={confirm} onClose={() => setConfirm(null)} />}
      {accountOpen && <AccountModal user={user} onClose={() => setAccountOpen(false)} onChanged={onUserChange} onDeleted={onDeleted} />}
      {qrFor && (
        <Modal title="Your ticket" onClose={() => setQrFor(null)}>
          <div className="qr-ticket">
            <b>{qrFor.event.title}</b>
            <span className="muted">{whenLabel(qrFor.event)}</span>
            <TicketQr code={qrFor.ticket_code} size={260} />
            <b className="code">{ticketLabel(qrFor.ticket_code)}</b>
            <p className="muted">Hold this up to the scanner at the door. Turn your screen brightness up if it won&rsquo;t scan. If your phone can&rsquo;t show it, read the code aloud instead.</p>
          </div>
        </Modal>
      )}
    </div>
  );
}

function Details({ event, ticket, accessCode, onClose, onDone }: { event: PublicEvent; ticket?: Ticket; accessCode: string; onClose: () => void; onDone: () => void }) {
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const full = event.registered >= event.capacity;
  const submit = async (form: HTMLFormElement) => {
    const fd = new FormData(form);
    setError(""); setSaving(true);
    try {
      await api(`/public/events/${event.id}/register`, { method: "POST", body: JSON.stringify({ phone: String(fd.get("phone")), notes: String(fd.get("notes")), timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, access_code: accessCode }) });
      onDone();
    } catch (err) { setError(errText(err)); setSaving(false); }
  };
  return (
    <Modal title={event.title} onClose={onClose} wide>
      <EventBanner url={event.banner_url} title={event.title} />
      <dl className="facts">
        <div><dt>When</dt><dd>{whenLabel(event)}</dd></div>
        <div><dt>Where</dt><dd>{event.venue || "To be announced"}</dd></div>
        <div><dt>Host</dt><dd>{event.organizer}</dd></div>
        <div><dt>Entry</dt><dd>{admissionLabel(event)}{event.is_exclusive ? " · by invitation" : ""}</dd></div>
        {event.description && <div><dt>About</dt><dd>{event.description}</dd></div>}
      </dl>
      <EventGallery images={event.gallery} />
      {event.sessions.length > 0 && <><h3 className="cal-picked">Agenda</h3><SessionList sessions={event.sessions} /></>}
      {ticket ? <p className="notice">You're already {ticket.status === "waitlisted" ? "on the waitlist" : "registered"}. See My tickets.</p> : (
        <form onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }}>
          <div className="form-grid register-form">
            <label><span>Phone <span className="hint">optional</span></span><input name="phone" maxLength={40} autoComplete="tel" /></label>
            <label><span>Notes for the organizer <span className="hint">optional</span></span><input name="notes" maxLength={1000} /></label>
          </div>
          {full && <p className="notice">This event is full. You'll join the waitlist and move up automatically when a spot opens.</p>}
          {error && <p className="form-error" role="alert">{error}</p>}
          <div className="modal-actions">
            <button type="button" className="btn" onClick={onClose}>Close</button>
            <button className="btn primary" type="submit" disabled={saving}>{saving ? "Registering…" : full ? "Join waitlist" : "Register"}</button>
          </div>
        </form>
      )}
    </Modal>
  );
}
