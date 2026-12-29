"""First-run setup, people, invites and mailbox sign-in clients, managed in the browser.

Everything here writes to FDB_DASHBOARD_CONFIG_DIR. Admins see names and setup
status; nothing here opens another person's dashboard.
"""

import hashlib
import hmac
import os
import re
import secrets
import time
import urllib.parse
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from . import config, mailsetup, notify, schedule
from .core import Unavailable

if TYPE_CHECKING:
    from .server import Server

INVITE_SECONDS = 7 * 86400
USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+-]{0,63}")
GMAIL_ID = re.compile(r"[A-Za-z0-9._-]+\.apps\.googleusercontent\.com")
GRAPH_ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
VARIABLES = {"gmail": "FDB_GMAIL_CLIENT_ID", "graph": "FDB_GRAPH_CLIENT_ID"}
USED = "This invite link has expired or was already used. Ask for a new one."


def _environment(provider: str) -> str:
    return os.environ.get(VARIABLES[provider], "").strip()


@contextmanager
def _changing(server: "Server") -> Generator[None]:
    """One change at a time, with storage problems reported without details."""
    with server.changes:
        try:
            yield
        except (OSError, ValueError) as error:
            print(f"Changing the configuration failed: {error}", flush=True)
            raise Unavailable(
                "The configuration could not be read or saved. Check the server log.", 500
            ) from None


def _only(body: dict[str, Any], *names: str) -> None:
    if set(body) - set(names):
        raise Unavailable.invalid()


def _text(body: dict[str, Any], name: str, most: int = 200) -> str:
    value = body.get(name, "")
    if not isinstance(value, str) or len(value) > most or re.search(r"[\x00-\x1f\x7f]", value):
        raise Unavailable.invalid()
    return value.strip()


def _names(body: dict[str, Any], name: str) -> list[str]:
    value = body.get(name, [])
    if not isinstance(value, list) or len(cast("list[object]", value)) > 50:
        raise Unavailable.invalid()
    found: list[str] = []
    for item in cast("list[object]", value):
        if not isinstance(item, str) or not item.strip() or len(item) > 200:
            raise Unavailable.invalid()
        found.append(item.strip())
    if "*" in found:
        raise Unavailable("Name each user or group. * is not accepted here.", 400)
    return list(dict.fromkeys(found))


def _account(body: dict[str, Any]) -> tuple[str, str]:
    username, password = _text(body, "username"), body.get("password")
    if not USERNAME.fullmatch(username):
        raise Unavailable(
            "Use up to 64 letters, numbers and . _ @ + - for the username, "
            "starting with a letter or number.",
            400,
        )
    if not isinstance(password, str) or not 12 <= len(password) <= 1000:
        raise Unavailable("Choose a password of at least 12 characters.", 400)
    return username, password


