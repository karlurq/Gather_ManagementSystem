import { useCallback, useEffect, useMemo, useState } from "react";
import { Bell, Building2, Pencil, CalendarCheck, CalendarDays, CalendarRange, ChartNoAxesColumn, ClipboardList, LogOut, Menu, Sparkles, UserCheck, Users, Wallet, X } from "lucide-react";
import { api, ApiError, errText, hiddenReason, SIGNED_OUT, type AiStatus, type Attendee, type EventItem, type Overview, type User, type Venue, type VenueList } from "./api";
import { Auth, type AuthMode } from "./Auth";
import { Landing } from "./Landing";
import { burst, Logo, Splash } from "./brand";
import { Participant } from "./Participant";
import { Schedule } from "./Schedule";
import { Attendance } from "./Attendance";
import { Budget } from "./Budget";
import { Venues } from "./Venues";
import { TeamPage } from "./Team";
import { TeamPortal } from "./TeamPortal";
import { Assistant, CHAT_PREFIX } from "./Assistant";
import { AttendeeModal, EventModal } from "./forms";
import { Events, EventDrawer, People, Today, type Ctx } from "./pages";
import { Analytics } from "./Analytics";
import { OrganizationModal } from "./Organization";
import { AccountButton, AccountModal } from "./Account";
import { applyAccent } from "./accent";
import { ThemeToggle } from "./ThemeToggle";
import { Confirm, type ConfirmState } from "./ui";
import { badgeText, BellLink, isMemberNotice, Notifications, useNotifications } from "./Notifications";

