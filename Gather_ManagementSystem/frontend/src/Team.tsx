import { useCallback, useEffect, useRef, useState } from "react";
import { Copy, Download, ListPlus, Mail, Pencil, Plus, Printer, RefreshCw, Trash2, UserPlus, Wand2, X } from "lucide-react";
import { api, downloadCsv, errText, fromInput, shortDate, timeLabel, timing, toInput, whenLabel } from "./api";
import { Confirm, Empty, Modal, type ConfirmState } from "./ui";
import type { Ctx } from "./pages";
import {
  AREAS, ASSIGNMENT_TAG, inviteText, lines, PHASES, TASK_STATUS,
  type Assignment, type EventRole, type EventTeam, type RoleTemplate, type Task, type TaskStatus, type TeamMember,
} from "./teamApi";

const send = <T,>(path: string, method: string, body?: unknown) =>
  api<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

export const shift = (r: { starts_at: string; ends_at: string }) => {
  const sameDay = new Date(r.starts_at).toDateString() === new Date(r.ends_at).toDateString();
  return `${shortDate(r.starts_at)}, ${timeLabel(r.starts_at)} to ${sameDay ? "" : `${shortDate(r.ends_at)}, `}${timeLabel(r.ends_at)}`;
};

/** The first few of a long list, so the summary stays readable. */
const some = (names: string[], most = 4) =>
  names.length > most ? `${names.slice(0, most).join(", ")} and ${names.length - most} more` : names.join(", ");

export function TeamPage({ ctx }: { ctx: Ctx }) {
  const [tab, setTab] = useState<"plan" | "people">("plan");
  const [members, setMembers] = useState<TeamMember[] | null>(null);
  const [error, setError] = useState("");
  const loadMembers = useCallback(async () => {
    try { setMembers(await api<TeamMember[]>("/team")); setError(""); }
    catch (err) { setError(errText(err)); }
  }, []);
  useEffect(() => { loadMembers(); }, [loadMembers]);
  return (
    <>
      <header className="page-head">
        <div><h1>Team &amp; roles</h1><p className="sub">Decide who handles what, see what is still uncovered, and track it to done.</p></div>
        <div className="seg no-print" role="tablist" aria-label="Team views">
          {([["plan", "Event plan"], ["people", "People"]] as const).map(([k, label]) =>
            <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{label}</button>)}
        </div>
      </header>
      {error && <div className="banner flat" role="alert"><span>{error}</span><button className="btn small" onClick={loadMembers}>Try again</button></div>}
      {tab === "plan" ? <Plan ctx={ctx} members={members ?? []} onChanged={loadMembers} onPeople={() => setTab("people")} />
        : <People ctx={ctx} members={members} onChanged={loadMembers} />}
    </>
  );
}

/* ---------------- one event's plan ---------------- */
type Open =
  | { kind: "role"; role?: EventRole } | { kind: "task"; task?: Task; roleId?: number; status?: TaskStatus }
  | { kind: "template" } | null;