def bootstrap(server: "Server", body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Create the first account, for whoever can read the server's log."""
    _only(body, "code", "username", "password")
    auth = server.auth
    with _changing(server):
        if not auth.setup_code:
            raise Unavailable("This dashboard is already set up. Sign in instead.", 409)
        code = _text(body, "code")
        if not hmac.compare_digest(code.encode(), auth.setup_code.encode()):
            raise Unavailable("That setup code is not right. Copy it from the server log.", 403)
        username, password = _account(body)
        # Recorded first, so an interrupted setup can simply be repeated.
        instance = config.read(config.INSTANCE)
        admins = [name for name in instance.get("admins", []) if name != username]
        config.write(config.INSTANCE, {**instance, "admins": [*admins, username]})
        auth.add_account(username, password)
        auth.admins = {*auth.admins, username}
        auth.setup_code = ""
    return username, {"ok": True}


def _has_login(server: "Server", person: dict[str, Any]) -> bool:
    return "*" in person["users"] or any(user in server.auth.users for user in person["users"])


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _invites() -> dict[str, dict[str, Any]]:
    now = time.time()
    return {key: item for key, item in config.read(config.INVITES).items() if item["expires"] > now}


def people(server: "Server") -> dict[str, Any]:
    auth = server.auth
    by_password = auth.mode == "password"
    with _changing(server):
        invites = {item["slug"]: item["expires"] for item in _invites().values()}
        return {
            "mode": auth.mode,
            "people": [
                {
                    "slug": slug,
                    "name": person["name"],
                    "configured": (Path(person["home"]) / "state.json").exists(),
                    "users": person["users"],
                    "groups": [] if by_password else person["groups"],
                    "invitable": by_password and not _has_login(server, person),
                    "invited_until": invites.get(slug) if by_password else None,
                    "schedule": schedule.peek(person["home"]),
                }
                for slug, person in server.people.items()
            ],
        }


def _new_home(slug: str) -> tuple[Path, bool]:
    """A private, empty directory for a new person, and whether it was created now."""
    root = config.data_directory()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    home = root / slug
    try:
        home.mkdir(mode=0o700)
    except FileExistsError:
        # Data that is already there belongs to someone; never hand it to a new person.
        if home.is_symlink() or not home.is_dir() or any(home.iterdir()):
            raise Unavailable(
                f"The data directory already has something named {slug}. Choose another address.",
                409,
            ) from None
        home.chmod(0o700)
        return home, False
    return home, True


def create(server: "Server", body: dict[str, Any], user: str) -> dict[str, Any]:
    _only(body, "slug", "name", "users", "groups")
    slug, name = _text(body, "slug"), _text(body, "name")
    users, groups = _names(body, "users"), _names(body, "groups")
    if not name:
        raise Unavailable("Enter a name.", 400)
    if not config.SLUG.fullmatch(slug):
        raise Unavailable(
            "Use lowercase letters, numbers, - and _ for the address, "
            "starting with a letter or number.",
            400,
        )
    if slug in config.RESERVED | config.PAGES:
        raise Unavailable("The dashboard uses that address itself. Choose another.", 400)
    if server.auth.mode == "password":
        if groups or not set(users) <= {user}:
            raise Unavailable("Invite other people with a link instead.", 400)
    elif not users and not groups:
        raise Unavailable("Enter at least one username or group.", 400)
    with _changing(server):
        saved = config.read(config.PEOPLE)
        if slug in saved or slug in server.people:
            raise Unavailable("Someone already has that address. Choose another.", 409)
        home, created = _new_home(slug)
        entry = {"name": name, "home": str(home), "users": users, "groups": groups}
        try:
            _save_people(server, {**saved, slug: entry})
        except (OSError, ValueError):
            if created:
                home.rmdir()
            raise
    return people(server)


def update(server: "Server", body: dict[str, Any]) -> dict[str, Any]:
    """Change who may open an existing dashboard. Name and address stay put."""
    _only(body, "slug", "users", "groups")
    slug = _text(body, "slug")
    users, groups = _names(body, "users"), _names(body, "groups")
    if server.auth.mode == "password":
        if groups:
            raise Unavailable("Groups are used with single sign-on or a proxy.", 400)
        for name in users:
            if not USERNAME.fullmatch(name):
                raise Unavailable(
                    "Use up to 64 letters, numbers and . _ @ + - for the username, "
                    "starting with a letter or number.",
                    400,
                )
    elif not users and not groups:
        raise Unavailable("Enter at least one username or group.", 400)
    with _changing(server):
        saved = config.read(config.PEOPLE)
        entry = saved.get(slug)
        if slug not in server.people or not isinstance(entry, dict):
            raise Unavailable("That person does not exist.", 404)
        next_entry: dict[str, Any] = {**entry, "users": users}
        if server.auth.mode != "password":
            next_entry["groups"] = groups
        _save_people(server, {**saved, slug: next_entry})
    return people(server)


def _save_people(server: "Server", saved: dict[str, Any]) -> None:
    fresh = config.parse(saved)
    server.auth.check(fresh)
    config.write(config.PEOPLE, saved)
    server.auth.adopt(fresh)
    # Requests in progress keep the dictionary they started with.
    server.people = fresh


def _check_invitable(server: "Server", slug: str) -> None:
    person = server.people.get(slug)
    if not person:
        raise Unavailable("That person does not exist.", 404)
    if _has_login(server, person):
        raise Unavailable("Someone can already sign in to this dashboard.", 409)
    for other in server.people.values():
        if "*" in other["users"]:
            raise Unavailable(
                f"{other['name']}'s dashboard is open to everyone who signs in. "
                "List its users on the Admin page before inviting anyone.",
                409,
            )


def invite(server: "Server", body: dict[str, Any]) -> dict[str, Any]:
    """A new link for one person. It replaces any earlier one."""
    _only(body, "slug")
    slug = _text(body, "slug")
    if server.auth.mode != "password":
        raise Unavailable("Your sign-in provider manages accounts, so invites are off.", 400)
    with _changing(server):
        _check_invitable(server, slug)
        token = secrets.token_urlsafe(32)
        expires = int(time.time()) + INVITE_SECONDS
        kept = {key: item for key, item in _invites().items() if item["slug"] != slug}
        config.write(config.INVITES, {**kept, _hash(token): {"slug": slug, "expires": expires}})
    # Browsers do not send the part after # to any server, so it stays out of logs.
    return {"url": f"{server.auth.public}/invite#{token}", "expires": expires}


def _check_new_username(server: "Server", username: str, slug: str) -> None:
    """An invitee must not take a name that already means something."""
    taken = {*server.auth.users, *server.auth.admins}
    for other, person in server.people.items():
        if other != slug:
            taken.update(person["users"])
    if username.casefold() in {name.casefold() for name in taken}:
        raise Unavailable("That username is taken. Choose another.", 409)


def invitation(server: "Server", body: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """Describe an invite when given only its token, or accept it with a new account."""
    _only(body, "token", "username", "password")
    token = _text(body, "token")
    with _changing(server):
        invites = _invites()
        found = invites.get(_hash(token))
        if not found or found["slug"] not in server.people:
            raise Unavailable(USED, 410)
        slug = str(found["slug"])
        _check_invitable(server, slug)
        shown = {"slug": slug, "name": server.people[slug]["name"]}
        if "username" not in body and "password" not in body:
            return None, shown
        username, password = _account(body)
        _check_new_username(server, username, slug)
        saved = config.read(config.PEOPLE)
        if slug not in saved:
            raise Unavailable(USED, 410)
        entry = saved[slug]
        entry["users"] = list(dict.fromkeys([*entry.get("users", []), username]))
        # If this stops partway, the link works until the account exists.
        _save_people(server, saved)
        server.auth.add_account(username, password)
        del invites[_hash(token)]
        config.write(config.INVITES, invites)
    return username, shown


def oauth_clients(base: str) -> dict[str, Any]:
    """What is set up for mailbox sign-in. Secrets never leave the server."""
    result: dict[str, Any] = {"base": base}
    ready = mailsetup.clients()
    for provider in VARIABLES:
        stored = config.oauth_client(provider)
        variable = _environment(provider)
        client = ready.get(provider)
        result[provider] = {
            "client_id": variable or stored.get("client_id", ""),
            "tenant": client.tenant if client else "",
            "ready": client is not None,
            "managed": bool(variable),
            "redirect": f"{base}/api/oauth/{provider}/callback" if base else "",
        }
    return result


def save_oauth_client(server: "Server", body: dict[str, Any], base: str) -> dict[str, Any]:
    _only(body, "provider", "client_id", "client_secret", "tenant")
    provider, client_id = _text(body, "provider"), _text(body, "client_id")
    secret, tenant = _text(body, "client_secret"), _text(body, "tenant")
    if provider not in VARIABLES:
        raise Unavailable.invalid()
    if _environment(provider):
        raise Unavailable("This client is set by the server's environment.", 409)
    with _changing(server):
        instance = config.read(config.INSTANCE)
        clients: dict[str, Any] = dict(instance.get("oauth", {}))
        if not client_id:
            clients.pop(provider, None)
        elif provider == "gmail":
            clients[provider] = _gmail_client(client_id, secret, clients.get(provider, {}))
        else:
            clients[provider] = _graph_client(client_id, tenant)
        config.write(config.INSTANCE, {**instance, "oauth": clients})
    return oauth_clients(base)


def _gmail_client(client_id: str, secret: str, old: dict[str, Any]) -> dict[str, Any]:
    if not GMAIL_ID.fullmatch(client_id):
        raise Unavailable("A Google client ID ends in .apps.googleusercontent.com.", 400)
    if not secret and old.get("client_id") == client_id:
        secret = old["client_secret"]
    if not secret:
        raise Unavailable("Enter the client secret.", 400)
    return {"client_id": client_id, "client_secret": secret}


def _graph_client(client_id: str, tenant: str) -> dict[str, str]:
    if not GRAPH_ID.fullmatch(client_id):
        raise Unavailable("Enter the Application (client) ID from Microsoft Entra.", 400)
    if tenant and not mailsetup.TENANT.fullmatch(tenant):
        raise Unavailable("Enter a tenant ID or domain, or leave it empty.", 400)
    return {"client_id": client_id, "tenant": tenant or "common"}


def _flag(env_name: str) -> bool:
    return bool(config.env_text(env_name))


def _shown(env_name: str, key: str, default: str = "") -> dict[str, Any]:
    return {"value": config.setting(env_name, key, default), "managed": _flag(env_name)}


def settings() -> dict[str, Any]:
    """Instance settings. Secrets never leave the server."""
    refresh_managed = _flag("FDB_DASHBOARD_REFRESH_SECONDS")
    private_managed = _flag("FDB_DASHBOARD_ALLOW_PRIVATE_MAIL")
    return {
        "url": _shown("FDB_DASHBOARD_URL", "url"),
        "refresh_seconds": {
            "value": config.refresh_seconds(),
            "managed": refresh_managed,
        },
        "allow_private_mail": {
            "value": config.allow_private_mail(),
            "managed": private_managed,
        },
        "notify_transport": _shown("NOTIFY_TRANSPORT", "notify_transport"),
        "notify_url": _shown("NOTIFY_URL", "notify_url"),
        "notify_topic": _shown("NOTIFY_TOPIC", "notify_topic"),
        "notify_token_set": bool(config.notify_token()),
        "notify_managed": (
            _flag("NOTIFY_TRANSPORT")
            or _flag("NOTIFY_URL")
            or _flag("NOTIFY_TOPIC")
            or _flag("NOTIFY_TOKEN")
        ),
        "notify_events": notify.instance_events(),
    }


def _url(value: str, *, local_http: bool) -> str:
    if not value:
        return ""
    parsed = urllib.parse.urlsplit(value)
    host = parsed.hostname or ""
    local = host in ("localhost", "127.0.0.1", "::1")
    if parsed.scheme == "https" or (local_http and parsed.scheme == "http" and local):
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username:
            raise Unavailable(
                "Enter a site address with no path, such as https://dashboard.example.com.", 400
            )
        return f"{parsed.scheme}://{parsed.netloc}"
    raise Unavailable("Use an HTTPS address, or HTTP on this computer.", 400)


def _notify_fields(body: dict[str, Any]) -> tuple[str, str, str, str, dict[str, bool]]:
    transport = _text(body, "notify_transport", 20)
    if transport not in notify.TRANSPORTS:
        raise Unavailable("Choose ntfy, Gotify, a webhook, or leave notifications off.", 400)
    webhook = transport == "webhook"
    url = notify.check_url(_text(body, "notify_url", 500), webhook=webhook)
    topic = _text(body, "notify_topic", 200)
    token = _text(body, "notify_token", 500)
    events = notify.check_events({"events": body.get("notify_events", {})}, notify.OPERATOR_EVENTS)
    if transport == "ntfy" and (not url or not topic):
        raise Unavailable("Enter the ntfy server and topic.", 400)
    if transport == "gotify" and not url:
        raise Unavailable("Enter the Gotify server address.", 400)
    if transport == "webhook" and not url:
        raise Unavailable("Enter the webhook address.", 400)
    if not transport:
        url, topic, token = "", "", ""
    return transport, url, topic, token, events


def save_settings(server: "Server", body: dict[str, Any]) -> dict[str, Any]:
    _only(
        body,
        "url",
        "refresh_seconds",
        "allow_private_mail",
        "notify_transport",
        "notify_url",
        "notify_topic",
        "notify_token",
        "notify_events",
    )
    url = _url(_text(body, "url", 300), local_http=True)
    transport, notify_url, topic, token, events = _notify_fields(body)
    refresh = body.get("refresh_seconds")
    private = body.get("allow_private_mail")
    if type(refresh) is not int or refresh < 0 or refresh > 86400:
        raise Unavailable("Mailbox checks must be between 0 and 86400 seconds.", 400)
    if not isinstance(private, bool):
        raise Unavailable.invalid()
    managed = {
        "url": ("FDB_DASHBOARD_URL", url),
        "refresh_seconds": ("FDB_DASHBOARD_REFRESH_SECONDS", refresh),
        "allow_private_mail": ("FDB_DASHBOARD_ALLOW_PRIVATE_MAIL", private),
        "notify_transport": ("NOTIFY_TRANSPORT", transport),
        "notify_url": ("NOTIFY_URL", notify_url),
        "notify_topic": ("NOTIFY_TOPIC", topic),
        "notify_token": ("NOTIFY_TOKEN", token),
    }
    with _changing(server):
        instance = config.read(config.INSTANCE)
        stored: dict[str, Any] = dict(instance.get("settings", {}))
        for key, (env_name, value) in managed.items():
            if config.env_text(env_name):
                if key == "notify_token" and not value:
                    continue
                current = settings()[key]["value"] if key != "notify_token" else None
                if key == "refresh_seconds":
                    current = config.refresh_seconds()
                elif key == "allow_private_mail":
                    current = config.allow_private_mail()
                if key != "notify_token" and value != current:
                    raise Unavailable("This setting is set by the server's environment.", 409)
                continue
            if key == "notify_token":
                if value:
                    stored[key] = value
                elif not transport:
                    stored.pop(key, None)
                continue
            stored[key] = value
        stored["notify_events"] = events
        config.write(config.INSTANCE, {**instance, "settings": stored})
    return settings()


def person_schedule(server: "Server", slug: str) -> dict[str, Any]:
    if slug not in server.people:
        raise Unavailable("That person does not exist.", 404)
    return cast(dict[str, Any], server.run_for(slug, schedule.view, missing=schedule.blank))


def save_person_schedule(server: "Server", body: dict[str, Any]) -> dict[str, Any]:
    slug = _text(body, "slug")
    rest = {key: value for key, value in body.items() if key != "slug"}
    if slug not in server.people:
        raise Unavailable("That person does not exist.", 404)
    return cast(
        dict[str, Any],
        server.run_for(slug, lambda: schedule.save_settings(rest, auto_send=False)),
    )
