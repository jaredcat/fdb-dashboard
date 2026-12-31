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
EMAIL = re.compile(r"[^@\s<>,;:?&/\"%]+@[^@\s<>,;:?&/\"%'.]+(?:\.[^@\s<>,;:?&/\"%'.]+)+")
CONTACT = {
    "operator_name": "FDB_DASHBOARD_OPERATOR_NAME",
    "contact_email": "FDB_DASHBOARD_CONTACT_EMAIL",
}
VARIABLES = {"gmail": "FDB_GMAIL_CLIENT_ID", "graph": "FDB_GRAPH_CLIENT_ID"}
USED = "admin.invite_used"
MISSING_PERSON = "admin.missing_person"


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
            raise Unavailable("admin.config", 500) from None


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
        raise Unavailable("admin.star", 400)
    return list(dict.fromkeys(found))


def _account(body: dict[str, Any]) -> tuple[str, str]:
    username, password = _text(body, "username"), body.get("password")
    if not USERNAME.fullmatch(username):
        raise Unavailable(
            "admin.username",
            400,
        )
    if not isinstance(password, str) or not 12 <= len(password) <= 1000:
        raise Unavailable("admin.password", 400)
    return username, password


def bootstrap(server: "Server", body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Create the first account, for whoever can read the server's log."""
    _only(body, "code", "username", "password")
    auth = server.auth
    with _changing(server):
        if not auth.setup_code:
            raise Unavailable("admin.already_setup", 409)
        code = _text(body, "code")
        if not hmac.compare_digest(code.encode(), auth.setup_code.encode()):
            raise Unavailable("admin.setup_code", 403)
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
            raise Unavailable("admin.home_taken", 409, slug=slug) from None
        home.chmod(0o700)
        return home, False
    return home, True


def create(server: "Server", body: dict[str, Any], user: str) -> dict[str, Any]:
    _only(body, "slug", "name", "users", "groups")
    slug, name = _text(body, "slug"), _text(body, "name")
    users, groups = _names(body, "users"), _names(body, "groups")
    if not name:
        raise Unavailable("admin.name", 400)
    if not config.SLUG.fullmatch(slug):
        raise Unavailable(
            "admin.slug",
            400,
        )
    if slug in config.RESERVED | config.PAGES | set(config.LEGAL):
        raise Unavailable("admin.reserved", 400)
    if server.auth.mode == "password":
        if groups or not set(users) <= {user}:
            raise Unavailable("admin.invite_instead", 400)
    elif not users and not groups:
        raise Unavailable("admin.need_access", 400)
    with _changing(server):
        saved = config.read(config.PEOPLE)
        if slug in saved or slug in server.people:
            raise Unavailable("admin.slug_taken", 409)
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
            raise Unavailable("admin.groups_mode", 400)
        for name in users:
            if not USERNAME.fullmatch(name):
                raise Unavailable("admin.username", 400)
    elif not users and not groups:
        raise Unavailable("admin.need_access", 400)
    with _changing(server):
        saved = config.read(config.PEOPLE)
        entry = saved.get(slug)
        if slug not in server.people or not isinstance(entry, dict):
            raise Unavailable(MISSING_PERSON, 404)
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
        raise Unavailable(MISSING_PERSON, 404)
    if _has_login(server, person):
        raise Unavailable("admin.already_user", 409)
    for other in server.people.values():
        if "*" in other["users"]:
            raise Unavailable("admin.open_dashboard", 409, name=other["name"])


def invite(server: "Server", body: dict[str, Any]) -> dict[str, Any]:
    """A new link for one person. It replaces any earlier one."""
    _only(body, "slug")
    slug = _text(body, "slug")
    if server.auth.mode != "password":
        raise Unavailable("admin.invites_off", 400)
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
        raise Unavailable("admin.username_taken", 409)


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
        raise Unavailable("admin.client_managed", 409)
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
        raise Unavailable("admin.gmail_id", 400)
    if not secret and old.get("client_id") == client_id:
        secret = old["client_secret"]
    if not secret:
        raise Unavailable("admin.client_secret", 400)
    return {"client_id": client_id, "client_secret": secret}


def _graph_client(client_id: str, tenant: str) -> dict[str, str]:
    if not GRAPH_ID.fullmatch(client_id):
        raise Unavailable("admin.graph_id", 400)
    if tenant and not mailsetup.TENANT.fullmatch(tenant):
        raise Unavailable("admin.tenant", 400)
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
        **{key: _shown(env_name, key) for key, env_name in CONTACT.items()},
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
            raise Unavailable("admin.url_path", 400)
        return f"{parsed.scheme}://{parsed.netloc}"
    raise Unavailable("admin.url_https", 400)


def _notify_fields(body: dict[str, Any]) -> tuple[str, str, str, str, dict[str, bool]]:
    transport = _text(body, "notify_transport", 20)
    if transport not in notify.TRANSPORTS:
        raise Unavailable("notify.transport", 400)
    webhook = transport == "webhook"
    url = notify.check_url(_text(body, "notify_url", 500), webhook=webhook)
    topic = _text(body, "notify_topic", 200)
    token = _text(body, "notify_token", 500)
    events = notify.check_events({"events": body.get("notify_events", {})}, notify.OPERATOR_EVENTS)
    if transport == "ntfy" and (not url or not topic):
        raise Unavailable("notify.ntfy", 400)
    if transport == "gotify" and not url:
        raise Unavailable("notify.gotify", 400)
    if transport == "webhook" and not url:
        raise Unavailable("notify.webhook", 400)
    if not transport:
        url, topic, token = "", "", ""
    return transport, url, topic, token, events


def _current_setting(key: str) -> Any:
    if key == "refresh_seconds":
        return config.refresh_seconds()
    if key == "allow_private_mail":
        return config.allow_private_mail()
    if key == "notify_token":
        return None
    return settings()[key]["value"]


def _apply_setting(
    stored: dict[str, Any], key: str, env_name: str, value: Any, transport: str
) -> None:
    if config.env_text(env_name):
        if key == "notify_token" and not value:
            return
        if key != "notify_token" and value != _current_setting(key):
            raise Unavailable("admin.setting_managed", 409)
        return
    if key == "notify_token":
        if value:
            stored[key] = value
        elif not transport:
            stored.pop(key, None)
        return
    stored[key] = value


def _contact_fields(body: dict[str, Any]) -> dict[str, tuple[str, Any]]:
    """The optional public contact details. One left out keeps its saved value."""
    found: dict[str, tuple[str, Any]] = {}
    for key, env_name in CONTACT.items():
        if key not in body:
            continue
        value = _text(body, key)
        if key == "contact_email" and value and not _flag(env_name) and not EMAIL.fullmatch(value):
            raise Unavailable("admin.contact_email", 400)
        found[key] = (env_name, value)
    return found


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
        *CONTACT,
    )
    url = _url(_text(body, "url", 300), local_http=True)
    transport, notify_url, topic, token, events = _notify_fields(body)
    refresh = body.get("refresh_seconds")
    private = body.get("allow_private_mail")
    if type(refresh) is not int or refresh < 0 or refresh > 86400:
        raise Unavailable("admin.refresh", 400)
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
        **_contact_fields(body),
    }
    with _changing(server):
        instance = config.read(config.INSTANCE)
        stored: dict[str, Any] = dict(instance.get("settings", {}))
        for key, (env_name, value) in managed.items():
            _apply_setting(stored, key, env_name, value, transport)
        stored["notify_events"] = events
        config.write(config.INSTANCE, {**instance, "settings": stored})
    return settings()


def person_schedule(server: "Server", slug: str) -> dict[str, Any]:
    if slug not in server.people:
        raise Unavailable(MISSING_PERSON, 404)
    return cast(dict[str, Any], server.run_for(slug, schedule.view, missing=schedule.blank))


def save_person_schedule(server: "Server", body: dict[str, Any]) -> dict[str, Any]:
    slug = _text(body, "slug")
    rest = {key: value for key, value in body.items() if key != "slug"}
    if slug not in server.people:
        raise Unavailable(MISSING_PERSON, 404)
    return cast(
        dict[str, Any],
        server.run_for(slug, lambda: schedule.save_settings(rest, auto_send=False)),
    )
