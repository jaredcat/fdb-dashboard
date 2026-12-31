"""HTTP: the static app, sign-in, and the /api handlers."""

import base64
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import signal
import threading
import time
import urllib.parse
from collections.abc import Callable
from contextlib import AbstractContextManager
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, cast

from fuck_data_brokers import errors

from . import (
    actions,
    admin,
    brokers,
    config,
    core,
    demo,
    i18n,
    mailsetup,
    model,
    notify,
    oidc,
    onboarding,
    schedule,
    writes,
)
from .core import Unavailable
from .oidc import Identity, Provider, SignInError

SESSION_SECONDS = 7 * 86400
# Room for a reply of writes.REPLY_LIMIT characters, encoded as JSON.
COMMAND_BYTES = 512 * 1024
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
    "form-action 'self'"
)


def https(url: str) -> bool:
    return url.startswith("https:")


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    derived = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1, dklen=64)
    return f"scrypt${salt}${derived.hex()}"


def verify_password(password: str, stored: str) -> bool:
    parts = stored.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    return hmac.compare_digest(hash_password(password, parts[1]), stored)


class Auth:
    mode: str
    users: dict[str, str]
    admins: set[str]
    setup_code: str
    key: bytes
    revoked: dict[str, float]
    attempts: dict[str, list[float]]
    dummy: str
    header: str
    groups_header: str
    trusted: list[ipaddress.IPv4Network | ipaddress.IPv6Network]
    oidc: Provider
    id_tokens: dict[str, tuple[str, float]]
    token_lock: threading.Lock

    def __init__(self, people: dict[str, Any]) -> None:
        self.mode = os.environ.get("FDB_DASHBOARD_AUTH") or "password"
        self.key = secrets.token_bytes(32)
        self.revoked = {}
        self.attempts = {}
        self.setup_code = ""
        self.admins = {
            name.strip()
            for name in os.environ.get("FDB_DASHBOARD_ADMINS", "").split(",")
            if name.strip()
        }
        if self.mode == "password":
            self.users = self._users()
            if not self.users:
                self.setup_code = secrets.token_urlsafe(18)
            self.dummy = hash_password(secrets.token_hex(16))
        elif self.mode == "oidc":
            self.oidc = oidc.Provider(self.public, set(), set())
            self.id_tokens = {}
            self.token_lock = threading.Lock()
        elif self.mode == "proxy":
            self.header = os.environ.get("FDB_DASHBOARD_PROXY_HEADER") or "X-authentik-username"
            self.groups_header = os.environ.get("FDB_DASHBOARD_PROXY_GROUPS_HEADER", "")
            raw = os.environ.get("FDB_DASHBOARD_TRUSTED_PROXIES", "")
            self.trusted = [
                ipaddress.ip_network(item.strip(), strict=False)
                for item in raw.split(",")
                if item.strip()
            ]
            if not self.trusted:
                raise ValueError("Set FDB_DASHBOARD_TRUSTED_PROXIES for proxy login.")
        else:
            raise ValueError("FDB_DASHBOARD_AUTH must be password, proxy or oidc.")
        self.check(people)
        self.adopt(people)

    @property
    def public(self) -> str:
        return config.public_url()

    def check(self, people: dict[str, Any]) -> None:
        """Outside password mode, everyone's access must be spelled out."""
        if self.mode == "password":
            return
        label = {"oidc": "OIDC", "proxy": "Proxy"}[self.mode]
        for slug, person in people.items():
            if "*" in person["users"] or not (person["users"] or person.get("groups")):
                raise ValueError(f"{label} login needs explicit users or groups for {slug}.")

    def adopt(self, people: dict[str, Any]) -> None:
        """Let the sign-in provider know the current pages and groups."""
        if self.mode == "oidc":
            self.oidc.slugs = set(people) | ({"admin"} if config.admin_enabled() else set())
            self.oidc.groups = {g for person in people.values() for g in person.get("groups", [])}

    def _users(self) -> dict[str, str]:
        users: dict[str, str] = {}
        path = os.environ.get("FDB_DASHBOARD_USERS_FILE")
        if path:
            users.update(json.loads(Path(path).read_text(encoding="utf-8")))
        users.update(config.read(config.USERS))
        # Accounts made an admin here count only where this dashboard owns the usernames.
        named = bool(self.admins)
        self.admins.update(config.read(config.INSTANCE).get("admins", []))
        password = os.environ.get("FDB_DASHBOARD_PASSWORD")
        secret = os.environ.get("FDB_DASHBOARD_PASSWORD_FILE")
        if secret:
            password = Path(secret).read_text(encoding="utf-8").rstrip("\r\n")
        if password:
            if len(password) < 12:
                raise ValueError("The dashboard password must be at least 12 characters.")
            name = os.environ.get("FDB_DASHBOARD_USERNAME", "admin")
            users[name] = hash_password(password)
            if not named:
                self.admins.add(name)
        if not users and not config.managed():
            raise ValueError(
                "Set FDB_DASHBOARD_PASSWORD or FDB_DASHBOARD_USERS_FILE to enable login."
            )
        return users

    def is_admin(self, user: str | None) -> bool:
        return config.admin_enabled() and user in self.admins

    def add_account(self, name: str, password: str) -> None:
        hashed = hash_password(password)
        config.write(config.USERS, {**config.read(config.USERS), name: hashed})
        self.users = {**self.users, name: hashed}

    def _sign(self, body: str) -> str:
        return hmac.new(self.key, body.encode(), hashlib.sha256).hexdigest()

    def cookie(self, user: str | None, identity: Identity | None = None) -> str:
        value = ""
        age = 0
        if user:
            now = int(time.time())
            age = self.oidc.session_seconds if identity else SESSION_SECONDS
            data: dict[str, Any] = {
                "user": user,
                "expires": now + age,
                "id": secrets.token_hex(16),
            }
            if identity:
                data["groups"] = identity.groups
                with self.token_lock:
                    self.id_tokens = {k: v for k, v in self.id_tokens.items() if v[1] > now}
                    self.id_tokens[data["id"]] = (identity.id_token, data["expires"])
            body = actions.encode(json.dumps(data).encode())
            value = f"{body}.{self._sign(body)}"
        secure = "; Secure" if https(self.public) else ""
        return f"fdb_session={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}{secure}"

    def session(self, headers: Message) -> dict[str, Any] | None:
        value = core.cookie(headers, "fdb_session")
        if not value:
            return None
        try:
            body, signature = value.split(".")
            if not hmac.compare_digest(signature.encode(), self._sign(body).encode()):
                return None
            data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except (ValueError, TypeError):
            return None
        if (
            data["expires"] <= time.time()
            or data["id"] in self.revoked
            or (self.mode == "password" and data["user"] not in self.users)
        ):
            return None
        return data

    def memberships(self, headers: Message) -> list[str]:
        """Groups of the signed-in user; call only once user() has found one."""
        if self.mode == "oidc":
            data = self.session(headers)
            return list(data.get("groups", [])) if data else []
        if self.mode == "proxy" and self.groups_header:
            values = headers.get_all(self.groups_header) or []
            if len(values) == 1:
                return [g.strip() for g in re.split(r"[,|]", values[0]) if g.strip()]
        return []

    def user(self, address: str, headers: Message) -> str | None:
        if self.mode in ("password", "oidc"):
            data = self.session(headers)
            return data["user"] if data else None
        ip = ipaddress.ip_address(address)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not any(ip in network for network in self.trusted):
            return None
        values = headers.get_all(self.header) or []
        return values[0].strip() or None if len(values) == 1 else None

    def logout(self, headers: Message) -> str | None:
        """End the session and return the provider's sign-out address, if any."""
        if self.mode in ("password", "oidc"):
            data = self.session(headers)
            if data:
                now = time.time()
                self.revoked = {k: v for k, v in self.revoked.items() if v > now}
                self.revoked[data["id"]] = data["expires"]
                if self.mode == "oidc":
                    with self.token_lock:
                        token, _ = self.id_tokens.pop(data["id"], (None, 0))
                    return self.oidc.logout_url(token)
        return None

    def throttle(self, kind: str, address: str) -> None:
        key, now = f"{kind} {address}", time.time()
        recent = [t for t in self.attempts.get(key, []) if t > now - 300]
        if len(recent) >= 10:
            raise Unavailable("error.too_many", 429)
        self.attempts[key] = [*recent, now]

    def login(self, address: str, body: dict[str, Any]) -> str:
        self.throttle("login", address)
        user, password = body.get("username"), body.get("password")
        if not isinstance(user, str) or not isinstance(password, str):
            raise Unavailable("error.incorrect_login", 401)
        stored = self.users.get(user)
        if not verify_password(password, stored or self.dummy) or not stored:
            raise Unavailable("error.incorrect_login", 401)
        return user


