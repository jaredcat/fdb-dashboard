import { Link } from "@tanstack/react-router";
import React, { useEffect } from "react";

import { formatDate, t, useLocale } from "../lib/i18n";
import {
  legalPaths,
  offeredPages,
  upstreamPolicy,
  useLegal,
} from "../lib/legal";
import type { LegalPage } from "../lib/legal";
import type { LegalInfo } from "../lib/types";
import { LanguageSelect } from "./language-select";
import { External } from "./shared";
import { ThemeToggle } from "./theme-toggle";

// Change this date whenever the text of either page changes.
const updated = "2026-12-30";
const googlePolicy =
  "https://developers.google.com/terms/api-services-user-data-policy";
const googlePermissions = "https://myaccount.google.com/connections";

const titles = { privacy: "legal.privacy", terms: "legal.terms" };

interface Section {
  title: string;
  before?: string[];
  items?: string[];
  after?: string[];
}

const privacy: Section[] = [
  {
    title: "legal.p.data_title",
    items: [
      "legal.p.data_account",
      "legal.p.data_profile",
      "legal.p.data_requests",
      "legal.p.data_settings",
    ],
    after: ["legal.p.data_use"],
  },
  {
    title: "legal.p.mail_title",
    before: ["legal.p.mail_intro", "legal.p.mail_google"],
    items: [
      "legal.p.mail_check",
      "legal.p.mail_send",
      "legal.p.mail_read",
      "legal.p.mail_store",
      "legal.p.mail_body",
    ],
    after: ["legal.p.mail_shared"],
  },
  {
    title: "legal.p.access_title",
    items: [
      "legal.p.access_people",
      "legal.p.access_admins",
      "legal.p.access_operator",
    ],
  },
  {
    title: "legal.p.share_title",
    items: [
      "legal.p.share_brokers",
      "legal.p.share_digest",
      "legal.p.share_alerts",
      "legal.p.share_web",
      "legal.p.share_simplelogin",
      "legal.p.share_host",
    ],
  },
  {
    title: "legal.p.google_title",
    before: ["legal.p.google_limited", "legal.p.google_use"],
  },
  { title: "legal.p.security_title", before: ["legal.p.security"] },
  { title: "legal.p.cookies_title", before: ["legal.p.cookies"] },
  {
    title: "legal.p.retention_title",
    before: [
      "legal.p.retention_disconnect",
      "legal.p.retention_google",
      "legal.p.retention_data",
    ],
  },
];

const terms: Section[] = [
  { title: "legal.t.service_title", before: ["legal.t.service"] },
  {
    title: "legal.t.you_title",
    items: ["legal.t.you_own", "legal.t.you_letters", "legal.t.you_mailbox"],
    after: ["legal.t.you_policy"],
  },
  {
    title: "legal.t.risks_title",
    items: [
      "legal.t.risks_exposure",
      "legal.t.risks_outcome",
      "legal.t.risks_errors",
      "legal.t.risks_advice",
    ],
  },
  { title: "legal.t.use_title", before: ["legal.t.use"] },
  { title: "legal.t.privacy_title", before: ["legal.t.privacy"] },
  { title: "legal.t.end_title", before: ["legal.t.end"] },
  { title: "legal.t.warranty_title", before: ["legal.t.warranty"] },
];

/**
A translated sentence with an element in place of its {link}.
*/
export function WithLink({
  text,
  children,
}: Readonly<{ text: string; children: React.ReactNode }>) {
  const at = text.indexOf("{link}");
  if (at === -1) return <>{text}</>;
  const before = text.slice(0, at);
  const after = text.slice(at + "{link}".length);
  return (
    <>
      {before}
      {children}
      {after}
    </>
  );
}

export function LegalLink({
  page,
  newTab = false,
  label,
}: Readonly<{ page: LegalPage; newTab?: boolean; label?: string }>) {
  const text = label ?? t(titles[page]);
  if (newTab)
    return (
      <a href={legalPaths[page]} target="_blank" rel="noopener noreferrer">
        {text}
      </a>
    );
  return (
    <Link to={legalPaths[page]} search={{}}>
      {text}
    </Link>
  );
}

export function LegalLinks({
  newTab = false,
  className = "legal-links",
}: Readonly<{ newTab?: boolean; className?: string }>) {
  const pages = offeredPages(useLegal());
  if (pages.length === 0) return null;
  return (
    <nav className={className} aria-label={t("legal.nav")}>
      {pages.map((page) => (
        <LegalLink key={page} page={page} newTab={newTab} />
      ))}
    </nav>
  );
}

