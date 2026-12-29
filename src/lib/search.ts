import { t } from "./i18n";
import type { Tab, View } from "./types";
import { tabs, views } from "./types";

export const authErrors = {
  denied: "auth.denied",
  expired: "auth.expired",
  unavailable: "auth.unavailable",
  failed: "auth.failed",
};

export function authErrorText(code: AuthError) {
  return t(authErrors[code]);
}

export type AuthError = keyof typeof authErrors;

export const mailResults = {
  connected: "mailbox.oauth_connected",
  denied: "mailbox.oauth_denied",
  expired: "mailbox.oauth_expired",
  mismatch: "mailbox.oauth_mismatch",
  scope: "mailbox.oauth_scope",
  failed: "mailbox.oauth_failed",
};

export function mailResultText(code: MailResult) {
  return t(mailResults[code]);
}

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
