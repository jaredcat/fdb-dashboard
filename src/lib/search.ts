import type { Tab } from "./types";
import { tabs } from "./types";

export const authErrors = {
  denied: "Your sign-in provider did not allow access to this dashboard.",
  expired: "That sign-in attempt expired. Try again.",
  unavailable: "The sign-in provider could not be reached. Try again later.",
  failed: "Sign-in could not be completed. Try again.",
};

export type AuthError = keyof typeof authErrors;

export function validateSearch(search: Record<string, unknown>): {
  tab?: Tab;
  auth_error?: AuthError;
} {
  const tab = tabs.find((item) => item.id === search.tab);
  const error = (Object.keys(authErrors) as AuthError[]).find(
    (code) => code === search.auth_error,
  );
  return {
    ...(tab && { tab: tab.id }),
    ...(error && { auth_error: error }),
  };
}
