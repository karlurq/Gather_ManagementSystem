import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ArrowLeft, ArrowRight, Check, ClipboardCheck, ImageIcon, Lightbulb, MapPin, Pencil, Rocket, Sparkles, Ticket, TriangleAlert, Users, CalendarClock,
} from "lucide-react";
import {
  api, CATEGORIES, dayParts, endOf, errText, fromInput, hiddenReason, moneyFormat, STATUSES, timeLabel, todayInput, toInput, userTimezone, whenLabel,
  type EventItem, type Status, type Venue, type VenueAvailability,
} from "./api";
import { applyDraft, draftChanged, emptyDraft, EventMediaEditor } from "./EventMedia";
import { Modal } from "./ui";

/**
 * The event studio: creating or editing an event as five short steps instead of one long form.
 *
 *   1 The idea        name, category, description
 *   2 Time & place    start, end, venue (with live double-booking checks)
 *   3 Seats & access  capacity, free or priced, open or invitation only
 *   4 Look & feel     banner and photos (optional)
 *   5 Review          everything in one place, a preview of the attendee card, then publish or keep as a draft
 *
 * Every field lives in one state object, so moving between steps never loses anything. Nothing is sent to the server
 * until "Save draft", "Publish" or "Save changes"; closing with unsaved work asks first.
 */

type Fields = {
  title: string; category: string; description: string;
  starts: string; ends: string; venue: string; venueId: string;
  capacity: string; free: boolean; price: string; exclusive: boolean; status: Status;
};

const STEPS = [
  { key: "idea", label: "The idea", hint: "Name and story", icon: Lightbulb },
  { key: "when", label: "Time & place", hint: "When and where", icon: CalendarClock },
  { key: "seats", label: "Seats & access", hint: "Capacity and price", icon: Ticket },
  { key: "look", label: "Look & feel", hint: "Banner and photos", icon: ImageIcon },
  { key: "review", label: "Review", hint: "Check and publish", icon: ClipboardCheck },
] as const;
const LAST = STEPS.length - 1;
const OPTIONAL_STEP = 3; // "Look & feel" never blocks anything

const STATUS_HELP: Record<Status, string> = {
  Draft: "Only you can see it. Finish it later.",
  Upcoming: "Open for registration and listed to attendees.",
  Published: "Listed to attendees, same as Upcoming.",
  Completed: "The event is over.",
  Cancelled: "Called off. Attendees are told.",
};

