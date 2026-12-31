import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import React, { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError } from "../lib/api";
import { formatDate, locale, setLocale, t, useLocale } from "../lib/i18n";
import { authErrorText } from "../lib/search";
import { isSetupOpen, rememberSetup } from "../lib/setup";
import type {
  Action,
  Dashboard,
  Email,
  Person,
  ProfileSaved,
  RequestItem,
  Session,
  Tab,
  View,
} from "../lib/types";
import { tabs, views } from "../lib/types";
import { Admin } from "./admin";
import { Brokers } from "./brokers";
import { CheckFormButton, FormHelp } from "./form-help";
import { Bootstrap } from "./join";
import { LanguageSelect } from "./language-select";
import { LegalLinks } from "./legal";
import { MailboxSettings, MailResultNotice } from "./mailbox";
import { Modal } from "./modal";
import { Outbox } from "./outbox";
import { NotifySettings } from "./notify";
import { ScheduleSettings } from "./schedule";
import { ProfileForm, ProfileNotice } from "./settings";
import { CopyButton, External, keyed, LinkedText, safe } from "./shared";
import { ThemeToggle } from "./theme-toggle";
import { CommandDialog, requestCommands, Tools, type Command } from "./tools";
import { Wizard } from "./wizard";

function LocalDate({
  value,
  hasTime = false,
  calendar,
}: Readonly<{
  value?: number | null;
  hasTime?: boolean;
  calendar?: string;
}>) {
  const parsed = new Date(
    calendar === undefined ? (value ?? 0) * 1000 : calendar + "T12:00:00",
  );
  let text: string;
  if (calendar === undefined && !value) {
    text = "—";
  } else if (calendar !== undefined && Number.isNaN(parsed.getTime())) {
    text = calendar;
  } else {
    text = formatDate(parsed, {
      year: "numeric",
      month: "short",
      day: "numeric",
      ...(hasTime && { hour: "numeric", minute: "2-digit" }),
    });
  }
  return <>{text}</>;
}

