import { useState } from "react";

import { api, ApiError } from "../lib/api";
import type { RequestItem } from "../lib/types";
import { Modal } from "./modal";

interface Field {
  key: string;
  label: string;
  type?: "text" | "long" | "number" | "check";
  value?: string | number | boolean;
  options?: [string, string][];
  optional?: boolean;
}
export interface Command {
  name: string;
  label: string;
  explain: string;
  fields?: Field[];
  preset?: Record<string, string>;
}

const limit = (value: number): Field => ({
  key: "limit",
  label: "Most to handle at once",
  type: "number",
  value,
});

const commands: Command[] = [
  {
    name: "send",
    label: "Send queued mail",
    explain:
      "Sends real email from your mailbox to brokers. This cannot be undone.",
    fields: [limit(20)],
  },
  {
    name: "letters",
    label: "Write letters",
    explain: "Writes deletion requests for review. Nothing is sent.",
    fields: [
      limit(20),
      { key: "match", label: "Only brokers matching", optional: true },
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
    name: "more",
    label: "Other places to opt out",
    explain: "Shows further services that remove your details.",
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
  {
    name: "add_broker",
    label: "Add a broker",
    explain: "Adds a company that is missing from the list.",
    fields: [
      { key: "name", label: "Name" },
      { key: "email", label: "Privacy email", optional: true },
      { key: "website", label: "Website", optional: true },
    ],
  },
  {
    name: "fix",
    label: "Correct a broker",
    explain: "Corrects a broker's privacy address or request page for good.",
    fields: [
      { key: "text", label: "Broker name" },
      { key: "email", label: "Privacy email", optional: true },
      { key: "page", label: "Request page", optional: true },
      { key: "undo", label: "Drop my correction", type: "check", value: false },
    ],
  },
  {
    name: "teach",
    label: "Teach a reply phrase",
    explain: "Teaches how to read a phrase brokers use in replies.",
    fields: [
      {
        key: "kind",
        label: "It means",
        options: [
          ["done", "They deleted it"],
          ["no_record", "They hold nothing"],
          ["acknowledged", "They received it"],
          ["refused", "They refused"],
        ],
      },
      { key: "phrase", label: "Phrase" },
    ],
  },
];

export function requestCommands(r: RequestItem): Command[] {
  const preset = { ref: r.ref };
  return [
    {
      name: "reply",
      label: "Paste a reply",
      explain: "Reads a reply from this broker and updates the request.",
      fields: [{ key: "text", label: "The reply", type: "long" }],
      preset,
    },
    {
      name: "sent",
      label: "I sent this myself",
      explain: "Records that you sent this request.",
      preset,
    },
    {
      name: "noid",
      label: "Form demands ID",
      explain: "Writes an answer declining to upload identification.",
      preset,
    },
    {
      name: "formproblem",
      label: "Form problem",
      explain: "Records a problem with this broker's form.",
      fields: [
        {
          key: "reason",
          label: "Problem",
          options: [
            ["broken", "The form or verification link failed"],
            ["details", "It asks for extra information"],
            ["retry", "Try again"],
          ],
        },
      ],
      preset,
    },
  ];
}

export function Tools({ run }: Readonly<{ run: (c: Command) => void }>) {
  return (
    <details className="tools">
      <summary>Tools</summary>
      <div className="buttons">
        {commands.map((c) => (
          <button
            key={c.name}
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
}

export function CommandDialog({
  command,
  path,
  done,
  expired,
  close,
}: Readonly<{
  command: Command;
  path: string;
  done: () => Promise<void>;
  expired: () => Promise<void>;
  close: () => void;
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
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");

  async function submit(isAccepted: boolean) {
    setBusy(true);
    setError("");
    try {
      setResult(
        await api<Result>(path, {
          command: command.name,
          args: isAccepted ? { ...values, accept_warning: true } : values,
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

  function input(field: Field) {
    const set = (value: unknown) => {
      setValues((previous) => ({ ...previous, [field.key]: value }));
    };
    const value = values[field.key];
    if (field.type === "check")
      return (
        <input
          type="checkbox"
          checked={value === true}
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
          maxLength={8000}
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
  return (
    <Modal
      title={command.label}
      close={() => {
        if (!busy) close();
      }}
    >
      {command.preset?.ref && <p className="muted">{command.preset.ref}</p>}
      {result && !warning ? (
        <pre className={result.ok ? "output" : "output error"}>
          {result.message}
        </pre>
      ) : (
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
            <button className="primary" disabled={busy}>
              {confirmText}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
