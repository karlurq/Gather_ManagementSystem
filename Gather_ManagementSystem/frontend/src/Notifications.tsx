import { useCallback, useEffect, useRef, useState } from "react";
import { Bell, X } from "lucide-react";
import { api, errText, relativeAgo, whenLabel, type Notice, type NoticeList } from "./api";
import { Empty } from "./ui";

const EVERY = 30_000;

export type Inbox = ReturnType<typeof useNotifications>;

/** Keeps the signed-in person's inbox fresh. `onNew` runs when something arrives, so the page data can reload too. */
export function useNotifications(onNew?: () => void) {
  const [data, setData] = useState<NoticeList | null>(null);
  const [error, setError] = useState("");
  const request = useRef(0);
  const newest = useRef<number | null>(null);
  const arrived = useRef(onNew);
  arrived.current = onNew;

  const refresh = useCallback(async () => {
    const mine = ++request.current;
    try {
      const next = await api<NoticeList>("/notifications");
      if (mine !== request.current) return; // a newer request has started; this answer is stale
      const top = next.items.reduce((m, n) => Math.max(m, n.id), 0);
      if (newest.current !== null && top > newest.current) arrived.current?.();
      newest.current = Math.max(newest.current ?? 0, top);
      setData(next); setError("");
    } catch (err) {
      if (mine === request.current) setError(errText(err, "Couldn't load your notifications."));
    }
  }, []);

  useEffect(() => {
    refresh();
    const tick = () => { if (document.visibilityState === "visible") refresh(); };
    const timer = setInterval(tick, EVERY);
    document.addEventListener("visibilitychange", tick);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", tick); };
  }, [refresh]);

  const change = useCallback(async (path: string, method: "POST" | "DELETE") => {
    try { await api(path, { method }); }
    catch (err) { setError(errText(err)); return; }
    await refresh();
  }, [refresh]);

  return {
    items: data?.items ?? null,
    unread: data?.unread ?? 0,
    error,
    refresh,
    read: (n: Notice) => change(`/notifications/${n.id}/read`, "POST"),
    readAll: () => change(`/notifications/read-all?up_to=${Math.max(0, ...(data?.items ?? []).map((n) => n.id))}`, "POST"),
    dismiss: (n: Notice) => change(`/notifications/${n.id}`, "DELETE"),
  };
}

const MEMBER_KINDS = ["duty_assigned", "duty_changed", "duty_removed", "duty_cancelled", "duty_reminder", "task_assigned"];
/** True for notices about the reader's own duties (rather than about an event they run or attend). */
export const isMemberNotice = (kind: string) => MEMBER_KINDS.includes(kind);

export const badgeText = (n: number) => (n > 99 ? "99+" : String(n));

/** Bell with an unread count, for headers where the full menu isn't visible. */
export function BellLink({ unread }: { unread: number }) {
  return (
    <a className="bell" href="#/notifications" aria-label={`Notifications, ${unread} unread`}>
      <Bell size={20} />{unread > 0 && <em className="badge">{badgeText(unread)}</em>}
    </a>
  );
}

/** `target` says where a notification leads, or null when there is nowhere to go (e.g. a deleted event). */
export function Notifications({ inbox, target }: {
  inbox: Inbox; target: (n: Notice) => { label: string; go: () => void } | null;
}) {
  const { items, unread, error } = inbox;
  return (
    <>
      <header className="page-head">
        <div><h1>Notifications</h1><p className="sub">{items === null ? "Loading…" : unread ? `${unread} unread` : "You're all caught up."}</p></div>
        {unread > 0 && <button className="btn" onClick={inbox.readAll}>Mark all as read</button>}
      </header>
      {error && <div className="banner flat" role="alert"><span>{error}</span><button className="btn small" onClick={inbox.refresh}>Try again</button></div>}
      {items && !items.length && <Empty title="No notifications yet">Updates about registrations, event changes and reminders appear here.</Empty>}
      {!!items?.length && (
        <ul className="feed">
          {items.map((n) => {
            const link = target(n);
            return (
              <li key={n.id} className={n.read ? "" : "unread"}>
                <div className="feed-text">
                  <b>{!n.read && <span className="sr">Unread: </span>}{n.title}</b>
                  <p>{n.body}</p>
                  <small>
                    {n.event_starts_at && <>Event: {whenLabel({ starts_at: n.event_starts_at, ends_at: n.event_ends_at })} · </>}
                    <time dateTime={n.created_at}>{relativeAgo(n.created_at)}</time>
                  </small>
                  <div className="row-actions">
                    {link && <button className="text-btn" onClick={() => { if (!n.read) inbox.read(n); link.go(); }}>{link.label}</button>}
                    {!n.read && <button className="text-btn" onClick={() => inbox.read(n)}>Mark as read</button>}
                  </div>
                </div>
                <button className="icon-btn" onClick={() => inbox.dismiss(n)} aria-label={`Dismiss: ${n.title}`}><X size={16} /></button>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
