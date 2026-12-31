import { useNavigate, useSearch } from "@tanstack/react-router";
import React, { useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
import { t, useLocale } from "../lib/i18n";
import { useLegal } from "../lib/legal";
import { mailResultText } from "../lib/search";
import type { MailProvider, MailStatus, SmtpSettings } from "../lib/types";
import { LegalLink, WithLink } from "./legal";
import { Modal } from "./modal";
import { safe } from "./shared";

const consent = [
  "mailbox.gmail_consent_read",
  "mailbox.gmail_consent_store",
  "mailbox.gmail_consent_send",
  "mailbox.gmail_consent_share",
];

function GmailConsent({
  email,
  busy,
  close,
  accept,
}: Readonly<{
  email: string;
  busy: boolean;
  close: () => void;
  accept: () => void;
}>) {
  const legal = useLegal();
  return (
    <Modal
      title={t("mailbox.gmail_consent_title")}
      close={() => {
        if (!busy) close();
      }}
    >
      <p>{t("mailbox.gmail_consent_intro", { email })}</p>
      <ul className="consent">
        {consent.map((key) => (
          <li key={key}>{t(key)}</li>
        ))}
      </ul>
      <p>{t("mailbox.gmail_consent_stop")}</p>
      {!legal?.taken.includes("privacy") && (
        <p>
          <WithLink text={t("mailbox.gmail_consent_more")}>
            <LegalLink
              page="privacy"
              newTab
              label={t("legal.privacy_inline")}
            />
          </WithLink>
        </p>
      )}
      <div className="buttons dialog-actions">
        <button type="button" disabled={busy} onClick={close}>
          {t("app.cancel")}
        </button>
        <button
          type="button"
          className="primary"
          disabled={busy}
          onClick={accept}
        >
          {t(busy ? "app.working" : "mailbox.gmail_consent_continue")}
        </button>
      </div>
    </Modal>
  );
}

function providerName(provider: MailProvider) {
  return t(`mailbox.${provider}`);
}

export function MailResultNotice() {
  const navigate = useNavigate();
  const { mail, view, tab } = useSearch({ strict: false });
  if (!mail) return null;
  const isConnected = mail === "connected";
  return (
    <div
      className={isConnected ? "notice" : "alert"}
      role={isConnected ? "status" : "alert"}
    >
      <span>{mailResultText(mail)}</span>
      <button
        type="button"
        className="quiet"
        onClick={() => {
          void navigate({
            to: ".",
            search: { ...(view && { view }), ...(tab && { tab }) },
            replace: true,
          });
        }}
      >
        {t("app.close")}
      </button>
    </div>
  );
}

function SmtpForm({
  initial,
  busy,
  submit,
}: Readonly<{
  initial: SmtpSettings;
  busy: boolean;
  submit: (values: Record<string, string>, done: () => void) => void;
}>) {
  const [values, setValues] = useState(initial);
  const [password, setPassword] = useState("");
  const [imapPassword, setImapPassword] = useState("");

  function set(key: keyof SmtpSettings, value: string) {
    setValues((previous) => ({ ...previous, [key]: value }));
  }

  function send(event: React.SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    submit({ ...values, password, imap_password: imapPassword }, () => {
      setPassword("");
      setImapPassword("");
    });
  }

  function server(protocol: "smtp" | "imap", label: string) {
    const name = `${protocol}_server` as const;
    const security = `${protocol}_security` as const;
    return (
      <div className="profile-grid">
        <label className="field">
          <span>{label}</span>
          <input
            required
            name={name}
            autoComplete="off"
            spellCheck={false}
            placeholder={`${protocol}.example.com`}
            value={values[name]}
            onChange={(event) => {
              set(name, event.target.value);
            }}
          />
        </label>
        <label className="field">
          <span>
            {t("mailbox.security", { protocol: protocol.toUpperCase() })}
          </span>
          <select
            name={security}
            value={values[security]}
            onChange={(event) => {
              set(security, event.target.value);
            }}
          >
            <option value="starttls">STARTTLS</option>
            <option value="ssl">SSL/TLS</option>
          </select>
        </label>
      </div>
    );
  }

  return (
    <form className="smtp-form" onSubmit={send}>
      <p className="muted">{t("mailbox.smtp_help")}</p>
      <fieldset disabled={busy}>
        {server("smtp", t("mailbox.smtp_server"))}
        {server("imap", t("mailbox.imap_server"))}
        <label className="field">
          <span>{t("mailbox.username")}</span>
          <input
            required
            name="mail-username"
            autoComplete="off"
            value={values.username}
            onChange={(event) => {
              set("username", event.target.value);
            }}
          />
        </label>
        <div className="profile-grid">
          <label className="field">
            <span>{t("mailbox.app_password")}</span>
            <input
              required
              type="password"
              name="mail-password"
              autoComplete="new-password"
              value={password}
              onChange={(event) => {
                setPassword(event.target.value);
              }}
            />
          </label>
          <label className="field">
            <span>
              {t("mailbox.imap_password")}{" "}
              <span className="muted">{t("mailbox.optional")}</span>
            </span>
            <input
              type="password"
              name="mail-imap-password"
              autoComplete="new-password"
              placeholder={t("mailbox.same_password")}
              value={imapPassword}
              onChange={(event) => {
                setImapPassword(event.target.value);
              }}
            />
          </label>
        </div>
      </fieldset>
      <button type="submit" className="primary" disabled={busy}>
        {t(busy ? "mailbox.testing" : "mailbox.test_connect")}
      </button>
    </form>
  );
}

export function MailboxSettings({
  base,
  email,
  demo,
  expired,
  changed,
  report,
}: Readonly<{
  base: string;
  email: string;
  demo: boolean;
  expired: () => Promise<void>;
  changed: () => Promise<void>;
  report?: (isConnected: boolean) => void;
}>) {
  const [status, setStatus] = useState<MailStatus | null>(null);
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [isConfirming, setConfirming] = useState(false);
  const [isConsenting, setConsenting] = useState(false);
  const active = useLocale();

  useEffect(() => {
    let isCurrent = true;
    async function load() {
      try {
        const result = await api<MailStatus>(base + "/mail");
        if (!isCurrent) return;
        setStatus(result);
        report?.(result.connected);
        setLoadError("");
      } catch (error_) {
        if (!isCurrent) return;
        if (error_ instanceof ApiError && error_.status === 401) void expired();
        setLoadError((error_ as Error).message);
      }
    }
    void load();
    return () => {
      isCurrent = false;
    };
  }, [base, email, attempt, expired, report, active]);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await work();
    } catch (error_) {
      if (error_ instanceof ApiError && error_.status === 401) void expired();
      setError((error_ as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function update(path: string, body: object) {
    const result = await api<MailStatus>(base + path, body);
    setStatus(result);
    report?.(result.connected);
    setNotice(result.message ?? "");
    await changed();
  }

  function connect(provider: MailProvider) {
    void run(async () => {
      try {
        const { url } = await api<{ url: string }>(base + "/mail/oauth/start", {
          provider,
        });
        const target = safe(url);
        if (!target.startsWith("https:"))
          throw new Error(t("mailbox.invalid_signin"));
        globalThis.location.assign(target);
      } finally {
        setConsenting(false);
      }
    });
  }

  if (loadError)
    return (
      <div className="alert mailbox" role="alert">
        <span>{loadError}</span>
        <button
          type="button"
          onClick={() => {
            setAttempt((n) => n + 1);
          }}
        >
          {t("app.try_again")}
        </button>
      </div>
    );
  if (!status)
    return (
      <p className="mailbox" role="status">
        {t("mailbox.loading")}
      </p>
    );

  const isEditable = !demo && !status.managed;
  const providers = status.providers.filter(
    (provider) => !status.saved || provider === status.transport,
  );
  const isSmtpOpen =
    isEditable && (!status.saved || status.transport === "smtp");

  return (
    <section className="panel profile mailbox" aria-labelledby="mailbox-title">
      <div className="mailbox-head">
        <h2 id="mailbox-title">{t("mailbox.title")}</h2>
        <span className={"badge" + (status.connected ? " badge-done" : "")}>
          {t(
            status.connected
              ? "mailbox.connected_badge"
              : "mailbox.not_connected",
          )}
        </span>
      </div>
      <p className="muted">
        {status.connected
          ? t("mailbox.connected_help", {
              email: status.email,
              label: status.label,
            })
          : t("mailbox.connect_help", { email: status.email })}
      </p>

      {notice && (
        <div className="notice" role="status">
          {notice}
        </div>
      )}
      {status.problem && (
        <div className="alert" role="alert">
          {status.problem}
        </div>
      )}
      {demo && <p className="muted">{t("mailbox.demo_help")}</p>}
      {status.managed && <p className="muted">{t("mailbox.managed_help")}</p>}
      {isEditable && status.needs_url && (
        <p className="muted">{t("mailbox.needs_url")}</p>
      )}

      {isEditable && (providers.length > 0 || status.saved) && (
        <div className="buttons">
          {providers.map((provider) => (
            <button
              key={provider}
              type="button"
              className={status.connected ? "" : "primary"}
              disabled={busy}
              onClick={() => {
                if (provider === "gmail") setConsenting(true);
                else connect(provider);
              }}
            >
              {t(
                status.saved
                  ? "mailbox.reconnect_provider"
                  : "mailbox.connect_provider",
                {
                  name: providerName(provider),
                },
              )}
            </button>
          ))}
          {status.saved && (
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setConfirming(true);
              }}
            >
              {t("mailbox.disconnect")}
            </button>
          )}
        </div>
      )}

      {isSmtpOpen && (
        <details
          key={String(status.saved)}
          className="smtp"
          open={providers.length === 0 && !status.saved}
        >
          <summary>
            {t(status.saved ? "mailbox.update_smtp" : "mailbox.use_smtp")}
          </summary>
          <SmtpForm
            key={JSON.stringify(status.smtp)}
            initial={status.smtp}
            busy={busy}
            submit={(values, done) => {
              void run(async () => {
                await update("/mail/smtp", values);
                done();
              });
            }}
          />
        </details>
      )}

      {error && (
        <p className="error mailbox-error" role="alert">
          {error}
        </p>
      )}

      {isConsenting && (
        <GmailConsent
          email={status.email}
          busy={busy}
          close={() => {
            setConsenting(false);
          }}
          accept={() => {
            connect("gmail");
          }}
        />
      )}

      {isConfirming && (
        <Modal
          title={t("mailbox.disconnect_title")}
          close={() => {
            if (!busy) setConfirming(false);
          }}
        >
          <p>{t("mailbox.disconnect_help", { email: status.email })}</p>
          <div className="buttons dialog-actions">
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setConfirming(false);
              }}
            >
              {t("app.cancel")}
            </button>
            <button
              type="button"
              className="primary"
              disabled={busy}
              onClick={() => {
                void run(async () => {
                  try {
                    await update("/mail/disconnect", {});
                  } finally {
                    setConfirming(false);
                  }
                });
              }}
            >
              {t(busy ? "mailbox.disconnecting" : "mailbox.disconnect")}
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
