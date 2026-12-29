import React, { useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
import type { PersonSchedule } from "../lib/types";
import { Modal } from "./modal";

const days = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

export function when(seconds: number | null, timezone: string) {
  if (!seconds) return "Not scheduled";
  return `${new Date(seconds * 1000).toLocaleString(undefined, {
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
          <strong>Run FDB every week</strong>
          <span className="muted">
            Refreshes the broker list, writes due letters and reminders, and
            reads the mailbox. Letters stay in the Outbox unless automatic
            sending is on.
          </span>
        </label>
        <div className="profile-grid">
          <label className="field">
            <span>Day</span>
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
            <span>Time</span>
            <input
              required
              type="time"
              name="fdb-time"
              value={values.time}
              onChange={(event) => {
                set("time", event.target.value);
              }}
            />
            <small className="muted">Server time: {values.timezone}</small>
          </label>
        </div>
        <label className="field">
          <span>Most new letters each run</span>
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
            <strong>Send queued mail on the weekly run</strong>
            <span className="muted">
              Sends real email from this mailbox to brokers. This cannot be
              undone. Leave this off to review letters in the Outbox first.
            </span>
          </label>
        )}
        {!canAutoSend && (
          <p className="muted">
            Automatic sending is{" "}
            {values.auto_send ? "on for this person" : "off"}. Only they can
            change it, because letters go out in their name.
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
          <strong>Email a weekly digest</strong>
          <span className="muted">
            {values.fdb_enabled
              ? "Sends the digest after the weekly FDB run, so replies have time to arrive."
              : "Sends the digest on its own weekly time while FDB is not scheduled."}
          </span>
        </label>
        {values.digest_enabled && values.fdb_enabled && (
          <label className="field">
            <span>Hours after the FDB run</span>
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
            <small className="muted">
              48 hours is the usual wait for the first broker replies.
            </small>
          </label>
        )}
        {values.digest_enabled && !values.fdb_enabled && (
          <div className="profile-grid">
            <label className="field">
              <span>Digest day</span>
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
              <span>Digest time</span>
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
          <dt>Next FDB run</dt>
          <dd>{when(values.next_fdb, values.timezone)}</dd>
        </div>
        <div>
          <dt>Next digest</dt>
          <dd>{when(values.next_digest, values.timezone)}</dd>
        </div>
        <div>
          <dt>Last FDB run</dt>
          <dd>
            {values.last_fdb_run
              ? when(values.last_fdb_run, values.timezone)
              : "Has not run yet"}
          </dd>
        </div>
        <div>
          <dt>Last digest</dt>
          <dd>
            {values.last_digest
              ? when(values.last_digest, values.timezone)
              : "Has not been sent yet"}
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
        {saving ? "Saving…" : "Save schedule"}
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
  }, [base, attempt, expired]);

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
  if (!schedule)
    return (
      <p className="mailbox" role="status">
        Loading schedule…
      </p>
    );

  return (
    <section className="panel profile mailbox" aria-labelledby="schedule-title">
      <div className="mailbox-head">
        <h2 id="schedule-title">Weekly run</h2>
        <span className={"badge" + (schedule.fdb_enabled ? " badge-done" : "")}>
          {schedule.fdb_enabled ? "On" : "Off"}
        </span>
      </div>
      <p className="muted">
        Choose when this dashboard runs FDB. Nothing is scheduled until you turn
        the weekly run on and save.
      </p>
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
  }, [slug]);

  return (
    <Modal title={`When ${name}'s dashboard runs`} close={close}>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!schedule && !error && <p role="status">Loading schedule…</p>}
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
