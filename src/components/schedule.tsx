import React, { useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
import { formatDate, t, useLocale } from "../lib/i18n";
import type { PersonSchedule } from "../lib/types";
import { Modal } from "./modal";

export function when(seconds: number | null, timezone: string) {
  if (!seconds) return t("schedule.not_scheduled");
  return `${formatDate(new Date(seconds * 1000), {
    weekday: "long",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  })} (${timezone})`;
}

function payload(values: PersonSchedule, canAutoSend: boolean) {
  return {
    fdb_enabled: values.fdb_enabled,
    weekday: values.weekday,
    time: values.time.slice(0, 5),
    limit: values.limit,
    digest_enabled: values.digest_enabled,
    digest_delay_hours: values.digest_delay_hours,
    digest_weekday: values.digest_weekday,
    digest_time: values.digest_time.slice(0, 5),
    ...(canAutoSend && { auto_send: values.auto_send }),
  };
}

function weekdays() {
  return [0, 1, 2, 3, 4, 5, 6].map((index) => t(`weekday.${String(index)}`));
}

export function ScheduleForm({
  initial,
  canAutoSend,
  busy,
  save,
}: Readonly<{
  initial: PersonSchedule;
  canAutoSend: boolean;
  busy: boolean;
  save: (body: object) => Promise<void>;
}>) {
  const [values, setValues] = useState(initial);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const isLocked = busy || saving;
  const days = weekdays();

  useEffect(() => {
    setValues(initial);
  }, [initial]);

  function set<K extends keyof PersonSchedule>(
    key: K,
    value: PersonSchedule[K],
  ) {
    setValues((previous) => ({ ...previous, [key]: value }));
  }

  async function submit(event: React.SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      await save(payload(values, canAutoSend));
    } catch (error_) {
      setError((error_ as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form
      onSubmit={(event) => {
        void submit(event);
      }}
    >
      <fieldset disabled={isLocked}>
        <label className="policy choices">
          <input
            type="checkbox"
            checked={values.fdb_enabled}
            onChange={(event) => {
              set("fdb_enabled", event.target.checked);
            }}
          />
          <strong>{t("schedule.weekly")}</strong>
          <span className="muted">{t("schedule.weekly_help")}</span>
        </label>
        <div className="profile-grid">
          <label className="field">
            <span>{t("schedule.day")}</span>
            <select
              name="fdb-weekday"
              value={values.weekday}
              onChange={(event) => {
                set("weekday", Number(event.target.value));
              }}
            >
              {days.map((day, index) => (
                <option key={day} value={index}>
                  {day}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>{t("schedule.time_label")}</span>
            <input
              required
              type="time"
              name="fdb-time"
              value={values.time}
              onChange={(event) => {
                set("time", event.target.value);
              }}
            />
            <small className="muted">
              {t("schedule.server_time", { zone: values.timezone })}
            </small>
          </label>
        </div>
        <label className="field">
          <span>{t("schedule.limit")}</span>
          <input
            required
            type="number"
            name="fdb-limit"
            min={1}
            max={100}
            value={values.limit}
            onChange={(event) => {
              set("limit", Number(event.target.value));
            }}
          />
        </label>
        {canAutoSend && (
          <label className="policy choices">
            <input
              type="checkbox"
              checked={values.auto_send}
              onChange={(event) => {
                set("auto_send", event.target.checked);
              }}
            />
            <strong>{t("schedule.auto_send")}</strong>
            <span className="muted">{t("schedule.auto_send_help")}</span>
          </label>
        )}
        {!canAutoSend && (
          <p className="muted">
            {t(values.auto_send ? "schedule.auto_on" : "schedule.auto_off")}
          </p>
        )}
        <label className="policy choices">
          <input
            type="checkbox"
            checked={values.digest_enabled}
            onChange={(event) => {
              set("digest_enabled", event.target.checked);
            }}
          />
          <strong>{t("schedule.digest")}</strong>
          <span className="muted">
            {t(
              values.fdb_enabled
                ? "schedule.digest_after"
                : "schedule.digest_own",
            )}
          </span>
        </label>
        {values.digest_enabled && values.fdb_enabled && (
          <label className="field">
            <span>{t("schedule.delay")}</span>
            <input
              required
              type="number"
              name="digest-delay"
              min={1}
              max={168}
              value={values.digest_delay_hours}
              onChange={(event) => {
                set("digest_delay_hours", Number(event.target.value));
              }}
            />
            <small className="muted">{t("schedule.delay_help")}</small>
          </label>
        )}
        {values.digest_enabled && !values.fdb_enabled && (
          <div className="profile-grid">
            <label className="field">
              <span>{t("schedule.digest_day")}</span>
              <select
                name="digest-weekday"
                value={values.digest_weekday}
                onChange={(event) => {
                  set("digest_weekday", Number(event.target.value));
                }}
              >
                {days.map((day, index) => (
                  <option key={day} value={index}>
                    {day}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>{t("schedule.digest_time")}</span>
              <input
                required
                type="time"
                name="digest-time"
                value={values.digest_time}
                onChange={(event) => {
                  set("digest_time", event.target.value);
                }}
              />
            </label>
          </div>
        )}
      </fieldset>
      <dl className="schedule-status">
        <div>
          <dt>{t("schedule.next_fdb")}</dt>
          <dd>{when(values.next_fdb, values.timezone)}</dd>
        </div>
        <div>
          <dt>{t("schedule.next_digest")}</dt>
          <dd>{when(values.next_digest, values.timezone)}</dd>
        </div>
        <div>
          <dt>{t("schedule.last_fdb")}</dt>
          <dd>
            {values.last_fdb_run
              ? when(values.last_fdb_run, values.timezone)
              : t("schedule.not_run")}
          </dd>
        </div>
        <div>
          <dt>{t("schedule.last_digest")}</dt>
          <dd>
            {values.last_digest
              ? when(values.last_digest, values.timezone)
              : t("schedule.not_sent")}
          </dd>
        </div>
      </dl>
      {values.last_error && (
        <p className="error" role="alert">
          {values.last_error}
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="primary" disabled={isLocked}>
        {t(saving ? "app.saving" : "schedule.save")}
      </button>
    </form>
  );
}

export function ScheduleSettings({
  base,
  expired,
}: Readonly<{ base: string; expired: () => Promise<void> }>) {
  const [schedule, setSchedule] = useState<PersonSchedule | null>(null);
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const active = useLocale();

  useEffect(() => {
    let isCurrent = true;
    async function load() {
      try {
        const result = await api<PersonSchedule>(base + "/schedule");
        if (!isCurrent) return;
        setSchedule(result);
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
  if (!schedule)
    return (
      <p className="mailbox" role="status">
        {t("schedule.loading")}
      </p>
    );

  return (
    <section className="panel profile mailbox" aria-labelledby="schedule-title">
      <div className="mailbox-head">
        <h2 id="schedule-title">{t("schedule.title")}</h2>
        <span className={"badge" + (schedule.fdb_enabled ? " badge-done" : "")}>
          {t(schedule.fdb_enabled ? "schedule.on" : "schedule.off")}
        </span>
      </div>
      <p className="muted">{t("schedule.intro")}</p>
      <ScheduleForm
        initial={schedule}
        canAutoSend
        busy={false}
        save={async (body) => {
          setSchedule(await api<PersonSchedule>(base + "/schedule", body));
        }}
      />
    </section>
  );
}

export function ScheduleDialog({
  name,
  slug,
  close,
}: Readonly<{ name: string; slug: string; close: () => void }>) {
  const [schedule, setSchedule] = useState<PersonSchedule | null>(null);
  const [error, setError] = useState("");
  const active = useLocale();

  useEffect(() => {
    let isCurrent = true;
    async function load() {
      try {
        const result = await api<PersonSchedule>(
          `/api/admin/schedule?slug=${encodeURIComponent(slug)}`,
        );
        if (isCurrent) setSchedule(result);
      } catch (error_) {
        if (isCurrent) setError((error_ as Error).message);
      }
    }
    void load();
    return () => {
      isCurrent = false;
    };
  }, [slug, active]);

  return (
    <Modal title={t("schedule.when", { name })} close={close}>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!schedule && !error && <p role="status">{t("schedule.loading")}</p>}
      {schedule && (
        <ScheduleForm
          initial={schedule}
          canAutoSend={false}
          busy={false}
          save={async (body) => {
            setSchedule(
              await api<PersonSchedule>("/api/admin/schedule", {
                slug,
                ...body,
              }),
            );
            close();
          }}
        />
      )}
    </Modal>
  );
}
