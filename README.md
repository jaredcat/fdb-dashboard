# FDB Dashboard

A self-hosted dashboard for [f-ck_data_brokers](https://github.com/gary23w/f-ck_data_brokers). Track deletion and opt-out requests, read broker replies, and see which tasks still need your attention. Each person has a separate page, such as `https://dashboard.example.com/john`.

The dashboard uses the existing f-ck_data_brokers data directory. Its backend calls the upstream package directly, so requests, storage and mail behave as they do there.

Checking mail never sends anything to a broker. Actions under **Tools** and on each request run upstream commands after you confirm them (**Other places to opt out** opens right away); **Send queued mail** and **Run routine** (with sending ticked) send real email. Results link to the **Outbox** or the waiting forms when there is something to review. **Paste a reply** under **Tools** finds the request a reply answers, or asks you to choose one.

The **Outbox** tab lists letters and follow-ups waiting to go out. You can review each one, open it in your mail app or Gmail, copy it, mark it as sent, or leave it out. Each request's details show the recipient, subject, and the broker's own reference, and offer only the actions that apply to that request.

The **Brokers** view searches the broker list, up to 100 results at a time. From there you can write a letter or prepare a form for one broker, skip or unskip it, correct its contact details, add a missing broker, or refresh the list. **Who gets letters** controls sellers of work contacts, registry-only sending, and platforms, and warns before a change discards unsent drafts. **Platforms** links to each platform's privacy, data download, and account deletion pages.

Form tasks show upstream's guidance and copy buttons for the details you can paste. **What will it ask?** reads the broker's form, or another page you give, and lists its fields without filling anything in. If the check can't identify the recorded form, the copy buttons stay hidden until a later check succeeds.

A person without a profile sees a setup form. Saving it creates their data and loads the broker list. The **Settings** view edits those details later and rewrites unsent requests to match. The email address stays fixed while a mailbox is connected. Settings also connects and disconnects the person's mailbox.

## Try the demo

```sh
git clone https://github.com/jaredcat/fdb-dashboard.git
cd fdb-dashboard
docker build -t fdb-dashboard .
docker run --rm -p 127.0.0.1:8081:8081 fdb-dashboard demo --host 0.0.0.0
```

Open `http://localhost:8081` and sign in as `admin` with `demo-password-only`. Demo data is fictional and is discarded when the container stops.

## Docker Compose

1. Create a data directory for each person. You can set up f-ck_data_brokers there beforehand or fill in the profile in the dashboard. The container runs as user and group `1000`, so those directories must be owned by that user.
2. Copy `people.example.json` to `people.json` and edit the names, paths, and allowed users.
3. Create a `.env` file containing `FDB_DASHBOARD_PASSWORD` with at least 12 characters, or the [single sign-on](#single-sign-on-openid-connect) settings.
4. Run `docker compose up -d --build`.

For example:

```sh
mkdir -p data/john
chmod 700 data/john
cp people.example.json people.json
```

```json
{
  "john": {
    "name": "John",
    "home": "/data/john",
    "users": ["admin"]
  }
}
```

The default Compose configuration listens only on localhost. Use an HTTPS reverse proxy to access it from other devices, and set `FDB_DASHBOARD_URL` to the public HTTPS address.

## Run without Docker

The backend is Python (3.11 or later) and the web app is React. Node.js 22 or later is needed to build the web app.

```sh
npm ci
npm run build
uv sync
FDB_HOME=/absolute/path/to/fdb FDB_DASHBOARD_PASSWORD='replace-with-a-long-password' uv run fdb-dashboard serve
```

Use `uv run fdb-dashboard` in place of `fdb-dashboard` below.

With a single default directory, the dashboard is available at `/me`. Set `FDB_DASHBOARD_CONFIG` to a JSON file to choose different paths or add more people. Each person must have a separate directory. Additional people can be added by creating another directory, configuring their mailbox there, and adding an entry to this file.

## Authentication

Password authentication is enabled by default. The default username is `admin`.

To support multiple login accounts, run `fdb-dashboard hash-password` for each account and save the resulting hashes in a JSON file:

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

| Variable                             | Default                | Purpose                                                                    |
| ------------------------------------ | ---------------------- | -------------------------------------------------------------------------- |
| `FDB_DASHBOARD_CONFIG`               | unset                  | Path to the people configuration file                                      |
| `FDB_DASHBOARD_PEOPLE`               | unset                  | People configuration as inline JSON                                        |
| `FDB_HOME`                           | `~/.fuck_data_brokers` | Data directory when no people configuration is provided                    |
| `FDB_DASHBOARD_URL`                  | unset                  | Public base URL; enables short digest emails with a dashboard link         |
| `FDB_DASHBOARD_AUTH`                 | `password`             | `password`, `oidc` or `proxy`                                              |
| `FDB_DASHBOARD_USERNAME`             | `admin`                | Username for the single-password login                                     |
| `FDB_DASHBOARD_PASSWORD`             | unset                  | Login password; `FDB_DASHBOARD_PASSWORD_FILE` can point to a file          |
| `FDB_DASHBOARD_USERS_FILE`           | unset                  | JSON file containing usernames and password hashes                         |
| `FDB_DASHBOARD_OIDC_ISSUER`          | unset                  | Provider issuer URL                                                        |
| `FDB_DASHBOARD_OIDC_CLIENT_ID`       | unset                  | Client ID registered with the provider                                     |
| `FDB_DASHBOARD_OIDC_CLIENT_SECRET`   | unset                  | Client secret; `FDB_DASHBOARD_OIDC_CLIENT_SECRET_FILE` can point to a file |
| `FDB_DASHBOARD_OIDC_NAME`            | `single sign-on`       | Provider name on the sign-in button                                        |
| `FDB_DASHBOARD_OIDC_USERNAME_CLAIM`  | `preferred_username`   | Claim matched against `users`; `email` must be verified                    |
| `FDB_DASHBOARD_OIDC_GROUPS_CLAIM`    | `groups`               | Claim matched against `groups`                                             |
| `FDB_DASHBOARD_OIDC_SCOPES`          | `openid profile email` | Requested scopes; `groups` is added when needed and offered                |
| `FDB_DASHBOARD_OIDC_SESSION_SECONDS` | `43200`                | Length of an OIDC session                                                  |
| `FDB_DASHBOARD_OIDC_ALLOW_HTTP`      | `false`                | Allow plain HTTP beyond localhost                                          |
| `FDB_DASHBOARD_PROXY_HEADER`         | `X-authentik-username` | Identity header supplied by the trusted proxy                              |
| `FDB_DASHBOARD_PROXY_GROUPS_HEADER`  | unset                  | Comma- or pipe-separated groups supplied by the trusted proxy              |
| `FDB_DASHBOARD_TRUSTED_PROXIES`      | unset                  | Comma-separated trusted proxy IP addresses or networks                     |
| `FDB_DASHBOARD_REFRESH_SECONDS`      | `1800`                 | Interval between mailbox checks; `0` disables periodic checks              |
| `FDB_DASHBOARD_HOST`                 | `127.0.0.1`            | Listening address; the container uses `0.0.0.0`                            |
| `FDB_DASHBOARD_PORT`                 | `8081`                 | Listening port                                                             |
| `FDB_DASHBOARD_STATIC`               | `dist`                 | Directory holding the built web app                                        |
| `FDB_GMAIL_CLIENT_ID`                | unset                  | Google OAuth client ID shared by everyone on this instance                 |
| `FDB_GMAIL_CLIENT_SECRET`            | unset                  | Client secret for that shared Gmail client                                 |
| `FDB_GRAPH_CLIENT_ID`                | unset                  | Microsoft app registration ID shared by everyone on this instance          |
| `FDB_GRAPH_TENANT`                   | `common`               | Microsoft tenant for that app registration                                 |
| `FDB_DASHBOARD_ALLOW_PRIVATE_MAIL`   | `false`                | Allow SMTP and IMAP servers on private or local addresses                  |
| `FDB_SCHEDULED_SEND`                 | `false`                | Set when another job sends queued mail; changes digest wording             |
| `FDB_CLI`                            | built in               | Command name shown in digest instructions                                  |
| `PROMPT_TOKEN`                       | unset                  | Secret that signs digest confirmation links                                |
| `PROMPT_PUBLIC_URL`                  | unset                  | Public address of those links; both are needed to add links                |
| `NTFY_URL`                           | unset                  | ntfy server told when a scheduled digest cannot be sent                    |
| `NTFY_TOPIC`                         | unset                  | ntfy topic                                                                 |
| `NTFY_TOKEN`                         | unset                  | ntfy access token; all three are needed                                    |

The dashboard uses the upstream tool's credential storage. It also supports a `gmail-credentials.json` file in a person's data directory for container deployments that store Gmail credentials there.

When several people use the same Google OAuth client, set `FDB_GMAIL_CLIENT_ID` and `FDB_GMAIL_CLIENT_SECRET`. The secret is given only to people whose Gmail settings use that client ID. A secret saved in a person's `gmail-credentials.json` takes precedence.

Mailboxes set up with `setup --mail smtp --remember` in f-ck_data_brokers are checked over IMAP, and their digests are sent over SMTP.

### Connecting mailboxes in the browser

Each person can connect their mailbox from **Settings** with Gmail, Microsoft, or an app password over SMTP and IMAP. Connections are saved in the same format f-ck_data_brokers uses. Set `FDB_DASHBOARD_URL` to the dashboard's HTTPS address before using Gmail or Microsoft sign-in.

**Gmail.** In Google Cloud, enable the Gmail API and create an OAuth client of type **Web application** with this redirect URI:

```text
https://dashboard.example.com/api/oauth/gmail/callback
```

Add the `gmail.send` and `gmail.readonly` scopes, then set `FDB_GMAIL_CLIENT_ID` and `FDB_GMAIL_CLIENT_SECRET`. Publish the app to production, because Google expires sign-ins after 7 days while an app is in testing. Each person sees Google's unverified-app warning once when connecting.

**Microsoft.** Create an app registration with the delegated `User.Read`, `Mail.Send`, `Mail.Read`, and `offline_access` permissions. Add `https://dashboard.example.com/api/oauth/graph/callback` under **Mobile and desktop applications**, turn on **Allow public client flows**, and set `FDB_GRAPH_CLIENT_ID`. No client secret is used.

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
fdb-dashboard serve-actions
```

Without `--person`, `digest` and `refresh` process every configured person. Schedule the digest with cron or another scheduler. The email contains counts, recent changes, errors, and a link to the dashboard. `scheduled-digest` reads the mailbox first and then sends the digest; it sends nothing to brokers. `serve-actions` serves the signed confirmation links.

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
npm run lint
npm run format:check
```

`npm ci` also installs a pre-commit hook that lints, fixes and formats the staged files. It needs `uv` on your `PATH`.

## License

MIT. This is an independent companion project and is not affiliated with the upstream f-ck_data_brokers project. It depends on f-ck_data_brokers, which is MIT licensed; see [THIRD_PARTY_LICENSE](THIRD_PARTY_LICENSE).
