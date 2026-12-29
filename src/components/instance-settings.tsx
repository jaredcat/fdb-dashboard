import React, { useState } from "react";

import type { InstanceSettings } from "../lib/types";

function destination(transport: string) {
  if (transport === "webhook")
    return {
      label: "Webhook address",
      placeholder: "https://hooks.example.com/fdb",
    };
  if (transport === "gotify")
    return {
      label: "Gotify server",
      placeholder: "https://gotify.example.com",
    };
  return { label: "ntfy server", placeholder: "https://ntfy.example.com" };
}

const alerts: [keyof InstanceSettings["notify_events"], string, string][] = [
  [
    "loop_failed",
    "Background jobs failed",
    "The mailbox check or scheduled-run loop stopped or raised an error.",
  ],
  [
    "startup_error",
    "Server could not start or save config",
    "The config or data directory could not be read or written.",
  ],
];

export function InstanceForm({
  settings,
  save,
}: Readonly<{
  settings: InstanceSettings;
  save: (body: object) => Promise<void>;
}>) {
  const [url, setUrl] = useState(settings.url.value);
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
        <h2 id="instance-title">Instance</h2>
      </div>
      <p className="muted">
        These settings apply to everyone on this dashboard. Sign-in, ports, and
        data folders stay in the server environment.
      </p>
      <form
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <fieldset disabled={busy}>
          <label className="field">
            <span>Public dashboard address</span>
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
              {settings.url.managed
                ? "Set by the server environment."
                : "Needed for mailbox sign-in and short digest emails."}
            </small>
          </label>
          <label className="field">
            <span>Mailbox check interval, in seconds</span>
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
              {settings.refresh_seconds.managed
                ? "Set by the server environment."
                : "How often the dashboard reads each mailbox. 0 turns periodic checks off."}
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
            <strong>Allow private or local mail servers</strong>
            <span className="muted">
              {settings.allow_private_mail.managed
                ? "Set by the server environment."
                : "Leave this off unless SMTP or IMAP runs on your own network."}
            </span>
          </label>
          <label className="field">
            <span>Operator alerts</span>
            <select
              name="instance-notify-transport"
              value={transport}
              disabled={settings.notify_managed}
              onChange={(event) => {
                setTransport(event.target.value);
              }}
            >
              <option value="">Off</option>
              <option value="ntfy">ntfy</option>
              <option value="gotify">Gotify</option>
              <option value="webhook">Webhook</option>
            </select>
            <small className="muted">
              {settings.notify_managed
                ? "Set by the server environment."
                : "Server problems the administrator must fix. Personal mailbox, reply, and schedule alerts stay on each person's Settings page."}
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
                  <span>ntfy topic</span>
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
                  {transport === "gotify" ? "Gotify app token" : "Access token"}
                </span>
                <input
                  type="password"
                  name="instance-notify-token"
                  autoComplete="new-password"
                  placeholder={
                    settings.notify_token_set
                      ? "Saved. Leave empty to keep it"
                      : ""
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
                  <strong>{title}</strong>
                  <span className="muted">{hint}</span>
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
          {busy ? "Saving…" : "Save instance settings"}
        </button>
      </form>
    </section>
  );
}