function domain(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

export function App({
  slug,
  initialTab = "action",
  view = "requests",
  isAdminPage = false,
}: Readonly<{
  slug: string;
  initialTab?: Tab;
  view?: View;
  isAdminPage?: boolean;
}>) {
  const navigate = useNavigate();
  const { mail } = useSearch({ strict: false });
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setSession(await api<Session>("/api/session"));
      setError("");
    } catch (error_) {
      setError((error_ as Error).message);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const onlyPerson =
    !slug && session?.user && session.people.length === 1
      ? session.people[0].slug
      : "";
  useEffect(() => {
    if (onlyPerson) {
      void navigate({
        to: "/$person",
        params: { person: onlyPerson },
        search: mail ? { view: "settings", mail } : {},
        replace: true,
      });
    }
  }, [navigate, onlyPerson, mail]);

  const isEmptyAdmin =
    !slug && !!session?.user && session.admin && session.people.length === 0;
  useEffect(() => {
    if (isEmptyAdmin) void navigate({ to: "/admin", replace: true });
  }, [navigate, isEmptyAdmin]);

  if (!session)
    return (
      <main className="center">
        {error ? (
          <div className="panel">
            <h1>{t("app.title")}</h1>
            <p className="error">{error}</p>
            <button
              type="button"
              onClick={() => {
                void load();
              }}
            >
              {t("app.try_again")}
            </button>
          </div>
        ) : (
          <p role="status">{t("app.loading")}</p>
        )}
      </main>
    );

  if (!session.user) return <SignIn session={session} done={load} />;

  const person = session.people.find((p) => p.slug === slug);

  async function logout() {
    try {
      const result = await api<{ redirect?: string }>("/api/logout", {});
      const target = result.redirect ? safe(result.redirect) : "";
      if (target) {
        globalThis.location.assign(target);
        return;
      }
      await load();
    } catch (error_) {
      setError((error_ as Error).message);
    }
  }

  let content = <Unavailable slug={slug} people={session.people} />;
  if (isAdminPage && session.admin)
    content = <Admin user={session.user} changed={load} demo={session.demo} />;
  else if (person)
    content = (
      <Board
        key={person.slug}
        person={person}
        expired={load}
        initialTab={initialTab}
        view={view}
        demo={session.demo}
      />
    );

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <Link className="brand" to="/" search={{}}>
            {t("app.title")}
          </Link>
          <div className="account">
            {session.people.length > 1 && (
              <label className="person-select">
                <span>{t("app.person")}</span>
                <select
                  value={person?.slug ?? ""}
                  onChange={(event) => {
                    if (event.target.value) {
                      void navigate({
                        to: "/$person",
                        params: { person: event.target.value },
                        search: {},
                      });
                    }
                  }}
                >
                  {!person && (
                    <option value="">{t("app.choose_person")}</option>
                  )}
                  {session.people.map((p) => (
                    <option key={p.slug} value={p.slug}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {session.admin && (
              <Link className="button quiet" to="/admin" search={{}}>
                {t("app.admin")}
              </Link>
            )}
            <LanguageSelect
              person={person?.slug}
              saved={person ? undefined : load}
            />
            <ThemeToggle />
            <span className="username">{session.user}</span>
            {session.mode !== "proxy" && (
              <button
                type="button"
                className="quiet"
                onClick={() => {
                  void logout();
                }}
              >
                {t("app.sign_out")}
              </button>
            )}
          </div>
        </div>
      </header>
      {session.demo && <div className="demo">{t("app.demo")}</div>}
      {error && (
        <div className="container error" role="alert">
          {error}
        </div>
      )}
      {content}
      {session.versions && (
        <footer className="footer">
          <div className="footer-inner">
            <LegalLinks />
            <span>
              <External href="https://github.com/jaredcat/fdb-dashboard">
                fdb-dashboard
              </External>{" "}
              {session.versions.dashboard}
            </span>
            <span aria-hidden="true">·</span>
            <span>
              <External href="https://github.com/gary23w/f-ck_data_brokers">
                f-ck_data_brokers
              </External>{" "}
              {session.versions.fdb}
            </span>
          </div>
        </footer>
      )}
    </>
  );
}

function Unavailable({
  slug,
  people,
}: Readonly<{ slug: string; people: Person[] }>) {
  return (
    <main className="container">
      <MailResultNotice />
      <h1>{t(slug ? "app.unavailable_title" : "app.choose_person")}</h1>
      {slug && <p className="muted">{t("app.unavailable")}</p>}
      {people.length > 0 ? (
        <ul className="people-list">
          {people.map((p) => (
            <li key={p.slug}>
              <Link to="/$person" params={{ person: p.slug }} search={{}}>
                {p.name}
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p>{t("app.no_dashboards")}</p>
      )}
    </main>
  );
}

function SignIn({
  session,
  done,
}: Readonly<{ session: Session; done: () => Promise<void> }>) {
  if (session.mode === "proxy")
    return (
      <main className="center with-links">
        <div className="corner">
          <LanguageSelect />
          <ThemeToggle />
        </div>
        <div className="panel login">
          <h1>{t("auth.required")}</h1>
          <p className="muted">{t("auth.intro")}</p>
          <p>{t("auth.proxy")}</p>
        </div>
        <LegalLinks />
      </main>
    );
  if (session.mode === "oidc")
    return <ProviderLogin name={session.provider ?? t("app.sso")} />;
  if (session.bootstrap) return <Bootstrap done={done} />;
  return <Login done={done} />;
}

function ProviderLogin({ name }: Readonly<{ name: string }>) {
  const { auth_error: error, tab, view } = useSearch({ strict: false });
  const kept = new URLSearchParams({
    ...(view && { view }),
    ...(tab && { tab }),
  }).toString();
  const next = globalThis.location.pathname + (kept ? `?${kept}` : "");
  return (
    <main className="center with-links">
      <div className="corner">
        <LanguageSelect />
        <ThemeToggle />
      </div>
      <div className="panel login">
        <h1>{t("app.title")}</h1>
        <p className="muted">{t("auth.intro")}</p>
        {error && (
          <p className="error" role="alert">
            {authErrorText(error)}
          </p>
        )}
        <a
          className="button primary"
          href={`/api/oidc/login?next=${encodeURIComponent(next)}`}
        >
          {t("auth.with_provider", { name })}
        </a>
      </div>
      <LegalLinks />
    </main>
  );
}

function Login({ done }: Readonly<{ done: () => Promise<void> }>) {
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: React.SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/login", { username, password });
      await done();
    } catch (error_) {
      setError((error_ as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="center with-links">
      <div className="corner">
        <LanguageSelect />
        <ThemeToggle />
      </div>
      <form
        className="panel login"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <h1>{t("app.title")}</h1>
        <p className="muted">{t("auth.intro")}</p>
        <label>
          <span>{t("auth.username")}</span>
          <input
            autoComplete="username"
            value={username}
            onChange={(event) => {
              setUsername(event.target.value);
            }}
            required
          />
        </label>
        <label>
          <span>{t("auth.password")}</span>
          <input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => {
              setPassword(event.target.value);
            }}
            required
          />
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="primary" disabled={busy}>
          {t(busy ? "auth.signing_in" : "auth.sign_in")}
        </button>
      </form>
      <LegalLinks />
    </main>
  );
}

function EmailContent({
  email,
}: Readonly<{ email: { data?: Email; error?: string } }>) {
  if (email.error)
    return (
      <p className="error" role="alert">
        {email.error}
      </p>
    );
  if (!email.data) return <p role="status">{t("board.loading_email")}</p>;
  return (
    <>
      <dl className="email-details">
        {email.data.details.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <div className="email-body">
        <LinkedText text={email.data.email_text} />
      </div>
      {email.data.extra_links.length > 0 && (
        <>
          <h3>{t("board.other_links")}</h3>
          <ul className="extra-links">
            {email.data.extra_links.map((url) => (
              <li key={url}>
                <External href={url}>{url}</External>
              </li>
            ))}
          </ul>
        </>
      )}
      {email.data.gmail_link && (
        <p>
          <External href={email.data.gmail_link}>
            {t("board.open_gmail")}
          </External>
        </p>
      )}
    </>
  );
}

interface BoardControls {
  setCommand: (command: Command) => void;
  data: Dashboard | null;
  requests: Map<string, RequestItem>;
  tab: Tab;
  busy: string;
  demo: boolean;
  expanded: Set<string>;
  isMatch: (reference: string, extra?: string) => boolean;
  perform: (action: Action, kind: string) => Promise<void>;
  openEmail: (key: string) => Promise<void>;
  reviewOutbox: () => void;
  toggle: (reference: string) => void;
  setConfirm: (
    value: {
      action: Action;
      kind: "submit" | "dismiss" | "handled";
    } | null,
  ) => void;
}

function renderActions(
  a: Action,
  {
    busy,
    demo,
    openEmail,
    perform,
    requests,
    reviewOutbox,
    setCommand,
    setConfirm,
  }: BoardControls,
) {
  const request = requests.get(a.ref);
  if (a.dismissed)
    return (
      <div className="buttons">
        {a.key.startsWith("mail-") && (
          <button
            type="button"
            onClick={() => {
              void openEmail(a.key);
            }}
          >
            {t("board.read_reply")}
          </button>
        )}
        <button
          type="button"
          disabled={!!busy}
          onClick={() => {
            void perform(a, "restore");
          }}
        >
          {t("board.restore")}
        </button>
      </div>
    );
  return (
    <div className="buttons">
      {(a.kind === "pending" || a.kind === "failed") && (
        <button type="button" className="primary" onClick={reviewOutbox}>
          {t("board.review_outbox")}
        </button>
      )}
      {a.form && (
        <External className="button primary" href={a.form}>
          {t("board.open_form")}
        </External>
      )}
      {a.can_submit && request?.form_help && (
        <CheckFormButton request={request} demo={demo} run={setCommand} />
      )}
      {a.key.startsWith("mail-") && (
        <button
          type="button"
          onClick={() => {
            void openEmail(a.key);
          }}
        >
          {t("board.read_reply")}
        </button>
      )}
      {a.can_submit && (
        <button
          type="button"
          disabled={!!busy}
          onClick={() => {
            setConfirm({ action: a, kind: "submit" });
          }}
        >
          {t("board.submitted_form")}
        </button>
      )}
      {a.key.startsWith("mail-") && (
        <button
          type="button"
          disabled={!!busy}
          onClick={() => {
            void perform(a, "handled");
          }}
        >
          {t("board.mark_handled")}
        </button>
      )}
      <button
        type="button"
        className="quiet"
        disabled={!!busy}
        onClick={() => {
          setConfirm({ action: a, kind: "dismiss" });
        }}
      >
        {t("board.dismiss")}
      </button>
    </div>
  );
}

function actionBlock(a: Action, controls: BoardControls) {
  const request = controls.requests.get(a.ref);
  const help = a.can_submit && !a.dismissed ? request?.form_help : null;
  return (
    <div
      className={"task" + (a.dismissed ? " task-dismissed" : "")}
      key={a.key}
    >
      <p>
        <LinkedText
          text={
            a.description ||
            (a.kind === "pending" ? t("board.pending_help") : a.title)
          }
        />
      </p>
      {request && help && <FormHelp request={request} help={help} />}
      {renderActions(a, controls)}
    </div>
  );
}

function details(r: RequestItem, controls: BoardControls) {
  const { openEmail } = controls;
  return (
    <div className="details" id={"details-" + r.ref}>
      <div className="detail-grid">
        <section>
          <h3>{t("board.request")}</h3>
          <dl>
            <div>
              <dt>{t("board.reference")}</dt>
              <dd>{r.ref}</dd>
            </div>
            <div>
              <dt>{t("board.broker_reference")}</dt>
              <dd>{r.their_ref || "—"}</dd>
            </div>
            {r.to && (
              <div>
                <dt>{t("board.to")}</dt>
                <dd>{r.to}</dd>
              </div>
            )}
            {r.subject && (
              <div>
                <dt>{t("board.subject")}</dt>
                <dd>{r.subject}</dd>
              </div>
            )}
            <div>
              <dt>{t("board.sent")}</dt>
              <dd>{<LocalDate value={r.sent_at} />}</dd>
            </div>
            <div>
              <dt>{t("board.due")}</dt>
              <dd>{<LocalDate value={r.due_at} />}</dd>
            </div>
            <div>
              <dt>{t("board.method")}</dt>
              <dd>
                {t(
                  r.via === "form" ? "board.form_method" : "board.email_method",
                )}
              </dd>
            </div>
          </dl>
          <div className="buttons">
            {r.form && (
              <External className="button" href={r.form}>
                {t("board.open_form")}
              </External>
            )}
            {r.website && (
              <External className="button" href={r.website}>
                {t("board.website")}
              </External>
            )}
          </div>
          {r.form_help &&
            !controls.data?.actions.some(
              (a) => a.ref === r.ref && a.can_submit,
            ) && (
              <div className="task">
                <FormHelp request={r} help={r.form_help} />
                <CheckFormButton
                  request={r}
                  demo={controls.demo}
                  run={controls.setCommand}
                />
              </div>
            )}
          {!r.form_help && r.form_note && (
            <p className="muted">{r.form_note}</p>
          )}
          {r.queued > 0 && (
            <div className="task">
              <p>
                {r.queued === 1
                  ? t("board.queued_one")
                  : t("board.queued_many", { count: r.queued })}
              </p>
              <button type="button" onClick={controls.reviewOutbox}>
                {t("board.review_outbox")}
              </button>
            </div>
          )}
          <div className="buttons request-actions">
            {requestCommands(r).map((item) => (
              <button
                key={item.name}
                type="button"
                onClick={() => {
                  controls.setCommand(item);
                }}
              >
                {item.label}
              </button>
            ))}
          </div>
          {r.body && (
            <details className="prepared">
              <summary>{t("board.prepared")}</summary>
              <pre>{r.body}</pre>
              <CopyButton text={r.body} label={t("board.copy_request")} />
            </details>
          )}
          {r.messages.length > 0 && (
            <>
              <h3>{t("board.replies")}</h3>
              <ul className="replies">
                {r.messages.map((m) => (
                  <li key={m.key}>
                    <button
                      type="button"
                      className="link"
                      onClick={() => {
                        void openEmail(m.key);
                      }}
                    >
                      {m.subject || t("board.no_subject")}
                    </button>
                    <span className="muted">
                      {m.sender} · {<LocalDate value={m.time} hasTime />}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
        <section>
          <h3>{t("board.history")}</h3>
          {r.history.length > 0 ? (
            <ol className="history">
              {keyed(r.history, (h) => [
                h.time,
                h.date,
                h.text,
                h.exact,
                h.message,
              ]).map(({ item: h, key }) => (
                <li key={key}>
                  <time>
                    {h.exact ? (
                      <LocalDate value={h.time} hasTime />
                    ) : (
                      <LocalDate calendar={h.date} />
                    )}
                  </time>
                  <span>
                    {h.message ? (
                      <button
                        type="button"
                        className="link"
                        onClick={() => {
                          if (h.message) void openEmail(h.message);
                        }}
                      >
                        {h.text}
                      </button>
                    ) : (
                      h.text
                    )}
                  </span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="muted">{t("board.no_history")}</p>
          )}
        </section>
      </div>
    </div>
  );
}

function requestRow(
  r: RequestItem,
  controls: BoardControls,
  content?: React.ReactNode,
) {
  const { expanded, toggle } = controls;
  const isOpen = expanded.has(r.ref);
  return (
    <article className={"request status-" + r.status} key={r.ref}>
      <div className="request-main">
        <div className="request-heading">
          <div className="broker">
            <h2>{r.broker}</h2>
            <div className="meta">
              {r.website && <span>{domain(r.website)}</span>}
              <span>{r.ref}</span>
              {r.their_ref && (
                <span>{t("board.broker_ref", { ref: r.their_ref })}</span>
              )}
            </div>
          </div>
          <span className={"badge badge-" + r.status}>{r.status_label}</span>
        </div>
        {content}
        <div className="request-footer">
          <span className="meta">
            <span>
              {r.sent_at ? (
                <>
                  {t("board.sent")} <LocalDate value={r.sent_at} />
                </>
              ) : (
                t("board.not_sent")
              )}
            </span>
            {!!r.due_at && !["done", "no_record"].includes(r.status) && (
              <span>
                {t("board.due")} {<LocalDate value={r.due_at} />}
              </span>
            )}
            {r.messages.length > 0 && (
              <span>{t("board.reply", { count: r.messages.length })}</span>
            )}
          </span>
          <button
            type="button"
            className="link"
            aria-expanded={isOpen}
            aria-controls={"details-" + r.ref}
            onClick={() => {
              toggle(r.ref);
            }}
          >
            {t(isOpen ? "board.hide_details" : "board.view_details")}
          </button>
        </div>
      </div>
      {isOpen && details(r, controls)}
    </article>
  );
}

function renderUnmatched(
  key: string,
  group: Action[],
  controls: BoardControls,
  data: Dashboard,
) {
  const m = data.messages.find((item) => item.key === group[0].key);
  return (
    <article className="request" key={key}>
      <div className="request-main">
        <div className="request-heading">
          <div className="broker">
            <h2>{m?.subject || group[0].title}</h2>
            {m && (
              <div className="meta">
                <span>{m.sender}</span>
                <span>{<LocalDate value={m.time} />}</span>
              </div>
            )}
          </div>
          <span className="badge">
            {t(m ? "board.unmatched" : "board.needs_attention")}
          </span>
        </div>
        {group.map((action) => actionBlock(action, controls))}
      </div>
    </article>
  );
}

function renderActionRows(controls: BoardControls, data: Dashboard) {
  const { tab, requests, isMatch } = controls;
  const list = (tab === "action" ? data.actions : data.dismissed).filter((a) =>
    isMatch(a.ref, a.title + " " + a.description),
  );
  const groups = new Map<string, Action[]>();
  for (const a of list) {
    const key = a.ref || a.key;
    groups.set(key, [...(groups.get(key) ?? []), a]);
  }
  const rows: React.ReactNode[] = [];
  for (const [key, group] of groups) {
    const r = requests.get(group[0].ref);
    rows.push(
      r
        ? requestRow(
            r,
            controls,
            <>{group.map((action) => actionBlock(action, controls))}</>,
          )
        : renderUnmatched(key, group, controls, data),
    );
  }
  if (tab === "dismissed") {
    for (const r of data.requests) {
      if (r.category === "dismissed" && !groups.has(r.ref) && isMatch(r.ref)) {
        rows.push(requestRow(r, controls));
      }
    }
  }
  return rows;
}

function renderRows(controls: BoardControls): React.ReactNode[] {
  const { data, tab, isMatch } = controls;
  if (!data || tab === "outbox") return [];
  if (tab === "action" || tab === "dismissed")
    return renderActionRows(controls, data);
  return data.requests
    .filter((r) => (tab === "all" || r.category === tab) && isMatch(r.ref))
    .map((r) =>
      requestRow(
        r,
        controls,
        r.category === "action" ? (
          <>
            {data.actions
              .filter((a) => a.ref === r.ref)
              .map((action) => actionBlock(action, controls))}
          </>
        ) : undefined,
      ),
    );
}

function emptyText(tab: Tab, search: string, status: string) {
  const retry = t("board.empty_retry");
  if (tab === "outbox")
    return search
      ? [t("board.empty_outbox_match"), retry]
      : [t("board.empty_outbox"), t("board.empty_outbox_help")];
  if (search || status) return [t("board.empty_match"), retry];
  if (tab === "action")
    return [t("board.empty_action"), t("board.empty_action_help")];
  return [t("board.empty_view"), t("board.empty_view_help")];
}

function Board({
  person,
  expired,
  initialTab,
  view,
  demo,
}: Readonly<{
  person: Person;
  expired: () => Promise<void>;
  initialTab: Tab;
  view: View;
  demo: boolean;
}>) {
  interface Confirm {
    action: Action;
    kind: "submit" | "dismiss" | "handled";
  }
  const navigate = useNavigate();
  const active = useLocale();
  const base = `/api/people/${encodeURIComponent(person.slug)}`;
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [tab, setTab] = useState<Tab>(initialTab);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState("");
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [email, setEmail] = useState<{ data?: Email; error?: string } | null>(
    null,
  );
  const [command, setCommand] = useState<Command | null>(null);
  const [revision, setRevision] = useState(0);
  const [profileSaved, setProfileSaved] = useState<ProfileSaved | null>(null);
  const [isSettingUp, setSettingUp] = useState(() => isSetupOpen(person.slug));
  const sequence = useRef(0);
  const emailSequence = useRef(0);

  const report = useCallback(
    (failure: unknown) => {
      if (failure instanceof ApiError && failure.status === 401) void expired();
      setError((failure as Error).message);
    },
    [expired],
  );

  const load = useCallback(async () => {
    const current = ++sequence.current;
    try {
      const result = await api<Dashboard>(base);
      if (current === sequence.current) {
        setData(result);
        setError("");
      }
    } catch (error_) {
      if (current === sequence.current) report(error_);
    }
  }, [base, report]);

  useEffect(() => {
    // Read current state whenever the browser opens a dashboard.
    void load();
    const refresh = () => {
      if (document.visibilityState === "visible") void load();
    };
    const timer = globalThis.setInterval(refresh, 15_000);
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      globalThis.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [load, active]);

  useEffect(() => {
    if (data?.language && data.language !== locale()) setLocale(data.language);
  }, [data?.language, active]);

  function changeTab(next: Tab) {
    setTab(next);
    void navigate({
      to: "/$person",
      params: { person: person.slug },
      search: { tab: next },
      replace: true,
    });
  }

  function changeView(next: View) {
    void navigate({
      to: "/$person",
      params: { person: person.slug },
      search: next === "requests" ? { tab } : { view: next, tab },
    });
  }

  function openRequest(reference: string) {
    setSearch(reference);
    setStatus("");
    setExpanded(new Set([reference]));
    changeTab("all");
  }

  const [lockRevision, setLockRevision] = useState(0);
  const changed = useCallback(async () => {
    await load();
    setRevision((n) => n + 1);
  }, [load]);

  async function saveProfile(result: ProfileSaved) {
    setNotice("");
    if (data && !data.configured) {
      rememberSetup(person.slug, true);
      setSettingUp(true);
    }
    setProfileSaved(result);
    await changed();
    window.scrollTo({ top: 0 });
  }

  function finishSetup() {
    rememberSetup(person.slug, false);
    setSettingUp(false);
    setProfileSaved(null);
    void navigate({
      to: "/$person",
      params: { person: person.slug },
      search: {},
      replace: true,
    });
    window.scrollTo({ top: 0 });
  }

  async function perform(action: Action, kind: string) {
    setBusy(action.key);
    setNotice("");
    try {
      const result = await api<{ message: string }>(base + "/action", {
        action: kind,
        key: action.key,
        fingerprint: action.fingerprint,
      });
      setConfirm(null);
      await load();
      setNotice(result.message);
    } catch (error_) {
      setConfirm(null);
      await load();
      report(error_);
    } finally {
      setBusy("");
    }
  }

  async function checkMail() {
    setBusy("refresh");
    setNotice("");
    try {
      const result = await api<{ message: string }>(base + "/refresh", {});
      await load();
      setNotice(result.message);
    } catch (error_) {
      await load();
      report(error_);
    } finally {
      setBusy("");
    }
  }

  async function openEmail(key: string) {
    const current = ++emailSequence.current;
    setEmail({});
    try {
      const result = await api<Email>(
        `${base}/email/${encodeURIComponent(key)}`,
      );
      if (current === emailSequence.current) setEmail({ data: result });
    } catch (error_) {
      if (error_ instanceof ApiError && error_.status === 401) void expired();
      if (current === emailSequence.current)
        setEmail({ error: (error_ as Error).message });
    }
  }

  function reviewOutbox() {
    setSearch("");
    setStatus("");
    changeTab("outbox");
  }

  function toggle(reference: string) {
    setExpanded((previous) => {
      const next = new Set(previous);
      if (next.has(reference)) next.delete(reference);
      else next.add(reference);
      return next;
    });
  }

  const requests = new Map((data?.requests ?? []).map((r) => [r.ref, r]));
  const query = search.trim().toLowerCase();

  function isMatch(reference: string, extra = "") {
    const r = requests.get(reference);
    const text = [
      extra,
      reference,
      r?.broker,
      r?.website,
      r?.status_label,
      r?.their_ref,
      r?.to,
      ...(r?.messages ?? []).map((m) => m.subject + " " + m.sender),
    ]
      .join(" ")
      .toLowerCase();
    return (
      (!query || text.includes(query)) && (!status || r?.status === status)
    );
  }

  const controls: BoardControls = {
    data,
    requests,
    tab,
    busy,
    demo,
    expanded,
    isMatch,
    perform,
    openEmail,
    reviewOutbox,
    toggle,
    setConfirm,
    setCommand,
  };
  const rows = renderRows(controls);
  const outbox = (data?.outbox ?? []).filter((item) =>
    [item.broker, item.ref, item.to, item.subject, item.kind]
      .join(" ")
      .toLowerCase()
      .includes(query),
  );

  useEffect(() => {
    setTab(initialTab);
  }, [initialTab]);

  function count(id: Tab) {
    if (!data) return 0;
    if (id === "action") return data.actions.length;
    if (id === "outbox") return data.outbox.length;
    if (id === "dismissed") {
      const references = new Set(data.dismissed.map((a) => a.ref || a.key));
      for (const r of data.requests) {
        if (r.category === "dismissed") references.add(r.ref);
      }
      return references.size;
    }
    return data.counts[id] ?? 0;
  }

  const statuses = [
    ...new Map((data?.requests ?? []).map((r) => [r.status, r.status_label])),
  ].toSorted((a, b) => a[1].localeCompare(b[1]));

  const [emptyTitle, emptyDescription] = emptyText(tab, search, status);
  let list: React.ReactNode = (
    <div className="panel empty">
      <h2>{emptyTitle}</h2>
      <p className="muted">{emptyDescription}</p>
    </div>
  );
  if (tab === "outbox" && data && outbox.length > 0)
    list = (
      <Outbox
        items={outbox}
        total={data.outbox.length}
        mailbox={data.mailbox ?? ""}
        manual={data.manual_mail}
        run={setCommand}
      />
    );
  else if (rows.length > 0) list = rows;

  let confirmLabel = t("board.dismiss_reminder");
  if (busy) confirmLabel = t("app.saving");
  else if (confirm?.kind === "submit") confirmLabel = t("board.confirm_submit");

  return (
    <main className="container">
      <div className="page-head">
        <div>
          <h1>{data?.name || person.name}</h1>
          <p className="muted">
            {t("board.subtitle")}
            {data?.mailbox ? ` · ${data.mailbox}` : ""}
          </p>
        </div>
        {data?.configured && !isSettingUp && (
          <div className="refresh">
            <button
              type="button"
              onClick={() => {
                void checkMail();
              }}
              disabled={!!busy}
            >
              {t(
                busy === "refresh" ? "board.checking_mail" : "board.check_mail",
              )}
            </button>
            <span className="muted">
              {t("board.last_checked")}{" "}
              {data.last_scan ? (
                <LocalDate value={data.last_scan} hasTime />
              ) : (
                t("board.never")
              )}
            </span>
          </div>
        )}
      </div>

      {error && (
        <div className="alert" role="alert">
          <span>{error}</span>
          <button
            type="button"
            onClick={() => {
              void load();
            }}
          >
            {t("app.reload")}
          </button>
        </div>
      )}
      {notice && (
        <div className="notice" role="status">
          <span>{notice}</span>
          <button
            type="button"
            className="quiet"
            onClick={() => {
              setNotice("");
            }}
          >
            {t("app.close")}
          </button>
        </div>
      )}
      {keyed(data?.issues ?? [], (issue) => [issue]).map(
        ({ item: issue, key }) => (
          <div className="alert" key={key} role="alert">
            {issue}
          </div>
        ),
      )}

      {!data && !error && <p role="status">{t("board.loading")}</p>}
      <MailResultNotice />
      {profileSaved && (
        <ProfileNotice
          result={profileSaved}
          close={() => {
            setProfileSaved(null);
          }}
        />
      )}
      {data && (!data.configured || isSettingUp) && (
        <Wizard
          base={base}
          isConfigured={data.configured}
          email={data.mailbox ?? ""}
          demo={demo}
          expired={expired}
          saved={saveProfile}
          changed={changed}
          finish={finishSetup}
        />
      )}
      {data?.configured && !isSettingUp && (
        <>
          <nav className="views" aria-label={t("nav.views")}>
            {views.map((v) => (
              <button
                key={v.id}
                type="button"
                className={view === v.id ? "selected" : ""}
                aria-current={view === v.id ? "page" : undefined}
                onClick={() => {
                  changeView(v.id);
                }}
              >
                {t(v.label)}
              </button>
            ))}
          </nav>
          {view === "settings" && (
            <>
              <ProfileForm
                base={base}
                expired={expired}
                saved={saveProfile}
                lockRevision={lockRevision}
              />
              <MailboxSettings
                base={base}
                email={data.mailbox ?? ""}
                demo={demo}
                expired={expired}
                changed={async () => {
                  setLockRevision((n) => n + 1);
                  await changed();
                }}
              />
              <ScheduleSettings base={base} expired={expired} />
              <NotifySettings base={base} expired={expired} />
            </>
          )}
          {view === "brokers" && (
            <Brokers
              base={base}
              revision={revision}
              demo={demo}
              run={setCommand}
              expired={expired}
              openRequest={openRequest}
            />
          )}
          {view === "requests" && (
            <>
              <Tools run={setCommand} teachKinds={data.teach_kinds ?? []} />
              <nav className="tabs" aria-label={t("nav.tabs")}>
                {tabs.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={tab === item.id ? "selected" : ""}
                    aria-current={tab === item.id ? "page" : undefined}
                    onClick={() => {
                      changeTab(item.id);
                    }}
                  >
                    {t(item.label)}
                    <span className="count">{count(item.id)}</span>
                  </button>
                ))}
              </nav>
              <div className="filters">
                <label className="search">
                  <span className="sr-only">{t("board.search")}</span>
                  <input
                    type="search"
                    placeholder={t(
                      tab === "outbox"
                        ? "board.search_outbox"
                        : "board.search_requests",
                    )}
                    value={search}
                    onChange={(event) => {
                      setSearch(event.target.value);
                    }}
                  />
                </label>
                {tab !== "outbox" && (
                  <label>
                    <span className="sr-only">{t("board.filter_status")}</span>
                    <select
                      value={status}
                      onChange={(event) => {
                        setStatus(event.target.value);
                      }}
                    >
                      <option value="">{t("board.all_statuses")}</option>
                      {statuses.map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {(search || status) && (
                  <button
                    type="button"
                    className="quiet"
                    onClick={() => {
                      setSearch("");
                      setStatus("");
                    }}
                  >
                    {t("board.clear_filters")}
                  </button>
                )}
              </div>
              <div className="list">{list}</div>
            </>
          )}
        </>
      )}

      {confirm && (
        <Modal
          title={t(
            confirm.kind === "submit"
              ? "board.submit_title"
              : "board.dismiss_title",
          )}
          close={() => {
            if (!busy) setConfirm(null);
          }}
        >
          <p>
            <strong>
              {requests.get(confirm.action.ref)?.broker || confirm.action.title}
            </strong>
          </p>
          {confirm.action.ref && <p className="muted">{confirm.action.ref}</p>}
          <p>
            {t(
              confirm.kind === "submit"
                ? "board.submit_help"
                : "board.dismiss_help",
            )}
          </p>
          <div className="buttons dialog-actions">
            <button
              type="button"
              disabled={!!busy}
              onClick={() => {
                setConfirm(null);
              }}
            >
              {t("app.cancel")}
            </button>
            <button
              type="button"
              className="primary"
              disabled={!!busy}
              onClick={() => {
                void perform(confirm.action, confirm.kind);
              }}
            >
              {confirmLabel}
            </button>
          </div>
        </Modal>
      )}

      {command && (
        <CommandDialog
          command={command}
          path={base + "/command"}
          done={changed}
          expired={expired}
          close={() => {
            setCommand(null);
          }}
          review={(next) => {
            setCommand(null);
            setSearch("");
            setStatus("");
            changeTab(next);
          }}
        />
      )}

      {email && (
        <Modal
          title={email.data?.title || t("board.original_email")}
          close={() => {
            emailSequence.current++;
            setEmail(null);
          }}
        >
          <EmailContent email={email} />
        </Modal>
      )}
    </main>
  );
}
