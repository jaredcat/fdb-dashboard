import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../lib/api";
import type { RequestItem } from "../lib/types";
import { Modal } from "./modal";
import { MatchPicker, ResultView, type Outcome } from "./result";
import { LinkedText } from "./shared";

interface Field {
  key: string;
  label: string;
  type?: "text" | "long" | "number" | "check";
  value?: string | number | boolean;
  options?: [string, string][];
  optional?: boolean;
  maxLength?: number;
  needs?: string;
  hint?: string;
}
export interface Command {
  name: string;
  label: string;
  explain: string;
  fields?: Field[];
  preset?: Record<string, unknown>;
  about?: string;
  immediate?: boolean;
}

// Matches writes.REPLY_LIMIT on the server.
const REPLY_LIMIT = 100_000;

const limit = (value: number): Field => ({
  key: "limit",
  label: "Most to handle at once",
  type: "number",
  value,
});

export const sendCommand: Command = {
  name: "send",
  label: "Send queued mail",
  explain:
    "Sends real email from your mailbox to brokers. This cannot be undone.",
  fields: [limit(20)],
};

export const newBrokerCommand: Command = {
  name: "add_broker",
  label: "Add a broker",
  explain: "Adds a company that is missing from the list.",
  fields: [
    { key: "name", label: "Name" },
    { key: "email", label: "Privacy email", optional: true },
    { key: "website", label: "Website", optional: true },
  ],
};

export const fixCommand: Command = {
  name: "fix",
  label: "Correct a broker",
  explain: "Corrects a broker's privacy address or request page for good.",
  fields: [
    { key: "text", label: "Broker name" },
    { key: "email", label: "Privacy email", optional: true },
    { key: "page", label: "Request page", optional: true },
    { key: "undo", label: "Drop my correction", type: "check", value: false },
  ],
};

const commands = (teachKinds: [string, string][]): Command[] => [
  sendCommand,
  {
    name: "letters",
    label: "Write letters",
    explain: "Writes deletion requests for review. Nothing is sent.",
    fields: [
      limit(20),
      { key: "match", label: "Only brokers matching", optional: true },
      {
        key: "everything",
        label: "Ask for everything, account included",
        type: "check",
        value: false,
        needs: "match",
        hint: "For a platform you name above. It asks them to close your account and delete all of it.",
      },
    ],
  },
  {
    name: "forms",
    label: "Prepare forms",
    explain: "Lists broker forms for you to fill in yourself.",
    fields: [
      limit(5),
      { key: "match", label: "Only brokers matching", optional: true },
    ],
  },
  {
    name: "chase",
    label: "Chase late brokers",
    explain:
      "Writes reminders and complaints for late brokers. Nothing is sent.",
  },
  {
    name: "routine",
    label: "Run routine",
    explain: "Brings the broker list up to date and prepares what is due.",
    fields: [
      limit(20),
      {
        key: "send",
        label: "Also send real email to brokers",
        type: "check",
        value: false,
      },
    ],
  },
  {
    name: "reply",
    label: "Paste a reply",
    explain:
      "Reads a broker's reply and finds the request it answers. Include the subject line if you can.",
    fields: [{ key: "text", label: "The reply", type: "long" }],
  },
  {
    name: "more",
    label: "Other places to opt out",
    explain: "Shows further services that remove your details.",
    immediate: true,
  },
  {
    name: "skip",
    label: "Skip a broker",
    explain: "Stops writing to a broker, or starts again.",
    fields: [
      { key: "text", label: "Broker name" },
      { key: "undo", label: "Stop skipping it", type: "check", value: false },
    ],
  },
  newBrokerCommand,
  fixCommand,
  {
    name: "teach",
    label: "Teach a reply phrase",
    explain: "Teaches how to read a phrase brokers use in replies.",
    fields: [
      {
        key: "kind",
        label: "It means",
        options: teachKinds,
      },
      { key: "phrase", label: "Phrase" },
    ],
  },
];

const problems: [string, string][] = [
  ["broken", "The form or verification link failed"],
  ["details", "It asks for extra information"],
  ["retry", "Try again"],
];

