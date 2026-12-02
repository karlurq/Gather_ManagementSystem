import { useEffect, useState } from "react";
import { ChevronLeft } from "lucide-react";
import { api, errText, type User } from "./api";
import { Aurora, Bubbles, Logo, TicketCard } from "./brand";
import { ThemeToggle } from "./ThemeToggle";

/**
 * "login" is the one regular sign-in: attendees and organizations both use it with their email and password.
 * "register" creates an account (an attendee, or an organization that runs events).
 * "team" is the code sign-in: a team member enters the code the organizer gave them.
 */
export type AuthMode = "login" | "register" | "team";
const TITLES: Record<AuthMode, string> = { login: "Sign in", team: "Team sign-in", register: "Create your account" };

export function Auth({ mode, initialRole, notice, onSignedIn }: { mode: AuthMode; initialRole: User["role"]; notice: string; onSignedIn: (u: User) => void }) {
  const [role, setRole] = useState<User["role"]>(initialRole);
  const orgSignup = mode === "register" && role === "organizer";
  const [needsCode, setNeedsCode] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    document.title = `${orgSignup ? "Register your organization" : TITLES[mode]} · Gather`;
    api<{ organizer_code_required: boolean }>("/auth/options").then((o) => setNeedsCode(o.organizer_code_required)).catch(() => {});
  }, [mode, orgSignup]);
  const submit = async (form: HTMLFormElement) => {
    const fd = new FormData(form);
    const text = (k: string) => String(fd.get(k) ?? "");
    if (mode === "register" && text("password") !== text("confirm")) return setError("The two passwords don't match.");
    setError(""); setBusy(true);
    try {
      if (mode === "team") return onSignedIn(await api<User>("/auth/team-login", { method: "POST", body: JSON.stringify({ code: text("code") }) }));
      if (mode === "login") {
        const body = { email: text("email"), password: text("password") };
        return onSignedIn(await api<User>("/auth/login", { method: "POST", body: JSON.stringify(body) }));
      }
      const body = { full_name: text("full_name"), email: text("email"), password: text("password"), role, organizer_code: text("organizer_code"),
        ...(role === "organizer" ? { org_name: text("org_name") } : {}) };
      onSignedIn(await api<User>("/auth/register", { method: "POST", body: JSON.stringify(body) }));
    } catch (err) { setError(errText(err)); }
    finally { setBusy(false); }
  };
  const copy = mode === "team"
    ? { title: "Your team is waiting.", text: "Enter the code your organizer sent you. No password and no sign-up: you land on your roles, tasks and teammates." }
    : mode === "login"
    ? { title: "Welcome back.", text: "Pick up where the last event left off: tickets, events, venues, budgets and today’s alerts are waiting." }
    : orgSignup
    ? { title: "Register your organization.", text: "One account for your events, venues, budgets and team, led by the person you name as event leader." }
    : { title: "Set up takes a minute.", text: "Choose whether you run events or join them, and you are ready to go." };
  return (
    <main className="auth2">
      <aside className="auth-art" aria-hidden={false}>
        <Aurora />
        <Bubbles count={14} seed={5} />
        <div className="auth-top"><a href="#/" aria-label="Gather home"><Logo tone="on-dark" /></a></div>
        <div className="auth-stage" aria-hidden="true"><TicketCard name="Your name here" event="Your next event" code="GTHR-2027" /></div>
        <div className="auth-copy"><h2>{copy.title}</h2><p>{copy.text}</p></div>
      </aside>
      <section className="auth-pane">
        <a className="auth-back" href="#/"><ChevronLeft size={18} /> Back to home</a>
        <ThemeToggle className="auth-theme" />
        <div className="auth-box">
          <h1>{orgSignup ? "Register your organization" : TITLES[mode]}</h1>
          {mode === "login" && <p className="hint">Attendees and organizations sign in here with their email and password.</p>}
          {notice && <p className="notice" role="status">{notice}</p>}
          <form key={mode} onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }}>
            <div className="form-grid one">
              {mode === "team" && (
                <label>Team code
                  <input name="code" required minLength={6} maxLength={24} autoComplete="one-time-code" autoCapitalize="characters" spellCheck={false}
                    placeholder="ABCDE-FGHJK" className="code-input" />
                  <span className="hint">From your invitation email or your organizer. Dashes and spaces don’t matter.</span></label>
              )}
              {mode === "register" && (
                <>
                  <fieldset className="roles">
                    <legend>I want to</legend>
                    {([["attendee", "Join events"], ["organizer", "Organize events"]] as const).map(([value, label]) => (
                      <label key={value} className={role === value ? "on" : ""}>
                        <input type="radio" name="role" checked={role === value} onChange={() => setRole(value)} /> {label}
                      </label>
                    ))}
                  </fieldset>
                  {orgSignup && (
                    <>
                      <label>Organization name<input name="org_name" required minLength={2} maxLength={160} autoComplete="organization" placeholder="Acme Events Co." />
                        <span className="hint">Attendees see this as the host of your events.</span></label>
                    </>
                  )}
                  {orgSignup
                    ? <label>Event leader name<input name="full_name" required minLength={2} maxLength={160} autoComplete="name" placeholder="Maria Santos" />
                        <span className="hint">The person in charge of this organization’s events.</span></label>
                    : <label>Full name<input name="full_name" required minLength={2} maxLength={160} autoComplete="name" /></label>}
                </>
              )}
              {mode !== "team" && <label>{orgSignup ? "Organization email" : "Email"}<input name="email" type="email" required maxLength={180} autoComplete="email" /></label>}
              {mode !== "team" && <label>Password<input name="password" type="password" required maxLength={128} minLength={mode === "register" ? 8 : 1}
                autoComplete={mode === "register" ? "new-password" : "current-password"} />
                {mode === "register" && <span className="hint">At least 8 characters</span>}</label>}
              {mode === "register" && <label>Repeat password<input name="confirm" type="password" required maxLength={128} autoComplete="new-password" /></label>}
              {mode === "register" && role === "organizer" && needsCode && <label>Organizer sign-up code<input name="organizer_code" required maxLength={100} /></label>}
            </div>
            {error && <p className="form-error" role="alert">{error}</p>}
            <button className="btn primary wide" type="submit" disabled={busy} aria-busy={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : mode === "team" ? "Join my team" : orgSignup ? "Register organization" : "Create account"}</button>
          </form>
          {mode !== "team" && (
            <p className="auth-switch">
              {mode === "login" ? "New to Gather?" : "Already have an account?"}{" "}
              <a className="text-btn" href={mode === "login" ? "#/signup/attendee" : "#/signin"}>
                {mode === "login" ? "Create an account" : "Sign in"}</a>
            </p>
          )}
          {mode === "login" && <p className="auth-switch">Running events for an organization? <a className="text-btn" href="#/signup/organizer">Register it</a></p>}
          {mode !== "register" && (
            <p className="auth-switch">
              {mode === "team" ? "Joining events?" : "Joining a team with a code?"}{" "}
              <a className="text-btn" href={mode === "team" ? "#/signin" : "#/team"}>{mode === "team" ? "Sign in here" : "Team sign-in"}</a>
            </p>
          )}
        </div>
      </section>
    </main>
  );
}
