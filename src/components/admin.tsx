import React, { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
import { formatDay, t, useLocale } from "../lib/i18n";
import { forgetLegal, legalPaths, offeredPages, useLegal } from "../lib/legal";
import type {
  AdminPeople,
  AdminPerson,
  InstanceSettings,
  MailClient,
  MailClients,
  MailProvider,
} from "../lib/types";
import { InstanceForm } from "./instance-settings";
import { Modal } from "./modal";
import { ScheduleDialog, when } from "./schedule";
import { CopyButton, External } from "./shared";

interface InviteLink {
  url: string;
  expires: number;
}

function addressFor(name: string) {
  return name
    .normalize("NFKD")
    .toLowerCase()
    .replaceAll(/\p{M}/gu, "")
    .replaceAll(/[^a-z0-9]+/g, "-")
    .slice(0, 64)
    .replaceAll(/^-|-$/g, "");
}

function names(value: string) {
  return value
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean);
}

function day(seconds: number) {
  return formatDay(seconds, {
    month: "long",
    day: "numeric",
  });
}

function access(person: AdminPerson) {
  if (person.users.includes("*")) return t("admin.open_all");
  const parts = [
    person.users.length > 0 &&
      t("admin.users", { names: person.users.join(", ") }),
    person.groups.length > 0 &&
      t("admin.groups", { names: person.groups.join(", ") }),
  ].filter(Boolean);
  if (parts.length > 0) return parts.join(" · ");
  return person.invited_until
    ? t("admin.invite_until", { day: day(person.invited_until) })
    : t("admin.nobody_signin");
}

function CreatePerson({
  mode,
  user,
  create,
}: Readonly<{
  mode: string;
  user: string;
  create: (body: object, isInvited: boolean) => Promise<void>;
}>) {
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [isAddressEdited, setAddressEdited] = useState(false);
  const [isMine, setMine] = useState(false);
  const [users, setUsers] = useState("");
  const [groups, setGroups] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const isPassword = mode === "password";
  const slug = isAddressEdited ? address : addressFor(name);

  async function send(event: React.SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const own = isMine ? [user] : [];
    try {
      await create(
        {
          slug,
          name: name.trim(),
          users: isPassword ? own : names(users),
          groups: isPassword ? [] : names(groups),
        },
        isPassword && !isMine,
      );
      setName("");
      setAddress("");
      setAddressEdited(false);
      setMine(false);
      setUsers("");
      setGroups("");
    } catch (error_) {
      setError((error_ as Error).message);
    } finally {
      setBusy(false);
    }
  }

  let label = t(isPassword && !isMine ? "admin.add_invite" : "admin.add");
  if (busy) label = t("admin.adding");
  return (
    <form
      onSubmit={(event) => {
        void send(event);
      }}
    >
      <h3>{t("admin.add_person")}</h3>
      <fieldset disabled={busy}>
        <div className="profile-grid">
          <label className="field">
            <span>{t("tools.name")}</span>
            <input
              required
              name="person-name"
              autoComplete="off"
              maxLength={200}
              value={name}
              onChange={(event) => {
                setName(event.target.value);
              }}
            />
          </label>
          <label className="field">
            <span>{t("admin.page_address")}</span>
            <input
              required
              name="person-address"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={64}
              pattern="[a-z0-9][a-z0-9_\-]*"
              title={t("admin.slug_title")}
              value={slug}
              onChange={(event) => {
                setAddress(event.target.value);
                setAddressEdited(true);
              }}
            />
            <small className="muted">
              {globalThis.location.origin}/{slug || "name"}
            </small>
          </label>
        </div>
        {isPassword ? (
          <label className="policy choices">
            <input
              type="checkbox"
              checked={isMine}
              onChange={(event) => {
                setMine(event.target.checked);
              }}
            />
            <strong>{t("admin.own_dashboard")}</strong>
            <span className="muted">{t("admin.own_help")}</span>
          </label>
        ) : (
          <div className="profile-grid">
            <label className="field">
              <span>{t("admin.usernames")}</span>
              <input
                name="person-users"
                autoComplete="off"
                autoCapitalize="none"
                value={users}
                onChange={(event) => {
                  setUsers(event.target.value);
                }}
              />
              <small className="muted">{t("admin.usernames_help")}</small>
            </label>
            <label className="field">
              <span>{t("admin.groups_label")}</span>
              <input
                name="person-groups"
                autoComplete="off"
                autoCapitalize="none"
                value={groups}
                onChange={(event) => {
                  setGroups(event.target.value);
                }}
              />
              <small className="muted">{t("admin.groups_help")}</small>
            </label>
          </div>
        )}
      </fieldset>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="primary" disabled={busy}>
        {label}
      </button>
    </form>
  );
}

