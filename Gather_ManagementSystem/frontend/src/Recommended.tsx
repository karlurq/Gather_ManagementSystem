import { useEffect, useRef, useState } from "react";
import { Sparkles, X } from "lucide-react";
import { api, whenLabel, type PublicEvent, type Recommendation, type RecommendationList } from "./api";

const MAX_HIDDEN = 50; // the server accepts a few more; this keeps the request address short

const storeKey = (userId: number) => `gather:hidden-recommendations:${userId}`;
/** Events the person said "not interested" to. Kept in this browser only, as a convenience. */
function readHidden(userId: number): number[] {
  try {
    const raw = JSON.parse(localStorage.getItem(storeKey(userId)) || "[]");
    return Array.isArray(raw) ? raw.filter((n): n is number => Number.isInteger(n)).slice(-MAX_HIDDEN) : [];
  } catch { return []; }
}
function saveHidden(userId: number, ids: number[]) {
  try { localStorage.setItem(storeKey(userId), JSON.stringify(ids)); } catch { /* private window: it just won't be remembered */ }
}

const MATCH_LABEL: Partial<Record<Recommendation["match"], string>> = { strong: "Great match", good: "Good match", popular: "Popular" };

/**
 * "Recommended for you". Shows the fast, rule-based picks straight away, then swaps in the AI's order and
 * wording if an AI key is set and it answers. Quiet on failure: the event list below works without it.
 */
export function Recommended({ userId, refreshKey, onOpen }: { userId: number; refreshKey: string; onOpen: (e: PublicEvent) => void }) {
  const [data, setData] = useState<RecommendationList | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [refining, setRefining] = useState(false);
  const [hidden, setHidden] = useState<number[]>(() => readHidden(userId));
  const latest = useRef(0);

  useEffect(() => {
    const run = ++latest.current;
    const current = () => run === latest.current; // a newer request has started: drop this one's answer
    const url = (ai: boolean) => `/my/recommendations?limit=6&ai=${ai}${hidden.length ? `&exclude=${hidden.join(",")}` : ""}`;
    (async () => {
      try {
        const fast = await api<RecommendationList>(url(false));
        if (!current()) return;
        setData(fast); setLoaded(true);
        if (!fast.ai_available || fast.items.length < 2) return;
        setRefining(true);
        try {
          const smart = await api<RecommendationList>(url(true));
          if (current() && smart.ai_used) setData(smart);
        } catch { /* keep the rule-based list */ }
        finally { if (current()) setRefining(false); }
      } catch {
        if (current()) { setData(null); setLoaded(true); }
      }
    })();
  }, [refreshKey, hidden]);

  const hide = (id: number) => setHidden((prev) => {
    const next = [...prev.filter((x) => x !== id), id].slice(-MAX_HIDDEN);
    saveHidden(userId, next);
    return next;
  });
  const reset = () => { saveHidden(userId, []); setHidden([]); };

  const items = (data?.items ?? []).filter((r) => !hidden.includes(r.event.id));
  if (!loaded) return <p className="muted reco-status" role="status">Finding events for you…</p>;
  if (!items.length && !hidden.length) return null;

  return (
    <section className="reco" aria-labelledby="reco-title">
      <div className="reco-head">
        <div>
          <h2 id="reco-title">Recommended for you</h2>
          <p className="muted">
            {data?.cold_start ? "Popular events and ones starting soon. Join a few and these will get more personal."
              : data?.ai_used ? "Chosen for you with AI, from the events you've joined." : "Based on the events you've joined."}
          </p>
        </div>
        <span className="muted reco-status" role="status" aria-live="polite">{refining ? "Personalising…" : ""}</span>
      </div>
      <div className="reco-grid">
        {items.map((r) => (
          <article key={r.event.id} className="reco-card">
            <div className="reco-top">
              <span className="event-title">{r.event.title}</span>
              {MATCH_LABEL[r.match] && <span className={`tag ${r.match === "popular" ? "" : "open"}`}>{MATCH_LABEL[r.match]}</span>}
            </div>
            <span className="event-sub">{whenLabel(r.event)}{r.event.venue ? ` at ${r.event.venue}` : ""}</span>
            <span className="muted">{r.event.category} · by {r.event.organizer}</span>
            <p className="reco-why">
              {r.source === "ai" && <Sparkles size={14} aria-label="Written by AI" />}
              <span>{r.reason}</span>
            </p>
            {r.reasons.filter((x) => x !== r.reason).length > 0 && (
              <ul className="reco-facts">{r.reasons.filter((x) => x !== r.reason).map((x) => <li key={x}>{x}</li>)}</ul>
            )}
            {r.warning && <p className="notice">{r.warning}</p>}
            <div className="reco-actions">
              <button className="btn small" onClick={() => onOpen(r.event)}>View details</button>
              <button className="text-btn" onClick={() => hide(r.event.id)} aria-label={`Not interested in ${r.event.title}`}><X size={14} /> Not interested</button>
            </div>
          </article>
        ))}
      </div>
      {hidden.length > 0 && <button className="text-btn reco-reset" onClick={reset}>Show the {hidden.length} I hid</button>}
    </section>
  );
}
