import type { Tab } from "./types";
import { tabs } from "./types";

export function validateSearch(search: Record<string, unknown>): {
  tab?: Tab;
} {
  const tab = tabs.find((item) => item.id === search.tab);
  return tab ? { tab: tab.id } : {};
}
