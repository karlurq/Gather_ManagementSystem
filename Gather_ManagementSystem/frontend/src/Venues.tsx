import { useEffect, useState } from "react";
import { Archive, ArchiveRestore, Building2, Download, Pencil, Plus, Search, Trash2 } from "lucide-react";
import {
  api, downloadCsv, errText, fromInput, moneyFormat, shortDate, timeLabel,
  type Venue, type VenueAvailability, type VenueBooking,
} from "./api";
import { Confirm, Empty, Modal, type ConfirmState } from "./ui";
import type { Ctx } from "./pages";

const SUGGESTED_AMENITIES = ["Wi-Fi", "Projector", "Sound system", "Stage", "Parking", "Air conditioning", "Wheelchair access", "Catering kitchen"];

/** What the form sends for an existing venue (used to archive or restore without retyping anything). */
const payloadOf = (v: Venue, over: Partial<Venue> = {}) => {
  const m = { ...v, ...over };
  return {
    name: m.name, address: m.address, city: m.city, capacity: m.capacity, rental: m.rental, amenities: m.amenities,
    contact_name: m.contact_name, contact_phone: m.contact_phone, contact_email: m.contact_email, notes: m.notes, active: m.active,
  };
};

const place = (v: { address: string; city: string }) => [v.address, v.city].filter(Boolean).join(", ");

function VenueModal({ venue, onClose, onSaved, currency }: {
  venue: Venue | null; currency: string; onClose: () => void; onSaved: (message: string) => void;
}) {
  const [amenities, setAmenities] = useState((venue?.amenities ?? []).join(", "));
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const has = (a: string) => amenities.split(",").some((x) => x.trim().toLowerCase() === a.toLowerCase());
  const toggle = (a: string) => setAmenities(
    has(a) ? amenities.split(",").filter((x) => x.trim().toLowerCase() !== a.toLowerCase()).map((x) => x.trim()).filter(Boolean).join(", ")
      : [...amenities.split(",").map((x) => x.trim()).filter(Boolean), a].join(", "));

  const submit = async (form: HTMLFormElement) => {
    const fd = new FormData(form);
    const text = (k: string) => String(fd.get(k) ?? "");
    const cap = text("capacity").trim(), rental = text("rental").trim();
    setError(""); setSaving(true);
    try {
      await api<{ venue: Venue }>(venue ? `/venues/${venue.id}` : "/venues", {
        method: venue ? "PUT" : "POST",
        body: JSON.stringify({
          name: text("name"), address: text("address"), city: text("city"), capacity: cap === "" ? null : Number(cap),
          rental: rental === "" ? null : rental, amenities: amenities.split(","), notes: text("notes"),
          contact_name: text("contact_name"), contact_phone: text("contact_phone"), contact_email: text("contact_email"),
          active: venue ? fd.get("archived") === null : true,
        }),
      });
      onSaved(venue ? "Venue saved." : `Added “${text("name").trim()}”.`);
    } catch (err) { setError(errText(err, "Couldn't save this venue.")); setSaving(false); }
  };

  return (
    <Modal title={venue ? "Edit venue" : "Add a venue"} onClose={onClose} wide portal className="venue-modal">
      <form onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }}>
        <div className="form-grid">
          <label className="span2"><span>Name</span>
            <input name="name" required minLength={2} maxLength={160} defaultValue={venue?.name} placeholder="Barangay Covered Court" />
          </label>
          <label><span>Address <span className="hint">optional</span></span>
            <input name="address" maxLength={240} defaultValue={venue?.address} placeholder="12 Rizal Street" />
          </label>
          <label><span>City <span className="hint">optional</span></span>
            <input name="city" maxLength={100} defaultValue={venue?.city} placeholder="Quezon City" />
          </label>
          <label><span>Capacity <span className="hint">leave empty for no limit</span></span>
            <input name="capacity" type="number" inputMode="numeric" min={1} max={1000000} step={1} defaultValue={venue?.capacity ?? ""} />
          </label>
          <label><span>Rental cost per booking ({currency}) <span className="hint">optional</span></span>
            <input name="rental" type="number" inputMode="decimal" min={0} max={1000000000} step="0.01" defaultValue={venue?.rental ?? ""} />
          </label>
          <label><span>Contact person <span className="hint">optional</span></span>
            <input name="contact_name" maxLength={160} defaultValue={venue?.contact_name} />
          </label>
          <label><span>Contact phone <span className="hint">optional</span></span>
            <input name="contact_phone" maxLength={40} defaultValue={venue?.contact_phone} />
          </label>
          <label className="span2"><span>Contact email <span className="hint">optional</span></span>
            <input name="contact_email" type="email" maxLength={180} defaultValue={venue?.contact_email} />
          </label>
          <div className="span2 field-block">
            <label htmlFor="amenities"><span>Amenities <span className="hint">separate with commas</span></span></label>
            <input id="amenities" value={amenities} onChange={(e) => setAmenities(e.target.value)} placeholder="Wi-Fi, Projector, Parking" />
            <div className="chips" role="group" aria-label="Common amenities">
              {SUGGESTED_AMENITIES.map((a) => (
                <button type="button" key={a} className={`check ${has(a) ? "on" : ""}`} aria-pressed={has(a)} onClick={() => toggle(a)}>{a}</button>
              ))}
            </div>
          </div>
          <label className="span2"><span>Notes <span className="hint">optional, e.g. load-in times, house rules</span></span>
            <textarea name="notes" rows={3} maxLength={2000} defaultValue={venue?.notes} />
          </label>
          {venue && (
            <label className="span2 tick">
              <input type="checkbox" name="archived" defaultChecked={!venue.active} />
              <span>Archived <span className="hint">hidden when choosing a venue for new events; existing events keep it</span></span>
            </label>
          )}
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={saving}>{saving ? "Saving…" : venue ? "Save changes" : "Add venue"}</button>
        </div>
      </form>
    </Modal>
  );
}