export function EventModal({ event, events, venues, currency, aiEnabled, onClose, onSaved }: {
  events: EventItem[]; venues: Venue[]; currency: string; event: EventItem | null; aiEnabled: boolean;
  onClose: () => void; onSaved: (e: EventItem, wasEdit: boolean, pictureProblems?: string[]) => void;
}) {
  const initial = useMemo<Fields>(() => ({
    title: event?.title ?? "", category: event?.category ?? "Workshop", description: event?.description ?? "",
    starts: toInput(event?.starts_at), ends: toInput(event?.ends_at), venue: event?.venue ?? "", venueId: event?.venue_id ? String(event.venue_id) : "",
    capacity: String(event?.capacity ?? 50), free: event?.is_free ?? true, price: event?.price_cents ? String(event.price_cents / 100) : "",
    exclusive: event?.is_exclusive ?? false, status: event?.status ?? "Upcoming",
  }), [event]);
  const [f, setF] = useState<Fields>(initial);
  const set = <K extends keyof Fields>(key: K, value: Fields[K]) => setF((prev) => ({ ...prev, [key]: value }));
  const [media, setMedia] = useState(emptyDraft);
  const [step, setStep] = useState(0);
  const [visited, setVisited] = useState<number[]>(event ? [0, 1, 2, 3] : [0]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [writing, setWriting] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [avail, setAvail] = useState<VenueAvailability | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const firstRender = useRef(true);

  // Editing a live event keeps every status; a new event (or a draft) just chooses between "publish" and "keep as draft".
  const simpleStatus = !event || event.status === "Draft";
  const dirty = JSON.stringify(f) !== JSON.stringify(initial) || draftChanged(media);

  const chosen = venues.find((v) => String(v.id) === f.venueId) ?? null;
  const choices = venues.filter((v) => v.active || v.id === event?.venue_id);

  // ---- venue availability (asks the server which saved venues are free and big enough for the chosen time) ----
  const asked = useRef(0);
  useEffect(() => {
    const start = new Date(f.starts), end = f.ends ? new Date(f.ends) : null;
    if (!choices.length || !f.starts || isNaN(start.getTime()) || (end && (isNaN(end.getTime()) || end < start))) { setAvail(null); return; }
    const mine = ++asked.current;
    const cap = Number(f.capacity);
    const q = new URLSearchParams({ starts_at: start.toISOString() });
    if (end) q.set("ends_at", end.toISOString());
    if (cap >= 1) q.set("capacity", String(Math.floor(cap)));
    if (event) q.set("exclude_event_id", String(event.id));
    const t = setTimeout(() => {
      api<VenueAvailability>(`/venues/availability?${q}`)
        .then((r) => { if (mine === asked.current) setAvail(r); })
        .catch(() => { if (mine === asked.current) setAvail(null); }); // the server still checks when saving
    }, 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [f.starts, f.ends, f.capacity, choices.length, event?.id]);
  const stateOf = (id: number) => avail?.venues.find((v) => v.id === id);
  const venueLabel = (v: Venue) => {
    const s = stateOf(v.id)?.state;
    return `${v.name}${v.city ? `, ${v.city}` : ""}${v.capacity ? ` · up to ${v.capacity}` : ""}${!v.active ? " (archived)" : ""}${s === "booked" ? " — booked then" : s === "too_small" ? " — too small" : ""}`;
  };
  const picked = chosen ? stateOf(chosen.id) : undefined;
  const clash = (() => {
    const key = (v: string) => v.trim().toLowerCase().replace(/\s+/g, " ");
    if (f.venueId || !key(f.venue) || !f.starts) return null;
    const start = new Date(f.starts).getTime();
    const end = f.ends ? new Date(f.ends).getTime() : start + 2 * 3600 * 1000;
    return events.find((o) => o.id !== event?.id && o.status !== "Cancelled" && o.status !== "Completed"
      && key(o.venue) === key(f.venue) && start < endOf(o) && new Date(o.starts_at).getTime() < end) ?? null;
  })();

  // ---- what each step needs before the event can be saved ----
  const startsOk = !!f.starts && !isNaN(new Date(f.starts).getTime());
  const endsOk = !f.ends || (startsOk && new Date(f.ends) >= new Date(f.starts));
  // Dates before today can't be chosen. A date already saved on the event stays valid until someone changes it,
  // so past events can still be edited. (datetime-local values compare correctly as text.)
  const today = todayInput();
  const isPast = (key: "starts" | "ends") => !!f[key] && f[key] < today && f[key] !== initial[key];
  const pastProblem = isPast("starts") ? "The start date can't be in the past. Choose today or a later date."
    : isPast("ends") ? "The end date can't be in the past. Choose today or a later date." : null;
  // The picker greys out everything before `min`. For an untouched past date, `min` is that date, so the form still submits.
  const startMin = initial.starts && f.starts === initial.starts && initial.starts < today ? initial.starts : today;
  const endMin = f.ends && f.ends === initial.ends && initial.ends < today ? f.starts : f.starts > today ? f.starts : today;
  const cap = Number(f.capacity);
  const minCap = Math.max(1, event?.registered ?? 1);
  const capOk = Number.isInteger(cap) && cap >= minCap && cap <= 100000;
  const priceOk = f.free || f.price.trim() === "" || (Number(f.price) >= 0 && Number.isFinite(Number(f.price)));
  const problems: (string | null)[] = [
    f.title.trim().length >= 2 ? null : "Give the event a name (at least 2 characters).",
    !startsOk ? "Choose when the event starts." : pastProblem ?? (!endsOk ? "The end time must be after the start time." : null),
    !capOk ? `Capacity must be a whole number from ${minCap} to 100000${event?.registered ? ` (${event.registered} already registered)` : ""}.` : !priceOk ? "The ticket price must be zero or more." : null,
    null,
    null,
  ];
  const valid = (i: number) => problems[i] === null;
  const firstBad = problems.findIndex((p, i) => i < OPTIONAL_STEP && p !== null);
  const canDraft = f.title.trim().length >= 2 && startsOk && endsOk && !pastProblem;
  const attention = (i: number) => i === 1 && (picked?.state === "booked" || picked?.state === "too_small");
  const ready = [0, 1, 2].filter(valid).length + (visited.includes(OPTIONAL_STEP) ? 1 : 0);
  const totalToPrepare = 4;
  const reachable = (i: number) => [0, 1, 2].filter((s) => s < i).every(valid);

  // ---- moving around ----
  const go = (i: number) => {
    setError(""); setStep(i); setVisited((v) => (v.includes(i) ? v : [...v, i]));
  };
  useEffect(() => {
    if (firstRender.current) { firstRender.current = false; return; }
    headingRef.current?.focus();
  }, [step]);
  const next = () => {
    if (formRef.current && !formRef.current.reportValidity()) return;
    if (problems[step]) return setError(problems[step]!);
    go(Math.min(step + 1, LAST));
  };
  const requestClose = () => { if (!dirty || saving) onClose(); else setLeaving(true); };

  // ---- the AI description helper ----
  const writeWithAi = async () => {
    if (f.title.trim().length < 2) return setError("Add an event name first so the AI knows what to write about.");
    setError(""); setWriting(true);
    try {
      const r = await api<{ description: string }>("/ai/event-description", {
        method: "POST",
        body: JSON.stringify({
          title: f.title.trim(), category: f.category, venue: chosen ? chosen.name : f.venue,
          notes: f.description.trim(), timezone: userTimezone(), starts_at: startsOk ? fromInput(f.starts) : null,
        }),
      });
      set("description", r.description);
    } catch (err) { setError(errText(err, "The AI couldn't write a description.")); }
    finally { setWriting(false); }
  };

  // ---- saving ----
  const save = async (asDraft: boolean) => {
    if (asDraft ? !canDraft : firstBad !== -1) {
      const at = asDraft ? (f.title.trim().length < 2 ? 0 : 1) : firstBad;
      go(at); return setError(problems[at] ?? "Fill in the highlighted details first.");
    }
    setError(""); setSaving(true);
    try {
      const saved = await api<EventItem>(event ? `/events/${event.id}` : "/events", {
        method: event ? "PUT" : "POST",
        body: JSON.stringify({
          title: f.title, category: f.category, status: asDraft ? "Draft" : f.status,
          venue: chosen ? chosen.name : f.venue, venue_id: chosen ? chosen.id : null,
          description: f.description, starts_at: fromInput(f.starts), ends_at: f.ends ? fromInput(f.ends) : null,
          capacity: cap, is_free: f.free,
          price_cents: f.free || !f.price.trim() ? null : Math.round(Number(f.price) * 100),
          is_exclusive: f.exclusive,
        }),
      });
      // The event is saved at this point. Pictures go up next; a failed picture is reported, never a reason to lose the event.
      const pictures = await applyDraft(saved.id, media);
      onSaved(pictures.event ?? saved, !!event, pictures.problems);
    } catch (err) { setError(errText(err, "Couldn't save the event.")); setSaving(false); }
  };

  const publishLabel = f.status === "Draft" ? "Save draft" : simpleStatus ? "Publish event" : "Save changes";
  const bannerSrc = media.banner?.preview ?? (event?.banner_url && !media.dropBanner ? event.banner_url : null);
  const photoCount = (event?.gallery ?? []).filter((g) => !media.dropPhotos.includes(g.id)).length + media.photos.length;
  const startIso = startsOk ? fromInput(f.starts) : null;
  const endIso = startsOk && f.ends && endsOk ? fromInput(f.ends) : null;
  const hidden = startIso ? hiddenReason({ starts_at: startIso, ends_at: endIso, status: f.status }) : "it has no start time yet";

  // Quick durations under the start time.
  const setDuration = (hours: number) => {
    if (!startsOk) return;
    set("ends", toInput(new Date(new Date(f.starts).getTime() + hours * 3600_000).toISOString()));
  };

  return (
    <Modal title={event ? "Edit event" : "New event"} onClose={requestClose} className="studio">
      <div className="wz">
        {/* ---------- the rail ---------- */}
        <aside className="wz-rail">
          <nav aria-label="Event setup steps">
            <ol className="wz-steps">
              {STEPS.map((s, i) => {
                const done = i === LAST ? false : i === OPTIONAL_STEP ? visited.includes(i) && i !== step : valid(i) && visited.includes(i) && i !== step;
                const warn = attention(i) || (visited.includes(i) && i < OPTIONAL_STEP && !valid(i) && i !== step);
                const Icon = s.icon;
                return (
                  <li key={s.key} className={`${i === step ? "now" : ""} ${done ? "done" : ""} ${warn ? "warn" : ""}`}>
                    <button type="button" disabled={!reachable(i)} aria-current={i === step ? "step" : undefined} onClick={() => go(i)}>
                      <span className="wz-node" aria-hidden="true">{done ? <Check size={15} strokeWidth={3} /> : warn ? <TriangleAlert size={14} /> : <Icon size={15} />}</span>
                      <span className="wz-name"><b>{s.label}</b><small>{i === OPTIONAL_STEP ? "Optional" : s.hint}</small></span>
                      <span className="sr-only">{done ? ", done" : warn ? ", needs attention" : ""}</span>
                    </button>
                  </li>
                );
              })}
            </ol>
          </nav>
          <div className="wz-meter" role="group" aria-label="Setup progress">
            <svg viewBox="0 0 64 64" aria-hidden="true">
              <circle className="track" cx="32" cy="32" r="26" />
              <circle className="arc" cx="32" cy="32" r="26" strokeDasharray={`${(ready / totalToPrepare) * 163.4} 163.4`} />
            </svg>
            <div><b>{ready} of {totalToPrepare} ready</b>
              <small>{simpleStatus ? "A draft only needs a name and a start time." : "Changes apply when you save."}</small></div>
          </div>
        </aside>

        {/* ---------- the step ---------- */}
        <form ref={formRef} className="wz-main" noValidate={false}
          onSubmit={(e) => { e.preventDefault(); if (step < LAST) next(); else void save(false); }}>
          <div className="wz-scroll">
            <p className="wz-eyebrow">Step {step + 1} of {STEPS.length}</p>
            <h3 className="wz-title" tabIndex={-1} ref={headingRef}>{[
              "What is your event about?", "When and where will it happen?", "Who can come, and what does it cost?", "Make it look the part", "Review and publish",
            ][step]}</h3>

            {step === 0 && (
              <div className="form-grid">
                <label className="span2">Event name
                  <input autoFocus required minLength={2} maxLength={180} value={f.title} onChange={(e) => set("title", e.target.value)} placeholder="Clay hand-building workshop" />
                </label>
                <div className="span2 field-block">
                  <span className="wz-label">Category</span>
                  <div className="wz-chips" role="radiogroup" aria-label="Category">
                    {Array.from(new Set([...(event ? [event.category] : []), ...CATEGORIES])).map((c) => (
                      <button type="button" key={c} role="radio" aria-checked={f.category === c} className={f.category === c ? "on" : ""} onClick={() => set("category", c)}>{c}</button>
                    ))}
                  </div>
                </div>
                <div className="span2 field-block">
                  <div className="label-row">
                    <label htmlFor="wz-desc">Description <span className="hint">optional</span></label>
                    <button type="button" className="text-btn" disabled={writing || !aiEnabled}
                      title={aiEnabled ? "" : "Add an AI key to backend/.env to turn this on"} onClick={() => void writeWithAi()}>
                      <Sparkles size={14} /> {writing ? "Writing…" : f.description.trim() ? "Improve with AI" : "Write with AI"}
                    </button>
                  </div>
                  <textarea id="wz-desc" rows={6} value={f.description} onChange={(e) => set("description", e.target.value)} maxLength={5000}
                    placeholder="What will people do, and what will they take away?" />
                  <span className="hint wz-count">{f.description.length} / 5000</span>
                </div>
              </div>
            )}

            {step === 1 && (
              <div className="form-grid">
                <label>Starts
                  <input type="datetime-local" required value={f.starts} min={startMin} onChange={(e) => set("starts", e.target.value)} />
                </label>
                <label><span>Ends <span className="hint">optional</span></span>
                  <input type="datetime-local" value={f.ends} min={endMin} onChange={(e) => set("ends", e.target.value)} />
                </label>
                <div className="span2 wz-quick" aria-label="Quick duration">
                  <span>Lasts</span>
                  {[1, 2, 3, 4, 8].map((h) => (
                    <button type="button" key={h} disabled={!startsOk} onClick={() => setDuration(h)}>{h} h</button>
                  ))}
                  {f.ends && <button type="button" className="clear" onClick={() => set("ends", "")}>No end time</button>}
                </div>
                <label className="span2">Venue
                  {choices.length > 0 && (
                    <select value={f.venueId} onChange={(e) => set("venueId", e.target.value)} aria-label="Venue">
                      <option value="">Type a place instead</option>
                      {choices.map((v) => <option key={v.id} value={v.id}>{venueLabel(v)}</option>)}
                    </select>
                  )}
                  {!chosen && (
                    <input maxLength={180} value={f.venue} onChange={(e) => set("venue", e.target.value)}
                      placeholder="Room, address, or meeting link" aria-label={choices.length ? "Place" : "Venue"} />
                  )}
                  {!choices.length && <span className="hint">Save venues on the Venues page to reuse them and avoid double bookings.</span>}
                </label>
                {pastProblem && <p className="span2 notice" role="alert">{pastProblem}</p>}
                {chosen && (
                  <p className="span2 hint" role="status">
                    {[chosen.address, chosen.city].filter(Boolean).join(", ") || "No address saved"}
                    {chosen.capacity ? ` · holds ${chosen.capacity}` : ""}
                    {chosen.rental ? ` · rental ${moneyFormat(currency, chosen.rental)}` : ""}
                  </p>
                )}
                {picked?.state === "booked" && (
                  <p className="span2 notice" role="status">
                    {chosen?.name} is already booked for “{picked.conflicts[0].title}” at that time. Pick another time or venue; saving will be refused.
                  </p>
                )}
                {picked?.state === "too_small" && (
                  <p className="span2 notice" role="status">{chosen?.name} holds {chosen?.capacity} people, fewer than this event's capacity. Lower the capacity or pick a bigger venue.</p>
                )}
                {clash && <p className="span2 notice" role="status">“{clash.title}” is already booked at this venue during that time. You can still save, but check the schedule.</p>}
              </div>
            )}

            {step === 2 && (
              <div className="form-grid">
                <label>Capacity
                  <input type="number" required min={minCap} max={100000} value={f.capacity} onChange={(e) => set("capacity", e.target.value)} inputMode="numeric" />
                  <span className="hint">{event?.registered ? `${event.registered} already registered. ` : ""}People beyond this join a waitlist.</span>
                </label>
                <div className="wz-capnote" aria-hidden="true"><Users size={18} /><span>Tip: set it to what the room can hold, not what you hope for.</span></div>
                <fieldset className="span2 admission">
                  <legend>Admission</legend>
                  <label className={`switch ${f.free ? "on" : ""}`}>
                    <input type="checkbox" checked={f.free} onChange={(e) => set("free", e.target.checked)} />
                    <span><b>Free event</b><small>{f.free ? "Nobody pays to join." : "Attendees see the price below. Gather doesn't take payments, so you collect them yourself."}</small></span>
                  </label>
                  {!f.free && (
                    <label className="price-field">Ticket price <span className="hint">in {currency}, optional</span>
                      <input type="number" min={0} step="0.01" inputMode="decimal" placeholder="500" value={f.price} onChange={(e) => set("price", e.target.value)} />
                    </label>
                  )}
                  <label className={`switch ${f.exclusive ? "on" : ""}`}>
                    <input type="checkbox" checked={f.exclusive} onChange={(e) => set("exclusive", e.target.checked)} />
                    <span><b>Exclusive (invitation only)</b>
                      <small>{f.exclusive
                        ? event?.is_exclusive ? "Joiners need the invitation code or QR code. Find them on the event after saving."
                          : "Hidden from the public list. Gather makes an invitation code and QR code when you save; only people who enter or scan it can join."
                        : "Shown to everyone on the Events page."}</small></span>
                  </label>
                </fieldset>
              </div>
            )}

            {step === 3 && (
              <div className="form-grid">
                <p className="span2 hint wz-lead">A banner and a few photos make an event look trustworthy. You can skip this and add them later from Edit.</p>
                <EventMediaEditor event={event} draft={media} onChange={setMedia} />
              </div>
            )}

            {step === 4 && (
              <div className="wz-review">
                <div className="wz-review-grid">
                  <div className="wz-sections">
                    <Section title="The idea" onEdit={() => go(0)} bad={problems[0]}>
                      <dl><dt>Name</dt><dd>{f.title.trim() || "—"}</dd><dt>Category</dt><dd>{f.category}</dd>
                        <dt>Description</dt><dd className="clip">{f.description.trim() || <i>None yet</i>}</dd></dl>
                    </Section>
                    <Section title="Time & place" onEdit={() => go(1)} bad={problems[1]}>
                      <dl><dt>When</dt><dd>{startIso ? whenLabel({ starts_at: startIso, ends_at: endIso }) : "—"}</dd>
                        <dt>Where</dt><dd>{chosen ? chosen.name : f.venue.trim() || <i>Not set</i>}</dd></dl>
                    </Section>
                    <Section title="Seats & access" onEdit={() => go(2)} bad={problems[2]}>
                      <dl><dt>Capacity</dt><dd>{capOk ? `${cap} people` : "—"}</dd>
                        <dt>Price</dt><dd>{f.free ? "Free" : f.price.trim() ? moneyFormat(currency, Number(f.price)) : "Paid (no price shown)"}</dd>
                        <dt>Access</dt><dd>{f.exclusive ? "Invitation only" : "Open to everyone"}</dd></dl>
                    </Section>
                    <Section title="Look & feel" onEdit={() => go(3)}>
                      <dl><dt>Banner</dt><dd>{bannerSrc ? "Added" : <i>None</i>}</dd><dt>Photos</dt><dd>{photoCount ? `${photoCount} added` : <i>None</i>}</dd></dl>
                    </Section>
                  </div>

                  <div className="wz-side">
                    <div className="wz-preview" aria-label="How attendees will see this event">
                      <span className="wz-preview-tag">Attendee preview</span>
                      <div className={`wz-preview-banner ${bannerSrc ? "" : "none"}`} style={bannerSrc ? { backgroundImage: `url("${bannerSrc}")` } : undefined} />
                      <div className="wz-preview-body">
                        {startIso && <div className="wz-preview-date"><b>{dayParts(startIso).day}</b><small>{dayParts(startIso).month}</small></div>}
                        <div>
                          <b className="wz-preview-title">{f.title.trim() || "Your event name"}</b>
                          <small>{startIso ? `${dayParts(startIso).weekday}, ${timeLabel(startIso)}` : "Time not set"}</small>
                          <small><MapPin size={12} aria-hidden="true" /> {chosen ? chosen.name : f.venue.trim() || "Venue not set"}</small>
                        </div>
                      </div>
                      <div className="wz-preview-foot"><span>{f.free ? "Free" : f.price.trim() ? moneyFormat(currency, Number(f.price)) : "Paid"}</span><span>{f.exclusive ? "Invitation only" : `${capOk ? cap : "—"} seats`}</span></div>
                    </div>

                    <fieldset className="wz-visibility">
                      <legend>Visibility</legend>
                      {simpleStatus ? (
                        <div className="wz-cards" role="radiogroup" aria-label="Visibility">
                          {([["Upcoming", "Publish now", Rocket], ["Draft", "Keep as draft", Pencil]] as const).map(([value, label, Icon]) => (
                            <button type="button" key={value} role="radio" aria-checked={(value === "Draft") === (f.status === "Draft")}
                              className={(value === "Draft") === (f.status === "Draft") ? "on" : ""} onClick={() => set("status", value)}>
                              <Icon size={17} aria-hidden="true" /><b>{label}</b><small>{STATUS_HELP[value]}</small>
                            </button>
                          ))}
                        </div>
                      ) : (
                        <label className="wz-status">Status
                          <select value={f.status} onChange={(e) => set("status", e.target.value as Status)}>
                            {STATUSES.map((s) => <option key={s}>{s}</option>)}
                          </select>
                          <span className="hint">{STATUS_HELP[f.status]}</span>
                        </label>
                      )}
                    </fieldset>
                  </div>
                </div>

                <ul className="wz-checks" aria-label="Before you publish">
                  <Check1 ok={!!f.title.trim() && startsOk && capOk && endsOk && !pastProblem} text="Name, time and capacity are set" />
                  <Check1 ok={!hidden} warn text={f.status === "Draft" ? "Saved as a draft: attendees can't see it until you publish"
                    : hidden ? `Attendees won't see it yet: ${hidden}` : "Attendees will be able to find it"} />
                  <Check1 ok={!!(chosen || f.venue.trim())} text="Has a venue" warn />
                  <Check1 ok={f.description.trim().length >= 40} text="Has a description that explains the event" warn />
                  <Check1 ok={!!bannerSrc} text="Has a banner picture" warn />
                  {picked?.state === "booked" && <Check1 ok={false} text="The chosen venue is booked then, so saving will be refused" />}
                </ul>
              </div>
            )}
          </div>

          {error && <p className="form-error wz-error" role="alert">{error}</p>}

          {/* ---------- footer ---------- */}
          {leaving ? (
            <footer className="wz-foot leaving" role="alertdialog" aria-label="Unsaved changes">
              <span><b>Leave without saving?</b> What you entered here will be lost.</span>
              <div>
                <button type="button" className="btn" onClick={() => setLeaving(false)}>Keep editing</button>
                {simpleStatus && canDraft && <button type="button" className="btn" disabled={saving} onClick={() => void save(true)}>Save as draft</button>}
                <button type="button" className="btn primary danger" onClick={onClose}>Discard</button>
              </div>
            </footer>
          ) : (
            <footer className="wz-foot">
              <button type="button" className="btn ghost" onClick={requestClose}>Cancel</button>
              <span className="wz-spacer" />
              {step > 0 && <button type="button" className="btn" onClick={() => go(step - 1)}><ArrowLeft size={15} /> Back</button>}
              {simpleStatus && step < LAST && (
                <button type="button" className="btn" disabled={saving || !canDraft} onClick={() => void save(true)}
                  title={canDraft ? "Keeps everything so far, hidden from attendees" : "A draft needs a name and a start time"}>
                  {saving ? "Saving…" : "Save draft"}
                </button>
              )}
              {step < LAST
                ? <button type="submit" className="btn primary">{step === OPTIONAL_STEP && !bannerSrc && !photoCount ? "Skip for now" : "Next"} <ArrowRight size={15} /></button>
                : <button type="submit" className="btn primary" disabled={saving}>
                    {saving ? (media.banner || media.photos.length ? "Saving and uploading…" : "Saving…") : publishLabel}
                  </button>}
            </footer>
          )}
        </form>
      </div>
    </Modal>
  );
}

function Section({ title, onEdit, bad, children }: { title: string; onEdit: () => void; bad?: string | null; children: ReactNode }) {
  return (
    <div className={`wz-sec ${bad ? "bad" : ""}`}>
      <header><h4>{title}</h4><button type="button" className="text-btn" onClick={onEdit}><Pencil size={13} /> Edit</button></header>
      {children}
      {bad && <p className="wz-sec-bad" role="alert"><TriangleAlert size={14} /> {bad}</p>}
    </div>
  );
}

function Check1({ ok, text, warn }: { ok: boolean; text: string; warn?: boolean }) {
  return (
    <li className={ok ? "ok" : warn ? "soft" : "bad"}>
      <span aria-hidden="true">{ok ? <Check size={13} strokeWidth={3} /> : <TriangleAlert size={13} />}</span>
      {text}<span className="sr-only">{ok ? " (done)" : warn ? " (suggestion)" : " (needs fixing)"}</span>
    </li>
  );
}
