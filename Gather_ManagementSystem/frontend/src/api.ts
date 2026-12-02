export type Status = "Draft" | "Upcoming" | "Published" | "Completed" | "Cancelled";
export const STATUSES: Status[] = ["Draft", "Upcoming", "Published", "Completed", "Cancelled"];
export const CATEGORIES = ["Workshop", "Conference", "Seminar", "Community", "Networking", "Concert", "General"];

export type EventItem = {
  id: number; title: string; category: string; description: string; venue: string; venue_id: number | null;
  starts_at: string; ends_at: string | null; capacity: number; status: Status;
  registered: number; checked_in: number; waitlisted: number;
  is_free: boolean; price_cents: number | null; is_exclusive: boolean;
  access_code: string | null; // set while the event is exclusive (organizers only)
  banner_url: string | null; gallery: EventImage[];
};
export type EventImage = { id: string; url: string };
export type VenueBooking = {
  id: number; title: string; status: Status; starts_at: string; ends_at: string | null; capacity: number; registered: number;
};
export type Venue = {
  id: number; name: string; address: string; city: string; capacity: number | null;
  contact_name: string; contact_phone: string; contact_email: string; rental: number | null;
  amenities: string[]; notes: string; active: boolean; created_at: string;
  events: number; upcoming: number; next_booking: VenueBooking | null;
  upcoming_bookings?: VenueBooking[]; earlier_bookings?: VenueBooking[];
};
export type VenueList = { currency: string; venues: Venue[] };
export type VenueState = "available" | "booked" | "too_small";
export type VenueAvailability = {
  currency: string;
  venues: { id: number; name: string; city: string; capacity: number | null; rental: number | null; state: VenueState; conflicts: VenueBooking[] }[];
};
export type Attendee = {
  id: number; event_id: number; full_name: string; email: string; phone: string; notes: string;
  status: "confirmed" | "waitlisted"; ticket_code: string; registered_at: string; checked_in: boolean; checked_in_at: string | null; has_account: boolean;
};
export type Notice = {
  id: number; kind: string; title: string; body: string; event_id: number | null;
  event_starts_at: string | null; event_ends_at: string | null; created_at: string; read: boolean;
};
export type NoticeList = { unread: number; items: Notice[] };
/** "member" is a team member who signed in with a team code (no password, no ticket buying). */
export type User = {
  id: number; full_name: string; email: string; role: "organizer" | "attendee" | "member"; org_name?: string; org_type?: "individual" | "company" | "";
  avatar_url?: string | null; accent?: string; // light customization, every account type
};
export type Session = { id: number; event_id: number; title: string; speaker: string; room: string; starts_at: string; ends_at: string };
export type PublicEvent = {
  id: number; title: string; category: string; description: string; venue: string; venue_address?: string; starts_at: string; ends_at: string | null;
  capacity: number; status: Status; organizer: string; registered: number; waitlisted: number; sessions: Session[];
  is_free: boolean; price_cents: number | null; is_exclusive: boolean; currency: string;
  banner_url: string | null; gallery: EventImage[];
};
export type Ticket = {
  id: number; status: "confirmed" | "waitlisted"; ticket_code: string; checked_in: boolean;
  waitlist_position: number | null; can_cancel: boolean; event: PublicEvent;
};
export type Recommendation = {
  event: PublicEvent; score: number; match: "strong" | "good" | "explore" | "popular";
  reason: string; reasons: string[]; warning: string | null; source: "rules" | "ai";
};
export type RecommendationList = { items: Recommendation[]; ai_available: boolean; ai_used: boolean; cold_start: boolean };
export type AiStatus = { enabled: boolean; model: string | null; provider: string | null };
export type Insight = {
  id: string; kind: string; severity: "high" | "medium" | "low" | "info"; title: string; detail: string;
  event_ids: number[]; fix: { label: string; event_id: number; status: Status } | null; ask: string | null;
};
export type Overview = {
  total_events: number; total_attendees: number; checked_in: number; waitlisted: number; upcoming_events: number;
  insights: Insight[]; events: EventItem[];
};
export type AttendanceState = "present" | "not_arrived" | "no_show" | "waitlisted";
export type AttendanceRow = {
  id: number; full_name: string; email: string; phone: string; ticket_code: string; status: "confirmed" | "waitlisted";
  state: AttendanceState; checked_in: boolean; checked_in_at: string | null; late: boolean; session_ids: number[];
};
export type AttendanceSession = {
  id: number; title: string; speaker: string; room: string; starts_at: string; ends_at: string;
  state: "upcoming" | "live" | "done"; present: number; expected: number; rate: number;
};
export type AttendanceReport = {
  event: { id: number; title: string; status: Status; starts_at: string; ends_at: string | null; capacity: number };
  phase: "before" | "live" | "ended" | "cancelled";
  expected: number; present: number; not_arrived: number; no_shows: number; waitlisted: number; rate: number;
  late: number; on_time: number; untimed: number; first_arrival: string | null; last_arrival: string | null;
  timeline: { at: string; count: number; total: number }[];
  sessions: AttendanceSession[]; roster: AttendanceRow[]; generated_at: string;
};
export type AnalyticsRange = "30d" | "90d" | "365d" | "all";
export type AnalyticsTotals = {
  events: number; by_status: Record<Status, number>; registrations: number; waitlisted: number; events_with_waitlist: number;
  capacity: number; fill_rate: number | null; held_events: number; expected: number; attended: number; no_shows: number;
  show_up_rate: number | null; avg_attendance: number | null; late_rate: number | null; self_service_rate: number | null;
};
export type AnalyticsChange = {
  key: string; label: string; current: number | null; previous: number | null; unit: "points" | "percent"; change: number | null;
};
export type AnalyticsGroup = {
  name: string; events: number; registered: number; waitlisted: number; fill_rate: number | null; held_events: number;
  show_up_rate: number | null; avg_attendance: number | null;
};
export type AnalyticsEventRow = {
  id: number; title: string; category: string; venue: string; status: Status; phase: "before" | "live" | "ended" | "cancelled";
  starts_at: string; capacity: number; registered: number; waitlisted: number; checked_in: number; fill_rate: number | null;
  show_up_rate: number | null; no_shows: number; late: number; sessions: number;
};
export type AnalyticsHighlight = { id: number; title: string; value: number } | null;
export type AnalyticsReport = {
  period: { key: AnalyticsRange; days: number | null; since: string | null; generated_at: string };
  totals: AnalyticsTotals;
  comparison: { label: string; has_previous: boolean; metrics: AnalyticsChange[] } | null;
  signups: { bucket: "day" | "week"; total: number; points: { at: string; count: number; total: number }[]; peak: { at: string; count: number } | null };
  arrivals: { total: number; untimed: number; buckets: { key: string; label: string; count: number; share: number | null }[] };
  categories: AnalyticsGroup[]; venues: AnalyticsGroup[];
  sessions: { id: number; title: string; event_id: number; event_title: string; present: number; expected: number; rate: number }[];
  highlights: { best_filled: AnalyticsHighlight; lowest_show_up: AnalyticsHighlight; most_waitlisted: AnalyticsHighlight };
  notes: { kind: string; text: string; count?: number }[];
  events_total: number; events: AnalyticsEventRow[];
};
export type BudgetHealth = "none" | "ok" | "near" | "over";
export type BudgetTotals = {
  limit: number | null; remaining: number | null; used_percent: number | null; health: BudgetHealth; items: number; awaiting_actual: number;
  planned_expense: number; actual_expense: number; forecast_expense: number; outstanding_expense: number;
  planned_income: number; actual_income: number; forecast_income: number; outstanding_income: number;
  planned_net: number; actual_net: number; forecast_net: number;
};
export type BudgetItem = {
  id: number; kind: "expense" | "income"; category: string; description: string; vendor: string; notes: string;
  planned: number; actual: number | null; difference: number | null; paid: boolean;
};
export type EventBudget = {
  currency: string; event: { id: number; title: string; status: Status; starts_at: string };
  summary: BudgetTotals & { registered: number; cost_per_person: number | null };
  categories: { kind: BudgetItem["kind"]; name: string; planned: number; actual: number; forecast: number; items: number }[];
  items: BudgetItem[];
};
export type BudgetOverview = {
  currency: string;
  totals: Pick<BudgetTotals, "limit" | "remaining" | "planned_expense" | "actual_expense" | "forecast_expense"
    | "planned_income" | "actual_income" | "forecast_income" | "forecast_net"> & { budgeted_events: number; over_budget: number };
  events: (BudgetTotals & { id: number; title: string; status: Status; starts_at: string })[];
};
export type ProposedAction = { id: string; type: string; summary: string; payload: Record<string, unknown> };

