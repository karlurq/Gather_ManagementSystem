import { useEffect, useRef, useState } from "react";
import { ArrowUp, Check, RotateCcw } from "lucide-react";
import { api, errText, timing, userTimezone, type AiStatus, type EventItem, type ProposedAction } from "./api";
import { Markdown } from "./ui";

type Card = ProposedAction & { state?: "applied" | "dismissed" | "error" | "busy"; note?: string };
type Msg = { role: "user" | "assistant"; content: string; actions?: Card[]; error?: boolean };
export const CHAT_PREFIX = "gather-chat-v2:";

const INTERRUPTED = "This was interrupted. Check whether the change was made before pressing Apply again.";
const load = (key: string): Msg[] => {
  try {
    // A card saved mid-"Applying…" would otherwise stay stuck with both buttons disabled.
    return (JSON.parse(sessionStorage.getItem(key) || "[]") as Msg[]).map((m) => ({
      ...m, actions: m.actions?.map((c): Card => c.state === "busy" ? { ...c, state: "error", note: INTERRUPTED } : c),
    }));
  } catch { return []; }
};
const save = (key: string, m: Msg[]) => { try { sessionStorage.setItem(key, JSON.stringify(m.slice(-40))); } catch { /* storage unavailable */ } };

export function Assistant({ userId, ai, events, seed, onSeedUsed, onApplied }: {
  userId: number; ai: AiStatus | null; events: EventItem[];
  seed: { text: string; n: number } | null; onSeedUsed: () => void; onApplied: (message: string) => void;
}) {
  const key = CHAT_PREFIX + userId;
  const [msgs, setMsgs] = useState<Msg[]>(() => load(key));
  const [check, setCheck] = useState<{ text: string; ok: boolean } | null>(null);
  const [checking, setChecking] = useState(false);
  const testConnection = async () => {
    setChecking(true); setCheck(null);
    try { setCheck({ text: (await api<{ message: string }>("/ai/test", { method: "POST" })).message, ok: true }); }
    catch (err) { setCheck({ text: errText(err), ok: false }); }
    finally { setChecking(false); }
  };
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const msgsRef = useRef(msgs);
  msgsRef.current = msgs;

  useEffect(() => { save(key, msgs); endRef.current?.scrollIntoView({ block: "end" }); }, [msgs, busy]);

  const run = async (history: Msg[]) => {
    setBusy(true);
    setMsgs(history); // show the question while the answer is on its way
    try {
      const payload = history.filter((m) => !m.error).slice(-20).map((m) => ({ role: m.role, content: m.content.slice(0, 20000) }));
      const r = await api<{ reply: string; actions: ProposedAction[] }>("/ai/chat", {
        method: "POST", body: JSON.stringify({ messages: payload, timezone: userTimezone() }),
      });
      setMsgs([...history, { role: "assistant", content: r.reply, actions: r.actions }]);
    } catch (err) {
      setMsgs([...history, { role: "assistant", content: errText(err, "The assistant couldn't answer."), error: true }]);
    } finally { setBusy(false); }
  };

  const send = (value: string) => {
    const v = value.trim();
    if (!v || busy) return;
    setText("");
    run([...msgsRef.current, { role: "user", content: v }]);
  };

  const sentSeed = useRef(0); // React may run an effect twice; each request must be sent once
  useEffect(() => {
    if (seed && ai?.enabled) { if (sentSeed.current !== seed.n) { sentSeed.current = seed.n; onSeedUsed(); send(seed.text); } }
    else if (seed && ai && !ai.enabled) onSeedUsed();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seed, ai]);

  const retry = () => {
    const history = msgsRef.current.filter((m) => !m.error);
    if (history.length) run(history);
  };

  const patchCard = (mi: number, id: string, patch: Partial<Card>) =>
    setMsgs((cur) => cur.map((m, i) => i !== mi ? m : { ...m, actions: m.actions?.map((c) => c.id === id ? { ...c, ...patch } : c) }));

  const apply = async (mi: number, card: Card) => {
    patchCard(mi, card.id, { state: "busy" });
    try {
      const r = await api<{ message: string }>("/ai/actions/execute", { method: "POST", body: JSON.stringify({ type: card.type, payload: card.payload }) });
      patchCard(mi, card.id, { state: "applied", note: r.message });
      onApplied(r.message);
    } catch (err) { patchCard(mi, card.id, { state: "error", note: errText(err) }); }
  };

  const next = events.find((e) => timing(e) !== "ended" && e.status !== "Cancelled");
  const suggestions = [
    "What needs my attention right now?",
    ...(events.length ? ["Which of my events are close to full?"] : ["Help me plan a new event"]),
    ...(next ? [`Who hasn't checked in for "${next.title}"?`, `Draft a run of show for "${next.title}"`] : []),
  ];

  return (
    <div className="assistant-page">
      <header className="page-head">
        <div>
          <h1>Assistant</h1>
          <p className="sub">Ask about your events and registrations, or have it make changes. It looks at your real data each time.</p>
        </div>
        {msgs.length > 0 && <button className="btn" disabled={busy} onClick={() => { setMsgs([]); setText(""); }}><RotateCcw size={14} /> New chat</button>}
      </header>

      {ai && !ai.enabled && (
        <div className="setup" role="status">
          <h2>Turn on the assistant</h2>
          <p>It needs a Google Gemini or OpenAI key. Add it to <code>backend/.env</code>, then restart the backend:</p>
          <pre>OPENAI_API_KEY=your-key-here</pre>
        </div>
      )}

      {ai?.enabled && (
        <div className="ai-check">
          <span>Using {ai.provider} ({ai.model})</span>
          <button className="text-btn" onClick={testConnection} disabled={checking}>{checking ? "Testing…" : "Test connection"}</button>
          {check && <p className={check.ok ? "ok-text" : "form-error"} role="status">{check.text}</p>}
        </div>
      )}

      <div className="thread" aria-live="polite">
        {!msgs.length && (
          <div className="starter">
            <p>Try one of these, or ask in your own words.</p>
            <div className="chips">{suggestions.map((s) => <button key={s} className="chip" disabled={!ai?.enabled || busy} onClick={() => send(s)}>{s}</button>)}</div>
          </div>
        )}
        {msgs.map((m, mi) => (
          <div key={mi} className={`msg ${m.role} ${m.error ? "error" : ""}`}>
            {m.role === "user" ? <p>{m.content}</p> : m.error ? (
              <><p>{m.content}</p><button className="text-btn" onClick={retry} disabled={busy}>Try again</button></>
            ) : <Markdown text={m.content} />}
            {m.actions?.map((c) => (
              <div key={c.id} className={`proposal ${c.state ?? ""}`}>
                <span>{c.summary}</span>
                {c.state === "applied" ? <b className="done"><Check size={14} /> {c.note}</b>
                  : c.state === "dismissed" ? <em>Dismissed</em>
                  : <div className="row-actions">
                      <button className="btn small primary" disabled={c.state === "busy"} onClick={() => apply(mi, c)}>{c.state === "busy" ? "Applying…" : "Apply"}</button>
                      <button className="btn small" disabled={c.state === "busy"} onClick={() => patchCard(mi, c.id, { state: "dismissed" })}>Dismiss</button>
                    </div>}
                {c.state === "error" && <p className="form-error">{c.note}</p>}
              </div>
            ))}
          </div>
        ))}
        {!busy && msgs[msgs.length - 1]?.role === "user" && (
          <div className="msg assistant"><p className="sub">This question didn't get an answer.</p><button className="text-btn" onClick={retry}>Try again</button></div>
        )}
        {busy && <div className="msg assistant typing" aria-label="The assistant is working"><span /><span /><span /></div>}
        <div ref={endRef} />
      </div>

      <form className="composer" onSubmit={(e) => { e.preventDefault(); send(text); }}>
        <textarea rows={1} value={text} disabled={!ai?.enabled} aria-label="Message the assistant"
          placeholder={ai?.enabled ? "Ask about your events…" : "Add an AI key to start chatting"}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } }} />
        <button className="send" type="submit" disabled={!text.trim() || busy || !ai?.enabled} aria-label="Send"><ArrowUp size={18} /></button>
      </form>
      <p className="fine">The assistant only helps with Gather and your events. Changes it suggests happen only when you press Apply.</p>
    </div>
  );
}
