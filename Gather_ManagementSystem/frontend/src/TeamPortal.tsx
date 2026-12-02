import { useEffect, useState } from "react";
import { Bell, CheckCircle2, ListChecks, LogOut, Send, Users } from "lucide-react";
import type { User } from "./api";
import { ThemeToggle } from "./ThemeToggle";
import { Logo } from "./brand";
import { AccountButton, AccountModal } from "./Account";
import { Duties } from "./Duties";
import { badgeText, Notifications, useNotifications } from "./Notifications";

type Tab = "team" | "notifications";
const tabFromHash = (): Tab => (window.location.hash === "#/notifications" ? "notifications" : "team");

/**
 * The page for people who signed in with a team code. It is separate from the organizer app and from the
 * attendee portal: members see only their own roles, tasks and teammates, and the Submit button that tells
 * the organization their part is ready. Nothing else (attendees, budgets, notes) is reachable from here.
 */
export function TeamPortal({ user, onSignOut, onUserChange, onDeleted }: { user: User; onSignOut: () => void; onUserChange: (u: User) => void; onDeleted: () => void }) {
  const [tab, setTab] = useState<Tab>(tabFromHash);
  const [accountOpen, setAccountOpen] = useState(false);
  const inbox = useNotifications();
  useEffect(() => {
    const onHash = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => { document.title = `${tab === "team" ? "My team" : "Notifications"} · Gather`; }, [tab]);

  return (
    <div className="portal team-portal">
      <a className="skip" href="#main">Skip to content</a>
      <header className="portal-bar">
        <a href="#/team" aria-label="My team"><Logo tone="on-dark" size={28} /></a>
        <nav aria-label="Main">
          <a href="#/team" className={tab === "team" ? "on" : ""} aria-label="My team" title="My team"><Users size={16} /> My team</a>
          <a href="#/notifications" className={tab === "notifications" ? "on" : ""} aria-label={`Notifications, ${inbox.unread} unread`}>
            <Bell size={16} /><span className="nav-label">Notifications</span>
            {inbox.unread > 0 && <em className="badge">{badgeText(inbox.unread)}</em>}
          </a>
        </nav>
        <ThemeToggle />
        <AccountButton user={user} onClick={() => setAccountOpen(true)} />
        <button className="btn small" onClick={onSignOut} aria-label="Sign out"><LogOut size={14} /><span className="signout-label">Sign out</span></button>
      </header>
      <main id="main" className="content">
        {tab === "notifications" ? (
          <Notifications inbox={inbox} target={() => ({ label: "Open my team", go: () => { window.location.hash = "/team"; } })} />
        ) : (
          <>
            <section className="team-hero" aria-label="How your team page works">
              <h2>Welcome, {user.full_name}.</h2>
              <ol className="team-steps">
                <li><ListChecks size={18} aria-hidden="true" /><span><b>Confirm your role.</b> Say yes or no to what you were asked to do.</span></li>
                <li><CheckCircle2 size={18} aria-hidden="true" /><span><b>Work through your tasks.</b> Mark them done, or blocked with a reason.</span></li>
                <li><Send size={18} aria-hidden="true" /><span><b>Submit.</b> Press Submit and the organization is told right away.</span></li>
              </ol>
            </section>
            <Duties title="My team" refreshKey={inbox.items?.[0]?.id ?? 0} />
          </>
        )}
      </main>
      {accountOpen && <AccountModal user={user} onClose={() => setAccountOpen(false)} onChanged={onUserChange} onDeleted={onDeleted} />}
    </div>
  );
}
