import { useCallback, useEffect, useRef, useState } from "react";
import { Download, Pencil, Plus, Trash2, Wallet } from "lucide-react";
import {
  api, downloadCsv, errText, shortDate,
  type BudgetHealth, type BudgetItem, type BudgetOverview, type BudgetTotals, type EventBudget,
} from "./api";
import { Confirm, Empty, Modal, type ConfirmState } from "./ui";
import type { Ctx } from "./pages";

type Kind = BudgetItem["kind"];
const SUGGESTED: Record<Kind, string[]> = {
  expense: ["Venue", "Food and drinks", "Speakers", "Equipment", "Marketing", "Decor", "Staff", "Transport", "Printing", "Permits and fees", "Other"],
  income: ["Ticket sales", "Sponsorship", "Donation", "Grant", "Booth fees", "Other"],
};

const formatter = (currency: string) => {
  const f = new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: 2 });
  return (v: number | null) => (v === null ? "—" : f.format(v));
};
type Money = ReturnType<typeof formatter>;

const HEALTH: Record<BudgetHealth, { text: string; tag: string; stat?: "good" | "warn" | "bad" }> = {
  none: { text: "No budget", tag: "" },
  ok: { text: "On track", tag: "open", stat: "good" },
  near: { text: "Almost used", tag: "draft", stat: "warn" },
  over: { text: "Over budget", tag: "cancelled", stat: "bad" },
};
const HealthTag = ({ health }: { health: BudgetHealth }) => <span className={`tag ${HEALTH[health].tag}`}>{HEALTH[health].text}</span>;

/** How much of the budget the forecast uses. */
function Used({ totals }: { totals: Pick<BudgetTotals, "used_percent" | "health"> }) {
  if (totals.used_percent === null) return null;
  const tone = totals.health === "over" ? "full" : totals.health === "near" ? "near" : "";
  return (
    <div className="fill big" role="img" aria-label={`${totals.used_percent}% of the budget used`}>
      <i className={tone} style={{ width: `${Math.min(100, totals.used_percent)}%` }} />
    </div>
  );
}

function Stat({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: "good" | "warn" | "bad" }) {
  return (
    <div className={`stat money ${tone ?? ""}`}>
      <span>{label}</span>
      <b>{value}</b>
      {note && <small>{note}</small>}
    </div>
  );
}

function LimitModal({ data, onClose, onSaved }: { data: EventBudget; onClose: () => void; onSaved: (b: EventBudget, message: string) => void }) {
  const [value, setValue] = useState(data.summary.limit === null ? "" : String(data.summary.limit));
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const save = async (limit: string | null) => {
    setError(""); setSaving(true);
    try {
      const saved = await api<EventBudget>(`/events/${data.event.id}/budget`, { method: "PUT", body: JSON.stringify({ limit }) });
      onSaved(saved, limit === null ? "Budget removed." : "Budget saved.");
    } catch (err) { setError(errText(err, "Couldn't save the budget.")); setSaving(false); }
  };
  return (
    <Modal title={data.summary.limit === null ? "Set a budget" : "Change the budget"} onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); save(value); }}>
        <div className="form-grid one">
          <label>Most you plan to spend ({data.currency})
            <input type="number" inputMode="decimal" required min={0} max={1000000000} step="0.01" value={value} onChange={(e) => setValue(e.target.value)} />
            <span className="hint">Planned expenses so far: {formatter(data.currency)(data.summary.planned_expense)}</span>
          </label>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          {data.summary.limit !== null && <button type="button" className="btn danger-text push-left" disabled={saving} onClick={() => save(null)}>Remove budget</button>}
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save budget"}</button>
        </div>
      </form>
    </Modal>
  );
}

