import React, { useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
import type {
  Place,
  Profile,
  ProfileSaved,
  ProfileSettings,
} from "../lib/types";
import { External, LinkedText } from "./shared";

const policy =
  "https://github.com/gary23w/f-ck_data_brokers/blob/main/policy.md";

function groups(places: Place[]) {
  const found = new Map<string, Place[]>();
  for (const place of places)
    found.set(place.group, [...(found.get(place.group) ?? []), place]);
  return [...found];
}

export function ProfileForm({
  base,
  expired,
  saved,
  lockRevision = 0,
}: Readonly<{
  base: string;
  expired: () => Promise<void>;
  saved: (result: ProfileSaved) => Promise<void>;
  lockRevision?: number;
}>) {
  type TextField = Exclude<keyof Profile, "reply_only">;
  const [settings, setSettings] = useState<ProfileSettings | null>(null);
  const [values, setValues] = useState<Profile | null>(null);
  const [isAccepted, setAccepted] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let isCurrent = true;
    async function load() {
      try {
        const result = await api<ProfileSettings>(base + "/profile");
        if (!isCurrent) return;
        setSettings(result);
        setValues(result.profile);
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
  }, [base, attempt, expired]);

  useEffect(() => {
    if (!lockRevision) return;
    let isCurrent = true;
    async function refresh() {
      try {
        const result = await api<ProfileSettings>(base + "/profile");
        if (!isCurrent) return;
        setSettings(
          (previous) =>
            previous && { ...previous, email_locked: result.email_locked },
        );
        if (result.email_locked)
          setValues(
            (previous) =>
              previous && { ...previous, email: result.profile.email },
          );
      } catch {
        // The lock is checked again when the profile is saved.
      }
    }
    void refresh();
    return () => {
      isCurrent = false;
    };
  }, [base, lockRevision]);

  if (loadError)
    return (
      <div className="alert" role="alert">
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
  if (!settings || !values) return <p role="status">Loading profile…</p>;

  const isSetup = !settings.configured;
  const isChanged =
    isSetup ||
    (Object.keys(values) as (keyof Profile)[]).some(
      (key) => values[key] !== settings.profile[key],
    );

  function set<K extends keyof Profile>(key: K, value: Profile[K]) {
    setValues((previous) => previous && { ...previous, [key]: value });
  }

  async function submit(event: React.SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!values) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<ProfileSaved>(
        base + "/profile",
        isSetup
          ? { ...values, setup: true, accept_policy: isAccepted }
          : values,
      );
      setSettings(result);
      setValues(result.profile);
      await saved(result);
    } catch (error_) {
      if (error_ instanceof ApiError && error_.status === 401) void expired();
      setError((error_ as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function field(
    key: TextField,
    label: string,
    options: {
      type?: string;
      required?: boolean;
      hint?: string;
      autoComplete?: string;
      readOnly?: boolean;
      placeholder?: string;
    } = {},
  ) {
    const { hint, ...input } = options;
    return (
      <label className="field">
        <span>
          {label}
          {!options.required && <span className="muted"> (optional)</span>}
        </span>
        <input
          {...input}
          name={key}
          maxLength={key === "email2" ? 2000 : 200}
          value={values?.[key] ?? ""}
          onChange={(event) => {
            set(key, event.target.value);
          }}
        />
        {hint && <small className="muted">{hint}</small>}
      </label>
    );
  }

  let submitLabel = isSetup ? "Set up profile" : "Save changes";
  if (busy)
    submitLabel = isSetup ? "Setting up and loading brokers…" : "Saving…";

  return (
    <form
      className="panel profile"
      onSubmit={(event) => {
        void submit(event);
      }}
    >
      <h2>{isSetup ? "Set up your profile" : "Your details"}</h2>
      <p className="muted">
        Letters carry your name and email, plus any optional details below. They
        never include a street address, birthday or ID.
        {!isSetup && " Unsent requests are rewritten when you save."}
      </p>

      <fieldset disabled={busy}>
        <div className="profile-grid">
          {field("name", "Full legal name", {
            required: true,
            autoComplete: "name",
          })}
          {field("email", "Email for these requests", {
            type: "email",
            required: true,
            readOnly: settings.email_locked,
            autoComplete: "email",
            hint: settings.email_locked
              ? "This address is connected to your mailbox. Disconnect the mailbox below to change it."
              : "Letters are sent from this address and brokers reply to it.",
          })}
        </div>

        <label className="policy">
          <input
            type="checkbox"
            checked={values.reply_only}
            onChange={(event) => {
              set("reply_only", event.target.checked);
            }}
          />
          <strong>This is a new address used only for these requests</strong>
          <span className="muted">
            Recommended. A separate mailbox keeps replies out of your main
            inbox. Brokers are given your other emails to find you by, and asked
            not to add this one to your records.
          </span>
        </label>

        {field(
          "email2",
          values.reply_only
            ? "Emails brokers may know you by"
            : "Other emails brokers may have",
          {
            required: values.reply_only,
            autoComplete: "off",
            placeholder: "you@example.com, old@example.com",
            hint: "Separate several addresses with commas.",
          },
        )}

        {settings.alias_domain && (
          <p className="muted">
            Each broker is written to from its own address at{" "}
            {settings.alias_domain}.
          </p>
        )}

        <label className="field">
          <span>Where you live</span>
          <select
            required
            name="place"
            value={values.place}
            onChange={(event) => {
              set("place", event.target.value);
            }}
          >
            <option value="">Choose a location</option>
            {groups(settings.places).map(([group, places]) => (
              <optgroup key={group} label={group}>
                {places.map((place) => (
                  <option key={place.id} value={place.id}>
                    {place.label}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
          <small className="muted">
            Decides which privacy law your letters cite.
          </small>
        </label>

        <div className="profile-grid three">
          {field("city", "City or town", { autoComplete: "address-level2" })}
          {field("region", "State or region", {
            autoComplete: "address-level1",
          })}
          {field("country", "Country", { autoComplete: "country-name" })}
        </div>

        {isSetup && (
          <label className="policy">
            <input
              type="checkbox"
              required
              checked={isAccepted}
              onChange={(event) => {
                setAccepted(event.target.checked);
              }}
            />
            <strong>I accept the f-ck_data_brokers policy</strong>
            <span className="muted">
              I send these letters in my own name and am responsible for them.{" "}
              <External href={policy}>Read the policy ↗</External>
            </span>
          </label>
        )}
      </fieldset>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="buttons profile-actions">
        <button type="submit" className="primary" disabled={busy || !isChanged}>
          {submitLabel}
        </button>
        {!isSetup && isChanged && (
          <button
            type="button"
            className="quiet"
            disabled={busy}
            onClick={() => {
              setValues(settings.profile);
              setError("");
            }}
          >
            Discard changes
          </button>
        )}
      </div>
    </form>
  );
}

export function ProfileNotice({
  result,
  close,
}: Readonly<{ result: ProfileSaved; close: () => void }>) {
  return (
    <div className="notice profile-notice" role="status">
      <div>
        <strong>{result.message}</strong>
        {result.notes.map((note) => (
          <p key={note}>
            <LinkedText text={note} />
          </p>
        ))}
      </div>
      <button type="button" className="quiet" onClick={close}>
        Close
      </button>
    </div>
  );
}
