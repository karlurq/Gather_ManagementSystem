import { useEffect, useRef, useState } from "react";
import { Camera, Check, Trash2, TriangleAlert } from "lucide-react";
import { api, errText, sendImage, type User } from "./api";
import { ACCENTS, accentKey, applyAccent, storedAccent } from "./accent";
import { forAvatar, IMAGE_TYPES } from "./imageTools";
import { Modal } from "./ui";

const initials = (name: string) =>
  name.trim().split(/\s+/).slice(0, 2).map((w) => w[0]?.toUpperCase() ?? "").join("") || "?";

/** A profile picture, or the person's initials when they haven't set one. */
export function Avatar({ user, size = 32 }: { user: Pick<User, "full_name" | "org_name" | "avatar_url">; size?: number }) {
  const [broken, setBroken] = useState(false);
  useEffect(() => setBroken(false), [user.avatar_url]);
  const style = { width: size, height: size, fontSize: Math.round(size * 0.4) };
  return user.avatar_url && !broken
    ? <img className="avatar" src={user.avatar_url} alt="" style={style} onError={() => setBroken(true)} />
    : <span className="avatar initials" style={style} aria-hidden="true">{initials(user.org_name || user.full_name)}</span>;
}

/** The small round button in a header that opens the account settings. */
export function AccountButton({ user, onClick }: { user: User; onClick: () => void }) {
  return (
    <button className="avatar-btn" onClick={onClick} aria-label="Account settings" title={`Account settings · ${user.email.endsWith(".invalid") ? user.full_name : user.email}`}>
      <Avatar user={user} size={30} />
    </button>
  );
}

type Summary = {
  role: User["role"]; needs_password: boolean;
  events?: number; upcoming_events?: number; registrations?: number; venues?: number; team_members?: number;
  teams?: number; cancelled?: number; kept_anonymous?: number;
};
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** Account settings for every account type: picture, name, accent colour, and deleting the account. */
export function AccountModal({ user, onClose, onChanged, onDeleted }: {
  user: User; onClose: () => void; onChanged: (u: User) => void; onDeleted: () => void;
}) {
  const [name, setName] = useState(user.full_name);
  const [accent, setAccent] = useState<string>(accentKey(user.accent));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"" | "photo" | "save">("");
  const [deleting, setDeleting] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const latest = useRef(user);
  latest.current = user;

  // Preview the colour while choosing; put the saved one back if the window closes without saving.
  useEffect(() => { applyAccent(accent); }, [accent]);
  useEffect(() => () => applyAccent(latest.current.accent), []);

  const pick = async (f: File | undefined) => {
    if (!f) return;
    setError(""); setBusy("photo");
    try { onChanged(await sendImage<User>("/account/avatar", await forAvatar(f))); }
    catch (err) { setError(errText(err, "Couldn't use that picture.")); }
    finally { setBusy(""); if (file.current) file.current.value = ""; }
  };
  const removePhoto = async () => {
    setError(""); setBusy("photo");
    try { onChanged(await api<User>("/account/avatar", { method: "DELETE" })); }
    catch (err) { setError(errText(err)); }
    finally { setBusy(""); }
  };
  const save = async () => {
    setError(""); setBusy("save");
    try {
      onChanged(await api<User>("/account", { method: "PUT", body: JSON.stringify({ full_name: name.trim(), accent: storedAccent(accent) }) }));
      onClose();
    } catch (err) { setError(errText(err)); setBusy(""); }
  };

  if (deleting) return <DeleteAccount user={user} onBack={() => setDeleting(false)} onClose={onClose} onDeleted={onDeleted} />;

  const changed = name.trim() !== user.full_name || storedAccent(accent) !== storedAccent(accentKey(user.accent));
  return (
    <Modal title="Account settings" onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <div className="avatar-row">
          <Avatar user={user} size={72} />
          <div>
            <b>Profile picture</b>
            <span className="hint">Only you see it. JPG, PNG, WebP or GIF.</span>
            <div className="row-actions">
              <input ref={file} type="file" accept={IMAGE_TYPES} hidden onChange={(e) => void pick(e.target.files?.[0])} />
              <button type="button" className="btn small" disabled={busy !== ""} onClick={() => file.current?.click()}>
                <Camera size={14} /> {busy === "photo" ? "Working…" : user.avatar_url ? "Change" : "Upload"}
              </button>
              {user.avatar_url && <button type="button" className="text-btn danger-text" disabled={busy !== ""} onClick={() => void removePhoto()}>Remove</button>}
            </div>
          </div>
        </div>
        <div className="form-grid one">
          <label>{user.role === "organizer" ? "Event leader name" : "Your name"}
            <input value={name} onChange={(e) => setName(e.target.value)} required minLength={2} maxLength={160} autoComplete="name" />
            <span className="hint">{user.role === "organizer" ? "Shown to your team. Your organization's name (the pencil in the sidebar) is what attendees see as the host." : "This is the name on your registrations from now on."}</span>
          </label>
          <fieldset className="swatches">
            <legend>Accent colour</legend>
            {ACCENTS.map((a) => (
              <label key={a.key} className={accent === a.key ? "on" : ""} title={a.label}>
                <input type="radio" name="accent" checked={accent === a.key} onChange={() => setAccent(a.key)} aria-label={a.label} />
                <i style={{ background: a.brand }}>{accent === a.key && <Check size={14} />}</i>
              </label>
            ))}
          </fieldset>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={busy !== "" || !changed || name.trim().length < 2}>{busy === "save" ? "Saving…" : "Save"}</button>
        </div>
      </form>
      <div className="danger-zone">
        <div><b>Delete account</b><span className="hint">Permanently removes this account and its data. This can't be undone.</span></div>
        <button type="button" className="btn small danger-outline" onClick={() => setDeleting(true)}><Trash2 size={14} /> Delete…</button>
      </div>
    </Modal>
  );
}

