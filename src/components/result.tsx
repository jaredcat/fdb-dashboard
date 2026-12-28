import { useState } from "react";

import { CopyButton, External, keyed, LinkedText } from "./shared";

interface Item {
  title: string;
  text: string;
  link: string;
  label: string;
}

export interface Outcome {
  notes: string[];
  sections: { title: string; items: Item[] }[];
  answer: {
    to: string;
    subject: string;
    body: string;
    queued: boolean;
  } | null;
  outbox: boolean;
  forms: boolean;
}

export function ResultView({
  ok,
  message,
  outcome,
  reviewOutbox,
  reviewForms,
}: Readonly<{
  ok: boolean;
  message: string;
  outcome: Outcome;
  reviewOutbox: () => void;
  reviewForms: () => void;
}>) {
  const { answer } = outcome;
  return (
    <div className="result" role={ok ? "status" : "alert"}>
      <p className={ok ? "result-message" : "result-message error"}>
        <LinkedText text={message} />
      </p>
      {outcome.notes.map((note) => (
        <p className="muted" key={note}>
          <LinkedText text={note} />
        </p>
      ))}
      {answer && (
        <section className="result-section">
          <h3>Your answer</h3>
          <p className="muted">
            {answer.queued
              ? `Waiting in the Outbox for ${answer.to}. Nothing has been sent.`
              : "Reply to their email with this text."}
          </p>
          {answer.subject && <p>{answer.subject}</p>}
          <pre>{answer.body}</pre>
          <div className="buttons">
            <CopyButton text={answer.body} label="Copy answer" />
            {answer.subject && (
              <CopyButton text={answer.subject} label="Copy subject" />
            )}
          </div>
        </section>
      )}
      {outcome.sections.map((section) => (
        <section className="result-section" key={section.title}>
          {section.title && <h3>{section.title}</h3>}
          <ul className="result-list">
            {keyed(section.items, (item) => [
              item.title,
              item.text,
              item.link,
              item.label,
            ]).map(({ item, key }) => (
              <li key={key}>
                {item.title && <strong>{item.title}</strong>}
                {item.text && (
                  <span>
                    <LinkedText text={item.text} />
                  </span>
                )}
                {item.link && (
                  <External href={item.link}>{item.label} ↗</External>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
      {(outcome.outbox || outcome.forms) && (
        <div className="buttons dialog-actions">
          {outcome.forms && (
            <button type="button" onClick={reviewForms}>
              View forms
            </button>
          )}
          {outcome.outbox && (
            <button type="button" className="primary" onClick={reviewOutbox}>
              Review outbox
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function MatchPicker({
  message,
  matches,
  busy,
  error,
  back,
  choose,
}: Readonly<{
  message: string;
  matches: { ref: string; label: string }[];
  busy: boolean;
  error: string;
  back: () => void;
  choose: (reference: string) => void;
}>) {
  const [chosen, setChosen] = useState(matches[0]?.ref ?? "");
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        choose(chosen);
      }}
    >
      <p>{message}</p>
      <label className="field">
        <span>Request</span>
        <select
          value={chosen}
          onChange={(event) => {
            setChosen(event.target.value);
          }}
        >
          {matches.map((m) => (
            <option key={m.ref} value={m.ref}>
              {m.label}
            </option>
          ))}
        </select>
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="buttons dialog-actions">
        <button type="button" disabled={busy} onClick={back}>
          Back
        </button>
        <button type="submit" className="primary" disabled={busy}>
          {busy ? "Working…" : "Read reply"}
        </button>
      </div>
    </form>
  );
}