export function requestCommands(r: RequestItem): Command[] {
  const preset = { ref: r.ref };
  const about = `${r.broker} · ${r.ref}`;
  const list: Command[] = [
    {
      name: "reply",
      label: "Paste a reply",
      explain: "Reads a reply from this broker and updates the request.",
      fields: [{ key: "text", label: "The reply", type: "long" }],
      preset,
    },
  ];
  const { sent, submit, noid, formproblem } = r.commands;
  if (sent)
    list.push({
      name: "outbox_sent",
      label: "I sent this myself",
      explain: "Records that you sent this email yourself.",
      preset: { ids: [sent] },
    });
  if (submit)
    list.push({
      name: "sent",
      label: "I submitted the form",
      explain: "Records that you submitted this broker's form.",
      preset,
    });
  if (noid)
    list.push({
      name: "noid",
      label: "Form demands ID",
      explain: "Writes an answer declining to upload identification.",
      preset,
    });
  if (formproblem.length > 0)
    list.push({
      name: "formproblem",
      label: formproblem.includes("retry") ? "Resume request" : "Form problem",
      explain: formproblem.includes("retry")
        ? "Takes this request off hold."
        : "Records a problem with this broker's form.",
      fields: [
        {
          key: "reason",
          label: "Problem",
          options: problems.filter(([id]) => formproblem.includes(id)),
        },
      ],
      preset,
    });
  list.push(
    {
      name: "their_ref",
      label: r.their_ref ? "Edit broker reference" : "Add broker reference",
      explain:
        "Saves the number this broker gave your request, so later letters can quote it.",
      fields: [
        {
          key: "number",
          label: "Broker reference",
          value: r.their_ref,
          maxLength: 60,
        },
      ],
      preset,
    },
    r.skipped
      ? {
          name: "skip_broker",
          label: "Stop skipping this broker",
          explain: `${r.broker} can receive requests again.`,
          preset: { ref: r.ref, undo: true },
        }
      : {
          name: "skip_broker",
          label: "Skip this broker",
          explain: `Stops writing to ${r.broker}. Unsent email for this broker is discarded. Requests already sent stay on record.`,
          preset: { ref: r.ref, undo: false },
        },
  );
  return list.map((c) => ({ ...c, about }));
}

export function checkFormCommand(r: RequestItem): Command {
  return {
    name: "checkform",
    label: "What will it ask?",
    about: `${r.broker} · ${r.ref}`,
    explain:
      "Reads this broker's form and lists what it asks for. Nothing is filled in or sent.",
    preset: { ref: r.ref },
    fields: r.form_help?.alternate
      ? [
          {
            key: "url",
            label: "Check another page instead",
            optional: true,
            maxLength: 2000,
            hint: "Leave empty to check the form on record. Checking another page hides your details for this request until you check the recorded form.",
          },
        ]
      : [],
  };
}

export function Tools({
  run,
  teachKinds,
}: Readonly<{ run: (c: Command) => void; teachKinds: [string, string][] }>) {
  return (
    <details className="tools">
      <summary>Tools</summary>
      <div className="buttons">
        {commands(teachKinds).map((c) => (
          <button
            key={c.name}
            type="button"
            onClick={() => {
              run(c);
            }}
          >
            {c.label}
          </button>
        ))}
      </div>
    </details>
  );
}

interface Result {
  ok: boolean;
  message: string;
  warning?: string;
  result?: Outcome;
  matches?: { ref: string; label: string }[];
}

function isBlank(value: unknown) {
  return typeof value !== "string" || !value.trim();
}

function updated(
  fields: Field[],
  previous: Record<string, unknown>,
  key: string,
  value: unknown,
) {
  const next = { ...previous, [key]: value };
  if (isBlank(value)) {
    for (const other of fields) {
      if (other.needs === key) next[other.key] = false;
    }
  }
  return next;
}

