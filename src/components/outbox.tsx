import type { OutboxItem } from "../lib/types";
import { CopyButton, External } from "./shared";
import { sendCommand, type Command } from "./tools";

// Matches upstream pages.MAILTO_LIMIT: some mail apps cut longer links short.
const MAILTO_LIMIT = 1900;

export function mailLink(item: OutboxItem) {
  const start = `mailto:${encodeURIComponent(item.to)}?subject=${encodeURIComponent(item.subject)}`;
  const full = `${start}&body=${encodeURIComponent(item.body)}`;
  return full.length <= MAILTO_LIMIT
    ? { href: full, paste: false }
    : { href: start, paste: true };
}

export function gmailLink(item: OutboxItem) {
  return (
    "https://mail.google.com/mail/?view=cm&fs=1" +
    `&to=${encodeURIComponent(item.to)}` +
    `&su=${encodeURIComponent(item.subject)}` +
    `&body=${encodeURIComponent(item.body)}`
  );
}

function leaveOut(item: OutboxItem): Command {
  const isFirst = item.label === "request";
  return {
    name: "outbox_leave",
    label: "Leave out",
    about: `${item.broker} · ${item.ref}`,
    explain: isFirst
      ? `Discards this letter and stops writing to ${item.broker}.`
      : "Sets this email aside without sending it.",
    preset: { id: item.id },
  };
}

function markSent(item: OutboxItem): Command {
  return {
    name: "outbox_sent",
    label: "Mark sent",
    about: `${item.broker} · ${item.ref}`,
    explain:
      "Only confirm if you sent this email yourself. This records it as sent and starts tracking the broker's response.",
    preset: { ids: [item.id] },
  };
}

export function Outbox({
  items,
  total,
  mailbox,
  manual,
  run,
}: Readonly<{
  items: OutboxItem[];
  total: number;
  mailbox: string;
  manual: boolean;
  run: (command: Command) => void;
}>) {
  const count = `${String(items.length)} email${items.length === 1 ? "" : "s"}`;
  const bulk = items.length < total ? "Mark shown sent" : "Mark all sent";
  return (
    <>
      <div className="outbox-head">
        <p className="muted">
          {manual
            ? "Review each email before it goes out. If you send one from your own mail app, mark it sent afterward."
            : "SimpleLogin is on. Review these emails, then use Send queued mail so they go through your alias."}
        </p>
        <div className="buttons">
          <button
            type="button"
            className="primary"
            onClick={() => {
              run(sendCommand);
            }}
          >
            Send queued mail
          </button>
          {manual && (
            <button
              type="button"
              onClick={() => {
                run({
                  name: "outbox_sent",
                  label: bulk,
                  about: count,
                  explain:
                    items.length === 1
                      ? "Only confirm if you sent this email yourself. This records it as sent."
                      : `Only confirm if you sent all ${count} shown here yourself. This records them as sent.`,
                  preset: { ids: items.map((item) => item.id) },
                });
              }}
            >
              {bulk}
            </button>
          )}
        </div>
      </div>
      {items.map((item) => {
        const link = mailLink(item);
        const isAlias = item.sender !== mailbox;
        let badge = <span className="badge badge-draft">{item.kind}</span>;
        if (item.refused)
          badge = (
            <span className="badge badge-bounced">Refused by server</span>
          );
        else if (item.held)
          badge = <span className="badge badge-draft">Check address</span>;
        return (
          <article
            className={
              "request " + (item.refused ? "status-bounced" : "status-draft")
            }
            key={item.id}
          >
            <div className="request-main">
              <div className="request-heading">
                <div className="broker">
                  <h2>{item.broker}</h2>
                  <div className="meta">
                    <span>{item.ref}</span>
                    {(item.held || item.refused) && <span>{item.kind}</span>}
                  </div>
                </div>
                {badge}
              </div>
              <dl className="outbox-meta">
                {isAlias && (
                  <div>
                    <dt>From</dt>
                    <dd>{item.sender}</dd>
                  </div>
                )}
                <div>
                  <dt>To</dt>
                  <dd>{item.to}</dd>
                </div>
                <div>
                  <dt>Subject</dt>
                  <dd>{item.subject}</dd>
                </div>
              </dl>
              {item.held && (
                <p className="muted">
                  An assistant added this broker, so its address hasn't been
                  checked. Automatic sending skips it.
                </p>
              )}
              {item.refused && (
                <p className="muted">
                  Your mail server refused this email. It is still waiting.
                </p>
              )}
              {manual && isAlias && (
                <p className="muted">
                  Compose links can't choose the sender. Pick this From address
                  in your mail app.
                </p>
              )}
              {manual && link.paste && (
                <p className="muted">
                  This email is too long for a mail app link. Copy the letter
                  and paste it in.
                </p>
              )}
              <div className="buttons">
                {manual && (
                  <>
                    <a className="button" href={link.href}>
                      Open in mail app
                    </a>
                    <External className="button" href={gmailLink(item)}>
                      Open in Gmail ↗
                    </External>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => {
                    run(markSent(item));
                  }}
                >
                  Mark sent
                </button>
                <button
                  type="button"
                  className="quiet"
                  onClick={() => {
                    run(leaveOut(item));
                  }}
                >
                  Leave out
                </button>
              </div>
              <details className="prepared">
                <summary>Read or copy this email</summary>
                <pre>{item.body}</pre>
                <div className="buttons">
                  {isAlias && (
                    <CopyButton text={item.sender} label="Copy from" />
                  )}
                  <CopyButton text={item.to} label="Copy address" />
                  <CopyButton text={item.subject} label="Copy subject" />
                  <CopyButton text={item.body} label="Copy letter" />
                </div>
              </details>
            </div>
          </article>
        );
      })}
    </>
  );
}
