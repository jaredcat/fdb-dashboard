# FDB Dashboard

A self-hosted dashboard for [f-ck_data_brokers](https://github.com/gary23w/f-ck_data_brokers). Track deletion and opt-out requests, read broker replies, and see which tasks still need your attention. Each person has a separate page, such as `https://dashboard.example.com/john`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/requests-dark.png">
  <img src="docs/screenshots/requests.png" alt="Requests that need action, with the first broker's form steps and copy buttons">
</picture>

| Outbox                                                                                                           | Brokers                                                                                                          |
| ---------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| ![Letters waiting in the Outbox, with buttons to open, send, or leave out each one](docs/screenshots/outbox.png) | ![The broker list, with search and buttons to write to, correct, or skip a broker](docs/screenshots/brokers.png) |
| **First-time setup**                                                                                             | **Admin**                                                                                                        |
| ![The first setup step, asking for a person's details](docs/screenshots/setup.png)                               | ![The Admin page, listing people and their invite links](docs/screenshots/admin.png)                             |

All names and requests shown are made up.

The dashboard uses the existing f-ck_data_brokers data directory. Its backend calls the upstream package directly, so requests, storage and mail behave as they do there.

Checking mail never sends anything to a broker. Actions under **Tools** and on each request run upstream commands after you confirm them (**Other places to opt out** opens right away); **Send queued mail** and **Run routine** (with sending ticked) send real email. Results link to the **Outbox** or the waiting forms when there is something to review. **Paste a reply** under **Tools** finds the request a reply answers, or asks you to choose one.

The **Outbox** tab lists letters and follow-ups waiting to go out. You can review each one, open it in your mail app or Gmail, copy it, mark it as sent, or leave it out. Each request's details show the recipient, subject, and the broker's own reference, and offer only the actions that apply to that request.

The **Brokers** view searches the broker list, up to 100 results at a time. From there you can write a letter or prepare a form for one broker, skip or unskip it, correct its contact details, add a missing broker, or refresh the list. **Who gets letters** controls sellers of work contacts, registry-only sending, and platforms, and warns before a change discards unsent drafts. **Platforms** links to each platform's privacy, data download, and account deletion pages.

Form tasks show upstream's guidance and copy buttons for the details you can paste. **What will it ask?** reads the broker's form, or another page you give, and lists its fields without filling anything in. If the check can't identify the recorded form, the copy buttons stay hidden until a later check succeeds.

A person without a profile sees a two-step setup: their details, then their mailbox. Saving the details creates their data and loads the broker list. The mailbox step stays open until it is finished or skipped, including after a Gmail or Microsoft sign-in. The **Settings** view edits both later and rewrites unsent requests to match. The email address stays fixed while a mailbox is connected.

An administrator can add people, invite them with a link, set each person's weekly run, and save instance settings on the **Admin** page. See [Set up in the browser](#set-up-in-the-browser).

## Try the demo

```sh
git clone https://github.com/jaredcat/fdb-dashboard.git
cd fdb-dashboard
docker build -t fdb-dashboard .
docker run --rm -p 127.0.0.1:8081:8081 fdb-dashboard demo --host 0.0.0.0
```

Open `http://localhost:8081` and sign in as `admin` with `demo-password-only`. Demo data is fictional and is discarded when the container stops.

## Docker Compose

The container must run as the user who owns both directories. The `printf` line saves your user and group IDs in `.env`. Without it, the container runs as user and group `1000`.

```sh
mkdir -p data config
chmod 700 data config
printf 'FDB_UID=%s\nFDB_GID=%s\n' "$(id -u)" "$(id -g)" >> .env
docker compose up -d --build
docker compose logs dashboard
```

The log shows a one-time setup code. Open the dashboard, enter the code, and create the administrator account. Then continue with [Set up in the browser](#set-up-in-the-browser). The code changes each time the server starts, and stops working once an account exists.

To use a password from the environment instead, put `FDB_DASHBOARD_PASSWORD` (at least 12 characters) in `.env`. For [single sign-on](#single-sign-on-openid-connect), put its settings there along with `FDB_DASHBOARD_ADMINS`.

To list people in a file instead of adding them in the browser, copy the example before starting the container, then edit the names, paths, and allowed users:

```sh
cp config/people.example.json config/people.json
```

Each username in `users` needs an account: the one you create with the setup code, the `FDB_DASHBOARD_PASSWORD` user, or one [added by hand](#authentication) to `config/users.json`.

**Upgrading from 0.7 or earlier:** `compose.yaml` now mounts a writable `./config` directory instead of `./people.json`. Move your file to `config/people.json` before starting the new version. If your `data` directory belongs to user `1000`, leave out the `printf` line and make `config` belong to `1000` too. Installations that keep their own Compose file with `FDB_DASHBOARD_CONFIG` work as before.

The default Compose configuration listens only on localhost. Use an HTTPS reverse proxy to access it from other devices, and set `FDB_DASHBOARD_URL` to the public HTTPS address.

## Set up in the browser

Setting `FDB_DASHBOARD_CONFIG_DIR` to a writable directory turns on the **Admin** page. The Compose configuration does this. `FDB_DASHBOARD_DATA_DIR` says where new people's data goes.

1. **Add a person.** Choose a name and page address. Tick **This is my own dashboard** for yourself.
2. **Send the invite link.** Anyone else gets a link where they choose a username and password. It works once and expires after 7 days. Creating another link for the same person cancels the earlier one. With single sign-on or a proxy, enter usernames or groups instead.
3. **Set up mailbox sign-in** if people will use Gmail or Microsoft. The page shows the redirect address and the steps. App passwords need no setup.
4. **Save instance settings** such as the public address, mailbox check interval, and operator alerts, unless those values are already set in the environment.

Use **Edit** on a person to change who can open their dashboard. With passwords, list local usernames. With single sign-on or a proxy, list usernames, groups, or both. Use **Schedule** to set that person's weekly FDB run. The run stays off until someone turns it on. It prepares letters and does not send them unless that person turns on automatic sending in **Settings**.

Each person can also set their own weekly run under **Settings**. The digest goes out 48 hours after the FDB run by default, so the first broker replies can arrive first. **Notifications** on that page send alerts to that person's own ntfy, Gotify, or webhook destination. Each person chooses which alerts they want: mailbox problems, new replies that need action, scheduled job failures, and weekly run summaries. Those alerts never go to the administrator's channel. The administrator's **Operator alerts** setting is only for server problems such as a background loop failing or config files that cannot be saved.

Administrators see each person's name, access, whether setup is finished, and when FDB last ran. They cannot open another person's dashboard unless that person lists them, and they cannot invite someone to a dashboard that already has a user. Whoever runs the server can still read its files.

These accounts are administrators:

- the first account created with the setup code
- the `FDB_DASHBOARD_PASSWORD` user, unless `FDB_DASHBOARD_ADMINS` is set
- anyone named in `FDB_DASHBOARD_ADMINS`, in any authentication mode

The directory holds four private files. Back it up along with the data.

| File            | Contents                                                             |
| --------------- | -------------------------------------------------------------------- |
| `people.json`   | People, their data directories, and who may open them                |
| `users.json`    | Usernames and password hashes                                        |
| `invites.json`  | Hashes of unused invite links                                        |
| `instance.json` | Administrators, mailbox sign-in clients, and saved instance settings |

To change someone's access, use **Edit** on the Admin page. You can also edit `people.json` and restart. To reset a password, edit `users.json` and restart. `fdb-dashboard hash-password` makes a new hash. A `people.json` entry looks like this:

```json
{
  "john": {
    "name": "John",
    "home": "/data/john",
    "users": ["admin"]
  }
}
```

An entry without `users` or `groups` is open to everyone who signs in, and invites stay off while one exists.

## Run without Docker

The backend is Python (3.11 or later) and the web app is React. Node.js 22 or later is needed to build the web app.

```sh
npm ci
npm run build
uv sync
FDB_HOME=/absolute/path/to/fdb FDB_DASHBOARD_PASSWORD='replace-with-a-long-password' uv run fdb-dashboard serve
```

Use `uv run fdb-dashboard` in place of `fdb-dashboard` below.

To set everything up in the browser instead, replace `FDB_HOME` and `FDB_DASHBOARD_PASSWORD` with absolute paths in `FDB_DASHBOARD_CONFIG_DIR` and `FDB_DASHBOARD_DATA_DIR`, and use the setup code the server prints.

With a single default directory, the dashboard is available at `/me`. Set `FDB_DASHBOARD_CONFIG` to a JSON file like `config/people.example.json` to choose different paths or add more people. Each person must have a separate directory. Additional people can be added by creating another directory, configuring their mailbox there, and adding an entry to this file.

## Authentication

Password authentication is enabled by default. The default username is `admin`.

Invites create login accounts for you. To manage several accounts by hand, run `fdb-dashboard hash-password` for each account and save the resulting hashes in a JSON file:

```json
{
  "admin": "scrypt$...",
  "sam": "scrypt$..."
}
```

Set `FDB_DASHBOARD_USERS_FILE` to that file. The `users` list for each person controls who can access that person's dashboard. `["*"]` allows every authenticated user in password mode.

### Single sign-on (OpenID Connect)

The dashboard can sign people in through any OpenID Connect provider, including authentik, Keycloak, Authelia, Pocket ID, Zitadel and Kanidm. Register a client with your provider using this redirect URI:

```text
https://dashboard.example.com/api/oidc/callback
```

Then set:

```sh
FDB_DASHBOARD_AUTH=oidc
FDB_DASHBOARD_URL=https://dashboard.example.com
FDB_DASHBOARD_OIDC_ISSUER=https://auth.example.com/application/o/fdb-dashboard/
FDB_DASHBOARD_OIDC_CLIENT_ID=fdb-dashboard
FDB_DASHBOARD_OIDC_CLIENT_SECRET=replace-with-the-client-secret
FDB_DASHBOARD_OIDC_NAME=authentik
```

The dashboard finds the provider's endpoints from the issuer. Both the browser and the dashboard server must be able to reach the issuer at that address. Leave out the client secret to use a public client with PKCE. If your provider allows post-logout redirect URIs, add `https://dashboard.example.com/`.

Give each person explicit `users`, `groups`, or both. A signed-in user can open a dashboard when their username is in `users` or one of their groups is in `groups`. `["*"]` is not accepted in this mode.

```json
{
  "john": {
    "name": "John",
    "home": "/data/john",
    "users": ["john"],
    "groups": ["fdb-admins"]
  }
}
```

Usernames come from the `preferred_username` claim and groups from the `groups` claim. Sessions last 12 hours, so changes at the provider take effect at the next sign-in. Signing out also signs out of the provider when it supports that. Failed sign-ins are logged by the dashboard server.

- **authentik:** Create an application with an OAuth2/OpenID provider. Use the OpenID Configuration Issuer, `https://auth.example.com/application/o/<slug>/`. Groups are included with the default `profile` scope.
- **Keycloak:** Create an OpenID Connect client with client authentication on and the standard flow enabled. The issuer is `https://auth.example.com/realms/<realm>`. For groups, open the client's dedicated scope and add a **Group Membership** mapper with the token claim name `groups` and **Full group path** off.
- **Authelia:** Add a client under `identity_providers.oidc.clients` with the `openid`, `profile`, `email` and `groups` scopes and the `authorization_code` grant. The issuer is Authelia's address, such as `https://auth.example.com`.
- **Pocket ID:** Create an OIDC client. The issuer is Pocket ID's address, such as `https://id.example.com`.

### Authenticating reverse proxy

For an authenticating reverse proxy, set:

```sh
FDB_DASHBOARD_AUTH=proxy
FDB_DASHBOARD_PROXY_HEADER=X-authentik-username
FDB_DASHBOARD_TRUSTED_PROXIES=192.0.2.10/32
```

The proxy must remove incoming identity headers and set the header itself after authentication. Only the listed proxy addresses are trusted. Every person must have explicit `users` or `groups` in proxy mode. To use groups, set `FDB_DASHBOARD_PROXY_GROUPS_HEADER`; the same protection applies to that header.

| Proxy           | User header            | Groups header        |
| --------------- | ---------------------- | -------------------- |
| authentik       | `X-authentik-username` | `X-authentik-groups` |
| Authelia        | `Remote-User`          | `Remote-Groups`      |
| oauth2-proxy    | `X-Forwarded-User`     | `X-Forwarded-Groups` |
| Tailscale Serve | `Tailscale-User-Login` | none                 |

## Configuration

| Variable                             | Default                | Purpose                                                                                                                           |
| ------------------------------------ | ---------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `FDB_DASHBOARD_CONFIG_DIR`           | unset                  | Writable directory for people, accounts and invites; turns on the Admin page                                                      |
| `FDB_DASHBOARD_DATA_DIR`             | unset                  | Where new people's data is created; needed with the config directory                                                              |
| `FDB_DASHBOARD_ADMINS`               | unset                  | Comma-separated usernames of administrators                                                                                       |
| `FDB_DASHBOARD_CONFIG`               | unset                  | Path to the people configuration file                                                                                             |
| `FDB_DASHBOARD_PEOPLE`               | unset                  | People configuration as inline JSON                                                                                               |
| `FDB_HOME`                           | `~/.fuck_data_brokers` | Data directory when no people configuration is provided                                                                           |
| `FDB_DASHBOARD_URL`                  | unset                  | Public base URL; enables short digest emails with a dashboard link. Admin can save this when the variable is unset                |
| `FDB_DASHBOARD_OPERATOR_NAME`        | unset                  | Name of whoever runs this instance, shown publicly on the privacy and terms pages. Admin can save this when the variable is unset |
| `FDB_DASHBOARD_CONTACT_EMAIL`        | unset                  | Contact email shown publicly on those pages. Admin can save this when the variable is unset                                       |
| `FDB_DASHBOARD_AUTH`                 | `password`             | `password`, `oidc` or `proxy`                                                                                                     |
| `FDB_DASHBOARD_USERNAME`             | `admin`                | Username for the single-password login                                                                                            |
| `FDB_DASHBOARD_PASSWORD`             | unset                  | Login password; `FDB_DASHBOARD_PASSWORD_FILE` can point to a file                                                                 |
| `FDB_DASHBOARD_USERS_FILE`           | unset                  | JSON file containing usernames and password hashes                                                                                |
| `FDB_DASHBOARD_OIDC_ISSUER`          | unset                  | Provider issuer URL                                                                                                               |
| `FDB_DASHBOARD_OIDC_CLIENT_ID`       | unset                  | Client ID registered with the provider                                                                                            |
| `FDB_DASHBOARD_OIDC_CLIENT_SECRET`   | unset                  | Client secret; `FDB_DASHBOARD_OIDC_CLIENT_SECRET_FILE` can point to a file                                                        |
| `FDB_DASHBOARD_OIDC_NAME`            | `single sign-on`       | Provider name on the sign-in button                                                                                               |
| `FDB_DASHBOARD_OIDC_USERNAME_CLAIM`  | `preferred_username`   | Claim matched against `users`; `email` must be verified                                                                           |
| `FDB_DASHBOARD_OIDC_GROUPS_CLAIM`    | `groups`               | Claim matched against `groups`                                                                                                    |
| `FDB_DASHBOARD_OIDC_SCOPES`          | `openid profile email` | Requested scopes; `groups` is added when needed and offered                                                                       |
| `FDB_DASHBOARD_OIDC_SESSION_SECONDS` | `43200`                | Length of an OIDC session                                                                                                         |
| `FDB_DASHBOARD_OIDC_ALLOW_HTTP`      | `false`                | Allow plain HTTP beyond localhost                                                                                                 |
| `FDB_DASHBOARD_PROXY_HEADER`         | `X-authentik-username` | Identity header supplied by the trusted proxy                                                                                     |
| `FDB_DASHBOARD_PROXY_GROUPS_HEADER`  | unset                  | Comma- or pipe-separated groups supplied by the trusted proxy                                                                     |
| `FDB_DASHBOARD_TRUSTED_PROXIES`      | unset                  | Comma-separated trusted proxy IP addresses or networks                                                                            |
| `FDB_DASHBOARD_REFRESH_SECONDS`      | `1800`                 | Interval between mailbox checks; `0` disables periodic checks. Admin can save this when the variable is unset                     |
| `FDB_DASHBOARD_HOST`                 | `127.0.0.1`            | Listening address; the container uses `0.0.0.0`                                                                                   |
| `FDB_DASHBOARD_PORT`                 | `8081`                 | Listening port                                                                                                                    |
| `FDB_DASHBOARD_STATIC`               | `dist`                 | Directory holding the built web app                                                                                               |
| `FDB_GMAIL_CLIENT_ID`                | unset                  | Google OAuth client ID shared by everyone on this instance                                                                        |
| `FDB_GMAIL_CLIENT_SECRET`            | unset                  | Client secret for that shared Gmail client                                                                                        |
| `FDB_GRAPH_CLIENT_ID`                | unset                  | Microsoft app registration ID shared by everyone on this instance                                                                 |
| `FDB_GRAPH_TENANT`                   | `common`               | Microsoft tenant for that app registration                                                                                        |
| `FDB_DASHBOARD_ALLOW_PRIVATE_MAIL`   | `false`                | Allow SMTP and IMAP servers on private or local addresses                                                                         |
| `FDB_SCHEDULED_SEND`                 | `false`                | Set when another job sends queued mail; changes digest wording                                                                    |
| `FDB_CLI`                            | built in               | Command name shown in digest instructions                                                                                         |
| `NOTIFY_TRANSPORT`                   | unset                  | Operator alert transport: `ntfy`, `gotify`, or `webhook`. Admin can save this when the variable is unset                          |
| `NOTIFY_URL`                         | unset                  | Operator ntfy or Gotify server, or webhook address                                                                                |
| `NOTIFY_TOPIC`                       | unset                  | ntfy topic for operator alerts                                                                                                    |
| `NOTIFY_TOKEN`                       | unset                  | Token for the operator alert destination                                                                                          |

The dashboard uses the upstream tool's credential storage. It also supports a `gmail-credentials.json` file in a person's data directory for container deployments that store Gmail credentials there.

When several people use the same Google OAuth client, set `FDB_GMAIL_CLIENT_ID` and `FDB_GMAIL_CLIENT_SECRET`. The secret is given only to people whose Gmail settings use that client ID. A secret saved in a person's `gmail-credentials.json` takes precedence.

Mailboxes set up with `setup --mail smtp --remember` in f-ck_data_brokers are checked over IMAP, and their digests are sent over SMTP.

### Connecting mailboxes in the browser

Each person can connect their mailbox from **Settings** with Gmail, Microsoft, or an app password over SMTP and IMAP. Connections are saved in the same format f-ck_data_brokers uses. Set `FDB_DASHBOARD_URL` to the dashboard's HTTPS address before using Gmail or Microsoft sign-in. An administrator can save the clients below on the **Admin** page. The environment variables take precedence over saved clients.

**Gmail.** In Google Cloud, enable the Gmail API and create an OAuth client of type **Web application** with this redirect URI:

```text
https://dashboard.example.com/api/oauth/gmail/callback
```

Add the `gmail.send` and `gmail.readonly` scopes, then save the client on the **Admin** page or set `FDB_GMAIL_CLIENT_ID` and `FDB_GMAIL_CLIENT_SECRET`. Fill in the [privacy and terms addresses](#privacy-policy-and-terms) on the **Branding** page, then publish the app to production, because Google expires sign-ins after 7 days while an app is in testing. Each person sees Google's unverified-app warning once when connecting.

#### Privacy policy and terms

Google asks for these addresses before an external app is published. The **Admin** page lists them for your instance.

| Google field     | Address                                 |
| ---------------- | --------------------------------------- |
| Homepage         | `https://dashboard.example.com/`        |
| Privacy policy   | `https://dashboard.example.com/privacy` |
| Terms of service | `https://dashboard.example.com/terms`   |

Both pages are public and describe how the dashboard handles data, including Gmail. Add your name and a contact email under **Instance** on the **Admin** page, or set `FDB_DASHBOARD_OPERATOR_NAME` and `FDB_DASHBOARD_CONTACT_EMAIL`. Anyone can read those two values. Without them, the pages refer readers to whoever gave them access.

The pages must be reachable without signing in. If an authenticating proxy sits in front of the dashboard, exempt `/privacy`, `/terms`, `/api/legal`, and `/assets/` from its sign-in. The homepage is the sign-in screen, so exempt `/` and `/api/session` too, or give Google another public homepage on your domain.

The text describes how the software behaves and is not legal advice. It includes Google's Limited Use statement, which commits you to follow that policy when you publish it. If your setup needs more, edit the `legal` section of `fdb_dashboard/locales/en.json` and `src/components/legal.tsx`, then rebuild. The dashboard has no delete button, so the policy tells users to ask you. To delete someone's data, remove their entry from `people.json`, their account from `users.json`, and their data directory, then restart.

**Microsoft.** Create an app registration with the delegated `User.Read`, `Mail.Send`, `Mail.Read`, and `offline_access` permissions. Add `https://dashboard.example.com/api/oauth/graph/callback` under **Mobile and desktop applications**, turn on **Allow public client flows**, and save the client on the **Admin** page or set `FDB_GRAPH_CLIENT_ID`. No client secret is used.

**App password.** The dashboard tests both servers before saving. Private and local servers are refused unless `FDB_DASHBOARD_ALLOW_PRIVATE_MAIL=true`. If `FDB_SMTP_*`, `FDB_IMAP_*`, or `FDB_MAIL_CA_FILE` is set, the mailbox is managed by those settings instead.

## Commands

```sh
fdb-dashboard serve
fdb-dashboard refresh --person john
fdb-dashboard digest --person john
fdb-dashboard digest --person john --send
fdb-dashboard digest-to --person john you@example.com
fdb-dashboard digest-done --person john KEY
fdb-dashboard connect-gmail --person john
fdb-dashboard scheduled-digest
```

Without `--person`, `digest` and `refresh` process every configured person. While `serve` is running, the dashboard can run each person's weekly FDB job and digest from the times saved in **Settings** or **Admin**. Keep using cron only if you leave those in-app schedules off; do not run both, or the jobs will run twice. The digest email contains counts, recent changes, errors, and a link to the dashboard. `scheduled-digest` reads the mailbox first and then sends the digest; it sends nothing to brokers.

## Languages

The dashboard ships in English. To add another language, copy `fdb_dashboard/locales/en.json` to a new file such as `fr.json` in the same folder, translate the values, add a `language.fr` label, rebuild the web app, and restart. Keep the keys and `{placeholders}` unchanged. Plural forms use CLDR suffixes such as `key.one` and `key.other`. The language picker lists every catalog in that folder.

The browser remembers the choice on this device. Opening a person's dashboard uses that person's saved language when one exists. Saving a language on their page also applies it to the weekly digest and to their notifications. Administrator operator alerts, CLI help, and server logs stay in English.

## Compatibility

The dashboard reads and writes the data files used by f-ck_data_brokers. It shares the same file lock with that tool, so both can use the same data directory. It uses the pinned version of the upstream package listed in `pyproject.toml`.

## Development

```sh
npm ci
npm run build
uv run ruff check           # lint Python
uv run ruff format          # format Python (CI runs it with --check)
uv run basedpyright         # strict type check
uv run python -m unittest discover -s pytests
uv run coverage run -m unittest discover -s pytests
uv run coverage xml         # Cobertura report for SonarQube
npm run lint
npm run format:check
```

`npm ci` also installs a pre-commit hook that lints, fixes and formats the staged files. It needs `uv` on your `PATH`.

## License

MIT. This is an independent companion project and is not affiliated with the upstream f-ck_data_brokers project. It depends on f-ck_data_brokers, which is MIT licensed; see [THIRD_PARTY_LICENSE](THIRD_PARTY_LICENSE).