export function CommandDialog({
  command,
  path,
  done,
  expired,
  close,
  review,
}: Readonly<{
  command: Command;
  path: string;
  done: () => Promise<void>;
  expired: () => Promise<void>;
  close: () => void;
  review: (tab: "outbox" | "action") => void;
}>) {
  const [values, setValues] = useState<Record<string, unknown>>(() => ({
    ...command.preset,
    ...Object.fromEntries(
      (command.fields ?? []).map((f) => [
        f.key,
        f.value ?? f.options?.[0][0] ?? "",
      ]),
    ),
  }));
  const fields = command.fields ?? [];
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");

  async function submit(
    isAccepted: boolean,
    extra: Record<string, unknown> = {},
  ) {
    setBusy(true);
    setError("");
    try {
      setResult(
        await api<Result>(path, {
          command: command.name,
          args: {
            ...values,
            ...extra,
            ...(isAccepted && { accept_warning: true }),
          },
          confirm: true,
        }),
      );
      await done();
    } catch (error_) {
      if (error_ instanceof ApiError && error_.status === 401) void expired();
      setError((error_ as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const started = useRef(false);
  useEffect(() => {
    if (!command.immediate || started.current) return;
    started.current = true;
    void submit(false);
  });

  function input(field: Field) {
    const set = (value: unknown) => {
      setValues((previous) => updated(fields, previous, field.key, value));
    };
    const value = values[field.key];
    if (field.type === "check")
      return (
        <input
          type="checkbox"
          checked={value === true}
          disabled={!!field.needs && isBlank(values[field.needs])}
          onChange={(event) => {
            set(event.target.checked);
          }}
        />
      );
    if (field.options)
      return (
        <select
          value={String(value)}
          onChange={(event) => {
            set(event.target.value);
          }}
        >
          {field.options.map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
      );
    if (field.type === "long")
      return (
        <textarea
          required
          rows={8}
          maxLength={REPLY_LIMIT}
          value={String(value)}
          onChange={(event) => {
            set(event.target.value);
          }}
        />
      );
    if (field.type === "number")
      return (
        <input
          type="number"
          min={1}
          max={100}
          required
          value={Number(value)}
          onChange={(event) => {
            set(Number(event.target.value));
          }}
        />
      );
    return (
      <input
        required={!field.optional}
        maxLength={field.maxLength}
        value={String(value)}
        onChange={(event) => {
          set(event.target.value);
        }}
      />
    );
  }

  const warning = result?.warning;
  let confirmText = "Confirm";
  if (busy) confirmText = "Working…";
  else if (warning) confirmText = "I understand, continue";
  let finished = null;
  if (result?.result)
    finished = (
      <ResultView
        ok={result.ok}
        message={result.message}
        outcome={result.result}
        reviewOutbox={() => {
          review("outbox");
        }}
        reviewForms={() => {
          review("action");
        }}
      />
    );
  else if (result?.matches)
    finished = (
      <MatchPicker
        message={result.message}
        matches={result.matches}
        busy={busy}
        error={error}
        back={() => {
          setResult(null);
          setError("");
        }}
        choose={(reference) => {
          void submit(false, { ref: reference });
        }}
      />
    );
  else if (result && !warning)
    finished = (
      <pre className={result.ok ? "output" : "output error"}>
        <LinkedText text={result.message} />
      </pre>
    );
  if (!finished && command.immediate)
    finished = error ? (
      <>
        <p className="error" role="alert">
          {error}
        </p>
        <button
          type="button"
          onClick={() => {
            void submit(false);
          }}
        >
          Try again
        </button>
      </>
    ) : (
      <p role="status">Loading…</p>
    );
  return (
    <Modal
      title={command.label}
      close={() => {
        if (!busy) close();
      }}
    >
      {command.about && <p className="muted">{command.about}</p>}
      {finished ?? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void submit(!!warning);
          }}
        >
          <p>{command.explain}</p>
          {command.fields?.map((field) => (
            <label className="field" key={field.key}>
              <span>{field.label}</span>
              {input(field)}
              {field.hint && <small className="muted">{field.hint}</small>}
            </label>
          ))}
          {warning && (
            <p className="alert" role="alert">
              {warning}
            </p>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <div className="buttons dialog-actions">
            <button type="button" disabled={busy} onClick={close}>
              Cancel
            </button>
            <button type="submit" className="primary" disabled={busy}>
              {confirmText}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