const external: Record<string, [string, string]> = {
  "legal.p.google_limited": [googlePolicy, "legal.p.google_policy"],
  "legal.p.retention_google": [googlePermissions, "legal.p.google_permissions"],
  "legal.t.you_policy": [upstreamPolicy, "legal.t.upstream_policy"],
};

function InlineLink({
  name,
  info,
}: Readonly<{ name: string; info: LegalInfo }>) {
  if (name === "legal.t.privacy")
    return info.taken.includes("privacy") ? (
      <span>{t("legal.privacy_inline")}</span>
    ) : (
      <LegalLink page="privacy" label={t("legal.privacy_inline")} />
    );
  if (!Object.hasOwn(external, name)) return null;
  const [href, label] = external[name];
  return <External href={href}>{t(label)}</External>;
}

function Paragraphs({
  keys = [],
  info,
}: Readonly<{ keys?: string[]; info: LegalInfo }>) {
  return keys.map((key) => (
    <p key={key}>
      <WithLink text={t(key)}>
        <InlineLink name={key} info={info} />
      </WithLink>
    </p>
  ));
}

function contactKey(page: LegalPage, info: LegalInfo) {
  const isNamed = !!info.operator_name;
  if (page === "terms") {
    if (info.contact_email)
      return isNamed
        ? "legal.terms_contact_email_named"
        : "legal.terms_contact_email";
    return isNamed
      ? "legal.terms_contact_none_named"
      : "legal.terms_contact_none";
  }
  if (info.contact_email)
    return isNamed ? "legal.contact_email_named" : "legal.contact_email";
  return isNamed ? "legal.contact_none_named" : "legal.contact_none";
}

function introKey(page: LegalPage, name: string) {
  if (page === "privacy") return "legal.p.intro";
  return name ? "legal.t.intro_named" : "legal.t.intro";
}

function LegalDocument({
  page,
  info,
}: Readonly<{ page: LegalPage; info: LegalInfo }>) {
  useLocale();
  const title = t(titles[page]);
  const name = info.operator_name;
  const email = info.contact_email;
  const isPrivacy = page === "privacy";

  useEffect(() => {
    const previous = document.title;
    document.title = `${title} · ${t("app.title")}`;
    return () => {
      document.title = previous;
    };
  }, [title]);

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <Link className="brand" to="/" search={{}}>
            {t("app.title")}
          </Link>
          <div className="account">
            <LanguageSelect />
            <ThemeToggle />
          </div>
        </div>
      </header>
      <main className="container legal">
        <h1>{title}</h1>
        <p className="muted">
          {t("legal.updated", {
            date: formatDate(new Date(updated + "T12:00:00"), {
              year: "numeric",
              month: "long",
              day: "numeric",
            }),
          })}
        </p>
        <article className="panel legal-body">
          <p>{t(introKey(page, name), { name })}</p>
          {isPrivacy && (
            <section>
              <h2>{t("legal.p.who_title")}</h2>
              <p>{t(name ? "legal.p.who_named" : "legal.p.who", { name })}</p>
              <p>{t("legal.p.who_authors")}</p>
            </section>
          )}
          {(isPrivacy ? privacy : terms).map((section) => (
            <section key={section.title}>
              <h2>{t(section.title)}</h2>
              <Paragraphs keys={section.before} info={info} />
              {section.items && (
                <ul>
                  {section.items.map((key) => (
                    <li key={key}>{t(key)}</li>
                  ))}
                </ul>
              )}
              <Paragraphs keys={section.after} info={info} />
            </section>
          ))}
          <section>
            <h2>{t("legal.contact_title")}</h2>
            <p>
              <WithLink text={t(contactKey(page, info), { name })}>
                <a href={`mailto:${email}`}>{email}</a>
              </WithLink>
            </p>
          </section>
        </article>
      </main>
      <footer className="footer">
        <div className="footer-inner">
          <LegalLinks />
        </div>
      </footer>
    </>
  );
}

/**
A public page, unless a person's dashboard already uses its address.
*/
export function LegalRoute({
  page,
  taken,
}: Readonly<{ page: LegalPage; taken: React.ReactNode }>) {
  const info = useLegal();
  if (!info)
    return (
      <main className="center">
        <p role="status">{t("app.loading_generic")}</p>
      </main>
    );
  if (info.taken.includes(page)) return <>{taken}</>;
  return <LegalDocument page={page} info={info} />;
}
