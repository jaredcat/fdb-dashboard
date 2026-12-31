import React, { createElement, useState } from "react";

import { formatDate, t } from "../lib/i18n";
import type { Email, EmailNode } from "../lib/types";
import { External, keyed, LinkedText, safe } from "./shared";

const elements: Record<string, string> = {
  p: "p",
  h: "h4",
  pre: "pre",
  ul: "ul",
  ol: "ol",
  li: "li",
  tr: "tr",
  quote: "blockquote",
  strong: "strong",
  em: "em",
  u: "u",
  s: "s",
  code: "code",
};

type Element = Exclude<EmailNode, string>;

function EmailLink({ node }: Readonly<{ node: Element }>) {
  const href = safe(node.href ?? "");
  const label = <Nodes nodes={node.children} />;
  if (!href) return label;
  return (
    <>
      <a href={href} title={href} target="_blank" rel="noopener noreferrer">
        {label}
      </a>
      {node.host && <span className="email-host"> ({node.host})</span>}
    </>
  );
}

function Node({ node }: Readonly<{ node: Element }>) {
  const children = <Nodes nodes={node.children} />;
  switch (node.tag) {
    case "br": {
      return <br />;
    }
    case "hr": {
      return <hr />;
    }
    case "a": {
      return <EmailLink node={node} />;
    }
    case "td": {
      return <td colSpan={node.span}>{children}</td>;
    }
    case "th": {
      return <th colSpan={node.span}>{children}</th>;
    }
    case "table": {
      return (
        <div className="email-table">
          <table>
            <tbody>{children}</tbody>
          </table>
        </div>
      );
    }
    case "folded": {
      return (
        <details className="email-folded">
          <summary>{t("board.quoted_text")}</summary>
          <blockquote>{children}</blockquote>
        </details>
      );
    }
    default: {
      return createElement(elements[node.tag] ?? "span", null, children);
    }
  }
}

function Nodes({ nodes = [] }: Readonly<{ nodes?: EmailNode[] }>) {
  return keyed(nodes, (node) => [JSON.stringify(node)]).map(({ item, key }) => (
    <React.Fragment key={key}>
      {typeof item === "string" ? item : <Node node={item} />}
    </React.Fragment>
  ));
}

function detail(value: string, email: Email) {
  if (!email.sent_at || value !== email.date) return value;
  return formatDate(new Date(email.sent_at * 1000), {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function EmailBody({ email }: Readonly<{ email: Email }>) {
  const [isPlain, setPlain] = useState(false);
  const body = email.email_body ?? [];
  const isFormatted = body.length > 0 && !isPlain;
  const links = isFormatted
    ? (email.body_extra_links ?? [])
    : email.extra_links;
  return (
    <>
      <dl className="email-details">
        {email.details.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{detail(value, email)}</dd>
          </div>
        ))}
      </dl>
      {isFormatted ? (
        <div className="email-body email-rich" dir="auto">
          <Nodes nodes={body} />
        </div>
      ) : (
        <div className="email-body">
          <LinkedText text={email.email_text} />
        </div>
      )}
      {links.length > 0 && (
        <>
          <h3>{t("board.other_links")}</h3>
          <ul className="extra-links">
            {links.map((url) => (
              <li key={url}>
                <External href={url}>{url}</External>
              </li>
            ))}
          </ul>
        </>
      )}
      {(body.length > 0 || email.gmail_link) && (
        <div className="email-foot">
          {email.gmail_link && (
            <External href={email.gmail_link}>{t("board.open_gmail")}</External>
          )}
          {body.length > 0 && (
            <button
              type="button"
              className="quiet"
              onClick={() => {
                setPlain(!isPlain);
              }}
            >
              {t(isPlain ? "board.show_formatted" : "board.show_plain")}
            </button>
          )}
        </div>
      )}
    </>
  );
}

export function EmailContent({
  email,
}: Readonly<{ email: { data?: Email; error?: string } }>) {
  if (email.error)
    return (
      <p className="error" role="alert">
        {email.error}
      </p>
    );
  if (!email.data) return <p role="status">{t("board.loading_email")}</p>;
  return <EmailBody email={email.data} />;
}