function Plan({ ctx, members, onChanged, onPeople }: { ctx: Ctx; members: TeamMember[]; onChanged: () => void; onPeople: () => void }) {
  // The soonest event that isn't over, unless one was asked for.
  const sorted = [...ctx.events].sort((a, b) => a.starts_at.localeCompare(b.starts_at));
  const current = sorted.filter((e) => e.status !== "Cancelled" && e.status !== "Completed" && timing(e) !== "ended");
  const fallback = (current[0] ?? sorted[sorted.length - 1])?.id ?? null;
  const [picked, setPicked] = useState<number | null>(ctx.teamId);
  const id = picked !== null && ctx.events.some((e) => e.id === picked) ? picked : fallback;
  const [plan, setPlan] = useState<EventTeam | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<Open>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const request = useRef(0);

  const load = useCallback(async () => {
    if (id === null) return;
    const mine = ++request.current;
    try {
      const next = await api<EventTeam>(`/events/${id}/team`);
      if (mine === request.current) { setPlan(next); setError(""); }
    } catch (err) { if (mine === request.current) setError(errText(err)); }
  }, [id]);
  // ctx.events changes when the app reloads (an edit, a reply from a team member), so the plan follows.
  useEffect(() => { load(); }, [load, ctx.events]);

  /** Take the plan a change returned, then refresh the alerts on Today and each person's workload. */
  const accept = (next: EventTeam, message?: string) => {
    request.current++; setPlan(next); setError("");
    if (message) ctx.say(message);
    onChanged(); ctx.reload();
  };
  const change = async (path: string, method: string, body?: unknown, message?: string | ((next: EventTeam) => string)) => {
    try { const next = await send<EventTeam>(path, method, body); accept(next, typeof message === "function" ? message(next) : message); }
    catch (err) { ctx.say(errText(err), "error"); load(); }
  };

  if (!ctx.events.length) return (
    <Empty title={ctx.loaded ? "No events yet" : "Loading…"} action={ctx.loaded ? <button className="btn primary" onClick={ctx.newEvent}>Create an event</button> : undefined}>
      Create an event first, then decide who handles each part of it.
    </Empty>
  );
  const shown = plan && plan.event.id === id ? plan : null;
  const closed = shown?.event.status === "Cancelled" || shown?.event.status === "Completed";
  const s = shown?.summary;

  const exportCsv = (p: EventTeam) => downloadCsv(`${p.event.title}-team-plan.csv`, [
    ["Area", "Role", "Shift start", "Shift end", "Station", "Reports to", "Person", "Duty", "Reply", "Phone", "Email", "Responsibilities"],
    ...p.roles.flatMap((r) => (r.assignments.length ? r.assignments : [null]).map((a) =>
      [r.area, r.name, r.starts_at, r.ends_at, r.location, r.reports_to ?? "Organizer", a?.full_name ?? "UNASSIGNED", a?.duty ?? "",
        a ? ASSIGNMENT_TAG[a.status][0] : "", a?.phone ?? "", a?.email ?? "", lines(r.responsibilities).join("; ")])),
    [], ["Phase", "Task", "Role", "Person", "Due", "Priority", "Status", "Note"],
    ...p.tasks.map((t) => [t.phase, t.title, t.role ?? "", t.member ?? "", t.due_at ?? "", t.priority, t.status, t.status_note]),
  ]);

  return (
    <div className="team-plan">
      <div className="toolbar">
        <select aria-label="Event" value={id ?? ""} onChange={(e) => { setPicked(Number(e.target.value)); setOpen(null); }}>
          {sorted.map((e) => <option key={e.id} value={e.id}>{e.title} ({shortDate(e.starts_at)})</option>)}
        </select>
        {shown && (
          <div className="row-actions no-print">
            <button className="btn" onClick={() => setOpen({ kind: "template" })} disabled={closed}><Wand2 size={15} /> Use a role set</button>
            <button className="btn" onClick={() => setOpen({ kind: "role" })} disabled={closed}><Plus size={15} /> Add role</button>
            <button className="btn" onClick={() => setOpen({ kind: "task" })}><ListPlus size={15} /> Add task</button>
          </div>
        )}
      </div>
      {error && <div className="banner flat" role="alert"><span>{error}</span><button className="btn small" onClick={load}>Try again</button></div>}
      {!shown && !error && <p className="sub">Loading…</p>}
      {shown && s && (
        <>
          <p className="tm-when">{shown.event.title} · {whenLabel(shown.event)}{shown.event.venue ? ` at ${shown.event.venue}` : ""}</p>
          {closed && <p className="notice att-notice">This event is {shown.event.status.toLowerCase()}, so roles are closed. Tasks can still be updated.</p>}
          <div className="stats">
            <Stat label="Positions filled" value={`${s.filled}/${s.needed}`} tone={s.unfilled ? "bad" : s.needed ? "good" : undefined} note={s.unfilled ? `${s.unfilled} still open` : s.needed ? "Everyone placed" : "No roles yet"} />
            <Stat label="Confirmed" value={`${s.confirmed}/${s.needed}`} tone={s.pending ? "warn" : undefined} note={s.pending ? `${s.pending} awaiting reply` : "No replies pending"} />
            <Stat label="Tasks done" value={`${s.done}/${s.tasks}`} note={s.overdue ? `${s.overdue} overdue` : "None overdue"} tone={s.overdue ? "bad" : undefined} />
            <Stat label="Readiness" value={s.readiness === null ? "—" : `${s.readiness}%`} note="Confirmed places and finished tasks" />
          </div>
          {(s.open_roles.length > 0 || s.blocked > 0 || s.unowned > 0) && (
            <ul className="tm-gaps">
              {s.open_roles.length > 0 && <li><b>Uncovered:</b> {s.open_roles.map((r) => `${r.name} (${r.short})`).join(", ")}</li>}
              {s.blocked > 0 && <li><b>Blocked:</b> {shown.tasks.filter((t) => t.status === "blocked").map((t) => `${t.title}: ${t.status_note}`).join("; ")}</li>}
              {s.unowned > 0 && <li><b>{s.unowned} task{s.unowned === 1 ? " has" : "s have"} nobody:</b> {some(shown.tasks.filter((t) => !t.owned && t.status !== "done").map((t) => t.title))}</li>}
            </ul>
          )}

          <section aria-labelledby="who">
            <div className="section-head">
              <h2 id="who">Who handles what</h2>
              {shown.roles.length > 0 && (
                <span className="row-actions no-print">
                  <button className="text-btn" onClick={() => exportCsv(shown)}><Download size={14} /> Export CSV</button>
                  <button className="text-btn" onClick={() => window.print()}><Printer size={14} /> Print</button>
                </span>
              )}
            </div>
            {!shown.roles.length && (
              <Empty title="No roles yet" action={closed ? undefined : <div className="row-actions">
                <button className="btn primary" onClick={() => setOpen({ kind: "template" })}><Wand2 size={15} /> Start from a role set</button>
                <button className="btn" onClick={() => setOpen({ kind: "role" })}>Add one role</button></div>}>
                A role set adds the usual jobs, their responsibilities and a task list with deadlines. You can change all of it.
              </Empty>
            )}
            {shown.roles.length > 0 && !members.some((m) => m.active) && (
              <p className="notice att-notice no-print">Add the people you work with, then assign them. <button className="text-btn" onClick={onPeople}>Go to People</button></p>
            )}
            {Array.from(new Set([...AREAS, ...shown.roles.map((r) => r.area)])).map((area) => {
              const roles = shown.roles.filter((r) => r.area === area);
              return !roles.length ? null : (
                <div key={area} className="tm-area">
                  <h3>{area}</h3>
                  <div className="tm-roles">
                    {roles.map((r) => (
                      <RoleCard key={r.id} role={r} members={members} closed={closed} change={change}
                        onEdit={() => setOpen({ kind: "role", role: r })}
                        onTask={() => setOpen({ kind: "task", roleId: r.id })}
                        onDelete={() => setConfirm({
                          title: "Delete this role?", confirm: "Delete role", danger: true,
                          body: `${r.name} and its ${r.assignments.length} assignment${r.assignments.length === 1 ? "" : "s"} will be removed. Its tasks stay, without a role.`,
                          run: () => change(`/roles/${r.id}`, "DELETE", undefined, "Role deleted."),
                        })} />
                    ))}
                  </div>
                </div>
              );
            })}
          </section>

          <section aria-labelledby="reports" className="tm-reports">
            <h2 id="reports">Reports from your team</h2>
            {!shown.submissions.length && <p className="sub">Nothing submitted yet. When a team member presses <b>Submit</b> on their team page, you are told here, in your notifications and by email.</p>}
            {shown.submissions.length > 0 && (
              <ul className="tm-submissions">
                {shown.submissions.map((x) => (
                  <li key={x.id}>
                    <div className="who">
                      <b>{x.full_name}</b>
                      <small>{x.roles_confirmed} role{x.roles_confirmed === 1 ? "" : "s"} confirmed · {x.tasks_done} of {x.tasks_total} tasks finished{x.blocked > 0 && <span className="bad-text"> · {x.blocked} blocked</span>}</small>
                      {x.note && <small>“{x.note}”</small>}
                    </div>
                    <time dateTime={x.submitted_at}>{shortDate(x.submitted_at)}, {timeLabel(x.submitted_at)}</time>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section aria-labelledby="tasks">
            <h2 id="tasks">Tasks</h2>
            {!shown.tasks.length && <p className="sub">No tasks yet. Add the things that must happen before, during and after the event.</p>}
            {PHASES.map(([phase, label]) => {
              const tasks = shown.tasks.filter((t) => t.phase === phase);
              return !tasks.length ? null : (
                <div key={phase} className="tm-phase">
                  <h3>{label}</h3>
                  <ul className="tm-tasks">
                    {tasks.map((t) => (
                      <li key={t.id} className={t.status === "done" ? "done" : ""}>
                        <div className="tm-task-text">
                          <b>{t.title} {t.priority === "high" && t.status !== "done" && <span className="tag draft">High</span>}
                            {t.overdue && <span className="tag cancelled">Overdue</span>}</b>
                          <small>
                            {t.owned ? [t.member, t.role].filter(Boolean).join(" · ") : <span className="warn-text">{t.role ? `${t.role}: nobody assigned` : "Nobody assigned"}</span>}
                            {t.due_at && ` · due ${shortDate(t.due_at)}, ${timeLabel(t.due_at)}`}
                          </small>
                          {t.details && <small>{t.details}</small>}
                          {t.status_note && <small className={t.status === "blocked" ? "bad-text" : ""}>{t.status_note}</small>}
                        </div>
                        <span className="print-only">{TASK_STATUS.find(([k]) => k === t.status)![1]}</span>
                        <select className={`tm-status ${t.status} no-print`} aria-label={`Status of ${t.title}`} value={t.status}
                          onChange={(e) => {
                            const status = e.target.value as TaskStatus;
                            if (status === "blocked") setOpen({ kind: "task", task: t, status }); // needs a reason
                            else change(`/tasks/${t.id}`, "PUT", taskBody(t, { status, status_note: "" }));
                          }}>
                          {TASK_STATUS.map(([k, text]) => <option key={k} value={k}>{text}</option>)}
                        </select>
                        <button className="icon-btn no-print" aria-label={`Edit ${t.title}`} onClick={() => setOpen({ kind: "task", task: t })}><Pencil size={15} /></button>
                        <button className="icon-btn no-print" aria-label={`Delete ${t.title}`} onClick={() => setConfirm({
                          title: "Delete this task?", confirm: "Delete task", danger: true, body: `“${t.title}” will be removed.`,
                          run: () => change(`/tasks/${t.id}`, "DELETE", undefined, "Task deleted."),
                        })}><Trash2 size={15} /></button>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </section>

          {open?.kind === "template" && <TemplateModal eventId={shown.event.id} onClose={() => setOpen(null)}
            onSaved={(p) => { setOpen(null); accept(p, "Roles and tasks added. Now assign your people."); }} />}
          {open?.kind === "role" && <RoleModal plan={shown} role={open.role} onClose={() => setOpen(null)}
            onSaved={(p) => { setOpen(null); accept(p, open.role ? "Role saved." : "Role added."); }} />}
          {open?.kind === "task" && <TaskModal plan={shown} task={open.task} roleId={open.roleId} status={open.status} onClose={() => setOpen(null)}
            onSaved={(p) => { setOpen(null); accept(p, open.task ? "Task saved." : "Task added."); }} />}
        </>
      )}
      {confirm && <Confirm state={confirm} onClose={() => setConfirm(null)} />}
    </div>
  );
}

function Stat({ label, value, note, tone }: { label: string; value: string; note: string; tone?: "good" | "warn" | "bad" }) {
  return <div className={`stat ${tone ?? ""}`}><span>{label}</span><b>{value}</b><small>{note}</small></div>;
}

function RoleCard({ role, members, closed, change, onEdit, onDelete, onTask }: {
  role: EventRole; members: TeamMember[]; closed: boolean; onEdit: () => void; onDelete: () => void; onTask: () => void;
  change: (path: string, method: string, body?: unknown, message?: string | ((next: EventTeam) => string)) => Promise<void>;
}) {
  const [memberId, setMemberId] = useState("");
  const [duty, setDuty] = useState<"primary" | "backup">("primary");
  const [busy, setBusy] = useState(false);
  const filled = role.assignments.filter((a) => a.duty === "primary" && a.status !== "declined").length;
  const free = members.filter((m) => m.active && !role.assignments.some((a) => a.member_id === m.id));
  const full = filled >= role.headcount;
  // A full role can only take a backup.
  const effective = full ? "backup" : duty;
  const clash = role.busy[memberId];
  const assign = async () => {
    setBusy(true);
    await change(`/roles/${role.id}/assignments`, "POST", { member_id: Number(memberId), duty: effective }, (p) => inviteText(p.invite));
    setMemberId(""); setBusy(false);
  };
  const people = [...role.assignments].sort((a, b) => (a.duty === b.duty ? 0 : a.duty === "primary" ? -1 : 1));
  return (
    <article className={`tm-role ${full ? "" : "open"}`} aria-label={role.name}>
      <div className="tm-role-head">
        <h4>{role.name}</h4>
        <span className={`tag ${full ? "open" : "cancelled"}`}>{filled} of {role.headcount} filled</span>
        <span className="tm-role-tools no-print">
          <button className="icon-btn" onClick={onEdit} aria-label={`Edit ${role.name}`}><Pencil size={15} /></button>
          <button className="icon-btn" onClick={onDelete} aria-label={`Delete ${role.name}`}><Trash2 size={15} /></button>
        </span>
      </div>
      <p className="tm-meta">
        {shift(role)}{role.custom_shift ? "" : " (event hours)"}
        {role.location && <> · Post: {role.location}</>}
        <> · Reports to {role.reports_to ?? "the organizer"}</>
      </p>
      {role.responsibilities && <ul className="tm-duties">{lines(role.responsibilities).map((l, i) => <li key={i}>{l}</li>)}</ul>}
      {people.length > 0 && (
        <ul className="tm-people">
          {people.map((a) => <PersonRow key={a.id} a={a} role={role} closed={closed} change={change} />)}
        </ul>
      )}
      <div className="tm-assign no-print">
        {!closed && free.length > 0 && (
          <>
            <select aria-label={`Person for ${role.name}`} value={memberId} onChange={(e) => setMemberId(e.target.value)}>
              <option value="">Assign a person…</option>
              {free.map((m) => <option key={m.id} value={m.id}>{m.full_name}{role.busy[m.id] ? " (busy then)" : m.skills ? ` · ${m.skills}` : ""}</option>)}
            </select>
            <select aria-label="As main or backup" value={effective} onChange={(e) => setDuty(e.target.value as "primary" | "backup")}>
              <option value="primary" disabled={full}>Main</option>
              <option value="backup">Backup</option>
            </select>
            <button className="btn small primary" disabled={!memberId || busy || (!!clash && effective === "primary")} onClick={assign}><UserPlus size={14} /> Assign</button>
          </>
        )}
        <button className="text-btn" onClick={onTask}><ListPlus size={14} /> Task</button>
        {clash && <small className="warn-text">Busy then: {clash}.{effective === "primary" ? " Pick someone else or add as backup." : ""}</small>}
      </div>
    </article>
  );
}

function PersonRow({ a, role, closed, change }: {
  a: Assignment; role: EventRole; closed: boolean; change: (path: string, method: string, body?: unknown, message?: string | ((next: EventTeam) => string)) => Promise<void>;
}) {
  const [label, tone] = ASSIGNMENT_TAG[a.status];
  return (
    <li>
      <span className="who">
        <b>{a.full_name} {a.duty === "backup" && <span className="tag">Backup</span>}</b>
        <small>{[a.phone || a.email, a.linked ? "" : "no account linked"].filter(Boolean).join(" · ")}</small>
        {a.decline_reason && <small>Reason: {a.decline_reason}</small>}
        {a.clash && <small className="bad-text">Double-booked: {a.clash}</small>}
      </span>
      <span className="print-only">{label}</span>
      <select className={`tm-status ${tone} no-print`} aria-label={`Reply from ${a.full_name}`} value={a.status} disabled={closed}
        title="Record a reply given to you in person"
        onChange={(e) => change(`/assignments/${a.id}`, "PATCH", { status: e.target.value })}>
        {Object.entries(ASSIGNMENT_TAG).map(([k, [text]]) => <option key={k} value={k}>{text}</option>)}
      </select>
      {!closed && <button className="text-btn no-print" onClick={() => change(`/assignments/${a.id}`, "PATCH", { duty: a.duty === "primary" ? "backup" : "primary" })}>
        {a.duty === "primary" ? "Make backup" : "Make main"}</button>}
      <button className="icon-btn no-print" aria-label={`Remove ${a.full_name} from ${role.name}`}
        onClick={() => change(`/assignments/${a.id}`, "DELETE", undefined, `${a.full_name} removed.`)}><X size={15} /></button>
    </li>
  );
}

const taskBody = (t: Task, changes: Partial<Task>) => {
  const v = { ...t, ...changes };
  return { title: v.title, details: v.details, role_id: v.role_id, member_id: v.member_id, phase: v.phase,
    due_at: v.due_at, priority: v.priority, status: v.status, status_note: v.status_note };
};

/** Shared save handling for the three forms on this page. */
function useSave(onSaved: (p: EventTeam) => void) {
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const save = async (path: string, method: string, body: unknown) => {
    setError(""); setSaving(true);
    try { onSaved(await send<EventTeam>(path, method, body)); }
    catch (err) { setError(errText(err, "Couldn't save.")); setSaving(false); }
  };
  return { error, saving, save };
}

function TemplateModal({ eventId, onClose, onSaved }: { eventId: number; onClose: () => void; onSaved: (p: EventTeam) => void }) {
  const [sets, setSets] = useState<RoleTemplate[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const { error, saving, save } = useSave(onSaved);
  useEffect(() => { api<RoleTemplate[]>("/role-templates").then(setSets).catch((e) => setLoadError(errText(e))); }, []);
  return (
    <Modal title="Use a role set" onClose={onClose} wide>
      <p className="sub">Adds each role with its responsibilities, shift and tasks. Roles you already have are left as they are.</p>
      <div className="tm-sets">
        {sets?.map((t) => (
          <div key={t.key} className="tm-set">
            <div><b>{t.label}</b><small>{t.description}</small><small>{t.roles.join(", ")}</small></div>
            <button className="btn" disabled={saving} onClick={() => save(`/events/${eventId}/team/template`, "POST", { template: t.key })}>Add {t.roles.length} roles</button>
          </div>
        ))}
      </div>
      {(error || loadError) && <p className="form-error" role="alert">{error || loadError}</p>}
    </Modal>
  );
}

function RoleModal({ plan, role, onClose, onSaved }: { plan: EventTeam; role?: EventRole; onClose: () => void; onSaved: (p: EventTeam) => void }) {
  const [custom, setCustom] = useState(role?.custom_shift ?? false);
  const { error, saving, save } = useSave(onSaved);
  const submit = (form: HTMLFormElement) => {
    const fd = new FormData(form);
    const text = (k: string) => String(fd.get(k) ?? "");
    save(role ? `/roles/${role.id}` : `/events/${plan.event.id}/roles`, role ? "PUT" : "POST", {
      name: text("name"), area: text("area"), headcount: Number(text("headcount")), location: text("location"),
      reports_to_id: text("reports_to") ? Number(text("reports_to")) : null, responsibilities: text("responsibilities"),
      starts_at: custom ? fromInput(text("starts_at")) : null, ends_at: custom ? fromInput(text("ends_at")) : null,
    });
  };
  return (
    <Modal title={role ? "Edit role" : "Add role"} onClose={onClose} wide>
      <form onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }}>
        <div className="form-grid">
          <label>Role name<input name="name" required minLength={2} maxLength={100} defaultValue={role?.name} placeholder="Registration desk" /></label>
          <label>Area<input name="area" list="team-areas" maxLength={60} defaultValue={role?.area} placeholder="Choose or type your own" />
            <datalist id="team-areas">{AREAS.map((a) => <option key={a} value={a} />)}</datalist></label>
          <label>People needed<input name="headcount" type="number" required min={1} max={100} defaultValue={role?.headcount ?? 1} /></label>
          <label><span>Post or station <span className="hint">optional</span></span><input name="location" maxLength={120} defaultValue={role?.location} placeholder="Main entrance" /></label>
          <label className="span2">Reports to
            <select name="reports_to" defaultValue={role?.reports_to_id ?? ""}>
              <option value="">The organizer</option>
              {plan.roles.filter((r) => r.id !== role?.id).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select></label>
          <label className="span2">Responsibilities <span className="hint">one per line</span>
            <textarea name="responsibilities" maxLength={3000} defaultValue={role?.responsibilities} placeholder={"Check tickets at the door\nHand out name badges"} /></label>
          <label className="span2 tick"><input type="checkbox" checked={custom} onChange={(e) => setCustom(e.target.checked)} /> This role has its own shift (for setup or pack-down)</label>
          {custom && (
            <>
              <label>Shift starts<input name="starts_at" type="datetime-local" required defaultValue={toInput(role?.starts_at ?? plan.event.starts_at)} /></label>
              <label>Shift ends<input name="ends_at" type="datetime-local" required defaultValue={toInput(role?.ends_at ?? plan.event.ends_at ?? plan.event.starts_at)} /></label>
            </>
          )}
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save role"}</button>
        </div>
      </form>
    </Modal>
  );
}

function TaskModal({ plan, task, roleId, status: startStatus, onClose, onSaved }: {
  plan: EventTeam; task?: Task; roleId?: number; status?: TaskStatus; onClose: () => void; onSaved: (p: EventTeam) => void;
}) {
  const [status, setStatus] = useState<TaskStatus>(startStatus ?? task?.status ?? "todo");
  const { error, saving, save } = useSave(onSaved);
  // Only people with a live role on this event can be given its tasks.
  const people = new Map<number, string>();
  plan.roles.forEach((r) => r.assignments.filter((a) => a.status !== "declined").forEach((a) => people.set(a.member_id, a.full_name)));
  if (task?.member_id && task.member) people.set(task.member_id, task.member);
  const submit = (form: HTMLFormElement) => {
    const fd = new FormData(form);
    const text = (k: string) => String(fd.get(k) ?? "");
    save(task ? `/tasks/${task.id}` : `/events/${plan.event.id}/tasks`, task ? "PUT" : "POST", {
      title: text("title"), details: text("details"), phase: text("phase"), priority: text("priority"), status,
      status_note: text("status_note"), due_at: text("due_at") ? fromInput(text("due_at")) : null,
      role_id: text("role_id") ? Number(text("role_id")) : null, member_id: text("member_id") ? Number(text("member_id")) : null,
    });
  };
  return (
    <Modal title={task ? "Edit task" : "Add task"} onClose={onClose} wide>
      <form onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }}>
        <div className="form-grid">
          <label className="span2">What needs doing?<input name="title" required minLength={2} maxLength={180} defaultValue={task?.title} placeholder="Print name badges" /></label>
          <label>Responsible role
            <select name="role_id" defaultValue={task?.role_id ?? roleId ?? ""}>
              <option value="">No role</option>
              {plan.roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select></label>
          <label>Named person
            <select name="member_id" defaultValue={task?.member_id ?? ""}>
              <option value="">Anyone in the role</option>
              {Array.from(people, ([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select></label>
          <label>When<select name="phase" defaultValue={task?.phase ?? "before"}>{PHASES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <label><span>Due <span className="hint">optional</span></span><input name="due_at" type="datetime-local" defaultValue={toInput(task?.due_at)} /></label>
          <label>Priority<select name="priority" defaultValue={task?.priority ?? "normal"}><option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option></select></label>
          <label>Status<select value={status} onChange={(e) => setStatus(e.target.value as TaskStatus)}>{TASK_STATUS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <label className="span2"><span>{status === "blocked" ? "What is blocking it?" : "Progress note"} {status !== "blocked" && <span className="hint">optional</span>}</span>
            <input name="status_note" maxLength={300} required={status === "blocked"} defaultValue={task?.status_note} /></label>
          <label className="span2"><span>Details <span className="hint">optional</span></span><textarea name="details" maxLength={2000} defaultValue={task?.details} /></label>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save task"}</button>
        </div>
      </form>
    </Modal>
  );
}

/* ---------------- the team directory ---------------- */
function People({ ctx, members, onChanged }: { ctx: Ctx; members: TeamMember[] | null; onChanged: () => void }) {
  const [edit, setEdit] = useState<{ member?: TeamMember } | null>(null);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); ctx.say(ok); } catch (err) { ctx.say(errText(err), "error"); }
    onChanged(); ctx.reload();
  };
  const copy = async (code: string) => {
    try { await navigator.clipboard.writeText(code); ctx.say("Invite code copied."); }
    catch { ctx.say(`Copy this code by hand: ${code}`, "error"); }
  };
  return (
    <section aria-labelledby="people-h">
      <div className="section-head"><h2 id="people-h">People you can assign</h2><button className="btn primary" onClick={() => setEdit({})}><Plus size={16} /> Add person</button></div>
      <p className="sub tm-help">When you assign someone who has an email address, Gather emails them an invitation with their team code. They open <b>Team sign-in</b>, enter the code (no password needed) and land on their team page, where they confirm their roles and submit to you. You can also copy the code and send it yourself. People without an account work too: record their reply yourself.</p>
      {members === null && <p className="sub">Loading…</p>}
      {members && !members.length && <Empty title="No one on your team yet" action={<button className="btn primary" onClick={() => setEdit({})}>Add the first person</button>}>Add staff, volunteers and suppliers you give work to.</Empty>}
      {!!members?.length && (
        <ul className="tm-directory">
          {members.map((m) => (
            <li key={m.id} className={m.active ? "" : "archived"}>
              <div className="who">
                <b>{m.full_name} {!m.active && <span className="tag archived">Archived</span>} {m.linked && <span className="tag open">Account linked</span>}</b>
                <small>{[m.phone, m.email, m.skills].filter(Boolean).join(" · ") || "No contact details"}</small>
                {m.notes && <small>Note: {m.notes}</small>}
                <small>{m.upcoming.length ? `Upcoming: ${m.upcoming.map((u) => `${u.role} at ${u.event} (${shortDate(u.starts_at)}${u.duty === "backup" ? ", backup" : ""})`).join("; ")}` : "No upcoming duties"}</small>
              </div>
              <div className="tm-directory-tools">
                {m.invite_code && m.active && <span className="tm-code">Team code <code>{m.invite_code}</code>
                  <button className="icon-btn" aria-label={`Copy team code for ${m.full_name}`} onClick={() => copy(m.invite_code!)}><Copy size={15} /></button>
                  {m.email && <button className="text-btn" onClick={() => run(async () => {
                    const r = await send<TeamMember & { email_status?: string }>(`/team/${m.id}/invite/email`, "POST");
                    if (r.email_status === "email_off") throw new Error("Email isn't set up on this server (see SMTP_HOST in backend/.env), so nothing was sent.");
                  }, `Invitation emailed to ${m.email}.`)}><Mail size={13} /> Email invite</button>}</span>}
                {m.linked && <button className="text-btn" onClick={() => setConfirm({
                  title: "Disconnect this account?", confirm: "Disconnect", danger: true,
                  body: `${m.full_name} will be signed out and won't see their duties until they use the new team code.`,
                  run: () => run(() => send(`/team/${m.id}/invite`, "POST"), "Account disconnected. A new code is ready."),
                })}><RefreshCw size={13} /> Disconnect account</button>}
                <span className="tm-buttons">
                  <button className="icon-btn" aria-label={`Edit ${m.full_name}`} onClick={() => setEdit({ member: m })}><Pencil size={15} /></button>
                  <button className="icon-btn" aria-label={`Remove ${m.full_name}`} onClick={() => setConfirm({
                    title: "Remove this person?", confirm: "Remove", danger: true,
                    body: `${m.full_name} will be removed from your team. Someone with roles or tasks can't be removed, only archived (edit them).`,
                    run: () => run(() => send(`/team/${m.id}`, "DELETE"), "Removed."),
                  })}><Trash2 size={15} /></button>
                </span>
              </div>
            </li>
          ))}
        </ul>
      )}
      {edit && <MemberModal member={edit.member} onClose={() => setEdit(null)}
        onSaved={() => { setEdit(null); ctx.say(edit.member ? "Changes saved." : "Added. Send them their invite code."); onChanged(); }} />}
      {confirm && <Confirm state={confirm} onClose={() => setConfirm(null)} />}
    </section>
  );
}

function MemberModal({ member, onClose, onSaved }: { member?: TeamMember; onClose: () => void; onSaved: () => void }) {
  const [active, setActive] = useState(member?.active ?? true);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const submit = async (form: HTMLFormElement) => {
    const fd = new FormData(form);
    const text = (k: string) => String(fd.get(k) ?? "");
    setError(""); setSaving(true);
    try {
      await send(member ? `/team/${member.id}` : "/team", member ? "PUT" : "POST",
        { full_name: text("full_name"), email: text("email"), phone: text("phone"), skills: text("skills"), notes: text("notes"), active });
      onSaved();
    } catch (err) { setError(errText(err, "Couldn't save.")); setSaving(false); }
  };
  return (
    <Modal title={member ? "Edit person" : "Add person"} onClose={onClose} wide>
      <form onSubmit={(e) => { e.preventDefault(); submit(e.currentTarget); }}>
        <div className="form-grid">
          <label className="span2">Full name<input name="full_name" required minLength={2} maxLength={160} defaultValue={member?.full_name} /></label>
          <label><span>Phone <span className="hint">shown to teammates</span></span><input name="phone" maxLength={40} defaultValue={member?.phone} /></label>
          <label><span>Email <span className="hint">optional</span></span><input name="email" type="email" maxLength={180} defaultValue={member?.email} /></label>
          <label className="span2"><span>Good at <span className="hint">optional</span></span><input name="skills" maxLength={300} defaultValue={member?.skills} placeholder="Sound system, first aid, hosting" /></label>
          <label className="span2"><span>Private notes <span className="hint">only you see these</span></span><textarea name="notes" maxLength={1000} defaultValue={member?.notes} /></label>
          {member && <label className="span2 tick"><input type="checkbox" checked={!active} onChange={(e) => setActive(!e.target.checked)} /> Archived (keeps past work, can't be given new work)</label>}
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
