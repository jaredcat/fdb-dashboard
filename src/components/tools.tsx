import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../lib/api";
import { t } from "../lib/i18n";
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
  label: t("tools.limit"),
  type: "number",
  value,
});

export function sendCommand(): Command {
  return {
    name: "send",
    label: t("tools.send"),
    explain: t("tools.send_help"),
    fields: [limit(20)],
  };
}

export function newBrokerCommand(): Command {
  return {
    name: "add_broker",
    label: t("tools.add_broker"),
    explain: t("tools.add_broker_help"),
    fields: [
      { key: "name", label: t("tools.name") },
      { key: "email", label: t("tools.privacy_email"), optional: true },
      { key: "website", label: t("tools.website"), optional: true },
    ],
  };
}

export function fixCommand(): Command {
  return {
    name: "fix",
    label: t("tools.fix"),
    explain: t("tools.fix_help"),
    fields: [
      { key: "text", label: t("tools.broker_name") },
      { key: "email", label: t("tools.privacy_email"), optional: true },
      { key: "page", label: t("tools.request_page"), optional: true },
      { key: "undo", label: t("tools.drop_fix"), type: "check", value: false },
    ],
  };
}

const commands = (teachKinds: [string, string][]): Command[] => [
  sendCommand(),
  {
    name: "letters",
    label: t("tools.letters"),
    explain: t("tools.letters_help"),
    fields: [
      limit(20),
      { key: "match", label: t("tools.match"), optional: true },
      {
        key: "everything",
        label: t("tools.everything"),
        type: "check",
        value: false,
        needs: "match",
        hint: t("tools.everything_help"),
      },
    ],
  },
  {
    name: "forms",
    label: t("tools.forms"),
    explain: t("tools.forms_help"),
    fields: [
      limit(5),
      { key: "match", label: t("tools.match"), optional: true },
    ],
  },
  {
    name: "chase",
    label: t("tools.chase"),
    explain: t("tools.chase_help"),
  },
  {
    name: "routine",
    label: t("tools.routine"),
    explain: t("tools.routine_help"),
    fields: [
      limit(20),
      {
        key: "send",
        label: t("tools.also_send"),
        type: "check",
        value: false,
      },
    ],
  },
  {
    name: "reply",
    label: t("tools.reply"),
    explain: t("tools.reply_help"),
    fields: [{ key: "text", label: t("tools.reply_text"), type: "long" }],
  },
  {
    name: "more",
    label: t("tools.more"),
    explain: t("tools.more_help"),
    immediate: true,
  },
  {
    name: "skip",
    label: t("tools.skip"),
    explain: t("tools.skip_help"),
    fields: [
      { key: "text", label: t("tools.broker_name") },
      {
        key: "undo",
        label: t("tools.stop_skipping"),
        type: "check",
        value: false,
      },
    ],
  },
  newBrokerCommand(),
  fixCommand(),
  {
    name: "teach",
    label: t("tools.teach"),
    explain: t("tools.teach_help"),
    fields: [
      {
        key: "kind",
        label: t("tools.means"),
        options: teachKinds,
      },
      { key: "phrase", label: t("tools.phrase") },
    ],
  },
];

const problems = (): [string, string][] => [
  ["broken", t("tools.problem_broken")],
  ["details", t("tools.problem_details")],
  ["retry", t("tools.problem_retry")],
];

export function requestCommands(r: RequestItem): Command[] {
  const preset = { ref: r.ref };
  const about = `${r.broker} · ${r.ref}`;
  const list: Command[] = [
    {
      name: "reply",
      label: t("tools.reply"),
      explain: t("tools.reply_one_help"),
      fields: [{ key: "text", label: t("tools.reply_text"), type: "long" }],
      preset,
    },
  ];
  const { sent, submit, noid, formproblem } = r.commands;
  if (sent)
    list.push({
      name: "outbox_sent",
      label: t("tools.sent_myself"),
      explain: t("tools.sent_myself_help"),
      preset: { ids: [sent] },
    });
  if (submit)
    list.push({
      name: "sent",
      label: t("board.submitted_form"),
      explain: t("tools.submitted_help"),
      preset,
    });
  if (noid)
    list.push({
      name: "noid",
      label: t("tools.noid"),
      explain: t("tools.noid_help"),
      preset,
    });
  if (formproblem.length > 0)
    list.push({
      name: "formproblem",
      label: t(
        formproblem.includes("retry") ? "tools.resume" : "tools.form_problem",
      ),
      explain: t(
        formproblem.includes("retry")
          ? "tools.resume_help"
          : "tools.form_problem_help",
      ),
      fields: [
        {
          key: "reason",
          label: t("tools.problem"),
          options: problems().filter(([id]) => formproblem.includes(id)),
        },
      ],
      preset,
    });
  list.push(
    {
      name: "their_ref",
      label: t(r.their_ref ? "tools.edit_ref" : "tools.add_ref"),
      explain: t("tools.ref_help"),
      fields: [
        {
          key: "number",
          label: t("board.broker_reference"),
          value: r.their_ref,
          maxLength: 60,
        },
      ],
      preset,
    },
    r.skipped
      ? {
          name: "skip_broker",
          label: t("tools.unskip_one"),
          explain: t("tools.unskip_help", { name: r.broker }),
          preset: { ref: r.ref, undo: true },
        }
      : {
          name: "skip_broker",
          label: t("tools.skip_one"),
          explain: t("tools.skip_one_help", { name: r.broker }),
          preset: { ref: r.ref, undo: false },
        },
  );
  return list.map((c) => ({ ...c, about }));
}

export function checkFormCommand(r: RequestItem): Command {
  return {
    name: "checkform",
    label: t("tools.check_form"),
    about: `${r.broker} · ${r.ref}`,
    explain: t("tools.check_form_help"),
    preset: { ref: r.ref },
    fields: r.form_help?.alternate
      ? [
          {
            key: "url",
            label: t("tools.other_page"),
            optional: true,
            maxLength: 2000,
            hint: t("tools.other_page_help"),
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
      <summary>{t("tools.title")}</summary>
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
  let confirmText = t("app.confirm");
  if (busy) confirmText = t("app.working");
  else if (warning) confirmText = t("tools.accept_warning");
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
          {t("app.try_again")}
        </button>
      </>
    ) : (
      <p role="status">{t("app.loading_generic")}</p>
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
              {t("app.cancel")}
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