export class ApiError extends Error {
  constructor(message: string, public status = 0) { super(message); }
}
/** Fired when the server says the session is over, so the app can return to the sign-in screen. */
export const SIGNED_OUT = "gather:signed-out";

function readableDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : String(d))).join("; ");
  }
  return "Something went wrong. Try again.";
}

export async function api<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      // X-Timezone tells the server which calendar day is "today" for this person.
      headers: { "Content-Type": "application/json", "X-Timezone": userTimezone(), ...(options.headers || {}) },
    });
  } catch {
    throw new ApiError("Can't reach the Gather server. Start the backend (uvicorn app.main:app --reload) and try again.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event(SIGNED_OUT));
    const detail = (data as { detail?: unknown }).detail;
    // No explanation from the server usually means it isn't running (the dev proxy answers for it).
    throw new ApiError(detail === undefined && response.status >= 500
      ? "The Gather server isn't responding. Check that the backend is running, then try again."
      : readableDetail(detail), response.status);
  }
  return data as T;
}

/** Send a picture as the raw request body (the server reads the file's own bytes, so no multipart upload is needed). */
export const sendImage = <T = any>(path: string, image: Blob, method: "PUT" | "POST" = "PUT") =>
  api<T>(path, { method, body: image, headers: { "Content-Type": image.type || "application/octet-stream" } });

