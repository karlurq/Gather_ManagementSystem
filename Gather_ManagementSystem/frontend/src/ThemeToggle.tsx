import { Moon, Sun } from "lucide-react";
import { setThemeMode, useThemeMode } from "./themeMode";

/** Switches between light and dark. The icon and label show what pressing it will do. */
export function ThemeToggle({ className = "" }: { className?: string }) {
  const next = useThemeMode() === "dark" ? "light" : "dark";
  const label = `Switch to ${next} mode`;
  return (
    <button type="button" className={`theme-toggle ${className}`} onClick={() => setThemeMode(next)} aria-label={label} title={label}>
      {next === "light" ? <Sun size={17} aria-hidden="true" /> : <Moon size={17} aria-hidden="true" />}
    </button>
  );
}
