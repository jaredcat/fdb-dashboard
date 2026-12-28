import { useNavigate, useSearch } from "@tanstack/react-router";
import React, { useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
import { mailResults } from "../lib/search";
import type { MailProvider, MailStatus, SmtpSettings } from "../lib/types";
import { Modal } from "./modal";
import { safe } from "./shared";

const providerNames: Record<MailProvider, string> = {
  gmail: "Gmail",
  graph: "Microsoft",
};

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
      <span>{mailResults[mail]}</span>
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
        Close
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
          <span>{protocol.toUpperCase()} security</span>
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
      <p className="muted">
        Use an app password from your email provider. Both connections are
        tested before anything is saved. Add a port as host:port if your
        provider uses a custom one.
      </p>
      <fieldset disabled={busy}>
        {server("smtp", "Sending server (SMTP)")}
        {server("imap", "Reading server (IMAP)")}
        <label className="field">
          <span>Username</span>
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
            <span>App password</span>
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
              IMAP password <span className="muted">(optional)</span>
            </span>
            <input
              type="password"
              name="mail-imap-password"
              autoComplete="new-password"
              placeholder="Same as the app password"
              value={imapPassword}
              onChange={(event) => {
                setImapPassword(event.target.value);
              }}
            />
          </label>
        </div>
      </fieldset>
      <button type="submit" className="primary" disabled={busy}>
        {busy ? "Testing connection…" : "Test and connect"}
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
  }, [base, email, attempt, expired, report]);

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
      const { url } = await api<{ url: string }>(base + "/mail/oauth/start", {
        provider,
      });
      const target = safe(url);
      if (!target.startsWith("https:"))
        throw new Error("The sign-in address was not valid.");
      globalThis.location.assign(target);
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
          Try again
        </button>
      </div>
    );
  if (!status)
    return (
      <p className="mailbox" role="status">
        Loading mailbox…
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
        <h2 id="mailbox-title">Mailbox</h2>
        <span className={"badge" + (status.connected ? " badge-done" : "")}>
          {status.connected ? "Connected" : "Not connected"}
        </span>
      </div>
      <p className="muted">
        {status.connected
          ? `${status.email} is connected through ${status.label}. The dashboard sends letters and checks for replies with it.`
          : `Connect ${status.email} so the dashboard can send letters and check for replies. Without it, you can send each email yourself from the Outbox.`}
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
      {demo && <p className="muted">The demo does not connect mailboxes.</p>}
      {status.managed && (
        <p className="muted">
          This mailbox is configured by the server's environment settings.
        </p>
      )}
      {isEditable && status.needs_url && (
        <p className="muted">
          Gmail and Microsoft sign-in need FDB_DASHBOARD_URL set to an HTTPS
          address.
        </p>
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
                connect(provider);
              }}
            >
              {status.saved ? "Reconnect" : "Connect"} {providerNames[provider]}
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
              Disconnect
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
            {status.saved
              ? "Update app password settings"
              : "Use an app password (SMTP and IMAP)"}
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

      {isConfirming && (
        <Modal
          title="Disconnect this mailbox?"
          close={() => {
            if (!busy) setConfirming(false);
          }}
        >
          <p>
            The dashboard forgets the saved sign-in for {status.email}. Your
            requests stay as they are, and new replies are no longer checked.
          </p>
          <div className="buttons dialog-actions">
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setConfirming(false);
              }}
            >
              Cancel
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
              {busy ? "Disconnecting…" : "Disconnect"}
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