def allowed(person: dict[str, Any], user: str | None, groups: list[str] | None = None) -> bool:
    if "*" in person["users"] or user in person["users"]:
        return True
    return bool(user and groups and set(groups).intersection(person.get("groups", [])))


def installed(package: str) -> str:
    try:
        return version(package)
    except PackageNotFoundError:
        return "unknown"


def static_root() -> Path:
    chosen = os.environ.get("FDB_DASHBOARD_STATIC")
    if chosen:
        return Path(chosen).resolve()
    packaged = Path(__file__).parent / "static"
    return packaged if packaged.exists() else packaged.parent.parent / "dist"


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], people: dict[str, Any] | None = None) -> None:
        config.prepare()
        self.people = config.people() if people is None else people
        self.changes = threading.Lock()
        self.auth = Auth(self.people)
        self.static = static_root()
        self.versions = {
            # Release images carry their git tag, which includes any -rc suffix.
            "dashboard": os.environ.get("FDB_DASHBOARD_VERSION", "").removeprefix("v")
            or installed("fdb-dashboard"),
            "fdb": installed("fuck-data-brokers"),
        }
        self.slots = threading.BoundedSemaphore(4)
        self.flows = mailsetup.Flows()
        super().__init__(address, Handler)

    def person(self, slug: str) -> AbstractContextManager[None]:
        return core.person(self.people[slug]["home"], shared=self.shared())

    def shared(self) -> bool:
        return config.managed() or len(self.people) > 1

    def run_for(
        self,
        slug: str,
        work: Callable[[], object],
        missing: Callable[[], object] | None = None,
        create: bool = False,
    ) -> object:
        absent = not Path(self.people[slug]["home"]).is_dir()
        if absent and not create:
            if missing is not None:
                return missing()
            raise Unavailable("error.not_setup", 404)
        if not self.slots.acquire(timeout=10):
            raise Unavailable("error.busy", 503)
        try:
            # Entering a person's data creates a missing directory.
            with self.person(slug):
                return work()
        except OSError:
            if absent and not Path(self.people[slug]["home"]).is_dir():
                raise Unavailable("error.data_dir", 500) from None
            raise
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "fdb-dashboard"
    sys_version = ""
    timeout = 30

    def log_message(self, format: str, *args: Any) -> None:
        # Silence the default per-request access log.
        pass

    def redirect(self, location: str, *cookies: str) -> None:
        self.send(302, b"", "text/plain", list(cookies), location)

    def send(
        self,
        status: int,
        body: Any,
        kind: str = "application/json",
        cookie: str | list[str] | None = None,
        location: str | None = None,
    ) -> None:
        if kind == "application/json":
            body = json.dumps(body).encode()
        self.send_response(status)
        headers = {
            "Content-Type": kind,
            "Content-Length": str(len(body)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex, nofollow",
            "Content-Security-Policy": CSP,
        }
        if location:
            headers["Location"] = location
        for name, value in headers.items():
            self.send_header(name, value)
        for value in [cookie] if isinstance(cookie, str) else cookie or []:
            self.send_header("Set-Cookie", value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def handle_any(self) -> None:
        token = i18n.set_locale(i18n.negotiate(self.headers.get("Accept-Language")))
        try:
            self.route(urllib.parse.urlsplit(self.path).path)
        except Unavailable as error:
            self.send(error.status, {"error": str(error)})
        except errors.Oops:
            self.send(503, {"error": i18n.t("error.upstream_busy")})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:  # noqa: BLE001 - never leak details to the browser
            print(f"Request failed: {type(error).__name__}", flush=True)
            self.send(500, {"error": i18n.t("error.operation_failed")})
        finally:
            i18n.reset_locale(token)

    do_GET = do_HEAD = do_POST = handle_any  # noqa: N815 - names set by http.server

    def do_other(self) -> None:
        token = i18n.set_locale(i18n.negotiate(self.headers.get("Accept-Language")))
        try:
            self.send(405, {"error": i18n.t("error.method")})
        finally:
            i18n.reset_locale(token)

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_other  # noqa: N815 - names set by http.server

    def body(self, most: int = 16384) -> dict[str, Any]:
        origin = self.headers.get("Origin")
        public = cast("Server", self.server).auth.public
        if origin:
            if public:
                parsed = urllib.parse.urlsplit(public)
                same = origin == f"{parsed.scheme}://{parsed.netloc}"
            else:
                same = urllib.parse.urlsplit(origin).netloc == self.headers.get("Host")
        else:
            same = True
        if (
            self.headers.get("X-FDB-CSRF") != "1"
            or not same
            or self.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            raise Unavailable("error.unverified", 403)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= most:
                raise ValueError
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            raise Unavailable.invalid() from None
        return cast("dict[str, Any]", data)

    def route(self, path: str) -> None:
        server = cast("Server", self.server)
        auth = server.auth
        reading = self.command in ("GET", "HEAD")
        if reading and path == "/health":
            return self.send(200, {"ok": True})
        if reading and not path.startswith("/api/"):
            return self.static(path)
        sign_in = self.sign_in(auth, path)
        if sign_in:
            return sign_in()
        user = auth.user(self.client_address[0], self.headers)
        groups = auth.memberships(self.headers) if user else []
        callback = re.fullmatch(r"/api/oauth/(gmail|graph)/callback", path)
        if self.command == "GET" and callback:
            return self.mail_callback(callback.group(1), user, groups)
        # The web app asks this before sign-in, to learn which sign-in to show.
        if reading and path == "/api/session":
            return self.session(server, user, groups)
        if reading and path == "/api/legal":
            return self.send(200, config.legal(server.people))
        if not user:
            raise Unavailable("error.sign_in", 401)
        return self.signed_in(server, path, user, groups)

    def signed_in(self, server: Server, path: str, user: str, groups: list[str]) -> None:
        if path.startswith("/api/admin/") and config.admin_enabled():
            return self.admin(path.removeprefix("/api/admin/"), user)
        match = re.fullmatch(
            r"/api/people/([^/]+)(?:/(refresh|action|command|brokers|profile|schedule|notify|language|mail|mail/oauth/start|mail/smtp|mail/disconnect|email/[^/]+))?",
            path,
        )
        if not match:
            raise Unavailable.not_found()
        slug, operation = match.group(1), match.group(2) or ""
        if slug not in server.people or not allowed(server.people[slug], user, groups):
            raise Unavailable("error.no_access", 404)
        return self.person(server, slug, operation, user)

    def sign_in(self, auth: Auth, path: str) -> Callable[[], None] | None:
        """The handler for a sign-in or sign-out path, if this is one."""
        if self.command == "GET":
            if auth.mode == "oidc" and path in ("/api/oidc/login", "/api/oidc/callback"):
                return lambda: self.oidc(auth, path)
            return None
        if self.command != "POST":
            return None
        if path == "/api/logout":
            return lambda: self.logout(auth)
        if auth.mode != "password":
            return None
        if path == "/api/login":
            return lambda: self.login(auth)
        if path in ("/api/bootstrap", "/api/invite") and config.managed():
            return lambda: self.join(path)
        return None

    def login(self, auth: Auth) -> None:
        user = auth.login(self.client_address[0], self.body())
        self.send(200, {"ok": True}, cookie=auth.cookie(user))

    def join(self, path: str) -> None:
        server = cast("Server", self.server)
        auth = server.auth
        data = self.body()
        auth.throttle(path, self.client_address[0])
        join = admin.bootstrap if path == "/api/bootstrap" else admin.invitation
        joined, shown = join(server, data)
        self.send(200, shown, cookie=auth.cookie(joined) if joined else None)

    def logout(self, auth: Auth) -> None:
        self.body()
        target = auth.logout(self.headers)
        cookie = auth.cookie(None) if auth.mode in ("password", "oidc") else None
        result: dict[str, Any] = {"ok": True}
        if target:
            result["redirect"] = target
        self.send(200, result, cookie=cookie)

    def session(self, server: Server, user: str | None, groups: list[str]) -> None:
        auth = server.auth
        self.send(
            200,
            {
                "user": user,
                "mode": auth.mode,
                "provider": auth.oidc.name if auth.mode == "oidc" else None,
                "people": [
                    {"slug": slug, "name": person["name"]}
                    for slug, person in server.people.items()
                    if user and allowed(person, user, groups)
                ],
                "admin": auth.is_admin(user),
                "bootstrap": bool(auth.setup_code),
                "demo": demo.active(),
                "versions": server.versions if user else None,
            },
        )

    def person(self, server: Server, slug: str, operation: str, user: str) -> None:
        if operation.startswith("mail"):
            return self.mail(slug, operation, user)
        if self.command in ("GET", "HEAD"):
            return self.read_person(server, slug, operation)
        if self.command == "POST":
            return self.write_person(server, slug, operation, user)
        raise Unavailable.not_found()

    def write_person(self, server: Server, slug: str, operation: str, user: str) -> None:
        if operation == "schedule":
            return self.send(
                200,
                server.run_for(slug, lambda: schedule.save_settings(self.body(), auto_send=True)),
            )
        if operation == "notify":
            return self.send(200, server.run_for(slug, lambda: notify.save_settings(self.body())))
        if operation == "language":
            return self._save_language(server, slug)
        if operation == "profile":
            return self._save_profile(server, slug)
        if operation in ("refresh", "action", "command"):
            return self._run_person_command(server, slug, operation, user)
        raise Unavailable.not_found()

    def _save_language(self, server: Server, slug: str) -> None:
        body = self.body()
        if set(body) != {"language"}:
            raise Unavailable.invalid()
        self.send(200, server.run_for(slug, lambda: i18n.save_language(body.get("language"))))

    def _save_profile(self, server: Server, slug: str) -> None:
        values = onboarding.check(self.body())
        if not values["accept_policy"] and not Path(server.people[slug]["home"]).is_dir():
            raise Unavailable("error.accept_policy", 400)
        self.send(
            200,
            server.run_for(slug, lambda: onboarding.save(values), create=values["accept_policy"]),
        )

    def _run_person_command(self, server: Server, slug: str, operation: str, user: str) -> None:
        data = self.body(COMMAND_BYTES if operation == "command" else 16384)
        work = {
            "refresh": model.refresh,
            "action": lambda: model.apply(data, user),
            "command": lambda: writes.run(data),
        }[operation]
        self.send(200, server.run_for(slug, work))

    def read_person(self, server: Server, slug: str, operation: str) -> None:
        if not operation:
            return self.send(200, server.run_for(slug, model.get, missing=model.empty))
        if operation == "brokers":
            query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            return self.send(200, server.run_for(slug, lambda: brokers.get(query.get("q", ""))))
        if operation == "profile":
            return self.send(200, server.run_for(slug, onboarding.get, missing=onboarding.empty))
        if operation == "schedule":
            return self.send(200, server.run_for(slug, schedule.view, missing=schedule.blank))
        if operation == "notify":
            return self.send(200, server.run_for(slug, notify.view, missing=notify.blank))
        if operation == "language":
            return self.send(
                200,
                server.run_for(slug, i18n.view, missing=lambda: {"language": i18n.DEFAULT}),
            )
        if operation.startswith("email/"):
            key = urllib.parse.unquote(operation[6:])
            return self.send(
                200,
                server.run_for(slug, lambda: actions.view_email({"action": "view", "key": key})),
            )
        raise Unavailable.not_found()

    def admin(self, operation: str, user: str) -> None:
        server = cast("Server", self.server)
        if not server.auth.is_admin(user):
            raise Unavailable("error.admin_only", 403)
        if self.command == "POST" and demo.active():
            raise Unavailable("error.demo_admin", 400)
        if self.command in ("GET", "HEAD"):
            return self._admin_read(server, operation)
        if self.command == "POST":
            return self._admin_write(server, operation, user)
        raise Unavailable.not_found()

    def _admin_read(self, server: Server, operation: str) -> None:
        if operation == "people":
            return self.send(200, admin.people(server))
        if operation == "oauth-client":
            return self.send(200, admin.oauth_clients(self.mail_base()))
        if operation == "settings":
            return self.send(200, admin.settings())
        if operation == "schedule":
            query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            return self.send(200, admin.person_schedule(server, query.get("slug", "")))
        raise Unavailable.not_found()

    def _admin_write(self, server: Server, operation: str, user: str) -> None:
        if operation == "people":
            return self.send(200, admin.create(server, self.body(), user))
        if operation == "access":
            return self.send(200, admin.update(server, self.body()))
        if operation == "invite":
            return self.send(200, admin.invite(server, self.body()))
        if operation == "oauth-client":
            return self.send(200, admin.save_oauth_client(server, self.body(), self.mail_base()))
        if operation == "settings":
            return self.send(200, admin.save_settings(server, self.body()))
        if operation == "schedule":
            return self.send(200, admin.save_person_schedule(server, self.body()))
        raise Unavailable.not_found()

    def mail_base(self) -> str:
        public = cast("Server", self.server).auth.public
        return mailsetup.callback_base(public, self.headers.get("Host", ""))

    def owner(self, user: str) -> str:
        auth = cast("Server", self.server).auth
        if auth.mode == "proxy":
            return "proxy:" + user
        data = auth.session(self.headers)
        return f"{data['id']}:{user}" if data else ""

    def mail(self, slug: str, operation: str, user: str) -> None:
        server = cast("Server", self.server)
        base = self.mail_base()
        if self.command in ("GET", "HEAD") and operation == "mail":
            return self.send(200, server.run_for(slug, lambda: mailsetup.status(base)))
        if self.command != "POST" or operation == "mail":
            raise Unavailable.not_found()
        body = self.body()
        if operation == "mail/oauth/start":
            owner = self.owner(user)
            url, browser = cast(
                "tuple[str, str]",
                server.run_for(
                    slug, lambda: mailsetup.start(server.flows, slug, owner, base, body)
                ),
            )
            cookie = mailsetup.flow_cookie(browser, https(base))
            return self.send(200, {"url": url}, cookie=cookie)
        if operation == "mail/smtp":
            values = mailsetup.check_smtp(body)
            settings, options = cast(
                "tuple[dict[str, Any], dict[str, dict[str, Any]]]",
                server.run_for(slug, lambda: mailsetup.prepare_smtp(values)),
            )
            credential = mailsetup.test_smtp(options, values)
            return self.send(
                200, server.run_for(slug, lambda: mailsetup.save_smtp(settings, credential, base))
            )
        if body:
            raise Unavailable.invalid()
        token = cast("str", server.run_for(slug, mailsetup.disconnect))
        message = i18n.t("mailbox.disconnected")
        if not mailsetup.revoke(token):
            message += i18n.t("mailbox.google_revoke")
        result = cast("dict[str, Any]", server.run_for(slug, lambda: mailsetup.status(base)))
        return self.send(200, {**result, "message": message})

    def mail_callback(self, provider: str, user: str | None, groups: list[str]) -> None:
        server = cast("Server", self.server)
        pairs = urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)
        query = dict(pairs)
        flow = server.flows.take(query.get("state", ""))
        cleared = mailsetup.flow_cookie("", https(server.auth.public))
        if not user:
            return self.redirect("/", cleared)
        person = server.people.get(flow.slug) if flow else None
        if (
            not flow
            or not person
            or not allowed(person, user, groups)
            or not mailsetup.bound(
                flow,
                provider,
                self.owner(user),
                core.cookie(self.headers, mailsetup.FLOW_COOKIE),
            )
        ):
            return self.redirect("/?mail=expired", cleared)
        outcome = "connected"
        try:
            if len(query) != len(pairs):
                raise mailsetup.FlowError("failed")
            refresh = mailsetup.exchange(flow, query)
            server.run_for(flow.slug, lambda: mailsetup.finish(flow, refresh))
        except mailsetup.FlowError as error:
            outcome = error.code
        except (Unavailable, errors.Oops):
            outcome = "failed"
        return self.redirect(f"/{flow.slug}?view=settings&mail={outcome}", cleared)

    def oidc(self, auth: Auth, path: str) -> None:
        provider = auth.oidc
        pairs = urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)
        query = dict(pairs)
        if path == "/api/oidc/login":
            back = provider.back(query.get("next", "/"))
            try:
                url, cookie = provider.start(back)
            except oidc.SignInError as error:
                return self.sign_in_failed(back, error)
            return self.redirect(url, cookie)
        flow = provider.flow(self.headers)
        try:
            if len(query) != len(pairs):
                raise oidc.SignInError("failed", "repeated callback parameters")
            identity = provider.finish(query, flow)
        except oidc.SignInError as error:
            back = flow["back"] if flow else "/"
            return self.sign_in_failed(back, error, provider.flow_cookie())
        session = auth.cookie(identity.user, identity)
        return self.redirect(identity.back, session, provider.flow_cookie())

    def sign_in_failed(self, back: str, error: SignInError, *cookies: str) -> None:
        print(f"OIDC sign-in failed: {error}", flush=True)
        joiner = "&" if "?" in back else "?"
        self.redirect(f"{back}{joiner}auth_error={error.code}", *cookies)

    def static(self, path: str) -> None:
        root = cast("Server", self.server).static
        if path.startswith("/assets/"):
            file = (root / urllib.parse.unquote(path).lstrip("/")).resolve()
            if not file.is_relative_to(root / "assets") or not file.is_file():
                raise Unavailable.not_found()
        else:
            slug = path.strip("/")
            if path != "/" and ("/" in slug or slug in config.RESERVED):
                raise Unavailable.not_found()
            file = root / "index.html"
            if not file.is_file():
                raise Unavailable("error.not_built", 503)
        kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        self.send(200, file.read_bytes(), kind)


def _refresh_mail() -> dict[str, str]:
    with i18n.person_locale():
        return model.refresh()


def refresh_periodically(server: Server, stop: threading.Event) -> None:
    waited = 0
    while not stop.wait(1):
        try:
            seconds = config.refresh_seconds()
            if seconds <= 0:
                waited = 0
                continue
            waited += 1
            if waited < seconds:
                continue
            waited = 0
            for slug, person in server.people.items():
                if not (Path(person["home"]) / "state.json").exists():
                    continue
                try:
                    server.run_for(slug, _refresh_mail)
                except Exception as error:  # noqa: BLE001 - keep checking the others
                    status = getattr(error, "status", type(error).__name__)
                    print(f"Periodic mailbox check failed for {slug} ({status}).", flush=True)
        except Exception:  # noqa: BLE001 - the loop itself failed
            print("Periodic mailbox check loop failed.", flush=True)
            notify.loop_failed("mailbox check")


def run_schedules(server: Server, stop: threading.Event) -> None:
    while not stop.wait(60):
        try:
            if demo.active():
                continue
            for slug, person in server.people.items():
                if not (Path(person["home"]) / "state.json").exists():
                    continue
                try:
                    server.run_for(slug, schedule.tick)
                except Exception as error:  # noqa: BLE001 - keep running the others
                    status = getattr(error, "status", type(error).__name__)
                    print(f"Scheduled run failed for {slug} ({status}).", flush=True)
        except Exception:  # noqa: BLE001 - the loop itself failed
            print("Scheduled run loop failed.", flush=True)
            notify.loop_failed("scheduled run")


def serve(host: str | None = None, port: int | str | None = None) -> int:
    host = host or os.environ.get("FDB_DASHBOARD_HOST", "127.0.0.1")
    port = int(port or os.environ.get("FDB_DASHBOARD_PORT", "8081"))
    try:
        server = Server((host, port))
    except (OSError, ValueError) as error:
        notify.startup_error(str(error))
        raise
    stop = threading.Event()
    threading.Thread(target=refresh_periodically, args=(server, stop), daemon=True).start()
    if not demo.active():
        threading.Thread(target=run_schedules, args=(server, stop), daemon=True).start()

    def shutdown(*_: object) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    print(f"FDB Dashboard listening on {host}:{port}", flush=True)
    if server.auth.setup_code:
        print(
            "No accounts exist yet. Open the dashboard and create the first one with "
            f"this setup code: {server.auth.setup_code}",
            flush=True,
        )
    try:
        server.serve_forever()  # NOSONAR(S5332) - TLS is terminated by a reverse proxy
    finally:
        stop.set()
        server.server_close()
    return 0
