import type { Tab, View } from "./types";
import { tabs, views } from "./types";

export const authErrors = {
  denied: "Your sign-in provider did not allow access to this dashboard.",
  expired: "That sign-in attempt expired. Try again.",
  unavailable: "The sign-in provider could not be reached. Try again later.",
  failed: "Sign-in could not be completed. Try again.",
};

export type AuthError = keyof typeof authErrors;

export const mailResults = {
  connected: "Mailbox connected.",
  denied: "Sign-in was cancelled, so the mailbox was not connected.",
  expired: "That mailbox sign-in expired. Try again.",
  mismatch:
    "You signed in with a different address. Sign in with the email on this profile.",
  scope:
    "Allow the dashboard to both send and read email, then try connecting again.",
  failed: "The mailbox could not be connected. Try again.",
};

export type MailResult = keyof typeof mailResults;

export function validateSearch(search: Record<string, unknown>): {
  view?: View;
  tab?: Tab;
  auth_error?: AuthError;
  mail?: MailResult;
} {
  const view = views.find((item) => item.id === search.view);
  const tab = tabs.find((item) => item.id === search.tab);
  const error = (Object.keys(authErrors) as AuthError[]).find(
    (code) => code === search.auth_error,
  );
  const mail = (Object.keys(mailResults) as MailResult[]).find(
    (code) => code === search.mail,
  );
  return {
    ...(mail && { mail }),
    ...(view && { view: view.id }),
    ...(tab && { tab: tab.id }),
    ...(error && { auth_error: error }),
  };
}
