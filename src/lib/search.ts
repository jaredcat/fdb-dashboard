import type { Tab, View } from "./types";
import { tabs, views } from "./types";

export const authErrors = {
  denied: "Your sign-in provider did not allow access to this dashboard.",
  expired: "That sign-in attempt expired. Try again.",
  unavailable: "The sign-in provider could not be reached. Try again later.",
  failed: "Sign-in could not be completed. Try again.",
};

export type AuthError = keyof typeof authErrors;

export function validateSearch(search: Record<string, unknown>): {
  view?: View;
  tab?: Tab;
  auth_error?: AuthError;
} {
  const view = views.find((item) => item.id === search.view);
  const tab = tabs.find((item) => item.id === search.tab);
  const error = (Object.keys(authErrors) as AuthError[]).find(
    (code) => code === search.auth_error,
  );
  return {
    ...(view && { view: view.id }),
    ...(tab && { tab: tab.id }),
    ...(error && { auth_error: error }),
  };
}