function BookingList({ title, items, onOpen }: { title: string; items: VenueBooking[]; onOpen: (id: number) => void }) {
  if (!items.length) return null;
  return (
    <section aria-label={title}>
      <h3>{title}</h3>
      <ul className="bookings">
        {items.map((b) => (
          <li key={b.id}>
            <span>
              <button className="link" onClick={() => onOpen(b.id)}>{b.title}</button>
              <small>{shortDate(b.starts_at)}, {timeLabel(b.starts_at)}{b.ends_at ? ` to ${timeLabel(b.ends_at)}` : ""} · {b.registered} of {b.capacity} registered</small>
            </span>
            {b.status !== "Upcoming" && b.status !== "Published" && <span className={`tag ${b.status === "Cancelled" ? "cancelled" : b.status === "Draft" ? "draft" : ""}`}>{b.status}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

function VenueDetail({ id, currency, onClose, onOpenEvent }: { id: number; currency: string; onClose: () => void; onOpenEvent: (id: number) => void }) {
  const [venue, setVenue] = useState<Venue | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    api<{ venue: Venue }>(`/venues/${id}`).then((r) => { if (live) setVenue(r.venue); }).catch((e) => { if (live) setError(errText(e)); });
    return () => { live = false; };
  }, [id]);
  return (
    <Modal title={venue?.name ?? "Venue"} onClose={onClose} wide portal className="venue-modal">
      {error && <p className="form-error" role="alert">{error}</p>}
      {!venue && !error && <p className="sub">Loading…</p>}
      {venue && (
        <div className="drawer-body">
          <dl className="facts">
            <div><dt>Where</dt><dd>{place(venue) || <span className="muted">No address saved</span>}</dd></div>
            <div><dt>Holds</dt><dd>{venue.capacity ?? "No limit"}</dd></div>
            <div><dt>Rental</dt><dd>{venue.rental === null ? "Not saved" : moneyFormat(currency, venue.rental)}</dd></div>
            {(venue.contact_name || venue.contact_phone || venue.contact_email) && (
              <div><dt>Contact</dt><dd>{[venue.contact_name, venue.contact_phone, venue.contact_email].filter(Boolean).join(" · ")}</dd></div>
            )}
            {venue.amenities.length > 0 && (
              <div><dt>Has</dt><dd><span className="chips">{venue.amenities.map((a) => <span className="chip" key={a}>{a}</span>)}</span></dd></div>
            )}
            {venue.notes && <div><dt>Notes</dt><dd>{venue.notes}</dd></div>}
          </dl>
          {!venue.upcoming_bookings?.length && !venue.earlier_bookings?.length && <p className="sub">No events use this venue yet.</p>}
          <BookingList title="Upcoming" items={venue.upcoming_bookings ?? []} onOpen={(i) => { onClose(); onOpenEvent(i); }} />
          <BookingList title="Earlier" items={venue.earlier_bookings ?? []} onOpen={(i) => { onClose(); onOpenEvent(i); }} />
        </div>
      )}
    </Modal>
  );
}

/** "Which of my venues are free then?" Uses the same rules the server applies when an event is saved. */
function Finder({ currency, hasVenues }: { currency: string; hasVenues: boolean }) {
  const [form, setForm] = useState({ starts: "", ends: "", capacity: "" });
  const [result, setResult] = useState<VenueAvailability | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const check = async () => {
    setError(""); setBusy(true);
    try {
      if (form.ends && new Date(form.ends) < new Date(form.starts)) throw new Error("The end time must be after the start time.");
      const q = new URLSearchParams({ starts_at: fromInput(form.starts) });
      if (form.ends) q.set("ends_at", fromInput(form.ends));
      if (form.capacity) q.set("capacity", form.capacity);
      setResult(await api<VenueAvailability>(`/venues/availability?${q}`));
    } catch (err) { setError(errText(err, "Couldn't check availability.")); setResult(null); }
    finally { setBusy(false); }
  };
  if (!hasVenues) return null;
  const free = result?.venues.filter((v) => v.state === "available").length ?? 0;
  return (
    <section className="finder" aria-labelledby="finder-h">
      <h2 id="finder-h">Find a free venue</h2>
      <p className="muted">Pick a time and, if you know it, how many people. Gather shows which venues are open.</p>
      <form onSubmit={(e) => { e.preventDefault(); check(); }}>
        <div className="form-grid">
          <label>Starts<input type="datetime-local" required value={form.starts} onChange={(e) => setForm({ ...form, starts: e.target.value })} /></label>
          <label><span>Ends <span className="hint">optional</span></span><input type="datetime-local" value={form.ends} onChange={(e) => setForm({ ...form, ends: e.target.value })} /></label>
          <label><span>People <span className="hint">optional</span></span>
            <input type="number" min={1} max={1000000} value={form.capacity} onChange={(e) => setForm({ ...form, capacity: e.target.value })} />
          </label>
        </div>
        <div className="modal-actions"><button className="btn primary" type="submit" disabled={busy || !form.starts}>{busy ? "Checking…" : "Check availability"}</button></div>
      </form>
      {error && <p className="form-error" role="alert">{error}</p>}
      {result && (
        <div className="finder-results" role="status">
          <p><b>{free}</b> of {result.venues.length} venue{result.venues.length === 1 ? "" : "s"} free then.</p>
          {result.venues.map((v) => (
            <div className="finder-row" key={v.id}>
              <span>
                <b>{v.name}</b>
                <small>
                  {[v.city, v.capacity ? `holds ${v.capacity}` : "no capacity limit", v.rental ? moneyFormat(currency, v.rental) : ""].filter(Boolean).join(" · ")}
                </small>
                {v.state === "booked" && <small>Booked for “{v.conflicts[0].title}”{v.conflicts.length > 1 ? ` and ${v.conflicts.length - 1} more` : ""}</small>}
              </span>
              <span className={`tag ${v.state === "available" ? "open" : v.state === "booked" ? "cancelled" : "small-venue"}`}>
                {v.state === "available" ? "Free" : v.state === "booked" ? "Booked" : "Too small"}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function Venues({ ctx }: { ctx: Ctx }) {
  const [q, setQ] = useState("");
  const [archived, setArchived] = useState(false);
  const [editing, setEditing] = useState<{ venue: Venue | null } | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const { venues, currency } = ctx;

  const rows = venues.filter((v) => (archived || v.active)
    && `${v.name} ${v.address} ${v.city} ${v.amenities.join(" ")}`.toLowerCase().includes(q.toLowerCase()));
  const hiddenCount = venues.filter((v) => !v.active).length;

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); ctx.say(ok); await ctx.reload(); }
    catch (err) { ctx.say(errText(err), "error"); }
  };
  const remove = (v: Venue) => {
    if (v.events) {
      return ctx.say(`“${v.name}” is used by ${v.events} event${v.events === 1 ? "" : "s"}, so it can't be deleted. Archive it instead to hide it from new events.`, "error");
    }
    setConfirm({
      title: "Delete this venue?", confirm: "Delete venue", danger: true, body: `“${v.name}” will be permanently deleted.`,
      run: () => act(() => api(`/venues/${v.id}`, { method: "DELETE" }), "Venue deleted."),
    });
  };
  const exportCsv = () => downloadCsv("venues.csv", [
    ["Name", "Address", "City", "Capacity", `Rental (${currency})`, "Contact", "Phone", "Email", "Amenities", "Upcoming events", "Status"],
    ...rows.map((v) => [v.name, v.address, v.city, v.capacity ?? "", v.rental ?? "", v.contact_name, v.contact_phone, v.contact_email,
      v.amenities.join("; "), v.upcoming, v.active ? "Active" : "Archived"]),
  ]);

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Venues</h1>
          <p className="sub">The places you use: where they are, how many they hold, what they cost, and when they are free.</p>
        </div>
        <div className="row-actions">
          <button className="btn" onClick={exportCsv} disabled={!rows.length}><Download size={16} /> Export CSV</button>
          <button className="btn primary" onClick={() => setEditing({ venue: null })}><Plus size={16} /> Add venue</button>
        </div>
      </header>

      <Finder currency={currency} hasVenues={venues.some((v) => v.active)} />

      {venues.length > 0 && (
        <div className="toolbar">
          <label className="search"><Search size={16} /><input aria-label="Search venues" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, place or amenity" /></label>
          {hiddenCount > 0 && (
            <label className="tick"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Show archived ({hiddenCount})</label>
          )}
        </div>
      )}

      {rows.length ? (
        <div className="table-wrap">
          <table>
            <thead><tr><th>Venue</th><th>Holds</th><th>Rental</th><th>Bookings</th><th><span className="sr">Actions</span></th></tr></thead>
            <tbody>
              {rows.map((v) => (
                <tr key={v.id} className={`venue-row ${v.active ? "" : "archived"}`}>
                  <td>
                    <button className="link" onClick={() => setViewing(v.id)}>{v.name}</button>
                    {!v.active && <> <span className="tag archived">Archived</span></>}
                    {place(v) && <small>{place(v)}</small>}
                    {v.amenities.length > 0 && <span className="chips">{v.amenities.slice(0, 4).map((a) => <span className="chip" key={a}>{a}</span>)}{v.amenities.length > 4 && <span className="chip">+{v.amenities.length - 4}</span>}</span>}
                  </td>
                  <td>{v.capacity ?? <span className="muted">No limit</span>}</td>
                  <td>{v.rental === null ? <span className="muted">—</span> : moneyFormat(currency, v.rental)}</td>
                  <td className={v.next_booking ? "col-text" : undefined}>
                    {v.upcoming ? <><b>{v.upcoming}</b> upcoming</> : <span className="muted">None upcoming</span>}
                    {v.next_booking && <small>Next: {v.next_booking.title}, {shortDate(v.next_booking.starts_at)}</small>}
                  </td>
                  <td className="end">
                    <button className="icon-btn" onClick={() => setEditing({ venue: v })} aria-label={`Edit ${v.name}`}><Pencil size={15} /></button>
                    <button className="icon-btn" aria-label={`${v.active ? "Archive" : "Restore"} ${v.name}`} title={v.active ? "Archive" : "Restore"}
                      onClick={() => act(() => api(`/venues/${v.id}`, { method: "PUT", body: JSON.stringify(payloadOf(v, { active: !v.active })) }),
                        v.active ? "Venue archived." : "Venue restored.")}>
                      {v.active ? <Archive size={15} /> : <ArchiveRestore size={15} />}
                    </button>
                    <button className="icon-btn" onClick={() => remove(v)} aria-label={`Delete ${v.name}`}><Trash2 size={15} /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty title={venues.length ? "No venues match" : "No venues yet"}
          action={!venues.length ? <button className="btn primary" onClick={() => setEditing({ venue: null })}><Building2 size={16} /> Add your first venue</button> : undefined}>
          {venues.length ? "Try another search, or show archived venues." : "Save the places you use once, then pick them when you create an event. Gather will stop double bookings and events too big for the room."}
        </Empty>
      )}

      {editing && (
        <VenueModal venue={editing.venue} currency={currency} onClose={() => setEditing(null)}
          onSaved={(m) => { setEditing(null); ctx.say(m); ctx.reload(); }} />
      )}
      {viewing !== null && <VenueDetail id={viewing} currency={currency} onClose={() => setViewing(null)} onOpenEvent={ctx.openEvent} />}
      {confirm && <Confirm state={confirm} onClose={() => setConfirm(null)} />}
    </>
  );
}