/** An amount in the site's currency, e.g. "₱1,500.00". */
export const moneyFormat = (currency: string, amount: number | null) =>
  amount === null ? "—" : new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 2 }).format(amount);

/** "Free" or the entry price, for attendees. */
export const admissionLabel = (e: { is_free: boolean; price_cents: number | null; currency: string }) =>
  e.is_free ? "Free" : e.price_cents ? moneyFormat(e.currency || "PHP", e.price_cents / 100) : "Paid";

export const errText = (err: unknown, fallback = "Something went wrong. Try again.") =>
  err instanceof Error && err.message ? err.message : fallback;

/* ---------- time ---------- */
const pad = (n: number) => String(n).padStart(2, "0");
/** ISO (UTC) -> value for <input type="datetime-local"> in the user's own timezone. */
export const toInput = (iso?: string | null) => {
  if (!iso) return "";
  const d = new Date(iso);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
export const fromInput = (v: string) => new Date(v).toISOString();
/** Midnight today, as a datetime-local value: the earliest date an event can be given. */
export const todayInput = () => {
  const d = new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T00:00`;
};
export const userTimezone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;

const TWO_HOURS = 2 * 3600 * 1000;
type Timed = { starts_at: string; ends_at: string | null };
export const endOf = (e: Timed) => (e.ends_at ? new Date(e.ends_at).getTime() : new Date(e.starts_at).getTime() + TWO_HOURS);
export type Timing = "live" | "upcoming" | "ended";
/** Why attendees can't see this event yet, or null when they can. Mirrors the server's rule. */
export const hiddenReason = (e: Timed & { status: string }, now = Date.now()): string | null => {
  if (e.status === "Draft") return "it is a Draft. Change the status to Upcoming or Published";
  if (e.status === "Cancelled" || e.status === "Completed") return `it is ${e.status.toLowerCase()}`;
  if (new Date(e.starts_at).getTime() <= now) return "its start time has already passed";
  return null;
};

export const timing = (e: Timed, now = Date.now()): Timing =>
  now > endOf(e) ? "ended" : now >= new Date(e.starts_at).getTime() ? "live" : "upcoming";

export const dayParts = (iso: string) => {
  const d = new Date(iso);
  return {
    weekday: d.toLocaleDateString(undefined, { weekday: "short" }),
    day: d.getDate(),
    month: d.toLocaleDateString(undefined, { month: "short" }),
  };
};
export const timeLabel = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
export const dateLabel = (iso: string) => new Date(iso).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" });
export const shortDate = (iso: string) => new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
export const whenLabel = (e: Timed) => {
  const sameDay = e.ends_at && new Date(e.ends_at).toDateString() === new Date(e.starts_at).toDateString();
  const end = !e.ends_at ? "" : sameDay ? ` to ${timeLabel(e.ends_at)}` : ` to ${dateLabel(e.ends_at)}, ${timeLabel(e.ends_at)}`;
  return `${dateLabel(e.starts_at)}, ${timeLabel(e.starts_at)}${end}`;
};
export const ticketLabel = (code: string) => `${code.slice(0, 4)}-${code.slice(4)}`;

export const relative = (e: Timed, now = Date.now()) => {
  const t = timing(e, now);
  if (t === "live") return "Happening now";
  if (t === "ended") return "Ended";
  const start = new Date(e.starts_at);
  const days = Math.round((new Date(start.toDateString()).getTime() - new Date(new Date(now).toDateString()).getTime()) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Tomorrow";
  return `In ${days} days`;
};

export const relativeAgo = (iso: string, now = Date.now()) => {
  const minutes = Math.floor((now - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)} h ago`;
  return shortDate(iso);
};

/* ---------- CSV ---------- */
const safeCell = (v: unknown) => {
  let s = String(v ?? "");
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; // stop spreadsheet formula injection
  return `"${s.replace(/"/g, '""')}"`;
};
export function downloadCsv(filename: string, rows: unknown[][]) {
  const blob = new Blob(["﻿" + rows.map((r) => r.map(safeCell).join(",")).join("\r\n")], { type: "text/csv;charset=utf-8" });
  saveFile(filename, blob);
}

function saveFile(filename: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ---------- calendar file (.ics) ---------- */
export function downloadIcs(e: Timed & { id: number; title: string; venue: string; description: string }) {
  const stamp = (ms: number) => new Date(ms).toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
  const esc = (v: string) => v.replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\r?\n|\r/g, "\\n");
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Gather//Events//EN", "BEGIN:VEVENT",
    `UID:gather-event-${e.id}@gather`, `DTSTAMP:${stamp(Date.now())}`, `DTSTART:${stamp(new Date(e.starts_at).getTime())}`,
    `DTEND:${stamp(endOf(e))}`, `SUMMARY:${esc(e.title)}`, `LOCATION:${esc(e.venue)}`, `DESCRIPTION:${esc(e.description)}`,
    "END:VEVENT", "END:VCALENDAR"];
  saveFile(`${e.title.replace(/[^\w -]+/g, "").trim() || "event"}.ics`, new Blob([lines.join("\r\n")], { type: "text/calendar;charset=utf-8" }));
}