function DeleteAccount({ user, onBack, onClose, onDeleted }: { user: User; onBack: () => void; onClose: () => void; onDeleted: () => void }) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [password, setPassword] = useState("");
  const [word, setWord] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<Summary>("/account/deletion-summary").then(setSummary).catch((err) => setError(errText(err)));
  }, []);

  const needsPassword = summary ? summary.needs_password : user.role !== "member";
  const ready = word.trim().toUpperCase() === "DELETE" && (!needsPassword || password.length > 0) && !busy && !!summary;
  const go = async () => {
    setError(""); setBusy(true);
    try {
      await api("/account/delete", { method: "POST", body: JSON.stringify({ password, confirm: word.trim() }) });
      onDeleted();
    } catch (err) { setError(errText(err, "Couldn't delete the account.")); setBusy(false); }
  };

  const s = summary;
  return (
    <Modal title="Delete your account?" onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); if (ready) void go(); }}>
        <p className="notice warn"><TriangleAlert size={16} aria-hidden="true" /> <span>This is permanent. Nobody, including us, can bring it back.</span></p>
        {!s ? (error ? null : <p className="muted">Checking what this includes…</p>) : (
          <ul className="consequences">
            {s.role === "organizer" && <>
              <li><b>{plural(s.events ?? 0, "event")}</b> and everything under them are deleted: {plural(s.registrations ?? 0, "registration")}, agendas, budgets, team plans and pictures.</li>
              {(s.upcoming_events ?? 0) > 0 && <li>People registered for your {plural(s.upcoming_events ?? 0, "upcoming event")} are told the event was removed.</li>}
              {((s.venues ?? 0) + (s.team_members ?? 0)) > 0 && <li>Your {plural(s.venues ?? 0, "saved venue")} and {plural(s.team_members ?? 0, "team member")} are deleted. Team members' sign-ins stop working.</li>}
            </>}
            {s.role === "attendee" && <>
              <li>{(s.cancelled ?? 0) > 0 ? <><b>{plural(s.cancelled ?? 0, "upcoming registration")}</b> are cancelled, and the waitlist moves up.</> : "You have no upcoming registrations to cancel."}</li>
              {(s.kept_anonymous ?? 0) > 0 && <li>{plural(s.kept_anonymous ?? 0, "past registration")} stay in the organizer's attendance records without your name, email or phone.</li>}
            </>}
            {s.role === "member" && <li>Your team sign-in is removed. The organizer keeps your name on their team list and can send you a new team code.</li>}
            {s.role !== "member" && (s.teams ?? 0) > 0 && <li>You are on {plural(s.teams ?? 0, "organizer's team", "organizers' teams")}. They are told, and your roles stay open for them to reassign.</li>}
            <li>Your notifications and profile picture are deleted, and you're signed out everywhere.</li>
          </ul>
        )}
        <div className="form-grid one">
          {needsPassword && (
            <label>Your password
              <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" maxLength={128} />
            </label>
          )}
          <label>Type <b>DELETE</b> to confirm
            <input value={word} onChange={(e) => setWord(e.target.value)} autoComplete="off" autoCapitalize="characters" spellCheck={false} maxLength={20} placeholder="DELETE" />
          </label>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onBack} disabled={busy}>Back</button>
          <button className="btn primary danger" type="submit" disabled={!ready}>{busy ? "Deleting…" : "Delete my account"}</button>
        </div>
      </form>
    </Modal>
  );
}
