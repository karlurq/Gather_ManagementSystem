import { useState } from "react";
import { api, errText, type User } from "./api";
import { Modal } from "./ui";

/** Lets an organizer rename their organization. Every organization is a company or team: there is no "just me" option. */
export function OrganizationModal({ user, onClose, onSaved }: { user: User; onClose: () => void; onSaved: (u: User) => void }) {
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const submit = async (form: HTMLFormElement) => {
    const name = String(new FormData(form).get("org_name") ?? "").trim();
    setError(""); setSaving(true);
    try { onSaved(await api<User>("/auth/organization", { method: "PUT", body: JSON.stringify({ org_name: name }) })); }
    catch (err) { setError(errText(err)); setSaving(false); }
  };
  return (
    <Modal title="Your organization" onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }}>
        <div className="form-grid one">
          <label>Organization name
            <input name="org_name" defaultValue={user.org_name ?? ""} required minLength={2} maxLength={160} autoComplete="organization" placeholder="Acme Events Co." />
            <span className="hint">Attendees and your team see this as the host of your events.</span>
          </label>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save"}</button>
        </div>
      </form>
    </Modal>
  );
}
