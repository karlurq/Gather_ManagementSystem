/**
 * Light or dark mode. The choice belongs to this browser (not the account), so it also applies before sign-in.
 * Until someone picks one, Gather follows the device's setting. index.html applies it before the first paint.
 */
import { useSyncExternalStore } from "react";

export type ThemeMode = "light" | "dark";
const KEY = "gather-theme"; // index.html reads the same key

const media = window.matchMedia("(prefers-color-scheme: dark)");
const saved = (): ThemeMode | null => {
  try { const v = localStorage.getItem(KEY); return v === "light" || v === "dark" ? v : null; }
  catch { return null; } // storage unavailable
};

let mode: ThemeMode = saved() ?? (media.matches ? "dark" : "light");
const listeners = new Set<() => void>();
const apply = (next: ThemeMode) => {
  mode = next;
  document.documentElement.dataset.theme = next;
  listeners.forEach((l) => l());
};
apply(mode);

media.addEventListener("change", () => { if (!saved()) apply(media.matches ? "dark" : "light"); });
window.addEventListener("storage", (e) => { if (e.key === KEY) apply(saved() ?? (media.matches ? "dark" : "light")); }); // other tabs

export function setThemeMode(next: ThemeMode) {
  try { localStorage.setItem(KEY, next); } catch { /* the choice lasts until the page closes */ }
  apply(next);
}

const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
export const useThemeMode = () => useSyncExternalStore(subscribe, () => mode);