function ItemModal({ data, kind, item, onClose, onSaved }: {
  data: EventBudget; kind: Kind; item?: BudgetItem; onClose: () => void; onSaved: (b: EventBudget, message: string) => void;
}) {
  const [actual, setActual] = useState(item?.actual == null ? "" : String(item.actual));
  const [paid, setPaid] = useState(item?.paid ?? false);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const expense = kind === "expense";
  const used = data.categories.filter((c) => c.kind === kind).map((c) => c.name);
  const options = Array.from(new Map([...used, ...SUGGESTED[kind]].map((n) => [n.toLowerCase(), n])).values());

  const submit = async (form: HTMLFormElement) => {
    const fd = new FormData(form);
    setError(""); setSaving(true);
    try {
      const saved = await api<EventBudget>(item ? `/budget/items/${item.id}` : `/events/${data.event.id}/budget/items`, {
        method: item ? "PUT" : "POST",
        body: JSON.stringify({
          kind, description: String(fd.get("description")), category: String(fd.get("category")), vendor: String(fd.get("vendor")),
          notes: String(fd.get("notes")), planned: String(fd.get("planned")) || "0", actual: actual === "" ? null : actual,
          paid: actual !== "" && paid,
        }),
      });
      onSaved(saved, item ? "Changes saved." : expense ? "Expense added." : "Income added.");
    } catch (err) { setError(errText(err, "Couldn't save this line.")); setSaving(false); }
  };

  return (
    <Modal title={`${item ? "Edit" : "Add"} ${expense ? "expense" : "income"}`} onClose={onClose} wide>
      <form onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }}>
        <div className="form-grid">
          <label className="span2">What is it?
            <input name="description" required minLength={2} maxLength={180} defaultValue={item?.description} placeholder={expense ? "Lunch for participants" : "Gold sponsor"} />
          </label>
          <label>Category
            <input name="category" list="budget-categories" maxLength={60} defaultValue={item?.category} placeholder="Choose or type your own" />
            <datalist id="budget-categories">{options.map((c) => <option key={c} value={c} />)}</datalist>
          </label>
          <label><span>{expense ? "Supplier" : "From"} <span className="hint">optional</span></span>
            <input name="vendor" maxLength={160} defaultValue={item?.vendor} />
          </label>
          <label>Planned amount ({data.currency})
            <input type="number" inputMode="decimal" name="planned" required min={0} max={1000000000} step="0.01" defaultValue={item?.planned} />
          </label>
          <label><span>Actual amount <span className="hint">leave empty until known</span></span>
            <input type="number" inputMode="decimal" min={0} max={1000000000} step="0.01" value={actual} onChange={(e) => setActual(e.target.value)} />
          </label>
          <label className="span2 tick">
            <input type="checkbox" checked={actual !== "" && paid} disabled={actual === ""} onChange={(e) => setPaid(e.target.checked)} />
            {expense ? "Paid" : "Received"}
            {actual === "" && <span className="hint">enter the actual amount first</span>}
          </label>
          <label className="span2"><span>Notes <span className="hint">optional, e.g. receipt number</span></span>
            <textarea name="notes" rows={3} maxLength={1000} defaultValue={item?.notes} />
          </label>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={saving}>{saving ? "Saving…" : item ? "Save changes" : "Add"}</button>
        </div>
      </form>
    </Modal>
  );
}

