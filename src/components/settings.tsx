import React, { useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
import { t, useLocale } from "../lib/i18n";
import { upstreamPolicy } from "../lib/legal";
import type {
  Place,
  Profile,
  ProfileSaved,
  ProfileSettings,
} from "../lib/types";
import { External, LinkedText } from "./shared";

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
  const active = useLocale();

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
  }, [base, attempt, expired, active]);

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
          {t("app.try_again")}
        </button>
      </div>
    );
  if (!settings || !values) return <p role="status">{t("profile.loading")}</p>;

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
          {!options.required && (
            <span className="muted"> {t("profile.optional")}</span>
          )}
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

  let submitLabel = t(isSetup ? "profile.setup_action" : "profile.save");
  if (busy) submitLabel = t(isSetup ? "profile.setting_up" : "app.saving");

  return (
    <form
      className="panel profile"
      onSubmit={(event) => {
        void submit(event);
      }}
    >
      <h2>{t(isSetup ? "profile.setup" : "profile.details")}</h2>
      <p className="muted">
        {t("profile.intro")}
        {!isSetup && t("profile.rewrite_help")}
      </p>

      <fieldset disabled={busy}>
        <div className="profile-grid">
          {field("name", t("profile.name"), {
            required: true,
            autoComplete: "name",
          })}
          {field("email", t("profile.email"), {
            type: "email",
            required: true,
            readOnly: settings.email_locked,
            autoComplete: "email",
            hint: t(
              settings.email_locked
                ? "profile.email_locked"
                : "profile.email_help",
            ),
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
          <strong>{t("profile.reply_only")}</strong>
          <span className="muted">{t("profile.reply_only_help")}</span>
        </label>

        {field(
          "email2",
          t(values.reply_only ? "profile.email2_reply" : "profile.email2"),
          {
            required: values.reply_only,
            autoComplete: "off",
            placeholder: t("profile.email2_placeholder"),
            hint: t("profile.email2_help"),
          },
        )}

        {settings.alias_domain && (
          <p className="muted">
            {t("profile.alias", { domain: settings.alias_domain })}
          </p>
        )}

        <label className="field">
          <span>{t("profile.where")}</span>
          <select
            required
            name="place"
            value={values.place}
            onChange={(event) => {
              set("place", event.target.value);
            }}
          >
            <option value="">{t("profile.choose_location")}</option>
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
          <small className="muted">{t("profile.law")}</small>
        </label>

        <div className="profile-grid three">
          {field("city", t("profile.city"), { autoComplete: "address-level2" })}
          {field("region", t("profile.region"), {
            autoComplete: "address-level1",
          })}
          {field("country", t("profile.country"), {
            autoComplete: "country-name",
          })}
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
            <strong>{t("profile.accept")}</strong>
            <span className="muted">
              {t("profile.accept_help")}{" "}
              <External href={upstreamPolicy}>
                {t("profile.read_policy")}
              </External>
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
            {t("profile.discard")}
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
        {t("app.close")}
      </button>
    </div>
  );
}
