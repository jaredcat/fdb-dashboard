import React, { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "../lib/api";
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
  return new Date(seconds * 1000).toLocaleDateString(undefined, {
    month: "long",
    day: "numeric",
  });
}

function access(person: AdminPerson) {
  if (person.users.includes("*")) return "Open to everyone who signs in";
  const parts = [
    person.users.length > 0 && `Users: ${person.users.join(", ")}`,
    person.groups.length > 0 && `Groups: ${person.groups.join(", ")}`,
  ].filter(Boolean);
  if (parts.length > 0) return parts.join(" · ");
  return person.invited_until
    ? `Invite link works until ${day(person.invited_until)}`
    : "Nobody can sign in yet";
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

  let label = isPassword && !isMine ? "Add and create invite" : "Add person";
  if (busy) label = "Adding…";
  return (
    <form
      onSubmit={(event) => {
        void send(event);
      }}
    >
      <h3>Add a person</h3>
      <fieldset disabled={busy}>
        <div className="profile-grid">
          <label className="field">
            <span>Name</span>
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
            <span>Page address</span>
            <input
              required
              name="person-address"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={64}
              pattern="[a-z0-9][a-z0-9_\-]*"
              title="Lowercase letters, numbers, - and _"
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
            <strong>This is my own dashboard</strong>
            <span className="muted">
              Otherwise you get a link for them to choose their own password.
              You won't be able to open their dashboard.
            </span>
          </label>
        ) : (
          <div className="profile-grid">
            <label className="field">
              <span>Usernames</span>
              <input
                name="person-users"
                autoComplete="off"
                autoCapitalize="none"
                value={users}
                onChange={(event) => {
                  setUsers(event.target.value);
                }}
              />
              <small className="muted">
                As your sign-in provider sends them, separated by commas.
              </small>
            </label>
            <label className="field">
              <span>Groups</span>
              <input
                name="person-groups"
                autoComplete="off"
                autoCapitalize="none"
                value={groups}
                onChange={(event) => {
                  setGroups(event.target.value);
                }}
              />
              <small className="muted">
                Everyone in these groups can open this dashboard.
              </small>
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
      title={`Who can open ${person.name}'s dashboard`}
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
              <span>Usernames</span>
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
              <small className="muted">
                Local login names, separated by commas. Add another account to
                let someone help with this dashboard. Leave this empty if nobody
                should sign in yet.
              </small>
            </label>
          ) : (
            <div className="profile-grid">
              <label className="field">
                <span>Usernames</span>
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
                <small className="muted">
                  As your sign-in provider sends them, separated by commas.
                </small>
              </label>
              <label className="field">
                <span>Groups</span>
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
                <small className="muted">
                  Everyone in these groups can open this dashboard.
                </small>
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
            Cancel
          </button>
          <button type="submit" className="primary" disabled={busy}>
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function GoogleSteps() {
  return (
    <ol className="instructions">
      <li>
        In{" "}
        <External href="https://console.cloud.google.com/">
          Google Cloud ↗
        </External>
        , create a project and enable the Gmail API.
      </li>
      <li>
        Set up the consent screen for external users and add the{" "}
        <code>gmail.send</code> and <code>gmail.readonly</code> scopes.
      </li>
      <li>
        Publish the app to production. While it is in testing, Google ends each
        connection after 7 days.
      </li>
      <li>
        Create an OAuth client of type Web application with the redirect address
        above, then copy its ID and secret here.
      </li>
      <li>
        Google shows an unverified app warning when someone connects. They can
        continue through Advanced.
      </li>
    </ol>
  );
}

function MicrosoftSteps() {
  return (
    <ol className="instructions">
      <li>
        In{" "}
        <External href="https://entra.microsoft.com/">
          Microsoft Entra ↗
        </External>
        , register an app that allows the accounts you need.
      </li>
      <li>
        Under Authentication, add the redirect address above as a Mobile and
        desktop application, and allow public client flows.
      </li>
      <li>
        Add the delegated permissions <code>User.Read</code>,{" "}
        <code>Mail.Send</code>, <code>Mail.Read</code> and{" "}
        <code>offline_access</code>.
      </li>
      <li>Copy the Application (client) ID here. No secret is needed.</li>
    </ol>
  );
}

function ClientForm({
  provider,
  client,
  save,
}: Readonly<{
  provider: MailProvider;
  client: MailClient;
  save: (body: object) => Promise<void>;
}>) {
  const isGmail = provider === "gmail";
  const title = isGmail ? "Gmail" : "Microsoft";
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
        <h2 id={`client-${provider}`}>{title} sign-in</h2>
        <span className={"badge" + (client.ready ? " badge-done" : "")}>
          {client.ready ? "Ready" : "Not set up"}
        </span>
      </div>
      <p className="muted">
        {isGmail
          ? "Lets people connect Gmail without an app password. One client serves everyone."
          : "Lets people connect Outlook, Hotmail and Microsoft 365. One client serves everyone."}
      </p>
      {client.redirect ? (
        <div className="copy-line">
          <span className="muted">Redirect address</span>
          <code>{client.redirect}</code>
          <CopyButton text={client.redirect} label="Copy" />
        </div>
      ) : (
        <p className="alert">
          Set FDB_DASHBOARD_URL to this dashboard's HTTPS address first.
        </p>
      )}
      {client.managed ? (
        <p className="muted">
          This client is set by the server's environment, so it can't be changed
          here.
        </p>
      ) : (
        <>
          <details className="prepared" open={!isSaved}>
            <summary>How to create the client</summary>
            {isGmail ? <GoogleSteps /> : <MicrosoftSteps />}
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
                <span>Client ID</span>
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
                  <small className="muted">
                    After a change, people who already connected need to
                    reconnect.
                  </small>
                )}
              </label>
              {isGmail ? (
                <label className="field">
                  <span>Client secret</span>
                  <input
                    type="password"
                    name="gmail-client-secret"
                    autoComplete="new-password"
                    required={clientId.trim() !== client.client_id}
                    placeholder={isSaved ? "Saved. Leave empty to keep it" : ""}
                    value={secret}
                    onChange={(event) => {
                      setSecret(event.target.value);
                    }}
                  />
                </label>
              ) : (
                <label className="field">
                  <span>
                    Tenant <span className="muted">(optional)</span>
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
                  <small className="muted">
                    Only needed to limit sign-in to one organization.
                  </small>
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
                {busy ? "Saving…" : "Save"}
              </button>
              {isSaved && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setRemoving(true);
                  }}
                >
                  Remove
                </button>
              )}
            </div>
          </form>
        </>
      )}
      {isRemoving && (
        <Modal
          title={`Remove ${title} sign-in?`}
          close={() => {
            if (!busy) setRemoving(false);
          }}
        >
          <p>
            Nobody can connect a {title} mailbox until you add a client again.
            {isGmail && " Gmail mailboxes that are already connected stop."}
          </p>
          <div className="buttons dialog-actions">
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setRemoving(false);
              }}
            >
              Cancel
            </button>
            <button
              type="button"
              className="primary"
              disabled={busy}
              onClick={() => {
                void run({ client_id: "" });
              }}
            >
              Remove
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
  }, [load]);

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
          <h1>Admin</h1>
          <p className="muted">
            Add people, set weekly run times, and manage instance settings.
            Other people's requests and mail stay private to them.
          </p>
          {demo && (
            <p className="muted">The demo does not save Admin changes.</p>
          )}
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
            Reload
          </button>
        </div>
      )}
      {!list && !error && <p role="status">Loading…</p>}
      {list && (
        <section
          className="panel profile admin-section"
          aria-labelledby="people-title"
        >
          <h2 id="people-title">People</h2>
          {list.people.length === 0 && (
            <p className="muted">Nobody has a dashboard yet. Add one below.</p>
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
                          ? `Next FDB run: ${when(person.schedule.next_fdb, person.schedule.timezone)}`
                          : "Weekly FDB run is off"}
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
                      {person.configured ? "Set up" : "Not set up"}
                    </span>
                  </div>
                  {link && (
                    <div className="notice">
                      <div>
                        <strong>Send this link to {person.name}</strong>
                        <div className="copy-line">
                          <code>{link.url}</code>
                          <CopyButton text={link.url} label="Copy link" />
                        </div>
                        <p>
                          It works once, until {day(link.expires)}, and isn't
                          shown again. Anyone who has it can use it.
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
                      Edit
                    </button>
                    <button
                      type="button"
                      disabled={!!busy}
                      onClick={() => {
                        setScheduling(person);
                      }}
                    >
                      Schedule
                    </button>
                    {person.invitable && (
                      <button
                        type="button"
                        disabled={!!busy}
                        onClick={() => {
                          void invite(person.slug);
                        }}
                      >
                        {person.invited_until
                          ? "Replace invite link"
                          : "Create invite link"}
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
          }}
        />
      )}
      {clients &&
        (["gmail", "graph"] as const).map((provider) => (
          <ClientForm
            key={`${provider}:${clients[provider].client_id}`}
            provider={provider}
            client={clients[provider]}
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
