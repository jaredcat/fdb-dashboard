import React, { useState } from "react";

import { t } from "../lib/i18n";
import type { InstanceSettings } from "../lib/types";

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

const contact = [
  [
    "operator_name",
    "text",
    "instance.operator_name",
    "instance.operator_name_help",
  ],
  [
    "contact_email",
    "email",
    "instance.contact_email",
    "instance.contact_email_help",
  ],
] as const;

const alerts: [keyof InstanceSettings["notify_events"], string, string][] = [
  ["loop_failed", "instance.loop_title", "instance.loop_help"],
  ["startup_error", "instance.startup_title", "instance.startup_help"],
];

export function InstanceForm({
  settings,
  save,
}: Readonly<{
  settings: InstanceSettings;
  save: (body: object) => Promise<void>;
}>) {
  const [url, setUrl] = useState(settings.url.value);
  const [operator, setOperator] = useState({
    operator_name: settings.operator_name.value,
    contact_email: settings.contact_email.value,
  });
  const [refresh, setRefresh] = useState(
    String(settings.refresh_seconds.value),
  );
  const [privateMail, setPrivateMail] = useState(
    settings.allow_private_mail.value,
  );
  const [transport, setTransport] = useState(settings.notify_transport.value);
  const [notifyUrl, setNotifyUrl] = useState(settings.notify_url.value);
  const [topic, setTopic] = useState(settings.notify_topic.value);
  const [token, setToken] = useState("");
  const [events, setEvents] = useState(settings.notify_events);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await save({
        url: url.trim(),
        operator_name: operator.operator_name.trim(),
        contact_email: operator.contact_email.trim(),
        refresh_seconds: Number(refresh),
        allow_private_mail: privateMail,
        notify_transport: transport,
        notify_url: notifyUrl.trim(),
        notify_topic: topic.trim(),
        notify_token: token.trim(),
        notify_events: events,
      });
      setToken("");
    } catch (error_) {
      setError((error_ as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="panel profile admin-section"
      aria-labelledby="instance-title"
    >
      <div className="mailbox-head">
        <h2 id="instance-title">{t("instance.title")}</h2>
      </div>
      <p className="muted">{t("instance.intro")}</p>
      <form
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <fieldset disabled={busy}>
          <label className="field">
            <span>{t("instance.url")}</span>
            <input
              name="instance-url"
              autoComplete="off"
              spellCheck={false}
              placeholder="https://dashboard.example.com"
              value={url}
              disabled={settings.url.managed}
              onChange={(event) => {
                setUrl(event.target.value);
              }}
            />
            <small className="muted">
              {t(
                settings.url.managed ? "instance.managed" : "instance.url_help",
              )}
            </small>
          </label>
          {contact.map(([key, type, label, help]) => (
            <label className="field" key={key}>
              <span>
                {t(label)} <span className="muted">{t("admin.optional")}</span>
              </span>
              <input
                type={settings[key].managed ? "text" : type}
                name={`instance-${key}`}
                autoComplete="off"
                maxLength={settings[key].managed ? undefined : 200}
                value={operator[key]}
                disabled={settings[key].managed}
                onChange={(event) => {
                  setOperator({ ...operator, [key]: event.target.value });
                }}
              />
              <small className="muted">
                {t(settings[key].managed ? "instance.managed" : help)}
              </small>
            </label>
          ))}
          <label className="field">
            <span>{t("instance.refresh")}</span>
            <input
              required
              type="number"
              name="instance-refresh"
              min={0}
              max={86_400}
              value={refresh}
              disabled={settings.refresh_seconds.managed}
              onChange={(event) => {
                setRefresh(event.target.value);
              }}
            />
            <small className="muted">
              {t(
                settings.refresh_seconds.managed
                  ? "instance.managed"
                  : "instance.refresh_help",
              )}
            </small>
          </label>
          <label className="policy choices">
            <input
              type="checkbox"
              checked={privateMail}
              disabled={settings.allow_private_mail.managed}
              onChange={(event) => {
                setPrivateMail(event.target.checked);
              }}
            />
            <strong>{t("instance.private")}</strong>
            <span className="muted">
              {t(
                settings.allow_private_mail.managed
                  ? "instance.managed"
                  : "instance.private_help",
              )}
            </span>
          </label>
          <label className="field">
            <span>{t("instance.operator")}</span>
            <select
              name="instance-notify-transport"
              value={transport}
              disabled={settings.notify_managed}
              onChange={(event) => {
                setTransport(event.target.value);
              }}
            >
              <option value="">{t("notify.off")}</option>
              <option value="ntfy">ntfy</option>
              <option value="gotify">Gotify</option>
              <option value="webhook">Webhook</option>
            </select>
            <small className="muted">
              {t(
                settings.notify_managed
                  ? "instance.managed"
                  : "instance.operator_help",
              )}
            </small>
          </label>
          {transport && (
            <>
              <label className="field">
                <span>{destination(transport).label}</span>
                <input
                  name="instance-notify-url"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder={destination(transport).placeholder}
                  value={notifyUrl}
                  disabled={settings.notify_managed}
                  onChange={(event) => {
                    setNotifyUrl(event.target.value);
                  }}
                />
              </label>
              {transport === "ntfy" && (
                <label className="field">
                  <span>{t("notify.topic")}</span>
                  <input
                    name="instance-notify-topic"
                    autoComplete="off"
                    spellCheck={false}
                    value={topic}
                    disabled={settings.notify_managed}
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
                  name="instance-notify-token"
                  autoComplete="new-password"
                  placeholder={
                    settings.notify_token_set ? t("notify.token_saved") : ""
                  }
                  value={token}
                  disabled={settings.notify_managed}
                  onChange={(event) => {
                    setToken(event.target.value);
                  }}
                />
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
          {t(busy ? "app.saving" : "instance.save")}
        </button>
      </form>
    </section>
  );
}