function Lines({ data, kind, money, busy, onAdd, onEdit, onRemove, onPaid }: {
  data: EventBudget; kind: Kind; money: Money; busy: boolean; onAdd: () => void;
  onEdit: (i: BudgetItem) => void; onRemove: (i: BudgetItem) => void; onPaid: (i: BudgetItem) => void;
}) {
  const expense = kind === "expense";
  const items = data.items.filter((i) => i.kind === kind);
  const s = data.summary;
  const done = expense ? "Paid" : "Received";
  return (
    <section aria-labelledby={`bud-${kind}`}>
      <div className="section-head">
        <h2 id={`bud-${kind}`}>{expense ? "Expenses" : "Income"}</h2>
        <button className="text-btn" onClick={onAdd}><Plus size={14} /> Add {expense ? "expense" : "income"}</button>
      </div>
      {!items.length ? (
        <p className="sub">{expense ? "No expenses yet. Add what you expect to pay for." : "No income yet. Add ticket sales, sponsors or donations if the event has any."}</p>
      ) : (
        <div className="table-wrap">
          <table className="report">
            <thead><tr><th>Item</th><th className="num">Planned</th><th className="num">Actual</th><th>{done}</th><th><span className="sr">Actions</span></th></tr></thead>
            <tbody>
              {items.map((i) => (
                <tr key={i.id}>
                  <td><b>{i.description}</b><small>{i.category}{i.vendor ? ` · ${i.vendor}` : ""}</small>{i.notes && <small>{i.notes}</small>}</td>
                  <td className="num">{money(i.planned)}</td>
                  <td className="num">
                    {i.actual === null ? <span className="muted">Not yet</span> : money(i.actual)}
                    {!!i.difference && (
                      // Spending more is bad news; receiving more is good news.
                      <small className={(i.difference > 0) === expense ? "bad-text" : "ok-text"}>
                        {money(Math.abs(i.difference))} {i.difference > 0 ? "more" : "less"}
                      </small>
                    )}
                  </td>
                  <td>
                    {i.actual === null ? <span className="muted">—</span> : (
                      <button className={`check ${i.paid ? "on" : ""}`} aria-pressed={i.paid} disabled={busy} onClick={() => onPaid(i)}
                        aria-label={`${done}: ${i.description}`}>{i.paid ? done : `Mark ${done.toLowerCase()}`}</button>
                    )}
                  </td>
                  <td className="end">
                    <button className="icon-btn" onClick={() => onEdit(i)} aria-label={`Edit ${i.description}`}><Pencil size={15} /></button>
                    <button className="icon-btn" onClick={() => onRemove(i)} aria-label={`Remove ${i.description}`}><Trash2 size={15} /></button>
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td><b>Total</b></td>
                <td className="num"><b>{money(expense ? s.planned_expense : s.planned_income)}</b></td>
                <td className="num"><b>{money(expense ? s.actual_expense : s.actual_income)}</b></td>
                <td colSpan={2} />
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </section>
  );
}

function EventView({ data, ctx, onChange }: { data: EventBudget; ctx: Ctx; onChange: (b: EventBudget) => void }) {
  const money = formatter(data.currency);
  const s = data.summary;
  const [editing, setEditing] = useState<{ kind: Kind; item?: BudgetItem } | null>(null);
  const [limitOpen, setLimitOpen] = useState(false);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [busy, setBusy] = useState(false);
  const saved = (b: EventBudget, message: string) => { setEditing(null); setLimitOpen(false); onChange(b); ctx.say(message); };

  const remove = (i: BudgetItem) => setConfirm({
    title: "Remove this line?", confirm: "Remove", danger: true, body: `“${i.description}” will be removed from the budget.`,
    run: async () => {
      try { saved(await api<EventBudget>(`/budget/items/${i.id}`, { method: "DELETE" }), "Removed."); }
      catch (err) { ctx.say(errText(err), "error"); }
    },
  });
  const togglePaid = async (i: BudgetItem) => {
    setBusy(true);
    try {
      const { kind, category, description, vendor, notes, planned, actual } = i;
      const b = await api<EventBudget>(`/budget/items/${i.id}`, {
        method: "PUT", body: JSON.stringify({ kind, category, description, vendor, notes, planned, actual, paid: !i.paid }),
      });
      onChange(b);
    } catch (err) { ctx.say(errText(err), "error"); }
    finally { setBusy(false); }
  };
  const exportCsv = () => downloadCsv(`${data.event.title}-budget.csv`, [
    ["Type", "Category", "Item", "Supplier / source", `Planned (${data.currency})`, `Actual (${data.currency})`, "Paid / received", "Notes"],
    ...data.items.map((i) => [i.kind === "expense" ? "Expense" : "Income", i.category, i.description, i.vendor, i.planned, i.actual ?? "", i.paid ? "Yes" : "No", i.notes]),
  ]);
  const lines = { data, money, busy, onEdit: (i: BudgetItem) => setEditing({ kind: i.kind, item: i }), onRemove: remove, onPaid: togglePaid };

  return (
    <div className="budget-body">
      <div className="budget-bar">
        <HealthTag health={s.health} />
        <div className="row-actions">
          <button className="btn" onClick={() => setLimitOpen(true)}><Wallet size={15} /> {s.limit === null ? "Set budget" : "Change budget"}</button>
          <button className="btn" onClick={exportCsv} disabled={!data.items.length}><Download size={15} /> Export CSV</button>
          <button className="btn primary" onClick={() => setEditing({ kind: "expense" })}><Plus size={15} /> Add expense</button>
        </div>
      </div>

      {s.health === "over" && <p className="notice att-notice" role="status">Expected spending is {money(Math.abs(s.remaining ?? 0))} over the budget.</p>}
      {data.event.status !== "Cancelled" && s.limit !== null && s.planned_expense > s.limit && s.health !== "over" && (
        <p className="notice att-notice">The plan adds up to {money(s.planned_expense)}, more than the budget, but actual costs so far bring the forecast back under it.</p>
      )}

      <div className="stats">
        <Stat label="Budget" value={money(s.limit)} note={s.limit === null ? "not set yet" : `plan: ${money(s.planned_expense)}`} />
        <Stat label="Forecast spend" value={money(s.forecast_expense)} note={`${money(s.actual_expense)} actual so far`} />
        <Stat label={s.remaining !== null && s.remaining < 0 ? "Over by" : "Remaining"} value={money(s.remaining === null ? null : Math.abs(s.remaining))}
          note={s.limit === null ? "set a budget to see this" : s.used_percent === null ? "the budget is zero" : `${s.used_percent}% used`} tone={HEALTH[s.health].stat} />
        <Stat label="Forecast result" value={money(s.forecast_net)} note={`income ${money(s.forecast_income)} minus spending`}
          tone={s.forecast_income > 0 ? (s.forecast_net < 0 ? "bad" : "good") : undefined} />
      </div>
      <div className="att-bar">
        <Used totals={s} />
        <p className="muted">
          {[s.outstanding_expense > 0 && `${money(s.outstanding_expense)} still to pay`,
            s.outstanding_income > 0 && `${money(s.outstanding_income)} still to receive`,
            s.awaiting_actual > 0 && `${s.awaiting_actual} line${s.awaiting_actual === 1 ? "" : "s"} without an actual amount`,
            s.cost_per_person !== null && s.forecast_expense > 0 && `${money(s.cost_per_person)} per registered person`]
            .filter(Boolean).join(" · ")}
        </p>
      </div>

      <Lines {...lines} kind="expense" onAdd={() => setEditing({ kind: "expense" })} />
      <Lines {...lines} kind="income" onAdd={() => setEditing({ kind: "income" })} />

      {data.categories.length > 0 && (
        <section aria-labelledby="bud-cat">
          <h2 id="bud-cat">By category</h2>
          <div className="table-wrap">
            <table className="report">
              <thead><tr><th>Category</th><th>Type</th><th className="num">Planned</th><th className="num">Actual</th><th className="num">Forecast</th></tr></thead>
              <tbody>
                {data.categories.map((c) => (
                  <tr key={`${c.kind}-${c.name}`}>
                    <td><b>{c.name}</b><small>{c.items} line{c.items === 1 ? "" : "s"}</small></td>
                    <td>{c.kind === "expense" ? "Expense" : "Income"}</td>
                    <td className="num">{money(c.planned)}</td>
                    <td className="num">{money(c.actual)}</td>
                    <td className="num">{money(c.forecast)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <p className="muted budget-note">
        {data.event.status === "Cancelled" ? "This event is cancelled, so the forecast counts only actual amounts."
          : "Forecast uses the actual amount where you have entered one, and the planned amount otherwise."}
      </p>

      {editing && <ItemModal data={data} kind={editing.kind} item={editing.item} onClose={() => setEditing(null)} onSaved={saved} />}
      {limitOpen && <LimitModal data={data} onClose={() => setLimitOpen(false)} onSaved={saved} />}
      {confirm && <Confirm state={confirm} onClose={() => setConfirm(null)} />}
    </div>
  );
}

function AllEvents({ data, open }: { data: BudgetOverview; open: (id: number) => void }) {
  const money = formatter(data.currency);
  const t = data.totals;
  // Events with money recorded come first (newest first), then the ones still to be budgeted.
  const used = (r: BudgetOverview["events"][number]) => Number(r.items > 0 || r.limit !== null);
  const rows = [...data.events].sort((a, b) => used(b) - used(a) || +new Date(b.starts_at) - +new Date(a.starts_at));
  return (
    <div className="budget-body">
      <div className="stats">
        <Stat label="Budgeted" value={money(t.limit)} note={`${t.budgeted_events} event${t.budgeted_events === 1 ? "" : "s"} with a budget`} />
        <Stat label="Forecast spend" value={money(t.forecast_expense)} note={`${money(t.actual_expense)} actual so far`} />
        <Stat label="Forecast income" value={money(t.forecast_income)} note={`${money(t.actual_income)} actual so far`} />
        <Stat label="Forecast result" value={money(t.forecast_net)} note={t.over_budget ? `${t.over_budget} over budget` : "income minus spending"}
          tone={t.over_budget || (t.forecast_income > 0 && t.forecast_net < 0) ? "bad" : undefined} />
      </div>
      <p className="muted budget-note">Spending and income cover all your events.
        {t.remaining !== null && ` Events with a budget (cancelled ones aside) have ${money(Math.abs(t.remaining))} ${t.remaining < 0 ? "more expected than budgeted" : "left"} between them.`}</p>
      <section aria-label="Budget by event">
        <div className="table-wrap">
          <table className="report">
            <thead><tr><th>Event</th><th className="num">Budget</th><th className="num">Forecast spend</th><th className="num">Income</th><th>Status</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td><button className="link" onClick={() => open(r.id)}>{r.title}</button><small>{shortDate(r.starts_at)}{r.status === "Cancelled" || r.status === "Draft" ? ` · ${r.status}` : ""}</small></td>
                  <td className="num">{money(r.limit)}</td>
                  <td className="num">{money(r.forecast_expense)}{r.used_percent !== null && <small>{r.used_percent}% of budget</small>}</td>
                  <td className="num">{money(r.forecast_income)}</td>
                  <td><div className="meter budget-meter"><span><HealthTag health={r.health} /></span><Used totals={r} /></div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

export function Budget({ ctx }: { ctx: Ctx }) {
  // Which event is open, or null for the all-events summary.
  const [eventId, setEventId] = useState<number | null>(ctx.budgetId);
  const [overview, setOverview] = useState<BudgetOverview | null>(null);
  const [detail, setDetail] = useState<EventBudget | null>(null);
  const [error, setError] = useState("");
  const request = useRef(0); // ignore answers that arrive after the person switched event
  const chosen = eventId !== null && (!ctx.loaded || ctx.events.some((e) => e.id === eventId)) ? eventId : null;

  const load = useCallback(async () => {
    const mine = ++request.current;
    try {
      if (chosen === null) {
        const data = await api<BudgetOverview>("/budget");
        if (mine === request.current) { setOverview(data); setError(""); }
      } else {
        const data = await api<EventBudget>(`/events/${chosen}/budget`);
        if (mine === request.current) { setDetail(data); setError(""); }
      }
    } catch (err) {
      if (mine === request.current) setError(errText(err));
    }
  }, [chosen]);
  // Also reload when the app reloads its events (an edit, a sign-up, a deletion).
  useEffect(() => { load(); }, [load, ctx.events]);
  useEffect(() => { setError(""); }, [chosen]);

  const changed = (b: EventBudget) => {
    request.current++; // this is newer than anything still on its way
    setDetail(b);
    ctx.reload(); // refreshes the "over budget" alert on Today
  };
  const shown = detail && detail.event.id === chosen ? detail : null;
  const empty = ctx.loaded && !ctx.events.length;

  return (
    <>
      <header className="page-head">
        <div>
          <h1>Budget</h1>
          <p className="sub">What each event is meant to cost, what it really costs, and what comes in.</p>
        </div>
      </header>

      {empty ? (
        <Empty title="No events yet" action={<button className="btn primary" onClick={ctx.newEvent}>Create an event</button>}>
          Budgets belong to events, so create one first.
        </Empty>
      ) : (
        <>
          <div className="toolbar">
            <select aria-label="Event" value={chosen ?? ""} onChange={(e) => setEventId(e.target.value ? Number(e.target.value) : null)}>
              <option value="">All events</option>
              {ctx.events.map((e) => <option key={e.id} value={e.id}>{e.title}</option>)}
            </select>
          </div>
          {error && <div className="banner flat" role="alert"><span>{error}</span><button className="btn small" onClick={load}>Try again</button></div>}
          {chosen === null
            ? overview ? <AllEvents data={overview} open={setEventId} /> : !error && <p className="sub">Loading budgets…</p>
            : shown ? <EventView key={shown.event.id} data={shown} ctx={ctx} onChange={changed} /> : !error && <p className="sub">Loading budget…</p>}
        </>
      )}
    </>
  );
}
