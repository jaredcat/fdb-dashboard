import React, { useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
import { t, useLocale } from "../lib/i18n";
import type { PersonNotify } from "../lib/types";

function destination(transport: string) {
  if (transport === "webhook")
    return {
      label: t("notify.webhook_address"),
      placeholder: "https://hooks.example.com/fdb",
    };
  if (transport === "gotify")
    return {
      label: t("notify.gotify_server"),
      placeholder: "https://gotify.example.com",
    };
  return {
    label: t("notify.ntfy_server"),
    placeholder: "https://ntfy.example.com",
  };
}

const alerts: [keyof PersonNotify["events"], string, string][] = [
  ["mailbox_expired", "notify.mailbox_title", "notify.mailbox_help"],
  ["actionable_reply", "notify.reply_title", "notify.reply_help"],
  ["job_failed", "notify.job_title", "notify.job_help"],
  ["run_summary", "notify.summary_title", "notify.summary_help"],
];

export function NotifySettings({
  base,
  expired,
}: Readonly<{ base: string; expired: () => Promise<void> }>) {
  const [settings, setSettings] = useState<PersonNotify | null>(null);
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const active = useLocale();

  useEffect(() => {
    let isCurrent = true;
    async function load() {
      try {
        const result = await api<PersonNotify>(base + "/notify");
        if (!isCurrent) return;
        setSettings(result);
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
  }, [base, attempt, expired, active]);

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
  if (!settings)
    return (
      <p className="mailbox" role="status">
        {t("notify.loading")}
      </p>
    );

  return (
    <section className="panel profile mailbox" aria-labelledby="notify-title">
      <div className="mailbox-head">
        <h2 id="notify-title">{t("notify.title")}</h2>
      </div>
      <p className="muted">{t("notify.intro")}</p>
      <NotifyForm
        key={`${settings.transport}:${settings.url}:${String(settings.token_set)}`}
        initial={settings}
        save={async (body) => {
          setSettings(await api<PersonNotify>(base + "/notify", body));
        }}
      />
    </section>
  );
}

function NotifyForm({
  initial,
  save,
}: Readonly<{
  initial: PersonNotify;
  save: (body: object) => Promise<void>;
}>) {
  const [transport, setTransport] = useState(initial.transport);
  const [url, setUrl] = useState(initial.url);
  const [topic, setTopic] = useState(initial.topic);
  const [token, setToken] = useState("");
  const [events, setEvents] = useState(initial.events);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await save({
        transport,
        url: url.trim(),
        topic: topic.trim(),
        token: token.trim(),
        events,
      });
      setToken("");
    } catch (error_) {
      setError((error_ as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      onSubmit={(event) => {
        void submit(event);
      }}
    >
      <fieldset disabled={busy}>
        <label className="field">
          <span>{t("notify.send_with")}</span>
          <select
            name="notify-transport"
            value={transport}
            onChange={(event) => {
              setTransport(event.target.value);
            }}
          >
            <option value="">{t("notify.off")}</option>
            <option value="ntfy">ntfy</option>
            <option value="gotify">Gotify</option>
            <option value="webhook">Webhook</option>
          </select>
        </label>
        {transport && (
          <>
            <label className="field">
              <span>{destination(transport).label}</span>
              <input
                name="notify-url"
                autoComplete="off"
                spellCheck={false}
                placeholder={destination(transport).placeholder}
                value={url}
                onChange={(event) => {
                  setUrl(event.target.value);
                }}
              />
            </label>
            {transport === "ntfy" && (
              <label className="field">
                <span>{t("notify.topic")}</span>
                <input
                  name="notify-topic"
                  autoComplete="off"
                  spellCheck={false}
                  value={topic}
                  onChange={(event) => {
                    setTopic(event.target.value);
                  }}
                />
              </label>
            )}
            <label className="field">
              <span>
                {t(
                  transport === "gotify"
                    ? "notify.gotify_token"
                    : "notify.token",
                )}
              </span>
              <input
                type="password"
                name="notify-token"
                autoComplete="new-password"
                placeholder={initial.token_set ? t("notify.token_saved") : ""}
                value={token}
                onChange={(event) => {
                  setToken(event.target.value);
                }}
              />
              <small className="muted">{t("notify.token_help")}</small>
            </label>
            {alerts.map(([key, title, hint]) => (
              <label className="policy choices" key={key}>
                <input
                  type="checkbox"
                  checked={events[key]}
                  onChange={(event) => {
                    setEvents({ ...events, [key]: event.target.checked });
                  }}
                />
                <strong>{t(title)}</strong>
                <span className="muted">{t(hint)}</span>
              </label>
            ))}
          </>
        )}
      </fieldset>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="primary" disabled={busy}>
        {t(busy ? "app.saving" : "notify.save")}
      </button>
    </form>
  );
}
