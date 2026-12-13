import { useSyncExternalStore } from "react";

export type Theme = "dark" | "light";

/**
 * The localStorage key of the owner's choice. The inline script in index.html
 * reads the same key, so the first paint already has the right theme.
 */
export const THEME_STORAGE_KEY = "hugging-raid.theme";

const DARK_QUERY = "(prefers-color-scheme: dark)";

const listeners = new Set<() => void>();
let stopFollowingSystem: (() => void) | null = null;

function parseTheme(value: string | null): Theme | null {
  return value === "dark" || value === "light" ? value : null;
}

/** What the system prefers now; light when the browser cannot say. */
export function systemTheme(): Theme {
  return typeof window.matchMedia === "function" && window.matchMedia(DARK_QUERY).matches
    ? "dark"
    : "light";
}

/** The stored choice, or null when there is none or storage refuses to answer. */
export function storedTheme(): Theme | null {
  try {
    return parseTheme(window.localStorage.getItem(THEME_STORAGE_KEY));
  } catch {
    return null;
  }
}

/** The theme to start with: the stored choice, else the system's. */
export function initialTheme(): Theme {
  return storedTheme() ?? systemTheme();
}

/** The theme in force: the one attribute every colour reads. */
export function currentTheme(): Theme {
  return parseTheme(document.documentElement.getAttribute("data-theme")) ?? initialTheme();
}

/** Set the attribute and tell every reader. Storage is not touched. */
export function applyTheme(theme: Theme): void {
  document.documentElement.setAttribute("data-theme", theme);
  for (const listener of listeners) {
    listener();
  }
}

/** The owner's choice: applied now and remembered for the next load. */
export function setTheme(theme: Theme): void {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Storage refused: the choice holds for this page only.
  }
  applyTheme(theme);
}

/** Follow the system setting while the owner has chosen nothing. */
function followSystem(): () => void {
  if (typeof window.matchMedia !== "function") {
    return () => undefined;
  }
  const query = window.matchMedia(DARK_QUERY);
  const onChange = () => {
    if (storedTheme() === null) {
      applyTheme(systemTheme());
    }
  };
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  if (stopFollowingSystem === null) {
    stopFollowingSystem = followSystem();
  }
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) {
      stopFollowingSystem?.();
      stopFollowingSystem = null;
    }
  };
}

/** The theme in force, re-rendering the caller whenever it changes. */
export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, currentTheme);
}
