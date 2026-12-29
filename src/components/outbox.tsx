import { t } from "../lib/i18n";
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
    label: t("outbox.leave_out"),
    about: `${item.broker} · ${item.ref}`,
    explain: isFirst
      ? t("outbox.leave_first", { name: item.broker })
      : t("outbox.leave_follow"),
    preset: { id: item.id },
  };
}

function markSent(item: OutboxItem): Command {
  return {
    name: "outbox_sent",
    label: t("outbox.mark_sent"),
    about: `${item.broker} · ${item.ref}`,
    explain: t("outbox.mark_help"),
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
  const count = t("outbox.emails", { count: items.length });
  const bulk = t(
    items.length < total ? "outbox.mark_shown" : "outbox.mark_all",
  );
  const command = sendCommand();
  return (
    <>
      <div className="outbox-head">
        <p className="muted">
          {t(manual ? "outbox.manual" : "outbox.simplelogin")}
        </p>
        <div className="buttons">
          <button
            type="button"
            className="primary"
            onClick={() => {
              run(command);
            }}
          >
            {t("tools.send")}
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
                      ? t("outbox.confirm_one")
                      : t("outbox.confirm_many", { count: items.length }),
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
            <span className="badge badge-bounced">{t("outbox.refused")}</span>
          );
        else if (item.held)
          badge = (
            <span className="badge badge-draft">
              {t("outbox.check_address")}
            </span>
          );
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
                    <dt>{t("board.from")}</dt>
                    <dd>{item.sender}</dd>
                  </div>
                )}
                <div>
                  <dt>{t("board.to")}</dt>
                  <dd>{item.to}</dd>
                </div>
                <div>
                  <dt>{t("board.subject")}</dt>
                  <dd>{item.subject}</dd>
                </div>
              </dl>
              {item.held && <p className="muted">{t("outbox.held")}</p>}
              {item.refused && (
                <p className="muted">{t("outbox.refused_help")}</p>
              )}
              {manual && isAlias && (
                <p className="muted">{t("outbox.alias_help")}</p>
              )}
              {manual && link.paste && (
                <p className="muted">{t("outbox.too_long")}</p>
              )}
              <div className="buttons">
                {manual && (
                  <>
                    <a className="button" href={link.href}>
                      {t("outbox.mail_app")}
                    </a>
                    <External className="button" href={gmailLink(item)}>
                      {t("outbox.gmail")}
                    </External>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => {
                    run(markSent(item));
                  }}
                >
                  {t("outbox.mark_sent")}
                </button>
                <button
                  type="button"
                  className="quiet"
                  onClick={() => {
                    run(leaveOut(item));
                  }}
                >
                  {t("outbox.leave_out")}
                </button>
              </div>
              <details className="prepared">
                <summary>{t("outbox.read_copy")}</summary>
                <pre>{item.body}</pre>
                <div className="buttons">
                  {isAlias && (
                    <CopyButton
                      text={item.sender}
                      label={t("outbox.copy_from")}
                    />
                  )}
                  <CopyButton text={item.to} label={t("outbox.copy_address")} />
                  <CopyButton
                    text={item.subject}
                    label={t("outbox.copy_subject")}
                  />
                  <CopyButton
                    text={item.body}
                    label={t("outbox.copy_letter")}
                  />
                </div>
              </details>
            </div>
          </article>
        );
      })}
    </>
  );
}
