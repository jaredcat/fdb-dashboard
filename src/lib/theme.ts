import { useSyncExternalStore } from "react";

export type Theme = "light" | "dark";

const key = "fdb-theme";
const system = globalThis.matchMedia("(prefers-color-scheme: dark)");
const listeners = new Set<() => void>();

function stored(): Theme | null {
  try {
    const value = localStorage.getItem(key);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null;
  }
}

const state = { chosen: stored() };

function current(): Theme {
  return state.chosen ?? (system.matches ? "dark" : "light");
}

function apply() {
  document.documentElement.dataset.theme = current();
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function startTheme() {
  apply();
  system.addEventListener("change", apply);
  globalThis.addEventListener("storage", (event) => {
    if (event.key !== key && event.key !== null) return;
    state.chosen = stored();
    apply();
  });
}

export function setTheme(theme: Theme) {
  state.chosen = theme;
  try {
    localStorage.setItem(key, theme);
  } catch {
    // The choice still applies to this page when storage is unavailable.
  }
  apply();
}

export function useTheme() {
  return useSyncExternalStore(subscribe, current);
}
