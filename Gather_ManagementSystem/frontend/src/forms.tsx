import { useState } from "react";
import { api, errText, type Attendee, type EventItem } from "./api";
import { Modal } from "./ui";

/** Creating and editing events is the step-by-step "event studio" in EventWizard.tsx. */
export { EventModal } from "./EventWizard";

export function AnnounceModal({ event, people, onClose, onSent }: {
  event: EventItem; people: Attendee[]; onClose: () => void; onSent: (message: string) => void;
}) {
  const [audience, setAudience] = useState<"all" | Attendee["status"]>("all");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const group = (who: typeof audience) => people.filter((a) => who === "all" || a.status === who);
  const chosen = group(audience);
  const reach = chosen.filter((a) => a.has_account).length;
  const submit = async () => {
    setError(""); setSending(true);
    try {
      const r = await api<{ message: string }>(`/events/${event.id}/announcements`, {
        method: "POST", body: JSON.stringify({ message: message.trim(), audience }),
      });
      onSent(r.message);
    } catch (err) { setError(errText(err, "Couldn't send the message.")); setSending(false); }
  };
  return (
    <Modal title="Message attendees" onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <div className="form-grid one">
          <label>Send to
            <select value={audience} onChange={(e) => setAudience(e.target.value as typeof audience)}>
              <option value="all">Everyone ({group("all").length})</option>
              <option value="confirmed">Confirmed ({group("confirmed").length})</option>
              <option value="waitlisted">Waitlist ({group("waitlisted").length})</option>
            </select>
          </label>
          <label>Message
            <textarea rows={4} required minLength={2} maxLength={1000} value={message} onChange={(e) => setMessage(e.target.value)}
              placeholder="Doors open 30 minutes early. Bring your ticket code." />
          </label>
        </div>
        <p className="notice" role="status">
          {reach} of {chosen.length} will get this in the app.
          {reach < chosen.length && " People without an account (such as those you registered by hand) won't, so contact them another way."}
        </p>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={sending || !reach || message.trim().length < 2}>{sending ? "Sending…" : "Send message"}</button>
        </div>
      </form>
    </Modal>
  );
}

export function AttendeeModal({ events, eventId, attendee, onClose, onSaved }: {
  events: EventItem[]; eventId?: number; attendee?: Attendee; onClose: () => void; onSaved: (message: string) => void;
}) {
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [chosen, setChosen] = useState(String(attendee?.event_id ?? eventId ?? ""));
  const event = events.find((e) => e.id === Number(chosen));
  const full = !attendee && !!event && event.registered >= event.capacity;
  const submit = async (form: HTMLFormElement) => {
    const fd = new FormData(form);
    const details = {
      full_name: String(fd.get("full_name")), email: String(fd.get("email")),
      phone: String(fd.get("phone")), notes: String(fd.get("notes")),
    };
    setError(""); setSaving(true);
    try {
      if (attendee) {
        await api(`/attendees/${attendee.id}`, { method: "PUT", body: JSON.stringify(details) });
        onSaved("Changes saved.");
      } else {
        const made = await api<Attendee>("/attendees", { method: "POST", body: JSON.stringify({ ...details, event_id: Number(chosen) }) });
        onSaved(made.status === "waitlisted" ? `Added to the waitlist for “${event?.title}”.` : `Registered for “${event?.title}”.`);
      }
    } catch (err) { setError(errText(err, "Couldn't save this registration.")); }
    finally { setSaving(false); }
  };
  return (
    <Modal title={attendee ? "Edit attendee" : "Register someone"} onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }}>
        <div className="form-grid one">
          {!attendee && (
            <label>Event
              <select name="event_id" required value={chosen} onChange={(e) => setChosen(e.target.value)}>
                <option value="" disabled>Choose an event</option>
                {events.filter((e) => e.status !== "Cancelled").map((e) => (
                  <option key={e.id} value={e.id}>{e.title} ({e.registered}/{e.capacity})</option>
                ))}
              </select>
            </label>
          )}
          {full && <p className="notice" role="status">This event is full, so this person will join the waitlist.</p>}
          <label>Full name<input name="full_name" required minLength={2} maxLength={160} defaultValue={attendee?.full_name} placeholder="Ana Cruz" /></label>
          <label>Email<input name="email" type="email" required maxLength={180} defaultValue={attendee?.email} placeholder="ana@example.com" /></label>
          <label><span>Phone <span className="hint">optional</span></span><input name="phone" maxLength={40} defaultValue={attendee?.phone} /></label>
          <label><span>Notes <span className="hint">optional, e.g. dietary or access needs</span></span><textarea name="notes" rows={3} maxLength={1000} defaultValue={attendee?.notes} /></label>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={saving}>{saving ? "Saving…" : attendee ? "Save changes" : "Register"}</button>
        </div>
      </form>
    </Modal>
  );
}