const NAV = [
  { id: "today", label: "Today", icon: CalendarCheck },
  { id: "notifications", label: "Notifications", icon: Bell },
  { id: "events", label: "Events", icon: CalendarDays },
  { id: "team", label: "Team & roles", icon: ClipboardList },
  { id: "venues", label: "Venues", icon: Building2 },
  { id: "schedule", label: "Schedule", icon: CalendarRange },
  { id: "people", label: "People", icon: Users },
  { id: "attendance", label: "Attendance", icon: UserCheck },
  { id: "budget", label: "Budget", icon: Wallet },
  { id: "reports", label: "Reports", icon: ChartNoAxesColumn },
  { id: "assistant", label: "Assistant", icon: Sparkles },
] as const;
type Page = (typeof NAV)[number]["id"];
const pageFromHash = (): Page => {
  const h = window.location.hash.replace(/^#\/?/, "");
  return (NAV.find((n) => n.id === h)?.id ?? "today") as Page;
};

/** Signed-out routes: "" shows the landing page, #/signin and #/signup/... show the sign-in screen. */
type AuthRoute = { mode: AuthMode; role: User["role"] } | null;
const authRoute = (hash: string): AuthRoute => {
  const p = hash.replace(/^#\/?/, "");
  if (p === "signup" || p === "signup/attendee") return { mode: "register", role: "attendee" };
  if (p === "signup/organizer") return { mode: "register", role: "organizer" };
  if (p === "signin") return { mode: "login", role: "attendee" };
  if (p === "team") return { mode: "team", role: "attendee" };  // team sign-in with a code (also the link in invitation emails)
  // any other app path (a bookmarked #/today, say) means "sign in first"
  if (hash.startsWith("#/") && p !== "") return { mode: "login", role: "attendee" };
  return null;
};
function useHash() {
  const [hash, setHash] = useState(() => window.location.hash);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

type Toast = { text: string; tone: "ok" | "error" } | null;

const clearChats = () => {
  try { Object.keys(sessionStorage).filter((k) => k.startsWith(CHAT_PREFIX)).forEach((k) => sessionStorage.removeItem(k)); }
  catch { /* storage unavailable */ }
};

/** Decides what to show: sign-in, the attendee portal, or the organizer app. */
export default function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const hash = useHash();
  const check = useCallback(async () => {
    setError("");
    try { setUser(await api<User>("/auth/me")); }
    catch (err) {
      if (err instanceof ApiError && err.status === 401) setUser(null);
      else setError(errText(err));
    }
  }, []);
  useEffect(() => { check(); }, [check]);
  useEffect(() => { applyAccent(user ? user.accent : ""); }, [user]); // each account's own accent colour
  useEffect(() => {
    const onOut = () => { setUser((u) => { if (u) setNotice("Your session ended. Sign in again."); return null; }); };
    window.addEventListener(SIGNED_OUT, onOut);
    return () => window.removeEventListener(SIGNED_OUT, onOut);
  }, []);
  const signOut = async () => {
    try { await api("/auth/logout", { method: "POST" }); }
    catch (err) { return window.alert(errText(err, "Couldn't sign out. Try again.")); }
    clearChats(); setNotice(""); window.location.hash = ""; setUser(null);
  };

  if (user === undefined) return (
    <Splash>
      {error ? <><p className="form-error" role="alert">{error}</p><button className="btn" onClick={check}>Try again</button></> : undefined}
    </Splash>
  );
  if (!user) {
    const route = authRoute(hash) ?? (notice ? { mode: "login" as const, role: "attendee" as const } : null);
    if (!route) return <Landing />;
    return <Auth key={`${route.mode}-${route.role}`} mode={route.mode} initialRole={route.role} notice={notice} onSignedIn={(u) => { setNotice(""); window.location.hash = ""; setUser(u); }} />;
  }
  const onDeleted = () => { clearChats(); setNotice("Your account was deleted."); window.location.hash = ""; setUser(null); };
  if (user.role === "member") return <TeamPortal key={user.id} user={user} onSignOut={signOut} onUserChange={setUser} onDeleted={onDeleted} />;
  if (user.role === "attendee") return <Participant key={user.id} user={user} onSignOut={signOut} onUserChange={setUser} onDeleted={onDeleted} />;
  return <Organizer key={user.id} user={user} onSignOut={signOut} onUserChange={setUser} onDeleted={onDeleted} />;
}

function Organizer({ user, onSignOut, onUserChange, onDeleted }: { user: User; onSignOut: () => void; onUserChange: (u: User) => void; onDeleted: () => void }) {
  const [orgModal, setOrgModal] = useState(false);
  const [accountModal, setAccountModal] = useState(false);
  const [page, setPage] = useState<Page>(pageFromHash);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [attendees, setAttendees] = useState<Attendee[]>([]);
  const [venues, setVenues] = useState<Venue[]>([]);
  const [currency, setCurrency] = useState("PHP");
  const [overview, setOverview] = useState<Overview | null>(null);
  const [ai, setAi] = useState<AiStatus | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [toast, setToast] = useState<Toast>(null);
  const [menu, setMenu] = useState(false);
  const [openId, setOpenId] = useState<number | null>(null);
  const [eventModal, setEventModal] = useState<{ event: EventItem | null } | null>(null);
  const [attendeeModal, setAttendeeModal] = useState<{ eventId?: number; attendee?: Attendee } | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [seed, setSeed] = useState<{ text: string; n: number } | null>(null);
  const [monitorId, setMonitorId] = useState<number | null>(null); // which event the Attendance page opens on
  const [budgetId, setBudgetId] = useState<number | null>(null); // which event the Budget page opens on (null = all)

  const [teamId, setTeamId] = useState<number | null>(null); // which event the Team page opens on

  const say = useCallback((text: string, tone: "ok" | "error" = "ok") => setToast({ text, tone }), []);
  useEffect(() => { if (!toast) return; const t = setTimeout(() => setToast(null), toast.tone === "error" ? 6000 : 3500); return () => clearTimeout(t); }, [toast]);

  const load = useCallback(async () => {
    try {
      const [o, e, a, v] = await Promise.all([api<Overview>("/dashboard"), api<EventItem[]>("/events"), api<Attendee[]>("/attendees"), api<VenueList>("/venues")]);
      setOverview(o); setEvents(e); setAttendees(a); setVenues(v.venues); setCurrency(v.currency); setLoadError("");
    } catch (err) { setLoadError(errText(err)); }
    finally { setLoaded(true); }
  }, []);
  useEffect(() => { load(); api("/ai/status").then(setAi).catch(() => setAi({ enabled: false, model: null, provider: null })); }, [load]);
  const inbox = useNotifications(load); // new sign-ups and cancellations refresh the lists too
  const { refresh: refreshInbox } = inbox;

  useEffect(() => {
    const onHash = () => { setPage(pageFromHash()); setMenu(false); };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const go = useCallback((p: string) => { window.location.hash = `/${p}`; setOpenId(null); }, []);
  // Leaving the Budget page forgets the event, so the menu link opens the summary of all events.
  useEffect(() => { if (page !== "budget") setBudgetId(null); }, [page]);
  useEffect(() => { if (page !== "team") setTeamId(null); }, [page]);
  useEffect(() => { document.title = `${NAV.find((n) => n.id === page)?.label ?? "Gather"} · Gather`; }, [page]);

  const attempt = async (fn: () => Promise<unknown>, ok?: string) => {
    try { await fn(); if (ok) say(ok); await load(); refreshInbox(); }
    catch (err) { say(errText(err), "error"); }
  };

  const ctx: Ctx = useMemo(() => ({
    events, attendees, overview, loaded, go,
    openEvent: (id) => setOpenId(id),
    newEvent: () => setEventModal({ event: null }),
    editEvent: (e) => setEventModal({ event: e }),
    deleteEvent: (e) => setConfirm({
      title: "Delete this event?", confirm: "Delete event", danger: true,
      body: `“${e.title}”, its ${e.registered} registration${e.registered === 1 ? "" : "s"}, its budget and its team plan will be permanently deleted.`,
      run: async () => { await attempt(() => api(`/events/${e.id}`, { method: "DELETE" }), "Event deleted."); setOpenId(null); },
    }),
    addAttendee: (eventId) => setAttendeeModal({ eventId }),
    editAttendee: (attendee) => setAttendeeModal({ attendee }),
    reload: load,
    say,
    toggleCheckIn: (a) => attempt(() => api(`/attendees/${a.id}/attendance`, { method: "PATCH" })),
    removeAttendee: (a) => setConfirm({
      title: "Remove this person?", confirm: "Remove", danger: true,
      body: `${a.full_name} will be removed from the event.${a.status === "confirmed" ? " The next person on the waitlist, if any, gets the spot." : ""}`,
      run: () => attempt(() => api(`/attendees/${a.id}`, { method: "DELETE" }), "Removed."),
    }),
    setStatus: (id, status) => attempt(() => api(`/events/${id}`, { method: "PATCH", body: JSON.stringify({ status }) }), `Marked ${status.toLowerCase()}.`),
    ask: (text) => { setSeed({ text, n: Date.now() }); go("assistant"); },
    monitorId,
    monitor: (id) => { setMonitorId(id); go("attendance"); },
    budgetId,
    budget: (id) => { setBudgetId(id); go("budget"); },
    venues, currency,
    teamId,
    team: (id) => { setTeamId(id); go("team"); },
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [events, attendees, overview, loaded, go, monitorId, budgetId, venues, currency, teamId]);

  const open = events.find((e) => e.id === openId) ?? null;
  const urgent = overview?.insights.filter((i) => i.severity !== "info").length ?? 0;

  return (
    <div className="shell">
      <a className="skip" href="#main">Skip to content</a>
      <aside className={`side ${menu ? "show" : ""}`}>
        <div className="brand"><Logo tone="on-dark" /><ThemeToggle /><button className="icon-btn only-mobile" onClick={() => setMenu(false)} aria-label="Close menu"><X size={18} /></button></div>
        <nav aria-label="Main">
          {NAV.map(({ id, label, icon: Icon }) => (
            <a key={id} href={`#/${id}`} className={page === id ? "on" : ""} aria-current={page === id ? "page" : undefined}>
              <Icon size={18} /> {label}
              {id === "today" && urgent > 0 && <em className="badge" aria-label={`${urgent} to deal with`}>{urgent}</em>}
              {id === "notifications" && inbox.unread > 0 && <em className="badge" aria-label={`${inbox.unread} unread`}>{badgeText(inbox.unread)}</em>}
            </a>
          ))}
        </nav>
        <div className="account">
          <AccountButton user={user} onClick={() => setAccountModal(true)} />
          <span className="who"><b>{user.org_name || user.full_name}</b><small>{user.org_type === "company" ? `${user.full_name} · ` : ""}{user.email}</small></span>
          <button className="icon-btn" onClick={() => setOrgModal(true)} aria-label="Organization settings" title="Organization settings"><Pencil size={16} /></button>
          <button className="icon-btn" onClick={onSignOut} aria-label="Sign out" title="Sign out"><LogOut size={16} /></button>
        </div>
        <div className="side-foot" title={ai?.model ?? ""}>
          <span className={`dot ${ai?.enabled ? "on" : ""}`} />
          {ai === null ? "Checking AI…" : ai.enabled ? "Assistant connected" : "Assistant not set up"}
        </div>
      </aside>
      {menu && <div className="scrim" onClick={() => setMenu(false)} />}

      <main id="main" className="main">
        <div className="mobile-bar"><button className="icon-btn" onClick={() => setMenu(true)} aria-label="Open menu"><Menu size={20} /></button><Logo tone="on-dark" size={26} /><ThemeToggle /><BellLink unread={inbox.unread} /></div>
        {loadError && (
          <div className="banner" role="alert"><span>{loadError}</span><button className="btn small" onClick={load}>Try again</button></div>
        )}
        <div className="content">
          <div className="page-anim" key={page}>
          {page === "today" && <Today ctx={ctx} />}
          {page === "notifications" && (
            <Notifications inbox={inbox} target={(n) => {
              if (isMemberNotice(n.kind)) return null;  // organizers assign duties; they never receive them
              if (n.kind === "team_joined" || n.kind === "team_left") return { label: "Open people", go: () => go("team") };
              if (!events.some((x) => x.id === n.event_id)) return null;
              return /^(duty|task|team)_/.test(n.kind) ? { label: "Open team plan", go: () => ctx.team(n.event_id!) }
                : { label: "Open event", go: () => setOpenId(n.event_id) };
            }} />
          )}
          {page === "events" && <Events ctx={ctx} />}
          {page === "team" && <TeamPage ctx={ctx} />}
          {page === "venues" && <Venues ctx={ctx} />}
          {page === "schedule" && <Schedule ctx={ctx} />}
          {page === "people" && <People ctx={ctx} />}
          {page === "attendance" && <Attendance ctx={ctx} />}
          {page === "budget" && <Budget ctx={ctx} />}
          {page === "reports" && <Analytics ctx={ctx} />}
          {page === "assistant" && (
            <Assistant userId={user.id} ai={ai} events={events} seed={seed} onSeedUsed={() => setSeed(null)} onApplied={(m) => { say(m); load(); refreshInbox(); }} />
          )}
          </div>
        </div>
      </main>

      {open && <EventDrawer event={open} ctx={ctx} onClose={() => setOpenId(null)} />}
      {eventModal && (
        <EventModal events={events} venues={venues} currency={currency} event={eventModal.event} aiEnabled={!!ai?.enabled} onClose={() => setEventModal(null)}
          onSaved={(e, edited, pictureProblems) => { setEventModal(null); const why = hiddenReason(e);
            if (pictureProblems?.length) say(`${edited ? "Changes saved" : `Created “${e.title}”`}, but not every picture made it. ${pictureProblems.join(" ")} Open Edit to try again.`, "error");
            else say((edited ? "Changes saved." : `Created “${e.title}”.`) + (why ? ` Attendees can't see it yet: ${why}.` : " Attendees can see it now."), why ? "error" : "ok"); load(); refreshInbox(); if (!edited) { setOpenId(e.id); burst(window.innerWidth / 2, window.innerHeight / 3); } }} />
      )}
      {attendeeModal && (
        <AttendeeModal events={events} eventId={attendeeModal.eventId} attendee={attendeeModal.attendee} onClose={() => setAttendeeModal(null)}
          onSaved={(message) => { setAttendeeModal(null); say(message); load(); }} />
      )}
      {confirm && <Confirm state={confirm} onClose={() => setConfirm(null)} />}
      {accountModal && <AccountModal user={user} onClose={() => setAccountModal(false)} onChanged={onUserChange} onDeleted={onDeleted} />}
      {orgModal && <OrganizationModal user={user} onClose={() => setOrgModal(false)} onSaved={(u) => { setOrgModal(false); onUserChange(u); say("Organization saved."); load(); }} />}
      {toast && <div className={`toast ${toast.tone}`} role={toast.tone === "error" ? "alert" : "status"}>{toast.text}<button onClick={() => setToast(null)} aria-label="Dismiss"><X size={14} /></button></div>}
    </div>
  );
}
