import React, { useState } from "react";

import type { InstanceSettings } from "../lib/types";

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
  const [prompt, setPrompt] = useState(settings.prompt_public_url.value);
  const [ntfyUrl, setNtfyUrl] = useState(settings.ntfy_url.value);
  const [ntfyTopic, setNtfyTopic] = useState(settings.ntfy_topic.value);
  const [ntfyToken, setNtfyToken] = useState("");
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
        prompt_public_url: prompt.trim(),
        ntfy_url: ntfyUrl.trim(),
        ntfy_topic: ntfyTopic.trim(),
        ntfy_token: ntfyToken.trim(),
      });
      setNtfyToken("");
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
            <span>Digest confirmation address</span>
            <input
              name="instance-prompt"
              autoComplete="off"
              spellCheck={false}
              placeholder="https://prompt.example.com"
              value={prompt}
              disabled={settings.prompt_public_url.managed}
              onChange={(event) => {
                setPrompt(event.target.value);
              }}
            />
            <small className="muted">
              {settings.prompt_public_url.managed
                ? "Set by the server environment."
                : "Adds confirm and dismiss links to the digest. The prompt service and serve-actions still have to be running."}
              {settings.prompt_ready ? " Confirmation links are ready." : ""}
            </small>
          </label>
          <div className="profile-grid">
            <label className="field">
              <span>ntfy server</span>
              <input
                name="instance-ntfy-url"
                autoComplete="off"
                spellCheck={false}
                placeholder="https://ntfy.example.com"
                value={ntfyUrl}
                disabled={settings.ntfy_managed}
                onChange={(event) => {
                  setNtfyUrl(event.target.value);
                }}
              />
            </label>
            <label className="field">
              <span>ntfy topic</span>
              <input
                name="instance-ntfy-topic"
                autoComplete="off"
                spellCheck={false}
                value={ntfyTopic}
                disabled={settings.ntfy_managed}
                onChange={(event) => {
                  setNtfyTopic(event.target.value);
                }}
              />
            </label>
          </div>
          <label className="field">
            <span>ntfy token</span>
            <input
              type="password"
              name="instance-ntfy-token"
              autoComplete="new-password"
              placeholder={
                settings.ntfy_token_set ? "Saved. Leave empty to keep it" : ""
              }
              value={ntfyToken}
              disabled={settings.ntfy_managed}
              onChange={(event) => {
                setNtfyToken(event.target.value);
              }}
            />
            <small className="muted">
              {settings.ntfy_managed
                ? "Set by the server environment."
                : "Used when a scheduled digest cannot be sent. All three ntfy fields are needed."}
            </small>
          </label>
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
