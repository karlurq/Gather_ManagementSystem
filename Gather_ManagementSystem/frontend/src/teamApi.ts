/* Types and small helpers for event teams (who handles what) and a member's own duties. */
import type { Status } from "./api";

export type Duty = "primary" | "backup";
export type AssignmentStatus = "pending" | "confirmed" | "declined";
export type TaskStatus = "todo" | "doing" | "blocked" | "done";
export type Phase = "before" | "during" | "after";

export type TeamMember = {
  id: number; full_name: string; email: string; phone: string; skills: string; notes: string; active: boolean;
  linked: boolean; invite_code: string | null;
  upcoming: { event_id: number; event: string; role: string; duty: Duty; status: AssignmentStatus; starts_at: string; ends_at: string }[];
};
export type Assignment = {
  id: number; member_id: number; full_name: string; phone: string; email: string; linked: boolean; duty: Duty;
  status: AssignmentStatus; decline_reason: string; responded_at: string | null; clash: string | null;
};
export type EventRole = {
  id: number; name: string; area: string; responsibilities: string; headcount: number; location: string;
  custom_shift: boolean; starts_at: string; ends_at: string; reports_to_id: number | null; reports_to: string | null;
  assignments: Assignment[]; busy: Record<string, string>;
};
export type Task = {
  id: number; event_id: number; role_id: number | null; member_id: number | null; role: string | null; member: string | null;
  title: string; details: string; phase: Phase; due_at: string | null; priority: "low" | "normal" | "high";
  status: TaskStatus; status_note: string; completed_at: string | null; overdue: boolean; owned: boolean;
};
/** What happened to the invitation email when someone was assigned. */
export type InviteResult = { member: string; email: string; status: "queued" | "email_off" | "no_email" | "failed" | "not_sent" };
export type Submission = {
  id: number; member_id: number; full_name: string; note: string; roles_confirmed: number;
  tasks_done: number; tasks_total: number; blocked: number; submitted_at: string;
};
export type EventTeam = {
  event: { id: number; title: string; status: Status; venue: string; starts_at: string; ends_at: string | null };
  summary: {
    roles: number; needed: number; filled: number; confirmed: number; unfilled: number; pending: number; declined: number;
    open_roles: { id: number; name: string; short: number }[]; uncovered_declines: string[];
    tasks: number; done: number; overdue: number; blocked: number; unowned: number; readiness: number | null;
  };
  roles: EventRole[]; tasks: Task[];
  submissions: Submission[];
  /** Only on the answer to "assign". */
  invite?: InviteResult;
};
export type RoleTemplate = { key: string; label: string; description: string; roles: string[] };
export type MyDuties = {
  teams: { organizer: string; name: string }[];
  events: {
    event: { id: number; title: string; status: Status; venue: string; venue_address: string; starts_at: string; ends_at: string | null; organizer: string };
    open: boolean;
    can_submit: boolean; submit_hint: string; submission: Submission | null;
    duties: {
      assignment_id: number; role: string; area: string; duty: Duty; status: AssignmentStatus; decline_reason: string;
      responsibilities: string; location: string; starts_at: string; ends_at: string; reports_to: string | null;
      reports_to_contacts: { name: string; phone: string }[];
    }[];
    tasks: Task[];
    team: { role: string; name: string; phone: string; duty: Duty; status: AssignmentStatus }[];
    agenda: { title: string; speaker: string; room: string; starts_at: string; ends_at: string }[];
  }[];
};

export const AREAS = ["Leadership", "Program", "Guest services", "Operations", "Marketing", "Finance", "Safety", "General"];
export const PHASES: [Phase, string][] = [["before", "Before the event"], ["during", "On the day"], ["after", "After the event"]];
export const TASK_STATUS: [TaskStatus, string][] = [["todo", "To do"], ["doing", "In progress"], ["blocked", "Blocked"], ["done", "Done"]];
export const ASSIGNMENT_TAG: Record<AssignmentStatus, [string, string]> = {
  pending: ["Awaiting reply", "draft"], confirmed: ["Confirmed", "open"], declined: ["Declined", "cancelled"],
};
export const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);

/** The sentence shown after assigning someone, saying whether their invitation went out. */
export const inviteText = (i?: InviteResult) => {
  if (!i || i.status === "not_sent") return "Assigned.";
  if (i.status === "queued") return `Assigned. Invitation with their code emailed to ${i.email}.`;
  if (i.status === "email_off") return `Assigned. Email isn't set up on this server, so give ${i.member} their code yourself (People tab).`;
  if (i.status === "no_email") return `Assigned. ${i.member} has no email address, so give them their code yourself (People tab).`;
  return `Assigned, but the invitation email could not be prepared. Use Email invite on the People tab.`;
};
