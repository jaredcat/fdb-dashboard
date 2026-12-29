import { useSyncExternalStore } from "react";

export type Catalog = Record<string, unknown>;

const files = import.meta.glob<Catalog>("../../fdb_dashboard/locales/*.json", {
  eager: true,
  import: "default",
});

const catalogs: Record<string, Catalog> = {};
for (const [path, data] of Object.entries(files)) {
  const name = path.split("/").at(-1);
  if (name?.endsWith(".json")) catalogs[name.slice(0, -5)] = data;
}
const key = "fdb-lang";
const listeners = new Set<() => void>();

function flatten(data: Catalog, prefix = ""): Record<string, string> {
  const found: Record<string, string> = {};
  for (const [name, value] of Object.entries(data)) {
    const path = prefix ? `${prefix}.${name}` : name;
    if (typeof value === "string") found[path] = value;
    else if (value && typeof value === "object")
      Object.assign(found, flatten(value as Catalog, path));
  }
  return found;
}

const tables = Object.fromEntries(
  Object.entries(catalogs).map(([locale, data]) => [locale, flatten(data)]),
);

export function available(): string[] {
  return Object.keys(catalogs).toSorted((a, b) => a.localeCompare(b));
}

function match(tag: string): string | null {
  const offered = available();
  const lower = tag.toLowerCase();
  const exact = offered.find((code) => code.toLowerCase() === lower);
  if (exact) return exact;
  const prefix = lower.split("-", 1)[0];
  return (
    offered.find((code) => code.toLowerCase() === prefix) ??
    offered.find((code) => code.toLowerCase().split("-", 1)[0] === prefix) ??
    null
  );
}

function browserLanguage(): string {
  for (const tag of navigator.languages) {
    const found = match(tag);
    if (found) return found;
  }
  return match(navigator.language) ?? "en";
}

function stored(): string | null {
  try {
    const value = localStorage.getItem(key);
    return value && available().includes(value) ? value : null;
  } catch {
    return null;
  }
}

const state = { chosen: stored() };

function current(): string {
  return state.chosen ?? browserLanguage();
}

function apply() {
  document.documentElement.lang = current();
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function startI18n() {
  apply();
  globalThis.addEventListener("storage", (event) => {
    if (event.key !== key && event.key !== null) return;
    state.chosen = stored();
    apply();
  });
}

export function setLocale(locale: string) {
  state.chosen = available().includes(locale) ? locale : "en";
  try {
    localStorage.setItem(key, state.chosen);
  } catch {
    // The choice still applies to this page when storage is unavailable.
  }
  apply();
}

export function useLocale() {
  return useSyncExternalStore(subscribe, current);
}

export function locale() {
  return current();
}

function plural(count: number) {
  return new Intl.PluralRules(current()).select(count);
}

function interpolate(
  template: string,
  parameters: Record<string, string | number>,
) {
  return template.replaceAll(/\{([A-Za-z_]\w*)\}/g, (whole, name: string) =>
    Object.hasOwn(parameters, name) ? String(parameters[name]) : whole,
  );
}

function lookup(table: Record<string, string> | undefined, path: string) {
  return table?.[path];
}

export function t(
  path: string,
  parameters: Record<string, string | number> = {},
): string {
  const table = tables[current()];
  const fallback = tables.en;
  let text: string | undefined;
  if (typeof parameters.count === "number") {
    const category = plural(parameters.count);
    text =
      lookup(table, `${path}.${category}`) ??
      lookup(fallback, `${path}.${category}`) ??
      lookup(table, `${path}.other`) ??
      lookup(fallback, `${path}.other`);
  }
  text ??= lookup(table, path) ?? lookup(fallback, path);
  return interpolate(text ?? path, parameters);
}

export function languageName(code: string) {
  return t(`language.${code}`);
}

export function formatDate(
  value: Date,
  options: Intl.DateTimeFormatOptions,
): string {
  return value.toLocaleString(locale(), options);
}

export function formatDay(
  seconds: number,
  options: Intl.DateTimeFormatOptions,
) {
  return new Date(seconds * 1000).toLocaleDateString(locale(), options);
}
