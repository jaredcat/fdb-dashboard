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
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from . import config, mailsetup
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
                "List its users in people.json and restart before inviting anyone.",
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