function EditAccess({
  mode,
  person,
  save,
  close,
}: Readonly<{
  mode: string;
  person: AdminPerson;
  save: (body: object) => Promise<void>;
  close: () => void;
}>) {
  const isPassword = mode === "password";
  const [users, setUsers] = useState(person.users.join(", "));
  const [groups, setGroups] = useState(person.groups.join(", "));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function send(event: React.SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await save({
        slug: person.slug,
        users: names(users),
        groups: isPassword ? [] : names(groups),
      });
      close();
    } catch (error_) {
      setError((error_ as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title={t("admin.who_can_open", { name: person.name })}
      close={() => {
        if (!busy) close();
      }}
    >
      <form
        onSubmit={(event) => {
          void send(event);
        }}
      >
        <fieldset disabled={busy}>
          {isPassword ? (
            <label className="field">
              <span>{t("admin.usernames")}</span>
              <input
                name="edit-users"
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                value={users}
                onChange={(event) => {
                  setUsers(event.target.value);
                }}
              />
              <small className="muted">{t("admin.local_users")}</small>
            </label>
          ) : (
            <div className="profile-grid">
              <label className="field">
                <span>{t("admin.usernames")}</span>
                <input
                  name="edit-users"
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={users}
                  onChange={(event) => {
                    setUsers(event.target.value);
                  }}
                />
                <small className="muted">{t("admin.usernames_help")}</small>
              </label>
              <label className="field">
                <span>{t("admin.groups_label")}</span>
                <input
                  name="edit-groups"
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={groups}
                  onChange={(event) => {
                    setGroups(event.target.value);
                  }}
                />
                <small className="muted">{t("admin.groups_help")}</small>
              </label>
            </div>
          )}
        </fieldset>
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
            {t(busy ? "app.saving" : "app.save")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

const pageLabels = { privacy: "admin.privacy_url", terms: "admin.terms_url" };

function BrandingStep({
  base,
  hasContact,
}: Readonly<{ base: string; hasContact: boolean }>) {
  const pages = offeredPages(useLegal());
  const addresses = [
    ["admin.homepage_url", base + "/"],
    ...pages.map((page) => [pageLabels[page], base + legalPaths[page]]),
  ];
  return (
    <li>
      {t("admin.google_branding")}
      {!hasContact && " " + t("admin.google_branding_contact")}
      {base &&
        addresses.map(([label, address]) => (
          <div className="copy-line" key={label}>
            <span className="muted">{t(label)}</span>
            <code>{address}</code>
            <CopyButton text={address} label={t("admin.copy")} />
          </div>
        ))}
    </li>
  );
}

function GoogleSteps({
  base,
  hasContact,
}: Readonly<{ base: string; hasContact: boolean }>) {
  return (
    <ol className="instructions">
      <li>
        {t("admin.google_in")}{" "}
        <External href="https://console.cloud.google.com/">
          {t("admin.google_cloud")}
        </External>
        {t("admin.google_1_rest")}
      </li>
      <li>
        {t("admin.google_2_start")} <code>gmail.send</code>{" "}
        {t("admin.google_2_and")} <code>gmail.readonly</code>{" "}
        {t("admin.google_2_end")}
      </li>
      <BrandingStep base={base} hasContact={hasContact} />
      <li>{t("admin.google_3")}</li>
      <li>{t("admin.google_4")}</li>
      <li>{t("admin.google_5")}</li>
    </ol>
  );
}

function MicrosoftSteps() {
  return (
    <ol className="instructions">
      <li>
        {t("admin.google_in")}{" "}
        <External href="https://entra.microsoft.com/">
          {t("admin.entra")}
        </External>
        {t("admin.ms_1_rest")}
      </li>
      <li>{t("admin.ms_2")}</li>
      <li>
        {t("admin.ms_3_start")} <code>User.Read</code>, <code>Mail.Send</code>,{" "}
        <code>Mail.Read</code> {t("admin.google_2_and")}{" "}
        <code>offline_access</code>.
      </li>
      <li>{t("admin.ms_4")}</li>
    </ol>
  );
}

function ClientForm({
  provider,
  client,
  base,
  hasContact,
  save,
}: Readonly<{
  provider: MailProvider;
  client: MailClient;
  base: string;
  hasContact: boolean;
  save: (body: object) => Promise<void>;
}>) {
  const isGmail = provider === "gmail";
  const title = t(`mailbox.${provider}`);
  const [clientId, setClientId] = useState(client.client_id);
  const [secret, setSecret] = useState("");
  const [tenant, setTenant] = useState(client.tenant);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [isRemoving, setRemoving] = useState(false);
  const isSaved = !!client.client_id;

  async function run(body: object) {
    setBusy(true);
    setError("");
    try {
      await save({ provider, ...body });
      setSecret("");
    } catch (error_) {
      setError((error_ as Error).message);
    } finally {
      setBusy(false);
      setRemoving(false);
    }
  }

  return (
    <section
      className="panel profile admin-section"
      aria-labelledby={`client-${provider}`}
    >
      <div className="mailbox-head">
        <h2 id={`client-${provider}`}>
          {t(isGmail ? "admin.gmail_title" : "admin.graph_title")}
        </h2>
        <span className={"badge" + (client.ready ? " badge-done" : "")}>
          {t(client.ready ? "admin.ready" : "admin.not_setup")}
        </span>
      </div>
      <p className="muted">
        {t(isGmail ? "admin.gmail_help" : "admin.graph_help")}
      </p>
      {client.redirect ? (
        <div className="copy-line">
          <span className="muted">{t("admin.redirect")}</span>
          <code>{client.redirect}</code>
          <CopyButton text={client.redirect} label={t("admin.copy")} />
        </div>
      ) : (
        <p className="alert">{t("admin.need_url")}</p>
      )}
      {client.managed ? (
        <p className="muted">{t("admin.client_env")}</p>
      ) : (
        <>
          <details className="prepared" open={!isSaved}>
            <summary>{t("admin.how_client")}</summary>
            {isGmail ? (
              <GoogleSteps base={base} hasContact={hasContact} />
            ) : (
              <MicrosoftSteps />
            )}
          </details>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void run({
                client_id: clientId.trim(),
                ...(isGmail
                  ? { client_secret: secret.trim() }
                  : { tenant: tenant.trim() }),
              });
            }}
          >
            <fieldset disabled={busy}>
              <label className="field">
                <span>{t("admin.client_id")}</span>
                <input
                  required
                  name={`${provider}-client-id`}
                  autoComplete="off"
                  spellCheck={false}
                  value={clientId}
                  onChange={(event) => {
                    setClientId(event.target.value);
                  }}
                />
                {isSaved && (
                  <small className="muted">{t("admin.reconnect_help")}</small>
                )}
              </label>
              {isGmail ? (
                <label className="field">
                  <span>{t("admin.client_secret_label")}</span>
                  <input
                    type="password"
                    name="gmail-client-secret"
                    autoComplete="new-password"
                    required={clientId.trim() !== client.client_id}
                    placeholder={isSaved ? t("admin.secret_placeholder") : ""}
                    value={secret}
                    onChange={(event) => {
                      setSecret(event.target.value);
                    }}
                  />
                </label>
              ) : (
                <label className="field">
                  <span>
                    {t("admin.tenant_label")}{" "}
                    <span className="muted">{t("admin.optional")}</span>
                  </span>
                  <input
                    name="graph-tenant"
                    autoComplete="off"
                    spellCheck={false}
                    placeholder="common"
                    value={tenant}
                    onChange={(event) => {
                      setTenant(event.target.value);
                    }}
                  />
                  <small className="muted">{t("admin.tenant_help")}</small>
                </label>
              )}
            </fieldset>
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
            <div className="buttons">
              <button type="submit" className="primary" disabled={busy}>
                {t(busy ? "app.saving" : "app.save")}
              </button>
              {isSaved && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setRemoving(true);
                  }}
                >
                  {t("admin.remove")}
                </button>
              )}
            </div>
          </form>
        </>
      )}
      {isRemoving && (
        <Modal
          title={t("admin.remove_title", { name: title })}
          close={() => {
            if (!busy) setRemoving(false);
          }}
        >
          <p>
            {t("admin.remove_help", { name: title })}
            {isGmail && t("admin.remove_gmail")}
          </p>
          <div className="buttons dialog-actions">
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setRemoving(false);
              }}
            >
              {t("app.cancel")}
            </button>
            <button
              type="button"
              className="primary"
              disabled={busy}
              onClick={() => {
                void run({ client_id: "" });
              }}
            >
              {t("admin.remove")}
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}

export function Admin({
  user,
  changed,
  demo = false,
}: Readonly<{
  user: string;
  changed: () => Promise<void>;
  demo?: boolean;
}>) {
  const [list, setList] = useState<AdminPeople | null>(null);
  const [clients, setClients] = useState<MailClients | null>(null);
  const [settings, setSettings] = useState<InstanceSettings | null>(null);
  const [links, setLinks] = useState<Record<string, InviteLink>>({});
  const [editing, setEditing] = useState<AdminPerson | null>(null);
  const [scheduling, setScheduling] = useState<AdminPerson | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const active = useLocale();

  const load = useCallback(async () => {
    try {
      const [people, saved, instance] = await Promise.all([
        api<AdminPeople>("/api/admin/people"),
        api<MailClients>("/api/admin/oauth-client"),
        api<InstanceSettings>("/api/admin/settings"),
      ]);
      setList(people);
      setClients(saved);
      setSettings(instance);
      setError("");
    } catch (error_) {
      if (error_ instanceof ApiError && error_.status === 401) void changed();
      setError((error_ as Error).message);
    }
  }, [changed]);
  useEffect(() => {
    void load();
  }, [load, active]);

  async function invite(slug: string) {
    setBusy(slug);
    setError("");
    try {
      const made = await api<InviteLink>("/api/admin/invite", { slug });
      const url = new URL(made.url, globalThis.location.origin).href;
      setLinks((previous) => ({ ...previous, [slug]: { ...made, url } }));
      setList(await api<AdminPeople>("/api/admin/people"));
    } catch (error_) {
      setError((error_ as Error).message);
    } finally {
      setBusy("");
    }
  }

  return (
    <main className="container">
      <div className="page-head">
        <div>
          <h1>{t("admin.title")}</h1>
          <p className="muted">{t("admin.intro")}</p>
          {demo && <p className="muted">{t("admin.demo")}</p>}
        </div>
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
      {!list && !error && <p role="status">{t("app.loading_generic")}</p>}
      {list && (
        <section
          className="panel profile admin-section"
          aria-labelledby="people-title"
        >
          <h2 id="people-title">{t("admin.people")}</h2>
          {list.people.length === 0 && (
            <p className="muted">{t("admin.nobody")}</p>
          )}
          <ul className="platforms">
            {list.people.map((person) => {
              const link = person.invitable ? links[person.slug] : undefined;
              return (
                <li key={person.slug}>
                  <div className="admin-person">
                    <div>
                      <strong>{person.name}</strong>
                      <p className="muted">
                        /{person.slug} · {access(person)}
                      </p>
                      <p className="muted">
                        {person.schedule.fdb_enabled
                          ? t("admin.next_run", {
                              when: when(
                                person.schedule.next_fdb,
                                person.schedule.timezone,
                              ),
                            })
                          : t("admin.run_off")}
                        {person.schedule.last_error
                          ? ` · ${person.schedule.last_error}`
                          : ""}
                      </p>
                    </div>
                    <span
                      className={
                        "badge" + (person.configured ? " badge-done" : "")
                      }
                    >
                      {t(
                        person.configured
                          ? "admin.setup_done"
                          : "admin.setup_needed",
                      )}
                    </span>
                  </div>
                  {link && (
                    <div className="notice">
                      <div>
                        <strong>
                          {t("admin.send_link", { name: person.name })}
                        </strong>
                        <div className="copy-line">
                          <code>{link.url}</code>
                          <CopyButton
                            text={link.url}
                            label={t("admin.copy_link")}
                          />
                        </div>
                        <p>
                          {t("admin.link_help", { day: day(link.expires) })}
                        </p>
                      </div>
                    </div>
                  )}
                  <div className="buttons">
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => {
                        setEditing(person);
                      }}
                    >
                      {t("admin.edit")}
                    </button>
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => {
                        setScheduling(person);
                      }}
                    >
                      {t("admin.schedule")}
                    </button>
                    {person.invitable && (
                      <button
                        type="button"
                        disabled={!!busy}
                        onClick={() => {
                          void invite(person.slug);
                        }}
                      >
                        {t(
                          person.invited_until
                            ? "admin.replace_invite"
                            : "admin.create_invite",
                        )}
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
          <CreatePerson
            mode={list.mode}
            user={user}
            create={async (body, isInvited) => {
              setList(await api<AdminPeople>("/api/admin/people", body));
              if (isInvited) await invite((body as AdminPerson).slug);
              await changed();
            }}
          />
        </section>
      )}
      {list && editing && (
        <EditAccess
          mode={list.mode}
          person={editing}
          close={() => {
            setEditing(null);
          }}
          save={async (body) => {
            setList(await api<AdminPeople>("/api/admin/access", body));
            await changed();
          }}
        />
      )}
      {scheduling && (
        <ScheduleDialog
          name={scheduling.name}
          slug={scheduling.slug}
          close={() => {
            setScheduling(null);
            void load();
          }}
        />
      )}
      {settings && (
        <InstanceForm
          key={`${settings.url.value}:${String(settings.refresh_seconds.value)}:${String(settings.notify_token_set)}:${settings.notify_transport.value}`}
          settings={settings}
          save={async (body) => {
            setSettings(
              await api<InstanceSettings>("/api/admin/settings", body),
            );
            forgetLegal();
            // The addresses shown for mailbox sign-in follow the public one.
            setClients(await api<MailClients>("/api/admin/oauth-client"));
          }}
        />
      )}
      {clients &&
        (["gmail", "graph"] as const).map((provider) => (
          <ClientForm
            key={`${provider}:${clients[provider].client_id}`}
            provider={provider}
            client={clients[provider]}
            base={clients.base}
            hasContact={!!settings?.contact_email.value}
            save={async (body) => {
              setClients(
                await api<MailClients>("/api/admin/oauth-client", body),
              );
            }}
          />
        ))}
    </main>
  );
}
