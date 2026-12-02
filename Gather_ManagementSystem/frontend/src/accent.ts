/**
 * Accent colours an account can pick. "tide" is the default look and is stored as "" (see Account.tsx).
 * The other keys must match ACCENTS / ProfileUpdate in backend/app/schemas.py.
 * "plum" is the retired purple default: the backend still accepts it so old accounts keep loading, but it is no
 * longer offered, and anything still saved as "plum" is shown with the default look.
 */
export type AccentKey = "tide" | "ocean" | "teal" | "rose" | "amber" | "forest";
export const DEFAULT_ACCENT: AccentKey = "tide";
export const ACCENTS: { key: AccentKey; label: string; brand: string; deep: string; wash: string }[] = [
  { key: "tide", label: "Tide", brand: "#0a6cc4", deep: "#084e92", wash: "#e3f0fc" },
  { key: "ocean", label: "Lagoon", brand: "#0e7490", deep: "#0a5468", wash: "#dcf3f8" },
  { key: "teal", label: "Teal", brand: "#0f7f78", deep: "#0b5e58", wash: "#dcf3f1" },
  { key: "rose", label: "Rose", brand: "#c2365a", deep: "#932342", wash: "#fbe4ea" },
  { key: "amber", label: "Amber", brand: "#a65f00", deep: "#7a4500", wash: "#fff0d1" },
  { key: "forest", label: "Forest", brand: "#2f7d3b", deep: "#215a2a", wash: "#e2f3e4" },
];

/** The key to show for a stored value: "" and the retired "plum" both mean the default look. */
export const accentKey = (stored?: string | null): AccentKey => ACCENTS.find((a) => a.key === stored)?.key ?? DEFAULT_ACCENT;
/** What to store for a key: the default is saved as "". */
export const storedAccent = (key: string): string => (key === DEFAULT_ACCENT ? "" : key);

/** Paint the app in the chosen accent (""/unknown = the default Tide look). Only the brand variables change. */
export function applyAccent(key?: string | null) {
  const root = document.documentElement.style;
  const pick = ACCENTS.find((a) => a.key === key);
  if (!pick || pick.key === DEFAULT_ACCENT) {
    root.removeProperty("--brand"); root.removeProperty("--brand-deep"); root.removeProperty("--brand-wash-light");
    return;
  }
  root.setProperty("--brand", pick.brand); root.setProperty("--brand-deep", pick.deep); root.setProperty("--brand-wash-light", pick.wash);
}
